import pytest
from fastapi.testclient import TestClient

from api.bouldering_cors import parse_origins
from app import create_app
from models.bouldering_db import metadata

BASE = "/api/v1/bouldering"
ORIGIN = "https://climb.example.org"
KEY = "test-key"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BOULDERING_DB", str(tmp_path / "db.sqlite3"))
    monkeypatch.setenv("BOULDERING_API_KEY", KEY)
    monkeypatch.setenv("BOULDERING_AUTO_SYNC", "false")
    monkeypatch.setenv("BOULDERING_CORS_ORIGINS", f"{ORIGIN}, http://localhost:4200")
    app = create_app()
    with TestClient(app, headers={"Origin": ORIGIN}) as browser:
        metadata.create_all(app.state.bouldering)
        yield browser


def preflight(client, path, method="GET", headers="X-API-Key"):
    return client.options(
        path,
        headers={
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": headers,
        },
    )


def test_preflight_and_authorization(client):
    result = preflight(client, BASE + "/sync", "POST", "Content-Type,X-API-Key")
    assert result.status_code == 200
    assert result.headers["access-control-allow-origin"] == ORIGIN
    assert "access-control-allow-credentials" not in result.headers
    assert "origin" in result.headers["vary"].lower()
    for path in ("/summary", "/review", "/sync/status"):
        response = client.get(BASE + path)
        assert response.status_code == 401
        assert response.headers["access-control-allow-origin"] == ORIGIN
        response = client.get(BASE + path, headers={"X-API-Key": KEY})
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == ORIGIN
    assert (
        client.post(BASE + "/sync", headers={"X-API-Key": "invalid"}).status_code == 401
    )
    client.headers["Origin"] = "http://localhost:4200"
    assert preflight(client, BASE + "/sessions").status_code == 200


def test_exact_origins_and_methods(client):
    assert preflight(client, BASE + "/summary", "DELETE").status_code == 400
    assert (
        preflight(client, BASE + "/summary", headers="Authorization").status_code == 400
    )
    for origin in (
        "https://climb.example.org.other.test",
        "http://climb.example.org",
        "null",
    ):
        client.headers["Origin"] = origin
        response = preflight(client, BASE + "/metadata")
        assert response.status_code == 400
        assert "access-control-allow-origin" not in response.headers


def test_existing_routes_have_no_cors(client):
    for path in ("/weight", "/hike-to-ruck", "/shoe-wear", "/health", BASE + "-other"):
        response = preflight(client, path, "POST")
        assert "access-control-allow-origin" not in response.headers
    assert client.get("/health").json() == {"status": "healthy"}


def test_default_same_origin(monkeypatch):
    monkeypatch.delenv("BOULDERING_CORS_ORIGINS", raising=False)
    monkeypatch.delenv("BOULDERING_API_KEY", raising=False)
    with TestClient(create_app(), headers={"Origin": ORIGIN}) as browser:
        assert (
            "access-control-allow-origin"
            not in preflight(browser, BASE + "/summary").headers
        )
        assert browser.get(BASE + "/summary").status_code == 503
        assert browser.get("/health").status_code == 200


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "https://*.test",
        "null",
        "ftp://example.org",
        "https://example.org/path",
        "https://user@example.org",
        "https://example.org:99999",
        "https://example.org?x=1",
        "https://example.org/",
    ],
)
def test_reject_invalid_origins(origin):
    with pytest.raises(ValueError):
        parse_origins(origin)
