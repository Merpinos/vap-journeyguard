from uuid import UUID


async def escalation_timeout(ctx: dict, escalation_id: str) -> str | None:
    return await ctx["escalation_service"].handle_timeout(UUID(escalation_id))


async def check_overdue_escalations(ctx: dict) -> int:
    uow_factory = ctx["uow_factory"]
    esc_svc = ctx["escalation_service"]
    async with uow_factory() as uow:
        overdue = await uow.escalations.overdue_unacknowledged()
        ids = [e.escalation_id for e in overdue]
    for eid in ids:
        await esc_svc.handle_timeout(eid)
    return len(ids)
