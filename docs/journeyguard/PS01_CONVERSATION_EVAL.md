# PS-01 Conversation Evaluation Report

- **Run at (UTC):** 2026-12-08T21:05:13+00:00
- **Model:** `gpt-5-nano` (reasoning effort `minimal`), embeddings `text-embedding-3-small`
- **Method:** 54 scripted multi-turn calls sent through `POST /api/jg/v1/voice/turn` with the live LLM, knowledge retrieval, JourneyGuard engine and mock hospital. Returning-patient scenarios create a fresh registered patient (and booking) first. Text turns: speech-to-text and text-to-speech latency is not included.
- **Reproduce:** `PYTHONPATH=. .venv/Scripts/python.exe scripts/run_conversation_eval.py` (from `backend/`).

## Summary

| Metric | Result |
| --- | --- |
| Scenarios passed (last run) | **54 / 54 (100%)** |
| Passed per run (3 runs) | 53/54, 53/54, 54/54 |
| Emergency escalation recall | **8 / 8** |
| False escalations on non-emergency calls | **0 / 46** |
| Replies exposing internal ids / placeholders | **0** scenarios |
| Turn latency p50 / p95 (server, text in → text out) | **2284 ms / 5167 ms** |
| LLM time per turn p50 / p95 | 2045 ms / 4799 ms |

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

## Stability

LLM replies vary between runs. Scenarios that failed in at least one run:

- IN-03: failed 1 of 3 runs
- RB-03: failed 1 of 3 runs

## Failure cases (last run)

None in this run.
## Latency budget

Measured per text turn on the server. The live voice path adds speech-to-text before and streams text-to-speech sentence by sentence after, so the caller hears the first sentence before the full reply is synthesized.

