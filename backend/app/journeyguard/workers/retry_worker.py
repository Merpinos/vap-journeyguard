from uuid import UUID


async def retry_task(ctx: dict, task_id: str) -> None:
    await ctx["booking_service"].run_task(UUID(task_id))
