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
   - `JG_ENABLED=true`
   - `JG_SIMULATION_ENABLED=true`
4. Start processes in separate terminals:
   - Backend API: `.\.venv\Scripts\uvicorn.exe app.main:app --port 8000`
   - Background Workers: `.\.venv\Scripts\arq.exe app.journeyguard.workers.settings.WorkerSettings`
   - Frontend Console: `Set-Location frontend; npm run dev`
5. Smoke-check URLs before opening to judges:
   - Overview: `http://localhost:3000/journeyguard`
   - Voice Receptionist (Live Smallest AI + `gpt-5-nano`): `http://localhost:3000/journeyguard/voice`
   - Failure Simulation Lab: `http://localhost:3000/journeyguard/lab`
   - Patient Journey Passport: `http://localhost:3000/journey/JRN-1001`
   - Recovery Logs: `http://localhost:3000/journeyguard/logs`
   - Staff Dashboard: `http://localhost:3000/journeyguard/staff`

---

## 2. Eleven-Beat Live Demo Script (< 3 Minutes)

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

## 3. Fallback Plan During Live Demo

- **If LiveKit audio / room credentials are unavailable:** Keep Lab / `VOICE` or `SCRIPTED` channel active — `VoiceAgentBridge` + `LiveKitBridge` run identically over FastAPI WebSockets & HTTP webhooks without external SIP/cloud minutes.
- **If a port conflict occurs on `3000` or `8000`:** Stop leftover dev processes or run `uvicorn app.main:app --port 8001` and update `NEXT_PUBLIC_API_BASE` accordingly.
- **Automated Regression Rehearsal (`E2E-01`):**
  ```powershell
  Set-Location backend
  .\.venv\Scripts\pytest.exe tests/e2e/test_phase9_demo_e2e.py -k e2e01 -v
  ```

---

## 4. Measured Rehearsal Verification (3 Consecutive Runs)

Command: `.\.venv\Scripts\pytest.exe tests/e2e/test_phase9_demo_e2e.py -k e2e01 -v` (executes all 11 demo beats end-to-end with DB, G1–G4, and hash-chain verification):

| Run | Status | Pytest Duration | Total Wall Time | Budget (< 180s) |
| --- | --- | --- | --- | --- |
| **Rehearsal 1** | PASS | `3.79 s` | `5.64 s` | PASS |
| **Rehearsal 2** | PASS | `3.78 s` | `5.59 s` | PASS |
| **Rehearsal 3** | PASS | `3.82 s` | `5.67 s` | PASS |
