from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app.journeyguard.deps.auth import Actor, require_roles
from app.journeyguard.deps.services import get_desk_alerter, get_escalation_service, get_uow_factory
from app.journeyguard.schemas.escalations import HandoffCompleteIn, RaiseEscalationIn, ResolveEscalationIn
from app.journeyguard.services.desk_alerts import DeskAlerter
from app.journeyguard.services.escalation_service import EscalationService
from app.journeyguard.uow import UnitOfWorkFactory

router = APIRouter(prefix="/api/jg/v1", tags=["journeyguard"])


@router.post("/journeys/{journey_id}/escalations")
async def raise_escalation(
    journey_id: UUID,
    body: RaiseEscalationIn,
    response: Response,
    actor: Actor = Depends(require_roles("system", "voice_agent", "staff", "judge")),
    svc: EscalationService = Depends(get_escalation_service),
    alerter: DeskAlerter = Depends(get_desk_alerter),
):
    data, created = await svc.raise_escalation(journey_id, body, actor)
    response.status_code = 201 if created else 200
    if created:
        alerter.notify_emergency(
            journey_id=str(data["journey_id"]),
            journey_code=data.get("journey_code"),
            summary=str(data.get("concern_summary") or ""),
            callback_phone=body.callback_phone,
            escalation_id=str(data["escalation_id"]),
        )
    return data


@router.post("/escalations/{escalation_id}/acknowledge")
async def acknowledge_escalation(
    escalation_id: UUID,
    actor: Actor = Depends(require_roles("staff", "admin")),
    svc: EscalationService = Depends(get_escalation_service),
):
    return await svc.acknowledge(escalation_id, actor)


@router.post("/escalations/{escalation_id}/handoff-complete")
async def complete_handoff(
    escalation_id: UUID,
    body: HandoffCompleteIn,
    actor: Actor = Depends(require_roles("staff", "admin", "system")),
    svc: EscalationService = Depends(get_escalation_service),
):
    return await svc.handoff_complete(escalation_id, body.method, actor)


@router.post("/escalations/{escalation_id}/resolve")
async def resolve_escalation(
    escalation_id: UUID,
    body: ResolveEscalationIn,
    actor: Actor = Depends(require_roles("staff", "admin")),
    svc: EscalationService = Depends(get_escalation_service),
):
    return await svc.resolve(escalation_id, body.resolution, body.note, actor)


@router.get("/escalations")
async def list_escalations(
    status: str | None = None,
    actor: Actor = Depends(require_roles("staff", "admin")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
):
    async with uow_factory() as uow:
        rows = await uow.escalations.list_escalations(status=status)
        return {
            "items": [
                {
                    "escalation_id": str(e.escalation_id),
                    "journey_id": str(e.journey_id),
                    "risk_source": e.risk_source,
                    "urgency": e.urgency,
                    "status": e.status,
                    "concern_summary": e.concern_summary,
                    "unfinished_request": e.unfinished_request,
                    "triggered_at": e.triggered_at.isoformat(),
                    "ack_deadline_at": e.ack_deadline_at.isoformat() if e.ack_deadline_at else None,
                    "acknowledged_by": e.acknowledged_by,
                }
                for e in rows
            ]
        }
