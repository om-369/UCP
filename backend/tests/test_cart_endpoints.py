"""The cart popup, the payment check and the Cancel checkout button.

Stores are faked with a call_tool function, as in the other shop tests, so nothing
here talks to a real store. The database fixture in conftest.py gives each test its
own schema with the accounts USER and OTHER_USER.
"""

import asyncio
import threading

import pytest
from fastapi.testclient import TestClient

import client
from agent import STATUS_CACHE_SECONDS, Agent
from conftest import OTHER_USER, PASSWORD, USER
from merchants import CART, CHECKOUT, SEARCH, Merchant, Registry
from shop import Shop

STORE = Merchant(id="pier1", name="Pier 1", url="https://s.test", categories=["rugs"],
                 endpoint="https://s.test/mcp", capabilities={CART, CHECKOUT, SEARCH})

CART_RESPONSE = {"id": "cart-1", "currency": "USD", "totals": [{"type": "subtotal", "amount": 5000}],
                 "line_items": [{"id": "li-1", "item": {"id": "v1", "title": "Rug", "price": 5000}, "quantity": 1}]}
# How a UCP store reports an error, and a cart or checkout it no longer has.
NOT_FOUND = {"ucp": {"status": "error"}, "messages": [{"type": "error", "code": "not_found", "content": "Not found"}]}


def checkout_response(status: str, **extra) -> dict:
    return {"id": "co-1", "status": status, "currency": "USD", "line_items": [],
            "totals": [{"type": "total", "amount": 5000}], "messages": [], **extra}


def make_agent(answers: dict, delay: float = 0.0):
    """An agent whose store answers each UCP tool from `answers`, recording every call."""
    registry = Registry()
    registry.merchants = {STORE.id: STORE}
    calls: list[str] = []

    async def call_tool(merchant, tool, arguments):
        calls.append(tool)
        if delay:
            await asyncio.sleep(delay)
        answer = answers[tool]
        return answer(arguments) if callable(answer) else answer

    return Agent(Shop(registry, call_tool)), calls


def with_cart(agent: Agent, username: str = USER) -> str:
    session = agent.shop.session(None, username)
    session.carts[STORE.id] = CART_RESPONSE
    return session.id


def with_checkout(agent: Agent) -> str:
    session_id = with_cart(agent)
    session = agent.shop.session(session_id, USER)
    session.checkout, session.checkout_store = checkout_response("ready_for_complete"), STORE.id
    return session_id


# ------------------------------------------------------------------ cart popup


def test_the_cart_popup_shows_carts_and_the_open_checkout():
    agent, _ = make_agent({"get_cart": CART_RESPONSE, "get_checkout": checkout_response("ready_for_complete")})
    reply = asyncio.run(agent.view_cart(with_checkout(agent), USER))
    assert [b["type"] for b in reply["blocks"]] == ["cart"]
    assert reply["checkout"]["status"] == "ready_for_complete"
    assert reply["checkout"]["store_id"] == STORE.id
    assert reply["orders"] == []
    assert reply["state"]["cart_count"] == 1


def test_an_empty_session_shows_no_carts_and_calls_no_store():
    agent, calls = make_agent({})
    reply = asyncio.run(agent.view_cart(None, USER))
    assert reply["blocks"] == [] and reply["checkout"] is None and reply["orders"] == []
    assert calls == []


def test_a_checkout_the_store_no_longer_has_is_dropped():
    agent, _ = make_agent({"get_cart": CART_RESPONSE, "get_checkout": NOT_FOUND})
    session_id = with_checkout(agent)
    assert asyncio.run(agent.view_cart(session_id, USER))["checkout"] is None
    assert agent.shop.session(session_id, USER).checkout is None


def test_changing_a_quantity_saves_the_whole_cart_at_the_store():
    sent = {}

    def update_cart(arguments):
        sent.update(arguments)
        return {**CART_RESPONSE, "line_items": [{**CART_RESPONSE["line_items"][0], "quantity": 3}]}

    agent, calls = make_agent({"update_cart": update_cart})
    reply = asyncio.run(agent.set_cart_quantity(with_cart(agent), "v1", 3, USER))
    assert calls == ["update_cart"]
    assert sent["cart"]["line_items"] == [{"item": {"id": "v1"}, "quantity": 3}]
    assert reply["state"]["cart_count"] == 3
    assert [b["type"] for b in reply["blocks"]] == ["cart"]


def test_quantity_zero_removes_the_line_and_the_empty_cart():
    agent, _ = make_agent({"update_cart": {**CART_RESPONSE, "line_items": []}})
    session_id = with_cart(agent)
    reply = asyncio.run(agent.set_cart_quantity(session_id, "v1", 0, USER))
    assert reply["state"]["cart_count"] == 0
    assert STORE.id not in agent.shop.session(session_id, USER).carts


def test_an_item_in_no_cart_gets_a_warning_and_no_store_call():
    agent, calls = make_agent({})
    reply = asyncio.run(agent.set_cart_quantity(with_cart(agent), "not-in-cart", 2, USER))
    assert [b["tone"] for b in reply["blocks"] if b["type"] == "notice"] == ["warning"]
    assert calls == []


def test_a_session_id_from_another_user_starts_a_fresh_session():
    agent, calls = make_agent({})
    theirs = with_cart(agent, OTHER_USER)
    reply = asyncio.run(agent.view_cart(theirs, USER))
    assert reply["session_id"] != theirs
    assert reply["state"]["cart_count"] == 0 and calls == []


# ------------------------------------------------------------------ cancel checkout


def test_cancelling_tells_the_shopper_and_keeps_the_cart():
    agent, calls = make_agent({"cancel_checkout": checkout_response("canceled"), "get_cart": CART_RESPONSE})
    session_id = with_checkout(agent)
    reply = asyncio.run(agent.cancel_checkout(session_id, USER))
    assert calls == ["cancel_checkout", "get_cart"]
    assert reply["blocks"][0]["text"] == ("Your Pier 1 checkout was cancelled and no order was placed. "
                                          "Your items are still in the cart.")
    assert agent.shop.session(session_id, USER).checkout is None


def test_cancelling_when_the_store_closed_the_cart_too():
    agent, _ = make_agent({"cancel_checkout": checkout_response("canceled"), "get_cart": NOT_FOUND})
    reply = asyncio.run(agent.cancel_checkout(with_checkout(agent), USER))
    assert reply["blocks"][0]["text"] == "Your Pier 1 checkout was cancelled and no order was placed."
    assert reply["state"]["cart_count"] == 0


def test_cancelling_with_no_checkout_open_calls_no_store():
    agent, calls = make_agent({})
    reply = asyncio.run(agent.cancel_checkout(with_cart(agent), USER))
    assert calls == []
    assert reply["blocks"][0]["text"] == "There's no checkout open."


# ------------------------------------------------------------------ payment status


def test_no_open_checkout_means_status_none_without_a_store_call():
    agent, calls = make_agent({})
    assert asyncio.run(agent.checkout_status(with_cart(agent), USER))["payment"] == {"status": "none"}
    assert calls == []


def test_a_completed_payment_becomes_an_order_and_clears_cart_and_checkout():
    order = {"id": "gid://shopify/Order/42", "permalink_url": "https://s.test/orders/42"}
    agent, calls = make_agent({"get_checkout": checkout_response("completed", order=order)})
    session_id = with_checkout(agent)
    reply = asyncio.run(agent.checkout_status(session_id, USER))
    assert reply["payment"]["status"] == "completed"
    assert reply["payment"]["order_id"] == order["id"] and reply["payment"]["total"] == 5000
    session = agent.shop.session(session_id, USER)
    assert session.checkout is None and STORE.id not in session.carts
    assert session.orders[0]["order_url"] == order["permalink_url"]
    # The checkout is gone now, so asking again does not call the store.
    assert asyncio.run(agent.checkout_status(session_id, USER))["payment"]["status"] == "none"
    assert calls == ["get_checkout"]


def test_orders_placed_show_in_the_cart_popup():
    order = {"id": "gid://shopify/Order/42", "permalink_url": "https://s.test/orders/42"}
    agent, _ = make_agent({"get_checkout": checkout_response("completed", order=order)})
    session_id = with_checkout(agent)
    asyncio.run(agent.checkout_status(session_id, USER))
    assert asyncio.run(agent.view_cart(session_id, USER))["orders"][0]["order_id"] == order["id"]


@pytest.mark.parametrize("store_status, payment_status", [("ready_for_complete", "pending"),
                                                          ("complete_in_progress", "processing")])
def test_an_undecided_payment_keeps_the_checkout_open(store_status, payment_status):
    agent, _ = make_agent({"get_checkout": checkout_response(store_status)})
    session_id = with_checkout(agent)
    assert asyncio.run(agent.checkout_status(session_id, USER))["payment"]["status"] == payment_status
    assert agent.shop.session(session_id, USER).checkout["status"] == store_status


@pytest.mark.parametrize("answer, payment_status", [(checkout_response("canceled"), "canceled"),
                                                    (NOT_FOUND, "expired")])
def test_a_canceled_or_expired_checkout_is_closed(answer, payment_status):
    agent, _ = make_agent({"get_checkout": answer})
    session_id = with_checkout(agent)
    assert asyncio.run(agent.checkout_status(session_id, USER))["payment"]["status"] == payment_status
    assert agent.shop.session(session_id, USER).checkout is None


def test_a_store_error_answers_unknown_and_keeps_the_checkout():
    error = {"ucp": {"status": "error"}, "messages": [{"type": "error", "code": "internal", "content": "Try later"}]}
    agent, _ = make_agent({"get_checkout": error})
    session_id = with_checkout(agent)
    assert asyncio.run(agent.checkout_status(session_id, USER))["payment"]["status"] == "unknown"
    assert agent.shop.session(session_id, USER).checkout is not None


def test_a_pending_payment_is_answered_from_the_cache_for_a_few_seconds(monkeypatch):
    agent, calls = make_agent({"get_checkout": checkout_response("ready_for_complete")})
    session_id = with_checkout(agent)
    now = [1000.0]
    monkeypatch.setattr("agent.time.monotonic", lambda: now[0])
    asyncio.run(agent.checkout_status(session_id, USER))
    asyncio.run(agent.checkout_status(session_id, USER))
    assert calls == ["get_checkout"]
    now[0] += STATUS_CACHE_SECONDS
    asyncio.run(agent.checkout_status(session_id, USER))
    assert calls == ["get_checkout", "get_checkout"]


# ------------------------------------------------------------------ concurrency and the event loop


def test_requests_for_one_session_run_one_at_a_time():
    """The popup and the payment check must not interleave their store calls on one session."""
    running = {"now": 0, "most": 0}

    async def slow_get_checkout(arguments):
        running["now"] += 1
        running["most"] = max(running["most"], running["now"])
        await asyncio.sleep(0.05)
        running["now"] -= 1
        return checkout_response("ready_for_complete")

    registry = Registry()
    registry.merchants = {STORE.id: STORE}

    async def call_tool(merchant, tool, arguments):
        return await slow_get_checkout(arguments) if tool == "get_checkout" else CART_RESPONSE

    agent = Agent(Shop(registry, call_tool))
    session_id = with_checkout(agent)

    async def both():
        agent._status_cache.clear()
        await asyncio.gather(agent.checkout_status(session_id, USER), agent.view_cart(session_id, USER))

    asyncio.run(both())
    assert running["most"] == 1


def test_different_sessions_still_run_in_parallel():
    agent, _ = make_agent({"get_checkout": checkout_response("ready_for_complete")}, delay=0.2)
    first, second = with_checkout(agent), with_checkout(agent)

    async def both():
        loop = asyncio.get_running_loop()
        started = loop.time()
        await asyncio.gather(agent.checkout_status(first, USER), agent.checkout_status(second, USER))
        return loop.time() - started

    assert asyncio.run(both()) < 0.35      # in turn it would take 0.4 s


def test_profile_reads_for_a_cart_save_run_off_the_event_loop(monkeypatch):
    """The profile is read from PostgreSQL; that blocking read must not stall other shoppers."""
    agent, _ = make_agent({"update_cart": CART_RESPONSE})
    threads = []
    real = agent.shop._market_context

    def recording(username):
        threads.append(threading.current_thread())
        return real(username)

    monkeypatch.setattr(agent.shop, "_market_context", recording)
    asyncio.run(agent.set_cart_quantity(with_cart(agent), "v1", 2, USER))
    assert threads and threads[0] is not threading.main_thread()


def test_idle_session_locks_are_forgotten(monkeypatch):
    monkeypatch.setattr("agent.MAX_SESSION_LOCKS", 3)
    agent, _ = make_agent({})
    for n in range(5):
        agent.session_lock(f"s{n}")
    assert len(agent._locks) <= 3


# ------------------------------------------------------------------ HTTP


@pytest.fixture
def api(monkeypatch):
    """A logged-in client whose agent talks to the fake store."""
    agent, calls = make_agent({"get_cart": CART_RESPONSE, "get_checkout": checkout_response("ready_for_complete"),
                               "update_cart": CART_RESPONSE, "cancel_checkout": checkout_response("canceled")})
    monkeypatch.setattr(client, "agent", agent)
    http = TestClient(client.app)
    token = http.post("/api/login", json={"username": USER, "password": PASSWORD}).json()["token"]
    http.headers["Authorization"] = f"Bearer {token}"
    http.agent = agent
    return http


@pytest.mark.parametrize("path", ["/api/cart", "/api/cart/quantity", "/api/checkout/cancel", "/api/checkout/status"])
def test_the_cart_routes_need_a_token(path):
    body = {"session_id": "s", "variant_id": "v1", "quantity": 1}
    assert TestClient(client.app).post(path, json=body).status_code == 401


def test_the_cart_popup_over_http(api):
    session_id = with_checkout(api.agent)
    body = api.post("/api/cart", json={"session_id": session_id}).json()
    assert {"session_id", "blocks", "suggestions", "state", "checkout", "orders"} <= set(body)
    assert body["checkout"]["store_id"] == STORE.id


def test_the_cart_popup_accepts_no_session_yet(api):
    response = api.post("/api/cart", json={"session_id": None})
    assert response.status_code == 200
    assert response.json()["blocks"] == []


def test_quantity_over_http(api):
    response = api.post("/api/cart/quantity", json={"session_id": with_cart(api.agent), "variant_id": "v1",
                                                    "quantity": 2})
    assert response.status_code == 200
    assert response.json()["blocks"][0]["type"] == "cart"


@pytest.mark.parametrize("body", [
    {"session_id": "s", "variant_id": "v1", "quantity": -1},
    {"session_id": "s", "variant_id": "v1", "quantity": client.MAX_CART_QUANTITY + 1},
    {"session_id": "s", "variant_id": "", "quantity": 1},
    {"session_id": "s", "variant_id": "v" * (client.MAX_ID_LENGTH + 1), "quantity": 1},
    {"variant_id": "v1", "quantity": 1},
])
def test_bad_quantity_requests_are_refused_before_any_store_call(api, body):
    assert api.post("/api/cart/quantity", json=body).status_code == 422


def test_cancel_and_status_over_http(api):
    session_id = with_checkout(api.agent)
    status = api.post("/api/checkout/status", json={"session_id": session_id}).json()
    assert status["payment"]["status"] == "pending"
    cancel = api.post("/api/checkout/cancel", json={"session_id": session_id}).json()
    assert cancel["blocks"][0]["tone"] == "info"
    assert api.post("/api/checkout/status", json={"session_id": session_id}).json()["payment"]["status"] == "none"
