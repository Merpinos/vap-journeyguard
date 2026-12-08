from sqlalchemy import select

from app.journeyguard.models import PendingTask


async def watch_pending_reports(ctx: dict) -> int:
    """Fallback poll for LAB_REPORT dependencies in case a webhook is missed (Section 12.3)."""
    uow_factory = ctx["uow_factory"]
    report_svc = ctx["report_service"]

    async with uow_factory() as uow:
        refs = (
            await uow.session.execute(
                select(PendingTask.depends_on_ref)
                .where(
                    PendingTask.depends_on_type == "LAB_REPORT",
                    PendingTask.status == "WAITING_DEPENDENCY",
                    PendingTask.depends_on_ref.is_not(None),
                )
                .distinct()
            )
        ).scalars().all()

    total = 0
    for report_id in refs:
        if report_id:
            total += await report_svc.on_report_ready(report_id, event_id=None)
    return total
