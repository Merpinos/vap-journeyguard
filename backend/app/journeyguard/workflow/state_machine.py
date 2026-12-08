import hashlib
import random
from typing import Any

from app.journeyguard.workflow.guards import (
    Decision,
    TransitionContext,
    g_confirm,
    g_report_ready,
    g_slot_taken_reject,
    guard_override,
)
from app.journeyguard.workflow.states import ALL_STATES, OVERRIDES, TERMINAL_STATES

ALLOWED: dict[str, set[str]] = {
    "NEW": {"REGISTERED"},
    "REGISTERED": {"APPOINTMENT_REQUESTED"},
    "APPOINTMENT_REQUESTED": {"APPOINTMENT_PROCESSING"},
    "APPOINTMENT_PROCESSING": {
        "APPOINTMENT_CONFIRMED",
        "APPOINTMENT_REQUESTED",  # SLOT_TAKEN rejection only (guarded by g_slot_taken_reject)
        "SERVICE_UNAVAILABLE",
        "PENDING_VERIFICATION",
    },
    "SERVICE_UNAVAILABLE": {
        "APPOINTMENT_CONFIRMED",
        "PENDING_VERIFICATION",
        "HUMAN_REVIEW_REQUIRED",
    },
    "PENDING_VERIFICATION": {
        "APPOINTMENT_CONFIRMED",
        "APPOINTMENT_REQUESTED",
        "HUMAN_REVIEW_REQUIRED",
    },
    "APPOINTMENT_CONFIRMED": {"VISIT_COMPLETED"},
    "VISIT_COMPLETED": {"REPORT_PENDING"},
    "REPORT_PENDING": {"REPORT_READY"},
    "REPORT_READY": {"FOLLOW_UP_PENDING"},
    "FOLLOW_UP_PENDING": {"FOLLOW_UP_SCHEDULED"},
    "INTERRUPTED": {"RECOVERY_IN_PROGRESS"},
    "RECOVERY_IN_PROGRESS": {
        "RECOVERED",
        "SERVICE_UNAVAILABLE",
        "PENDING_VERIFICATION",
        "HUMAN_REVIEW_REQUIRED",
    },
    "RECOVERED": {
        "REGISTERED",
        "APPOINTMENT_CONFIRMED",
        "APPOINTMENT_REQUESTED",
        "VISIT_COMPLETED",
        "REPORT_PENDING",
        "REPORT_READY",
        "FOLLOW_UP_PENDING",
    },
    "ESCALATED": {"HUMAN_REVIEW_REQUIRED"},  # nothing routine reachable from ESCALATED (G4)
    "HUMAN_REVIEW_REQUIRED": set(),  # resume targets validated against journey.resume_state
    "FOLLOW_UP_SCHEDULED": set(),
    "CANCELLED": set(),
}

GUARDS: dict[tuple[str, str], Any] = {
    ("APPOINTMENT_PROCESSING", "APPOINTMENT_CONFIRMED"): g_confirm,
    ("SERVICE_UNAVAILABLE", "APPOINTMENT_CONFIRMED"): g_confirm,
    ("PENDING_VERIFICATION", "APPOINTMENT_CONFIRMED"): g_confirm,
    ("RECOVERED", "APPOINTMENT_CONFIRMED"): g_confirm,
    ("FOLLOW_UP_PENDING", "FOLLOW_UP_SCHEDULED"): g_confirm,
    ("REPORT_PENDING", "REPORT_READY"): g_report_ready,
    ("APPOINTMENT_PROCESSING", "APPOINTMENT_REQUESTED"): g_slot_taken_reject,
}


def decide(journey: Any, dst: str, ctx: TransitionContext | None = None) -> Decision:
    """Pure deterministic state machine evaluation (Section 8.3 & 8.6)."""
    if ctx is None:
        ctx = TransitionContext()
    src = journey.state
    if src not in ALL_STATES or dst not in ALL_STATES:
        return Decision(False, f"unknown state: {src} -> {dst}")
    if src in TERMINAL_STATES:
        return Decision(False, "journey is closed")
    if dst in OVERRIDES:
        return guard_override(src, dst, ctx)
    if src == "HUMAN_REVIEW_REQUIRED":
        ok = ctx.actor_role == "staff" and dst == journey.resume_state and bool(ctx.note)
        return Decision(ok, "" if ok else "staff resume with note required")
    if dst not in ALLOWED.get(src, set()):
        return Decision(False, f"{src} -> {dst} is not allowed")
    guard = GUARDS.get((src, dst))
    if guard is None:
        return Decision(True)
    return guard(journey, ctx)


def derive_key(journey_id: Any, kind: str, doctor_id: str, slot_id: str, epoch: int = 0) -> str:
    """Server-derived deterministic idempotency key (Section 7.3 Layer L1)."""
    raw = f"{journey_id}|{kind}|{doctor_id}|{slot_id}|{epoch}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compute_backoff_delay(
    attempt: int,
    base_s: float = 5.0,
    cap_s: float = 300.0,
    jitter_s: float = 3.0,
    rng: random.Random | None = None,
) -> float:
    """Exponential backoff with bounded jitter: min(cap, base * 2^attempt) + uniform(0, jitter)."""
    exp_delay = min(cap_s, base_s * (2 ** max(0, attempt)))
    rand_fn = rng.uniform if rng is not None else random.uniform
    return exp_delay + rand_fn(0.0, max(0.0, jitter_s))
