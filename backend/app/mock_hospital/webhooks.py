import json
import httpx

from app.journeyguard.security.signatures import sign_payload


async def send_report_ready_webhook(
    callback_url: str,
    event_id: str,
    report_id: str,
    status: str,
    secret: str,
    client: httpx.AsyncClient | None = None,
) -> httpx.Response:
    """Send an HMAC-signed report-ready webhook event to JourneyGuard."""
    payload = {"event_id": event_id, "report_id": report_id, "status": status}
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sig, ts = sign_payload(body, secret)
    headers = {
        "Content-Type": "application/json",
        "X-JG-Signature": sig,
        "X-JG-Timestamp": ts,
    }
    if client is not None:
        return await client.post(callback_url, content=body, headers=headers)
    async with httpx.AsyncClient(timeout=5.0) as owned_client:
        return await owned_client.post(callback_url, content=body, headers=headers)
