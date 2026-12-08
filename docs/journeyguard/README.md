# VAP JourneyGuard — Reliability Layer Overview

**Team VAP · CODERED'26 (Cassette Labs, Idea 1)**

JourneyGuard is the deterministic reliability, idempotency, state-persistence, and safety-override layer for Team VAP's AI Hospital Receptionist. The voice/LLM layer **never** mutates booking confirmation truth directly; all state transitions flow through validated PostgreSQL transactions, idempotent gateways, and Redis/Arq recovery workers.

---

## Core Guarantees (G1–G4)

1. **G1 — No False Confirmation:** Only the backend sets `APPOINTMENT_CONFIRMED` / `FOLLOW_UP_SCHEDULED` after `HOSPITAL_API` or `RECONCILIATION` verification (`workflow/guards.py`, PostgreSQL `ck_confirmed_is_verified`, `BookingService`, and `VoiceTemplateRenderer`). Confirmation voice templates (`T-CONFIRMED`, `T-RECOVERED-CONFIRMED`, `T-LATE-CONFIRMED`, `T-ALREADY-BOOKED`) are rejected with `403` unless `verified=True`.
2. **G2 — No Duplicates:** 4-layer idempotency:
   - L1: Server-derived SHA-256 `idempotency_key` (`derive_key`) + `uq_idempotency`
   - L2: Partial unique index `uq_active_slot_per_patient`
   - L3: Hospital `Idempotency-Key` -> `client_ref` + `uq_mock_slot_confirmed`
   - L4: PostgreSQL `SELECT ... FOR UPDATE` + optimistic `version` check
3. **G3 — No Silent Loss:** Every intent and verified outcome is checkpointed in `journeyguard.journey_checkpoints`; interrupted/failed calls enqueue `pending_tasks` processed by Arq workers (`retry_worker`, `sweeper`, `report_watcher`, `escalation_timeout`, `audit_verifier`), logged to `recovery_logs`, and appended to the SHA-256 hash-chained immutable `journey_events` log (`trg_events_immutable`).
4. **G4 — Emergency Interrupts Everything:** Any safety signal (`POST /api/jg/v1/journeys/{id}/escalations` or prototype `KEYWORD_FALLBACK` detector) atomically transitions the journey to `ESCALATED`, suspends all routine `pending_tasks`, blocks routine bookings (`409 JOURNEY_BLOCKED`), and alerts staff over WebSocket (`/ws/staff`).

---

## 6 Frontend Screens (`http://localhost:3000`)

| Screen | Route | Audience | Purpose |
| --- | --- | --- | --- |
| **1. Overview** | `/journeyguard` | Staff / Judges | 5 live KPI cards, Needs Attention queue, Recent Activity feed, WS stream |
| **2. Voice Receptionist** | `/journeyguard/voice` | Patients / Judges | Live Smallest AI STT/TTS + `gpt-5-nano` voice receptionist with barge-in & RAG |
| **3. Failure Simulation Lab** | `/journeyguard/lab` | Judges / QA | Interactive runner for all 5 failure scenarios + fault toggles + live DB snapshot |
| **4. Patient Journey Passport** | `/journey/[code]` | Patients | Plain-language status, EN/HI toggle, 5-step progress, recovery notes, optional staff toggle |
| **5. Recovery Logs** | `/journeyguard/logs` | Staff / Audit | Filterable recovery records, correlated event timeline, PII-redacted CSV export |
| **6. Staff Dashboard** | `/journeyguard/staff` | Hospital Staff | Pinned `UrgentAlertBanner` (`role="alert"` + focus), active journeys, task Retry/Resolve, `Take over` |

---

## Quick Local Setup

```powershell
# 1. Start PostgreSQL 16 + Redis 7
docker compose -f infra/docker-compose.jg.yml up -d

# 2. Backend migrations + server
cd backend
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000

# 3. Arq recovery workers (separate terminal)
cd backend
.\.venv\Scripts\arq.exe app.journeyguard.workers.settings.WorkerSettings

# 4. Frontend console (separate terminal)
cd frontend
npm run dev
```

See [RUNBOOK.md](./RUNBOOK.md) for the pre-flight checklist, 11-beat demonstration script, and failure fallbacks. See [PRODUCT_BRIEF.md](./PRODUCT_BRIEF.md) for the architecture diagram & AI boundary disclosure, [PS01_EVAL_REPORT.md](./PS01_EVAL_REPORT.md) for the 52-scenario evaluation report, and [RESULTS.md](./RESULTS.md) + [PROGRESS.md](./PROGRESS.md) for observed verification results.
