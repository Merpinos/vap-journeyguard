from typing import Any
from uuid import UUID

from app.journeyguard.deps.auth import Actor, SYSTEM_ACTOR, assert_journey_access
from app.journeyguard.gateways.hospital_gateway import HospitalGateway
from app.journeyguard.schemas.errors import ConflictError, JourneyBlocked, NotFound
from app.journeyguard.services.journey_mover import JourneyMover
from app.journeyguard.services.queue import EventBusAndQueue
from app.journeyguard.workflow.guards import TransitionContext


class ReportService:
    """Report-aware follow-up coordination (Rules D1, D3, D4, Section 12.3)."""

    def __init__(
        self,
        uow_factory: Any,
        gateway: HospitalGateway,
        queue: EventBusAndQueue,
        mover: JourneyMover,
    ) -> None:
        self.uow = uow_factory
        self.gateway = gateway
        self.queue = queue
        self.mover = mover

    async def mark_visit_completed(
        self,
        journey_id: UUID,
        *,
        report_id: str | None = None,
        test_name: str = "CBC",
        actor: Actor = SYSTEM_ACTOR,
    ) -> dict[str, Any]:
        async with self.uow() as uow:
            j = await uow.journeys.lock(journey_id)
            if j is None:
                raise NotFound("Journey not found")
            # Rule D3: VISIT_COMPLETED requires a verified appointment
            req = await uow.requests.latest_confirmed_for_journey(j.journey_id)
            if req is None:
                raise ConflictError("Cannot mark visit completed without a verified appointment")
            if j.state == "APPOINTMENT_CONFIRMED":
                await self.mover.move(
                    uow,
                    j,
                    "VISIT_COMPLETED",
                    actor,
                    event="VISIT_COMPLETED",
                    source="HOSPITAL_API",
                    verified_lifecycle=True,
                )
            if report_id:
                await uow.reports.upsert_status(j.journey_id, report_id, "PENDING", test_name=test_name)
                if j.state == "VISIT_COMPLETED":
                    await self.mover.move(
                        uow,
                        j,
                        "REPORT_PENDING",
                        actor,
                        event="REPORT_PENDING",
                        source="HOSPITAL_API",
                        verified_lifecycle=True,
                    )
            return {"journey_id": str(j.journey_id), "state": j.state}

    async def get_reports(self, journey_id: UUID, actor: Actor) -> dict[str, Any]:
        async with self.uow() as uow:
            j = await uow.journeys.get(journey_id)
            if j is None:
                raise NotFound("Journey not found")
            assert_journey_access(actor, j, required_scope="REPORT_STATUS")
            waiting = [l.hospital_report_id for l in await uow.reports.list_for_journey(j.journey_id) if l.last_known_status != "READY"]

        # D1: a caller asking "is my report ready?" gets the lab's answer now, not the last value we saw.
        # A newly ready report runs the same path as the lab webhook (state moves, follow-up offer, notice).
        for report_id in waiting:
            if await self.gateway.get_report_status(report_id) == "READY":
                await self.on_report_ready(report_id)

        async with self.uow() as uow:
            j = await uow.journeys.get(journey_id)
            assert j is not None
            links = await uow.reports.list_for_journey(j.journey_id)
            ready = any(l.last_known_status == "READY" for l in links)
            tpl = "T-REPORT-READY" if ready else "T-REPORT-STATUS-PENDING"
            test_name = links[0].test_name if links and links[0].test_name else "lab"
            return {
                "reports": [
                    {
                        "report_id": l.hospital_report_id,
                        "test_name": l.test_name,
                        "status": l.last_known_status,
                        "ready_at": l.ready_at.isoformat() if l.ready_at else None,
                    }
                    for l in links
                ],
                "voice": {"template_id": tpl, "facts": {"test": test_name}},
            }

    async def request_follow_up(
        self,
        journey_id: UUID,
        *,
        report_id: str,
        doctor_id: str,
        test_name: str = "CBC",
        actor: Actor = SYSTEM_ACTOR,
    ) -> tuple[dict[str, Any], int]:
        async with self.uow() as uow_check:
            j = await uow_check.journeys.get(journey_id)
            if j is None:
                raise NotFound("Journey not found")
            assert_journey_access(actor, j, required_scope="BOOKING")
            if j.state in ("ESCALATED", "HUMAN_REVIEW_REQUIRED", "CANCELLED"):
                raise JourneyBlocked(f"Journey blocked in state {j.state}")

        # Always check lab API fresh outside DB transaction
        lab_status = await self.gateway.get_report_status(report_id)

        async with self.uow() as uow:
            j = await uow.journeys.lock(journey_id)
            assert j is not None
            if j.state in ("ESCALATED", "HUMAN_REVIEW_REQUIRED", "CANCELLED"):
                raise JourneyBlocked(f"Journey blocked in state {j.state}")

            effective_status = lab_status if lab_status in ("ORDERED", "PENDING", "READY") else "PENDING"
            link = await uow.reports.upsert_status(j.journey_id, report_id, effective_status, test_name=test_name)

            if effective_status == "READY":
                if j.state == "VISIT_COMPLETED":
                    await self.mover.move(uow, j, "REPORT_PENDING", actor, event="REPORT_PENDING", verified_lifecycle=True)
                if j.state == "REPORT_PENDING":
                    await self.mover.move(
                        uow,
                        j,
                        "REPORT_READY",
                        actor,
                        event="REPORT_READY",
                        ctx=TransitionContext(actor_role=actor.role, lab_status_checked_now="READY"),
                        verified_lifecycle=True,
                    )
                if j.state == "REPORT_READY":
                    await self.mover.move(uow, j, "FOLLOW_UP_PENDING", actor, event="FOLLOWUP_OFFERED", verified_lifecycle=True)
                return {
                    "status": "OFFER_ISSUED",
                    "journey_state": j.state,
                    "report_id": report_id,
                    "doctor_id": doctor_id,
                    "voice": {"template_id": "T-REPORT-READY", "facts": {"test": link.test_name or test_name, "doctor": doctor_id}},
                }, 201

            # Report not ready -> park dependency task
            if j.state == "VISIT_COMPLETED":
                await self.mover.move(uow, j, "REPORT_PENDING", actor, event="REPORT_PENDING", verified_lifecycle=True)
            task = await uow.tasks.create_unique(
                j,
                "FOLLOW_UP_AFTER_REPORT",
                dedupe=f"FOLLOWUP:{j.journey_code}:{report_id}",
                status="WAITING_DEPENDENCY",
                depends_on_type="LAB_REPORT",
                depends_on_ref=report_id,
                payload={"doctor_id": doctor_id, "report_id": report_id},
            )
            await uow.recovery.log(
                j,
                "REPORT_DELAY",
                detected_by="GATEWAY",
                action="WAITING_FOR_REPORT",
                outcome="IN_PROGRESS",
                details={"report_id": report_id},
            )
            return {
                "status": "WAITING_DEPENDENCY",
                "task_id": str(task.task_id),
                "journey_state": j.state,
                "report_id": report_id,
                "voice": {"template_id": "T-REPORT-PENDING", "facts": {"test": link.test_name or test_name}},
            }, 202

    async def on_report_ready(self, report_id: str, event_id: str | None = None) -> int:
        """Triggered by signed webhook or watcher poll; always re-queries lab API (D1, RP-02..RP-05)."""
        status = await self.gateway.get_report_status(report_id)
        if status != "READY":
            return 0

        processed = 0
        async with self.uow() as uow:
            if event_id and not await uow.events.claim_external_event(event_id, source="HOSPITAL_WEBHOOK"):
                return 0

            seen_journeys: set[UUID] = set()
            tasks = await uow.tasks.waiting_on("LAB_REPORT", report_id)
            for task in tasks:
                seen_journeys.add(task.journey_id)
                j = await uow.journeys.lock(task.journey_id)
                assert j is not None
                await uow.reports.mark_ready(j.journey_id, report_id)
                if j.state in ("ESCALATED", "HUMAN_REVIEW_REQUIRED", "INTERRUPTED"):
                    await uow.events.append(
                        j,
                        "REPORT_READY_DEFERRED",
                        actor=SYSTEM_ACTOR,
                        source="LAB_API",
                        payload={"report_id": report_id, "state": j.state},
                    )
                    processed += 1
                    continue

                if j.state == "VISIT_COMPLETED":
                    await self.mover.move(uow, j, "REPORT_PENDING", SYSTEM_ACTOR, event="REPORT_PENDING", verified_lifecycle=True)
                if j.state == "REPORT_PENDING":
                    await self.mover.move(
                        uow,
                        j,
                        "REPORT_READY",
                        SYSTEM_ACTOR,
                        event="REPORT_READY",
                        source="LAB_API",
                        ctx=TransitionContext(actor_role="system", lab_status_checked_now="READY"),
                        verified_lifecycle=True,
                    )
                await uow.tasks.mark_ready(task)
                await uow.tasks.create_unique(
                    j,
                    "NOTIFY_PATIENT",
                    dedupe=f"NOTIFY:{j.journey_code}:{report_id}",
                    payload={"template_id": "T-REPORT-READY", "report_id": report_id},
                )
                if j.state == "REPORT_READY":
                    await self.mover.move(
                        uow,
                        j,
                        "FOLLOW_UP_PENDING",
                        SYSTEM_ACTOR,
                        event="FOLLOWUP_OFFERED",
                        source="ENGINE",
                        verified_lifecycle=True,
                    )
                await uow.tasks.mark_done(task)
                for rlog in await uow.recovery.list_logs(journey_id=j.journey_id, failure_type="REPORT_DELAY", outcome="IN_PROGRESS"):
                    await uow.recovery.close(rlog, outcome="RECOVERED", action="REPORT_READY_FOLLOWUP_OFFERED")
                processed += 1

            # Also check any linked journeys whose tasks were suspended (e.g., ESCALATED) or have no follow-up task yet
            for link in await uow.reports.list_by_report_id(report_id):
                if link.journey_id in seen_journeys:
                    continue
                j = await uow.journeys.lock(link.journey_id)
                if j is None:
                    continue
                await uow.reports.mark_ready(j.journey_id, report_id)
                if j.state in ("ESCALATED", "HUMAN_REVIEW_REQUIRED", "INTERRUPTED"):
                    await uow.events.append(
                        j,
                        "REPORT_READY_DEFERRED",
                        actor=SYSTEM_ACTOR,
                        source="LAB_API",
                        payload={"report_id": report_id, "state": j.state},
                    )
                    processed += 1
                elif j.state == "REPORT_PENDING":
                    await self.mover.move(
                        uow,
                        j,
                        "REPORT_READY",
                        SYSTEM_ACTOR,
                        event="REPORT_READY",
                        source="LAB_API",
                        ctx=TransitionContext(actor_role="system", lab_status_checked_now="READY"),
                        verified_lifecycle=True,
                    )
                    processed += 1
        return processed
