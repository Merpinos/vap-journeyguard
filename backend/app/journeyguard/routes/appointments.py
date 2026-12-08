from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app.journeyguard.deps.auth import Actor, assert_journey_access, require_roles
from app.journeyguard.deps.services import get_booking_service, get_uow_factory
from app.journeyguard.schemas.appointments import BookAppointmentIn
from app.journeyguard.schemas.errors import NotFound
from app.journeyguard.services.booking_service import BookCommand, BookingService
from app.journeyguard.uow import UnitOfWorkFactory

router = APIRouter(prefix="/api/jg/v1", tags=["journeyguard"])


@router.post("/journeys/{journey_id}/appointments")
async def book_appointment(
    journey_id: UUID,
    body: BookAppointmentIn,
    response: Response,
    actor: Actor = Depends(require_roles("patient", "caregiver", "voice_agent", "staff")),
    svc: BookingService = Depends(get_booking_service),
):
    result = await svc.request_booking(
        journey_id,
        actor,
        BookCommand(
            doctor_id=body.doctor_id,
            slot_id=body.slot_id,
            kind=body.kind,
            slot_start=body.slot_start,
            report_id=body.report_id,
        ),
    )
    if result.duplicate:
        response.status_code = 200
    else:
        response.status_code = {"CONFIRMED": 201}.get(result.status, 202)
    return result.to_response()


@router.get("/appointment-requests/{request_id}")
async def get_appointment_request(
    request_id: UUID,
    actor: Actor = Depends(require_roles("patient", "caregiver", "voice_agent", "staff", "admin", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
):
    async with uow_factory() as uow:
        req = await uow.requests.get(request_id)
        if req is None:
            raise NotFound("Appointment request not found")
        j = await uow.journeys.get(req.journey_id)
        assert j is not None
        assert_journey_access(actor, j)
        return {
            "request_id": str(req.request_id),
            "journey_id": str(req.journey_id),
            "kind": req.kind,
            "doctor_id": req.doctor_id,
            "slot_id": req.slot_id,
            "status": req.status,
            "verified": req.verified,
            "hospital_appointment_id": req.hospital_appointment_id,
            "verification_source": req.verification_source,
            "attempt_count": req.attempt_count,
            "last_error_code": req.last_error_code,
            "verified_at": req.verified_at.isoformat() if req.verified_at else None,
        }


@router.post("/appointment-requests/{request_id}/verify")
async def verify_appointment_request(
    request_id: UUID,
    actor: Actor = Depends(require_roles("staff", "system", "voice_agent")),
    svc: BookingService = Depends(get_booking_service),
):
    result = await svc.verify_request(request_id, actor)
    return result.to_response()


@router.post("/appointment-requests/{request_id}/retry", status_code=202)
async def retry_appointment_request(
    request_id: UUID,
    actor: Actor = Depends(require_roles("staff", "judge")),
    svc: BookingService = Depends(get_booking_service),
):
    return await svc.trigger_retry_now(request_id, actor)


@router.post("/appointment-requests/{request_id}/cancel")
async def cancel_appointment_request(
    request_id: UUID,
    actor: Actor = Depends(require_roles("patient", "voice_agent", "staff")),
    svc: BookingService = Depends(get_booking_service),
):
    return await svc.cancel_request(request_id, actor)
