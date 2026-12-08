# VAP JourneyGuard

**Intelligent Patient Journey Recovery and Coordination Engine**  
Team VAP · CODERED'26 · Cassette Labs (Idea 1)

> *Do not build another AI receptionist. Build the hospital receptionist that knows how to recover when everything goes wrong.*

JourneyGuard is the reliability layer for an AI Hospital Receptionist. It tracks every patient action as a stateful **journey** (not a chat transcript), verifies each action against an authoritative hospital system before announcing it, and recovers gracefully when calls drop, APIs fail, or urgent symptoms arise.

---

## Core Guarantees

| # | Guarantee | Enforcement |
| --- | --- | --- |
| **G1** | **No false confirmation** | The assistant never claims an appointment is booked until the hospital system confirms it. Only the backend can set `CONFIRMED`. |
| **G2** | **No duplicates** | Server-derived idempotency keys, unique database indexes, and transactional state transitions ensure repeated requests produce one appointment. |
| **G3** | **No silent loss** | Interrupted or failed actions are saved as checkpoints, retried safely via a Redis-backed worker, or escalated to human staff. |
| **G4** | **Emergency interrupts routine work** | A risk signal immediately suspends routine booking and notifies human staff with full context. |

---

## Repository Structure

```text
VAP/
├── backend/                  # Python backend configuration & dependencies
│   ├── .env.example          # Environment variable template
│   └── requirements.txt      # Python package dependencies
├── docs/                     # Architecture & implementation documentation
│   └── journeyguard/
│       └── VAP JourneyGuard Technical Implementation Blueprint.md
├── infra/                    # Local infrastructure (Docker Compose)
│   ├── docker-compose.jg.yml # PostgreSQL & Redis services
│   └── postgres-init.sql     # Database initialization script
├── ui-components/            # Design system & HTML/Tailwind UI prototypes
│   └── stitch_journeyguard_console_design_system/
└── README.md
```

---

## Quick Start

### 1. Infrastructure (PostgreSQL & Redis)

Start the required backing services using Docker Compose:

```bash
docker compose -f infra/docker-compose.jg.yml up -d
```

### 2. Backend Environment

Create a virtual environment, install dependencies, and configure your `.env` file:

```bash
python -m venv backend/.venv
# Windows PowerShell:
backend\.venv\Scripts\Activate.ps1
# macOS/Linux:
# source backend/.venv/bin/activate

pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
```

---

## Documentation & UI

- **Technical Blueprint:** [VAP JourneyGuard Technical Implementation Blueprint](docs/journeyguard/VAP%20JourneyGuard%20Technical%20Implementation%20Blueprint.md) — covers the state machine, idempotency, reconciliation, retry worker, Failure Simulation Lab, and integration contracts.
- **UI Prototypes & Design System:** [ui-components/stitch_journeyguard_console_design_system](ui-components/stitch_journeyguard_console_design_system/journeyguard_design_system.md) — desktop (`1440px`) and mobile (`390px`) views for the Overview, Failure Simulation Lab, Patient Journey Passport, Recovery Logs, and Hospital Staff Dashboard.
