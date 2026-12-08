from typing import Any

SCENARIOS: list[dict[str, Any]] = [
    {
        "code": "CALL_DROP",
        "title": "Scenario 1: Call Disconnection During Booking",
        "description": "Cuts the call before or after hospital submit, reconciles on reconnect without duplicating or guessing.",
        "default_slot_id": "SLOT-200-A",
        "default_doctor_id": "DOC-200",
        "default_report_id": "LAB-3001",
    },
    {
        "code": "DUPLICATE_REQUEST",
        "title": "Scenario 2: Duplicate Booking Request",
        "description": "Replays identical booking payloads sequentially or concurrently; enforces 4-layer idempotency.",
        "default_slot_id": "SLOT-200-A",
        "default_doctor_id": "DOC-200",
        "default_report_id": "LAB-3001",
    },
    {
        "code": "API_FAILURE",
        "title": "Scenario 3: Hospital API Failure",
        "description": "Injects 503 Unavailable or post-commit Response Lost; reconciles before retry with exponential backoff.",
        "default_slot_id": "SLOT-200-A",
        "default_doctor_id": "DOC-200",
        "default_report_id": "LAB-3001",
    },
    {
        "code": "REPORT_DELAY",
        "title": "Scenario 4: Delayed Diagnostic Report",
        "description": "Blocks premature follow-up (409 REPORT_NOT_READY), waits on LAB-3001, re-verifies READY and offers slots.",
        "default_slot_id": "SLOT-200-F1",
        "default_doctor_id": "DOC-200",
        "default_report_id": "LAB-3001",
    },
    {
        "code": "EMERGENCY",
        "title": "Scenario 5: Emergency Interruption",
        "description": "Raises risk signal mid-booking, suspends routine tasks in one transaction, alerts staff for handoff.",
        "default_slot_id": "SLOT-200-F1",
        "default_doctor_id": "DOC-200",
        "default_report_id": "LAB-3001",
    },
]

SCENARIO_MAP: dict[str, dict[str, Any]] = {s["code"]: s for s in SCENARIOS}
