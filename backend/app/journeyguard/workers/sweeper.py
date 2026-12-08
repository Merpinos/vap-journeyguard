from app.journeyguard.deps.auth import WORKER_ACTOR


async def reconcile_sweeper(ctx: dict) -> dict[str, int]:
    """Rebuild queue from PostgreSQL if Redis was wiped and repair stuck SUBMITTING requests (Section 5.4, 7.3)."""
    booking_svc = ctx["booking_service"]
    recovery_svc = ctx["recovery_service"]
    uow_factory = ctx["uow_factory"]

    repaired_requests = await booking_svc.sweep_stuck_requests(older_than_s=5)

    due_ran = 0
    stale_marked = 0
    stale_sessions_interrupted = 0

    async with uow_factory() as uow:
        due = await uow.tasks.due_tasks(limit=50)
        due_ids = [t.task_id for t in due]
        stale = await uow.tasks.stale_waiting_tasks(max_age_s=3600)
        for t in stale:
            await uow.tasks.mark_needs_human(t, t.attempts, "STALE_DEPENDENCY_TTL")
            j = await uow.journeys.lock(t.journey_id)
            if j is not None:
                j.needs_human = True
            stale_marked += 1
        stale_sessions = await uow.sessions.stale_open_sessions(stale_seconds=45)
        stale_sess_pairs = [(s.journey_id, s.session_id) for s in stale_sessions]

    for tid in due_ids:
        await booking_svc.run_task(tid)
        due_ran += 1

    for jid, sid in stale_sess_pairs:
        res = await recovery_svc.on_disconnect(jid, session_id=sid, end_reason="DROPPED", actor=WORKER_ACTOR)
        if res.get("interrupted"):
            stale_sessions_interrupted += 1

    return {
        "repaired_requests": repaired_requests,
        "due_ran": due_ran,
        "stale_marked": stale_marked,
        "stale_sessions_interrupted": stale_sessions_interrupted,
    }
