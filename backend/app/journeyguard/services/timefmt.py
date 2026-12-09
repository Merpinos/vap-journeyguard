"""Spoken dates and times. Appointments are stored in UTC; callers only ever hear India time (IST)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def to_ist(value: object) -> datetime | None:
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST)


def ist_facts(starts_at: object) -> dict[str, str]:
    """Template facts for an appointment time: {"date": "10 Dec 2026", "time": "11:30 AM IST"}.

    The confirmation templates used to slice the UTC ISO string, so an 11:30 AM IST appointment was
    announced "at 06:00".
    """
    dt = to_ist(starts_at)
    if dt is None:
        raw = str(starts_at or "")
        return {"date": raw[:10], "time": raw[11:16]}
    return {"date": dt.strftime("%d %b %Y").lstrip("0"), "time": dt.strftime("%I:%M %p").lstrip("0") + " IST"}
