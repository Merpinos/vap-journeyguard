"""A confirmed booking takes its slot time from the hospital, so the OPD queue and calendar show it on the right day."""
from datetime import datetime, timedelta, timezone

from app.journeyguard.models import AppointmentRequest

PLACEHOLDER = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
IST = timezone(timedelta(hours=5, minutes=30))


def _request() -> AppointmentRequest:
    return AppointmentRequest(doctor_id="DOC-200", slot_id="SLOT-1", slot_start=PLACEHOLDER, status="SUBMITTING")


def test_confirmation_uses_the_hospital_slot_time():
    req = _request()
    req.mark_confirmed("APT-1", source="HOSPITAL_API", snapshot={"starts_at": "2026-12-12T11:00:00+05:30"})
    assert req.status == "CONFIRMED"
    assert req.slot_start == datetime(2026, 12, 12, 11, 0, tzinfo=IST)
    assert req.slot_start.astimezone(IST).date().isoformat() == "2026-12-12"


def test_utc_times_are_kept_exact():
    req = _request()
    req.mark_confirmed("APT-2", source="RECONCILIATION", snapshot={"starts_at": "2026-12-14T04:30:00+00:00"})
    assert req.slot_start == datetime(2026, 12, 14, 4, 30, tzinfo=timezone.utc)


def test_missing_or_bad_time_keeps_the_stored_slot_start():
    for snap in ({}, {"starts_at": None}, {"starts_at": ""}, {"starts_at": "tomorrow"}, {"starts_at": "2026-12-12T11:00:00"}):
        req = _request()
        req.mark_confirmed("APT-3", source="HOSPITAL_API", snapshot=snap)
        assert req.slot_start == PLACEHOLDER, snap
        assert req.response_snapshot == snap


def test_no_snapshot_keeps_the_stored_slot_start():
    req = _request()
    req.mark_confirmed("APT-4", source="HOSPITAL_API")
    assert req.slot_start == PLACEHOLDER
