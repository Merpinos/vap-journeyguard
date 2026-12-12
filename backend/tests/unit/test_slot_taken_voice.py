"""What Vaani does when another caller gets the slot first.

The caller hears that nothing is booked and the nearest free times, and is never told the slot is theirs. A
reschedule whose new time is taken gives the caller back their original appointment instead of leaving them
with nothing. The hospital API and the booking bridge are mocked; the tool logic is the real code.
"""
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.voice_agent.orchestrator import ConversationState, VoiceReceptionistOrchestrator, slot_refusal

IST = timezone(timedelta(hours=5, minutes=30))
TOMORROW = (datetime.now(IST) + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)


def _slot(slot_id: str, at: datetime, doctor_id: str = "DOC-200", status: str = "OPEN") -> dict:
    return {
        "slot_id": slot_id,
        "doctor_id": doctor_id,
        "doctor_name": "Dr. Arjun Patel" if doctor_id == "DOC-200" else "Dr. Priya Sharma",
        "department": "Cardiology",
        "starts_at": at.isoformat(),
        "status": status,
        "date_ist": at.strftime("%Y-%m-%d"),
        "time_24h": at.strftime("%H:%M"),
        "time_12h": at.strftime("%I:%M %p").lstrip("0"),
    }


ALTERNATIVES = [
    {**_slot("SLOT-ALT-1", TOMORROW + timedelta(hours=1, minutes=30)), "date": "x", "time": "11:30 AM IST"},
    {**_slot("SLOT-ALT-2", TOMORROW + timedelta(hours=4, minutes=30), doctor_id="DOC-207"), "date": "x", "time": "2:30 PM IST"},
]
TAKEN_IN_FLIGHT = {  # JourneyGuard: another caller's booking for the slot is still in progress
    "error": True,
    "status_code": 409,
    "detail": {"error": {"code": "SLOT_TAKEN", "message": "taken", "details": {"alternatives": ALTERNATIVES}}},
}
TAKEN_AT_HOSPITAL = {  # the hospital confirmed someone else first
    "status": "REJECTED", "verified": False, "reason": "SLOT_TAKEN", "alternatives": ALTERNATIVES,
    "voice": {"template_id": "T-SLOT-TAKEN", "facts": {}}, "appointment": None,
}
BOOKED = {"status": "CONFIRMED", "verified": True, "appointment": {"reference": "APT-1"}}


# -- slot_refusal ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("result", [TAKEN_IN_FLIGHT, TAKEN_AT_HOSPITAL])
def test_both_ways_of_losing_a_slot_become_one_clear_answer(result):
    out = slot_refusal(result, today=datetime.now(IST).date())
    assert out is not None
    assert (out["booked"], out["verified"], out["code"]) == (False, False, "SLOT_TAKEN")
    assert [o["slot_id"] for o in out["alternatives"]] == ["SLOT-ALT-1", "SLOT-ALT-2"]
    assert out["alternatives"][0]["when"].startswith("tomorrow")
    assert "11:30 AM" in out["alternatives"][0]["when"]
    assert "nothing is booked" in out["next_step"] and "Never say it is booked" in out["next_step"]
    assert "Dr. Arjun Patel, tomorrow" in out["next_step"]


def test_a_slot_that_cannot_be_booked_is_not_called_taken():
    out = slot_refusal({**TAKEN_AT_HOSPITAL, "reason": "SLOT_DOCTOR_MISMATCH", "alternatives": []})
    assert out["code"] == "SLOT_DOCTOR_MISMATCH"
    assert "another caller" not in out["next_step"] and "find another day or time" in out["next_step"]


@pytest.mark.parametrize(
    "result",
    [
        BOOKED,
        {"status": "PENDING_RETRY", "verified": False},  # parked, not refused: Vaani says it is being retried
        {"status": "UNKNOWN_OUTCOME", "verified": False},
        {"error": True, "status_code": 409, "detail": {"error": {"code": "ACTIVE_BOOKING_EXISTS"}}},
        {"error": True, "status_code": 500, "detail": "boom"},
        None,
    ],
)
def test_other_results_are_not_slot_refusals(result):
    assert slot_refusal(result) is None


# -- Through Vaani's booking tools -------------------------------------------------------------------------------


class FakeJourneyGuard:
    """Just enough of the JourneyGuard API for booking and rescheduling: one caller with one confirmed visit."""

    def __init__(self, slots: list[dict]) -> None:
        self.slots = slots
        self.cancelled: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        if path == "/api/jg/v1/journeys/j-1":
            return httpx.Response(200, json={"journey_id": "j-1", "journey_code": "JG-1", "state": "APPOINTMENT_CONFIRMED"})
        if path == "/api/jg/v1/patients/PAT-1/journey/active":
            return httpx.Response(200, json={"journey_id": "j-1", "confirmed_appointment": {"request_id": "req-old"}})
        if path == "/api/jg/v1/appointment-requests/req-old" and method == "GET":
            return httpx.Response(200, json={"journey_id": "j-1", "doctor_id": "DOC-200", "slot_id": "SLOT-OLD"})
        if path == "/api/jg/v1/appointment-requests/req-old/cancel":
            self.cancelled.append("req-old")
            return httpx.Response(200, json={"status": "CANCELLED"})
        if path == "/api/jg/v1/slots":
            return httpx.Response(200, json={"slots": self.slots})
        return httpx.Response(200, json={})


class FakeBridge:
    """The booking bridge, answering each book_appointment with the next scripted result."""

    def __init__(self, *results: dict) -> None:
        self.results = list(results)
        self.calls: list[dict] = []

    async def book_appointment(self, journey_id, **kwargs):
        self.calls.append(kwargs)
        return self.results.pop(0)


def _state() -> ConversationState:
    st = ConversationState(session_id="call-slot")
    st.identity_verified, st.patient_id, st.journey_id = True, "PAT-1", "j-1"
    return st


async def _run(tool: str, args: dict, bridge: FakeBridge, jg: FakeJourneyGuard) -> dict:
    orch = VoiceReceptionistOrchestrator()
    async with httpx.AsyncClient(transport=httpx.MockTransport(jg), base_url="http://jg") as api:
        return await orch._execute_tool(tool, args, api_client=api, token="t", bridge=bridge, st=_state())


SLOTS = [_slot("SLOT-OLD", TOMORROW, status="BOOKED"), _slot("SLOT-NEW", TOMORROW + timedelta(hours=1))]


@pytest.mark.asyncio
async def test_booking_a_slot_someone_else_just_took_offers_other_times():
    bridge = FakeBridge(TAKEN_IN_FLIGHT)
    out = await _run("book_appointment", {"slot_id": "SLOT-NEW"}, bridge, FakeJourneyGuard(SLOTS))
    assert out["verified"] is False and out["booked"] is False and out["code"] == "SLOT_TAKEN"
    assert [o["slot_id"] for o in out["alternatives"]] == ["SLOT-ALT-1", "SLOT-ALT-2"]
    assert "detail" not in out  # the raw error envelope is not handed to the model
    assert out["requested"]["when"].startswith("tomorrow")
    # The slot time the caller was offered travels with the booking.
    assert bridge.calls[0]["slot_id"] == "SLOT-NEW" and bridge.calls[0]["slot_start"] == SLOTS[1]["starts_at"]


@pytest.mark.asyncio
async def test_reschedule_to_a_taken_time_keeps_the_original_appointment():
    jg = FakeJourneyGuard(SLOTS)
    bridge = FakeBridge(TAKEN_AT_HOSPITAL, BOOKED)
    out = await _run("reschedule_appointment", {"new_slot_id": "SLOT-NEW"}, bridge, jg)
    assert jg.cancelled == ["req-old"]
    assert [c["slot_id"] for c in bridge.calls] == ["SLOT-NEW", "SLOT-OLD"]  # tried the new time, then took back the old
    assert bridge.calls[1]["doctor_id"] == "DOC-200"
    assert out["rescheduled"] is False and out["original_kept"] is True
    assert "ORIGINAL appointment is still booked" in out["next_step"]
    assert [a["slot_id"] for a in out["alternatives"]] == ["SLOT-ALT-1", "SLOT-ALT-2"]


@pytest.mark.asyncio
async def test_reschedule_that_loses_both_times_goes_to_the_desk():
    bridge = FakeBridge(TAKEN_AT_HOSPITAL, TAKEN_IN_FLIGHT)
    out = await _run("reschedule_appointment", {"new_slot_id": "SLOT-NEW"}, bridge, FakeJourneyGuard(SLOTS))
    assert out["original_kept"] is False
    assert "nothing is booked now" in out["next_step"] and "escalate_to_human_staff" in out["next_step"]


@pytest.mark.asyncio
async def test_successful_reschedule_does_not_touch_the_old_slot_again():
    bridge = FakeBridge(BOOKED)
    out = await _run("reschedule_appointment", {"new_slot_id": "SLOT-NEW"}, bridge, FakeJourneyGuard(SLOTS))
    assert [c["slot_id"] for c in bridge.calls] == ["SLOT-NEW"]
    assert out["new_booking"]["verified"] is True and "original_kept" not in out


class ScheduleDown(FakeJourneyGuard):
    """The hospital schedule cannot be read (JourneyGuard answers 503 for the slot list)."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/jg/v1/slots":
            return httpx.Response(503, json={"error": {"code": "DEPENDENCY_UNAVAILABLE"}})
        return super().__call__(request)


@pytest.mark.asyncio
async def test_no_schedule_means_no_booking_rather_than_a_made_up_slot():
    bridge = FakeBridge()
    out = await _run("book_appointment", {"department": "Cardiology"}, bridge, ScheduleDown(SLOTS))
    assert out["code"] == "SCHEDULE_UNAVAILABLE" and out["booked"] is False
    assert bridge.calls == []  # nothing was sent for booking (it used to book the fixture SLOT-200-A)


@pytest.mark.asyncio
async def test_no_schedule_never_cancels_the_appointment_being_moved():
    jg = ScheduleDown(SLOTS)
    bridge = FakeBridge()
    out = await _run("reschedule_appointment", {"preferred_time": "tomorrow morning"}, bridge, jg)
    assert out["code"] == "SCHEDULE_UNAVAILABLE"
    assert jg.cancelled == [] and bridge.calls == []
