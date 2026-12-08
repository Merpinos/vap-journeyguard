# VAP JourneyGuard — Product Brief & Architecture (Cassette Labs PS 01)

## 1. Product Overview & Target User

**VAP JourneyGuard + Vaani Receptionist** is an autonomous, voice-first AI hospital front-desk operations platform serving:
- **Patients & Caregivers:** Natural English, Hindi, and Hinglish voice conversations with zero rigid IVR menus, plus a plain-language digital **Patient Journey Passport** (`/journey/{code}`).
- **Front-Desk Staff & Triage Nurses:** Live supervisor console (`/journeyguard/staff`) with instant `ESCALATED` interrupts, unfinished-request context, and recovery audit logs.
- **Hospital Administrators:** KPI overview (`/journeyguard`), failure injection lab (`/journeyguard/lab`), and PII-redacted CSV audit exports (`/journeyguard/logs`).

---

## 2. System Architecture (Deliverable 04)

```mermaid
flowchart LR
    Caller["Caller (browser mic / phone audio)"] -->|"audio, full-duplex WS /voice/ws"| Console["Voice console: VAD, barge-in, sentence playback"]
    Console --> STT["Smallest AI Pulse STT (EN / HI / Hinglish)"]
    STT --> Safety{"Deterministic red-flag circuit breaker"}
    Safety -->|"emergency"| Esc["JourneyGuard: single-transaction ESCALATED, routine tasks suspended"]
    Safety -->|"safe"| Orch["Orchestrator: identity gate + deterministic routing"]
    Orch <-->|"tool calls"| LLM["OpenAI gpt-5-nano (tool calling)"]
    Orch -->|"retrieve"| KB["Approved hospital knowledge (13 docs, text-embedding-3-small)"]
    Orch -->|"verify / register / slots / book / reschedule / report / queue / escalate"| JG["JourneyGuard engine (18 states, G1-G4 guarantees)"]
    JG -->|"idempotency key"| Hosp["Hospital gateway (mock hospital API)"]
    JG --> PG[("PostgreSQL 16: journeys, hash-chained events, tasks")]
    JG --> Worker["Arq worker: retries, reconciliation, sweeper"]
    Orch --> Guard["Output guards: no unverified confirmation, no internal ids"]
    Guard --> TTS["Smallest AI Lightning TTS (sentence streaming)"]
    TTS --> Console
    Orch -->|"each turn: transcript, tools, extracted details"| Board["Live call board + mock SMS/pager outbox"]
    Esc --> Redis["Redis pub/sub jg:staff"]
    Board --> Redis
    Redis -->|"WS /ws/staff"| Staff["Staff dashboard: Live Calls, urgent banner, journeys, audit"]
    Staff -->|"acknowledge / take over / resolve"| JG
```

---

## 3. Explicit AI vs. Deterministic Boundary

| Layer | Technology | Authority & Constraints |
| --- | --- | --- |
| **Speech Recognition (STT)** | Smallest AI `pulse` (`language=hi`) | Transcribes English, Hindi, and Hinglish speech. Zero DB mutation power. |
| **Conversational NLU & Tool Routing** | OpenAI `gpt-5-nano` (`reasoning_effort=minimal`) | Extracts slots/names/intents and chooses tools; **cannot** confirm bookings without backend `verified=true`. |
| **Hospital Knowledge Grounding** | OpenAI `text-embedding-3-small` RAG | Answers only from approved `hospital_knowledge.json` sources (`doc_id` cited in UI). |
| **Clinical Safety & Triage Lock** | Deterministic `ClinicalSafetyCircuitBreaker` | Runs before LLM tool loops on EN/HI/Hinglish red flags; enforces no-diagnosis refusal and single-tx `ESCALATED`. |
| **State Machine & Truth Ladder** | Deterministic PostgreSQL 16 + FastAPI | Sole authority for `APPOINTMENT_CONFIRMED`, 4-layer idempotency, Arq retry workers, and SHA-256 hash-chained `journey_events`. |
| **Voice Synthesis (TTS)** | Smallest AI `lightning-v3.1` (`chinmayi`) | Speaks verified template outputs and bilingual guidance; supports immediate user barge-in. |
| **Caller Identity Gate** | Deterministic (orchestrator + `/patients?phone=`) | Callers start unverified. Record-touching tools require phone **and** name to match, or a new registration; names must have been spoken by the caller; 3 failed attempts lock verification. A patient ID alone is never accepted. |
| **Action Routing & Output Guards** | Deterministic (orchestrator) | Forces the verify / register / book / reschedule tool when the caller's words require it, refuses slots that ignore the requested day/time, and strips internal ids and redaction placeholders from every reply. |
| **Human Oversight** | Front-desk staff via `/journeyguard/staff` | Every call is visible live with transcript, actions and extracted details; emergencies and handoffs page the desk; staff acknowledge, take over, resume or close. |

---

## 4. Deployment Model & Path to Production

1. **Today (Demo / Hackathon Sandbox):** Docker Compose runs PostgreSQL 16 (`jg_app` + `jg_sim` least-privilege roles) + Redis 7 locally; FastAPI hosts JourneyGuard + Mock Hospital APIs + Voice Orchestrator behind feature flags; Next.js hosts all 6 screens.
2. **Hospital Production Integration:** Swap `MockHospitalGateway` -> FHIR/HL7 EHR adapter (`HospitalGateway` protocol), `PatientAdapter` -> Hospital MPI/OTP auth, and `hospital_knowledge.json` -> hospital-approved CMS/PDF store, while keeping the deterministic JourneyGuard state machine, G1–G4 constraints, and ClinicalSafetyCircuitBreaker unchanged.
