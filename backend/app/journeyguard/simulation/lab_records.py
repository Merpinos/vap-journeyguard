"""Simulation Lab records: how they are named, kept out of staff views, and kept off real doctors' hours.

A Simulation Lab auto-run creates its own patient (PAT-SIM-...) and slot (SLOT-SIM-...). They exist to prove
recovery behaviour, not to be treated as patients, so the OPD queue, appointment book, patient directory and
the slot lists callers hear leave them out. Their slots start far in the future (2099 onward): the hospital
allows one slot per doctor per start time, so a lab slot must never take a real OPD time.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

SIM_PATIENT_PREFIX = "PAT-SIM-"
SIM_SLOT_PREFIX = "SLOT-SIM-"

# SQL fragments for the same rule (the prefixes are constants, never user input).
SQL_NOT_SIM_PATIENT = f"NOT LIKE '{SIM_PATIENT_PREFIX}%'"

LAB_SLOT_EPOCH = datetime(2099, 1, 1, tzinfo=timezone.utc)
_LAB_SLOT_SPREAD_MIN = 20_000_000  # about 38 years of distinct minutes


def is_sim_patient(patient_id: Any) -> bool:
    return str(patient_id or "").startswith(SIM_PATIENT_PREFIX)


def is_sim_slot(slot: Any) -> bool:
    """A Simulation Lab slot, given its id or a slot dict."""
    slot_id = slot.get("slot_id") if isinstance(slot, dict) else slot
    return str(slot_id or "").startswith(SIM_SLOT_PREFIX)


def lab_slot_start() -> datetime:
    """A start time for a lab or test slot: outside any real OPD day and almost never repeated.

    Callers insert with this and retry with a fresh time on the rare unique (doctor, time) collision.
    """
    return LAB_SLOT_EPOCH + timedelta(minutes=secrets.randbelow(_LAB_SLOT_SPREAD_MIN))
