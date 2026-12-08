# JourneyGuard Repository & Architecture Audit

- **Project:** VAP JourneyGuard — AI Hospital Receptionist Reliability Layer (Team VAP, CODERED'26, Cassette Labs, Idea 1)
- **Audit Date:** 2026-12-08
- **Phase:** Phase 1 (Step 0 + Repository & Architecture Understanding)
- **Repository:** `https://github.com/raw-swag/omg` (local workspace `c:\Users\SURAJ\Desktop\red`)
- **Branch / HEAD:** `main` @ `ee0a38ee669e5aa9dcd3e92d64c33532932be2b1` (`Update README.md`)

---

## 1. Repository Inventory (Actual State)

Inspection of the git history and working tree confirms the repository is currently **greenfield** containing only the canonical blueprint:

| Path | Size / Lines | Status | Notes |
| --- | --- | --- | --- |
| `README.md` | 155,289 bytes (CRLF) / 153,141 bytes (LF), 2,148 lines | Present (unmodified) | "VAP JourneyGuard: Technical Implementation Blueprint" (Dec 7, 2026) |

**Explicit non-existence checks:**
- No `backend/`, `frontend/`, `infra/`, `migrations/`, `seed/`, or `tests/` directories exist yet.
- No existing FastAPI app (`app/main.py`), Next.js app, Alembic environment, `public.patients` / `appointments` / `doctors` / `slots` SQL schema, auth/identity service, consent registry, LiveKit room/webhook service, voice-agent tool layer, safety circuit breaker, or mock hospital service exists in this repository.
- Git log has two commits on `main`: `05d438a Initial commit` and `ee0a38e Update README.md`.

---

## 2. Sources of Truth Cross-Check (`README.md` vs. Attached PDF Blueprint)

Both `README.md` and the attached 92-page PDF (*VAP JourneyGuard: Technical Implementation Blueprint*, Dec 7, 2026) were read in full.

- **Result:** **Zero substantive spec drift.** All 21 sections, SQL DDL (Section 7.2), state machine & transition table (Section 8), 5 failure scenarios & 12 `T-*` templates & automatic assertions (Section 9), backend API catalogue & implementation snippets (Section 10), 5 frontend screen specs (Section 11), coordination rules (Section 12), 11-beat demo script (Section 13), 51 test cases & metrics (Section 14), security/RBAC matrix (Section 15), integration contracts I1–I13 & 16.4 tool table (Section 16), 10-phase roadmap (Section 17), folder structure (Section 18), dependencies & DB roles (Section 19), DoD (Section 20), and Section 21.4 consistency notes match.
- **Minor formatting-only differences:** `@boss` (README) vs `boss` (PDF header); markdown escape characters (`\[WORKING\]`, `\_`) vs rendered PDF typography. No functional conflict.

---

## 3. Blueprint Assumptions Verification (Intro Items 1–5)

| # | Blueprint Assumption | Actual Repo Finding | Resolution / Named Adapter |
| --- | --- | --- | --- |
| **1** | Main project already has `patients` (and probably `appointments`, `doctors`, `slots`) tables; JourneyGuard reads via adapter and does not recreate them. | **Not present** (greenfield repo). | Use the DEV-ONLY `CREATE TABLE IF NOT EXISTS public.patients` stub from Section 7.2 (with `IF NOT EXISTS` and guarded by an Alembic flag/adapter so a future main DB table is never overwritten). Access `public.patients` strictly through a read-only `PatientAdapter` (`backend/app/journeyguard/gateways/patient_adapter.py`). Create `mock_hospital.*` (`doctors`, `slots`, `appointments`, `lab_reports`, `fault_config`, `request_log`) as the shared mock behind the `HospitalGateway` protocol (`backend/app/journeyguard/gateways/hospital_gateway.py`), plus a `MainHospitalAdapter` stub (`main_adapter.py`) ready to swap in when the main project's booking code lands. |
| **2** | Patient IDs are text such as `PAT-1001`. | **No existing schema to contradict.** | Confirm working default: `patient_id TEXT PRIMARY KEY` (e.g., `PAT-1001`). Isolated behind Contract I1 and `PatientAdapter` so changing to UUID/INT later only touches the FK column type in `jg_0001_schema.py` and the adapter. |
| **3** | Main project owns login and identity verification, LiveKit room creation, and the voice-agent tool layer. | **Not present** in this repo. | Implement clean, replaceable integration boundaries per Section 16: (a) Dev HS256 JWT auth dependency (`backend/app/journeyguard/deps/auth.py`) + dev token issuer script (`scripts/issue_dev_token.py`) honoring `identity_verified` and `access_decision` claims (never self-verifying identity); (b) `POST /api/jg/v1/sessions` + `POST /api/jg/v1/webhooks/livekit` + `POST /api/jg/v1/sessions/{sid}/heartbeat` for call-session & disconnect handling; (c) Reference voice-agent tool wrapper (`backend/app/voice_agent/tools.py`) implementing Section 16.4 behind `JG_ENABLED`. |
| **4** | Voice agent tools (`book`, `check_report`, etc.) can be re-pointed at JourneyGuard endpoints instead of calling the hospital API directly. | **Not present** in this repo. | Confirmed as Contract I5. Build the reference voice-agent tool layer (`backend/app/voice_agent/tools.py`) calling `/api/jg/v1/...` endpoints and returning strictly `{verified, status, template_id, facts}` (no unverified confirmation capability), toggled via `JG_ENABLED`. |
| **5** | Team roles: Vishal M (leader, patient story), Prem Gopal Soni (tech/voice), Aarushi Gupta, Saugat Rauniyar; module owners & freeze deadline TBC. | **Not specified in repo.** | Marked `[TBC]` in `CONTRACTS.md` Section 3 with working defaults from Section 16.2 (`Vishal` -> patient portal/Passport, `Prem` -> FastAPI core/LiveKit/voice tools/safety signal, `Aarushi/Saugat` -> FAQ/waitlist/multilingual, `JourneyGuard` -> lead implementation engineer). Proceeding without blocking. |

---

## 4. Blueprint Internal Inconsistencies & Reconciliations

### 4.1 Section 21.4 Corrections Adopted
All 9 items in Section 21.4 are adopted as canonical:
1. **Test count (14.2):** Section 14.2 lists **51** concrete test cases (`UT-01`–`08`, `IT-01`–`04`, `DB-01`–`04`, `ID-01`–`03`, `FI-01`–`05`, `SR-01`–`07`, `RP-01`–`05`, `EM-01`–`06`, `SEC-01`–`03`, `FE-01`–`04`, `E2E-01`–`02`), not 42.
2. **Simulator DB role (7.1 vs 19):** `jg_sim` has write access to `mock_hospital.*` (needed for fault config, holding lab reports, and reset), `journeyguard.simulation_runs`, and `INSERT`-only on `journeyguard.journey_events`; zero access to `public.*`.
3. **Scenario 1 `After submit` resume state (9.3):** Arms `RESPONSE_LOST` + disconnect; journey moves `APPOINTMENT_PROCESSING` -> `PENDING_VERIFICATION` -> `INTERRUPTED` with `resume_state = 'PENDING_VERIFICATION'`.
4. **`apply_outcome` state update (10.5 vs 12.5 Rule R-APPLY):** Replace `j.state != 'ESCALATED'` with `j.state in MOVABLE`, where `MOVABLE = {'APPOINTMENT_PROCESSING', 'SERVICE_UNAVAILABLE', 'PENDING_VERIFICATION', 'FOLLOW_UP_PENDING'}`. Resolve `SLOT_TAKEN` rejection by adding `('APPOINTMENT_PROCESSING', 'APPOINTMENT_REQUESTED')` to `ALLOWED` strictly when the request outcome is `REJECTED` (`SLOT_TAKEN`), so the patient can choose another slot without getting stuck.
5. **`GUARDS` table (8.6):** Register `('FOLLOW_UP_PENDING', 'FOLLOW_UP_SCHEDULED'): g_confirm` (and `('RECOVERED', 'APPOINTMENT_CONFIRMED'): g_confirm`, see 4.2 below).
6. **API catalogue (10.2 + 16.3):** Include the 4 additional endpoints from after Section 16.3: `POST /sessions`, `POST /journeys/{id}/ack-recovery`, `POST /journeys/{id}/takeover`, and `POST /journeys/{id}/template-delivered`.
7. **Pydantic v2:** Use `.model_dump()` instead of `.dict()`.
8. **Demo order & wording:** Never announce a booking before backend verification; follow Section 13's 11-beat sequence.
9. **Emergency metric:** Measure JourneyGuard's escalation execution path separately from safety detection sensitivity and report false alarms separately.

### 4.2 Additional Technical Reconciliations Discovered During Audit
1. **`pending_tasks.status` CHECK constraint lacks `'READY'` (Sec 7.2 vs Sec 9.3, 9.5, 12.2 D6, 12.3):**
   - Section 7.2 line 503 lists `('WAITING_DEPENDENCY','PENDING','RETRY_SCHEDULED','IN_PROGRESS','DONE','FAILED','NEEDS_HUMAN','SUSPENDED','CANCELLED')`.
   - However, Section 12.2 Rule D6 explicitly states *"it is `WAITING_DEPENDENCY`, `READY`, `DONE`, `SUSPENDED`, `CANCELLED` or `NEEDS_HUMAN`"*, Section 9.5 Report Delay assertion A2 checks *"task moved `WAITING_DEPENDENCY` to `READY`"*, and Section 12.3 calls `uow.tasks.mark_ready(task)`.
   - **Resolution:** Include `'READY'` in `journeyguard.pending_tasks.status` CHECK constraint in `jg_0001_schema.py` and `models.py`.
2. **`claim_external_event(event_id)` storage table (Sec 12.3 & RP-03 vs Sec 7.2):**
   - `report_service.py` (Sec 12.3) calls `uow.events.claim_external_event(event_id)` to deduplicate webhook deliveries (`RP-03`), which is not listed in Section 7.2 SQL.
   - **Resolution:** Add `journeyguard.external_events (event_id TEXT PRIMARY KEY, source TEXT NOT NULL, received_at TIMESTAMPTZ NOT NULL DEFAULT now())` in `jg_0001_schema.py` and grant `SELECT, INSERT` to `jg_app` (no `UPDATE`/`DELETE`).
3. **Least-privilege PostgreSQL sequence & trigger permissions (Sec 19 vs Sec 7.2):**
   - `journeyguard.journey_events` (`BIGSERIAL`) and `mock_hospital.request_log` (`BIGSERIAL`) require `USAGE, SELECT` on their sequences for `INSERT` to succeed under `jg_app` / `jg_sim`.
   - `journeyguard.require_synthetic()` queries `journeyguard.patient_journeys(is_synthetic)` on `BEFORE INSERT ON journeyguard.simulation_runs`, while `jg_sim` has no direct grant on `patient_journeys` in Section 19.
   - **Resolution:** Grant sequence usage explicitly in `jg_0001_schema.py` / init SQL, define `journeyguard.require_synthetic()` as `SECURITY DEFINER`, and grant `jg_sim` read-only `SELECT` on `journeyguard.*` tables needed for the read-only `GET /simulation/runs/{id}/db-snapshot` view (while keeping `jg_sim` strictly unable to write `journeyguard.patient_journeys`, `appointment_requests`, `pending_tasks`, etc., and zero privileges on `public.*`).
4. **`RECOVERED -> APPOINTMENT_CONFIRMED` guard (Sec 8.3 T19 vs Sec 8.6):**
   - Section 8.6 `GUARDS` only listed `APPOINTMENT_PROCESSING`, `SERVICE_UNAVAILABLE`, `PENDING_VERIFICATION` -> `APPOINTMENT_CONFIRMED`.
   - **Resolution:** Also register `('RECOVERED', 'APPOINTMENT_CONFIRMED'): g_confirm` so G1 holds on T19 as well.
5. **Template-delivered & session endpoints in Sec 10.2:**
   - Formally documented in `CONTRACTS.md` alongside the 37 endpoints from Section 10.2 (41 JourneyGuard endpoints + 8 mock hospital endpoints).

---

## 5. Local Environment Audit (Verified Tooling)

| Dependency | Expected by Blueprint (Sec 19) | Observed Locally | Status for Upcoming Phases |
| --- | --- | --- | --- |
| **Python** | 3.11+ (FastAPI, SQLAlchemy 2, Alembic, pytest) | `Python 3.13.11` | Available |
| **Node.js / npm** | Next.js + TypeScript + Vitest + Playwright | `Node v24.19.0`, `npm 11.17.0` | Available |
| **Git** | Version control | `git 2.53.0.windows.3` (`user.name=Merpinos`) | Available |
| **Docker / Docker Compose** | PostgreSQL 16 + Redis 7 via `infra/docker-compose.jg.yml` | `docker` binary **not found** on PATH or standard install paths (`C:\Program Files\Docker`) | **Prerequisite before Phase 2 DB gate** (must install/enable Docker Desktop or local PostgreSQL 14+ & Redis 7) |
| **PostgreSQL (`psql`)** | PostgreSQL 14+ (port 5432) | `psql` not found; port `127.0.0.1:5432` not listening | **Prerequisite before Phase 2 DB gate** |
| **Redis** | Redis 7 (port 6379) | `redis-server` not found; port `127.0.0.1:6379` not listening | **Prerequisite before Phase 3 worker/pubsub gate** |
| **WSL** | Optional container backend | `wsl -l -v` returned `Wsl/E_ACCESSDENIED` inside sandbox | Verify outside sandbox / host setup before Phase 2 |

---

## 6. Target Repository Layout (Section 18)

`README.md` remains untouched at repo root. All new implementation files will follow Section 18:
- `backend/app/main.py` — FastAPI entrypoint mounting `journeyguard_router` behind `JG_ENABLED` and `mock_hospital` in demo/dev.
- `backend/app/journeyguard/` — `config.py`, `models.py`, `uow.py`, `deps/`, `routes/`, `schemas/`, `services/`, `repositories/`, `workflow/`, `gateways/`, `workers/`, `simulation/`, `security/`.
- `backend/app/mock_hospital/` — `app.py`, `routes.py`, `faults.py`, `webhooks.py`, `seed.py`.
- `backend/app/voice_agent/` — reference tool adapter implementing Section 16.4 (`tools.py`) behind `JG_ENABLED`.
- `backend/migrations/versions/` — `jg_0001_schema.py`, `jg_0002_demo_seed.py`.
- `backend/tests/` — `unit/`, `integration/`, `db/`, `e2e/`, `conftest.py`.
- `frontend/` — Next.js App Router (`app/journeyguard/`, `app/journey/[code]/`, `components/`, `hooks/`, `lib/`, `i18n/`, `tests/`).
- `infra/docker-compose.jg.yml` — PostgreSQL 16 + Redis 7 + role initialization.
- `docs/journeyguard/` — `REPO_AUDIT.md`, `CONTRACTS.md`, `PROGRESS.md`, `README.md`, `RUNBOOK.md`.
