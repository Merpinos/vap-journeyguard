"""A public deployment (the API facing the internet) keeps the sign-in-free mock hospital and the API docs to itself."""

from starlette.requests import Request
from starlette.testclient import TestClient

from app.journeyguard.config import settings
from app.journeyguard.deps.public_deployment import LAB_RELEASE_PATH, kept_internal
from app.main import create_app


def _request(path: str, *, client: str = "203.0.113.9", host: str = "api.example", headers: dict | None = None) -> Request:
    raw = [(b"host", host.encode())] + [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request({"type": "http", "method": "GET", "scheme": "https", "path": path, "query_string": b"",
                    "headers": raw, "client": (client, 50000), "server": (host, 443)})


def test_the_mock_hospital_and_docs_answer_only_this_machine(monkeypatch):
    monkeypatch.setattr(settings, "CONSOLE_ACCESS_CODE", "c-test")
    for path in ("/mock-hospital/v1/admin/reset", "/mock-hospital/v1/slots", "/openapi.json", "/docs"):
        assert kept_internal(_request(path)), path
    # The API reaches its own mock hospital over loopback.
    assert not kept_internal(_request("/mock-hospital/v1/slots", client="127.0.0.1", host="127.0.0.1:10000"))
    # Everything else is the API's own business (it has its own sign-in).
    assert not kept_internal(_request("/api/jg/v1/slots"))
    assert not kept_internal(_request("/call"))


def test_only_the_console_with_its_access_code_may_release_a_lab_report(monkeypatch):
    monkeypatch.setattr(settings, "CONSOLE_ACCESS_CODE", "c-test")
    assert kept_internal(_request(LAB_RELEASE_PATH))
    assert kept_internal(_request(LAB_RELEASE_PATH, headers={"X-Console-Access": "wrong"}))
    assert not kept_internal(_request(LAB_RELEASE_PATH, headers={"X-Console-Access": "c-test"}))
    monkeypatch.setattr(settings, "CONSOLE_ACCESS_CODE", "")
    assert kept_internal(_request(LAB_RELEASE_PATH, headers={"X-Console-Access": ""}))


def test_the_guard_only_runs_on_a_public_deployment(monkeypatch):
    client = TestClient(create_app(), base_url="https://api.example")
    monkeypatch.setattr(settings, "PUBLIC_DEPLOYMENT", True)
    assert client.get("/openapi.json").status_code == 404
    assert client.post("/mock-hospital/v1/admin/reset").status_code == 404
    monkeypatch.setattr(settings, "PUBLIC_DEPLOYMENT", False)
    assert client.get("/openapi.json").status_code == 200


def test_the_hosted_console_origin_may_call_the_api(monkeypatch):
    monkeypatch.setattr(settings, "CORS_ORIGINS", "https://vap.example/, https://other.example")
    client = TestClient(create_app())

    def preflight(origin: str):
        return client.options("/api/jg/v1/slots", headers={"Origin": origin, "Access-Control-Request-Method": "GET"})

    assert preflight("https://vap.example").headers.get("access-control-allow-origin") == "https://vap.example"
    assert preflight("http://localhost:3000").headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert "access-control-allow-origin" not in preflight("https://elsewhere.example").headers
