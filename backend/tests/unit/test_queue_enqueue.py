import pytest

from app.journeyguard.services import queue as queue_mod
from app.journeyguard.services.queue import EventBusAndQueue


class _FakePool:
    def __init__(self) -> None:
        self.jobs: list[tuple] = []

    async def enqueue_job(self, name, *args, **kwargs):
        self.jobs.append((name, args, kwargs))


@pytest.mark.asyncio
async def test_enqueue_uses_explicit_pool():
    pool = _FakePool()
    q = EventBusAndQueue(redis_url=None, arq_pool=pool)
    assert await q.enqueue("retry_task", "abc", _defer_by=2) is True
    assert pool.jobs == [("retry_task", ("abc",), {"_defer_by": 2})]


@pytest.mark.asyncio
async def test_enqueue_without_redis_is_a_noop():
    assert await EventBusAndQueue(redis_url=None).enqueue("retry_task", "abc") is False


@pytest.mark.asyncio
async def test_enqueue_backs_off_when_redis_is_down(monkeypatch):
    url = "redis://127.0.0.1:1/0"  # nothing listens on port 1
    queue_mod._ARQ_RETRY_AFTER.pop(url, None)
    q = EventBusAndQueue(redis_url=url)
    assert await q.enqueue("retry_task", "abc") is False
    assert queue_mod._ARQ_RETRY_AFTER.get(url, 0) > 0

    called = False

    async def _boom(*_a, **_k):
        nonlocal called
        called = True
        raise AssertionError("should not reconnect during backoff")

    monkeypatch.setattr("arq.create_pool", _boom)
    assert await q.enqueue("retry_task", "abc") is False
    assert called is False
    queue_mod._ARQ_RETRY_AFTER.pop(url, None)


@pytest.mark.asyncio
async def test_shared_pool_reused_per_loop(monkeypatch):
    url = "redis://shared-test:6379/0"
    created: list[_FakePool] = []

    async def _fake_create_pool(_settings):
        p = _FakePool()
        created.append(p)
        return p

    monkeypatch.setattr("arq.create_pool", _fake_create_pool)
    a, b = EventBusAndQueue(redis_url=url), EventBusAndQueue(redis_url=url)
    assert await a.enqueue("retry_task", "1") and await b.enqueue("retry_task", "2")
    assert len(created) == 1 and len(created[0].jobs) == 2
    queue_mod._ARQ_POOLS.clear()
