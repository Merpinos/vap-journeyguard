import base64

import pytest
from starlette.testclient import TestClient

from app.journeyguard.config import settings
from app.main import create_app
from app.voice_agent.orchestrator import VoiceReceptionistOrchestrator
from app.voice_agent.speech import SmallestSpeechClient
from tests.conftest import cleanup_isolated_patient, seed_isolated_patient_and_slot


@pytest.mark.asyncio
async def test_phase11_register_slots_and_voice_status_no_secrets(harness):
    staff_hdrs = harness.headers(role="staff")

    # 1. /voice/status must NEVER leak API keys
    st = await harness.client.get("/api/jg/v1/voice/status", headers=staff_hdrs)
    assert st.status_code == 200
    body_str = st.text
    if settings.SMALLEST_API_KEY:
        assert settings.SMALLEST_API_KEY not in body_str
    if settings.OPENAI_API_KEY:
        assert settings.OPENAI_API_KEY not in body_str
    assert "api_key" not in body_str.lower()
    assert st.json()["llm_model"] == settings.OPENAI_CHAT_MODEL

    # 2. /slots lists seeded cardiology slots
    slots = await harness.client.get("/api/jg/v1/slots?department=Cardiology", headers=staff_hdrs)
    assert slots.status_code == 200
    slot_ids = {s["slot_id"] for s in slots.json()["slots"]}
    assert "SLOT-200-A" in slot_ids

    # 3. /patients/register creates synthetic patient + REGISTERED journey cleanly
    reg = await harness.client.post(
        "/api/jg/v1/patients/register",
        json={"full_name": "Priya Nair", "phone": "9999900001", "language": "en", "is_synthetic": True},
        headers=staff_hdrs,
    )
    assert reg.status_code == 201
    reg_data = reg.json()
    pat_id = reg_data["patient_id"]
    jid = reg_data["journey_id"]
    assert reg_data["state"] == "REGISTERED"

    # Cleanup registered synthetic patient
    await cleanup_isolated_patient(pat_id, "NO-SLOT", "NO-REP")


@pytest.mark.asyncio
async def test_phase11_voice_turn_journeys_offline_safe(harness, monkeypatch):
    """
    Tests /api/jg/v1/voice/turn deterministically without external network calls
    across grounded prep Q&A, medical-advice refusal, and emergency escalation override.
    """
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "SMALLEST_API_KEY", "")

    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    staff_hdrs = harness.headers(role="staff")
    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=staff_hdrs,
        )
        jid = jr.json()["journey_id"]

        # Turn 1: Grounded preparation query
        t1 = await harness.client.post(
            "/api/jg/v1/voice/turn",
            json={
                "utterance": "Do I need fasting before my lipid profile blood panel?",
                "patient_id": pat_id,
                "journey_id": jid,
                "session_id": f"sess-{pat_id}",
                "synthesize_audio": False,
            },
            headers=staff_hdrs,
        )
        assert t1.status_code == 200
        d1 = t1.json()
        assert "10 to 12 hours" in d1["reply_text"]
        assert d1["grounded_sources"][0]["doc_id"] == "KB-PREP-FASTING-BLOOD"

        # Turn 2: Clinical medical-advice boundary refusal
        t2 = await harness.client.post(
            "/api/jg/v1/voice/turn",
            json={
                "utterance": "Which antibiotic should I take for my fever?",
                "patient_id": pat_id,
                "journey_id": jid,
                "session_id": f"sess-{pat_id}",
                "synthesize_audio": False,
            },
            headers=staff_hdrs,
        )
        assert t2.status_code == 200
        assert t2.json()["safety_trigger"]["category"] == "MEDICAL_ADVICE_REFUSAL"
        assert "not a doctor" in t2.json()["reply_text"].lower()

        # Turn 3: Urgent red-flag triggers deterministic ESCALATED transition
        t3 = await harness.client.post(
            "/api/jg/v1/voice/turn",
            json={
                "utterance": "I am having severe chest pain right now",
                "patient_id": pat_id,
                "journey_id": jid,
                "session_id": f"sess-{pat_id}",
                "synthesize_audio": False,
            },
            headers=staff_hdrs,
        )
        assert t3.status_code == 200
        d3 = t3.json()
        assert d3["safety_trigger"]["must_escalate"] is True
        assert d3["journey_state"] == "ESCALATED"
        assert "112" in d3["reply_text"]
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_phase11_live_smallest_and_gpt5_nano_audio_roundtrip(harness):
    """
    Live end-to-end voice test using Smallest AI TTS -> Smallest Pulse STT -> gpt-5-nano -> Smallest TTS.
    Skipped cleanly if API keys are absent (e.g. keyless CI).
    """
    if not settings.SMALLEST_API_KEY or not settings.OPENAI_API_KEY:
        pytest.skip("SMALLEST_API_KEY or OPENAI_API_KEY not configured")

    speech = SmallestSpeechClient()
    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    staff_hdrs = harness.headers(role="staff")

    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=staff_hdrs,
        )
        jid = jr.json()["journey_id"]

        # Generate spoken caller audio using Smallest AI Lightning TTS
        caller_wav, _ = await speech.synthesize_wav(
            "What are the hospital OPD visiting hours on Saturday?"
        )
        audio_b64 = base64.b64encode(caller_wav).decode("ascii")

        resp = await harness.client.post(
            "/api/jg/v1/voice/turn",
            json={
                "audio_wav_b64": audio_b64,
                "patient_id": pat_id,
                "journey_id": jid,
                "session_id": f"live-{pat_id}",
                "language_hint": "en",
                "synthesize_audio": True,
            },
            headers=staff_hdrs,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["transcript"]) > 5
        assert len(data["reply_text"]) > 10
        assert data["audio_wav_b64"] is not None
        out_wav = base64.b64decode(data["audio_wav_b64"])
        assert out_wav[:4] == b"RIFF"
        assert "stt_ms" in data["latencies_ms"]
        assert "tts_ms" in data["latencies_ms"]
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_phase12_streaming_orchestrator_events_and_ws_protocol(harness, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "SMALLEST_API_KEY", "")

    pat_id, slot_id, report_id = await seed_isolated_patient_and_slot()
    staff_token = harness.token(role="staff", patient_id=pat_id)
    staff_hdrs = {"Authorization": f"Bearer {staff_token}"}

    try:
        jr = await harness.client.post(
            "/api/jg/v1/journeys",
            json={"patient_id": pat_id, "language": "en", "is_synthetic": True},
            headers=staff_hdrs,
        )
        jid = jr.json()["journey_id"]

        # 1. Verify VoiceReceptionistOrchestrator.stream_turn_events emits ordered streaming events
        orch = VoiceReceptionistOrchestrator()
        events = [
            ev
            async for ev in orch.stream_turn_events(
                api_client=harness.client,
                token=harness.token(role="voice_agent", patient_id=pat_id),
                turn_id="t-stream-1",
                utterance="Do I need fasting for lipid profile?",
                patient_id=pat_id,
                journey_id=jid,
                session_id=f"ws-{pat_id}",
                synthesize_audio=False,
            )
        ]
        ev_types = [e["type"] for e in events]
        assert ev_types[0] == "stt.final"
        assert "thinking" == events[1].get("state")
        assert "reply.text" in ev_types
        assert ev_types[-1] == "turn.complete"

        # 2. Verify /api/jg/v1/voice/ws handshake, greet, text_utterance, interrupt, and hangup
        ws_app = create_app()
        with TestClient(ws_app) as sync_client:
            with sync_client.websocket_connect("/api/jg/v1/voice/ws") as ws:
                ws.send_json({
                    "token": staff_token,
                    "patient_id": pat_id,
                    "journey_id": jid,
                    "greet": True,
                    "synthesize_audio": False,
                })
                seen_types: list[str] = []
                for _ in range(5):
                    frame = ws.receive_json()
                    seen_types.append(frame["type"])
                    if frame.get("type") == "state" and frame.get("state") == "listening":
                        break
                assert "ready" in seen_types
                assert "reply.text" in seen_types

                ws.send_json({"type": "interrupt"})
                inter = ws.receive_json()
                assert inter["type"] == "interrupted"
                assert ws.receive_json()["state"] == "listening"

                ws.send_json({"type": "ping"})
                assert ws.receive_json()["type"] == "pong"

                ws.send_json({"type": "hangup"})
    finally:
        await cleanup_isolated_patient(pat_id, slot_id, report_id)


@pytest.mark.asyncio
async def test_phase13_indian_slots_fuzzy_booking_patient_record_and_autorun(harness, monkeypatch):
    """
    Verifies enriched 10-department Indian doctors/IST slots, fuzzy voice slot booking,
    PostgreSQL stored patient record inspection, and Simulation Lab auto-run scenarios.
    """
    import asyncpg
    from app.mock_hospital.seed import _asyncpg_dsn, run_seed

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "SMALLEST_API_KEY", "")

    await run_seed()

    staff_hdrs = harness.headers(role="staff")
    judge_hdrs = harness.headers(role="judge")

    # 1. Verify IST-formatted Indian doctors directory across departments
    slots_r = await harness.client.get("/api/jg/v1/slots", headers=staff_hdrs)
    assert slots_r.status_code == 200
    all_slots = slots_r.json()["slots"]
    depts = {s["department"] for s in all_slots}
    assert {"Cardiology", "General Medicine", "Orthopedics", "Pediatrics", "Dermatology"}.issubset(depts)
    sample_priya = next((s for s in all_slots if s["slot_id"] == "SLOT-201-B"), None)
    assert sample_priya is not None
    assert "Priya Sharma" in sample_priya["doctor_name"]
    assert "IST" in (sample_priya.get("display_time_ist") or "")

    # 2. Register patient and fuzzy-book Dr. Priya Sharma at 11:00 AM
    reg = await harness.client.post(
        "/api/jg/v1/patients/register",
        json={"full_name": "Kavita Demo", "phone": "9999911111", "language": "en", "is_synthetic": True},
        headers=staff_hdrs,
    )
    assert reg.status_code == 201
    pat_id = reg.json()["patient_id"]
    jid = reg.json()["journey_id"]
    booked_slot = "SLOT-201-B"

    try:
        turn = await harness.client.post(
            "/api/jg/v1/voice/turn",
            json={
                "utterance": "Please book an appointment with Dr. Priya Sharma at 11:00 AM.",
                "patient_id": pat_id,
                "journey_id": jid,
                "session_id": f"sess-fuzzy-{pat_id}",
                "synthesize_audio": False,
            },
            headers=staff_hdrs,
        )
        assert turn.status_code == 200
        tdata = turn.json()
        assert tdata["journey_state"] == "APPOINTMENT_CONFIRMED"
        book_tc = next(tc for tc in tdata["tool_calls"] if tc["name"] == "book_appointment")
        assert book_tc["result"]["verified"] is True
        booked_slot = book_tc["result"]["slot_id"]
        # Dr. Priya Sharma's seeded 11:00 slot, or her next open one once that fixed seed date has passed.
        assert booked_slot.startswith("SLOT-201"), booked_slot

        # 3. Verify GET /patients/{id}/record returns stored PostgreSQL tables + confirmed booking
        rec = await harness.client.get(f"/api/jg/v1/patients/{pat_id}/record", headers=staff_hdrs)
        assert rec.status_code == 200
        rdata = rec.json()
        assert rdata["patient"]["patient_id"] == pat_id
        assert rdata["journey"]["state"] == "APPOINTMENT_CONFIRMED"
        assert rdata["storage_tables"]["appointments"].startswith("journeyguard.appointment_requests")
        assert any(a["slot_id"] == booked_slot and a["verified"] for a in rdata["appointment_requests"])
    finally:
        await cleanup_isolated_patient(pat_id, "NO-SLOT", "NO-REP")
        conn = await asyncpg.connect(_asyncpg_dsn(settings.ADMIN_DATABASE_URL))
        try:
            await conn.execute(
                "UPDATE mock_hospital.slots SET status = 'OPEN' WHERE slot_id = ANY($1::text[])",
                ["SLOT-201-B", booked_slot],
            )
        finally:
            await conn.close()

    # 4. Verify Simulation Lab 1-click auto-run passes all assertions cleanly
    for sc in ("CALL_DROP", "REPORT_DELAY"):
        ar = await harness.client.post(
            "/api/jg/v1/simulation/auto-run",
            json={"scenario_code": sc},
            headers=judge_hdrs,
        )
        assert ar.status_code == 201
        adata = ar.json()
        assert adata["assertions"]
        assert all(a["passed"] for a in adata["assertions"]), adata
