# JourneyGuard Interface Contracts (I1–I13) & Working Agreements

- **Status:** Working baseline signed off for Phase 2+ autonomous execution (human confirmation items marked `[TBC]`)
- **Last Updated:** 2026-12-08
- **Canonical Spec:** `README.md` (Sections 7–19 & 21.4)

---

## 1. Non-Negotiable Guarantees (Apply to Every Interface)

| ID | Guarantee | Contract Enforcement |
| --- | --- | --- |
| **G1** | **No false confirmation** | Only the backend engine (`BookingService.apply_outcome` / `apply_in_tx`) can set `CONFIRMED`, guarded by state machine `g_confirm`, DB constraint `ck_confirmed_is_verified`, and `verified: bool` in voice responses. The LLM has no confirmation tool. |
| **G2** | **No duplicates** | 4 layers: (L1) deterministic `sha256(journey_id, kind, doctor_id, slot_id, epoch)` + `uq_idempotency`; (L2) partial unique index `uq_active_slot_per_patient`; (L3) hospital `Idempotency-Key` -> `client_ref` + `uq_mock_slot_confirmed`; (L4) `SELECT ... FOR UPDATE` + `version`. |
| **G3** | **No silent loss** | Every interrupted/failed step is checkpointed (`INTENT`/`VERIFIED`), tracked in `pending_tasks`, retried with reconcile-first by Arq workers/sweeper, recorded in `recovery_logs` and append-only hash-chained `journey_events`, or escalated to `HUMAN_REVIEW_REQUIRED`. |
| **G4** | **Emergency interrupts everything** | `POST /journeys/{id}/escalations` transitions any non-terminal state to `ESCALATED` in one transaction, suspends all routine tasks (`SUSPENDED`), sets `needs_human = true`, and blocks all routine transitions (`409 JOURNEY_BLOCKED`). |

---

## 2. Interface Contracts I1–I13 (Section 16.3)

### I1 — Patient Identity
- **Question:** Name and type of patient table and primary key.
- **Decision (Working Default):** `public.patients(patient_id TEXT PRIMARY KEY, full_name TEXT NOT NULL, phone TEXT, language TEXT NOT NULL DEFAULT 'en')`.
- **Adapter:** `backend/app/journeyguard/gateways/patient_adapter.py` (`PatientAdapter` protocol, read-only `SELECT`). JourneyGuard never creates or mutates patients in production; `jg_0001_schema.py` includes `CREATE TABLE IF NOT EXISTS public.patients (...)` strictly as a DEV-ONLY stub when no main table exists.
- **Synthetic Seed:** `PAT-1001` (`Aarav Sharma`, `0000000001`, `en`), journey `JRN-1001` (`is_synthetic = TRUE`).

### I2 — Appointments & Hospital Gateway
- **Question:** Existing appointment table and booking function.
- **Decision (Working Default):** All hospital reads/writes go exclusively through `HospitalGateway` (`backend/app/journeyguard/gateways/hospital_gateway.py`):
  - `create_appointment(client_ref, patient_id, doctor_id, slot_id) -> Confirmed | Rejected | Unavailable | Unknown`
  - `find_by_client_ref(client_ref) -> Found | NotFound | Unreachable`
  - `get_report_status(report_id) -> Literal['ORDERED', 'PENDING', 'READY', 'UNREACHABLE']`
  - `cancel_appointment(client_ref, appointment_id) -> Cancelled | NotFound | Unreachable` (for T25 verified cancellation)
- **Implementations:**
  - `MockHospitalGateway` (HTTP via `httpx.AsyncClient` to `MOCK_HOSPITAL_BASE_URL` with `Idempotency-Key: client_ref` and `JG_HOSPITAL_TIMEOUT_S` timeout).
  - `MainHospitalAdapter` stub (`main_adapter.py`) ready for future swap-in.
- **`SLOT_TAKEN` Resolution (per Sec 21.4 #4):** When the hospital returns `409 SLOT_TAKEN` (`Rejected`), the request is marked `REJECTED` and the journey transitions `APPOINTMENT_PROCESSING -> APPOINTMENT_REQUESTED` so the patient may select a different slot (next attempt increments `epoch`).

### I3 — Auth Claims
- **Question:** JWT claim names and role names.
- **Decision (Working Default):** `Authorization: Bearer <JWT>` signed with `JG_JWT_SECRET` (`HS256` for prototype).
  - Required claims:
    - `sub`: string actor ID
    - `role`: one of `patient`, `caregiver`, `voice_agent`, `staff`, `judge`, `admin`, `system`
    - `patient_id`: string (required when `role` in `{patient, caregiver}`)
    - `identity_verified`: boolean (set by main auth module; defaults `false` if absent)
    - `consent_id`: optional string (for `caregiver`)
    - `scopes`: optional `list[str]` (e.g. `["BOOKING", "REPORT_STATUS"]` for `caregiver`)
    - `exp`, `iat`: standard numeric timestamps
- **Enforcement:** Single FastAPI dependency `require_roles(...)` + per-journey ownership/consent checks in `backend/app/journeyguard/deps/auth.py`. Default deny (`401 UNAUTHENTICATED`, `403 FORBIDDEN` / `ACCESS_DENIED`).

### I4 — Identity & Consent Output
- **Question:** What the main auth/consent module returns after verification.
- **Decision (Working Default):**
  ```json
  {
    "identity_verified": true,
    "access_decision": {
      "allow": true,
      "scope": ["BOOKING", "REPORT_STATUS"],
      "consent_id": "CONSENT-001"
    }
  }
  ```
- **Rule:** JourneyGuard **never** verifies patient identity itself and **never** creates consent records. Recovery (`POST /journeys/{id}/recover`) requires `identity_verified == true` and `access_decision.allow == true` (otherwise returns `403 ACCESS_DENIED`, discloses nothing, and logs `ACCESS_DENIED_ON_RECOVERY`). Caregiver disclosures record `consent_id` in `journey_events.payload`.

### I5 — Voice Tools (Section 16.4)
- **Question:** Tool names and which are re-pointed to JourneyGuard.
- **Decision (Working Default):** Reference wrapper in `backend/app/voice_agent/tools.py` behind feature flag `JG_ENABLED`:

| LLM Tool | JourneyGuard Endpoint | Response Returned to LLM |
| --- | --- | --- |
| `get_patient_context` | `GET /api/jg/v1/patients/{pid}/journey/active` | State facts + deterministic `next_actions` (12.4) |
| `save_progress` | `POST /api/jg/v1/journeys/{id}/checkpoints` (`kind="INTENT"`) | `{"saved": true}` |
| `book_appointment` | `POST /api/jg/v1/journeys/{id}/appointments` | `{"verified": bool, "status": str, "voice": {"template_id": str, "facts": dict}}` |
| `check_report_status` | `GET /api/jg/v1/journeys/{id}/reports` | Last verified status + `voice: {template_id, facts}` |
| `request_follow_up` | `POST /api/jg/v1/journeys/{id}/follow-ups` | Offer or waiting-task status + `voice: {template_id, facts}` |
| `request_human_help` | `POST /api/jg/v1/journeys/{id}/escalations` | `{"escalation_id": ..., "voice": {"template_id": "T-ESCALATION", "facts": {}}}` |

### I6 — Wording & Templates
- **Question:** Where `T-*` templates live, who renders them, and i18n.
- **Decision (Working Default):** Shared JSON files (`frontend/i18n/en.json` and `frontend/i18n/hi.json`, mirrored/loaded by `backend/app/journeyguard/services/templates.py`) keyed by the 12 canonical `template_id` values from Section 9.4 (`T-CONFIRMED`, `T-RECOVERED-CONFIRMED`, `T-RECOVERED-RESUME`, `T-ALREADY-BOOKED`, `T-SERVICE-DOWN`, `T-PENDING-VERIFY`, `T-LATE-CONFIRMED`, `T-REPORT-PENDING`, `T-REPORT-READY`, `T-ESCALATION`, `T-HUMAN-REVIEW`, `T-ACCESS-DENIED`).
- **Rule:** Confirmation templates (`T-CONFIRMED`, `T-RECOVERED-CONFIRMED`, `T-LATE-CONFIRMED`, `T-ALREADY-BOOKED` when already confirmed) are only emitted when `verified == true`. Voice layer renders the template with `facts` and reports delivery via `POST /api/jg/v1/journeys/{id}/template-delivered`.

### I7 — LiveKit Events & Call Sessions
- **Question:** Who owns the webhook endpoint and room naming.
- **Decision (Working Default):**
  - `POST /api/jg/v1/sessions` opens a `call_sessions` row and returns `{session_id, livekit_room}`.
  - Room naming convention: `jg-sess-{session_id}` (or explicit `livekit_room` mapped in `call_sessions`).
  - `POST /api/jg/v1/webhooks/livekit` verifies LiveKit signature (`LIVEKIT_API_SECRET` / HMAC fallback in dev) and forwards abnormal `participant_left` / `room_finished` disconnects to `sessions.on_disconnect`, triggering transition `T16 -> INTERRUPTED` if an open step exists.
  - Heartbeat backup: `POST /api/jg/v1/sessions/{sid}/heartbeat` updates `last_heartbeat_at`; sweeper detects stale sessions when webhooks are missed.

### I8 — Risk Signal & Safety Circuit Breaker
- **Question:** Payload and where it is raised.
- **Decision (Working Default):** `POST /api/jg/v1/journeys/{id}/escalations` (Section 10.3 payload: `risk_source`, `urgency`, redacted `concern_summary` <= 500 chars, `unfinished_request`).
- **Caution:** `KEYWORD_FALLBACK` is strictly a prototype demonstration backstop for the escalation path and must never be presented as clinical detection. Real clinical detection belongs to the main project's safety circuit breaker.

### I9 — Real-time Envelope (Section 16.5)
- **Question:** WebSocket message shape.
- **Decision (Working Default):**
  ```json
  {
    "v": 1,
    "type": "journey.event",
    "journey_id": "9d3e...",
    "journey_code": "JRN-1001",
    "seq": 42,
    "event_type": "CALL_DROPPED",
    "state": "INTERRUPTED",
    "ts": "2026-12-07T10:00:31+05:30"
  }
  ```
- **Transport:** Redis pub/sub channels (`jg:staff`, `jg:journey:{journey_id}`) feeding `WS /ws/staff` and `WS /ws/journeys/{id}` (auth via Bearer token in first WebSocket message; close code `4401` on failure). Clients refetch REST on `seq` gaps and fall back to 3-second polling if sockets fail.

### I10 — Mock Hospital APIs
- **Question:** Single shared mock and its features.
- **Decision (Working Default):** Mounted inside the FastAPI app at `/mock-hospital/v1` (internal/demo only, never exposed in patient UI), backed by `mock_hospital.*` schema:
  - `GET /mock-hospital/v1/slots`
  - `POST /mock-hospital/v1/appointments` (requires `Idempotency-Key` -> `client_ref`, unique per slot)
  - `GET /mock-hospital/v1/appointments?client_ref=...`
  - `GET /mock-hospital/v1/lab-reports/{report_id}`
  - `POST /mock-hospital/v1/admin/faults` (`NONE`, `UNAVAILABLE`, `RESPONSE_LOST`, `SLOW`)
  - `POST /mock-hospital/v1/admin/visit-completed`
  - `POST /mock-hospital/v1/admin/release-report` (sets `READY` + sends HMAC-signed webhook to `/api/jg/v1/webhooks/hospital/report-ready`)
  - `POST /mock-hospital/v1/admin/reset` (restores seed rows for synthetic patient without deleting `journey_events`)

### I11 — Database Migrations
- **Question:** Migration tool and ordering.
- **Decision (Working Default):** Alembic in `backend/migrations/`, asyncpg engine. Revisions:
  - `jg_0001_schema.py`: creates `journeyguard` and `mock_hospital` schemas, all tables/constraints/indexes/triggers, DEV-ONLY `public.patients` (`IF NOT EXISTS`), `journeyguard.external_events`, and least-privilege roles `jg_app` / `jg_sim`.
  - `jg_0002_demo_seed.py` (and `python -m app.mock_hospital.seed`): idempotent seed for `PAT-1001`, `JRN-1001` (`is_synthetic=true`), `DOC-200`, `SLOT-200-A/B/F1`, `LAB-3001`, `fault_config`.

### I12 — Environment & Ports (Section 19)
- **Question:** Variable names and ports.
- **Decision (Working Default):**
  - Ports: FastAPI `8000`, Next.js `3000`, PostgreSQL 16 `5432`, Redis 7 `6379`.
  - Backend env vars: `DATABASE_URL`, `SIM_DATABASE_URL`, `REDIS_URL`, `JG_ENABLED`, `JG_ENV`, `JG_SIMULATION_ENABLED`, `JG_JWT_SECRET`, `JG_JWT_ALGORITHM`, `JG_WEBHOOK_HMAC_SECRET`, `MOCK_HOSPITAL_BASE_URL`, `JG_HOSPITAL_TIMEOUT_S`, `JG_RETRY_BASE_S`, `JG_RETRY_CAP_S`, `JG_RETRY_JITTER_S`, `JG_MAX_ATTEMPTS`, `JG_VERIFY_FIRST_DELAY_S`, `JG_REPORT_POLL_INTERVAL_S`, `ESCALATION_ACK_TIMEOUT_S`, `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`.
  - Frontend env vars: `NEXT_PUBLIC_API_BASE=http://localhost:8000/api/jg/v1`, `NEXT_PUBLIC_WS_BASE=ws://localhost:8000`.

### I13 — Emergency Fallback
- **Question:** Hospital-approved fallback action, wording, acknowledgement deadline.
- **Decision (Working Default):**
  - `ESCALATION_ACK_TIMEOUT_S=30` (demo placeholder; production requires hospital clinical policy).
  - Patient template: `T-ESCALATION` (mentions calling emergency number `112`, no diagnosis).
  - Timeout worker (`escalation_timeout.py`): if not acknowledged before `ack_deadline_at`, transitions escalation `NOTIFIED -> FALLBACK_TRIGGERED -> UNRESOLVED_ALERT` and logs `FALLBACK_TRIGGERED`; **never** auto-marks `HANDOFF_COMPLETED`.

---

## 3. Canonical API Surface Summary

All 37 endpoints from Section 10.2 plus the 4 Section 16.3 additions (under `/api/jg/v1`, plus WebSockets `/ws/staff`, `/ws/journeys/{id}`):
- **Journeys & Sessions:** `POST /journeys`, `GET /journeys`, `GET /journeys/{id}`, `GET /patients/{pid}/journey/active`, `GET /journeys/{id}/passport`, `POST /journeys/{id}/checkpoints`, `GET /journeys/{id}/checkpoints/latest`, `GET /journeys/{id}/events`, `POST /sessions`, `POST /sessions/{sid}/heartbeat`, `POST /journeys/{id}/template-delivered`, `POST /journeys/{id}/takeover`.
- **Bookings & Verification:** `POST /journeys/{id}/appointments`, `GET /appointment-requests/{rid}`, `POST /appointment-requests/{rid}/verify`, `POST /appointment-requests/{rid}/retry`.
- **Reports & Follow-ups:** `GET /journeys/{id}/reports`, `POST /journeys/{id}/follow-ups`, `GET /journeys/{id}/tasks`, `PATCH /tasks/{tid}`.
- **Recovery & Escalations:** `POST /journeys/{id}/recover`, `POST /journeys/{id}/ack-recovery`, `GET /recovery-logs`, `POST /journeys/{id}/escalations`, `POST /escalations/{eid}/acknowledge`, `POST /escalations/{eid}/handoff-complete`, `POST /escalations/{eid}/resolve`, `GET /escalations`.
- **Webhooks & Dashboard:** `POST /webhooks/hospital/report-ready`, `POST /webhooks/livekit`, `GET /dashboard/overview`, `WS /ws/staff`, `WS /ws/journeys/{id}`.
- **Simulation Lab (`JG_SIMULATION_ENABLED=true` & `is_synthetic=true` only):** `GET /simulation/scenarios`, `POST /simulation/runs`, `GET /simulation/runs/{rid}`, `POST /simulation/runs/{rid}/faults`, `DELETE /simulation/runs/{rid}/faults/{fid}`, `POST /simulation/runs/{rid}/actions/{name}`, `POST /simulation/runs/{rid}/reset`, `GET /simulation/runs/{rid}/db-snapshot`, `GET /simulation/runs/{rid}/stream`.

---

## 4. Module Ownership & Open Human Decisions (TBC)

Working defaults per Section 16.2 (non-blocking; confirm with team lead):
- **Feature freeze deadline:** `[TBC — ask team lead Vishal M]`
- **Patient portal & call screen (Next.js):** Vishal M `[working default]`
- **FastAPI core, LiveKit agent, voice tools, safety circuit breaker:** Prem Gopal Soni `[TBC confirm safety module owner]`
- **FAQ / approved-document retrieval / waitlist / multilingual:** Aarushi Gupta, Saugat Rauniyar `[TBC]`
- **JourneyGuard engine, mock hospital extension, Lab, Passport, Staff panels:** Lead Implementation Engineer (this workstream)
