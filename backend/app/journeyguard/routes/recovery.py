import csv
import io
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from app.journeyguard.deps.auth import Actor, require_roles
from app.journeyguard.deps.services import get_recovery_service, get_uow_factory
from app.journeyguard.schemas.journeys import AckRecoveryIn, RecoverIn
from app.journeyguard.security.redaction import redact_text
from app.journeyguard.services.recovery_service import RecoveryService
from app.journeyguard.uow import UnitOfWorkFactory

router = APIRouter(prefix="/api/jg/v1", tags=["journeyguard"])


@router.post("/journeys/{journey_id}/recover")
async def recover_journey(
    journey_id: UUID,
    body: RecoverIn,
    actor: Actor = Depends(require_roles("voice_agent", "patient", "staff")),
    svc: RecoveryService = Depends(get_recovery_service),
):
    res = await svc.recover(journey_id, actor, session_id=body.session_id)
    return res.to_response()


@router.post("/journeys/{journey_id}/ack-recovery")
async def ack_recovery(
    journey_id: UUID,
    body: AckRecoveryIn,
    actor: Actor = Depends(require_roles("voice_agent", "patient", "staff", "system")),
    svc: RecoveryService = Depends(get_recovery_service),
):
    return await svc.ack_recovery(journey_id, actor, target_state=body.target_state)


@router.get("/recovery-logs")
async def list_recovery_logs(
    journey_id: UUID | None = None,
    failure_type: str | None = None,
    outcome: str | None = None,
    limit: int = Query(default=100, le=200),
    actor: Actor = Depends(require_roles("staff", "admin", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
):
    async with uow_factory() as uow:
        rows = await uow.recovery.list_logs(
            journey_id=journey_id,
            failure_type=failure_type,
            outcome=outcome,
            limit=limit,
        )
        return {
            "items": [
                {
                    "recovery_id": str(r.recovery_id),
                    "journey_id": str(r.journey_id),
                    "failure_type": r.failure_type,
                    "detected_at": r.detected_at.isoformat(),
                    "detected_by": r.detected_by,
                    "recovery_action": r.recovery_action,
                    "outcome": r.outcome,
                    "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
                    "staff_intervention": r.staff_intervention,
                    "staff_user_id": r.staff_user_id,
                    "details": r.details,
                    "simulation_run_id": str(r.simulation_run_id) if r.simulation_run_id else None,
                }
                for r in rows
            ]
        }


@router.get("/recovery-logs/export")
async def export_recovery_logs_csv(
    journey_id: UUID | None = None,
    failure_type: str | None = None,
    outcome: str | None = None,
    limit: int = Query(default=200, le=500),
    actor: Actor = Depends(require_roles("staff", "admin", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> Response:
    async with uow_factory() as uow:
        rows = await uow.recovery.list_logs(
            journey_id=journey_id,
            failure_type=failure_type,
            outcome=outcome,
            limit=limit,
        )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "recovery_id",
        "journey_id",
        "failure_type",
        "detected_at",
        "detected_by",
        "recovery_action",
        "outcome",
        "resolved_at",
        "staff_intervention",
    ])
    for r in rows:
        writer.writerow([
            str(r.recovery_id),
            str(r.journey_id),
            redact_text(r.failure_type),
            r.detected_at.isoformat(),
            redact_text(r.detected_by),
            redact_text(r.recovery_action),
            redact_text(r.outcome),
            r.resolved_at.isoformat() if r.resolved_at else "",
            "YES" if r.staff_intervention else "NO",
        ])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="recovery-logs.csv"'},
    )
