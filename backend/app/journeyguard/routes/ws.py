import asyncio
import json
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
import redis.asyncio as aioredis

from app.journeyguard.config import settings
from app.journeyguard.deps.auth import can_access_journey, decode_token
from app.journeyguard.deps.services import get_uow_factory
from app.journeyguard.schemas.errors import Unauthenticated

router = APIRouter(tags=["journeyguard_ws"])


async def _authenticate_ws(websocket: WebSocket):
    raw = await asyncio.wait_for(websocket.receive_text(), timeout=10.0)
    try:
        msg = json.loads(raw)
        token = msg.get("token", "")
    except Exception:
        token = raw.strip()
    return decode_token(token)


async def _stream_channel(websocket: WebSocket, channel: str) -> None:
    redis_client = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    pubsub = redis_client.pubsub()
    await pubsub.subscribe(channel)
    try:
        while True:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if message and message.get("data"):
                await websocket.send_text(str(message["data"]))
            await asyncio.sleep(0.05)
    except WebSocketDisconnect:
        pass
    finally:
        await pubsub.unsubscribe(channel)
        await pubsub.aclose()
        await redis_client.aclose()


@router.websocket("/ws/staff")
async def ws_staff(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        actor = await _authenticate_ws(websocket)
        if actor.role not in ("staff", "admin", "judge"):
            await websocket.close(code=4401)
            return
    except (Unauthenticated, asyncio.TimeoutError):
        await websocket.close(code=4401)
        return
    await _stream_channel(websocket, "jg:staff")


@router.websocket("/ws/journeys/{journey_id}")
async def ws_journey(websocket: WebSocket, journey_id: UUID) -> None:
    await websocket.accept()
    try:
        actor = await _authenticate_ws(websocket)
        uow_factory = get_uow_factory()
        async with uow_factory() as uow:
            j = await uow.journeys.get(journey_id)
            if j is None or not can_access_journey(actor, j):
                await websocket.close(code=4401)
                return
    except (Unauthenticated, asyncio.TimeoutError):
        await websocket.close(code=4401)
        return
    await _stream_channel(websocket, f"jg:journey:{journey_id}")
