"""The sign-up, login, logout and /api/me endpoints, as the frontend calls them."""
import inspect

import psycopg
import pytest
from fastapi.testclient import TestClient

import auth
import client
from client import app
from conftest import PASSWORD, USER

NEW = {"username": "ada", "password": "long-enough", "first_name": "Ada",
       "last_name": "Lovelace", "email": "ada@example.com"}


@pytest.fixture
def anon():
    # Without the `with` block the startup (store discovery) does not run.
    return TestClient(app)


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ------------------------------------------------------------- sign-up


def test_signup_creates_the_account_and_logs_in(anon):
    response = anon.post("/api/signup", json=NEW)
    assert response.status_code == 201
    body = response.json()
    assert body["username"] == "ada"
    assert anon.get("/api/me", headers=bearer(body["token"])).json() == {"username": "ada"}


def test_signup_puts_name_and_email_on_the_profile(anon):
    token = anon.post("/api/signup", json=NEW).json()["token"]
    buyer = anon.get("/api/profile", headers=bearer(token)).json()["buyer"]
    assert (buyer["first_name"], buyer["last_name"], buyer["email"]) == ("Ada", "Lovelace", "ada@example.com")


def test_the_new_account_can_log_in_again(anon):
    anon.post("/api/signup", json=NEW)
    response = anon.post("/api/login", json={"username": "ada", "password": "long-enough"})
    assert response.status_code == 200


def test_signup_needs_only_a_username_and_password(anon):
    response = anon.post("/api/signup", json={"username": "ada", "password": "long-enough"})
    assert response.status_code == 201


def test_signup_trims_the_username_and_skips_blank_fields(anon):
    token = anon.post("/api/signup", json={**NEW, "username": "  ada ", "last_name": "  "}).json()["token"]
    assert anon.get("/api/me", headers=bearer(token)).json() == {"username": "ada"}
    assert anon.get("/api/profile", headers=bearer(token)).json()["buyer"]["last_name"] is None


def test_signup_with_a_taken_username_is_409_and_keeps_the_old_account(anon):
    response = anon.post("/api/signup", json={**NEW, "username": USER, "password": "someone-else"})
    assert response.status_code == 409
    assert response.json()["detail"] == "That username is already taken"
    assert auth.login(USER, PASSWORD) is not None


@pytest.mark.parametrize("username", ["ab", "x" * 33, "has space", "semi;colon", ""])
def test_signup_rejects_a_bad_username(anon, username):
    response = anon.post("/api/signup", json={**NEW, "username": username})
    assert response.status_code == 422
    assert response.json()["detail"].startswith("username:")


def test_signup_rejects_a_short_password(anon):
    response = anon.post("/api/signup", json={**NEW, "password": "short"})
    assert response.status_code == 422
    assert response.json()["detail"].startswith("password:")
    assert auth.login("ada", "short") is None


def test_signup_with_a_bad_email_leaves_no_account_behind(anon):
    response = anon.post("/api/signup", json={**NEW, "email": "not-an-email"})
    assert response.status_code == 422
    assert response.json()["detail"].startswith("email:")
    # The username is still free, so fixing the email and trying again works.
    assert anon.post("/api/signup", json=NEW).status_code == 201


def test_signup_missing_fields_is_422(anon):
    assert anon.post("/api/signup", json={"username": "ada"}).status_code == 422


# ------------------------------------------------------------- login, me, logout


def test_login_returns_a_token_and_the_username(anon):
    response = anon.post("/api/login", json={"username": USER, "password": PASSWORD})
    assert response.status_code == 200
    assert response.json()["username"] == USER
    assert auth.username_for(response.json()["token"]) == USER


@pytest.mark.parametrize("username, password", [(USER, "wrong-password"), ("nobody", PASSWORD)])
def test_failed_login_does_not_say_which_part_was_wrong(anon, username, password):
    response = anon.post("/api/login", json={"username": username, "password": password})
    assert response.status_code == 401
    assert response.json()["detail"] == "Wrong username or password"


def test_me_needs_a_token(anon):
    assert anon.get("/api/me").status_code == 401


def test_logout_invalidates_the_token(anon):
    token = anon.post("/api/login", json={"username": USER, "password": PASSWORD}).json()["token"]
    assert anon.post("/api/logout", headers=bearer(token)).json() == {"status": "logged out"}
    assert anon.get("/api/me", headers=bearer(token)).status_code == 401


def test_logout_without_a_token_is_401(anon):
    assert anon.post("/api/logout").status_code == 401


# ------------------------------------------------------------- event loop


@pytest.mark.parametrize("endpoint", [client.sign_up, client.log_in, client.log_out, client.current_user])
def test_blocking_auth_work_runs_in_the_threadpool(endpoint):
    """Password hashing and database calls block, so these must be plain def.

    FastAPI runs a plain def endpoint or dependency in its threadpool; an async def
    one would run on the event loop and stall every other request while it hashes.
    """
    assert not inspect.iscoroutinefunction(endpoint)


# ------------------------------------------------------------- production hardening


def test_token_responses_are_never_cached(anon):
    login = anon.post("/api/login", json={"username": USER, "password": PASSWORD})
    signup = anon.post("/api/signup", json=NEW)
    for response in (login, signup):
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["pragma"] == "no-cache"


def test_login_trims_the_username(anon):
    response = anon.post("/api/login", json={"username": f"  {USER} ", "password": PASSWORD})
    assert response.status_code == 200
    assert response.json()["username"] == USER


@pytest.mark.parametrize("field, size", [("username", client.MAX_LOGIN_USERNAME_LENGTH + 1),
                                         ("password", client.MAX_PASSWORD_LENGTH + 1)])
def test_oversized_login_fields_are_rejected_before_any_work(anon, monkeypatch, field, size):
    monkeypatch.setattr(auth, "login", lambda *args: pytest.fail("must not reach auth.login"))
    response = anon.post("/api/login", json={"username": USER, "password": PASSWORD, field: "x" * size})
    assert response.status_code == 422


@pytest.mark.parametrize("field, size", [("password", client.MAX_PASSWORD_LENGTH + 1),
                                         ("first_name", client.MAX_NAME_LENGTH + 1),
                                         ("last_name", client.MAX_NAME_LENGTH + 1),
                                         ("email", client.MAX_EMAIL_LENGTH + 1)])
def test_oversized_signup_fields_are_rejected_and_create_nothing(anon, field, size):
    response = anon.post("/api/signup", json={**NEW, field: "x" * size})
    assert response.status_code == 422
    assert anon.post("/api/login", json={"username": "ada", "password": "long-enough"}).status_code == 401


def test_the_longest_allowed_values_are_accepted(anon):
    email = "a" * (client.MAX_EMAIL_LENGTH - len("@example.com")) + "@example.com"
    response = anon.post("/api/signup", json={**NEW, "first_name": "A" * client.MAX_NAME_LENGTH, "email": email,
                                              "password": "p" * client.MAX_PASSWORD_LENGTH})
    assert response.status_code == 201


def test_signup_with_a_lookalike_username_is_409(anon):
    response = anon.post("/api/signup", json={**NEW, "username": USER.upper()})
    assert response.status_code == 409
    assert response.json()["detail"] == "That username is already taken"


def test_too_many_failed_logins_answer_429_with_retry_after(anon, monkeypatch):
    monkeypatch.setattr(auth, "LOGIN_MAX_FAILURES", 2)
    for _ in range(2):
        assert anon.post("/api/login", json={"username": USER, "password": "wrong"}).status_code == 401
    response = anon.post("/api/login", json={"username": USER, "password": PASSWORD})
    assert response.status_code == 429
    assert response.json()["detail"] == "Too many failed sign-in attempts. Try again in 15 minutes."
    assert 0 < int(response.headers["retry-after"]) <= 15 * 60


def test_too_many_signups_answer_429_with_retry_after(anon, monkeypatch):
    monkeypatch.setenv("SIGNUP_LIMIT_PER_HOUR", "1")
    assert anon.post("/api/signup", json=NEW).status_code == 201
    response = anon.post("/api/signup", json={**NEW, "username": "grace"})
    assert response.status_code == 429
    assert response.json()["detail"].startswith("Too many sign-ups right now.")
    assert int(response.headers["retry-after"]) > 0
    assert anon.post("/api/login", json={"username": "grace", "password": "long-enough"}).status_code == 401


def test_signup_still_answers_422_if_the_rollback_fails(anon, monkeypatch, caplog):
    def broken_delete(username):
        raise psycopg.OperationalError("connection lost")
    monkeypatch.setattr(auth, "delete_user", broken_delete)
    response = anon.post("/api/signup", json={**NEW, "email": "not-an-email"})
    assert response.status_code == 422
    assert "could not be removed" in caplog.text


@pytest.mark.parametrize("seconds, expected", [(1, "1 minute."), (60, "1 minute."), (61, "2 minutes.")])
def test_the_429_message_rounds_minutes_up(seconds, expected):
    exc = client.too_many_attempts(auth.TooManyAttempts(seconds), "tries")
    assert exc.detail == f"Too many tries. Try again in {expected}"
    assert exc.headers == {"Retry-After": str(seconds)}
