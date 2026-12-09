import asyncio
from datetime import datetime, timezone
import json
import logging
import time
from typing import Any
from uuid import UUID
import weakref

import redis.asyncio as aioredis

logger = logging.getLogger(__name__)

# One Arq pool per event loop, shared by every EventBusAndQueue built by get_queue(). Without a pool,
# enqueue() was a silent no-op and retries waited for the 15 s sweeper instead of running on time.
_ARQ_POOLS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Any]" = weakref.WeakKeyDictionary()
_ARQ_RETRY_AFTER: dict[str, float] = {}
_ARQ_BACKOFF_S = 30.0


async def _shared_arq_pool(redis_url: str) -> Any:
    loop = asyncio.get_running_loop()
    pool = _ARQ_POOLS.get(loop)
    if pool is not None:
        return pool
    if time.monotonic() < _ARQ_RETRY_AFTER.get(redis_url, 0.0):
        return None
    try:
        from arq import create_pool
        from arq.connections import RedisSettings

        rs = RedisSettings.from_dsn(redis_url)
        rs.conn_retries = 0
        rs.conn_timeout = 1
        pool = await create_pool(rs)
    except Exception as exc:  # Redis down: the sweeper still picks the task up from Postgres
        _ARQ_RETRY_AFTER[redis_url] = time.monotonic() + _ARQ_BACKOFF_S
        logger.warning("Arq pool unavailable (%s); relying on the sweeper", exc)
        return None
    _ARQ_POOLS[loop] = pool
    return pool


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

    async def enqueue(self, function_name: str, *args: Any, **kwargs: Any) -> bool:
        """Schedule a worker job. Best effort: Postgres holds the task, so a lost job is only a delay."""
        pool = self._arq_pool
        if pool is None and self.redis_url:
            pool = await _shared_arq_pool(self.redis_url)
        if pool is None:
            return False
        try:
            await pool.enqueue_job(function_name, *args, **kwargs)
            return True
        except Exception as exc:
            logger.warning("Could not enqueue %s: %s", function_name, exc)
            return False

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
