import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import SYSTEM_ACTOR
from app.journeyguard.deps.services import get_recovery_service, get_report_service, get_uow_factory
from app.journeyguard.schemas.errors import Unauthenticated
from app.journeyguard.schemas.reports import ReportReadyWebhookIn
from app.journeyguard.security.signatures import verify_hmac_signature
from app.journeyguard.services.recovery_service import RecoveryService
from app.journeyguard.services.report_service import ReportService
from app.journeyguard.uow import UnitOfWorkFactory

router = APIRouter(prefix="/api/jg/v1", tags=["journeyguard"])


@router.post("/webhooks/hospital/report-ready", status_code=202)
async def hospital_report_ready_webhook(
    request: Request,
    x_jg_signature: str | None = Header(default=None, alias="X-JG-Signature"),
    x_jg_timestamp: str | None = Header(default=None, alias="X-JG-Timestamp"),
    report_svc: ReportService = Depends(get_report_service),
) -> dict[str, Any]:
    raw_body = await request.body()
    if not verify_hmac_signature(
        raw_body,
        x_jg_signature,
        x_jg_timestamp,
        settings.JG_WEBHOOK_HMAC_SECRET,
    ):
        raise Unauthenticated("Invalid webhook signature", code="BAD_SIGNATURE")

    body = ReportReadyWebhookIn.model_validate(json.loads(raw_body.decode("utf-8")))
    processed = await report_svc.on_report_ready(body.report_id, event_id=body.event_id)
    return {"accepted": True, "processed": processed}


@router.post("/webhooks/livekit")
async def livekit_webhook(
    request: Request,
    x_jg_signature: str | None = Header(default=None, alias="X-JG-Signature"),
    x_jg_timestamp: str | None = Header(default=None, alias="X-JG-Timestamp"),
    uow_factory: UnitOfWorkFactory = Depends(get_uow_factory),
    recovery_svc: RecoveryService = Depends(get_recovery_service),
) -> dict[str, Any]:
    raw_body = await request.body()
    secret = settings.LIVEKIT_API_SECRET or settings.JG_WEBHOOK_HMAC_SECRET
    if not verify_hmac_signature(raw_body, x_jg_signature, x_jg_timestamp, secret):
        raise Unauthenticated("Invalid LiveKit signature", code="BAD_SIGNATURE")

    data = json.loads(raw_body.decode("utf-8"))
    event_name = data.get("event")
    room_name = (data.get("room") or {}).get("name") or data.get("room_name")
    reason = str(data.get("reason") or "DROPPED")

    if event_name not in ("participant_left", "room_finished") or reason == "NORMAL":
        return {"handled": False}

    journey_id: UUID | None = None
    session_id: UUID | None = None
    if room_name:
        async with uow_factory() as uow:
            sess = await uow.sessions.get_by_room(room_name)
            if sess is not None:
                journey_id = sess.journey_id
                session_id = sess.session_id
    elif data.get("journey_id"):
        journey_id = UUID(str(data["journey_id"]))

    if journey_id is None:
        return {"handled": False}

    res = await recovery_svc.on_disconnect(
        journey_id,
        session_id=session_id,
        livekit_room=room_name,
        end_reason="DROPPED",
        actor=SYSTEM_ACTOR,
    )
    return {"handled": True, **res}
