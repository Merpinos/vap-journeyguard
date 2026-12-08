from datetime import datetime, timezone
import json
from typing import Any
from uuid import UUID

import redis.asyncio as aioredis


class EventBusAndQueue:
    """Redis pub/sub publisher + Arq job enqueuer (Redis holds nothing durable)."""

    def __init__(self, redis_url: str | None = None, arq_pool: Any = None) -> None:
        self.redis_url = redis_url
        self._redis: aioredis.Redis | None = None
        self._arq_pool = arq_pool

    async def _get_redis(self) -> aioredis.Redis | None:
        if self.redis_url is None:
            return None
        if self._redis is None:
            self._redis = aioredis.from_url(self.redis_url, decode_responses=True)
        return self._redis

    async def publish_envelope(
        self,
        *,
        journey_id: UUID,
        journey_code: str,
        seq: int,
        event_type: str,
        state: str,
        ts: datetime | None = None,
    ) -> None:
        envelope = {
            "v": 1,
            "type": "journey.event",
            "journey_id": str(journey_id),
            "journey_code": journey_code,
            "seq": seq,
            "event_type": event_type,
            "state": state,
            "ts": (ts or datetime.now(timezone.utc)).isoformat(),
        }
        payload = json.dumps(envelope)
        r = await self._get_redis()
        if r is None:
            return
        try:
            await r.publish("jg:staff", payload)
            await r.publish(f"jg:journey:{journey_id}", payload)
        except Exception:
            # Redis is a non-durable convenience layer; REST endpoints are authoritative
            pass

    async def publish_staff(self, message: str) -> None:
        """Push an already-serialised event to the staff dashboard stream."""
        r = await self._get_redis()
        if r is None:
            return
        try:
            await r.publish("jg:staff", message)
        except Exception:
            pass

    async def publish_journey_event(self, journey_id: UUID) -> None:
        r = await self._get_redis()
        if r is None:
            return
        try:
            msg = json.dumps({"v": 1, "type": "journey.updated", "journey_id": str(journey_id)})
            await r.publish("jg:staff", msg)
            await r.publish(f"jg:journey:{journey_id}", msg)
        except Exception:
            pass

    async def alert_staff(self, escalation: Any) -> None:
        r = await self._get_redis()
        if r is None:
            return
        try:
            msg = json.dumps({
                "v": 1,
                "type": "escalation.alert",
                "escalation_id": str(escalation.escalation_id),
                "journey_id": str(escalation.journey_id),
                "urgency": escalation.urgency,
                "status": escalation.status,
                "ts": datetime.now(timezone.utc).isoformat(),
            })
            await r.publish("jg:staff", msg)
            await r.publish(f"jg:journey:{escalation.journey_id}", msg)
        except Exception:
            pass

    async def enqueue(self, function_name: str, *args: Any, **kwargs: Any) -> None:
        if self._arq_pool is None:
            return
        try:
            await self._arq_pool.enqueue_job(function_name, *args, **kwargs)
        except Exception:
            pass

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
