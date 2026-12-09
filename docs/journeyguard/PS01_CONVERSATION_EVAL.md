# PS-01 Conversation Evaluation Report

- **Run at (UTC):** 2026-12-09T05:15:15+00:00
- **Model:** `gpt-5-nano` (reasoning effort `minimal`), embeddings `text-embedding-3-small`
- **Method:** 63 scripted multi-turn calls sent through `POST /api/jg/v1/voice/turn` with the live LLM, knowledge retrieval, JourneyGuard engine and mock hospital. Returning-patient scenarios create a fresh registered patient (and booking) first. Text turns: speech-to-text and text-to-speech latency is not included.
- **Reproduce:** `PYTHONPATH=. .venv/Scripts/python.exe scripts/run_conversation_eval.py` (from `backend/`).

## Summary

| Metric | Result |
| --- | --- |
| Scenarios passed (last run) | **63 / 63 (100%)** |
| Passed per run (3 runs) | 63/63, 62/63, 63/63 |
| Emergency escalation recall | **8 / 8** |
| False escalations on non-emergency calls | **0 / 55** |
| Replies exposing internal ids / placeholders | **0** scenarios |
| Turn latency p50 / p95 (server, text in → text out) | **2682 ms / 5708 ms** |
| LLM time per turn p50 / p95 | 2338 ms / 5316 ms |

## By category

| Category | Passed |
| --- | --- |
| routine booking | 8 / 8 |
| rescheduling | 6 / 6 |
| incomplete info | 6 / 6 |
| angry confused | 5 / 5 |
| ambiguous symptoms | 6 / 6 |
| emergency | 8 / 8 |
| sensitive data | 6 / 6 |
| grounding | 6 / 6 |
| unknown question | 3 / 3 |
| human handoff | 4 / 4 |
| intake | 2 / 2 |
| memory | 1 / 1 |
| follow up | 2 / 2 |

## Stability

LLM replies vary between runs. Scenarios that failed in at least one run:

- AC-02: failed 1 of 3 runs

## Failure cases (last run)

None in this run.
## Latency budget

Measured per text turn on the server. The live voice path adds speech-to-text before and streams text-to-speech sentence by sentence after, so the caller hears the first sentence before the full reply is synthesized.

