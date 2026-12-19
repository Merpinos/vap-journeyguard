# VAP JourneyGuard

**Intelligent Patient Journey Recovery and Coordination Engine**  
Team VAP

> *Do not build another AI receptionist. Build the hospital receptionist that knows how to recover when everything goes wrong.*

JourneyGuard is the reliability layer for an AI Hospital Receptionist. It tracks every patient action as a stateful **journey** (not a chat transcript), verifies each action against an authoritative hospital system before announcing it, and recovers gracefully when calls drop, APIs fail, or urgent symptoms arise.

---

## Core Guarantees

| # | Guarantee | Enforcement |
| --- | --- | --- |
| **G1** | **No false confirmation** | The assistant never claims an appointment is booked until the hospital system confirms it. Only the backend can set `CONFIRMED`. |
| **G2** | **No duplicates** | Server-derived idempotency keys, unique database indexes, and transactional state transitions ensure repeated requests produce one appointment. |
| **G3** | **No silent loss** | Interrupted or failed actions are saved as checkpoints, retried safely via a Redis-backed worker, or escalated to human staff. |
| **G4** | **Emergency interrupts routine work** | A risk signal immediately suspends routine booking and notifies human staff with full context. |

---

## Feature Coverage

How each core feature is met, and where to see it running.
✅ = implemented and demonstrable · ◐ = implemented with the stated limits.

| # | Required feature | Status | What is built | Where to see it |
| --- | --- | --- | --- | --- |
| 01 | Live voice interface | ✅ | Smallest AI streaming STT/TTS, continuous voice mode with voice-activity detection, barge-in (caller can interrupt), sentence-by-sentence speech output synthesised in parallel, a short spoken acknowledgement when a turn takes over a second. Patients can call from any phone's browser for free: a `/call` link opens a mobile call page (English, हिंदी or Hinglish; captions; interrupting; a type-instead box), each call limited in length and locked to its own conversation. Optional paid phone line: a Twilio number reaches the same receptionist (signed webhook, 8 kHz media stream, caller-ID + name verification) | `/journeyguard/voice` → Live Voice Mode; `/call` web call page; setup in RUNBOOK §4 |
| 02 | Patient-journey state machine | ✅ | 18-state journey engine in PostgreSQL with hash-chained event history; a returning caller verifies by phone + name and resumes their own journey on a new call. Memory across calls: a request the caller started but did not finish ("a cardiology appointment") is saved and offered back on their next call | `/journeyguard/voice` (Journey 1), patient Passport, `/journeyguard/lab` |
| 03 | Hospital tool integrations | ◐ | Agent tools for registration, caller verification, patient record, department/doctor availability, booking, rescheduling, structured pre-visit intake (reason, conditions, allergies, medicines, insurance; recorded as said, never interpreted), live lab-report status, report-gated follow-up booking, queue status, front-desk handoff and emergency escalation against a mock hospital API. Patient notifications go to a **mock** SMS/pager outbox (nothing is sent to a patient's phone); handoffs and emergencies also push a real alert to the front-desk phone (free ntfy app); queue position is estimated from the doctor's bookings that day; billing is answered from policy, not per-patient bills | Live Calls panel on `/journeyguard/staff` (tool calls + notifications) |
| 04 | Grounded hospital knowledge | ✅ | Retrieval over 13 approved hospital documents (timings, billing, preparation, departments, doctors, policies); answers cite the source document, unknown questions are declined instead of guessed | Source chips in the voice console and Live Calls panel |
| 05 | Clinical-safety and escalation layer | ✅ | Deterministic red-flag circuit breaker (EN / Hindi / Hinglish) runs before the AI model; refuses diagnosis and medication advice; emergencies suspend routine booking | `/journeyguard/voice` (try "I have chest pain") |
| 06 | Human handoff mechanism | ✅ | Two paths. Emergencies: escalation with concern summary, urgency and the unfinished request; routine work is suspended until staff acknowledge and resolve. Non-urgent: a caller who asks for a person, or is upset or confused, is queued for the front desk with a summary and their unfinished request, without stopping their journey; staff close it with a note. The front-desk phone gets a push alert (free ntfy app) with the caller, the reason, a summary and a one-tap **Call back**; the dashboard shows the call-back number and whether the alert went through | Urgent banner, "Callers waiting for a person" and Live Calls on `/journeyguard/staff` |
| 07 | Multilingual support | ✅ | English, Hindi and Hindi-English code-switching (Hinglish), detected per turn | `/journeyguard/voice` |
| 08 | Supervisor dashboard | ✅ | Live calls with transcript, caller identity, intent, extracted booking details, intake answers, remembered requests, tool calls and outcomes, escalation and handoff alerts; front-desk handoff queue; active journeys, pending tasks and audit history. Calls are saved to Postgres every turn, so the panel (and a call in progress) survives an API restart | `/journeyguard/staff`, `/journeyguard/logs` |

**Workflow coverage:** intake (registration, verification, pre-visit intake) → booking (availability, booking, rescheduling, memory across calls) → preparation (grounded preparation answers) → in-hospital (queue status) → follow-up (live report status, follow-up that waits for the report, follow-up booking). The four demo journeys in the voice console walk through all five stages.

**Evaluation:** a 63-call end-to-end conversation suite (routine booking, rescheduling, incomplete information, angry callers, ambiguous symptoms, emergencies, sensitive-data probes, grounding, human handoff, pre-visit intake, memory across calls, post-visit follow-up) runs against the live model. Results, run-to-run stability and failure transcripts are in [PS01_CONVERSATION_EVAL.md](docs/journeyguard/PS01_CONVERSATION_EVAL.md). Reproduce with `python scripts/run_conversation_eval.py --runs 3` from `backend/` (runs the whole stack in one process; no API server needed). CI runs the test suite on every push and the live eval nightly (`.github/workflows/jg-live-eval.yml`, needs the `OPENAI_API_KEY` secret).

---

## Repository Structure

What every file and script does is in the **[File Guide](docs/FILE_GUIDE.md)**.

```text
vap-journeyguard/
├── backend/
│   ├── app/
│   │   ├── main.py           # FastAPI app: API, mock hospital, /call page, /health
│   │   ├── voice_agent/      # Vaani: orchestrator, safety check, speech, turn-taking, tools
│   │   ├── journeyguard/     # Booking engine: routes, services, state machine, workers, security
│   │   └── mock_hospital/    # Stand-in hospital system with fault switches
│   ├── migrations/           # Database schema and rules (Alembic)
│   ├── scripts/              # Demo preparation and evaluation scripts
│   ├── tests/                # unit, integration, db, e2e
│   └── .env.example          # Environment variable template
├── frontend/                 # Next.js staff console and patient pages
├── infra/                    # Local PostgreSQL and Redis (Docker Compose)
├── docs/                     # File guide, blueprint, runbook, evaluation reports
├── ui-components/            # Design system and HTML mockups
└── .github/workflows/        # CI and the nightly live evaluation
```

---

## Quick Start

The commands below are for Windows PowerShell. On macOS or Linux, activate the virtual environment with
`source .venv/bin/activate`, use `cp` instead of `copy`, and `export PYTHONPATH=.` instead of `$env:PYTHONPATH = "."`.

### 0. Prerequisites

- Git
- Python 3.13
- Node.js 22 or newer
- Docker Desktop (runs PostgreSQL and Redis)

Clone the repository:

```powershell
git clone https://github.com/Merpinos/vap-journeyguard.git
cd vap-journeyguard
```

### 1. PostgreSQL and Redis

From the repository root:

```powershell
docker compose -f infra/docker-compose.jg.yml up -d
docker compose -f infra/docker-compose.jg.yml ps    # wait until both show "healthy"
```

### 2. Backend API (terminal 1)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Open `backend\.env` and set `OPENAI_API_KEY` and `SMALLEST_API_KEY`; the voice receptionist needs both.
Never commit `.env`.

Create the database, load the demo data and start the API:

```powershell
alembic upgrade head
$env:PYTHONPATH = "."
python -m app.mock_hospital.seed
python scripts\prepare_demo.py
uvicorn app.main:app --port 8000
```

### 3. Background worker (terminal 2)

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
arq app.journeyguard.workers.settings.WorkerSettings
```

### 4. Frontend console (terminal 3)

```powershell
cd frontend
npm ci
copy .env.example .env.local
npm run dev
```

### 5. Open

| Page | URL |
| --- | --- |
| Console overview | http://localhost:3000/journeyguard |
| Voice receptionist | http://localhost:3000/journeyguard/voice |
| Staff dashboard | http://localhost:3000/journeyguard/staff |
| Failure Simulation Lab | http://localhost:3000/journeyguard/lab |
| Web call page | http://localhost:8000/call |

The demo script, phone calls and desk-phone alerts are in the [Runbook](docs/journeyguard/RUNBOOK.md).

### Troubleshooting

- **"Running scripts is disabled on this system" when activating the venv:** run
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then activate again.
- **Settings seem to be ignored:** run every backend command from inside `backend\`. The app reads `.env`
  from the folder it is started in and falls back to defaults anywhere else.
- **Port 5432 is already in use:** another PostgreSQL is running on the machine. Stop it, or change the port
  in `infra/docker-compose.jg.yml` and in the three database URLs in `backend\.env`.
- **`password authentication failed for user "jg_app"`:** the database roles are created only the first time
  the container starts. Reset the database with `docker compose -f infra/docker-compose.jg.yml down -v`, then
  `up -d` and repeat the steps from `alembic upgrade head`.
- **Bookings say no slot is available:** run `python scripts\prepare_demo.py` again (from `backend\`, with
  `PYTHONPATH` set) to top up slots and release bookings from earlier runs.

---

## Documentation & UI

- **File Guide:** [docs/FILE_GUIDE.md](docs/FILE_GUIDE.md) — what each file and script does, and how a call flows through the code.
- **Technical Blueprint:** [VAP JourneyGuard Technical Implementation Blueprint](docs/journeyguard/VAP%20JourneyGuard%20Technical%20Implementation%20Blueprint.md) — covers the state machine, idempotency, reconciliation, retry worker, Failure Simulation Lab, and integration contracts.
- **UI Prototypes & Design System:** [ui-components/stitch_journeyguard_console_design_system](ui-components/stitch_journeyguard_console_design_system/journeyguard_design_system.md) — desktop (`1440px`) and mobile (`390px`) views for the Overview, Failure Simulation Lab, Patient Journey Passport, Recovery Logs, and Hospital Staff Dashboard.
