"""Front-desk console views: the patient directory, the appointment book, today's OPD queue and call analytics.

Read-only views for staff, built from the records JourneyGuard already keeps: patients, journeys, the
appointment-request ledger (an appointment counts as booked only once the hospital has verified it) and
the saved AI receptionist calls. Doctors and open slots come from the hospital through its gateway.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
import json
from statistics import median
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text

from app.journeyguard.deps.auth import Actor, require_roles
from app.journeyguard.deps.services import get_gateway, get_uow_factory
from app.journeyguard.gateways.hospital_gateway import HospitalGateway
from app.journeyguard.simulation.lab_records import SQL_NOT_SIM_PATIENT, is_sim_slot
from app.journeyguard.uow import UnitOfWorkFactory

router = APIRouter(prefix="/api/jg/v1/console", tags=["console"])

IST = timezone(timedelta(hours=5, minutes=30))
CONSULT_MINUTES = 30  # one OPD slot

# Where a call came from, by its session id.
CHANNELS = (("web-", "Web call page"), ("phone-", "Phone line"), ("eval-", "Evaluation run"))
CONSOLE_CHANNEL = "Staff console"

# A patient still in one of these states is waiting on the front desk.
NEEDS_PERSON_STATES = ("ESCALATED", "HUMAN_REVIEW_REQUIRED", "INTERRUPTED", "SERVICE_UNAVAILABLE", "PENDING_VERIFICATION")


def mask_phone(phone: str | None) -> str | None:
    """+91 98••• ••678: enough for staff to recognise a caller in a list without exposing the number."""
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())[-10:]
    if len(digits) != 10:
        return None
    return f"+91 {digits[:2]}••• ••{digits[-3:]}"


def channel_of(session_id: str) -> str:
    return next((label for prefix, label in CHANNELS if session_id.startswith(prefix)), CONSOLE_CHANNEL)


def _ist_day_bounds(day: date, days: int = 1) -> tuple[datetime, datetime]:
    start = datetime(day.year, day.month, day.day, tzinfo=IST)
    return start, start + timedelta(days=days)


def _today_ist() -> date:
    return datetime.now(IST).date()


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None


async def _doctors_and_slots(gateway: HospitalGateway) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Doctors and their slots, from the hospital. Empty lists if the hospital cannot be reached."""
    try:
        slots = [s for s in await gateway.list_slots(doctor_id=None) if not is_sim_slot(s)]
    except Exception:
        return [], []
    doctors: dict[str, dict[str, Any]] = {}
    for s in slots:
        doctors.setdefault(
            str(s.get("doctor_id")),
            {"doctor_id": str(s.get("doctor_id")), "name": s.get("doctor_name"), "department": s.get("department")},
        )
    return sorted(doctors.values(), key=lambda d: d["doctor_id"]), slots


# --------------------------------------------------------------------------------------- patients


@router.get("/patients")
async def patient_directory(
    q: str = Query(default="", max_length=80),
    status: Literal["all", "needs_person", "upcoming", "new", "called"] = "all",
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: Actor = Depends(require_roles("staff", "admin")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    """Patients with their latest journey, next verified appointment and how often they have called.
    Search matches name, patient ID, journey code or the last four digits of the phone number."""
    term = q.strip()
    filters = {
        "all": "TRUE",
        "needs_person": "(j.needs_human OR j.state = ANY(:needs_states))",
        "upcoming": "nxt.slot_start IS NOT NULL",
        "new": "j.opened_at >= now() - interval '7 days'",
        "called": "EXISTS (SELECT 1 FROM journeyguard.voice_calls v WHERE v.patient_id = p.patient_id)",
    }[status]
    order = (
        "(SELECT max(v.last_activity_at) FROM journeyguard.voice_calls v WHERE v.patient_id = p.patient_id) DESC"
        if status == "called"
        else "coalesce(j.updated_at, j.opened_at) DESC NULLS LAST"
    )
    where = f"""
        ({filters})
        AND p.patient_id {SQL_NOT_SIM_PATIENT}
        AND (:q = '' OR p.full_name ILIKE :like OR p.patient_id ILIKE :like OR j.journey_code ILIKE :like
             OR (length(:q) = 4 AND right(p.phone, 4) = :q))
    """
    base = f"""
        FROM public.patients p
        LEFT JOIN LATERAL (
            SELECT * FROM journeyguard.patient_journeys pj WHERE pj.patient_id = p.patient_id
            ORDER BY pj.opened_at DESC LIMIT 1
        ) j ON TRUE
        LEFT JOIN LATERAL (
            SELECT ar.slot_start, ar.doctor_id FROM journeyguard.appointment_requests ar
            WHERE ar.patient_id = p.patient_id AND ar.status = 'CONFIRMED' AND ar.verified AND ar.slot_start >= now()
            ORDER BY ar.slot_start LIMIT 1
        ) nxt ON TRUE
        WHERE {where}
    """
    params = {"q": term, "like": f"%{term}%", "needs_states": list(NEEDS_PERSON_STATES)}
    async with uow_factory() as uow:
        total = (await uow.session.execute(text(f"SELECT count(*) {base}"), params)).scalar_one()
        rows = (
            await uow.session.execute(
                text(
                    f"""
                    SELECT p.patient_id, p.full_name, p.phone, p.language,
                           j.journey_id, j.journey_code, j.state, j.needs_human, j.is_synthetic,
                           j.opened_at, j.updated_at, nxt.slot_start AS next_slot, nxt.doctor_id AS next_doctor_id,
                           (SELECT count(*) FROM journeyguard.voice_calls vc WHERE vc.patient_id = p.patient_id) AS calls,
                           (SELECT max(vc.last_activity_at) FROM journeyguard.voice_calls vc
                             WHERE vc.patient_id = p.patient_id) AS last_call_at
                    {base}
                    ORDER BY {order}, p.patient_id
                    LIMIT :limit OFFSET :offset
                    """
                ),
                {**params, "limit": limit, "offset": offset},
            )
        ).mappings().all()
    return {
        "total": int(total),
        "items": [
            {
                "patient_id": r["patient_id"],
                "full_name": r["full_name"],
                "phone_masked": mask_phone(r["phone"]),
                "language": r["language"],
                "journey_id": str(r["journey_id"]) if r["journey_id"] else None,
                "journey_code": r["journey_code"],
                "state": r["state"],
                "needs_human": bool(r["needs_human"]),
                "is_synthetic": bool(r["is_synthetic"]),
                "registered_at": _iso(r["opened_at"]),
                "last_activity_at": _iso(r["last_call_at"] or r["updated_at"]),
                "next_appointment": (
                    {"starts_at": _iso(r["next_slot"]), "doctor_id": r["next_doctor_id"]} if r["next_slot"] else None
                ),
                "calls": int(r["calls"] or 0),
            }
            for r in rows
        ],
    }


@router.get("/patients/{patient_id}/calls")
async def patient_calls(
    patient_id: str,
    actor: Actor = Depends(require_roles("staff", "admin")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    """This patient's AI receptionist calls, newest first, with what happened on each."""
    async with uow_factory() as uow:
        rows = (
            await uow.session.execute(
                text(
                    "SELECT session_key, call FROM journeyguard.voice_calls WHERE patient_id = :pid "
                    "ORDER BY last_activity_at DESC LIMIT 20"
                ),
                {"pid": patient_id},
            )
        ).all()
    items = []
    for sk, call in rows:
        call = call if isinstance(call, dict) else json.loads(call or "{}")
        items.append({
            "session_id": sk,
            "channel": channel_of(sk),
            "started_at": call.get("started_at"),
            "last_activity_at": call.get("last_activity_at"),
            "intent": call.get("intent"),
            "language": call.get("language"),
            "turn_count": len(call.get("turns") or []),
            "appointment": (call.get("extracted") or {}).get("appointment"),
            "handoff": (call.get("handoff") or {}).get("reason"),
            "escalation": (call.get("escalation") or {}).get("reason"),
            "last_caller_line": ((call.get("turns") or [{}])[-1] or {}).get("caller"),
        })
    return {"items": items}


# ----------------------------------------------------------------------------------- appointments


def _appointment_status(status: str, verified: bool) -> str:
    if status == "CONFIRMED" and verified:
        return "CONFIRMED"
    if status in ("CANCELLED",):
        return "CANCELLED"
    if status == "REJECTED":
        return "NOT_BOOKED"
    return "PENDING"


async def _appointments_between(uow: Any, start: datetime, end: datetime, doctor_id: str | None) -> list[dict[str, Any]]:
    rows = (
        await uow.session.execute(
            text(
                f"""
                SELECT ar.request_id, ar.patient_id, p.full_name, ar.doctor_id, ar.slot_id, ar.slot_start, ar.status,
                       ar.verified, ar.kind, ar.hospital_appointment_id, ar.created_at,
                       j.journey_id, j.journey_code, j.state AS journey_state
                FROM journeyguard.appointment_requests ar
                LEFT JOIN public.patients p ON p.patient_id = ar.patient_id
                LEFT JOIN journeyguard.patient_journeys j ON j.journey_id = ar.journey_id
                WHERE ar.slot_start >= :start AND ar.slot_start < :end AND ar.status <> 'REJECTED'
                  AND ar.patient_id {SQL_NOT_SIM_PATIENT}
                  AND (CAST(:doctor AS text) IS NULL OR ar.doctor_id = :doctor)
                ORDER BY ar.slot_start, ar.created_at
                """
            ),
            {"start": start, "end": end, "doctor": doctor_id},
        )
    ).mappings().all()
    seen: dict[str, dict[str, Any]] = {}
    for r in rows:
        item = {
            "request_id": str(r["request_id"]),
            "patient_id": r["patient_id"],
            "patient_name": r["full_name"],
            "doctor_id": r["doctor_id"],
            "slot_id": r["slot_id"],
            "starts_at": _iso(r["slot_start"]),
            "status": _appointment_status(str(r["status"]), bool(r["verified"])),
            "kind": r["kind"],
            "hospital_appointment_id": r["hospital_appointment_id"],
            "journey_id": str(r["journey_id"]) if r["journey_id"] else None,
            "journey_code": r["journey_code"],
            "journey_state": r["journey_state"],
        }
        # One line per patient and slot: a confirmed booking wins over an earlier cancelled attempt.
        key = f"{r['patient_id']}|{r['slot_id']}"
        if key not in seen or item["status"] == "CONFIRMED":
            seen[key] = item
    return list(seen.values())


@router.get("/appointments")
async def appointment_book(
    start: date | None = None,
    days: int = Query(default=7, ge=1, le=31),
    doctor_id: str | None = None,
    actor: Actor = Depends(require_roles("staff", "admin")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
    gateway: HospitalGateway = Depends(get_gateway),
) -> dict[str, Any]:
    """The appointment book for a range of days: every booking JourneyGuard handled (confirmed only once the
    hospital verified it), and each doctor's slots with whether they are still open."""
    first = start or _today_ist()
    lo, hi = _ist_day_bounds(first, days)
    doctors, slots = await _doctors_and_slots(gateway)
    async with uow_factory() as uow:
        appointments = await _appointments_between(uow, lo, hi, doctor_id)
    in_range = []
    for s in slots:
        try:
            at = datetime.fromisoformat(str(s.get("starts_at")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if lo <= at < hi and (doctor_id is None or str(s.get("doctor_id")) == doctor_id):
            in_range.append({
                "slot_id": s.get("slot_id"),
                "doctor_id": str(s.get("doctor_id")),
                "starts_at": at.isoformat(),
                "status": s.get("status"),
            })
    in_range.sort(key=lambda s: (s["starts_at"], s["doctor_id"]))
    return {
        "start": first.isoformat(),
        "days": days,
        "doctors": doctors,
        "slots": in_range,
        "appointments": appointments,
        "hospital_reachable": bool(doctors),
    }


@router.get("/queue")
async def opd_queue(
    day: date | None = None,
    actor: Actor = Depends(require_roles("staff", "admin")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
    gateway: HospitalGateway = Depends(get_gateway),
) -> dict[str, Any]:
    """Today's OPD queue for each doctor, from verified bookings: who has been seen, who is with the doctor
    now (by the slot clock) and who is waiting. A completed visit marks the patient as seen."""
    the_day = day or _today_ist()
    lo, hi = _ist_day_bounds(the_day)
    now = datetime.now(timezone.utc)
    doctors, _ = await _doctors_and_slots(gateway)
    async with uow_factory() as uow:
        booked = [a for a in await _appointments_between(uow, lo, hi, None) if a["status"] == "CONFIRMED"]
    by_doctor: dict[str, list[dict[str, Any]]] = {}
    for a in booked:
        at = datetime.fromisoformat(a["starts_at"])
        if a["journey_state"] in ("VISIT_COMPLETED", "REPORT_PENDING", "REPORT_READY", "FOLLOW_UP_DUE", "CLOSED"):
            stage = "SEEN"
        elif at <= now < at + timedelta(minutes=CONSULT_MINUTES):
            stage = "IN_CONSULTATION"
        elif at + timedelta(minutes=CONSULT_MINUTES) <= now:
            stage = "DUE"  # the slot has passed but no visit was recorded
        else:
            stage = "WAITING"
        by_doctor.setdefault(a["doctor_id"], []).append({**a, "stage": stage})
    queues = []
    for d in doctors or [{"doctor_id": k, "name": k, "department": None} for k in by_doctor]:
        items = by_doctor.get(d["doctor_id"], [])
        waiting = [i for i in items if i["stage"] == "WAITING"]
        for pos, item in enumerate(waiting, start=1):
            item["position"] = pos
            item["wait_minutes"] = max(0, round((datetime.fromisoformat(item["starts_at"]) - now).total_seconds() / 60))
        queues.append({
            **d,
            "items": items,
            "seen": sum(1 for i in items if i["stage"] == "SEEN"),
            "waiting": len(waiting),
            "now_serving": next((i for i in items if i["stage"] == "IN_CONSULTATION"), None),
        })
    return {"day": the_day.isoformat(), "consult_minutes": CONSULT_MINUTES, "queues": queues}


# -------------------------------------------------------------------------------------- analytics


def _turn_latencies(call: dict[str, Any]) -> list[float]:
    return [float(t["latency_ms"]) for t in call.get("turns") or [] if isinstance(t, dict) and t.get("latency_ms")]


def _booking_attempted(call: dict[str, Any]) -> bool:
    names = {tool.get("name") for t in call.get("turns") or [] for tool in (t.get("tools") or []) if isinstance(tool, dict)}
    return bool(names & {"book_appointment", "list_available_slots", "reschedule_appointment"}) or call.get("intent") in (
        "Booking", "Reschedule",
    )


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(pct / 100 * (len(ordered) - 1))))]


@router.get("/analytics")
async def call_analytics(
    period: Literal["today", "7d", "30d"] = Query(default="7d", alias="range"),
    include_evaluation: bool = True,
    actor: Actor = Depends(require_roles("staff", "admin", "judge")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    """How the AI receptionist is doing, from its saved calls: volume, who handled them, what callers wanted,
    languages, peak hours and response times. Evaluation runs (scripted callers talking to the real
    receptionist) are counted separately and can be left out."""
    today = _today_ist()
    days = {"today": 1, "7d": 7, "30d": 30}[period]
    lo, hi = _ist_day_bounds(today - timedelta(days=days - 1), days)
    async with uow_factory() as uow:
        rows = (
            await uow.session.execute(
                text(
                    "SELECT session_key, started_at, last_activity_at, call FROM journeyguard.voice_calls "
                    "WHERE started_at >= :lo AND started_at < :hi"
                ),
                {"lo": lo, "hi": hi},
            )
        ).all()

    calls = []
    for sk, started, last, call in rows:
        call = call if isinstance(call, dict) else json.loads(call or "{}")
        channel = channel_of(sk)
        if channel == "Evaluation run" and not include_evaluation:
            continue
        calls.append((sk, started, last, channel, call))

    hourly = [0] * 24
    if days == 1:
        series = [{"label": f"{h:02d}:00", "calls": 0, "ai": 0, "person": 0} for h in range(24)]
    else:
        series = [
            {"label": (today - timedelta(days=days - 1 - i)).isoformat(), "calls": 0, "ai": 0, "person": 0}
            for i in range(days)
        ]
    outcomes = Counter()
    intents, languages, channels = Counter(), Counter(), Counter()
    latencies: list[float] = []
    durations: list[float] = []
    turns = 0
    verified = booked = attempted = 0
    for sk, started, last, channel, call in calls:
        local = started.astimezone(IST)
        needs_person = bool(call.get("escalation") or call.get("handoff"))
        outcome = "EMERGENCY" if call.get("escalation") else ("HANDOFF" if call.get("handoff") else "AI_RESOLVED")
        outcomes[outcome] += 1
        hourly[local.hour] += 1
        idx = local.hour if days == 1 else (local.date() - (today - timedelta(days=days - 1))).days
        if 0 <= idx < len(series):
            series[idx]["calls"] += 1
            series[idx]["person" if needs_person else "ai"] += 1
        intents[call.get("intent") or "General enquiry"] += 1
        languages[{"en": "English", "hi": "Hindi", "hinglish": "Hinglish"}.get(call.get("language") or "", "Other")] += 1
        channels[channel] += 1
        latencies.extend(_turn_latencies(call))
        if last and started:
            durations.append(max(0.0, (last - started).total_seconds()))
        turns += len(call.get("turns") or [])
        verified += bool(call.get("identity_verified"))
        if _booking_attempted(call):
            attempted += 1
            booked += bool((call.get("extracted") or {}).get("appointment"))

    total = len(calls)
    return {
        "range": period,
        "from": lo.isoformat(),
        "to": hi.isoformat(),
        "total_calls": total,
        "outcomes": {k: outcomes.get(k, 0) for k in ("AI_RESOLVED", "HANDOFF", "EMERGENCY")},
        "ai_resolution_rate": round(outcomes["AI_RESOLVED"] / total, 3) if total else None,
        "human_rate": round((outcomes["HANDOFF"] + outcomes["EMERGENCY"]) / total, 3) if total else None,
        "verified_rate": round(verified / total, 3) if total else None,
        "booking": {
            "attempted": attempted,
            "booked": booked,
            "conversion": round(booked / attempted, 3) if attempted else None,
        },
        "response_ms": {"median": median(latencies) if latencies else None, "p90": _percentile(latencies, 90)},
        "avg_duration_s": round(sum(durations) / len(durations)) if durations else None,
        "avg_turns": round(turns / total, 1) if total else None,
        "series": series,
        "hourly": [{"hour": h, "calls": hourly[h]} for h in range(24)],
        "peak_hour": max(range(24), key=lambda h: hourly[h]) if total else None,
        "intents": [{"name": k, "calls": v} for k, v in intents.most_common(8)],
        "languages": [{"name": k, "calls": v} for k, v in languages.most_common()],
        "channels": [{"name": k, "calls": v} for k, v in channels.most_common()],
    }


# ------------------------------------------------------------------------------------ escalations


@router.get("/escalations")
async def escalation_centre(
    status: Literal["open", "all"] = "open",
    limit: int = Query(default=50, ge=1, le=200),
    actor: Actor = Depends(require_roles("staff", "admin")),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
) -> dict[str, Any]:
    """Safety escalations with the patient they concern, newest first. An escalation is raised by safety rules
    or by the front desk; it never carries a diagnosis, and a clinician decides what happens next."""
    async with uow_factory() as uow:
        rows = (
            await uow.session.execute(
                text(
                    f"""
                    SELECT e.escalation_id, e.journey_id, e.session_id, e.risk_source, e.urgency, e.status,
                           e.concern_summary, e.triggered_at, e.ack_deadline_at, e.acknowledged_at, e.acknowledged_by,
                           e.handoff_completed_at, e.resolution_note, j.journey_code, j.patient_id, p.full_name, p.phone
                    FROM journeyguard.escalation_events e
                    JOIN journeyguard.patient_journeys j ON j.journey_id = e.journey_id
                    LEFT JOIN public.patients p ON p.patient_id = j.patient_id
                    WHERE {"e.status <> 'RESOLVED'" if status == "open" else "TRUE"}
                    ORDER BY e.triggered_at DESC
                    LIMIT :limit
                    """
                ),
                {"limit": limit},
            )
        ).mappings().all()
        counts = dict(
            (
                await uow.session.execute(
                    text("SELECT status, count(*) FROM journeyguard.escalation_events GROUP BY status")
                )
            ).all()
        )
    return {
        "counts": {k: int(v) for k, v in counts.items()},
        "items": [
            {
                "escalation_id": str(r["escalation_id"]),
                "journey_id": str(r["journey_id"]),
                "journey_code": r["journey_code"],
                "session_id": str(r["session_id"]) if r["session_id"] else None,
                "patient_id": r["patient_id"],
                "patient_name": r["full_name"],
                "phone_masked": mask_phone(r["phone"]),
                "risk_source": r["risk_source"],
                "urgency": r["urgency"],
                "status": r["status"],
                "concern_summary": r["concern_summary"],
                "triggered_at": _iso(r["triggered_at"]),
                "ack_deadline_at": _iso(r["ack_deadline_at"]),
                "acknowledged_at": _iso(r["acknowledged_at"]),
                "acknowledged_by": r["acknowledged_by"],
                "handoff_completed_at": _iso(r["handoff_completed_at"]),
                "resolution_note": r["resolution_note"],
            }
            for r in rows
        ],
    }
