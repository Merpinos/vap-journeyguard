from enum import Enum


class JourneyState(str, Enum):
    NEW = "NEW"
    REGISTERED = "REGISTERED"
    APPOINTMENT_REQUESTED = "APPOINTMENT_REQUESTED"
    APPOINTMENT_PROCESSING = "APPOINTMENT_PROCESSING"
    APPOINTMENT_CONFIRMED = "APPOINTMENT_CONFIRMED"
    VISIT_COMPLETED = "VISIT_COMPLETED"
    REPORT_PENDING = "REPORT_PENDING"
    REPORT_READY = "REPORT_READY"
    FOLLOW_UP_PENDING = "FOLLOW_UP_PENDING"
    FOLLOW_UP_SCHEDULED = "FOLLOW_UP_SCHEDULED"

    INTERRUPTED = "INTERRUPTED"
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    RECOVERY_IN_PROGRESS = "RECOVERY_IN_PROGRESS"
    RECOVERED = "RECOVERED"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
    ESCALATED = "ESCALATED"
    HUMAN_REVIEW_REQUIRED = "HUMAN_REVIEW_REQUIRED"
    CANCELLED = "CANCELLED"


ALL_STATES: frozenset[str] = frozenset(s.value for s in JourneyState)

LIFECYCLE_STATES: frozenset[str] = frozenset({
    JourneyState.NEW.value,
    JourneyState.REGISTERED.value,
    JourneyState.APPOINTMENT_REQUESTED.value,
    JourneyState.APPOINTMENT_PROCESSING.value,
    JourneyState.APPOINTMENT_CONFIRMED.value,
    JourneyState.VISIT_COMPLETED.value,
    JourneyState.REPORT_PENDING.value,
    JourneyState.REPORT_READY.value,
    JourneyState.FOLLOW_UP_PENDING.value,
    JourneyState.FOLLOW_UP_SCHEDULED.value,
})

EXCEPTION_STATES: frozenset[str] = frozenset({
    JourneyState.INTERRUPTED.value,
    JourneyState.PENDING_VERIFICATION.value,
    JourneyState.RECOVERY_IN_PROGRESS.value,
    JourneyState.RECOVERED.value,
    JourneyState.SERVICE_UNAVAILABLE.value,
    JourneyState.ESCALATED.value,
    JourneyState.HUMAN_REVIEW_REQUIRED.value,
    JourneyState.CANCELLED.value,
})

TERMINAL_STATES: frozenset[str] = frozenset({
    JourneyState.FOLLOW_UP_SCHEDULED.value,
    JourneyState.CANCELLED.value,
})

OVERRIDES: frozenset[str] = frozenset({
    JourneyState.INTERRUPTED.value,
    JourneyState.ESCALATED.value,
    JourneyState.CANCELLED.value,
    JourneyState.HUMAN_REVIEW_REQUIRED.value,
})

# Rule R-APPLY (Section 12.5 & 21.4 #4)
MOVABLE_STATES: frozenset[str] = frozenset({
    JourneyState.APPOINTMENT_PROCESSING.value,
    JourneyState.SERVICE_UNAVAILABLE.value,
    JourneyState.PENDING_VERIFICATION.value,
    JourneyState.FOLLOW_UP_PENDING.value,
})
