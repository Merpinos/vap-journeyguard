import asyncio
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import asyncpg
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import Actor, SYSTEM_ACTOR
from app.journeyguard.models import (
    AppointmentRequest,
    EscalationEvent,
    JourneyEvent,
    MockAppointment,
    MockFaultConfig,
    MockLabReport,
    MockRequestLog,
    MockSlot,
    PatientJourney,
    PendingTask,
    RecoveryLog,
    SimulationRun,
)
from app.journeyguard.schemas.errors import ConflictError, Forbidden, NotFound, ValidationErrorJG
from app.journeyguard.services.booking_service import BookCommand, BookingService
from app.journeyguard.services.escalation_service import EscalationService
from app.journeyguard.services.recovery_service import RecoveryService
from app.journeyguard.services.report_service import ReportService
from app.journeyguard.simulation.assertions import evaluate_assertions
from app.journeyguard.simulation.faults import apply_fault, clear_fault
from app.journeyguard.simulation.lab_records import lab_slot_start
from app.journeyguard.simulation.scenarios import SCENARIOS, SCENARIO_MAP


class SimEscalationSignal:
    def __init__(self, concern_summary: str, urgency: str = "URGENT", unfinished_request: dict | None = None) -> None:
        self.risk_source = "SIMULATOR"
        self.urgency = urgency
        self.concern_summary = concern_summary
        self.unfinished_request = unfinished_request
        self.session_id = None


class SimulationService:
    """Least-privilege Failure Simulation Lab service (Section 9 & Section 19 jg_sim role)."""

    def __init__(
        self,
        uow_factory: Any,
        booking_svc: BookingService,
        recovery_svc: RecoveryService,
        escalation_svc: EscalationService,
        report_svc: ReportService,
        sim_database_url: str | None = None,
    ) -> None:
        self.uow = uow_factory
        self.bookings = booking_svc
        self.recovery = recovery_svc
        self.escalations = escalation_svc
        self.reports = report_svc
        self.sim_engine: AsyncEngine = create_async_engine(
            sim_database_url or settings.SIM_DATABASE_URL,
            poolclass=NullPool,
        )
        self.sim_session_factory = async_sessionmaker(self.sim_engine, expire_on_commit=False)

    async def dispose(self) -> None:
        await self.sim_engine.dispose()

    @staticmethod
    def _ensure_enabled() -> None:
        if not settings.JG_SIMULATION_ENABLED:
            raise Forbidden("Simulation lab is disabled outside demo mode", code="SIMULATION_DISABLED")

    def list_scenarios(self) -> list[dict[str, Any]]:
        self._ensure_enabled()
        return SCENARIOS

    async def create_run(self, scenario_code: str, journey_id: UUID, channel: str, actor: Actor) -> dict[str, Any]:
        self._ensure_enabled()
        async with self.sim_session_factory() as sim:
            j = (
                await sim.execute(select(PatientJourney).where(PatientJourney.journey_id == journey_id))
            ).scalar_one_or_none()
            if j is None:
                raise NotFound("Journey not found")
            if not j.is_synthetic:
                raise ValidationErrorJG("Simulations may only target synthetic journeys", code="NOT_SYNTHETIC")

            run = SimulationRun(
                scenario_code=scenario_code,
                journey_id=j.journey_id,
                status="RUNNING",
                faults_active=[],
                assertions=[],
                started_by=actor.sub,
                is_synthetic=True,
            )
            sim.add(run)
            await sim.commit()
            await sim.refresh(run)
            return await self.get_run(run.run_id)

    async def get_run(self, run_id: UUID) -> dict[str, Any]:
        self._ensure_enabled()
        async with self.sim_session_factory() as sim:
            run = (
                await sim.execute(select(SimulationRun).where(SimulationRun.run_id == run_id))
            ).scalar_one_or_none()
            if run is None:
                raise NotFound("Simulation run not found")
            assertions, verdict = await evaluate_assertions(sim, run.scenario_code, run.journey_id)
            run.assertions = assertions
            run.outcome = verdict
            if assertions and all(a["passed"] for a in assertions) and run.status == "RUNNING":
                run.status = "COMPLETED"
                run.finished_at = datetime.now(timezone.utc)
            await sim.commit()
            return {
                "run_id": str(run.run_id),
                "scenario_code": run.scenario_code,
                "journey_id": str(run.journey_id),
                "status": run.status,
                "faults_active": run.faults_active,
                "assertions": assertions,
                "outcome": verdict,
                "started_by": run.started_by,
                "started_at": run.started_at.isoformat(),
                "finished_at": run.finished_at.isoformat() if run.finished_at else None,
                "is_synthetic": run.is_synthetic,
            }

    async def inject_fault(self, run_id: UUID, fault_type: str, params: dict[str, Any], actor: Actor) -> dict[str, Any]:
        self._ensure_enabled()
        async with self.sim_session_factory() as sim:
            run = (
                await sim.execute(select(SimulationRun).where(SimulationRun.run_id == run_id).with_for_update())
            ).scalar_one_or_none()
            if run is None:
                raise NotFound("Simulation run not found")
            if not run.is_synthetic:
                raise ValidationErrorJG("Simulations may only target synthetic journeys", code="NOT_SYNTHETIC")

            active = list(run.faults_active or [])
            if any(f.get("fault_type") == fault_type and f.get("active", True) for f in active):
                raise ConflictError(f"Fault {fault_type} is already active", code="FAULT_ALREADY_ACTIVE")

            applied = await apply_fault(sim, fault_type, run.run_id, params)
            fault_id = f"flt_{uuid4().hex[:6]}"
            fault_entry = {
                "fault_id": fault_id,
                "fault_type": fault_type,
                "params": params,
                "active": True,
                "applied": applied,
            }
            active.append(fault_entry)
            run.faults_active = active
            await sim.commit()

        async with self.uow() as uow:
            j = await uow.journeys.lock(run.journey_id)
            if j is not None:
                await uow.events.append(
                    j,
                    "FAULT_INJECTED",
                    actor=actor,
                    source="SIMULATOR",
                    payload={"fault_type": fault_type, **applied},
                    simulation_run_id=run.run_id,
                )

        return {
            "fault_id": fault_id,
            "fault_type": fault_type,
            "active": True,
            "applied_to": "mock_hospital.fault_config(appointments)" if fault_type != "LAB_REPORT_DELAY" else "mock_hospital.lab_reports",
            "run_status": run.status,
        }

    async def remove_fault(self, run_id: UUID, fault_id: str, actor: Actor) -> None:
        self._ensure_enabled()
        async with self.sim_session_factory() as sim:
            run = (
                await sim.execute(select(SimulationRun).where(SimulationRun.run_id == run_id).with_for_update())
            ).scalar_one_or_none()
            if run is None:
                raise NotFound("Simulation run not found")
            active = list(run.faults_active or [])
            target = next((f for f in active if f.get("fault_id") == fault_id), None)
            if target is None:
                raise NotFound("Fault not found")
            await clear_fault(sim, target["fault_type"], target.get("params"))
            run.faults_active = [f for f in active if f.get("fault_id") != fault_id]
            await sim.commit()

    async def run_action(self, run_id: UUID, name: str, payload: dict[str, Any], actor: Actor) -> dict[str, Any]:
        self._ensure_enabled()
        async with self.sim_session_factory() as sim:
            run = (
                await sim.execute(select(SimulationRun).where(SimulationRun.run_id == run_id))
            ).scalar_one_or_none()
            if run is None:
                raise NotFound("Simulation run not found")
            j = (
                await sim.execute(select(PatientJourney).where(PatientJourney.journey_id == run.journey_id))
            ).scalar_one()
            if not j.is_synthetic:
                raise ValidationErrorJG("Simulations may only target synthetic journeys", code="NOT_SYNTHETIC")
            jid = j.journey_id
            pat_id = j.patient_id
            scenario_meta = SCENARIO_MAP[run.scenario_code]

        slot_id = str(payload.get("slot_id", scenario_meta["default_slot_id"]))
        doctor_id = str(payload.get("doctor_id", scenario_meta["default_doctor_id"]))
        report_id = str(payload.get("report_id", scenario_meta["default_report_id"]))
        patient_actor = Actor(sub=pat_id, role="patient", patient_id=pat_id, identity_verified=True)

        if name == "book":
            kind = str(payload.get("kind", "INITIAL"))
            res = await self.bookings.request_booking(
                jid,
                patient_actor,
                BookCommand(doctor_id=doctor_id, slot_id=slot_id, kind=kind, report_id=report_id),
            )
            return {"action": name, "result": res.to_response()}

        if name == "drop-call":
            drop_point = str(payload.get("drop_point", "after_submit"))
            if drop_point == "before_submit":
                async with self.uow() as uow:
                    j_lock = await uow.journeys.lock(jid)
                    assert j_lock is not None
                    await uow.checkpoints.save(j_lock, kind="INTENT", data={"doctor_id": doctor_id, "slot_id": slot_id})
                    await uow.requests.insert_if_absent(
                        journey_id=jid,
                        patient_id=pat_id,
                        kind="INITIAL",
                        doctor_id=doctor_id,
                        slot_id=slot_id,
                        slot_start=datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc),
                        idempotency_key=f"before-submit-{jid}",
                        status="RECEIVED",
                    )
            else:
                # After-submit drop: ensure RESPONSE_LOST was exercised if no open request exists yet
                async with self.uow() as uow:
                    open_reqs = await uow.requests.open_for_journey(jid)
                if not open_reqs:
                    async with self.sim_session_factory() as sim:
                        await apply_fault(sim, "HOSPITAL_RESPONSE_LOST", run_id, {"delay_ms": 600})
                        await sim.commit()
                    await self.bookings.request_booking(
                        jid,
                        patient_actor,
                        BookCommand(doctor_id=doctor_id, slot_id=slot_id, kind="INITIAL"),
                    )
                    async with self.sim_session_factory() as sim:
                        await clear_fault(sim, "HOSPITAL_RESPONSE_LOST")
                        await sim.commit()

            disc = await self.recovery.on_disconnect(jid, end_reason="SIMULATED_DROP", actor=actor)
            return {"action": name, "result": disc}

        if name == "reconnect":
            rec = await self.recovery.recover(jid, patient_actor)
            ack = await self.recovery.ack_recovery(jid, patient_actor, target_state=rec.target_state)
            return {"action": name, "recovery": rec.to_response(), "ack": ack}

        if name == "duplicate":
            concurrent = bool(payload.get("concurrent", False))
            cmd = BookCommand(doctor_id=doctor_id, slot_id=slot_id, kind="INITIAL")
            if concurrent:
                r1, r2 = await asyncio.gather(
                    self.bookings.request_booking(jid, patient_actor, cmd),
                    self.bookings.request_booking(jid, patient_actor, cmd),
                )
                return {"action": name, "results": [r1.to_response(), r2.to_response()]}
            res = await self.bookings.request_booking(jid, patient_actor, cmd)
            return {"action": name, "result": res.to_response()}

        if name == "restore-service":
            async with self.sim_session_factory() as sim:
                await clear_fault(sim, "HOSPITAL_UNAVAILABLE")
                await clear_fault(sim, "HOSPITAL_RESPONSE_LOST")
                await sim.commit()
            async with self.uow() as uow:
                tasks = await uow.tasks.list_for_journey(jid)
                retry_ids = [t.task_id for t in tasks if t.status in ("PENDING", "RETRY_SCHEDULED")]
            for tid in retry_ids:
                await self.bookings.run_task(tid)
            return {"action": name, "retried_tasks": len(retry_ids)}

        if name == "retry":
            async with self.uow() as uow:
                tasks = await uow.tasks.list_for_journey(jid)
                retry_ids = [t.task_id for t in tasks if t.status in ("PENDING", "RETRY_SCHEDULED")]
            for tid in retry_ids:
                await self.bookings.run_task(tid)
            return {"action": name, "retried_tasks": len(retry_ids)}

        if name == "mark-visit-completed":
            res = await self.reports.mark_visit_completed(jid, report_id=report_id, actor=actor)
            return {"action": name, "result": res}

        if name == "request-followup":
            data, code = await self.reports.request_follow_up(
                jid,
                report_id=report_id,
                doctor_id=doctor_id,
                actor=patient_actor,
            )
            return {"action": name, "status_code": code, "result": data}

        if name == "release-report":
            async with self.sim_session_factory() as sim:
                await clear_fault(sim, "LAB_REPORT_DELAY", {"report_id": report_id})
                await sim.commit()
            processed = await self.reports.on_report_ready(report_id, event_id=f"sim-rel-{uuid4().hex[:8]}")
            return {"action": name, "processed": processed}

        if name == "emergency":
            summary = str(payload.get("concern_summary", "I have chest pain and my left arm feels heavy"))
            urgency = str(payload.get("urgency", "URGENT"))
            data, _ = await self.escalations.raise_escalation(
                jid,
                SimEscalationSignal(concern_summary=summary, urgency=urgency, unfinished_request={"slot_id": slot_id}),
                actor,
            )
            return {"action": name, "result": data}

        raise ValidationErrorJG(f"Unknown simulation action: {name}")

    async def reset_run(self, run_id: UUID, actor: Actor) -> dict[str, Any]:
        self._ensure_enabled()
        async with self.sim_session_factory() as sim:
            run = (
                await sim.execute(select(SimulationRun).where(SimulationRun.run_id == run_id).with_for_update())
            ).scalar_one_or_none()
            if run is None:
                raise NotFound("Simulation run not found")
            j_old = (
                await sim.execute(select(PatientJourney).where(PatientJourney.journey_id == run.journey_id))
            ).scalar_one()
            pat_id = j_old.patient_id
            old_jid = j_old.journey_id
            scenario_code = run.scenario_code

            # Reset mock_hospital rows for this synthetic patient (NEVER deletes journey_events)
            appts = (
                await sim.execute(select(MockAppointment).where(MockAppointment.patient_id == pat_id))
            ).scalars().all()
            slot_ids = [a.slot_id for a in appts]
            if slot_ids:
                await sim.execute(update(MockSlot).where(MockSlot.slot_id.in_(slot_ids)).values(status="OPEN"))
            await sim.execute(delete(MockAppointment).where(MockAppointment.patient_id == pat_id))
            await sim.execute(
                update(MockLabReport)
                .where(MockLabReport.patient_id == pat_id)
                .values(status="PENDING", ready_at=None)
            )
            await sim.execute(update(MockFaultConfig).values(mode="NONE", delay_ms=0, run_id=None))
            await sim.execute(delete(MockRequestLog))

            run.status = "RESET"
            run.finished_at = datetime.now(timezone.utc)
            run.faults_active = []
            await sim.commit()

        # Close old journey and open a fresh synthetic journey via jg_app (audit rows preserved!)
        async with self.uow() as uow:
            old_j = await uow.journeys.lock(old_jid)
            if old_j is not None and old_j.closed_at is None:
                old_j.state = "CANCELLED"
                old_j.closed_at = datetime.now(timezone.utc)
                await uow.events.append(old_j, "SIMULATION_RESET_CLOSED", actor=actor, source="SIMULATOR")
            new_j, _ = await uow.journeys.create_or_get_open(
                patient_id=pat_id,
                language="en",
                is_synthetic=True,
                initial_state="REGISTERED",
            )
            await uow.events.append(new_j, "JOURNEY_CREATED", actor=actor, source="SIMULATOR", to_state="REGISTERED")
            new_jid = new_j.journey_id
            new_code = new_j.journey_code

        return {
            "reset": True,
            "old_journey_id": str(old_jid),
            "new_journey_id": str(new_jid),
            "new_journey_code": new_code,
            "scenario_code": scenario_code,
        }

    async def get_db_snapshot(self, run_id: UUID) -> dict[str, Any]:
        """Fixed set of read-only database views (no arbitrary SQL) for Lab inspection."""
        self._ensure_enabled()
        async with self.sim_session_factory() as sim:
            run = (
                await sim.execute(select(SimulationRun).where(SimulationRun.run_id == run_id))
            ).scalar_one_or_none()
            if run is None:
                raise NotFound("Simulation run not found")
            jid = run.journey_id
            j = (await sim.execute(select(PatientJourney).where(PatientJourney.journey_id == jid))).scalar_one()
            reqs = list((await sim.execute(select(AppointmentRequest).where(AppointmentRequest.journey_id == jid).order_by(AppointmentRequest.created_at.asc()))).scalars().all())
            keys = [r.idempotency_key for r in reqs]
            hosp_appts = list((await sim.execute(select(MockAppointment).where(MockAppointment.patient_id == j.patient_id))).scalars().all())
            hosp_logs = list((await sim.execute(select(MockRequestLog).order_by(MockRequestLog.id.desc()).limit(25))).scalars().all())
            tasks = list((await sim.execute(select(PendingTask).where(PendingTask.journey_id == jid).order_by(PendingTask.created_at.asc()))).scalars().all())
            escs = list((await sim.execute(select(EscalationEvent).where(EscalationEvent.journey_id == jid))).scalars().all())
            rlogs = list((await sim.execute(select(RecoveryLog).where(RecoveryLog.journey_id == jid).order_by(RecoveryLog.detected_at.asc()))).scalars().all())
            events = list((await sim.execute(select(JourneyEvent).where(JourneyEvent.journey_id == jid).order_by(JourneyEvent.seq.asc()))).scalars().all())

            return {
                "journey": {
                    "journey_id": str(j.journey_id),
                    "journey_code": j.journey_code,
                    "patient_id": j.patient_id,
                    "state": j.state,
                    "last_verified_state": j.last_verified_state,
                    "resume_state": j.resume_state,
                    "needs_human": j.needs_human,
                    "version": j.version,
                    "is_synthetic": j.is_synthetic,
                },
                "requests": [
                    {
                        "request_id": str(r.request_id),
                        "kind": r.kind,
                        "doctor_id": r.doctor_id,
                        "slot_id": r.slot_id,
                        "status": r.status,
                        "verified": r.verified,
                        "hospital_appointment_id": r.hospital_appointment_id,
                        "verification_source": r.verification_source,
                        "attempt_count": r.attempt_count,
                        "last_error_code": r.last_error_code,
                    }
                    for r in reqs
                ],
                "hospital": {
                    "appointments": [
                        {
                            "appointment_id": a.appointment_id,
                            "client_ref": a.client_ref[:14] + "..." if len(a.client_ref) > 14 else a.client_ref,
                            "slot_id": a.slot_id,
                            "status": a.status,
                        }
                        for a in hosp_appts
                    ],
                    "request_log": [
                        {
                            "id": l.id,
                            "service": l.service,
                            "method": l.method,
                            "http_status": l.http_status,
                            "outcome": l.outcome,
                            "matched_run": l.client_ref in keys if l.client_ref else False,
                        }
                        for l in hosp_logs
                    ],
                },
                "tasks": [
                    {
                        "task_id": str(t.task_id),
                        "task_type": t.task_type,
                        "status": t.status,
                        "depends_on_type": t.depends_on_type,
                        "depends_on_ref": t.depends_on_ref,
                        "attempts": t.attempts,
                        "last_error": t.last_error,
                    }
                    for t in tasks
                ],
                "escalations": [
                    {
                        "escalation_id": str(e.escalation_id),
                        "urgency": e.urgency,
                        "risk_source": e.risk_source,
                        "status": e.status,
                        "concern_summary": e.concern_summary,
                        "triggered_at": e.triggered_at.isoformat(),
                    }
                    for e in escs
                ],
                "recovery_logs": [
                    {
                        "recovery_id": str(rl.recovery_id),
                        "failure_type": rl.failure_type,
                        "recovery_action": rl.recovery_action,
                        "outcome": rl.outcome,
                    }
                    for rl in rlogs
                ],
                "events": [
                    {
                        "seq": e.seq,
                        "event_type": e.event_type,
                        "from_state": e.from_state,
                        "to_state": e.to_state,
                        "actor_type": e.actor_type,
                        "source": e.source,
                        "created_at": e.created_at.isoformat(),
                    }
                    for e in events
                ],
            }

    @staticmethod
    def _asyncpg_admin_dsn() -> str:
        return settings.ADMIN_DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")

    async def auto_run_scenario(self, scenario_code: str, actor: Actor) -> dict[str, Any]:
        """Provision a clean synthetic journey + fixtures, run all steps for scenario_code, and verify assertions."""
        self._ensure_enabled()
        if scenario_code not in SCENARIO_MAP:
            raise ValidationErrorJG(f"Unknown scenario code: {scenario_code}")

        tag = uuid4().hex[:6].upper()
        pat_id = f"PAT-SIM-{tag}"
        slot_id = f"SLOT-SIM-{tag}"
        report_id = f"LAB-SIM-{tag}"
        doc_id = "DOC-200"

        conn = await asyncpg.connect(self._asyncpg_admin_dsn())
        try:
            await conn.execute(
                "INSERT INTO public.patients (patient_id, full_name, phone, language) "
                "VALUES ($1, $2, '0000099999', 'en') ON CONFLICT (patient_id) DO NOTHING",
                pat_id,
                f"Sim Patient {tag}",
            )
        finally:
            await conn.close()

        # The lab slot gets its own far-future time: the hospital allows one slot per doctor per start time,
        # and a lab run must never occupy (or appear in) a real doctor's OPD day.
        for attempt in range(5):
            try:
                async with self.sim_session_factory() as sim:
                    sim.add(MockSlot(slot_id=slot_id, doctor_id=doc_id, starts_at=lab_slot_start(), status="OPEN"))
                    await sim.commit()
                break
            except IntegrityError:
                if attempt == 4:
                    raise
        async with self.sim_session_factory() as sim:
            await sim.execute(update(MockFaultConfig).values(mode="NONE", delay_ms=0, run_id=None))
            sim.add(
                MockLabReport(
                    report_id=report_id,
                    patient_id=pat_id,
                    test_name="CBC",
                    status="PENDING",
                    ready_at=None,
                )
            )
            await sim.commit()

        async with self.uow() as uow:
            j, _ = await uow.journeys.create_or_get_open(
                patient_id=pat_id,
                language="en",
                is_synthetic=True,
                initial_state="REGISTERED",
            )
            await uow.events.append(
                j, "JOURNEY_CREATED", actor=actor, source="SIMULATOR", to_state="REGISTERED"
            )
            jid = j.journey_id
            jcode = j.journey_code

        created = await self.create_run(scenario_code, jid, "SCRIPTED", actor)
        run_id = UUID(created["run_id"])

        try:
            if scenario_code == "CALL_DROP":
                await self.run_action(
                    run_id,
                    "drop-call",
                    {"drop_point": "after_submit", "doctor_id": doc_id, "slot_id": slot_id},
                    actor,
                )
                await self.run_action(run_id, "reconnect", {}, actor)
            elif scenario_code == "DUPLICATE_REQUEST":
                await self.run_action(
                    run_id, "book", {"doctor_id": doc_id, "slot_id": slot_id}, actor
                )
                await self.run_action(
                    run_id,
                    "duplicate",
                    {"doctor_id": doc_id, "slot_id": slot_id, "concurrent": False},
                    actor,
                )
            elif scenario_code == "API_FAILURE":
                await self.inject_fault(run_id, "HOSPITAL_UNAVAILABLE", {}, actor)
                await self.run_action(
                    run_id, "book", {"doctor_id": doc_id, "slot_id": slot_id}, actor
                )
                await self.run_action(run_id, "restore-service", {}, actor)
            elif scenario_code == "REPORT_DELAY":
                await self.run_action(
                    run_id, "book", {"doctor_id": doc_id, "slot_id": slot_id}, actor
                )
                await self.inject_fault(run_id, "LAB_REPORT_DELAY", {"report_id": report_id}, actor)
                await self.run_action(
                    run_id, "mark-visit-completed", {"report_id": report_id}, actor
                )
                await self.run_action(
                    run_id, "request-followup", {"report_id": report_id, "doctor_id": doc_id}, actor
                )
                await self.run_action(run_id, "release-report", {"report_id": report_id}, actor)
            elif scenario_code == "EMERGENCY":
                await self.run_action(
                    run_id,
                    "emergency",
                    {
                        "slot_id": slot_id,
                        "urgency": "EMERGENT",
                        "concern_summary": "Severe chest pain and shortness of breath during booking",
                    },
                    actor,
                )
        finally:
            async with self.sim_session_factory() as sim:
                await sim.execute(update(MockFaultConfig).values(mode="NONE", delay_ms=0, run_id=None))
                await sim.commit()

        res = await self.get_run(run_id)
        res["journey_code"] = jcode
        return res

    async def auto_run_all(self, actor: Actor) -> dict[str, Any]:
        """Sequentially execute all 5 failure scenarios on isolated synthetic journeys."""
        self._ensure_enabled()
        codes = ["CALL_DROP", "DUPLICATE_REQUEST", "API_FAILURE", "REPORT_DELAY", "EMERGENCY"]
        runs: list[dict[str, Any]] = []
        for code in codes:
            runs.append(await self.auto_run_scenario(code, actor))
        all_passed = all(
            bool(r["assertions"]) and all(a["passed"] for a in r["assertions"]) for r in runs
        )
        return {"all_passed": all_passed, "runs": runs}
