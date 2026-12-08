import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import asyncpg

from app.journeyguard.config import settings


def _asyncpg_dsn(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+asyncpg://", "postgresql://")


IST = timezone(timedelta(hours=5, minutes=30))
# OPD runs Monday–Saturday (see KB-POLICY-HOURS): two morning and two afternoon slots per doctor.
ROLLING_SLOT_TIMES = ((10, 0), (11, 30), (14, 30), (16, 0))


async def ensure_rolling_slots(days: int = 7) -> int:
    """Keep the mock hospital bookable on any demo date.

    The seed file pins slots to fixed December dates, which go stale. For each doctor and each OPD day
    in the next `days` days that has no slots yet, add four OPEN slots. Existing slots are never touched,
    so fixture slot ids used by tests and the demo script stay as they are.
    """
    conn = await asyncpg.connect(_asyncpg_dsn(settings.ADMIN_DATABASE_URL))
    try:
        doctors = [r["doctor_id"] for r in await conn.fetch("SELECT doctor_id FROM mock_hospital.doctors")]
        existing = {
            (r["doctor_id"], r["d"])
            for r in await conn.fetch(
                "SELECT DISTINCT doctor_id, (starts_at AT TIME ZONE 'Asia/Kolkata')::date AS d FROM mock_hospital.slots"
            )
        }
        today = datetime.now(IST).date()
        rows = []
        for offset in range(days + 1):
            day = today + timedelta(days=offset)
            if day.weekday() == 6:  # Sunday: OPD closed
                continue
            for doc in doctors:
                if (doc, day) in existing:
                    continue
                for hh, mm in ROLLING_SLOT_TIMES:
                    starts = datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)
                    rows.append((f"SLOT-{doc[4:]}-{day:%m%d}-{hh:02d}{mm:02d}", doc, starts))
        if rows:
            await conn.executemany(
                "INSERT INTO mock_hospital.slots (slot_id, doctor_id, starts_at, status) "
                "VALUES ($1, $2, $3, 'OPEN') ON CONFLICT (slot_id) DO NOTHING",
                rows,
            )
        return len(rows)
    finally:
        await conn.close()


async def run_seed() -> None:
    sql_path = Path(__file__).resolve().parents[2] / "seed" / "jg_seed.sql"
    sql_text = sql_path.read_text(encoding="utf-8")
    conn = await asyncpg.connect(_asyncpg_dsn(settings.ADMIN_DATABASE_URL))
    try:
        for stmt in [s.strip() for s in sql_text.split(";") if s.strip()]:
            await conn.execute(stmt)
    finally:
        await conn.close()
    await ensure_rolling_slots()


if __name__ == "__main__":
    asyncio.run(run_seed())
    print("Mock hospital & synthetic demo seed applied.")
