"""Authorization boundaries of an isolated local ASGI app, without a server."""
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
import pytest

from app import create_app
from soc import operator_session


PASSWORD = "Учебный-вход-test-only"
SETTING = "ARIADNE_OPERATOR_PASSWORD"
OPERATOR = "/api/operator"
MOBILE = "/api/mobile"
LOCAL = {"X-Episteme": "local"}
COOKIE = operator_session.COOKIE


@pytest.fixture
def path():
    with TemporaryDirectory() as folder:
        yield Path(folder) / "operator.sqlite3"


@pytest.fixture
def app(path, monkeypatch):
    monkeypatch.setenv(SETTING, PASSWORD)
    return create_app(path, use_model=False)


@pytest.fixture
def client(app):
    with TestClient(app) as session:
        yield session


@pytest.fixture
def clock(monkeypatch):
    # Avoid changing the event loop's own monotonic clock.
    current = [1000.0]
    monkeypatch.setattr(operator_session, "time", SimpleNamespace(monotonic=lambda: current[0]))
    return current


def status(client):
    result = client.get(OPERATOR + "/status")
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
    return result.json()


def login(client, password=PASSWORD, headers=LOCAL):
    return client.post(OPERATOR + "/login", headers=headers, json={"password": password})


def test_no_password_leaves_local_demo_available_but_preserves_csrf(path, monkeypatch):
    monkeypatch.delenv(SETTING, raising=False)
    with TestClient(create_app(path, use_model=False)) as client:
        assert status(client) == {"enabled": False, "authenticated": True}
        assert client.get("/api/cases").status_code == 200
        assert login(client).status_code == 409 and COOKIE not in client.cookies
        assert client.post(OPERATOR + "/logout").status_code == 403
        assert client.post(OPERATOR + "/logout", headers=LOCAL).json() == status(client)


def test_operator_api_is_private_before_body_validation_and_without_side_effects(app, client, path):
    assert status(client) == {"enabled": True, "authenticated": False}
    assert client.get("/openapi.json").status_code == 404
    public = {
        OPERATOR + "/status", OPERATOR + "/login", OPERATOR + "/logout",
        MOBILE + "/profiles", MOBILE + "/me", MOBILE + "/login", MOBILE + "/logout",
        MOBILE + "/preview", MOBILE + "/confirm", MOBILE + "/cancel",
    }
    checked = set()
    for route in app.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith("/api/") or route.path in public:
            continue
        # Missing credentials must be rejected before any parameter or payload validation.
        url = re.sub(r"\{[^}]+\}", "test", route.path)
        for method in route.methods:
            response = client.request(method, url, headers=LOCAL)
            assert response.status_code == 401, (method, route.path, response.status_code)
            assert response.headers["cache-control"] == "no-store"
            checked.add(route.path)
    assert {"/api/cases", "/api/dialog/stream", "/api/bank/{profile}/activity",
            "/api/studio/ask", "/api/revisions/commit"} <= checked
    assert not (path.parent / "mobile.sqlite3").exists()


def test_cookie_path_rotation_logout_and_server_revocation(client):
    wrong = login(client, "not-the-demo-password")
    assert wrong.status_code == 401 and "not-the-demo-password" not in wrong.text
    assert COOKIE not in client.cookies and not status(client)["authenticated"]
    login_result = login(client)
    assert login_result.status_code == 200 and PASSWORD not in login_result.text
    assert login_result.json() == status(client) == {"enabled": True, "authenticated": True}
    raw = login_result.headers["set-cookie"].lower()
    for part in ("httponly", "samesite=strict", "path=/api", f"max-age={operator_session.LIFETIME}"):
        assert part in raw
    initial = client.cookies[COOKIE]
    assert COOKIE in client.build_request("GET", "/api/cases").headers["cookie"]
    assert "cookie" not in client.build_request("GET", "/").headers
    assert client.get("/api/cases").json() == []
    assert client.get("/api/dialog/list", params={"profile": "bank"}).json() == []
    assert login(client).status_code == 200
    replacement = client.cookies[COOKIE]
    assert replacement != initial
    assert client.get("/api/cases", headers={"Cookie": f"{COOKIE}={initial}"}).status_code == 401
    logged_out = client.post(OPERATOR + "/logout", headers=LOCAL)
    assert logged_out.status_code == 200 and "max-age=0" in logged_out.headers["set-cookie"].lower()
    assert COOKIE not in client.cookies and not status(client)["authenticated"]
    assert client.get("/api/cases", headers={"Cookie": f"{COOKIE}={replacement}"}).status_code == 401


def test_expiration_is_enforced_server_side_at_the_exact_boundary(client, clock):
    assert login(client).status_code == 200
    clock[0] += operator_session.LIFETIME - 1
    assert client.get("/api/live").status_code == 200
    clock[0] += 1
    assert COOKIE in client.cookies and not status(client)["authenticated"]
    assert client.get("/api/live").status_code == 401
    assert login(client).status_code == 200 and status(client)["authenticated"]


def test_failed_attempt_budget_and_expiry_do_not_require_real_delays(client, clock):
    for _ in range(5):
        assert login(client, "incorrect").status_code == 401
    assert login(client).status_code == 429
    assert not status(client)["authenticated"] and COOKIE not in client.cookies
    clock[0] += 59
    assert login(client).status_code == 429
    clock[0] += 1
    assert login(client).status_code == 200 and status(client)["authenticated"]


def test_local_confirmation_and_origin_apply_to_public_and_authenticated_writes(client):
    for headers in ({}, {"X-Episteme": "wrong"}, {**LOCAL, "Origin": "https://example.invalid"},
                    {**LOCAL, "Origin": "null"}, {**LOCAL, "Origin": "https://testserver"}):
        assert login(client, headers=headers).status_code == 403
        assert client.post(MOBILE + "/login", json={}, headers=headers).status_code == 403
    assert not status(client)["authenticated"]
    assert login(client, headers={**LOCAL, "Origin": "http://testserver"}).status_code == 200
    for headers in ({}, {**LOCAL, "Origin": "http://example.invalid"}):
        assert client.post(OPERATOR + "/logout", headers=headers).status_code == 403
        assert client.post("/api/dialog/ask", headers=headers, json={"text": "Привет"}).status_code == 403
    assert status(client)["authenticated"]
    assert client.get("/api/dialog/list", params={"profile": "bank"}).json() == []


def test_https_cookie_is_only_sent_over_https(app):
    with TestClient(app, base_url="https://testserver") as client:
        headers = {**LOCAL, "Origin": "https://testserver"}
        response = login(client, headers=headers)
        assert response.status_code == 200 and "secure" in response.headers["set-cookie"].lower()
        assert client.get("/api/cases").status_code == 200
        assert "cookie" not in client.build_request("GET", "http://testserver/api/cases").headers
        response = client.post(OPERATOR + "/logout", headers=headers)
        assert "secure" in response.headers["set-cookie"].lower()
        assert not status(client)["authenticated"]


def test_customer_and_soc_sessions_never_grant_each_other_access(client):
    assert client.get(MOBILE + "/me").json() == {"authenticated": False}
    profile = client.get(MOBILE + "/profiles").json()["profiles"][0]
    credentials = {k: profile[k] for k in ("login", "pin")}
    assert client.post(MOBILE + "/preview", json={}, headers=LOCAL).status_code == 401
    result = client.post(MOBILE + "/login", json=credentials, headers=LOCAL)
    assert result.status_code == 200 and result.json()["authenticated"]
    event = result.json()["history"][0]["id"]
    activity = "/api/bank/bank:review/activity/" + event
    assert not status(client)["authenticated"]
    assert client.get(activity).status_code == 401
    assert client.get("/api/cases").status_code == 401
    assert "cookie" not in client.build_request("GET", "/api/cases").headers
    assert login(client).status_code == 200
    assert client.get(activity).json()["id"] == event
    client.post(OPERATOR + "/logout", headers=LOCAL)
    assert client.get(MOBILE + "/me").json()["client"] == profile["client"]
    assert client.get(activity).status_code == 401
    assert login(client).status_code == 200
    assert client.post(MOBILE + "/logout", headers=LOCAL).status_code == 200
    assert status(client)["authenticated"] and client.get(activity).status_code == 200
    assert client.get(MOBILE + "/me").json() == {"authenticated": False}
    assert client.post(MOBILE + "/preview", json={}, headers=LOCAL).status_code == 401
