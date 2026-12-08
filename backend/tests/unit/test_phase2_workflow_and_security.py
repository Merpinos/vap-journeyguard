from dataclasses import dataclass
from datetime import datetime, timezone
import random
from uuid import uuid4

from app.journeyguard.security.hashing import compute_event_hash, verify_chain
from app.journeyguard.security.redaction import redact_payload, redact_text
from app.journeyguard.workflow.guards import TransitionContext, g_confirm
from app.journeyguard.workflow.state_machine import (
    ALLOWED,
    compute_backoff_delay,
    decide,
    derive_key,
)
from app.journeyguard.workflow.states import ALL_STATES, LIFECYCLE_STATES, OVERRIDES, TERMINAL_STATES


@dataclass
class FakeJourney:
    state: str
    resume_state: str | None = "REGISTERED"


@dataclass
class FakeRequest:
    verified: bool
    hospital_appointment_id: str | None
    verification_source: str | None
    status: str = "CONFIRMED"
    last_error_code: str | None = None


def test_ut01_derive_key_determinism_and_sensitivity():
    """UT-01: derive_key is deterministic for equal inputs and changes on slot, kind, doctor, journey, or epoch."""
    jid = uuid4()
    k1 = derive_key(jid, "INITIAL", "DOC-200", "SLOT-200-A", epoch=0)
    k2 = derive_key(jid, "INITIAL", "DOC-200", "SLOT-200-A", epoch=0)
    assert k1 == k2
    assert len(k1) == 64

    assert k1 != derive_key(jid, "INITIAL", "DOC-200", "SLOT-200-B", epoch=0)
    assert k1 != derive_key(jid, "FOLLOW_UP", "DOC-200", "SLOT-200-A", epoch=0)
    assert k1 != derive_key(jid, "INITIAL", "DOC-200", "SLOT-200-A", epoch=1)
    assert k1 != derive_key(jid, "INITIAL", "DOC-201", "SLOT-200-A", epoch=0)
    assert k1 != derive_key(uuid4(), "INITIAL", "DOC-200", "SLOT-200-A", epoch=0)


def test_ut02_decide_over_every_state_pair():
    """UT-02: decide() accepts only valid Section 8.3/8.6 transitions across the full 18x18 matrix."""
    valid_req = FakeRequest(
        verified=True,
        hospital_appointment_id="APT-555",
        verification_source="HOSPITAL_API",
        status="REJECTED",
        last_error_code="SLOT_TAKEN",
    )
    ctx = TransitionContext(
        actor_role="staff",
        request=valid_req,
        lab_status_checked_now="READY",
        has_open_step=True,
        note="Staff reviewed and resumed",
        slot_taken_rejected=True,
        hospital_cancellation_verified=True,
    )

    for src in ALL_STATES:
        j = FakeJourney(state=src, resume_state="REGISTERED")
        for dst in ALL_STATES:
            d = decide(j, dst, ctx)
            if src in TERMINAL_STATES:
                assert not d.ok, f"Terminal state {src} should reject -> {dst}"
                continue
            if dst in OVERRIDES:
                if dst == src:
                    assert not d.ok, f"Self-override {src} -> {dst} should fail"
                elif src == "ESCALATED" and dst == "INTERRUPTED":
                    assert not d.ok, "ESCALATED -> INTERRUPTED must be rejected (G4)"
                else:
                    assert d.ok, f"Valid override {src} -> {dst} failed: {d.reason}"
                continue
            if src == "HUMAN_REVIEW_REQUIRED":
                if dst == j.resume_state:
                    assert d.ok, f"HUMAN_REVIEW_REQUIRED -> resume_state failed: {d.reason}"
                else:
                    assert not d.ok, f"HUMAN_REVIEW_REQUIRED -> {dst} should be rejected"
                continue
            if dst in ALLOWED.get(src, set()):
                assert d.ok, f"Allowed pair {src} -> {dst} failed: {d.reason}"
            else:
                assert not d.ok, f"Disallowed pair {src} -> {dst} should be rejected"


def test_ut03_g_confirm_requires_verified_hospital_or_reconciliation():
    """UT-03: g_confirm rejects unverified requests and STAFF-only verification; accepts HOSPITAL_API/RECONCILIATION."""
    j = FakeJourney(state="APPOINTMENT_PROCESSING")

    # Missing request
    assert not g_confirm(j, TransitionContext(request=None)).ok
    # Unverified
    assert not g_confirm(
        j,
        TransitionContext(request=FakeRequest(False, "APT-555", "HOSPITAL_API")),
    ).ok
    # Missing hospital_appointment_id
    assert not g_confirm(
        j,
        TransitionContext(request=FakeRequest(True, None, "HOSPITAL_API")),
    ).ok
    # STAFF source alone must NEVER confirm a booking
    assert not g_confirm(
        j,
        TransitionContext(request=FakeRequest(True, "APT-555", "STAFF")),
    ).ok
    # Accepted sources
    assert g_confirm(
        j,
        TransitionContext(request=FakeRequest(True, "APT-555", "HOSPITAL_API")),
    ).ok
    assert g_confirm(
        j,
        TransitionContext(request=FakeRequest(True, "APT-555", "RECONCILIATION")),
    ).ok
    # End-to-end decide() check for T4, T7, T9, T15, T19
    for src, dst in [
        ("APPOINTMENT_PROCESSING", "APPOINTMENT_CONFIRMED"),
        ("SERVICE_UNAVAILABLE", "APPOINTMENT_CONFIRMED"),
        ("PENDING_VERIFICATION", "APPOINTMENT_CONFIRMED"),
        ("RECOVERED", "APPOINTMENT_CONFIRMED"),
        ("FOLLOW_UP_PENDING", "FOLLOW_UP_SCHEDULED"),
    ]:
        assert not decide(
            FakeJourney(state=src),
            dst,
            TransitionContext(request=FakeRequest(True, "APT-555", "STAFF")),
        ).ok


def test_ut04_escalated_blocks_all_routine_destinations():
    """UT-04: every routine destination from ESCALATED is rejected (G4)."""
    j = FakeJourney(state="ESCALATED")
    valid_ctx = TransitionContext(
        actor_role="staff",
        request=FakeRequest(True, "APT-555", "HOSPITAL_API"),
        lab_status_checked_now="READY",
        has_open_step=True,
        note="Attempt routine resume from ESCALATED",
    )
    for dst in LIFECYCLE_STATES:
        d = decide(j, dst, valid_ctx)
        assert not d.ok, f"ESCALATED -> {dst} must be rejected"
    for exc_dst in ("INTERRUPTED", "PENDING_VERIFICATION", "RECOVERY_IN_PROGRESS", "RECOVERED", "SERVICE_UNAVAILABLE", "ESCALATED"):
        d = decide(j, exc_dst, valid_ctx)
        assert not d.ok, f"ESCALATED -> {exc_dst} must be rejected"


def test_ut05_backoff_non_decreasing_capped_and_jitter_bounded():
    """UT-05: backoff base grows monotonically, caps at cap_s, and jitter stays in [0, jitter_s]."""
    base_s, cap_s, jitter_s = 5.0, 300.0, 3.0
    zero_jitter = [
        compute_backoff_delay(a, base_s=base_s, cap_s=cap_s, jitter_s=0.0)
        for a in range(1, 10)
    ]
    assert zero_jitter == sorted(zero_jitter)
    assert max(zero_jitter) <= cap_s
    assert zero_jitter[-1] == cap_s

    rng = random.Random(42)
    for attempt in range(1, 10):
        expected_base = min(cap_s, base_s * (2 ** attempt))
        for _ in range(20):
            delay = compute_backoff_delay(attempt, base_s=base_s, cap_s=cap_s, jitter_s=jitter_s, rng=rng)
            assert expected_base <= delay <= expected_base + jitter_s


def test_ut06_payload_redaction_and_whitelist():
    """UT-06: phone, email, and 12-digit numbers are redacted and non-whitelisted keys are dropped."""
    raw = {
        "request_id": "req-123",
        "status": "CONFIRMED",
        "slot_id": "SLOT-200-A",
        "phone": "+91 9876543210",
        "email": "aarav@example.com",
        "aadhaar": "1234 5678 9012",
        "transcript": "I have chest pain call me at 9876543210 or aarav@example.com",
    }
    cleaned = redact_payload("DUPLICATE_REQUEST_BLOCKED", raw)
    assert set(cleaned.keys()) == {"request_id", "status", "slot_id"}
    assert "9876543210" not in str(cleaned)

    text_cleaned = redact_text("Contact 9876543210, email aarav.sharma@hospital.org, id 123456789012")
    assert "9876543210" not in text_cleaned
    assert "aarav.sharma@hospital.org" not in text_cleaned
    assert "123456789012" not in text_cleaned


def test_ut07_hash_chain_verify_detects_tampering():
    """UT-07: altering any event payload in a hash chain makes verify_chain report that exact index."""
    jid = str(uuid4())
    t0 = datetime(2026, 12, 8, 9, 0, 0, tzinfo=timezone.utc)
    events = []
    prev = None
    for seq in range(1, 5):
        payload = {"step": seq, "status": "OK"}
        h = compute_event_hash(prev, jid, seq, f"EVT_{seq}", payload, t0)
        events.append({
            "journey_id": jid,
            "seq": seq,
            "event_type": f"EVT_{seq}",
            "payload": payload,
            "created_at": t0,
            "prev_hash": prev,
            "event_hash": h,
        })
        prev = h

    assert verify_chain(events) is None

    # Tamper event at index 2 (seq=3)
    events[2]["payload"] = {"step": 3, "status": "TAMPERED"}
    assert verify_chain(events) == 2
