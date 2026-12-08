from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Decision:
    """Result of evaluating a state transition guard."""

    ok: bool
    reason: str = ""


@dataclass(frozen=True)
class TransitionContext:
    """Pure context passed to state transition guards (zero I/O)."""

    actor_role: str = "engine"
    request: Any = None
    lab_status_checked_now: str | None = None
    has_open_step: bool = False
    note: str | None = None
    slot_taken_rejected: bool = False
    hospital_cancellation_verified: bool = True


def g_confirm(journey: Any, ctx: TransitionContext) -> Decision:
    """T4, T7, T9, T15, T19: confirmation requires verified hospital or reconciliation evidence (G1)."""
    r = ctx.request
    ok = bool(
        r
        and getattr(r, "verified", False) is True
        and getattr(r, "hospital_appointment_id", None)
        and getattr(r, "verification_source", None) in ("HOSPITAL_API", "RECONCILIATION")
    )
    return Decision(ok, "" if ok else "appointment is not verified")


def g_report_ready(journey: Any, ctx: TransitionContext) -> Decision:
    """T13: report must be freshly re-verified READY by the lab API at transition time (D1)."""
    ok = ctx.lab_status_checked_now == "READY"
    return Decision(ok, "" if ok else "report not verified ready")


def g_slot_taken_reject(journey: Any, ctx: TransitionContext) -> Decision:
    """Allow APPOINTMENT_PROCESSING -> APPOINTMENT_REQUESTED only on SLOT_TAKEN rejection."""
    r = ctx.request
    rejected_req = bool(
        r
        and getattr(r, "status", None) == "REJECTED"
        and getattr(r, "last_error_code", None) == "SLOT_TAKEN"
    )
    ok = ctx.slot_taken_rejected or rejected_req
    return Decision(ok, "" if ok else "slot rejection evidence required")


def guard_override(src: str, dst: str, ctx: TransitionContext) -> Decision:
    """Guards for override states reachable from non-terminal states."""
    if dst == src:
        return Decision(False, f"already in {src}")
    if dst == "ESCALATED":
        return Decision(True)
    if dst == "INTERRUPTED":
        if src == "ESCALATED":
            return Decision(False, "cannot downgrade ESCALATED to INTERRUPTED")
        return Decision(ctx.has_open_step, "" if ctx.has_open_step else "nothing to interrupt")
    if dst == "HUMAN_REVIEW_REQUIRED":
        return Decision(True)
    if dst == "CANCELLED":
        if src == "HUMAN_REVIEW_REQUIRED":
            ok = ctx.actor_role == "staff" and bool(ctx.note) and ctx.hospital_cancellation_verified
            return Decision(ok, "" if ok else "staff note and verified cancellation required")
        ok = ctx.actor_role in ("patient", "staff") and ctx.hospital_cancellation_verified
        return Decision(ok, "" if ok else "not permitted or cancellation unverified")
    return Decision(False, "unknown override")
