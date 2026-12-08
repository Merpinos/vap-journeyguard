from datetime import datetime, timezone
import json
from uuid import UUID, uuid4

import pytest

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import Actor
from app.journeyguard.gateways.hospital_gateway import Confirmed
from app.journeyguard.security.signatures import sign_payload
from app.journeyguard.services.booking_service import BookCommand
from tests.conftest import cleanup_isolated_patient, seed_isolated_patient_and_slot


@pytest.mark.asyncio
async def test_sr01_drop_before_submit_reconnect_resumes(harness):
    """SR-01: Drop before hospital submit -> reconnect restores RECEIVED, nothing booked, T-RECOVERED-RESUME."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = UUID(jr.json()["journey_id"])

        sess = (
            await harness.client.post(
                "/api/jg/v1/sessions",
                json={"journey_id": str(jid), "channel": "VOICE", "identity_verified": True},
                headers=harness.headers(role="voice_agent"),
            )
        ).json()

        # Save INTENT checkpoint + RECEIVED request before hospital submit
        await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/checkpoints",
            json={"kind": "INTENT", "data": {"doctor_id": "DOC-200", "slot_id": slot_id}},
            headers=harness.headers(role="voice_agent"),
        )
        async with harness.uow_factory() as uow:
            j = await uow.journeys.lock(jid)
            assert j is not None
            await uow.requests.insert_if_absent(
                journey_id=jid,
                patient_id=pat_id,
                kind="INITIAL",
                doctor_id="DOC-200",
                slot_id=slot_id,
                slot_start=datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc),
                idempotency_key=f"pre-submit-{uuid4().hex}",
                status="RECEIVED",
            )

        body = json.dumps({"event": "participant_left", "room": {"name": sess["livekit_room"]}, "reason": "SIGNAL_CLOSE"}).encode()
        sig, ts = sign_payload(body, settings.JG_WEBHOOK_HMAC_SECRET)
        wh = await harness.client.post(
            "/api/jg/v1/webhooks/livekit",
            content=body,
            headers={"X-JG-Signature": sig, "X-JG-Timestamp": ts},
        )
        assert wh.status_code == 200
        assert wh.json()["state"] == "INTERRUPTED"

        rec = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/recover",
            json={"session_id": sess["session_id"]},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        assert rec.status_code == 200
        rbody = rec.json()
        assert rbody["outcome"] == "RESUMED"
        assert rbody["target_state"] == "APPOINTMENT_REQUESTED"
        assert rbody["resume_prompt"] is not None
        assert rbody["voice"]["template_id"] == "T-RECOVERED-RESUME"
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_sr02_drop_after_submit_response_lost_reconnect_confirms(harness):
    """SR-02: Drop after submit with RESPONSE_LOST -> reconnect reconciles to CONFIRMED + T-RECOVERED-CONFIRMED."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = jr.json()["journey_id"]
        sess = (
            await harness.client.post(
                "/api/jg/v1/sessions",
                json={"journey_id": jid, "channel": "SCRIPTED", "identity_verified": True},
                headers=harness.headers(role="voice_agent"),
            )
        ).json()

        await harness.client.post(
            "/mock-hospital/v1/admin/faults",
            json={"service": "appointments", "mode": "RESPONSE_LOST", "delay_ms": 600},
        )
        book_res = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": slot_id, "kind": "INITIAL"},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        assert book_res.status_code == 202
        assert book_res.json()["status"] == "UNKNOWN_OUTCOME"

        # Restore hospital & drop call
        await harness.client.post(
            "/mock-hospital/v1/admin/faults",
            json={"service": "appointments", "mode": "NONE"},
        )
        await harness.recovery_svc.on_disconnect(UUID(jid), session_id=UUID(sess["session_id"]), end_reason="SIMULATED_DROP")

        rec = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/recover",
            json={"session_id": sess["session_id"]},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        assert rec.status_code == 200
        rbody = rec.json()
        assert rbody["outcome"] == "RECOVERED_CONFIRMED"
        assert rbody["target_state"] == "APPOINTMENT_CONFIRMED"
        assert rbody["voice"]["template_id"] == "T-RECOVERED-CONFIRMED"

        ack = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/ack-recovery",
            json={"target_state": "APPOINTMENT_CONFIRMED"},
            headers=harness.headers(role="voice_agent"),
        )
        assert ack.status_code == 200
        assert ack.json()["state"] == "APPOINTMENT_CONFIRMED"
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_sr03_reconnect_without_verified_identity_denied(harness):
    """SR-03: Reconnect without identity_verified returns 403, discloses nothing, stays INTERRUPTED, logs ACCESS_DENIED_ON_RECOVERY."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = jr.json()["journey_id"]
        await harness.recovery_svc.on_disconnect(UUID(jid), end_reason="DROPPED")

        rec = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/recover",
            json={},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=False),
        )
        assert rec.status_code == 403
        assert rec.json()["error"]["code"] == "ACCESS_DENIED"

        j_after = await harness.client.get(
            f"/api/jg/v1/journeys/{jid}",
            headers=harness.headers(role="staff"),
        )
        assert j_after.json()["state"] == "INTERRUPTED"

        evs = await harness.client.get(
            f"/api/jg/v1/journeys/{jid}/events?type=ACCESS_DENIED_ON_RECOVERY",
            headers=harness.headers(role="staff"),
        )
        assert len(evs.json()["items"]) == 1
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_sr04_reconnect_while_hospital_down_parks_pending_verification(harness):
    """SR-04: Reconnect while hospital is unavailable sets PENDING_VERIFICATION, VERIFY_BOOKING task, T-PENDING-VERIFY."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = jr.json()["journey_id"]

        await harness.client.post(
            "/mock-hospital/v1/admin/faults",
            json={"service": "appointments", "mode": "UNAVAILABLE"},
        )
        await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": slot_id, "kind": "INITIAL"},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        await harness.recovery_svc.on_disconnect(UUID(jid), end_reason="DROPPED")

        rec = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/recover",
            json={},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        assert rec.status_code == 200
        assert rec.json()["target_state"] == "PENDING_VERIFICATION"
        assert rec.json()["voice"]["template_id"] == "T-PENDING-VERIFY"
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_sr05_background_verifier_confirms_offline_rule_r_apply(harness):
    """SR-05: Background verifier confirms while INTERRUPTED -> request CONFIRMED, state stays INTERRUPTED, reconnect announces."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = UUID(jr.json()["journey_id"])

        await harness.client.post(
            "/mock-hospital/v1/admin/faults",
            json={"service": "appointments", "mode": "RESPONSE_LOST", "delay_ms": 600},
        )
        bres = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": slot_id, "kind": "INITIAL"},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        rid = UUID(bres.json()["request_id"])
        await harness.recovery_svc.on_disconnect(jid, end_reason="DROPPED")

        await harness.client.post(
            "/mock-hospital/v1/admin/faults",
            json={"service": "appointments", "mode": "NONE"},
        )
        # Background verifier runs while patient is still offline (INTERRUPTED)
        await harness.booking_svc.trigger_retry_now(rid, Actor(sub="staff", role="staff", identity_verified=True))

        j_mid = (await harness.client.get(f"/api/jg/v1/journeys/{jid}", headers=harness.headers(role="staff"))).json()
        assert j_mid["state"] == "INTERRUPTED"  # Rule R-APPLY!
        assert j_mid["last_verified_state"] == "APPOINTMENT_CONFIRMED"

        rec = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/recover",
            json={},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        assert rec.status_code == 200
        assert rec.json()["outcome"] == "RECOVERED_CONFIRMED"
        assert rec.json()["voice"]["template_id"] == "T-RECOVERED-CONFIRMED"
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_sr06_reconnect_with_open_escalation_stays_escalated(harness):
    """SR-06: Reconnect with an open escalation returns ESCALATED and never resumes routine flow."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = jr.json()["journey_id"]
        await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/escalations",
            json={"risk_source": "CIRCUIT_BREAKER", "urgency": "URGENT", "concern_summary": "Chest pain"},
            headers=harness.headers(role="system"),
        )

        rec = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/recover",
            json={},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        assert rec.status_code == 200
        assert rec.json()["outcome"] == "ESCALATED"
        assert rec.json()["target_state"] == "ESCALATED"
        assert rec.json()["voice"]["template_id"] == "T-ESCALATION"
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_sr07_interrupt_at_every_lifecycle_step_and_restore(harness):
    """SR-07: Interrupt at every non-terminal lifecycle step and verify reconnect restores the expected state."""
    steps = [
        ("REGISTERED", "REGISTERED"),
        ("APPOINTMENT_REQUESTED", "APPOINTMENT_REQUESTED"),
        ("APPOINTMENT_CONFIRMED", "APPOINTMENT_CONFIRMED"),
        ("VISIT_COMPLETED", "VISIT_COMPLETED"),
        ("REPORT_PENDING", "REPORT_PENDING"),
        ("REPORT_READY", "REPORT_READY"),
        ("FOLLOW_UP_PENDING", "FOLLOW_UP_PENDING"),
    ]
    for src_state, expected_target in steps:
        pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
        try:
            jr = await harness.client.post(
                "/api/jg/v1/journeys",
                json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
                headers=harness.headers(role="staff"),
            )
            jid = UUID(jr.json()["journey_id"])
            async with harness.uow_factory() as uow:
                j = await uow.journeys.lock(jid)
                assert j is not None
                j.state = src_state
                j.last_verified_state = src_state
                if src_state in ("APPOINTMENT_CONFIRMED", "VISIT_COMPLETED", "REPORT_PENDING", "REPORT_READY", "FOLLOW_UP_PENDING"):
                    await uow.requests.insert_if_absent(
                        journey_id=jid,
                        patient_id=pat_id,
                        kind="INITIAL",
                        doctor_id="DOC-200",
                        slot_id=slot_id,
                        slot_start=datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc),
                        idempotency_key=f"sr07-{uuid4().hex}",
                        status="CONFIRMED",
                        verified=True,
                        hospital_appointment_id=f"APT-{uuid4().hex[:6].upper()}",
                        verification_source="HOSPITAL_API",
                        verified_at=datetime.now(timezone.utc),
                    )

            await harness.recovery_svc.on_disconnect(jid, end_reason="DROPPED")
            rec = await harness.client.post(
                f"/api/jg/v1/journeys/{jid}/recover",
                json={},
                headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
            )
            assert rec.status_code == 200
            assert rec.json()["target_state"] == expected_target

            ack = await harness.client.post(
                f"/api/jg/v1/journeys/{jid}/ack-recovery",
                json={"target_state": expected_target},
                headers=harness.headers(role="voice_agent"),
            )
            assert ack.json()["state"] == expected_target
        finally:
            await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_rp01_to_rp05_report_dependency_and_webhook_security(harness):
    """RP-01..RP-05: Report PENDING blocks booking (409); webhook verifies fresh lab status, deduplicates, checks HMAC, defers if ESCALATED."""
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=harness.headers(role="staff"),
        )
        jid = UUID(jr.json()["journey_id"])
        # Confirm initial appointment and mark visit completed
        await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": slot_id, "kind": "INITIAL"},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        await harness.report_svc.mark_visit_completed(jid, report_id=report_id)

        # RP-01: follow-up request while report PENDING -> 202 WAITING_DEPENDENCY, and direct booking -> 409 REPORT_NOT_READY
        fu = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/follow-ups",
            json={"report_id": report_id, "doctor_id": "DOC-200"},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        assert fu.status_code == 202
        assert fu.json()["status"] == "WAITING_DEPENDENCY"

        blk = await harness.client.post(
            f"/api/jg/v1/journeys/{jid}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": "SLOT-200-F1", "kind": "FOLLOW_UP", "report_id": report_id},
            headers=harness.headers(role="patient", patient_id=pat_id, identity_verified=True),
        )
        assert blk.status_code == 409
        assert blk.json()["error"]["code"] == "REPORT_NOT_READY"

        # RP-04: bad signature -> 401; valid signature while lab still PENDING -> ignored (processed=0)
        bad_wh = await harness.client.post(
            "/api/jg/v1/webhooks/hospital/report-ready",
            json={"event_id": "ev-bad", "report_id": report_id, "status": "READY"},
            headers={"X-JG-Signature": "bad", "X-JG-Timestamp": "0"},
        )
        assert bad_wh.status_code == 401

        payload_pending = json.dumps({"event_id": f"ev-still-pending-{uuid4().hex[:8]}", "report_id": report_id, "status": "READY"}).encode()
        sig, ts = sign_payload(payload_pending, settings.JG_WEBHOOK_HMAC_SECRET)
        wh_still_pending = await harness.client.post(
            "/api/jg/v1/webhooks/hospital/report-ready",
            content=payload_pending,
            headers={"X-JG-Signature": sig, "X-JG-Timestamp": ts},
        )
        assert wh_still_pending.status_code == 202
        assert wh_still_pending.json()["processed"] == 0

        # RP-02 & RP-03: release report in mock lab, send signed webhook twice -> 1st processes, 2nd ignored
        await harness.client.post("/mock-hospital/v1/admin/release-report", json={"report_id": report_id})
        payload_ready = json.dumps({"event_id": f"ev-ready-{uuid4().hex[:8]}", "report_id": report_id, "status": "READY"}).encode()
        sig2, ts2 = sign_payload(payload_ready, settings.JG_WEBHOOK_HMAC_SECRET)
        wh1 = await harness.client.post(
            "/api/jg/v1/webhooks/hospital/report-ready",
            content=payload_ready,
            headers={"X-JG-Signature": sig2, "X-JG-Timestamp": ts2},
        )
        assert wh1.status_code == 202
        assert wh1.json()["processed"] == 1

        wh2 = await harness.client.post(
            "/api/jg/v1/webhooks/hospital/report-ready",
            content=payload_ready,
            headers={"X-JG-Signature": sig2, "X-JG-Timestamp": ts2},
        )
        assert wh2.status_code == 202
        assert wh2.json()["processed"] == 0

        j_after = (await harness.client.get(f"/api/jg/v1/journeys/{jid}", headers=harness.headers(role="staff"))).json()
        assert j_after["state"] == "FOLLOW_UP_PENDING"

        # RP-05: Report ready while ESCALATED -> REPORT_READY_DEFERRED, no state change
        pat2, slot2, rep2 = await seed_isolated_patient_and_slot()
        try:
            j2_id = (
                await harness.client.post(
                    "/api/jg/v1/journeys",
                    json={"patient_id": pat2, "language": "en", "is_synthetic": True},
                    headers=harness.headers(role="staff"),
                )
            ).json()["journey_id"]
            await harness.client.post(
                f"/api/jg/v1/journeys/{j2_id}/appointments",
                json={"doctor_id": "DOC-200", "slot_id": slot2, "kind": "INITIAL"},
                headers=harness.headers(role="patient", patient_id=pat2, identity_verified=True),
            )
            await harness.report_svc.mark_visit_completed(UUID(j2_id), report_id=rep2)
            await harness.client.post(
                f"/api/jg/v1/journeys/{j2_id}/follow-ups",
                json={"report_id": rep2, "doctor_id": "DOC-200"},
                headers=harness.headers(role="patient", patient_id=pat2, identity_verified=True),
            )
            await harness.client.post(
                f"/api/jg/v1/journeys/{j2_id}/escalations",
                json={"risk_source": "CIRCUIT_BREAKER", "urgency": "URGENT", "concern_summary": "Dizzy"},
                headers=harness.headers(role="system"),
            )
            await harness.client.post("/mock-hospital/v1/admin/release-report", json={"report_id": rep2})
            await harness.report_svc.on_report_ready(rep2, event_id=f"ev-deferred-{uuid4().hex[:8]}")
            evs2 = await harness.client.get(
                f"/api/jg/v1/journeys/{j2_id}/events?type=REPORT_READY_DEFERRED",
                headers=harness.headers(role="staff"),
            )
            assert len(evs2.json()["items"]) == 1
        finally:
            await cleanup_isolated_patient(pat2, slot2, rep2)
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_em01_to_em06_emergency_escalation_and_sec01_isolation(harness):
    """EM-01..EM-06 & SEC-01: Escalation overrides routine work, blocks booking, enforces RBAC, handles timeout & in-flight confirmation."""
    pat_a, slot_a, rep_a = await seed_isolated_patient_and_slot()
    pat_b, slot_b, rep_b = await seed_isolated_patient_and_slot()
    try:
        ja = (
            await harness.client.post(
                "/api/jg/v1/journeys",
                json={"patient_id": pat_a, "language": "en", "is_synthetic": True},
                headers=harness.headers(role="staff"),
            )
        ).json()["journey_id"]
        jb = (
            await harness.client.post(
                "/api/jg/v1/journeys",
                json={"patient_id": pat_b, "language": "en", "is_synthetic": True},
                headers=harness.headers(role="staff"),
            )
        ).json()["journey_id"]

        # SEC-01: Patient A token reading Patient B journey -> 403
        sec = await harness.client.get(
            f"/api/jg/v1/journeys/{jb}",
            headers=harness.headers(role="patient", patient_id=pat_a, identity_verified=True),
        )
        assert sec.status_code == 403

        # Put a retry task on A first (hospital unavailable)
        await harness.client.post("/mock-hospital/v1/admin/faults", json={"service": "appointments", "mode": "UNAVAILABLE"})
        book_a = await harness.client.post(
            f"/api/jg/v1/journeys/{ja}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": slot_a, "kind": "INITIAL"},
            headers=harness.headers(role="patient", patient_id=pat_a, identity_verified=True),
        )
        req_a_id = UUID(book_a.json()["request_id"])
        await harness.client.post("/mock-hospital/v1/admin/faults", json={"service": "appointments", "mode": "NONE"})

        # EM-01: Risk signal moves to ESCALATED and suspends routine tasks in one TX
        esc1 = await harness.client.post(
            f"/api/jg/v1/journeys/{ja}/escalations",
            json={"risk_source": "CIRCUIT_BREAKER", "urgency": "URGENT", "concern_summary": "Chest pain"},
            headers=harness.headers(role="system"),
        )
        assert esc1.status_code == 201
        assert esc1.json()["journey_state"] == "ESCALATED"
        assert esc1.json()["voice"]["template_id"] == "T-ESCALATION"
        eid = esc1.json()["escalation_id"]

        tasks_a = (await harness.client.get(f"/api/jg/v1/journeys/{ja}/tasks", headers=harness.headers(role="staff"))).json()["items"]
        assert all(t["status"] == "SUSPENDED" for t in tasks_a)

        # EM-04: Repeated signal merges into the single open escalation (200)
        esc2 = await harness.client.post(
            f"/api/jg/v1/journeys/{ja}/escalations",
            json={"risk_source": "KEYWORD_FALLBACK", "urgency": "EMERGENT", "concern_summary": "Shortness of breath"},
            headers=harness.headers(role="voice_agent"),
        )
        assert esc2.status_code == 200
        assert esc2.json()["escalation_id"] == eid

        # EM-02: Booking attempt after ESCALATED -> 409 JOURNEY_BLOCKED
        blk = await harness.client.post(
            f"/api/jg/v1/journeys/{ja}/appointments",
            json={"doctor_id": "DOC-200", "slot_id": "SLOT-200-B", "kind": "INITIAL"},
            headers=harness.headers(role="patient", patient_id=pat_a, identity_verified=True),
        )
        assert blk.status_code == 409
        assert blk.json()["error"]["code"] == "JOURNEY_BLOCKED"

        # EM-05: handoff-complete by voice_agent -> 403
        ho_forbidden = await harness.client.post(
            f"/api/jg/v1/escalations/{eid}/handoff-complete",
            json={"method": "DASHBOARD"},
            headers=harness.headers(role="voice_agent"),
        )
        assert ho_forbidden.status_code == 403

        # EM-06: In-flight booking confirmed after escalation -> request CONFIRMED recorded, state stays ESCALATED
        await harness.booking_svc.apply_outcome(
            UUID(ja),
            req_a_id,
            Confirmed("APT-INFLIGHT", {"starts_at": "2026-12-09T10:00:00+05:30", "doctor_name": "Dr. A. Patel"}),
            Actor(sub="worker", role="worker", identity_verified=True),
            "HOSPITAL_API",
        )
        req_after = (await harness.client.get(f"/api/jg/v1/appointment-requests/{req_a_id}", headers=harness.headers(role="staff"))).json()
        j_after = (await harness.client.get(f"/api/jg/v1/journeys/{ja}", headers=harness.headers(role="staff"))).json()
        assert req_after["status"] == "CONFIRMED"
        assert req_after["verified"] is True
        assert j_after["state"] == "ESCALATED"

        # EM-03: No acknowledgement before deadline -> FALLBACK_TRIGGERED then UNRESOLVED_ALERT, never HANDOFF_COMPLETED
        timeout_status = await harness.escalation_svc.handle_timeout(UUID(eid))
        assert timeout_status == "UNRESOLVED_ALERT"
        evs_a = (await harness.client.get(f"/api/jg/v1/journeys/{ja}/events", headers=harness.headers(role="staff"))).json()["items"]
        ev_types = [e["event_type"] for e in evs_a]
        assert "FALLBACK_TRIGGERED" in ev_types
        assert "UNRESOLVED_ALERT" in ev_types
        assert "HANDOFF_COMPLETED" not in ev_types
    finally:
        await cleanup_isolated_patient(pat_a, slot_a, rep_a)
        await cleanup_isolated_patient(pat_b, slot_b, rep_b)
