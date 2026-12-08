"""Get the database ready for the three PS-01 demo journeys. Safe to run before every rehearsal.

1. Adds the standard OPD slots (10:00, 11:30, 14:30, 16:00 IST) for the next few OPD days wherever a doctor
   has no slot at that time, so "tomorrow morning" requests have real availability on any demo date.
2. Cancels bookings left by earlier rehearsals (demo patients only; seed patients are not touched).
3. Makes sure the returning demo patient exists and has one confirmed cardiology appointment on the next
   OPD day, which Journey 2 then reschedules.

Needs Postgres, Redis and the API on :8000 (as for the demo itself):

    PYTHONPATH=. .venv/Scripts/python.exe scripts/prepare_demo.py
"""

import asyncio
from datetime import datetime, timedelta
from pathlib import Path
import sys

import asyncpg
import httpx
from httpx import ASGITransport

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.journeyguard.config import settings  # noqa: E402
from app.journeyguard.deps.auth import issue_token  # noqa: E402
from app.main import create_app  # noqa: E402
from app.mock_hospital.seed import IST, ROLLING_SLOT_TIMES, _asyncpg_dsn  # noqa: E402
from scripts.run_conversation_eval import API, release_bookings  # noqa: E402

RETURNING = {"full_name": "Kabir Mehta", "phone": "9812345678"}
# Names used by the console's demo journeys (frontend/app/journeyguard/voice/page.tsx).
DEMO_NAMES = ("Kabir Mehta", "Neha Gupta")
CARDIOLOGY_DOCTOR = "DOC-200"


def next_opd_day(start: datetime, min_days: int) -> datetime:
    day = start + timedelta(days=min_days)
    return day + timedelta(days=1) if day.weekday() == 6 else day


async def top_up_slots(conn: asyncpg.Connection, days: int = 5) -> int:
    doctors = [r["doctor_id"] for r in await conn.fetch("SELECT doctor_id FROM mock_hospital.doctors")]
    taken = {
        (r["doctor_id"], r["local"].replace(tzinfo=None))
        for r in await conn.fetch(
            "SELECT doctor_id, (starts_at AT TIME ZONE 'Asia/Kolkata') AS local FROM mock_hospital.slots"
        )
    }
    today = datetime.now(IST)
    rows = []
    for offset in range(days + 1):
        day = (today + timedelta(days=offset)).date()
        if day.weekday() == 6:
            continue
        for doc in doctors:
            for hh, mm in ROLLING_SLOT_TIMES:
                local = datetime(day.year, day.month, day.day, hh, mm)
                if (doc, local) in taken or local.replace(tzinfo=IST) <= today:
                    continue
                rows.append((f"SLOT-{doc[4:]}-{day:%m%d}-{hh:02d}{mm:02d}", doc, local.replace(tzinfo=IST)))
    if rows:
        await conn.executemany(
            "INSERT INTO mock_hospital.slots (slot_id, doctor_id, starts_at, status) VALUES ($1, $2, $3, 'OPEN') "
            "ON CONFLICT (slot_id) DO NOTHING",
            rows,
        )
    return len(rows)


async def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    conn = await asyncpg.connect(_asyncpg_dsn(settings.ADMIN_DATABASE_URL))
    try:
        added = await top_up_slots(conn)
        demo_pids = [
            r["patient_id"]
            for r in await conn.fetch("SELECT patient_id FROM public.patients WHERE full_name = ANY($1::text[])", list(DEMO_NAMES))
        ]
    finally:
        await conn.close()
    print(f"Slots added for upcoming OPD days: {added}")

    staff = {"Authorization": f"Bearer {issue_token(sub='demo-prep', role='staff', identity_verified=True)}"}
    async with httpx.AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://demo", timeout=60) as c:
        await release_bookings(c, staff, demo_pids)
        print(f"Released bookings of {len(demo_pids)} earlier demo patient record(s)")

        # A fresh record each run: verification looks the caller up by phone and uses the newest match.
        reg = await c.post(f"{API}/patients/register", json={**RETURNING, "language": "en"}, headers=staff)
        reg.raise_for_status()
        journey_id = reg.json()["journey_id"]

        now = datetime.now(IST)
        day = next_opd_day(now, 1).strftime("%Y-%m-%d")
        slots = (await c.get(f"{API}/slots", params={"doctor_id": CARDIOLOGY_DOCTOR, "only_open": "true"}, headers=staff)).json()["slots"]
        morning = sorted(
            (s for s in slots if s.get("date_ist") == day and str(s.get("time_24h")) < "12:00"),
            key=lambda s: s["starts_at"],
        )
        if not morning:
            sys.exit(f"No open cardiology morning slot on {day}; check the mock hospital slots.")
        b = await c.post(
            f"{API}/journeys/{journey_id}/appointments",
            json={"doctor_id": CARDIOLOGY_DOCTOR, "slot_id": morning[0]["slot_id"]},
            headers=staff,
        )
        if b.status_code >= 400 or not b.json().get("verified"):
            sys.exit(f"Could not book the returning demo patient ({b.status_code}): {b.text[:300]}")
        print(f"Returning patient {RETURNING['full_name']} ({RETURNING['phone']}): "
              f"cardiology with {morning[0]['doctor_name']}, {morning[0]['display_time_ist']}")

    move_to = next_opd_day(now, 3).strftime("%A")
    print(
        "\nReady. In /journeyguard/voice open 'Demo Shortcuts' and run:\n"
        "  Journey 1  new patient Neha Gupta registers and books cardiology (next OPD day, morning)\n"
        f"  Journey 2  Kabir Mehta verifies, moves the appointment to {move_to} afternoon, asks how to prepare\n"
        "  Journey 3  Hinglish routine request, then chest pain -> escalation on /journeyguard/staff\n"
    )


if __name__ == "__main__":
    asyncio.run(main())
