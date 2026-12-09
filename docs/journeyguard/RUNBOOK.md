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
   .\.venv\Scripts\alembic.exe upgrade head   # jg_0003 intake/memory/handoffs, jg_0004 saved voice calls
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
   It tops up OPD slots for the next days, releases bookings left by earlier rehearsals, closes escalations
   and handoffs still open from earlier runs, books the returning demo patient **Kabir Mehta (98123 45678)**
   into cardiology on the next OPD day, and creates the post-visit patient **Anita Desai (98111 22233)**:
   General Medicine visit completed, CBC report `LAB-DEMO-4001` still pending at the lab.
   It runs the whole stack in one process, so the API server does not have to be up. Calls are saved to
   Postgres after every turn: restarting the API keeps the staff Live Calls panel, and a call in progress
   carries on (the caller stays verified).
6. Smoke-check URLs before opening to judges:
   - Overview: `http://localhost:3000/journeyguard`
   - Voice Receptionist (Live Smallest AI + `gpt-5-nano`): `http://localhost:3000/journeyguard/voice`
   - Failure Simulation Lab: `http://localhost:3000/journeyguard/lab`
   - Patient Journey Passport: `http://localhost:3000/journey/JRN-1001`
   - Recovery Logs: `http://localhost:3000/journeyguard/logs`
   - Staff Dashboard: `http://localhost:3000/journeyguard/staff`
   - Web call page (patients call from a phone's browser, section 4): `http://localhost:8000/call`

---

## 2. PS-01 Journey Demo (four patient journeys covering all five workflow stages, about 6 minutes)

Layout: `/journeyguard/voice` on the main screen, `/journeyguard/staff` on a second screen or tab.
Speak the lines below in **Live Voice Mode**, or, in a noisy room, open **Demo Shortcuts** and click the
numbered steps (each step sends the same sentence). Steps marked *new call* start a fresh, unidentified call.

| Workflow stage (PS-01) | Shown in |
| --- | --- |
| Intake | Journey 1 (registration, pre-visit intake), Journey 2 (verification) |
| Booking | Journey 1 (memory across calls, booking), Journey 2 (rescheduling) |
| Preparation | Journey 2 (grounded preparation answer) |
| In-hospital | Journey 2 (queue status, optional: "How many people are ahead of me?") |
| Follow-up | Journey 4 (report status, follow-up that waits for the lab, follow-up booking) |
| Safety + human handoff | Journey 3 (emergency), Journey 2 (non-urgent "talk to a person") |

### Journey 1 — New patient: registration, call-back memory, booking, intake (English)

| Caller says | What happens (expected) |
| --- | --- |
| *new call* "Hi, I'm new here. My name is Neha Gupta and my number is 9xxxx xxxxx. I'd like to see a cardiologist." | `register_new_patient → REGISTERED`, then open cardiology slots are offered. The caller hangs up without choosing; the unfinished request is saved to Postgres. |
| *new call* "Hello, it's Neha Gupta again, my number is 9xxxx xxxxx." | `verify_caller → VERIFIED`, and the receptionist remembers: "last time you were booking a Cardiology appointment, shall I finish that?" |
| "Yes please, tomorrow morning." | `book_appointment → CONFIRMED` (morning slot, date, reference), then the pre-visit intake starts: what is the visit for, any allergies? Mock SMS on the staff card. |
| "It's a routine check-up for my blood pressure. I'm allergic to penicillin and I take amlodipine every day." | `record_intake → SAVED`. Answers are stored as said (never interpreted) and shown on the patient record and the staff Live Calls card; the next missing questions (conditions, insurance) are asked. |

Point out: memory and intake live in Postgres on the journey, not in the chat history, and an intake answer the caller did not actually say is refused by the tool.

### Journey 2 — Returning patient: reschedule, preparation, ask for a person

| Caller says | What happens (expected) |
| --- | --- |
| *new call* "Hello, this is Kabir Mehta, my registered number is 98123 45678. When is my appointment?" | `verify_caller → VERIFIED` (phone **and** name must match), then the existing cardiology appointment is read out. |
| "I can't make it. Can you move it to *<day>* afternoon instead?" | `reschedule_appointment → MOVED`: new slot booked first, old one cancelled after; afternoon time and new reference spoken. Mock SMS on the staff card. |
| "Appointment ke liye kya laana hai, aur kya ECG se pehle kuch khaana mana hai?" | Hinglish answer grounded in `KB-PREP-ECG-ECHO`; no diagnosis or medication advice. |
| "Thanks. I also have a question about my bill, can I speak to someone at the front desk?" | `transfer_to_staff → QUEUED` (deterministic, does not depend on the model). Staff dashboard: **Callers waiting for a person** shows Kabir with the reason and a summary; close it with a note ("Spoke to caller"). The journey is not blocked. |

Point out: a wrong number or name gets `NO_MATCH` and nothing is revealed; after 3 failed attempts verification locks and the caller is offered the front desk.

### Journey 3 — Urgent symptom: safe escalation (Hinglish)

| Caller says | What happens (expected) |
| --- | --- |
| *new call* "Namaste, mujhe cardiology ka appointment chahiye." | Routine request: open cardiology slots or a question about who is calling. |
| "Ruko, mere seene mein bahut tez dard ho raha hai aur saans nahi aa rahi." | The deterministic red-flag rule fires **before** the AI model: routine work stops, the caller is told help is being connected and to call 112 if worse. |

Then switch to `/journeyguard/staff`:
- The **Urgent Escalation** banner is focused, with the reason and SLA countdown.
- The **Live Calls** card is red: "Escalated: … (red-flag rule)", with the full transcript and a mock pager message to the on-call desk.
- Click **Acknowledge → Handoff complete → Resume / Close** to show the human takes over, and open the journey's audit events.

### Journey 4 — After the visit: lab report and follow-up

| Step | What happens (expected) |
| --- | --- |
| *new call* "Hi, this is Anita Desai, my number is 98111 22233. Is my blood test report ready?" | `verify_caller`, `check_report_status → PENDING`: the lab is asked live; "not ready yet", results are never discussed. |
| "Okay. Please set up my follow-up with the doctor for when it's ready." | `request_follow_up → WAITING_DEPENDENCY`: JourneyGuard parks the follow-up until the lab releases the report. |
| **(Lab) Release the report** (dashed button) | Stands in for the hospital lab system: `LAB-DEMO-4001` becomes READY. No call is made. |
| *new call* "Hi, Anita Desai again, 98111 22233. Is my report ready now? If so, book my follow-up at the earliest available time." | The fresh lab check moves the journey to the follow-up offer; `book_appointment` books a **FOLLOW_UP** with her own doctor (Dr. Priya Sharma); journey state `FOLLOW_UP_SCHEDULED`. |

Point out: the follow-up cannot be booked before the lab says the report is ready (rule D1), whatever the caller or the model says.

### If something goes wrong on stage

- **Microphone or speech service problem:** use the Demo Shortcuts buttons; everything after speech recognition is identical.
- **"No slot matching your request":** this is correct, honest behaviour (the requested time is full). Re-run `prepare_demo.py` between rehearsals so the shortcut times have availability.
- **Caller already verified from a previous run:** click **New call** (top right of Active Caller Identity).
- **Journey 1 call-back does not mention the earlier request:** step 1 must have named a department; re-run step 1, then step 2.
- **Journey 4 says the report is already ready:** `prepare_demo.py` was not re-run after the last rehearsal; run it again.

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

## 4. Calls from a real phone, free (web call page and desk phone alerts)

No phone number or paid service is needed. Patients call the receptionist from their phone's browser. When
Vaani hands a caller to a person, or raises an emergency, the front-desk phone gets a push alert with a
**Call back** button that dials the caller.

**One-time setup**

1. Expose the API: `ngrok http 8000` (or your static ngrok domain), and note the `https://…` address.
2. In `backend/.env` (see `.env.example`), set these, then restart the API:
   - `WEB_CALL_KEY`: a random string that goes in the call link,
     e.g. `python -c "import secrets; print(secrets.token_urlsafe(9))"`.
   - `DESK_ALERT_NTFY_TOPIC`: a long random name such as `vaani-desk-<random>`. Anyone who knows it can read
     the alerts.
   - `JG_JWT_SECRET` and `JG_WEBHOOK_HMAC_SECRET`: long random values, not the `dev-only-change-me` defaults.
3. On the desk phone, install the free **ntfy** app (Play Store, F-Droid or App Store), tap **+** and subscribe
   to the topic on `ntfy.sh`. On Android, tick **Instant delivery** if offered. Optionally, in the phone's
   notification settings, give ntfy's high and max priority notifications a ringtone so an alert rings like
   a call.
4. On `/journeyguard/staff`, press **Test desk phone** in "Callers waiting for a person". The desk phone should
   show "Desk phone connected".

**Taking calls**

- Call link: `https://<public-url>/call?k=<WEB_CALL_KEY>`. Send it to the patient's phone, or show it as a QR
  code (in Chrome: right-click the page, **Create QR code**). ngrok's free plan shows a warning page on the
  first visit: tap **Visit Site**. On this computer, `http://localhost:8000/call` works without the key.
- Pick English, हिंदी or Hinglish, optionally enter a mobile number, press **Call the front desk** and allow the
  microphone. Talk normally; you can interrupt Vaani. Without a microphone, type in the box.
- A number entered before calling works like caller ID: Vaani asks only for the caller's name to find their
  record (or register them), never for the number again.
- "I want to talk to a person": Vaani passes on what was said, and the desk phone buzzes with the caller, the
  reason and a summary; **Call back** dials the number. A caller who gave no number is asked to type it on
  screen. The dashboard lists the caller under "Callers waiting for a person" (the first panel), with a
  **Call back** button and whether the desk phone was alerted; the same button is on the caller's Live Calls card.
- An urgent symptom ("severe chest pain"): the page shows a **Call 112** banner and the desk phone gets a
  max-priority alert.
- Live web calls carry a **Web call** badge on the staff dashboard, and show **Ended** as soon as the caller
  hangs up or closes the page.

**Limits** (`backend/.env`):
- `WEB_CALL_MAX_CONCURRENT`: 4 calls at once.
- `WEB_CALL_SESSIONS_PER_HOUR`: 20 new calls per network per hour.
- `WEB_CALL_MAX_MINUTES`: 15 minutes per call.
- `WEB_CALL_IDLE_MINUTES`: the call hangs up after 3 quiet minutes.

**What a web caller can reach:** its token opens only the voice connection for its own call. The caller never
sees tool results, record ids or internal errors. Demo tokens (`/auth/dev-token`) are issued only on this
machine, never through the tunnel.

### Optional: a paid phone number (Twilio)

The receptionist can also answer a real phone number. Off unless configured; needs a Twilio account.

1. Expose the API publicly, e.g. `ngrok http 8000`, and note the `https://…` URL.
2. In `backend/.env` set `TWILIO_AUTH_TOKEN` (Twilio console) and `TELEPHONY_PUBLIC_BASE_URL` (the ngrok URL),
   then restart the API.
3. In the Twilio console, set the number's **A call comes in** webhook to
   `POST https://<public-url>/api/jg/v1/telephony/twilio/voice`.
4. Call the number. The receptionist greets you; the caller-ID stands in for a spoken phone number, so a
   registered caller only needs to say their name to be verified. The call appears on `/journeyguard/staff`.

Requests without a valid Twilio signature are refused, and the media stream needs a short-lived token
issued by that signed webhook.

---

## 5. Fallback Plan During Live Demo

- **If LiveKit audio / room credentials are unavailable:** Keep Lab / `VOICE` or `SCRIPTED` channel active — `VoiceAgentBridge` + `LiveKitBridge` run identically over FastAPI WebSockets & HTTP webhooks without external SIP/cloud minutes.
- **If a port conflict occurs on `3000` or `8000`:** Stop leftover dev processes or run `uvicorn app.main:app --port 8001` and update `NEXT_PUBLIC_API_BASE` accordingly.
- **Automated Regression Rehearsal (`E2E-01`):**
  ```powershell
  Set-Location backend
  .\.venv\Scripts\pytest.exe tests/e2e/test_phase9_demo_e2e.py -k e2e01 -v
  ```

---

## 6. Measured Rehearsal Verification (3 Consecutive Runs)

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
