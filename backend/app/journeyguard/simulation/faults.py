from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.journeyguard.models import MockFaultConfig, MockLabReport
from app.mock_hospital.faults import set_fault

FAULT_TYPE_TO_MODE: dict[str, tuple[str, str]] = {
    "HOSPITAL_UNAVAILABLE": ("appointments", "UNAVAILABLE"),
    "HOSPITAL_RESPONSE_LOST": ("appointments", "RESPONSE_LOST"),
    "HOSPITAL_SLOW": ("appointments", "SLOW"),
}


async def apply_fault(
    sim_session: AsyncSession,
    fault_type: str,
    run_id: UUID,
    params: dict | None = None,
) -> dict:
    params = params or {}
    if fault_type in FAULT_TYPE_TO_MODE:
        service, mode = FAULT_TYPE_TO_MODE[fault_type]
        delay_ms = int(params.get("delay_ms", 600 if mode in ("RESPONSE_LOST", "SLOW") else 0))
        row = await set_fault(sim_session, service, mode, delay_ms=delay_ms, run_id=run_id)
        return {"service": row.service, "mode": row.mode, "delay_ms": row.delay_ms}

    if fault_type == "LAB_REPORT_DELAY":
        report_id = str(params.get("report_id", "LAB-3001"))
        rep = (
            await sim_session.execute(select(MockLabReport).where(MockLabReport.report_id == report_id))
        ).scalar_one_or_none()
        if rep is not None:
            rep.status = "PENDING"
            rep.ready_at = None
            await sim_session.flush()
        return {"service": "lab", "report_id": report_id, "mode": "PENDING"}

    raise ValueError(f"Unsupported fault_type: {fault_type}")


async def clear_fault(sim_session: AsyncSession, fault_type: str, params: dict | None = None) -> None:
    params = params or {}
    if fault_type in FAULT_TYPE_TO_MODE:
        service, _ = FAULT_TYPE_TO_MODE[fault_type]
        await set_fault(sim_session, service, "NONE", delay_ms=0, run_id=None)
    elif fault_type == "LAB_REPORT_DELAY":
        report_id = str(params.get("report_id", "LAB-3001"))
        rep = (
            await sim_session.execute(select(MockLabReport).where(MockLabReport.report_id == report_id))
        ).scalar_one_or_none()
        if rep is not None:
            rep.status = "READY"
            rep.ready_at = datetime.now(timezone.utc)
            await sim_session.flush()


async def list_active_fault_configs(sim_session: AsyncSession) -> list[MockFaultConfig]:
    return list((await sim_session.execute(select(MockFaultConfig))).scalars().all())
