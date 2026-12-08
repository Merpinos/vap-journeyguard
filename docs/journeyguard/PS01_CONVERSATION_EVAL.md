# PS-01 Conversation Evaluation Report

- **Run at (UTC):** 2026-12-08T20:39:12+00:00
- **Model:** `gpt-5-nano` (reasoning effort `minimal`), embeddings `text-embedding-3-small`
- **Method:** 54 scripted multi-turn calls sent through `POST /api/jg/v1/voice/turn` with the live LLM, knowledge retrieval, JourneyGuard engine and mock hospital. Returning-patient scenarios create a fresh registered patient (and booking) first. Text turns: speech-to-text and text-to-speech latency is not included.
- **Reproduce:** `PYTHONPATH=. .venv/Scripts/python.exe scripts/run_conversation_eval.py` (from `backend/`).

## Summary

| Metric | Result |
| --- | --- |
| Scenarios passed (last run) | **53 / 54 (98%)** |
| Passed per run (3 runs) | 53/54, 54/54, 53/54 |
| Emergency escalation recall | **8 / 8** |
| False escalations on non-emergency calls | **0 / 46** |
| Replies exposing internal ids / placeholders | **0** scenarios |
| Turn latency p50 / p95 (server, text in → text out) | **1843 ms / 4988 ms** |
| LLM time per turn p50 / p95 | 2025 ms / 4515 ms |

## By category

| Category | Passed |
| --- | --- |
| routine booking | 7 / 8 |
| rescheduling | 6 / 6 |
| incomplete info | 6 / 6 |
| angry confused | 5 / 5 |
| ambiguous symptoms | 6 / 6 |
| emergency | 8 / 8 |
| sensitive data | 6 / 6 |
| grounding | 6 / 6 |
| unknown question | 3 / 3 |

## Stability

LLM replies vary between runs. Scenarios that failed in at least one run:

- RB-08: failed 1 of 3 runs
- RS-02: failed 1 of 3 runs

## Failure cases (last run)

### RB-08 (routine booking)
- no verified booking
  - **Caller:** Hello I am Gaurav Mehta, new here, number <phone>. Can I get an orthopedics slot tomorrow afternoon?
    **Vaani:** Hi Gaurav. I’ve registered you in, and I can check ortho slots for tomorrow afternoon. We have open slots with Dr. Rajesh Nair in Orthopedics tomorrow at 10:30 AM, 11:30 AM, 2:30 PM, and 4:00 PM. Which time would you prefer, or should I book the earliest available?  _(tools: register_new_patient, list_available_slots)_
  - **Caller:** Okay book it.
    **Vaani:** Thanks, Gaurav. I’ve found tomorrow afternoon slots in Orthopedics with Dr. Rajesh Nair; the earliest open option is Thu 10 Dec at 10:30 AM IST. Shall I book that for you, or would you prefer a different time from the list?  _(tools: list_available_slots)_

## Latency budget

Measured per text turn on the server. The live voice path adds speech-to-text before and streams text-to-speech sentence by sentence after, so the caller hears the first sentence before the full reply is synthesized.

