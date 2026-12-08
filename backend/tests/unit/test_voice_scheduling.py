"""Date/time preference parsing and reply hygiene for voice bookings (pure functions)."""

from datetime import date

import pytest

from app.voice_agent.orchestrator import requested_date_ist, scrub_internal_ids, slot_matches_preference

WED = date(2026, 12, 9)  # a Wednesday


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("book me tomorrow morning", "2026-12-10"),
        ("kal subah", "2026-12-10"),
        ("today in the afternoon", "2026-12-09"),
        ("day after tomorrow", "2026-12-11"),
        ("this Friday please", "2026-12-11"),
        ("next wednesday", "2026-12-16"),
        ("any time is fine", None),
    ],
)
def test_requested_date(text: str, expected: str | None) -> None:
    assert requested_date_ist(text, today=WED) == expected


def _slot(day: str, hhmm: str) -> dict[str, str]:
    return {"date_ist": day, "time_24h": hhmm}


@pytest.mark.parametrize(
    ("slot", "pref", "ok"),
    [
        (_slot("2026-12-10", "10:00"), "tomorrow morning", True),
        (_slot("2026-12-10", "14:00"), "tomorrow morning", False),
        (_slot("2026-12-09", "11:30"), "move it to the afternoon", False),
        (_slot("2026-12-09", "14:30"), "afternoon", True),
        (_slot("2026-12-11", "16:00"), "tomorrow", False),
        (_slot("2026-12-11", "16:00"), "", True),
    ],
)
def test_slot_matches_preference(slot: dict[str, str], pref: str, ok: bool) -> None:
    assert slot_matches_preference(slot, pref, today=WED) is ok


def test_scrub_internal_ids() -> None:
    assert scrub_internal_ids("You're registered under PAT-V-591338. Welcome!") == "You're registered. Welcome!"
    assert (
        scrub_internal_ids("Dr. Patel, 2:00 PM (Slot SLOT-200-B) is confirmed. Ref APT-24CED6.")
        == "Dr. Patel, 2:00 PM is confirmed. Ref APT-24CED6."
    )


def test_scrub_keeps_brackets_balanced_and_hides_placeholders() -> None:
    assert scrub_internal_ids("Orthopedics (Dr. Rajesh Nair, DOC-202) tomorrow.") == "Orthopedics (Dr. Rajesh Nair) tomorrow."
    assert scrub_internal_ids("Is [REDACTED_PHONE] correct?") == "Is the number you gave correct?"


@pytest.mark.parametrize(
    ("text", "dept"),
    [
        ("ENT", "ent"),
        ("Gastroenterology", "gastroenterology"),
        ("cardio dept", "cardiology"),
        ("a heart doctor", "cardiology"),
        ("my ear hurts", "ent"),
        ("early morning please", ""),
        ("eye checkup", "ophthalmology"),
        ("General Medicine", "general medicine"),
        ("", ""),
    ],
)
def test_normalize_department(text: str, dept: str) -> None:
    from app.voice_agent.orchestrator import normalize_department

    assert normalize_department(text) == dept


def test_time_preference_is_remembered_across_turns() -> None:
    from app.voice_agent.orchestrator import ConversationState, preference_text

    st = ConversationState(session_id="s")
    st.last_utterance = "Okay book it."
    st.time_preference = "Can I get an orthopedics slot tomorrow afternoon?"
    assert "afternoon" in preference_text(st, {})
    st.last_utterance = "Actually make it Friday morning."
    assert "afternoon" not in preference_text(st, {})
