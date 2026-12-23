"""The developer routes (exchange log, direct store calls) only exist with ENABLE_DEV_ROUTES=1.

They need no login and the exchange log holds every shopper's details, so by default the
app must not serve them at all. Checked over HTTP: FastAPI 0.141 nests an included router
as one entry, so the app's route list cannot show whether they are there.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import client

DEV_ROUTES = [("GET", "/api/exchanges"), ("DELETE", "/api/exchanges"),
              ("POST", "/api/mcp/catalog/search/"), ("POST", "/api/mcp/catalog/lookup"),
              ("POST", "/api/mcp/catalog/product"), ("POST", "/api/mcp/cart/create"),
              ("POST", "/api/mcp/cart/get"), ("POST", "/api/mcp/cart/update"),
              ("POST", "/api/mcp/cart/cancel"), ("POST", "/api/mcp/checkout/create"),
              ("POST", "/api/mcp/checkout/get"), ("POST", "/api/mcp/checkout/update"),
              ("POST", "/api/mcp/checkout/cancel")]


@pytest.fixture
def store_calls(monkeypatch):
    """Records any call that would reach a store, so a test can prove none did."""
    called = []

    async def record(*args):
        called.append(args)
        return {"ucp": {"status": "success"}, "id": "x"}

    monkeypatch.setattr(client, "call_store", record)
    monkeypatch.setattr(client, "call_catalog", record)
    return called


@pytest.mark.parametrize("method, path", DEV_ROUTES)
def test_every_developer_route_answers_404_by_default(store_calls, method, path):
    response = TestClient(client.app).request(method, path, json={})
    assert response.status_code == 404
    assert store_calls == []


def test_the_exchange_log_cannot_be_read_or_cleared_by_default():
    client.exchanges.insert(0, {"request_body": {"buyer": {"email": "someone@example.com"}}})
    try:
        api = TestClient(client.app)
        assert "someone@example.com" not in api.get("/api/exchanges").text
        api.delete("/api/exchanges")
        assert client.exchanges, "the log must not have been cleared"
    finally:
        client.exchanges.pop(0)


@pytest.mark.parametrize("value", [None, "", "0", "true", "yes"])
def test_only_the_exact_value_1_turns_them_on(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("ENABLE_DEV_ROUTES", raising=False)
    else:
        monkeypatch.setenv("ENABLE_DEV_ROUTES", value)
    app = FastAPI()
    assert client.include_dev_routes(app) is False
    assert TestClient(app).get("/api/exchanges").status_code == 404


def test_with_the_setting_the_developer_routes_work(monkeypatch, caplog, store_calls):
    monkeypatch.setenv("ENABLE_DEV_ROUTES", "1")
    app = FastAPI()
    assert client.include_dev_routes(app) is True
    assert "Never set ENABLE_DEV_ROUTES in production" in caplog.text

    api = TestClient(app)
    response = api.get("/api/exchanges")
    assert response.status_code == 200
    assert set(response.json()) == {"exchanges", "total"}
    assert api.post("/api/mcp/cart/get", json={"id": "cart-1"}).status_code != 404
    assert store_calls, "with the setting, the direct store call is made"


def test_the_shopper_routes_are_unaffected():
    api = TestClient(client.app)
    assert api.get("/api/merchants").status_code == 200
    assert api.get("/api/me").status_code == 401          # exists, and still needs a login
    assert api.post("/api/cart", json={}).status_code == 401
