"""The saved delivery address: kept on the profile, pre-filled into every store's checkout,
and saved from the checkout form when the shopper ticks the box.

Stores are faked with a call_tool function, so nothing here talks to a real store. The
database fixture in conftest.py gives each test its own schema with USER and OTHER_USER.
"""

import asyncio
import threading

import pytest
from fastapi.testclient import TestClient

import client
import db
from agent import Agent
from conftest import OTHER_USER, PASSWORD, USER
from merchants import CART, CHECKOUT, SEARCH, Merchant, Registry
from profile_store import ADDRESS_COLUMNS, SCHEMA_VERSION, get_profile, init_db, update_profile
from shop import Shop

ADDRESS = {"street_address": "200 N Spring St", "city": "Los Angeles", "region": "CA",
           "postal_code": "90012", "country": "US"}
BUYER = {"first_name": "John", "last_name": "Carter", "email": "john@example.com", "phone": "+1 213 555 0123"}
UCP_ADDRESS = {"street_address": "200 N Spring St", "address_locality": "Los Angeles", "address_region": "CA",
               "postal_code": "90012", "address_country": "US"}


# ------------------------------------------------------------------ the profile


def test_a_new_profile_has_an_empty_address():
    assert get_profile(USER)["address"] == dict.fromkeys(ADDRESS)
    assert get_profile(USER)["schema_version"] == SCHEMA_VERSION == 2


def test_the_address_is_saved_trimmed_and_the_country_upper_cased():
    update_profile(USER, address={**ADDRESS, "street_address": "  200 N Spring St ", "country": "us"})
    assert get_profile(USER)["address"] == ADDRESS


def test_the_address_is_separate_from_the_market_hints():
    update_profile(USER, market={"country": "IN", "region": "MH", "postal_code": "411027"}, address=ADDRESS)
    profile = get_profile(USER)
    assert profile["market"]["country"] == "IN" and profile["address"]["country"] == "US"


def test_only_the_fields_sent_change_and_null_clears_one():
    update_profile(USER, address=ADDRESS)
    update_profile(USER, address={"city": "Pasadena", "region": None})
    assert get_profile(USER)["address"] == {**ADDRESS, "city": "Pasadena", "region": None}


def test_one_users_address_is_not_another_users():
    update_profile(USER, address=ADDRESS)
    assert get_profile(OTHER_USER)["address"]["street_address"] is None


@pytest.mark.parametrize("address, reason", [
    ({"country": "USA1"}, "address.country"),
    ({"country": "1"}, "address.country"),
    ({"street_address": "x" * 201}, "address.street_address: at most 200"),
    ({"postal_code": "9" * 21}, "address.postal_code: at most 20"),
    ({"city": "   "}, "address.city"),
    ({"planet": "Mars"}, "Unknown fields: address.planet"),
])
def test_invalid_addresses_are_refused_and_nothing_is_saved(address, reason):
    with pytest.raises(ValueError, match=reason):
        update_profile(USER, buyer={"first_name": "John"}, address=address)
    assert get_profile(USER)["buyer"]["first_name"] is None


def test_startup_adds_the_address_columns_to_an_existing_profile_table():
    update_profile(USER, buyer={"first_name": "John"})
    with db.connect() as conn:          # the table as it was before saved addresses
        for column in ADDRESS_COLUMNS.values():
            conn.execute(f"ALTER TABLE buyer_profile DROP COLUMN {column}")
        conn.execute("UPDATE buyer_profile SET schema_version = 1")
    init_db()
    profile = get_profile(USER)
    assert profile["buyer"]["first_name"] == "John"         # existing values are kept
    assert profile["address"]["city"] is None
    assert profile["schema_version"] == SCHEMA_VERSION


def test_startup_can_run_again():
    update_profile(USER, address=ADDRESS)
    init_db()
    assert get_profile(USER)["address"] == ADDRESS


# ------------------------------------------------------------------ the profile API


@pytest.fixture
def api():
    http = TestClient(client.app)
    token = http.post("/api/login", json={"username": USER, "password": PASSWORD}).json()["token"]
    http.headers["Authorization"] = f"Bearer {token}"
    return http


def test_the_profile_api_saves_and_returns_the_address(api):
    response = api.patch("/api/profile", json={"address": ADDRESS})
    assert response.status_code == 200
    assert api.get("/api/profile").json()["address"] == ADDRESS


@pytest.mark.parametrize("address", [{"country": "USAX"}, {"planet": "Mars"}, {"street_address": "x" * 201}])
def test_the_profile_api_refuses_a_bad_address(api, address):
    assert api.patch("/api/profile", json={"address": address}).status_code == 422


# ------------------------------------------------------------------ checkout pre-fill


def store(store_id: str, name: str) -> Merchant:
    return Merchant(id=store_id, name=name, url="https://s.test", categories=[], endpoint="https://s.test/mcp",
                    capabilities={CART, CHECKOUT, SEARCH})


STORES = {"pier1": store("pier1", "Pier 1"), "autoxpert": store("autoxpert", "Auto-Xpert")}
CART_RESPONSE = {"id": "cart-1", "currency": "USD", "totals": [],
                 "line_items": [{"id": "li-1", "item": {"id": "v1", "title": "Brush", "price": 800}, "quantity": 1}]}


def checkout_response() -> dict:
    return {"id": "co-1", "status": "incomplete", "currency": "USD", "totals": [], "messages": [],
            "line_items": [{"id": "li-1", "item": {"id": "v1", "title": "Brush", "price": 800}, "quantity": 1}]}


def make_shop(sent: list):
    """A shop whose stores accept every checkout, recording (store, tool, arguments)."""
    registry = Registry()
    registry.merchants = dict(STORES)

    async def call_tool(merchant, tool, arguments):
        sent.append((merchant.id, tool, arguments))
        return checkout_response()

    return Shop(registry, call_tool)


def start(shop: Shop, store_id: str, session=None):
    session = session or shop.session(None, USER)
    session.carts[store_id] = CART_RESPONSE
    blocks = asyncio.run(shop.start_checkout(session, store_id))
    card = next(b for b in blocks if b["type"] == "checkout")["checkout"]
    return session, card


def sent_destination(sent: list) -> dict | None:
    updates = [args for _, tool, args in sent if tool == "update_checkout"]
    methods = (updates[-1]["checkout"].get("fulfillment") or {}).get("methods") if updates else None
    return methods[0]["destinations"][0] if methods else None


@pytest.mark.parametrize("store_id", list(STORES))
def test_a_complete_saved_address_reaches_every_store(store_id):
    update_profile(USER, buyer=BUYER, address=ADDRESS)
    sent = []
    _, card = start(make_shop(sent), store_id)
    destination = sent_destination(sent)
    assert {k: destination[k] for k in UCP_ADDRESS} == UCP_ADDRESS
    assert destination["first_name"] == "John" and destination["phone_number"] == "+1 213 555 0123"
    assert card["details"]["street_address"] == "200 N Spring St"
    assert card["details"]["city"] == "Los Angeles"
    assert card["details"]["country"] == "US"


def test_an_incomplete_address_fills_the_form_but_is_not_sent():
    update_profile(USER, buyer=BUYER, address={"city": "Los Angeles", "region": "CA", "postal_code": "90012",
                                               "country": "US"})
    sent = []
    session, card = start(make_shop(sent), "pier1")
    assert sent_destination(sent) is None
    assert session.address == {}
    details = card["details"]
    assert (details["street_address"], details["city"], details["region"], details["postal_code"],
            details["country"]) == ("", "Los Angeles", "CA", "90012", "US")


def test_with_no_saved_address_the_market_hints_fill_the_form():
    update_profile(USER, buyer=BUYER, market={"country": "US", "region": "CA", "postal_code": "90012"})
    sent = []
    _, card = start(make_shop(sent), "pier1")
    assert sent_destination(sent) is None
    assert (card["details"]["region"], card["details"]["postal_code"], card["details"]["country"]) == \
        ("CA", "90012", "US")
    assert card["details"]["street_address"] == ""


def test_a_saved_address_and_market_hints_are_never_mixed():
    update_profile(USER, buyer=BUYER, market={"postal_code": "411027"},
                   address={"street_address": "200 N Spring St", "city": "Los Angeles"})
    sent = []
    _, card = start(make_shop(sent), "pier1")
    assert card["details"]["postal_code"] == ""


def test_an_address_given_in_this_chat_is_not_replaced_by_the_profile():
    update_profile(USER, buyer=BUYER, address=ADDRESS)
    sent = []
    shop = make_shop(sent)
    session = shop.session(None, USER)
    session.address = {**UCP_ADDRESS, "street_address": "1 Other St"}
    start(shop, "pier1", session)
    assert sent_destination(sent)["street_address"] == "1 Other St"


def test_completing_the_form_replaces_the_partial_profile_address():
    update_profile(USER, buyer=BUYER, address={"city": "Los Angeles"})
    sent = []
    shop = make_shop(sent)
    session, _ = start(shop, "pier1")
    assert session.address_hint == {"address_locality": "Los Angeles"}
    asyncio.run(shop.update_checkout(session, {"street_address": "200 N Spring St", "city": "Los Angeles",
                                               "region": "CA", "postal_code": "90012", "country": "US"}))
    assert session.address_hint == {}
    assert sent_destination(sent)["street_address"] == "200 N Spring St"


def test_the_profile_is_read_once_and_off_the_event_loop(monkeypatch):
    update_profile(USER, buyer=BUYER, address=ADDRESS)
    import profile_store
    reads = []
    real = profile_store.get_profile

    def recording(username):
        reads.append(threading.current_thread())
        return real(username)

    monkeypatch.setattr(profile_store, "get_profile", recording)
    sent = []
    shop = make_shop(sent)
    monkeypatch.setattr(shop, "_market_context", lambda username: {})   # count only the pre-fill read
    start(shop, "pier1")
    assert len(reads) == 1
    assert reads[0] is not threading.main_thread()


# ------------------------------------------------------------------ "Save these details to my profile"


FORM = {"email": "john@example.com", "first_name": "John", "last_name": "Carter", "phone": "+1 213 555 0123",
        **ADDRESS}


@pytest.fixture
def checkout_api(api, monkeypatch):
    """The logged-in client, with an agent whose stores are fake and a checkout already open."""
    sent = []
    agent = Agent(make_shop(sent))
    monkeypatch.setattr(client, "agent", agent)
    session, _ = start(agent.shop, "pier1", agent.shop.session(None, USER))
    api.session_id = session.id
    return api


def submit(api, details, save):
    return api.post("/api/checkout/details",
                    json={"session_id": api.session_id, "details": details, "save_to_profile": save})


def test_ticking_the_box_saves_the_details_and_address_to_the_profile(checkout_api):
    assert submit(checkout_api, FORM, True).status_code == 200
    profile = get_profile(USER)
    assert profile["address"] == ADDRESS
    assert profile["buyer"] == {"first_name": "John", "last_name": "Carter", "email": "john@example.com",
                                "phone": "+1 213 555 0123"}
    assert (profile["market"]["country"], profile["market"]["region"], profile["market"]["postal_code"]) == \
        ("US", "CA", "90012")


def test_leaving_the_box_unticked_saves_nothing(checkout_api):
    submit(checkout_api, FORM, False)
    assert get_profile(USER)["address"]["street_address"] is None


def test_blank_fields_never_wipe_the_profile(checkout_api):
    update_profile(USER, buyer={"phone": "+1 213 555 0199"}, address={"region": "CA"})
    submit(checkout_api, {**FORM, "phone": "", "region": ""}, True)
    profile = get_profile(USER)
    assert profile["buyer"]["phone"] == "+1 213 555 0199"
    assert profile["address"]["region"] == "CA"


def test_an_invalid_value_warns_and_saves_nothing_but_the_checkout_goes_through(checkout_api):
    response = submit(checkout_api, {**FORM, "email": "not-an-email"}, True)
    assert response.status_code == 200
    warnings = [b["text"] for b in response.json()["blocks"] if b["type"] == "notice" and b["tone"] == "warning"]
    assert any("weren't saved to your profile" in text for text in warnings)
    assert get_profile(USER)["address"]["street_address"] is None
