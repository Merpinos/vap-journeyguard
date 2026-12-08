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
    Patient["Patient Browser / Phone Mic (WebRTC / WAV)"] -->|Audio / Text| VoiceUI["Next.js Console (/journeyguard/voice)"]
    VoiceUI -->|POST /api/jg/v1/voice/turn| STT["Smallest AI Pulse STT (lang=hi / codemix)"]
    STT --> Safety["Deterministic ClinicalSafetyCircuitBreaker"]
    Safety -->|EMERGENCY Red Flag| Escalate["JourneyGuard Single-TX ESCALATED + Suspend Tasks"]
    Escalate -->|WS /ws/staff| StaffUI["Staff Dashboard UrgentAlertBanner"]
    Safety -->|SAFE| LLM["OpenAI gpt-5-nano Orchestrator"]
    LLM -->|text-embedding-3-small| KB["Grounded Hospital Knowledge Base (12 Policies/Prep Docs)"]
    LLM -->|Tools| JG["JourneyGuard Engine (18-State Machine + G1-G4)"]
    JG -->|Idempotency-Key| Hosp["Hospital Gateway / Mock Hospital APIs"]
    JG -->|PostgreSQL 16 + Redis 7 / Arq| Audit["Hash-Chained journey_events + Recovery Workers"]
    LLM --> Guard["Deterministic G1 Output Guard"]
    Guard --> TTS["Smallest AI Lightning v3.1 TTS (chinmayi)"]
    TTS -->|audio/wav + Barge-in| VoiceUI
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

---

## 4. Deployment Model & Path to Production

1. **Today (Demo / Hackathon Sandbox):** Docker Compose runs PostgreSQL 16 (`jg_app` + `jg_sim` least-privilege roles) + Redis 7 locally; FastAPI hosts JourneyGuard + Mock Hospital APIs + Voice Orchestrator behind feature flags; Next.js hosts all 6 screens.
2. **Hospital Production Integration:** Swap `MockHospitalGateway` -> FHIR/HL7 EHR adapter (`HospitalGateway` protocol), `PatientAdapter` -> Hospital MPI/OTP auth, and `hospital_knowledge.json` -> hospital-approved CMS/PDF store, while keeping the deterministic JourneyGuard state machine, G1–G4 constraints, and ClinicalSafetyCircuitBreaker unchanged.
