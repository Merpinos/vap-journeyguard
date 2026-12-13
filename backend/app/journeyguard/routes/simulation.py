import asyncio
import hmac
import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import Actor, issue_token, require_roles
from app.journeyguard.deps.network import is_local_request
from app.journeyguard.deps.services import get_simulation_service
from app.journeyguard.schemas.errors import Forbidden
from app.journeyguard.schemas.simulation import ActionIn, CreateRunIn, FaultIn
from app.journeyguard.services.simulation_service import SimulationService

router = APIRouter(prefix="/api/jg/v1", tags=["simulation"])


HOSTED_CONSOLE_ROLES = frozenset({"staff", "judge", "patient"})


def _hosted_console_may_have(request: Request, role: str) -> bool:
    """A hosted console gets demo tokens only with the access code from its private link, and never an admin one."""
    code = settings.CONSOLE_ACCESS_CODE
    given = request.headers.get("x-console-access", "")
    return bool(code) and role in HOSTED_CONSOLE_ROLES and hmac.compare_digest(given.encode(), code.encode())


class DevTokenIn(BaseModel):
    role: str = "judge"
    sub: str = "demo-user"
    patient_id: str | None = "PAT-1001"
    identity_verified: bool = True


@router.post("/auth/dev-token")
async def issue_dev_token(body: DevTokenIn, request: Request) -> dict[str, str]:
    """Demo-only helper for issuing prototype HS256 JWTs in local UI sessions."""
    if settings.JG_ENV != "demo":
        raise Forbidden("Dev token endpoint is disabled outside demo mode")
    if not is_local_request(request) and not _hosted_console_may_have(request, body.role):
        # Any role can be asked for here, so it never answers through a tunnel or a hosted address on its own:
        # a public call link must not hand out staff or admin tokens to whoever finds the address.
        raise Forbidden("Dev tokens are only issued to the console on this machine or opened from its access link")
    tok = issue_token(
        sub=body.sub,
        role=body.role,
        patient_id=body.patient_id,
        identity_verified=body.identity_verified,
    )
    return {"token": tok, "role": body.role}


@router.get("/simulation/scenarios")
async def list_scenarios(
    actor: Actor = Depends(require_roles("judge", "staff", "admin")),
    svc: SimulationService = Depends(get_simulation_service),
) -> dict[str, Any]:
    return {"items": svc.list_scenarios()}


@router.post("/simulation/runs", status_code=201)
async def create_run(
    body: CreateRunIn,
    actor: Actor = Depends(require_roles("judge", "staff", "admin")),
    svc: SimulationService = Depends(get_simulation_service),
) -> dict[str, Any]:
    return await svc.create_run(body.scenario_code, body.journey_id, body.channel, actor)


@router.get("/simulation/runs/{run_id}")
async def get_run(
    run_id: UUID,
    actor: Actor = Depends(require_roles("judge", "staff", "admin")),
    svc: SimulationService = Depends(get_simulation_service),
) -> dict[str, Any]:
    return await svc.get_run(run_id)


@router.post("/simulation/runs/{run_id}/faults", status_code=201)
async def inject_fault(
    run_id: UUID,
    body: FaultIn,
    actor: Actor = Depends(require_roles("judge", "staff", "admin")),
    svc: SimulationService = Depends(get_simulation_service),
) -> dict[str, Any]:
    return await svc.inject_fault(run_id, body.fault_type, body.model_dump().get("params", {}), actor)


@router.delete("/simulation/runs/{run_id}/faults/{fault_id}", status_code=204)
async def delete_fault(
    run_id: UUID,
    fault_id: str,
    actor: Actor = Depends(require_roles("judge", "staff", "admin")),
    svc: SimulationService = Depends(get_simulation_service),
) -> Response:
    await svc.remove_fault(run_id, fault_id, actor)
    return Response(status_code=204)


@router.post("/simulation/runs/{run_id}/actions/{name}", status_code=202)
async def trigger_action(
    run_id: UUID,
    name: str,
    body: ActionIn = ActionIn(),
    actor: Actor = Depends(require_roles("judge", "staff", "admin")),
    svc: SimulationService = Depends(get_simulation_service),
) -> dict[str, Any]:
    return await svc.run_action(run_id, name, body.model_dump().get("payload", {}), actor)


@router.post("/simulation/runs/{run_id}/reset")
async def reset_run(
    run_id: UUID,
    actor: Actor = Depends(require_roles("judge", "staff", "admin")),
    svc: SimulationService = Depends(get_simulation_service),
) -> dict[str, Any]:
    return await svc.reset_run(run_id, actor)


class AutoRunIn(BaseModel):
    scenario_code: str = "CALL_DROP"


@router.post("/simulation/auto-run", status_code=201)
async def auto_run_scenario(
    body: AutoRunIn,
    actor: Actor = Depends(require_roles("judge", "staff", "admin")),
    svc: SimulationService = Depends(get_simulation_service),
) -> dict[str, Any]:
    return await svc.auto_run_scenario(body.scenario_code, actor)


@router.post("/simulation/auto-run-all", status_code=201)
async def auto_run_all_scenarios(
    actor: Actor = Depends(require_roles("judge", "staff", "admin")),
    svc: SimulationService = Depends(get_simulation_service),
) -> dict[str, Any]:
    return await svc.auto_run_all(actor)


@router.get("/simulation/runs/{run_id}/db-snapshot")
async def db_snapshot(
    run_id: UUID,
    actor: Actor = Depends(require_roles("judge", "staff", "admin")),
    svc: SimulationService = Depends(get_simulation_service),
) -> dict[str, Any]:
    return await svc.get_db_snapshot(run_id)


@router.get("/simulation/runs/{run_id}/stream")
async def stream_run(
    run_id: UUID,
    actor: Actor = Depends(require_roles("judge", "staff", "admin")),
    svc: SimulationService = Depends(get_simulation_service),
):
    async def _gen():
        snap = await svc.get_db_snapshot(run_id)
        yield f"data: {json.dumps({'type': 'snapshot', 'events': snap['events']})}\n\n"
        await asyncio.sleep(0.1)

    return StreamingResponse(_gen(), media_type="text/event-stream")
