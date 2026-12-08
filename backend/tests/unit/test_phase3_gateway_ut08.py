import httpx
import pytest
import respx

from app.journeyguard.gateways.hospital_gateway import Rejected, Unavailable, Unknown
from app.journeyguard.gateways.mock_gateway import MockHospitalGateway


@pytest.mark.asyncio
async def test_ut08_gateway_outcome_classification():
    """UT-08: connect error -> Unavailable, read timeout -> Unknown, 503 -> Unavailable, 409 -> Rejected, 500 -> Unknown."""
    base = "http://mock-hospital.local/mock-hospital/v1"
    async with httpx.AsyncClient() as client:
        gw = MockHospitalGateway(base_url=base, client=client, timeout=1.0)

        with respx.mock(assert_all_called=True) as mock:
            mock.post(f"{base}/appointments").mock(side_effect=httpx.ConnectError("refused"))
            res = await gw.create_appointment("k1", "PAT-1", "DOC-1", "SLOT-1")
            assert isinstance(res, Unavailable)

        with respx.mock(assert_all_called=True) as mock:
            mock.post(f"{base}/appointments").mock(side_effect=httpx.ReadTimeout("timed out"))
            res = await gw.create_appointment("k2", "PAT-1", "DOC-1", "SLOT-1")
            assert isinstance(res, Unknown)

        with respx.mock(assert_all_called=True) as mock:
            mock.post(f"{base}/appointments").mock(return_value=httpx.Response(503))
            res = await gw.create_appointment("k3", "PAT-1", "DOC-1", "SLOT-1")
            assert isinstance(res, Unavailable)

        with respx.mock(assert_all_called=True) as mock:
            mock.post(f"{base}/appointments").mock(return_value=httpx.Response(409))
            res = await gw.create_appointment("k4", "PAT-1", "DOC-1", "SLOT-1")
            assert isinstance(res, Rejected)

        with respx.mock(assert_all_called=True) as mock:
            mock.post(f"{base}/appointments").mock(return_value=httpx.Response(500))
            res = await gw.create_appointment("k5", "PAT-1", "DOC-1", "SLOT-1")
            assert isinstance(res, Unknown)
