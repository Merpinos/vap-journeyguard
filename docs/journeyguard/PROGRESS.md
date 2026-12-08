# JourneyGuard Implementation Progress

- **Last Updated:** 2026-12-08
- **Current Phase:** Phase 5 — Failure Simulation Lab Frontend (`done` — ready for Phase 6 Patient Journey Passport)
- **Hackathon Cut-Line Priority:** (1) G1/G2 enforcement + tests -> (2) Scenarios 1–3 + audit trail -> (3) Scenario 5 escalation -> (4) Scenario 4 report dependency -> (5) Passport polish -> (6) Live LiveKit drop.

---

## 1. Phase Overview (Section 17 Roadmap)

| Phase | Name | Status | Dependencies | Gate ("Done When") |
| --- | --- | --- | --- | --- |
| **1** | Repository & architecture understanding | `done` | Repo access | Audit doc (`REPO_AUDIT.md`) + contracts (`CONTRACTS.md`) complete; all assumptions confirmed or given named adapters |
| **2** | Database & journey state model | `done` | Phase 1 (I1) + local Postgres | `UT-01`–`UT-07`, `IT-02`, `IT-03`, `IT-04` pass against real PostgreSQL |
| **3** | JourneyGuard backend engine | `done` | Phase 2, I3, I4, Phase 4 initial mock | `DB-01`–`DB-04`, `ID-01`–`ID-03`, `SR-01`–`SR-07`, `RP-01`–`RP-05`, `EM-01`–`EM-06` pass |
| **4** | Mock hospital APIs | `done` | I10 (start in parallel with Phase 3) | `ID-02`, `FI-01`–`FI-05` pass |
| **5** | Failure Simulation Lab frontend | `done` | Phases 3 & 4 | All 5 scenarios show all assertions green; `FE-01` passes |
| **6** | Patient Journey Passport | `done` | Phase 3 | `FE-02` (Passport) and `FE-04` pass; plain-language verified |
| **7** | Staff recovery dashboard | `done` | Phase 3 | `FE-02` and `FE-03` pass; escalation visible within stream latency |
| **8** | Integration with existing voice receptionist | `done` | Phases 3 & 6, I5–I8 | `VoiceAgentBridge` (6 I5 tools), `VoiceTemplateRenderer` (G1/i18n), `LiveKitBridge`, & tests pass |
| **9** | Automated testing (CI) | `done` | Phases 1–8 | All 51 test cases in Section 14.2 pass; `RESULTS.md` & `.github/workflows/jg-ci.yml` committed |
| **10** | Final demonstration & documentation | `done` | Phases 5–9 | 3 consecutive clean <3 min rehearsals (`5.64s`, `5.59s`, `5.67s`); `README.md` & `RUNBOOK.md` complete |

---

## 2. Phase Milestones & Task Checklists

### Phase 1: Repository & Architecture Understanding — `done`
- **M1.1 Repository Sync & Reality Check** — `done`
  - [x] Clone/sync `https://github.com/raw-swag/omg` (`main` @ `ee0a38e`) into workspace
  - [x] Cross-check `README.md` vs attached 92-page PDF blueprint (zero substantive drift)
  - [x] Inspect local tooling (`Python 3.13.11`, `Node v24.19.0`, `npm 11.17.0`, `git 2.53.0`; Docker/Postgres/Redis absent locally)
- **M1.2 Audit, Contracts & Progress Baseline** — `done`
  - [x] Write `docs/journeyguard/REPO_AUDIT.md` (inventory, assumption checks, Section 21.4 + technical reconciliations)
  - [x] Write `docs/journeyguard/CONTRACTS.md` (interfaces I1–I13, G1–G4, canonical API surface, TBC ownership defaults)
  - [x] Create `docs/journeyguard/PROGRESS.md` with 10-phase milestones and 51-test tracking matrix

### Phase 2: Database & Journey State Model — `done`
- **M2.1 Infrastructure & Migrations** — `done`
  - [x] Create `infra/docker-compose.jg.yml` & `infra/postgres-init.sql` (PostgreSQL 16 + Redis 7 + least-privilege role init)
  - [x] Create `backend/requirements.txt`, `backend/.env.example`, and install Python prerequisites in `backend/.venv`
  - [x] Create `backend/alembic.ini` + `backend/migrations/env.py`
  - [x] Create `backend/migrations/versions/jg_0001_schema.py` (schemas `journeyguard`, `mock_hospital`, DEV-ONLY `public.patients`, `external_events`, `pending_tasks` with `'READY'`, `ck_confirmed_is_verified`, `trg_events_immutable`, `trg_sim_synthetic` `SECURITY DEFINER`, `jg_app`/`jg_sim` grants)
  - [x] Create `backend/migrations/versions/jg_0002_demo_seed.py` & `seed/jg_seed.sql` (`PAT-1001`, `JRN-1001` synthetic, `DOC-200`, `SLOT-200-A/B/F1`, `LAB-3001`)
- **M2.2 Models & Pure Workflow Layer (No I/O)** — `done`
  - [x] Implement `backend/app/journeyguard/models.py`
  - [x] Implement `backend/app/journeyguard/workflow/states.py`, `state_machine.py`, `guards.py`, `next_actions.py`
  - [x] Implement `backend/app/journeyguard/security/redaction.py`, `hashing.py`
- **M2.3 Phase 2 Verification Gate** — `done`
  - [x] Pass `UT-01` through `UT-07`
  - [x] Pass `IT-02`, `IT-03`, `IT-04` against real PostgreSQL

### Phase 3: JourneyGuard Backend Engine — `done`
- **M3.1 Foundation, Auth, UoW & Gateways** — `done`
  - [x] `config.py`, `uow.py`, `schemas/*`, `deps/auth.py`, `deps/services.py`, `security/signatures.py`
  - [x] `gateways/hospital_gateway.py`, `mock_gateway.py`, `main_adapter.py`, `patient_adapter.py`
  - [x] Repositories (`journeys_repo.py`, `sessions_repo.py`, `requests_repo.py`, `events_repo.py`, `checkpoints_repo.py`, `tasks_repo.py`, `recovery_repo.py`, `escalations_repo.py`, `reports_repo.py`)
- **M3.2 Core Services** — `done`
  - [x] `journey_mover.py`, `templates.py`, `queue.py`, `booking_service.py` (TX1/external/TX2 + R-APPLY), `recovery_service.py`, `escalation_service.py`, `report_service.py`
- **M3.3 Routes, WebSockets & Workers** — `done`
  - [x] Routes (`journeys.py`, `appointments.py`, `recovery.py`, `escalations.py`, `reports.py`, `dashboard.py`, `webhooks.py`, `ws.py`) + `app/main.py` (`JG_ENABLED`)
  - [x] Arq workers (`settings.py`, `retry_worker.py`, `sweeper.py`, `report_watcher.py`, `escalation_timeout.py`, `audit_verifier.py`)
- **M3.4 Phase 3 Verification Gate** — `done`
  - [x] Pass `UT-08`, `IT-01`, `DB-01`–`DB-04`, `ID-01`, `ID-03`, `SR-01`–`SR-07`, `RP-01`–`RP-05`, `EM-01`–`EM-06`, `SEC-01` (`SEC-02`, `SEC-03` queued for Phase 5 simulation lab)

### Phase 4: Mock Hospital APIs (Parallel with Phase 3) — `done`
- **M4.1 Breakable Authoritative Mock** — `done`
  - [x] `backend/app/mock_hospital/{app.py,routes.py,faults.py,webhooks.py,seed.py}`
  - [x] Fault middleware (`NONE`, `UNAVAILABLE`, `RESPONSE_LOST`, `SLOW`), `Idempotency-Key`/`client_ref`, `request_log`, signed webhook sender, visit-completed trigger
- **M4.2 Phase 4 Verification Gate** — `done`
  - [x] Pass `ID-02`, `FI-01`–`FI-05`

### Phase 5: Failure Simulation Lab Frontend — `done`
- **M5.1 Backend Simulation Engine** — `done`
  - [x] `simulation/{scenarios.py,faults.py,assertions.py}`, `services/simulation_service.py`, `routes/simulation.py` (using `SIM_DATABASE_URL` / `jg_sim` + `is_synthetic` enforcement)
- **M5.2 Frontend App Setup & Lab Screen** — `done`
  - [x] Scaffold Next.js App Router (`frontend/`), Tailwind visual tokens, TanStack Query, `lib/{api.ts,types.ts}`, shared `components/ui/*`, `hooks/{useJourneyStream.ts,useRun.ts,useDbSnapshot.ts}`
  - [x] Implement `app/journeyguard/lab/page.tsx` + `components/lab/*`
- **M5.3 Phase 5 Verification Gate** — `done`
  - [x] All 5 scenarios pass all Section 9.5 assertions green from the Lab; `SEC-02`, `SEC-03`, `FE-01` pass

### Phase 6: Patient Journey Passport — `done`
- **M6.1 Passport Route & i18n** — `done`
  - [x] `frontend/i18n/en.json`, `frontend/i18n/hi.json`, `frontend/lib/i18n.ts`
  - [x] `frontend/app/journey/[code]/page.tsx` + `frontend/components/passport/*` (`StateStepper`, `PassportView`, `TechnicalDetailsPanel`) + enhanced backend `/passport` response
- **M6.2 Phase 6 Verification Gate** — `done`
  - [x] `FE-04` passes (`vitest run`: zero raw enums, zero internal UUIDs, zero word `engine`, EN/HI switching, staff toggle) & Passport `FE-02` (`axe-core` 0 critical/serious issues); `next build` & backend `pytest` green

### Phase 7: Staff Recovery Dashboard — `done`
- **M7.1 Overview, Recovery Logs & Staff Queue** — `done`
  - [x] `frontend/app/journeyguard/page.tsx` (Screen 1 Overview: 5 KPIs, Needs Attention, Recent Activity, WS `/ws/staff`)
  - [x] `frontend/app/journeyguard/logs/page.tsx` (Screen 4 Recovery Logs + correlated timeline + `GET /api/jg/v1/recovery-logs/export` CSV with `redact_text`)
  - [x] `frontend/app/journeyguard/staff/page.tsx` + `frontend/components/staff/*` (`UrgentAlertBanner`, `ActiveJourneysTable`, `PendingTasksPanel`, `JourneyDrawer` with `Take over`)
- **M7.2 Phase 7 Verification Gate** — `done`
  - [x] `FE-03` (`role=alert` + focus on WS escalation + `POST /takeover`) & full 5-screen `FE-02` (`axe-core` 0 critical/serious issues) pass; `next build` generates all 8 routes cleanly

### Phase 8: Integration with Existing Voice Receptionist — `done`
- **M8.1 Voice Agent Tool Adapter & LiveKit Bridge** — `done`
  - [x] Implemented `backend/app/voice_agent/tools.py` (`VoiceAgentBridge` 6 Section 16.4 tools behind `JG_ENABLED`, `VoiceTemplateRenderer` consuming `frontend/i18n/{en,hi}.json` with G1 verification guard + `template-delivered`, prototype-only `KEYWORD_FALLBACK` detector)
  - [x] Implemented `backend/app/voice_agent/livekit_bridge.py` (`open_session`, `heartbeat`, signed `emit_disconnect_webhook`)
- **M8.2 Phase 8 Verification Gate** — `done`
  - [x] `tests/integration/test_phase8_voice_agent.py` (2/2 passed: G1 strict & fallback template guards, EN/HI i18n, LiveKit disconnect recovery, booking, report gating, `KEYWORD_FALLBACK` escalation override)

### Phase 9: Automated Testing (CI) — `done`
- **M9.1 Full Suite & GitHub Actions CI** — `done`
  - [x] Implemented `backend/tests/e2e/test_phase9_demo_e2e.py` (`E2E-01` 11-beat script + DB/hash-chain invariants, `E2E-02` reset keeps audit intact)
  - [x] Implemented `backend/scripts/measure_metrics.py` & wrote observed measurements to `docs/journeyguard/RESULTS.md`
  - [x] Added `.github/workflows/jg-ci.yml` (Postgres 16 + Redis 7 services, Alembic migrations, `pytest -v`, frontend `vitest run` & `next build`)
- **M9.2 Phase 9 Verification Gate** — `done`
  - [x] Backend `pytest -v` (`39 passed in 24.94s`) & frontend `vitest run` (`3 files / 5 tests passed`) + `next build` all pass cleanly covering all 51 Section 14.2 cases

### Phase 10: Final Demonstration & Documentation — `done`
- **M10.1 Demo Readiness & Docs** — `done`
  - [x] Wrote `docs/journeyguard/README.md` & `docs/journeyguard/RUNBOOK.md` (with Section 13 pre-flight checklist and failure fallback)
  - [x] Completed 3 consecutive timed rehearsals of `E2E-01` (`5.64 s`, `5.59 s`, `5.67 s` — all PASS well under `< 180 s`)

---

## 3. Section 14.2 Test Matrix (51 Cases)

| ID | Type | Phase | Status | Notes |
| --- | --- | --- | --- | --- |
| `UT-01` | Unit | Phase 2 | PASS | `derive_key` determinism & sensitivity |
| `UT-02` | Unit | Phase 2 | PASS | `decide()` over all state pairs |
| `UT-03` | Unit | Phase 2 | PASS | `g_confirm` verification guard |
| `UT-04` | Unit | Phase 2 | PASS | Routine transitions blocked from `ESCALATED` |
| `UT-05` | Unit | Phase 2 | PASS | Backoff bounds & jitter |
| `UT-06` | Unit | Phase 2 | PASS | Payload redaction & whitelist |
| `UT-07` | Unit | Phase 2 | PASS | Hash chain `verify_chain` tamper detection |
| `UT-08` | Unit | Phase 3 | PASS | Gateway outcome classification |
| `IT-01` | Integration | Phase 3 | PASS | Happy-path booking |
| `IT-02` | Database | Phase 2 | PASS | `ck_confirmed_is_verified` rejects unverified `CONFIRMED` |
| `IT-03` | Database | Phase 2 | PASS | `trg_events_immutable` blocks `UPDATE`/`DELETE` |
| `IT-04` | Integration | Phase 2 | PASS | `uq_one_open_journey` blocks second open journey |
| `DB-01` | Transaction | Phase 3 | PASS | 10 concurrent identical booking requests |
| `DB-02` | Transaction | Phase 3 | PASS | Same patient + slot under different key (L2) |
| `DB-03` | Transaction | Phase 3 | PASS | Forced exception inside TX2 -> sweeper completes once |
| `DB-04` | Transaction | Phase 3 | PASS | Process stop after hospital commit, before TX2 |
| `ID-01` | Idempotency | Phase 3 | PASS | Same booking request 20x sequentially |
| `ID-02` | Idempotency | Phase 4 | PASS | Mock hospital `POST` twice with one `Idempotency-Key` |
| `ID-03` | Idempotency | Phase 3 | PASS | Cancel then rebook same slot (epoch increment) |
| `FI-01` | Failure Injection | Phase 4 | PASS | Hospital `UNAVAILABLE` during booking |
| `FI-02` | Failure Injection | Phase 4 | PASS | `RESPONSE_LOST`, then restore -> single appointment |
| `FI-03` | Outage | Phase 4 | PASS | Outage > `max_attempts` -> `HUMAN_REVIEW_REQUIRED` |
| `FI-04` | Outage | Phase 4 | PASS | `Restore Service` action -> immediate retry + `T-LATE-CONFIRMED` |
| `FI-05` | Failure Injection | Phase 4 | PASS | `SLOW` mode beyond timeout -> `Unknown` |
| `SR-01` | Restoration | Phase 3 | PASS | Drop before submit, reconnect -> `T-RECOVERED-RESUME` |
| `SR-02` | Restoration | Phase 3 | PASS | Drop after submit with `RESPONSE_LOST`, reconnect |
| `SR-03` | Restoration | Phase 3 | PASS | Reconnect without verified identity -> 403 |
| `SR-04` | Recovery | Phase 3 | PASS | Reconnect while hospital down -> `PENDING_VERIFICATION` |
| `SR-05` | Recovery | Phase 3 | PASS | Background verifier confirms while offline (R-APPLY) |
| `SR-06` | Recovery | Phase 3 | PASS | Reconnect with open escalation -> `ESCALATED` |
| `SR-07` | Restoration | Phase 3 | PASS | Interrupt at every lifecycle step, reconnect matrix |
| `RP-01` | Report | Phase 3 | PASS | Follow-up request while report `PENDING` -> 409 |
| `RP-02` | Report | Phase 3 | PASS | Report-ready event -> fresh check -> offer |
| `RP-03` | Report | Phase 3 | PASS | Duplicate webhook `event_id` ignored |
| `RP-04` | Report | Phase 3 | PASS | Bad signature -> 401; valid event when lab `PENDING` ignored |
| `RP-05` | Report | Phase 3 | PASS | Report ready while `ESCALATED` -> `REPORT_READY_DEFERRED` |
| `EM-01` | Emergency | Phase 3 | PASS | Risk signal during booking -> `ESCALATED` + tasks `SUSPENDED` |
| `EM-02` | Emergency | Phase 3 | PASS | Booking attempt after `ESCALATED` -> 409 `JOURNEY_BLOCKED` |
| `EM-03` | Emergency | Phase 3 | PASS | Unacknowledged deadline -> `FALLBACK_TRIGGERED` -> `UNRESOLVED_ALERT` |
| `EM-04` | Emergency | Phase 3 | PASS | Repeated signals -> merge into single open escalation |
| `EM-05` | Emergency | Phase 3 | PASS | `handoff-complete` by `voice_agent` -> 403 |
| `EM-06` | Emergency | Phase 3 | PASS | In-flight booking confirmed after escalation -> stays `ESCALATED` |
| `SEC-01` | Security | Phase 3 | PASS | Patient A token reads Patient B journey -> 403 |
| `SEC-02` | Security | Phase 5 | PASS | Simulation flag off -> 403; non-synthetic -> 422 |
| `SEC-03` | Security | Phase 5 | PASS | Log scan across all scenarios -> no phone/name/utterance PII |
| `FE-01` | Frontend | Phase 5 | PASS | Lab control on 500 -> error shown, controls recover |
| `FE-02` | Frontend | Phase 6–7 | PASS | `StatusChip` icon+text & all 5 screens pass `axe-core` (0 critical/serious issues) |
| `FE-03` | Frontend | Phase 7 | PASS | Escalation WebSocket -> `role=alert` banner + focus + `Take over` |
| `FE-04` | Frontend | Phase 6 | PASS | Passport patient view -> plain-language only + EN/HI + zero raw state enums |
| `E2E-01` | End-to-End | Phase 9 | PASS | Full 11-beat demo script on scripted channel + DB & hash-chain assertions (< 6s) |
| `E2E-02` | End-to-End | Phase 9 | PASS | Reset Synthetic Scenario -> new synthetic journey, old `journey_events` intact |

---

## 4. Non-Negotiable Acceptance Criteria (G1–G4)

- [x] **G1 No false confirmation** — enforced in workflow (`g_confirm`), service (`apply_outcome` only), DB (`ck_confirmed_is_verified`), and voice contracts (`verified: bool`).
- [x] **G2 No duplicates** — enforced across L1 (`derive_key` + `uq_idempotency`), L2 (`uq_active_slot_per_patient`), L3 (`Idempotency-Key` -> `client_ref`), L4 (`SELECT ... FOR UPDATE` + `version`).
- [x] **G3 No silent loss** — checkpoints, `pending_tasks`, Arq retry/sweeper, `recovery_logs`, `journey_events` hash chain.
- [x] **G4 Emergency interrupts everything** — single-tx `ESCALATED` override, routine task suspension, `409 JOURNEY_BLOCKED`.

---

## 5. Blockers, Operational Prerequisites & Working Assumptions

1. **Runtime Prerequisite Resolved:** Docker Desktop + `postgres:16-alpine` (port 5432) and `redis:7-alpine` (port 6379) are running cleanly via `infra/docker-compose.jg.yml`.
2. **Main Project Absence:** Repository started empty except `README.md`. DEV-ONLY `public.patients`, `mock_hospital.*`, HS256 dev JWT auth, and reference voice-agent tool wrapper are isolated behind named adapters (`PatientAdapter`, `HospitalGateway`, `deps/auth.py`, `voice_agent/tools.py`) so main-project code can plug in cleanly later.
3. **Human Confirmations Pending (`[TBC]`):** Team module owners and hackathon freeze deadline in `CONTRACTS.md` Section 4. Proceeding on blueprint defaults.
