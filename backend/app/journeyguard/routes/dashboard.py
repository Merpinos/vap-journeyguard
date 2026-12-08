from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.journeyguard.deps.auth import Actor, require_roles
from app.journeyguard.deps.services import get_uow_factory
from app.journeyguard.models import EscalationEvent, JourneyEvent, PatientJourney, PendingTask, RecoveryLog
from app.journeyguard.uow import UnitOfWorkFactory

router = APIRouter(prefix="/api/jg/v1", tags=["journeyguard"])


@router.get("/dashboard/overview")
async def dashboard_overview(
    actor: Actor = Depends(require_roles("staff", "admin", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    async with uow_factory() as uow:
        active_journeys = (
            await uow.session.execute(
                select(func.count(PatientJourney.journey_id)).where(PatientJourney.closed_at.is_(None))
            )
        ).scalar_one()

        recovered_today = (
            await uow.session.execute(
                select(func.count(RecoveryLog.recovery_id)).where(
                    RecoveryLog.outcome == "RECOVERED",
                    RecoveryLog.resolved_at >= today_start,
                )
            )
        ).scalar_one()

        pending_actions = (
            await uow.session.execute(
                select(func.count(PendingTask.task_id)).where(
                    PendingTask.status.in_(("WAITING_DEPENDENCY", "READY", "PENDING", "RETRY_SCHEDULED", "IN_PROGRESS"))
                )
            )
        ).scalar_one()

        failed_operations_open = (
            await uow.session.execute(
                select(func.count(RecoveryLog.recovery_id)).where(
                    RecoveryLog.outcome.in_(("IN_PROGRESS", "UNRESOLVED_HUMAN"))
                )
            )
        ).scalar_one()

        escalation_alerts_open = (
            await uow.session.execute(
                select(func.count(EscalationEvent.escalation_id)).where(EscalationEvent.status != "RESOLVED")
            )
        ).scalar_one()

        needs_attention_rows = (
            await uow.session.execute(
                select(PatientJourney)
                .where(
                    PatientJourney.closed_at.is_(None),
                    (PatientJourney.needs_human.is_(True))
                    | (PatientJourney.state.in_(("INTERRUPTED", "SERVICE_UNAVAILABLE", "PENDING_VERIFICATION", "ESCALATED", "HUMAN_REVIEW_REQUIRED"))),
                )
                .order_by(PatientJourney.updated_at.desc())
                .limit(20)
            )
        ).scalars().all()

        recent_events = (
            await uow.session.execute(
                select(JourneyEvent).order_by(JourneyEvent.created_at.desc()).limit(25)
            )
        ).scalars().all()

        return {
            "kpis": {
                "active_journeys": int(active_journeys or 0),
                "recovered_today": int(recovered_today or 0),
                "pending_actions": int(pending_actions or 0),
                "failed_operations_open": int(failed_operations_open or 0),
                "escalation_alerts_open": int(escalation_alerts_open or 0),
            },
            "needs_attention": [
                {
                    "journey_id": str(j.journey_id),
                    "journey_code": j.journey_code,
                    "patient_id": j.patient_id,
                    "state": j.state,
                    "needs_human": j.needs_human,
                    "updated_at": j.updated_at.isoformat(),
                }
                for j in needs_attention_rows
            ],
            "recent_activity": [
                {
                    "event_id": e.event_id,
                    "journey_id": str(e.journey_id),
                    "seq": e.seq,
                    "event_type": e.event_type,
                    "from_state": e.from_state,
                    "to_state": e.to_state,
                    "actor_type": e.actor_type,
                    "created_at": e.created_at.isoformat(),
                }
                for e in recent_events
            ],
        }
