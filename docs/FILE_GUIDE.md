# File Guide: what each file and script does

A map of the repository for anyone reading or changing the code. Paths are from the repository root. To run the project, see the [README Quick Start](../README.md#quick-start). For the demo journeys, see the [Runbook](journeyguard/RUNBOOK.md).

## How a call flows through the code

```text
Browser console (frontend/app/journeyguard/voice)  or  phone browser (/call page)
        │  audio over WebSocket
        ▼
backend/app/journeyguard/routes/voice.py            ← receives the call, one turn at a time
        ▼
backend/app/voice_agent/turn_taking.py              ← has the caller finished speaking?
backend/app/voice_agent/speech.py                   ← speech to text (Smallest Pulse)
backend/app/voice_agent/safety.py                   ← emergency / privacy / medical-advice check, before the AI
backend/app/voice_agent/orchestrator.py             ← Vaani: asks the AI model what to do, runs its tools, checks the reply
        │  tools call the booking API
        ▼
backend/app/journeyguard/routes/*.py → services/*.py  ← booking, verification, recovery, escalation
        ▼
backend/app/journeyguard/gateways/mock_gateway.py   ← talks to the hospital system (here: the mock hospital)
        ▼
PostgreSQL (journeyguard + mock_hospital schemas)  +  Redis queue → background workers
        ▲
backend/app/voice_agent/speech.py                   ← reply turned into speech (Smallest Lightning) and sent back
```

---

## Backend (`backend/`)

### Entry point and settings

| File | What it does |
|---|---|
| `app/main.py` | Builds the FastAPI app: mounts the JourneyGuard API (`/api/jg/v1`), the mock hospital (`/mock-hospital/v1`), the `/call` page and `/health`. |
| `app/journeyguard/config.py` | Every setting, read from `backend/.env` (database URLs, secrets, OpenAI and Smallest keys, web-call limits, ntfy alerts). |
| `.env.example` | Template for `backend/.env`. Copy it, then fill in the keys. Never commit the real `.env`. |
| `requirements.txt` | Python packages. |
| `alembic.ini`, `migrations/env.py` | Database migration setup (Alembic). |
| `pytest.ini` | Test settings. |

### Vaani, the AI receptionist (`app/voice_agent/`)

| File | What it does |
|---|---|
| `orchestrator.py` | **Vaani's brain.** For each turn it runs the safety check, sends the conversation to the AI model (`OPENAI_CHAT_MODEL`) with the tools it may use, runs those tools, then checks the reply: no false "confirmed", no promises of actions that did not happen, no internal IDs or phone numbers read out. It falls back to a scripted reply if the AI cannot be reached. |
| `safety.py` | **Clinical safety check.** Fixed rules in English, Hindi and Hinglish, run before the AI: emergencies escalate at once; requests for other patients' data, diagnoses or medicines are refused; unclear symptoms are offered an urgent slot or the nursing desk. |
| `tools.py` | The tools Vaani can call (`VoiceAgentBridge`: book, reschedule, check reports and so on), the voice message templates that refuse to say "confirmed" unless the booking is verified, and a keyword backstop for emergencies. |
| `speech.py` | Smallest AI client: speech to text (Pulse) and text to speech (Lightning v3.1), split into sentences so the first one plays while the rest are generated. |
| `turn_taking.py` | Decides when the caller has finished talking, so Vaani does not answer mid-sentence. Tuned by the `VOICE_TURN_*` settings. |
| `phone_numbers.py` | Turns spoken digits ("nine eight seven…", Hindi or English) into a mobile number and handles the read-back. |
| `knowledge_base.py` | Hospital FAQ search (departments, doctors, timings, preparation) using OpenAI embeddings, so answers come from hospital sources. |
| `live_calls.py` | The live call board staff see: what Vaani is doing on each call, and the saved transcript. |
| `telephony.py` | Audio conversion for an optional Twilio phone line. Off unless Twilio is configured. |
| `livekit_bridge.py` | Optional LiveKit room control. |

### Booking engine and API (`app/journeyguard/`)

**`routes/`: the API endpoints**

| File | What it does |
|---|---|
| `voice.py` | Voice calls: the WebSocket for live calls, single text or audio turns, text to speech, call records, and staff controls (take over, transfer, escalate, end). |
| `web_call.py` | The free `/call` page a patient opens on their phone's browser, with limits per network, at once, and per call length. |
| `journeys.py` | Patient registration, patient journeys, available slots, patient records. |
| `appointments.py` | Book, verify, retry and cancel appointment requests. |
| `front_desk.py` | Records Vaani keeps: pre-visit intake, memory across calls, handoffs, callbacks, visit completed. |
| `console.py` | Data for the console pages: patient directory, appointment book, today's queue, call analytics. |
| `dashboard.py` | Overview numbers for the dashboard. |
| `escalations.py` | Raise, acknowledge, hand off and resolve emergencies. |
| `recovery.py` | Recover an interrupted journey; recovery logs (with CSV export). |
| `reports.py` | Lab reports and follow-up requests. |
| `simulation.py` | The Simulation Lab: scenarios, runs, fault injection, database snapshot; also issues demo tokens. |
| `webhooks.py` | Signed incoming webhooks: lab report ready, LiveKit call events. |
| `ws.py` | WebSockets that push live updates to the staff board and the patient's journey page. |
| `telephony.py` | Optional Twilio phone line endpoints. |

**`services/`: the business logic**

| File | What it does |
|---|---|
| `booking_service.py` | Books with the hospital and only reports "confirmed" once the hospital has verified it (G1). Blocks duplicate requests with idempotency keys (G2). Handles "slot taken" and "hospital down". |
| `recovery_service.py` | Picks up a journey after a dropped call or failure and finds out what really happened (G3). |
| `escalation_service.py` | Emergencies: moves the journey to escalated, pauses routine work and alerts staff (G4). |
| `report_service.py` | Lab report status and follow-ups that wait for the report. |
| `desk_alerts.py` | Sends handoffs and emergencies to the front-desk phone through ntfy (free). |
| `simulation_service.py` | Runs the Simulation Lab scenarios. |
| `queue.py` | Puts background jobs on the Redis queue. |
| `journey_mover.py` | Moves a journey to its next state through the state machine. |
| `templates.py` | Renders the voice message templates. |
| `phone_numbers.py`, `timefmt.py` | Phone number format (E.164); dates and times as callers hear them (India time). |

**`workflow/`: the journey state machine**

| File | What it does |
|---|---|
| `states.py` | The journey states (registered, requested, processing, confirmed, escalated…). |
| `state_machine.py` | Which state changes are allowed, plus retry backoff timing. |
| `guards.py` | Rules each state change must pass. For example, "confirmed" needs verified hospital proof (G1), and an escalated journey cannot be downgraded. |
| `next_actions.py` | What should happen next for a journey. |

**`workers/`: background jobs** (run with `python -m arq app.journeyguard.workers.settings.WorkerSettings`)

| File | What it does |
|---|---|
| `settings.py` | Worker setup and schedule: the sweeper every 15 s, the report watcher every 15 s, escalation checks every 15 s, the audit check every 15 min. |
| `retry_worker.py` | Retries hospital requests that failed. |
| `sweeper.py` | Reconciles requests whose outcome is unknown (for example, the call dropped after submit). |
| `report_watcher.py` | Checks pending lab reports until they are ready. |
| `escalation_timeout.py` | Re-alerts if nobody acknowledges an emergency in time. |
| `audit_verifier.py` | Checks that the event log's hash chain has not been tampered with. |

**Everything else in `app/journeyguard/`**

| Folder / file | What it does |
|---|---|
| `security/redaction.py` | Masks phone numbers and Aadhaar-style IDs in transcripts and logs. |
| `security/signatures.py` | Signs and checks webhook signatures (HMAC). |
| `security/hashing.py` | Hash chain for the tamper-evident event log. |
| `deps/auth.py` | Login tokens (JWT) and role checks on every endpoint. |
| `deps/network.py` | Tells a request from this machine apart from one through a tunnel. |
| `deps/services.py` | Shared connections (database, queue, HTTP client, desk alerts) given to each endpoint. |
| `gateways/` | How the engine talks to a hospital system. `mock_gateway.py` is used now; `main_adapter.py` and `patient_adapter.py` are the places to connect a real one. |
| `repositories/` | Database reads and writes, one file per table group (journeys, requests, tasks, events, escalations, reports, sessions, checkpoints, recovery). |
| `models.py` | Database tables as SQLAlchemy models. |
| `schemas/` | Shapes of API requests and responses, and the API error types. |
| `simulation/` | Simulation Lab scenarios, faults, pass/fail checks, and keeping lab records out of staff views. |
| `uow.py` | One database transaction per unit of work. |
| `static/call/` | The `/call` page itself (HTML, CSS, JS). |

### Mock hospital (`app/mock_hospital/`)

A stand-in for a real hospital system, so the engine has something to book against and break on purpose.

| File | What it does |
|---|---|
| `routes.py` | Doctors, slots, appointments and lab reports, plus switches for faults (down, slow, response lost, report delayed). |
| `seed.py` | Fills the doctor schedule with OPD slots, Monday to Saturday. Also run on every Render start. |
| `faults.py` | Stores the active faults and logs every request that reached the hospital. |
| `webhooks.py` | Sends "report ready" webhooks to the engine. |
| `app.py` | Builds the mock hospital app. |

### Database (`migrations/versions/`, `seed/`)

| File | What it does |
|---|---|
| `jg_0001_schema.py` | All tables, plus the database-level rules: "confirmed" must be verified, unique idempotency keys, a read-only event log, least-privilege roles. |
| `jg_0002_demo_seed.py` | Synthetic demo patient, doctors, slots and lab report. |
| `jg_0003_front_desk_records.py` | Tables for intake, memory across calls and callbacks. |
| `jg_0004_voice_calls.py` | Table for saved voice calls (transcript and state). |
| `jg_0005_slot_exclusivity.py` | One patient per slot, and one slot per doctor per start time, even when callers race. |
| `seed/jg_seed.sql` | Synthetic seed data (fictional patients only). |

### Scripts (`backend/scripts/`, run from `backend/`)

| Script | What it does | Run |
|---|---|---|
| `prepare_demo.py` | Gets the database ready for the four demo journeys: adds OPD slots for the next few days, cancels bookings and closes alerts left by earlier demo runs, and sets up the returning and post-visit demo patients. Needs Postgres and Redis; safe to run before every demo. | `python scripts/prepare_demo.py` |
| `run_conversation_eval.py` | Runs the end-to-end conversation evaluation against the real AI model and writes [`PS01_CONVERSATION_EVAL.md`](journeyguard/PS01_CONVERSATION_EVAL.md). Runs the whole stack in one process. Costs OpenAI credit. | `python scripts/run_conversation_eval.py --runs 3` |
| `eval_scenarios.py` | The conversation scenarios used by the script above (booking, rescheduling, emergencies, privacy probes, handoffs…). | used by `run_conversation_eval.py` |
| `run_ps01_eval.py` | Scenario evaluation plus an optional live voice speed benchmark; writes [`PS01_EVAL_REPORT.md`](journeyguard/PS01_EVAL_REPORT.md). | `python scripts/run_ps01_eval.py` |
| `measure_metrics.py` | Measures reliability numbers from Simulation Lab runs and the audit log. | `python scripts/measure_metrics.py` |

### Tests (`backend/tests/`, run with `python -m pytest` from `backend/`)

| Folder | What it covers |
|---|---|
| `unit/` | Logic that needs no database: turn-taking, phone numbers, the safety check, scheduling replies, desk alerts, the web call page. |
| `integration/` | The API and database together: booking races, recovery, emergencies, voice calls, console views. |
| `db/` | Database rules and transactions (constraints, idempotency). |
| `e2e/` | The full demo flow from start to finish. |
| `conftest.py` | Shared test setup. |

---

## Frontend (`frontend/`, Next.js)

### Pages (`app/`)

| Page | Sidebar label | What it shows |
|---|---|---|
| `app/page.tsx` | (home) | Landing page with links into the console. |
| `app/journeyguard/page.tsx` | Overview | Calls over time, who finished each call (AI or person), how calls ended. |
| `app/journeyguard/calls/page.tsx` | Live Calls | Calls in progress and recent calls, with transcripts. |
| `app/journeyguard/patients/page.tsx` | Patients | Patient directory and records. |
| `app/journeyguard/appointments/page.tsx` | Appointments | The appointment book; book or move appointments. |
| `app/journeyguard/doctors/page.tsx` | Doctor Schedule | Doctors and their slots. |
| `app/journeyguard/queue/page.tsx` | Patient Queue | Today's OPD queue. |
| `app/journeyguard/escalations/page.tsx` | Escalations | Emergencies and handoffs to act on. |
| `app/journeyguard/analytics/page.tsx` | Analytics | How the AI receptionist is doing, computed from every saved call. |
| `app/journeyguard/staff/page.tsx` | Front Desk Board | Live staff dashboard: urgent alerts, active journeys, pending tasks. |
| `app/journeyguard/voice/page.tsx` | Talk to Vaani | Talk to Vaani from the browser, with demo journey presets. |
| `app/journeyguard/reliability/page.tsx` | Journey Health | Reliability of patient journeys. |
| `app/journeyguard/lab/page.tsx` | Simulation Lab | Break the system on purpose (drop the call, take the hospital down, duplicate a request…), then check the database. |
| `app/journeyguard/logs/page.tsx` | Recovery Logs | What was recovered, how and how fast. |
| `app/journeyguard/settings/page.tsx` | Settings | How the receptionist and front desk are set up. |
| `app/journey/[code]/page.tsx` | (patient link) | The patient's own Journey Passport. |
| `app/layout.tsx`, `app/journeyguard/layout.tsx`, `app/providers.tsx`, `app/globals.css` | | App shell, sidebar, data fetching setup, colours. |

### Code behind the pages

| Folder / file | What it does |
|---|---|
| `components/console/` | Console building blocks: booking dialog, Vaani's animated voice field, charts, shared UI. |
| `components/lab/` | Simulation Lab panels: setup bar, fault controls, live timeline, database check, pass/fail list. |
| `components/staff/` | Front desk board panels: live calls, handoffs, pending tasks, journey drawer, urgent banner. |
| `components/passport/` | The patient Journey Passport view. |
| `components/ui/`, `components/voice/` | Small shared pieces: status chips, confirm dialog, "working / mocked" badges, voice waveform. |
| `hooks/` | Live data: WebSocket streams for the staff board and journeys, Simulation Lab runs, database snapshots. |
| `lib/api.ts` | Calls the backend API and refreshes login tokens before they expire. |
| `lib/console.ts` | Types and calls for the console pages. |
| `lib/continuousVoice.ts`, `lib/wavRecorder.ts` | Browser microphone recording, audio encoding and playback with barge-in. |
| `lib/callInsight.ts` | Summarises a call card for staff: what the caller wanted, what Vaani did, what a person should do. |
| `lib/i18n.ts`, `i18n/en.json`, `i18n/hi.json` | English and Hindi labels. |
| `tests/` | Frontend tests (Vitest). Run with `npm test`. |
| `.env.example` | Where the console finds the API (`NEXT_PUBLIC_API_BASE`, `NEXT_PUBLIC_WS_BASE`). |

---

## Infrastructure, CI and design

| File / folder | What it does |
|---|---|
| `infra/docker-compose.jg.yml` | Local PostgreSQL 16 and Redis 7. **Docker Desktop must be running**, or Vaani goes silent because every booking step needs the database. |
| `infra/postgres-init.sql` | Creates the least-privilege database roles on first start. |
| `.github/workflows/jg-ci.yml` | On every push: backend migrations and tests, then frontend tests and build. |
| `.github/workflows/jg-live-eval.yml` | Nightly conversation evaluation against the real model; needs the `OPENAI_API_KEY` repository secret. |
| `ui-components/stitch_journeyguard_console_design_system/` | Design system and static HTML mockups of the console screens. |
| `docs/journeyguard/` | Architecture blueprint, product brief, runbook, API contracts, progress log, evaluation reports. |

### Hosting (branch `deploy/cloud` only)

| File | What it does |
|---|---|
| `render.yaml` | Render setup for the hosted API: web service, PostgreSQL and Redis. Keys are typed into the Render dashboard, never stored here. |
| `deploy/render/` | Dockerfile, `start.sh` (migrations, seed, worker and API in one service) and `prepare.py` (database roles). |
| `deploy/hf/` | An alternative single-container setup for a Hugging Face Space (nginx, API and console together). |
| `backend/app/journeyguard/deps/public_deployment.py` | Extra protection when the API faces the internet: the mock hospital answers only the API itself (so nobody can reset it, inject faults or book slots), and the interactive API docs are hidden. |
