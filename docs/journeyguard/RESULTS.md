# JourneyGuard Measured Verification Results (Section 14.3)

- **Measured at (UTC):** `2026-12-08T10:31:20.793422+00:00`
- **Environment:** PostgreSQL 16 (`jg-postgres`), Redis 7 (`jg-redis`), FastAPI ASGI in-process client

## Observed Guarantee & Latency Metrics

| Metric | Target | Measured Result |
| --- | --- | --- |
| False confirmation count (`status='CONFIRMED' AND NOT verified`) | 0 | **0** |
| Duplicate hospital appointments per `client_ref` | 0 | **0** |
| Hash-chain audit integrity across benchmark journeys | 100% intact | **100% intact** |
| Reconnect reconciliation latency (`CALL_DROP`) | < 2000 ms | **182.35 ms** |
| Happy-path booking latency | < 2000 ms | **166.98 ms** |
| Service restoration reconciliation latency (`API_FAILURE`) | < 2000 ms | **234.25 ms** |
| Emergency escalation override latency (`EMERGENCY`) | < 1000 ms | **68.84 ms** |
