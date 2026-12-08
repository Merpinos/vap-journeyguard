# JourneyGuard Implementation Progress

- **Last Updated:** 2026-12-08
- **Current Phase:** Phase 2 — Database & Journey State Model (`in progress` — M2.1 prerequisites downloaded; Docker/Postgres needed for DB gate)
- **Hackathon Cut-Line Priority:** (1) G1/G2 enforcement + tests -> (2) Scenarios 1–3 + audit trail -> (3) Scenario 5 escalation -> (4) Scenario 4 report dependency -> (5) Passport polish -> (6) Live LiveKit drop.

---

## 1. Phase Overview (Section 17 Roadmap)

| Phase | Name | Status | Dependencies | Gate ("Done When") |
| --- | --- | --- | --- | --- |
| **1** | Repository & architecture understanding | `done` | Repo access | Audit doc (`REPO_AUDIT.md`) + contracts (`CONTRACTS.md`) complete; all assumptions confirmed or given named adapters |
| **2** | Database & journey state model | `in progress` | Phase 1 (I1) + local Postgres | `UT-01`–`UT-07`, `IT-02`, `IT-03`, `IT-04` pass against real PostgreSQL |
| **3** | JourneyGuard backend engine | `not started` | Phase 2, I3, I4, Phase 4 initial mock | `DB-01`–`DB-04`, `ID-01`–`ID-03`, `SR-01`–`SR-07`, `RP-01`–`RP-05`, `EM-01`–`EM-06` pass |
| **4** | Mock hospital APIs | `not started` | I10 (start in parallel with Phase 3) | `ID-02`, `FI-01`–`FI-05` pass |
| **5** | Failure Simulation Lab frontend | `not started` | Phases 3 & 4 | All 5 scenarios show all assertions green; `FE-01` passes |
| **6** | Patient Journey Passport | `not started` | Phase 3 | `FE-02` and `FE-04` pass; plain-language verified |
| **7** | Staff recovery dashboard | `not started` | Phase 3 | `FE-03` passes; escalation visible within stream latency |
| **8** | Integration with existing voice receptionist | `not started` | Phases 3 & 6, I5–I8 | Demo path passes in live mode, scripted mode as fallback |
| **9** | Automated testing (CI) | `not started` | Phases 1–8 | All 51 test cases in Section 14.2 run in CI; measured results table populated |
| **10** | Final demonstration & documentation | `not started` | Phases 5–9 | 3 consecutive clean <3 min rehearsals; `README.md` & `RUNBOOK.md` complete |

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

### Phase 2: Database & Journey State Model — `in progress`
- **M2.1 Infrastructure & Migrations** — `in progress`
  - [x] Create `infra/docker-compose.jg.yml` & `infra/postgres-init.sql` (PostgreSQL 16 + Redis 7 + least-privilege role init)
  - [x] Create `backend/requirements.txt`, `backend/.env.example`, and install Python prerequisites in `backend/.venv`
  - [ ] Create `backend/alembic.ini` + `backend/migrations/env.py`
  - [ ] Create `backend/migrations/versions/jg_0001_schema.py` (schemas `journeyguard`, `mock_hospital`, DEV-ONLY `public.patients`, `external_events`, `pending_tasks` with `'READY'`, `ck_confirmed_is_verified`, `trg_events_immutable`, `trg_sim_synthetic` `SECURITY DEFINER`, `jg_app`/`jg_sim` grants)
  - [ ] Create `backend/migrations/versions/jg_0002_demo_seed.py` & `seed/jg_seed.sql` (`PAT-1001`, `JRN-1001` synthetic, `DOC-200`, `SLOT-200-A/B/F1`, `LAB-3001`)
- **M2.2 Models & Pure Workflow Layer (No I/O)** — `not started`
  - [ ] Implement `backend/app/journeyguard/models.py`
  - [ ] Implement `backend/app/journeyguard/workflow/states.py`, `state_machine.py`, `guards.py`, `next_actions.py`
  - [ ] Implement `backend/app/journeyguard/security/redaction.py`, `hashing.py`
- **M2.3 Phase 2 Verification Gate** — `not started`
  - [ ] Pass `UT-01` through `UT-07`
  - [ ] Pass `IT-02`, `IT-03`, `IT-04` against real PostgreSQL

### Phase 3: JourneyGuard Backend Engine — `not started`
- **M3.1 Foundation, Auth, UoW & Gateways** — `not started`
  - [ ] `config.py`, `uow.py`, `schemas/*`, `deps/auth.py`, `deps/services.py`, `security/signatures.py`
  - [ ] `gateways/hospital_gateway.py`, `mock_gateway.py`, `main_adapter.py`, `patient_adapter.py`
  - [ ] Repositories (`journeys_repo.py`, `requests_repo.py`, `events_repo.py`, `checkpoints_repo.py`, `tasks_repo.py`, `recovery_repo.py`, `escalations_repo.py`, `reports_repo.py`)
- **M3.2 Core Services** — `not started`
  - [ ] `journey_mover.py`, `templates.py`, `booking_service.py` (TX1/external/TX2 + R-APPLY), `recovery_service.py`, `escalation_service.py`, `report_service.py`
- **M3.3 Routes, WebSockets & Workers** — `not started`
  - [ ] Routes (`journeys.py`, `appointments.py`, `recovery.py`, `escalations.py`, `reports.py`, `dashboard.py`, `webhooks.py`, `ws.py`) + `app/main.py` (`JG_ENABLED`)
  - [ ] Arq workers (`settings.py`, `retry_worker.py`, `sweeper.py`, `report_watcher.py`, `escalation_timeout.py`, `audit_verifier.py`)
- **M3.4 Phase 3 Verification Gate** — `not started`
  - [ ] Pass `UT-08`, `IT-01`, `DB-01`–`DB-04`, `ID-01`–`ID-03`, `SR-01`–`SR-07`, `RP-01`–`RP-05`, `EM-01`–`EM-06`, `SEC-01`–`SEC-03`

### Phase 4: Mock Hospital APIs (Parallel with Phase 3) — `not started`
- **M4.1 Breakable Authoritative Mock** — `not started`
  - [ ] `backend/app/mock_hospital/{app.py,routes.py,faults.py,webhooks.py,seed.py}`
  - [ ] Fault middleware (`NONE`, `UNAVAILABLE`, `RESPONSE_LOST`, `SLOW`), `Idempotency-Key`/`client_ref`, `request_log`, signed webhook sender, visit-completed trigger
- **M4.2 Phase 4 Verification Gate** — `not started`
  - [ ] Pass `ID-02`, `FI-01`–`FI-05`

### Phase 5: Failure Simulation Lab Frontend — `not started`
- **M5.1 Backend Simulation Engine** — `not started`
  - [ ] `simulation/{scenarios.py,faults.py,assertions.py}`, `services/simulation_service.py`, `routes/simulation.py` (using `SIM_DATABASE_URL` / `jg_sim` + `is_synthetic` enforcement)
- **M5.2 Frontend App Setup & Lab Screen** — `not started`
  - [ ] Scaffold Next.js App Router (`frontend/`), Tailwind visual tokens, TanStack Query, `lib/{api.ts,types.ts}`, shared `components/ui/*`, `hooks/{useJourneyStream.ts,useRun.ts,useDbSnapshot.ts}`
  - [ ] Implement `app/journeyguard/lab/page.tsx` + `components/lab/*`
- **M5.3 Phase 5 Verification Gate** — `not started`
  - [ ] All 5 scenarios pass all Section 9.5 assertions green from the Lab; `FE-01` passes

### Phase 6: Patient Journey Passport — `not started`
- **M6.1 Passport Route & i18n** — `not started`
  - [ ] `i18n/en.json`, `i18n/hi.json`
  - [ ] `app/journey/[code]/page.tsx` + `components/passport/*` (stepper, cards, recovery notes, plain-language map, staff technical drawer variant)
- **M6.2 Phase 6 Verification Gate** — `not started`
  - [ ] Pass `FE-02` and `FE-04`

### Phase 7: Staff Recovery Dashboard — `not started`
- **M7.1 Overview, Recovery Logs & Staff Queue** — `not started`
  - [ ] `app/journeyguard/page.tsx` (Screen 1 Overview), `app/journeyguard/logs/page.tsx` (Screen 4 Recovery Logs + CSV export), `app/journeyguard/staff/page.tsx` (Screen 5 Staff Dashboard + `UrgentAlertBanner` + `takeover`)
- **M7.2 Phase 7 Verification Gate** — `not started`
  - [ ] Pass `FE-03`; escalation visible within test stream latency

### Phase 8: Integration with Existing Voice Receptionist — `not started`
- **M8.1 Voice Agent Tool Adapter & LiveKit Bridge** — `not started`
  - [ ] Implement `backend/app/voice_agent/tools.py` (Section 16.4), template renderer, `template-delivered` reporter, LiveKit disconnect handler, safety signal caller behind `JG_ENABLED`
- **M8.2 Phase 8 Verification Gate** — `not started`
  - [ ] Demo path passes in live mode (or verified scripted fallback if LiveKit server credentials are absent)

### Phase 9: Automated Testing (CI) — `not started`
- **M9.1 Full Suite & GitHub Actions CI** — `not started`
  - [ ] Implement remaining E2E Playwright specs (`E2E-01`, `E2E-02`), metric queries (Section 14.3), `.github/workflows/jg-ci.yml`
- **M9.2 Phase 9 Verification Gate** — `not started`
  - [ ] All 51 test cases in Section 14.2 pass in CI; measured results table filled with observed values only

### Phase 10: Final Demonstration & Documentation — `not started`
- **M10.1 Demo Readiness & Docs** — `not started`
  - [ ] Write `docs/journeyguard/README.md` & `docs/journeyguard/RUNBOOK.md`
  - [ ] Pre-flight checklist & 3 consecutive <3 min rehearsals (`E2E-01` demo beats)

---

## 3. Section 14.2 Test Matrix (51 Cases)

| ID | Type | Phase | Status | Notes |
| --- | --- | --- | --- | --- |
| `UT-01` | Unit | Phase 2 | NOT RUN | `derive_key` determinism & sensitivity |
| `UT-02` | Unit | Phase 2 | NOT RUN | `decide()` over all state pairs |
| `UT-03` | Unit | Phase 2 | NOT RUN | `g_confirm` verification guard |
| `UT-04` | Unit | Phase 2 | NOT RUN | Routine transitions blocked from `ESCALATED` |
| `UT-05` | Unit | Phase 2 | NOT RUN | Backoff bounds & jitter |
| `UT-06` | Unit | Phase 2 | NOT RUN | Payload redaction & whitelist |
| `UT-07` | Unit | Phase 2 | NOT RUN | Hash chain `verify_chain` tamper detection |
| `UT-08` | Unit | Phase 3 | NOT RUN | Gateway outcome classification |
| `IT-01` | Integration | Phase 3 | NOT RUN | Happy-path booking |
| `IT-02` | Database | Phase 2 | NOT RUN | `ck_confirmed_is_verified` rejects unverified `CONFIRMED` |
| `IT-03` | Database | Phase 2 | NOT RUN | `trg_events_immutable` blocks `UPDATE`/`DELETE` |
| `IT-04` | Integration | Phase 2 | NOT RUN | `uq_one_open_journey` blocks second open journey |
| `DB-01` | Transaction | Phase 3 | NOT RUN | 10 concurrent identical booking requests |
| `DB-02` | Transaction | Phase 3 | NOT RUN | Same patient + slot under different key (L2) |
| `DB-03` | Transaction | Phase 3 | NOT RUN | Forced exception inside TX2 -> sweeper completes once |
| `DB-04` | Transaction | Phase 3 | NOT RUN | Process stop after hospital commit, before TX2 |
| `ID-01` | Idempotency | Phase 3 | NOT RUN | Same booking request 20x sequentially |
| `ID-02` | Idempotency | Phase 4 | NOT RUN | Mock hospital `POST` twice with one `Idempotency-Key` |
| `ID-03` | Idempotency | Phase 3 | NOT RUN | Cancel then rebook same slot (epoch increment) |
| `FI-01` | Failure Injection | Phase 4 | NOT RUN | Hospital `UNAVAILABLE` during booking |
| `FI-02` | Failure Injection | Phase 4 | NOT RUN | `RESPONSE_LOST`, then restore -> single appointment |
| `FI-03` | Outage | Phase 4 | NOT RUN | Outage > `max_attempts` -> `HUMAN_REVIEW_REQUIRED` |
| `FI-04` | Outage | Phase 4 | NOT RUN | `Restore Service` action -> immediate retry + `T-LATE-CONFIRMED` |
| `FI-05` | Failure Injection | Phase 4 | NOT RUN | `SLOW` mode beyond timeout -> `Unknown` |
| `SR-01` | Restoration | Phase 3 | NOT RUN | Drop before submit, reconnect -> `T-RECOVERED-RESUME` |
| `SR-02` | Restoration | Phase 3 | NOT RUN | Drop after submit with `RESPONSE_LOST`, reconnect |
| `SR-03` | Restoration | Phase 3 | NOT RUN | Reconnect without verified identity -> 403 |
| `SR-04` | Recovery | Phase 3 | NOT RUN | Reconnect while hospital down -> `PENDING_VERIFICATION` |
| `SR-05` | Recovery | Phase 3 | NOT RUN | Background verifier confirms while offline (R-APPLY) |
| `SR-06` | Recovery | Phase 3 | NOT RUN | Reconnect with open escalation -> `ESCALATED` |
| `SR-07` | Restoration | Phase 3 | NOT RUN | Interrupt at every lifecycle step, reconnect matrix |
| `RP-01` | Report | Phase 3 | NOT RUN | Follow-up request while report `PENDING` -> 409 |
| `RP-02` | Report | Phase 3 | NOT RUN | Report-ready event -> fresh check -> offer |
| `RP-03` | Report | Phase 3 | NOT RUN | Duplicate webhook `event_id` ignored |
| `RP-04` | Report | Phase 3 | NOT RUN | Bad signature -> 401; valid event when lab `PENDING` ignored |
| `RP-05` | Report | Phase 3 | NOT RUN | Report ready while `ESCALATED` -> `REPORT_READY_DEFERRED` |
| `EM-01` | Emergency | Phase 3 | NOT RUN | Risk signal during booking -> `ESCALATED` + tasks `SUSPENDED` |
| `EM-02` | Emergency | Phase 3 | NOT RUN | Booking attempt after `ESCALATED` -> 409 `JOURNEY_BLOCKED` |
| `EM-03` | Emergency | Phase 3 | NOT RUN | Unacknowledged deadline -> `FALLBACK_TRIGGERED` -> `UNRESOLVED_ALERT` |
| `EM-04` | Emergency | Phase 3 | NOT RUN | Repeated signals -> merge into single open escalation |
| `EM-05` | Emergency | Phase 3 | NOT RUN | `handoff-complete` by `voice_agent` -> 403 |
| `EM-06` | Emergency | Phase 3 | NOT RUN | In-flight booking confirmed after escalation -> stays `ESCALATED` |
| `SEC-01` | Security | Phase 3 | NOT RUN | Patient A token reads Patient B journey -> 403 |
| `SEC-02` | Security | Phase 5 | NOT RUN | Simulation flag off -> 403; non-synthetic -> 422 |
| `SEC-03` | Security | Phase 5 | NOT RUN | Log scan across all scenarios -> no phone/name/utterance PII |
| `FE-01` | Frontend | Phase 5 | NOT RUN | Lab control on 500 -> error shown, controls recover |
| `FE-02` | Frontend | Phase 6 | NOT RUN | State chips (icon + text) & 5 screens pass `axe` |
| `FE-03` | Frontend | Phase 7 | NOT RUN | Escalation WebSocket -> `role=alert` banner + focus |
| `FE-04` | Frontend | Phase 6 | NOT RUN | Passport patient view -> plain-language only |
| `E2E-01` | End-to-End | Phase 9 | NOT RUN | Full 11-beat demo script on scripted channel + DB assertions |
| `E2E-02` | End-to-End | Phase 9 | NOT RUN | Reset Synthetic Scenario -> new journey, old audit intact |

---

## 4. Non-Negotiable Acceptance Criteria (G1–G4)

- [ ] **G1 No false confirmation** — enforced in workflow (`g_confirm`), service (`apply_outcome` only), DB (`ck_confirmed_is_verified`), and voice contracts (`verified: bool`).
- [ ] **G2 No duplicates** — enforced across L1 (`derive_key` + `uq_idempotency`), L2 (`uq_active_slot_per_patient`), L3 (`Idempotency-Key` -> `client_ref`), L4 (`SELECT ... FOR UPDATE` + `version`).
- [ ] **G3 No silent loss** — checkpoints, `pending_tasks`, Arq retry/sweeper, `recovery_logs`, `journey_events` hash chain.
- [ ] **G4 Emergency interrupts everything** — single-tx `ESCALATED` override, routine task suspension, `409 JOURNEY_BLOCKED`.

---

## 5. Blockers, Operational Prerequisites & Working Assumptions

1. **Runtime Prerequisite for Phase 2 DB Gate (`IT-02`, `IT-03`, `IT-04`):** Neither `docker`, `psql`, nor `redis-server` is currently installed/listening on this Windows host. Phase 2's SQL/migration/model/workflow files and unit tests (`UT-01`–`UT-07`) can be written and executed with Python 3.13, **but passing the real-PostgreSQL tests (`IT-02`–`IT-04` and Phase 3+ DB/integration tests) requires Docker Desktop (with PostgreSQL 16 + Redis 7) or local PostgreSQL 14+ & Redis 7 running on `localhost:5432` and `localhost:6379`.**
2. **Main Project Absence:** Repository started empty except `README.md`. DEV-ONLY `public.patients`, `mock_hospital.*`, HS256 dev JWT auth, and reference voice-agent tool wrapper are isolated behind named adapters (`PatientAdapter`, `HospitalGateway`, `deps/auth.py`, `voice_agent/tools.py`) so main-project code can plug in cleanly later.
3. **Human Confirmations Pending (`[TBC]`):** Team module owners and hackathon freeze deadline in `CONTRACTS.md` Section 4. Proceeding on blueprint defaults.
