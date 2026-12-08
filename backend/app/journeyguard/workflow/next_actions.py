from typing import Any


def compute_next_actions(
    journey_state: str,
    *,
    has_open_escalation: bool = False,
    open_requests: list[Any] | None = None,
    has_followup_offer: bool = False,
    waiting_report_tasks: list[Any] | None = None,
    pending_prep_tasks: list[Any] | None = None,
) -> list[dict[str, Any]]:
    """Deterministic 7-priority next-action rules for returning callers (Section 12.4)."""
    open_requests = open_requests or []
    waiting_report_tasks = waiting_report_tasks or []
    pending_prep_tasks = pending_prep_tasks or []

    # Priority 1: Open escalation always wins (G4)
    if has_open_escalation or journey_state == "ESCALATED":
        return [{
            "priority": 1,
            "action": "ESCALATION_ACTIVE",
            "template_id": "T-ESCALATION",
            "instruction": "Stay in the escalation flow; do not offer routine services.",
        }]

    # Priority 2: Request in UNKNOWN_OUTCOME or PENDING_RETRY
    ambiguous = [r for r in open_requests if getattr(r, "status", None) == "UNKNOWN_OUTCOME"]
    if ambiguous or journey_state == "PENDING_VERIFICATION":
        return [{
            "priority": 2,
            "action": "VERIFY_PENDING_BOOKING",
            "template_id": "T-PENDING-VERIFY",
            "instruction": "Verify with the hospital before confirming.",
        }]
    retrying = [r for r in open_requests if getattr(r, "status", None) == "PENDING_RETRY"]
    if retrying or journey_state == "SERVICE_UNAVAILABLE":
        return [{
            "priority": 2,
            "action": "RETRY_PENDING_BOOKING",
            "template_id": "T-SERVICE-DOWN",
            "instruction": "Booking request is saved and waiting for hospital availability.",
        }]

    # Priority 3: Journey INTERRUPTED
    if journey_state == "INTERRUPTED":
        return [{
            "priority": 3,
            "action": "RUN_RECOVERY",
            "template_id": None,
            "instruction": "Run recovery after identity verification.",
        }]

    # Priority 4: Follow-up offer issued, not yet booked
    if has_followup_offer or journey_state == "FOLLOW_UP_PENDING":
        return [{
            "priority": 4,
            "action": "OFFER_FOLLOW_UP_SLOTS",
            "template_id": "T-REPORT-READY",
            "instruction": "Offer available follow-up slots.",
        }]

    # Priority 5: Task waiting on a report
    if waiting_report_tasks or journey_state == "REPORT_PENDING":
        return [{
            "priority": 5,
            "action": "WAIT_FOR_REPORT",
            "template_id": "T-REPORT-PENDING",
            "instruction": "Report is still pending; share status and expected next contact.",
        }]

    # Priority 6: Appointment confirmed, preparation task pending
    if journey_state == "APPOINTMENT_CONFIRMED" and pending_prep_tasks:
        return [{
            "priority": 6,
            "action": "SHARE_PREPARATION_INSTRUCTIONS",
            "template_id": None,
            "instruction": "Provide appointment preparation instructions.",
        }]

    # Priority 7: Nothing open
    return [{
        "priority": 7,
        "action": "ASK_HOW_TO_HELP",
        "template_id": None,
        "instruction": "Ask how we can help the patient today.",
    }]
