from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.journeyguard.models import MockFaultConfig, MockRequestLog


async def get_fault(session: AsyncSession, service: str) -> MockFaultConfig:
    row = (
        await session.execute(select(MockFaultConfig).where(MockFaultConfig.service == service))
    ).scalar_one_or_none()
    if row is None:
        row = MockFaultConfig(service=service, mode="NONE", delay_ms=0)
        session.add(row)
        await session.flush()
    return row


async def set_fault(
    session: AsyncSession,
    service: str,
    mode: str,
    delay_ms: int = 0,
    run_id: UUID | None = None,
) -> MockFaultConfig:
    row = await get_fault(session, service)
    row.mode = mode
    row.delay_ms = delay_ms
    row.run_id = run_id
    row.updated_at = datetime.now(timezone.utc)
    await session.flush()
    return row


async def log_request(
    session: AsyncSession,
    service: str,
    method: str,
    client_ref: str | None,
    http_status: int,
    outcome: str,
) -> None:
    session.add(
        MockRequestLog(
            service=service,
            method=method,
            client_ref=client_ref,
            http_status=http_status,
            outcome=outcome,
        )
    )
    await session.flush()
