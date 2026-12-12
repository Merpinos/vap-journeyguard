import asyncio
from typing import Any

import httpx

from app.journeyguard.gateways.hospital_gateway import (
    Cancelled,
    Confirmed,
    Found,
    NotFound,
    Rejected,
    Unavailable,
    Unknown,
    Unreachable,
)


def _hospital_code(r: httpx.Response) -> str | None:
    """The hospital's machine-readable refusal code, e.g. SLOT_TAKEN, if its JSON body carries one."""
    try:
        body = r.json()
    except ValueError:
        return None
    code = body.get("code") if isinstance(body, dict) else None
    return str(code) if isinstance(code, str) and code.isupper() and len(code) <= 40 else None


class MockHospitalGateway:
    """HTTP gateway talking to the mock hospital API behind HospitalGateway."""

    def __init__(self, base_url: str, client: httpx.AsyncClient, timeout: float = 3.0) -> None:
        self.base = base_url.rstrip("/")
        self.client = client
        self.timeout = timeout

    async def create_appointment(
        self,
        client_ref: str,
        patient_id: str,
        doctor_id: str,
        slot_id: str,
    ) -> Confirmed | Rejected | Unavailable | Unknown:
        try:
            r = await asyncio.wait_for(
                self.client.post(
                    f"{self.base}/appointments",
                    timeout=self.timeout,
                    json={"patient_id": patient_id, "doctor_id": doctor_id, "slot_id": slot_id},
                    headers={"Idempotency-Key": client_ref},
                ),
                timeout=self.timeout,
            )
        except (httpx.ConnectError, httpx.ConnectTimeout):
            return Unavailable("CONNECT_FAILED")
        except (asyncio.TimeoutError, httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError, httpx.TimeoutException):
            return Unknown("NO_RESPONSE")
        except httpx.HTTPError:
            return Unknown("HTTP_ERROR")

        if r.status_code in (200, 201):
            body = r.json()
            return Confirmed(body["appointment_id"], body)
        if r.status_code == 409:
            return Rejected(_hospital_code(r) or "SLOT_TAKEN")
        if r.status_code in (404, 422):
            # A definite refusal (no such slot or doctor, slot of another doctor) is final: retrying cannot fix it.
            # Without the hospital's own code (say, a wrong base URL) the outcome stays unknown.
            code = _hospital_code(r)
            if code:
                return Rejected(code)
        if r.status_code == 503:
            return Unavailable("HTTP_503")
        return Unknown(f"HTTP_{r.status_code}")

    async def find_by_client_ref(self, client_ref: str) -> Found | NotFound | Unreachable:
        try:
            r = await self.client.get(
                f"{self.base}/appointments",
                params={"client_ref": client_ref},
                timeout=self.timeout,
            )
        except httpx.HTTPError:
            return Unreachable("LOOKUP_FAILED")

        if r.status_code == 404:
            return NotFound()
        if r.status_code == 200:
            body = r.json()
            return Found(body["appointment_id"], body)
        return Unreachable(f"HTTP_{r.status_code}")

    async def get_report_status(self, report_id: str) -> str:
        try:
            r = await self.client.get(
                f"{self.base}/lab-reports/{report_id}",
                timeout=self.timeout,
            )
        except httpx.HTTPError:
            return "UNREACHABLE"
        if r.status_code == 200:
            return str(r.json().get("status", "UNREACHABLE"))
        return "UNREACHABLE"

    async def cancel_appointment(self, appointment_id: str) -> Cancelled | NotFound | Unreachable:
        try:
            r = await self.client.post(
                f"{self.base}/appointments/{appointment_id}/cancel",
                timeout=self.timeout,
            )
        except httpx.HTTPError:
            return Unreachable("CANCEL_FAILED")
        if r.status_code == 200:
            return Cancelled(appointment_id)
        if r.status_code == 404:
            return NotFound()
        return Unreachable(f"HTTP_{r.status_code}")

    async def list_slots(self, doctor_id: str | None = None) -> list[dict[str, Any]]:
        try:
            params = {"doctor_id": doctor_id} if doctor_id else None
            r = await self.client.get(
                f"{self.base}/slots",
                params=params,
                timeout=self.timeout,
            )
            if r.status_code == 200:
                return list(r.json().get("slots") or [])
        except httpx.HTTPError:
            pass
        return []
