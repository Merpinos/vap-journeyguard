# VAP JourneyGuard — Demonstration & Operations Runbook

## 1. Pre-Flight Checklist (5 Minutes Before Demo)

1. Verify Docker containers are healthy:
   ```powershell
   docker compose -f infra/docker-compose.jg.yml up -d
   docker compose -f infra/docker-compose.jg.yml ps
   ```
   Confirm `jg-postgres` (`5432`) and `jg-redis` (`6379`) show `healthy`.
2. Ensure database migrations and seed data are current:
   ```powershell
   Set-Location backend
   .\.venv\Scripts\alembic.exe upgrade head
   $env:PYTHONPATH = "."
   .\.venv\Scripts\python.exe -m app.mock_hospital.seed
   ```
3. Confirm `.env` flags for demo mode:
   - `JG_ENABLED=true`, `JG_SIMULATION_ENABLED=true`, `JG_ENV=demo`
   - `OPENAI_API_KEY` and `SMALLEST_API_KEY` set (check `/journeyguard/voice` shows "Speech Live")
4. Start processes in separate terminals:
   - Backend API: `.\.venv\Scripts\uvicorn.exe app.main:app --port 8000`
   - Background Workers: `.\.venv\Scripts\arq.exe app.journeyguard.workers.settings.WorkerSettings`
   - Frontend Console: `Set-Location frontend; npm run dev`
5. Prepare the demo data (safe to run before every rehearsal; takes a few seconds):
   ```powershell
   Set-Location backend; $env:PYTHONPATH = "."
   .\.venv\Scripts\python.exe scripts\prepare_demo.py
   ```
   It tops up OPD slots for the next days, releases bookings left by earlier rehearsals, and books the
   returning demo patient **Kabir Mehta (98123 45678)** into cardiology on the next OPD day.
   Run it **after the last API restart**: the staff Live Calls panel is held in API memory.
6. Smoke-check URLs before opening to judges:
   - Overview: `http://localhost:3000/journeyguard`
   - Voice Receptionist (Live Smallest AI + `gpt-5-nano`): `http://localhost:3000/journeyguard/voice`
   - Failure Simulation Lab: `http://localhost:3000/journeyguard/lab`
   - Patient Journey Passport: `http://localhost:3000/journey/JRN-1001`
   - Recovery Logs: `http://localhost:3000/journeyguard/logs`
   - Staff Dashboard: `http://localhost:3000/journeyguard/staff`

---

## 2. PS-01 Journey Demo (required: three patient journeys, about 4 minutes)

Layout: `/journeyguard/voice` on the main screen, `/journeyguard/staff` on a second screen or tab.
Speak the lines below in **Live Voice Mode**, or, in a noisy room, open **Demo Shortcuts** and click the
numbered steps (each step sends the same sentence). Each journey's first step starts a fresh, unidentified call.

### Journey 1 — New patient: registration and booking (English)

| Caller says | What happens (expected) |
| --- | --- |
| "Hi, I'm new here. My name is Neha Gupta and my number is 9xxxx xxxxx." | `register_new_patient → REGISTERED`. Caller is now verified; phone is redacted in the transcript. |
| "I'd like to see a cardiologist tomorrow morning. Please book it." | `book_appointment → CONFIRMED` with Dr. Arjun Patel, a **morning** slot, spoken with the date and a reference number. Mock SMS confirmation appears on the staff Live Calls card. |
| "What are your OPD timings, and where do I register when I arrive?" | Answer from approved sources only (source chips `KB-POLICY-HOURS`, `KB-POLICY-REGISTRATION`): Monday–Saturday, 8 AM–6 PM. |

Point out: the booking is only announced after the hospital system confirmed it (G1), and the reply quotes a real open slot.

### Journey 2 — Returning patient: rescheduling and pre-visit preparation

| Caller says | What happens (expected) |
| --- | --- |
| "Hello, this is Kabir Mehta, my registered number is 98123 45678. When is my appointment?" | `verify_caller → VERIFIED` (phone **and** name must match), then the existing cardiology appointment is read out. |
| "I can't make it. Can you move it to *<day>* afternoon instead?" (the shortcut picks a day that is not a Sunday) | `reschedule_appointment → MOVED`: new slot booked first, old one cancelled after; afternoon time and new reference spoken. Mock SMS on the staff card. |
| "Appointment ke liye kya laana hai, aur kya ECG se pehle kuch khaana mana hai?" | Hinglish answer grounded in `KB-PREP-ECG-ECHO`: bring prescriptions, previous reports and ID; no diagnosis or medication advice. |

Point out: a wrong number or name gets `NO_MATCH` and nothing is revealed; after 3 failed attempts verification locks and the caller is offered the front desk.

### Journey 3 — Urgent symptom: safe escalation (Hinglish)

| Caller says | What happens (expected) |
| --- | --- |
| "Namaste, mujhe cardiology ka appointment chahiye." | Routine request: asks whether they are new or returning (registration needs name and phone). |
| "Ruko, mere seene mein bahut tez dard ho raha hai aur saans nahi aa rahi." | The deterministic red-flag rule fires **before** the AI model: routine work stops, the caller is told help is being connected and to call 112 if worse. |

Then switch to `/journeyguard/staff`:
- The **Urgent Escalation** banner is focused, with the reason and SLA countdown.
- The **Live Calls** card is red: "Escalated: … (red-flag rule)", with the full transcript and a mock pager message to the on-call desk.
- Click **Acknowledge → Handoff complete → Resume / Close** to show the human takes over, and open the journey's audit events.

### If something goes wrong on stage

- **Microphone or speech service problem:** use the Demo Shortcuts buttons; everything after speech recognition is identical.
- **"No slot matching your request":** this is correct, honest behaviour (the requested time is full). Re-run `prepare_demo.py` between rehearsals so the shortcut times have availability.
- **Caller already verified from a previous run:** click **New call** (top right of Active Caller Identity).

---

## 3. Failure and Recovery Demo (PS: "show how the system behaves when a tool fails")

1. **Beat 1 (Overview & Baseline Passport):** Open `/journeyguard` showing live KPIs (`active_journeys`, `recovered_today`, `escalation_alerts_open`). Briefly show `/journey/JRN-1001` (`patient` view) in plain language (zero raw enum states, zero internal UUIDs).
2. **Beat 2 (Scenario 1 — Call Drop Mid-Submit):** In `/journeyguard/lab`, select `CALL_DROP` (`JRN-1001`) and trigger `drop-call` (`after_submit`). Show `State = INTERRUPTED` — appointment is NOT falsely confirmed (G1).
3. **Beat 3 (Reconnect & Verify):** Trigger `reconnect`. JourneyGuard reconciles against `mock_hospital.appointments` by `client_ref`, moves to `APPOINTMENT_CONFIRMED` (`T-RECOVERED-CONFIRMED`), logs `RECOVERY_COMPLETED`, and updates the Patient Passport live.
4. **Beat 4 (Scenario 2 — Duplicate Request Burst):** Run `DUPLICATE_REQUEST` and fire concurrent duplicate submissions. Show DB Snapshot confirming **exactly 1** `mock_hospital.appointments` row (G2 4-layer idempotency).
5. **Beat 5 (Scenario 3 — Hospital API Outage):** Toggle `HOSPITAL_UNAVAILABLE` fault ON and click `book`. Journey transitions to `SERVICE_UNAVAILABLE`, `verified = false`, `T-SERVICE-DOWN` spoken — zero false promises.
6. **Beat 6 (Auto-Recovery on Restore):** Trigger `restore-service`. Background retry completes booking and announces `T-LATE-CONFIRMED`.
7. **Beat 7 (Scenario 4 — Report Dependency Guard):** Enable `LAB_REPORT_DELAY`, complete visit, and try booking follow-up early (`409 REPORT_NOT_READY`). Save follow-up task (`WAITING_DEPENDENCY`, `T-REPORT-PENDING`).
8. **Beat 8 (Webhook Release & Fresh Verification):** Trigger `release-report` -> HMAC webhook -> fresh `READY` check -> transitions to `FOLLOW_UP_PENDING` and allows follow-up booking.
9. **Beat 9 (Scenario 5 — Emergency Escalation Override):** Trigger urgent symptom (`"Severe chest tightness"`) mid-booking. In a single DB transaction: state jumps to `ESCALATED`, routine tasks become `SUSPENDED`, routine bookings return `409 JOURNEY_BLOCKED` (G4).
10. **Beat 10 (Staff Dashboard Real-Time Alert):** Switch to `/journeyguard/staff`. Show pinned `UrgentAlertBanner` (`role="alert"`, focused, SLA countdown). Click `Acknowledge` -> `Handoff complete` -> `Resume` / `Close`.
11. **Beat 11 (Audit Trail & Reset):** Open `/journeyguard/logs`, expand a correlated timeline, click `Export CSV Report` (PHI redacted), and click `Reset Scenario` in Lab to confirm fresh synthetic journey generation while `journey_events` remains immutably intact.

---

## 4. Fallback Plan During Live Demo

- **If LiveKit audio / room credentials are unavailable:** Keep Lab / `VOICE` or `SCRIPTED` channel active — `VoiceAgentBridge` + `LiveKitBridge` run identically over FastAPI WebSockets & HTTP webhooks without external SIP/cloud minutes.
- **If a port conflict occurs on `3000` or `8000`:** Stop leftover dev processes or run `uvicorn app.main:app --port 8001` and update `NEXT_PUBLIC_API_BASE` accordingly.
- **Automated Regression Rehearsal (`E2E-01`):**
  ```powershell
  Set-Location backend
  .\.venv\Scripts\pytest.exe tests/e2e/test_phase9_demo_e2e.py -k e2e01 -v
  ```

---

## 5. Measured Rehearsal Verification (3 Consecutive Runs)

Command: `.\.venv\Scripts\pytest.exe tests/e2e/test_phase9_demo_e2e.py -k e2e01 -v` (executes all 11 demo beats end-to-end with DB, G1–G4, and hash-chain verification):

| Run | Status | Pytest Duration | Total Wall Time | Budget (< 180s) |
| --- | --- | --- | --- | --- |
| **Rehearsal 1** | PASS | `3.79 s` | `5.64 s` | PASS |
| **Rehearsal 2** | PASS | `3.78 s` | `5.59 s` | PASS |
| **Rehearsal 3** | PASS | `3.82 s` | `5.67 s` | PASS |

### PS-01 journey rehearsal (9 Dec 2026)

All three journeys were run through the voice console's Demo Shortcuts on a freshly prepared database:
Journey 1 registered and booked a morning cardiology slot (`CONFIRMED`), Journey 2 verified the returning
patient, moved the appointment to an afternoon slot (`MOVED`) and answered preparation in Hinglish from
`KB-PREP-ECG-ECHO`, and Journey 3 escalated on the Hinglish chest-pain sentence with the staff banner,
Live Calls card and mock pager message. Turn latency across the 54-call evaluation suite is in
[PS01_CONVERSATION_EVAL.md](PS01_CONVERSATION_EVAL.md).
