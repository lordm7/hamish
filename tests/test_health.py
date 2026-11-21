"""Smoke test: the health endpoint must answer 200 "ok" (used by uptime checks)."""


def test_healthz_returns_ok(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.content == b"ok"
