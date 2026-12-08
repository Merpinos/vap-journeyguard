from arq.connections import RedisSettings
from arq.cron import cron

from app.journeyguard.config import settings
from app.journeyguard.deps.services import (
    get_booking_service,
    get_escalation_service,
    get_queue,
    get_recovery_service,
    get_report_service,
    get_uow_factory,
)
from app.journeyguard.workers.audit_verifier import verify_audit_chains
from app.journeyguard.workers.escalation_timeout import check_overdue_escalations, escalation_timeout
from app.journeyguard.workers.report_watcher import watch_pending_reports
from app.journeyguard.workers.retry_worker import retry_task
from app.journeyguard.workers.sweeper import reconcile_sweeper


async def startup(ctx: dict) -> None:
    ctx["uow_factory"] = get_uow_factory()
    ctx["queue"] = get_queue()
    ctx["booking_service"] = get_booking_service()
    ctx["recovery_service"] = get_recovery_service()
    ctx["escalation_service"] = get_escalation_service()
    ctx["report_service"] = get_report_service()


async def shutdown(ctx: dict) -> None:
    queue = ctx.get("queue")
    if queue is not None:
        await queue.close()


class WorkerSettings:
    functions = [retry_task, escalation_timeout, reconcile_sweeper, watch_pending_reports, verify_audit_chains]
    cron_jobs = [
        cron(reconcile_sweeper, second={0, 15, 30, 45}),
        cron(watch_pending_reports, second={5, 20, 35, 50}),
        cron(check_overdue_escalations, second={10, 25, 40, 55}),
        cron(verify_audit_chains, minute={0, 15, 30, 45}),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(settings.REDIS_URL)
