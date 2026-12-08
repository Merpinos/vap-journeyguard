from datetime import datetime, timezone
import hashlib
import json
from typing import Any, Sequence


def canonical_json(payload: dict[str, Any]) -> str:
    """Deterministic JSON serialization for event hash chains (Section 7.4)."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _format_ts(created_at: datetime | str) -> str:
    if isinstance(created_at, str):
        return created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return created_at.astimezone(timezone.utc).isoformat()


def compute_event_hash(
    prev_hash: str | None,
    journey_id: Any,
    seq: int,
    event_type: str,
    payload: dict[str, Any],
    created_at: datetime | str,
) -> str:
    """Compute SHA-256 hash link: sha256(prev_hash || journey_id || seq || event_type || canonical_json(payload) || created_at)."""
    material = f"{prev_hash or ''}|{journey_id}|{seq}|{event_type}|{canonical_json(payload)}|{_format_ts(created_at)}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _get_field(ev: Any, key: str) -> Any:
    if isinstance(ev, dict):
        return ev.get(key)
    return getattr(ev, key)


def verify_chain(events: Sequence[Any]) -> int | None:
    """Walk ordered events for a journey and return the 0-based index of the first mismatch, or None if intact (UT-07)."""
    expected_prev: str | None = None
    for idx, ev in enumerate(events):
        prev_hash = _get_field(ev, "prev_hash")
        if prev_hash != expected_prev:
            return idx
        expected_hash = compute_event_hash(
            prev_hash=prev_hash,
            journey_id=_get_field(ev, "journey_id"),
            seq=_get_field(ev, "seq"),
            event_type=_get_field(ev, "event_type"),
            payload=_get_field(ev, "payload") or {},
            created_at=_get_field(ev, "created_at"),
        )
        if _get_field(ev, "event_hash") != expected_hash:
            return idx
        expected_prev = expected_hash
    return None
