import pytest

from app.voice_agent import LiveKitBridge, VoiceAgentBridge, VoiceTemplateRenderer
from tests.conftest import cleanup_isolated_patient, seed_isolated_patient_and_slot


@pytest.mark.asyncio
async def test_phase8_g1_template_guard_and_i18n():
    renderer = VoiceTemplateRenderer()
    # Unverified confirmation must raise PermissionError under strict G1 guard
    with pytest.raises(PermissionError):
        renderer.render("T-CONFIRMED", {"doctor": "Dr. A. Patel"}, verified=False, strict=True)

    # Non-strict mode downgrades unverified confirmation to T-PENDING-VERIFY
    text, eff_id = renderer.render(
        "T-CONFIRMED", {"doctor": "Dr. A. Patel"}, verified=False, strict=False
    )
    assert eff_id == "T-PENDING-VERIFY"
    assert "still checking" in text

    # Verified confirmation renders in both EN and HI cleanly
    en_text, en_id = renderer.render(
        "T-CONFIRMED",
        {"doctor": "Dr. A. Patel", "date": "2026-12-09", "time": "10:00", "ref": "APT-1"},
        verified=True,
        language="en",
    )
    hi_text, hi_id = renderer.render(
        "T-CONFIRMED",
        {"doctor": "Dr. A. Patel", "date": "2026-12-09", "time": "10:00", "ref": "APT-1"},
        verified=True,
        language="hi",
    )
    assert en_id == "T-CONFIRMED" and "APT-1" in en_text
    assert hi_id == "T-CONFIRMED" and "APT-1" in hi_text


@pytest.mark.asyncio
async def test_phase8_voice_tools_livekit_disconnect_and_emergency(harness):
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    voice_token = harness.token(role="voice_agent", patient_id=pat_id, identity_verified=True)
    staff_headers = harness.headers(role="staff")

    try:
        # Open isolated journey for this test
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=staff_headers,
        )
        assert jr.status_code in (200, 201)
        journey_id = jr.json()["journey_id"]
        journey_code = jr.json()["journey_code"]

        disabled_bridge = VoiceAgentBridge(harness.client, voice_token, enabled=False)
        assert (await disabled_bridge.get_patient_context(pat_id)) == {
            "jg_enabled": False,
            "next_actions": [],
        }

        bridge = VoiceAgentBridge(harness.client, voice_token, enabled=True)
        lk = LiveKitBridge(harness.client, voice_token)

        # 1. Context lookup
        ctx = await bridge.get_patient_context(pat_id)
        assert ctx["journey_id"] == journey_id
        assert ctx["journey_code"] == journey_code

        # 2. Open LiveKit session + heartbeat + save INTENT checkpoint
        room_name = f"jg-sess-{journey_code.lower()}"
        sess = await lk.open_session(journey_id, livekit_room=room_name)
        await lk.heartbeat(sess["session_id"])
        ckpt = await bridge.save_progress(
            journey_id,
            {"slot_id": slot_id, "doctor_id": "DOC-200"},
            session_id=sess["session_id"],
        )
        assert ckpt["saved"] is True

        # 3. LiveKit unexpected drop triggers INTERRUPTED -> recover_journey returns T-RECOVERED-RESUME
        drop_res = await lk.emit_disconnect_webhook(room_name=room_name)
        assert drop_res.get("handled") is True

        rec = await bridge.recover_journey(journey_id, session_id=sess["session_id"])
        assert rec["delivered_template_id"] == "T-RECOVERED-RESUME"

        # 4. Book appointment -> verified booking + template-delivered logged
        booked = await bridge.book_appointment(
            journey_id,
            doctor_id="DOC-200",
            slot_id=slot_id,
            session_id=sess["session_id"],
        )
        assert booked["verified"] is True
        assert booked["delivered_template_id"] == "T-CONFIRMED"

        # G1 server check: unverified template-delivered of confirmation rejected with 403
        bad_tpl = await harness.client.post(
            f"/api/jg/v1/journeys/{journey_id}/template-delivered",
            json={"template_id": "T-CONFIRMED", "verified": False},
            headers={"Authorization": f"Bearer {voice_token}"},
        )
        assert bad_tpl.status_code == 403

        # 5. Check reports + request follow-up while PENDING -> returns T-REPORT-PENDING (202)
        #    and attempting FOLLOW_UP booking directly while PENDING returns 409
        rep_status = await bridge.check_report_status(journey_id)
        assert rep_status["template_id"] == "T-REPORT-STATUS-PENDING"  # a status check saves nothing

        fu_wait = await bridge.request_follow_up(
            journey_id,
            report_id=report_id,
            doctor_id="DOC-200",
            session_id=sess["session_id"],
        )
        assert fu_wait["status"] == "WAITING_DEPENDENCY"
        assert fu_wait["delivered_template_id"] == "T-REPORT-PENDING"

        fu_blocked = await bridge.book_appointment(
            journey_id,
            doctor_id="DOC-200",
            slot_id="SLOT-200-F1",
            kind="FOLLOW_UP",
            report_id=report_id,
            session_id=sess["session_id"],
        )
        assert fu_blocked["error"] is True
        assert fu_blocked["status_code"] == 409

        # 6. Utterance with urgent symptom triggers KEYWORD_FALLBACK -> ESCALATED -> blocks booking
        esc = await bridge.handle_utterance_safety_check(
            journey_id,
            "I have severe chest pain right now",
            unfinished_request={"slot_id": "SLOT-200-B"},
            session_id=sess["session_id"],
        )
        assert esc is not None
        assert esc["delivered_template_id"] == "T-ESCALATION"
        assert "112" in esc["spoken_text"]

        blocked_booking = await bridge.book_appointment(
            journey_id,
            doctor_id="DOC-200",
            slot_id="SLOT-200-B",
            session_id=sess["session_id"],
        )
        assert blocked_booking["error"] is True
        assert blocked_booking["status_code"] == 409

        # Verify events recorded template delivery & escalation
        ev_resp = await harness.client.get(
            f"/api/jg/v1/journeys/{journey_id}/events",
            headers=staff_headers,
        )
        ev_types = [e["event_type"] for e in ev_resp.json()["items"]]
        assert "TEMPLATE_DELIVERED" in ev_types
        assert "ESCALATION_RAISED" in ev_types
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)
