import json
from typing import Any
from uuid import UUID

import httpx

from app.journeyguard.config import settings
from app.journeyguard.security.signatures import sign_payload


class LiveKitBridge:
    """Connects LiveKit room/session lifecycle events to JourneyGuard webhooks & sessions (I7)."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        token: str,
        *,
        webhook_secret: str | None = None,
    ) -> None:
        self.client = client
        self.token = token
        self.webhook_secret = (
            webhook_secret
            or settings.LIVEKIT_API_SECRET
            or settings.JG_WEBHOOK_HMAC_SECRET
        )

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    async def open_session(
        self,
        journey_id: UUID | str,
        *,
        livekit_room: str | None = None,
        channel: str = "VOICE",
        identity_verified: bool = True,
    ) -> dict[str, Any]:
        resp = await self.client.post(
            "/api/jg/v1/sessions",
            json={
                "journey_id": str(journey_id),
                "livekit_room": livekit_room,
                "channel": channel,
                "identity_verified": identity_verified,
            },
            headers=self._auth_headers(),
        )
        resp.raise_for_status()
        return resp.json()

    async def heartbeat(self, session_id: UUID | str) -> None:
        resp = await self.client.post(
            f"/api/jg/v1/sessions/{session_id}/heartbeat",
            headers=self._auth_headers(),
        )
        resp.raise_for_status()

    async def emit_disconnect_webhook(
        self,
        *,
        room_name: str,
        event: str = "participant_left",
        reason: str = "DROPPED",
    ) -> dict[str, Any]:
        payload = {
            "event": event,
            "room": {"name": room_name},
            "reason": reason,
        }
        raw_body = json.dumps(payload).encode("utf-8")
        sig, ts = sign_payload(raw_body, self.webhook_secret)
        resp = await self.client.post(
            "/api/jg/v1/webhooks/livekit",
            content=raw_body,
            headers={
                "Content-Type": "application/json",
                "X-JG-Signature": sig,
                "X-JG-Timestamp": ts,
            },
        )
        resp.raise_for_status()
        return resp.json()
