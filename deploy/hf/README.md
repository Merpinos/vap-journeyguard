---
title: VAP JourneyGuard
emoji: 🏥
colorFrom: indigo
colorTo: green
sdk: docker
app_port: 7860
pinned: false
short_description: Vaani, a voice receptionist for hospital calls (demo)
---

# VAP JourneyGuard: hosted demo

Vaani answers routine hospital calls in English, Hindi and Hinglish. JourneyGuard makes sure she never confirms a
booking the hospital has not confirmed, never books a slot twice, never loses a request, and puts emergencies in
front of a person. Everything here is a demo: the hospital, doctors, slots and lab are mocks, and the database is
reset each time the Space restarts.

- **Console** (front desk, live calls, simulation lab): open it once from the access link you were given.
- **Call page** (`/call`): talk to Vaani from any browser with a microphone, using the call link you were given.

## How this Space is set up

This Space holds only `Dockerfile` and this README; `deploy/hf/` in the project repository is the source of both.
At build time the Dockerfile pulls the code from the private GitHub repository and runs Postgres, Redis, the API,
the worker, the console and nginx in one container.

Space secrets:

| Secret | What it is |
|---|---|
| `GITHUB_TOKEN` | Fine-grained GitHub token, read-only access to the repository's contents (used at build time only) |
| `OPENAI_API_KEY` | Language model and embeddings |
| `SMALLEST_API_KEY` | Speech to text and text to speech |
| `CONSOLE_ACCESS_CODE` | Long random code in the console link (`/?access=...`) |
| `WEB_CALL_KEY` | Long random key in the call link (`/call?k=...`) |

Optional: `DESK_ALERT_NTFY_TOPIC` for front-desk phone alerts. Token signing keys are generated on each start.
