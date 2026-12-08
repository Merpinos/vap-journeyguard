from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app.journeyguard.deps.auth import Actor, require_roles
from app.journeyguard.deps.services import get_report_service
from app.journeyguard.schemas.reports import FollowUpRequestIn
from app.journeyguard.services.report_service import ReportService

router = APIRouter(prefix="/api/jg/v1", tags=["journeyguard"])


@router.get("/journeys/{journey_id}/reports")
async def list_reports(
    journey_id: UUID,
    actor: Actor = Depends(require_roles("patient", "caregiver", "staff", "admin", "voice_agent", "judge")),
    svc: ReportService = Depends(get_report_service),
):
    return await svc.get_reports(journey_id, actor)


@router.post("/journeys/{journey_id}/follow-ups")
async def request_follow_up(
    journey_id: UUID,
    body: FollowUpRequestIn,
    response: Response,
    actor: Actor = Depends(require_roles("patient", "voice_agent", "staff")),
    svc: ReportService = Depends(get_report_service),
):
    data, code = await svc.request_follow_up(
        journey_id,
        report_id=body.report_id,
        doctor_id=body.doctor_id,
        test_name=body.test_name or "CBC",
        actor=actor,
    )
    response.status_code = code
    return data
