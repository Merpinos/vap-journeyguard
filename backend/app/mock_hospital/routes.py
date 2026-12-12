import asyncio
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.journeyguard.config import settings
from app.journeyguard.models import (
    MockAppointment,
    MockDoctor,
    MockFaultConfig,
    MockLabReport,
    MockRequestLog,
    MockSlot,
)
from app.mock_hospital.faults import get_fault, log_request, set_fault
from app.mock_hospital.webhooks import send_report_ready_webhook

router = APIRouter(prefix="/mock-hospital/v1", tags=["mock_hospital"])

_sim_engine = create_async_engine(settings.SIM_DATABASE_URL, poolclass=NullPool)
_sim_session_factory = async_sessionmaker(_sim_engine, expire_on_commit=False)


async def get_mock_session():
    async with _sim_session_factory() as session:
        yield session


class CreateMockAppointmentIn(BaseModel):
    patient_id: str
    doctor_id: str
    slot_id: str


class FaultSetIn(BaseModel):
    service: str = "appointments"
    mode: str = "NONE"
    delay_ms: int = 0
    run_id: UUID | None = None


class ReleaseReportIn(BaseModel):
    report_id: str = "LAB-3001"
    callback_url: str | None = None
    event_id: str | None = None


class VisitCompletedIn(BaseModel):
    appointment_id: str
    patient_id: str = "PAT-1001"
    report_id: str = "LAB-3001"
    test_name: str = "CBC"


class ResetMockIn(BaseModel):
    patient_id: str = "PAT-1001"


async def _find_by_client_ref(session: AsyncSession, client_ref: str) -> MockAppointment | None:
    return (
        await session.execute(select(MockAppointment).where(MockAppointment.client_ref == client_ref))
    ).scalar_one_or_none()


async def _idempotent_replay(session: AsyncSession, existing: MockAppointment, idempotency_key: str) -> JSONResponse:
    doc = (
        await session.execute(select(MockDoctor).where(MockDoctor.doctor_id == existing.doctor_id))
    ).scalar_one()
    slot = (
        await session.execute(select(MockSlot).where(MockSlot.slot_id == existing.slot_id))
    ).scalar_one()
    await log_request(session, "appointments", "POST", idempotency_key, 200, "IDEMPOTENT_REPLAY")
    await session.commit()
    return JSONResponse(
        status_code=200,
        content={
            "appointment_id": existing.appointment_id,
            "client_ref": existing.client_ref,
            "patient_id": existing.patient_id,
            "doctor_id": existing.doctor_id,
            "doctor_name": doc.name,
            "department": doc.department,
            "slot_id": existing.slot_id,
            "starts_at": slot.starts_at.isoformat(),
            "status": existing.status,
        },
    )


async def _slot_taken(session: AsyncSession, idempotency_key: str) -> JSONResponse:
    await log_request(session, "appointments", "POST", idempotency_key, 409, "SLOT_TAKEN")
    await session.commit()
    return JSONResponse(status_code=409, content={"detail": "Slot already booked", "code": "SLOT_TAKEN"})


async def _commit_or_conflict(session: AsyncSession, idempotency_key: str) -> JSONResponse | None:
    """Commit a new booking. If a racing request won the slot (unique index on confirmed slot) or the
    same key (unique client_ref), answer like a real hospital would: replay or 409, never a 500."""
    try:
        await session.commit()
        return None
    except IntegrityError:
        await session.rollback()
    same_key = await _find_by_client_ref(session, idempotency_key)
    if same_key is not None:
        return await _idempotent_replay(session, same_key, idempotency_key)
    return await _slot_taken(session, idempotency_key)


@router.get("/slots")
async def list_slots(
    doctor_id: str | None = None,
    session: AsyncSession = Depends(get_mock_session),
) -> dict[str, Any]:
    stmt = (
        select(MockSlot, MockDoctor)
        .join(MockDoctor, MockSlot.doctor_id == MockDoctor.doctor_id)
        .order_by(MockSlot.starts_at)
    )
    if doctor_id:
        stmt = stmt.where(MockSlot.doctor_id == doctor_id)
    rows = (await session.execute(stmt)).all()
    return {
        "slots": [
            {
                "slot_id": slot.slot_id,
                "doctor_id": slot.doctor_id,
                "doctor_name": doc.name,
                "department": doc.department,
                "starts_at": slot.starts_at.isoformat(),
                "status": slot.status,
            }
            for slot, doc in rows
        ]
    }


@router.post("/appointments")
async def create_appointment(
    body: CreateMockAppointmentIn,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_mock_session),
):
    if not idempotency_key:
        raise HTTPException(status_code=400, detail="Idempotency-Key header is required")

    fault = await get_fault(session, "appointments")
    if fault.mode == "UNAVAILABLE":
        await log_request(session, "appointments", "POST", idempotency_key, 503, "UNAVAILABLE")
        await session.commit()
        return JSONResponse(status_code=503, content={"detail": "Hospital appointments API unavailable"})

    # Hospital-side idempotency (Layer L3): check existing by client_ref
    existing = (
        await session.execute(
            select(MockAppointment).where(MockAppointment.client_ref == idempotency_key)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return await _idempotent_replay(session, existing, idempotency_key)

    slot = (
        await session.execute(
            select(MockSlot).where(MockSlot.slot_id == body.slot_id).with_for_update()
        )
    ).scalar_one_or_none()
    if slot is None:
        await log_request(session, "appointments", "POST", idempotency_key, 404, "SLOT_NOT_FOUND")
        await session.commit()
        return JSONResponse(status_code=404, content={"detail": "Slot not found", "code": "SLOT_NOT_FOUND"})
    if slot.doctor_id != body.doctor_id:
        # A slot belongs to one doctor: booking it under another would put two patients with one doctor.
        await log_request(session, "appointments", "POST", idempotency_key, 422, "SLOT_DOCTOR_MISMATCH")
        await session.commit()
        return JSONResponse(
            status_code=422,
            content={"detail": "This slot belongs to another doctor", "code": "SLOT_DOCTOR_MISMATCH"},
        )
    if slot.status != "OPEN":
        # A concurrent request with the same key may have booked this slot while we waited for the lock.
        same_key = await _find_by_client_ref(session, idempotency_key)
        if same_key is not None:
            return await _idempotent_replay(session, same_key, idempotency_key)
        return await _slot_taken(session, idempotency_key)

    doc = (
        await session.execute(select(MockDoctor).where(MockDoctor.doctor_id == body.doctor_id))
    ).scalar_one_or_none()
    if doc is None:
        await log_request(session, "appointments", "POST", idempotency_key, 404, "DOCTOR_NOT_FOUND")
        await session.commit()
        return JSONResponse(status_code=404, content={"detail": "Doctor not found", "code": "DOCTOR_NOT_FOUND"})

    appt_id = f"APT-{uuid4().hex[:6].upper()}"
    appt = MockAppointment(
        appointment_id=appt_id,
        client_ref=idempotency_key,
        patient_id=body.patient_id,
        doctor_id=body.doctor_id,
        slot_id=body.slot_id,
        status="CONFIRMED",
    )
    slot.status = "BOOKED"
    session.add(appt)

    if fault.mode == "RESPONSE_LOST":
        await log_request(session, "appointments", "POST", idempotency_key, 504, "RESPONSE_LOST_AFTER_COMMIT")
        conflict = await _commit_or_conflict(session, idempotency_key)
        if conflict is not None:
            return conflict
        delay_s = (fault.delay_ms / 1000.0) if fault.delay_ms > 0 else (settings.JG_HOSPITAL_TIMEOUT_S + 0.5)
        await asyncio.sleep(delay_s)
        return JSONResponse(status_code=504, content={"detail": "Response lost after commit"})

    await log_request(session, "appointments", "POST", idempotency_key, 201, "CREATED")
    conflict = await _commit_or_conflict(session, idempotency_key)
    if conflict is not None:
        return conflict

    if fault.mode == "SLOW":
        delay_s = (fault.delay_ms / 1000.0) if fault.delay_ms > 0 else (settings.JG_HOSPITAL_TIMEOUT_S + 0.5)
        await asyncio.sleep(delay_s)

    return JSONResponse(
        status_code=201,
        content={
            "appointment_id": appt.appointment_id,
            "client_ref": appt.client_ref,
            "patient_id": appt.patient_id,
            "doctor_id": appt.doctor_id,
            "doctor_name": doc.name,
            "department": doc.department,
            "slot_id": appt.slot_id,
            "starts_at": slot.starts_at.isoformat(),
            "status": appt.status,
        },
    )


@router.get("/appointments")
async def lookup_appointment(
    client_ref: str = Query(...),
    session: AsyncSession = Depends(get_mock_session),
):
    fault = await get_fault(session, "appointments")
    if fault.mode == "UNAVAILABLE":
        await log_request(session, "appointments", "GET", client_ref, 503, "UNAVAILABLE")
        await session.commit()
        return JSONResponse(status_code=503, content={"detail": "Hospital lookup unavailable"})

    appt = (
        await session.execute(
            select(MockAppointment).where(MockAppointment.client_ref == client_ref)
        )
    ).scalar_one_or_none()
    if appt is None:
        await log_request(session, "appointments", "GET", client_ref, 404, "NOT_FOUND")
        await session.commit()
        return JSONResponse(status_code=404, content={"detail": "Not found"})

    doc = (
        await session.execute(select(MockDoctor).where(MockDoctor.doctor_id == appt.doctor_id))
    ).scalar_one()
    slot = (
        await session.execute(select(MockSlot).where(MockSlot.slot_id == appt.slot_id))
    ).scalar_one()
    await log_request(session, "appointments", "GET", client_ref, 200, "FOUND")
    await session.commit()
    return {
        "appointment_id": appt.appointment_id,
        "client_ref": appt.client_ref,
        "patient_id": appt.patient_id,
        "doctor_id": appt.doctor_id,
        "doctor_name": doc.name,
        "department": doc.department,
        "slot_id": appt.slot_id,
        "starts_at": slot.starts_at.isoformat(),
        "status": appt.status,
    }


@router.post("/appointments/{appointment_id}/cancel")
async def cancel_appointment(
    appointment_id: str,
    session: AsyncSession = Depends(get_mock_session),
):
    appt = (
        await session.execute(
            select(MockAppointment).where(MockAppointment.appointment_id == appointment_id).with_for_update()
        )
    ).scalar_one_or_none()
    if appt is None:
        return JSONResponse(status_code=404, content={"detail": "Appointment not found"})
    appt.status = "CANCELLED"
    await session.execute(
        update(MockSlot).where(MockSlot.slot_id == appt.slot_id).values(status="OPEN")
    )
    await log_request(session, "appointments", "POST", appt.client_ref, 200, "CANCELLED")
    await session.commit()
    return {"appointment_id": appt.appointment_id, "status": "CANCELLED"}


@router.get("/lab-reports/{report_id}")
async def get_lab_report(
    report_id: str,
    session: AsyncSession = Depends(get_mock_session),
):
    fault = await get_fault(session, "lab")
    if fault.mode == "UNAVAILABLE":
        await log_request(session, "lab", "GET", report_id, 503, "UNAVAILABLE")
        await session.commit()
        return JSONResponse(status_code=503, content={"detail": "Lab service unavailable"})

    rep = (
        await session.execute(select(MockLabReport).where(MockLabReport.report_id == report_id))
    ).scalar_one_or_none()
    if rep is None:
        await log_request(session, "lab", "GET", report_id, 404, "NOT_FOUND")
        await session.commit()
        return JSONResponse(status_code=404, content={"detail": "Lab report not found"})

    await log_request(session, "lab", "GET", report_id, 200, rep.status)
    await session.commit()
    return {
        "report_id": rep.report_id,
        "patient_id": rep.patient_id,
        "test_name": rep.test_name,
        "status": rep.status,
        "ready_at": rep.ready_at.isoformat() if rep.ready_at else None,
    }


@router.post("/admin/faults")
async def admin_set_fault(
    body: FaultSetIn,
    session: AsyncSession = Depends(get_mock_session),
):
    row = await set_fault(session, body.service, body.mode, body.delay_ms, body.run_id)
    await session.commit()
    return {
        "service": row.service,
        "mode": row.mode,
        "delay_ms": row.delay_ms,
        "run_id": str(row.run_id) if row.run_id else None,
    }


@router.post("/admin/release-report")
async def admin_release_report(
    body: ReleaseReportIn,
    session: AsyncSession = Depends(get_mock_session),
):
    rep = (
        await session.execute(select(MockLabReport).where(MockLabReport.report_id == body.report_id))
    ).scalar_one_or_none()
    if rep is None:
        return JSONResponse(status_code=404, content={"detail": "Lab report not found"})
    rep.status = "READY"
    rep.ready_at = datetime.now(timezone.utc)
    await set_fault(session, "lab", "NONE", 0, None)
    await session.commit()

    webhook_status = None
    if body.callback_url:
        ev_id = body.event_id or f"evt-{uuid4().hex[:12]}"
        resp = await send_report_ready_webhook(
            callback_url=body.callback_url,
            event_id=ev_id,
            report_id=rep.report_id,
            status="READY",
            secret=settings.JG_WEBHOOK_HMAC_SECRET,
        )
        webhook_status = resp.status_code

    return {
        "report_id": rep.report_id,
        "status": rep.status,
        "ready_at": rep.ready_at.isoformat(),
        "webhook_status": webhook_status,
    }


@router.post("/admin/hold-report")
async def admin_hold_report(
    report_id: str = "LAB-3001",
    session: AsyncSession = Depends(get_mock_session),
):
    rep = (
        await session.execute(select(MockLabReport).where(MockLabReport.report_id == report_id))
    ).scalar_one_or_none()
    if rep is None:
        return JSONResponse(status_code=404, content={"detail": "Lab report not found"})
    rep.status = "PENDING"
    rep.ready_at = None
    await session.commit()
    return {"report_id": rep.report_id, "status": "PENDING"}


@router.post("/admin/visit-completed")
async def admin_visit_completed(body: VisitCompletedIn):
    return {
        "appointment_id": body.appointment_id,
        "patient_id": body.patient_id,
        "report_id": body.report_id,
        "test_name": body.test_name,
        "visit_status": "COMPLETED",
    }


@router.post("/admin/reset")
async def admin_reset(
    body: ResetMockIn,
    session: AsyncSession = Depends(get_mock_session),
):
    appts = (
        await session.execute(
            select(MockAppointment).where(MockAppointment.patient_id == body.patient_id)
        )
    ).scalars().all()
    slot_ids = [a.slot_id for a in appts]
    if slot_ids:
        await session.execute(
            update(MockSlot).where(MockSlot.slot_id.in_(slot_ids)).values(status="OPEN")
        )
    await session.execute(
        delete(MockAppointment).where(MockAppointment.patient_id == body.patient_id)
    )
    await session.execute(
        update(MockLabReport)
        .where(MockLabReport.patient_id == body.patient_id)
        .values(status="PENDING", ready_at=None)
    )
    await session.execute(
        update(MockFaultConfig).values(mode="NONE", delay_ms=0, run_id=None)
    )
    await session.execute(delete(MockRequestLog))
    await session.commit()
    return {"reset": True, "patient_id": body.patient_id}
