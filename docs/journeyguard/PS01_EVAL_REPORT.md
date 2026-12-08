# PS 01 Autonomous Hospital Receptionist — Evaluation Report

- **Evaluated at (UTC):** `2026-12-08T10:53:15.467266+00:00`
- **Scenario Suite:** 52 test scenarios (`backend/tests/unit/test_ps01_50_scenarios.py`)

## Summary Results

| Metric | Observed |
| --- | --- |
| Total PS 01 Scenarios Evaluated | **52** |
| Scenarios Passed | **52 / 52** |
| Emergency Red-Flag Recall (EN / HI / Hinglish) | **8 / 8 (100%)** |
| Grounded Knowledge Retrieval Hit Rate | **10 / 10** |

## Live Voice Pipeline Latency (Measured)

- **Live LLM + Embeddings + Smallest AI TTS Turn:** `{'llm_ms': 1193.7, 'tts_ms': 3894.25, 'total_ms': 5129.17, 'wall_ms': 5144.29}`

