from fastapi.testclient import TestClient

import app


def test_dashboard_is_optional_and_preserves_api(monkeypatch, tmp_path):
    monkeypatch.setattr(app, "DASHBOARD", tmp_path / "missing")
    client = TestClient(app.create_app())
    assert client.get("/analytics/").status_code == 404
    assert client.get("/health").status_code == 200

    monkeypatch.setattr(app, "DASHBOARD", tmp_path)
    (tmp_path / "index.html").write_text("<app-root></app-root>")
    (tmp_path / "main.js").write_text("// dashboard")
    client = TestClient(app.create_app())
    assert client.get("/analytics/").text == "<app-root></app-root>"
    assert client.get("/analytics/main.js").text == "// dashboard"
    assert client.get("/docs").status_code == 200
    assert client.get("/health").json() == {"status": "healthy"}


def test_api_requires_no_credentials():
    schema = app.create_app().openapi()
    assert not schema.get("security")
    assert not schema["components"].get("securitySchemes")
    for methods in schema["paths"].values():
        for operation in methods.values():
            assert not operation.get("security")
