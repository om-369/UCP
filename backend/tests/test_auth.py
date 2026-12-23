"""Accounts, passwords and tokens (auth.py), against a throwaway schema (conftest.py)."""
import logging
from datetime import timedelta

import pytest

import auth
import db
import profile_store
from conftest import OTHER_PASSWORD, OTHER_USER, PASSWORD, USER


def stored(username: str) -> dict | None:
    with db.read() as conn:
        return conn.execute("SELECT * FROM app_user WHERE username = %s", (username,)).fetchone()


def token_count(username: str) -> int:
    with db.read() as conn:
        return conn.execute(
            "SELECT count(*) AS n FROM app_user_tokens WHERE username = %s", (username,)
        ).fetchone()["n"]


def expire_tokens_of(username: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "UPDATE app_user_tokens SET expires_at = now() - interval '1 second' WHERE username = %s",
            (username,),
        )


# ------------------------------------------------------------- accounts


def test_create_user_stores_a_salted_hash_not_the_password():
    assert auth.create_user("ada", "long-enough")
    row = stored("ada")
    assert row["password_hash"] != "long-enough"
    assert row["password_hash"] == auth._hash_password("long-enough", row["password_salt"])


def test_the_same_password_gets_a_different_salt_per_account():
    auth.create_user("ada", "same-password")
    auth.create_user("bob", "same-password")
    assert stored("ada")["password_salt"] != stored("bob")["password_salt"]
    assert stored("ada")["password_hash"] != stored("bob")["password_hash"]


def test_create_user_refuses_a_taken_username_and_keeps_the_old_password():
    assert not auth.create_user(USER, "a-new-password")
    assert auth.login(USER, PASSWORD) is not None
    assert auth.login(USER, "a-new-password") is None


def test_delete_user_removes_the_account_its_tokens_and_its_profile():
    token = auth.login(USER, PASSWORD)
    profile_store.update_profile(USER, buyer={"first_name": "Alex"})

    auth.delete_user(USER)

    assert stored(USER) is None
    assert auth.username_for(token) is None
    with db.read() as conn:
        assert conn.execute("SELECT 1 FROM buyer_profile WHERE username = %s", (USER,)).fetchone() is None


def test_delete_user_leaves_other_accounts_alone():
    auth.delete_user(USER)
    assert stored(OTHER_USER) is not None


# ------------------------------------------------------------- .env bootstrap


def test_init_auth_creates_the_env_account(monkeypatch):
    monkeypatch.setenv("DEMO_USER", "bootstrap")
    monkeypatch.setenv("DEMO_PASSWORD", "from-env-file")
    auth.init_auth()
    assert auth.login("bootstrap", "from-env-file") is not None


def test_init_auth_never_overwrites_an_existing_account(monkeypatch):
    monkeypatch.setenv("DEMO_USER", USER)
    monkeypatch.setenv("DEMO_PASSWORD", "changed-in-env")
    auth.init_auth()
    assert auth.login(USER, PASSWORD) is not None
    assert auth.login(USER, "changed-in-env") is None


def test_init_auth_without_env_account_only_warns(caplog):
    with caplog.at_level(logging.WARNING, logger="ucp-client"):
        auth.init_auth()      # conftest removed DEMO_USER / DEMO_PASSWORD
    assert "nobody can log in" in caplog.text


# ------------------------------------------------------------- login and tokens


def test_login_returns_a_token_for_that_user():
    token = auth.login(USER, PASSWORD)
    assert token
    assert auth.username_for(token) == USER


def test_login_with_a_wrong_password_returns_none():
    assert auth.login(USER, "wrong-password") is None
    assert token_count(USER) == 0


def test_login_with_an_unknown_user_returns_none():
    assert auth.login("nobody", PASSWORD) is None


def test_only_the_hash_of_a_token_is_stored():
    token = auth.login(USER, PASSWORD)
    with db.read() as conn:
        hashes = [row["token_hash"] for row in conn.execute("SELECT token_hash FROM app_user_tokens")]
    assert token not in hashes
    assert auth._token_hash(token) in hashes


def test_each_login_gets_its_own_token():
    first, second = auth.login(USER, PASSWORD), auth.login(USER, PASSWORD)
    assert first != second
    assert auth.username_for(first) == auth.username_for(second) == USER


def test_issue_token_starts_a_session_without_a_password():
    token = auth.issue_token(USER)
    assert auth.username_for(token) == USER


def test_an_unknown_token_belongs_to_nobody():
    assert auth.username_for("not-a-real-token") is None


def test_an_expired_token_belongs_to_nobody():
    token = auth.login(USER, PASSWORD)
    expire_tokens_of(USER)
    assert auth.username_for(token) is None


def test_login_clears_out_expired_tokens():
    auth.login(USER, PASSWORD)
    expire_tokens_of(USER)
    auth.login(OTHER_USER, OTHER_PASSWORD)
    assert token_count(USER) == 0


def test_tokens_live_in_the_database_not_the_process():
    token = auth.login(USER, PASSWORD)
    db.close_pool()           # a fresh pool stands in for a restart or another worker
    assert auth.username_for(token) == USER


# ------------------------------------------------------------- logout


def test_logout_invalidates_only_that_token():
    kept, dropped = auth.login(USER, PASSWORD), auth.login(USER, PASSWORD)
    auth.logout(dropped)
    assert auth.username_for(dropped) is None
    assert auth.username_for(kept) == USER


def test_logging_out_twice_is_not_an_error():
    token = auth.login(USER, PASSWORD)
    auth.logout(token)
    auth.logout(token)
    assert auth.username_for(token) is None


def test_logout_all_invalidates_every_token():
    mine, theirs = auth.login(USER, PASSWORD), auth.login(OTHER_USER, OTHER_PASSWORD)
    auth.logout_all()
    assert auth.username_for(mine) is None
    assert auth.username_for(theirs) is None


# ------------------------------------------------------------- lookalike usernames


@pytest.mark.parametrize("lookalike", [USER.upper(), USER.capitalize()])
def test_a_username_differing_only_in_case_is_taken(lookalike):
    assert not auth.create_user(lookalike, "long-enough")
    assert stored(lookalike) is None


def test_the_env_account_is_not_duplicated_by_case(monkeypatch):
    monkeypatch.setenv("DEMO_USER", USER.upper())
    monkeypatch.setenv("DEMO_PASSWORD", "changed-in-env")
    auth.init_auth()
    assert stored(USER.upper()) is None


# ------------------------------------------------------------- indexes


def test_init_auth_indexes_the_columns_it_filters_on():
    with db.read() as conn:
        names = {row["indexname"] for row in conn.execute(
            "SELECT indexname FROM pg_indexes WHERE schemaname = %s", (db.SCHEMA,))}
    assert {"app_user_tokens_expires_at", "app_user_tokens_username", "app_user_lower_username",
            "auth_attempt_lookup", "auth_attempt_at"} <= names


def test_init_auth_can_run_again_on_an_existing_database():
    auth.init_auth()      # startup on every deploy: IF NOT EXISTS everywhere
    assert auth.login(USER, PASSWORD) is not None


# ------------------------------------------------------------- login limit


def fail_logins(username: str, times: int) -> None:
    for _ in range(times):
        assert auth.login(username, "wrong-password") is None


def age_attempts(by: timedelta) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE auth_attempt SET at = at - %s", (by,))


@pytest.fixture
def three_failures_allowed(monkeypatch):
    monkeypatch.setattr(auth, "LOGIN_MAX_FAILURES", 3)


@pytest.mark.usefixtures("three_failures_allowed")
def test_too_many_failures_lock_the_username_even_for_the_right_password():
    fail_logins(USER, 3)
    with pytest.raises(auth.TooManyAttempts) as refused:
        auth.login(USER, PASSWORD)
    assert 0 < refused.value.retry_after <= auth.LOGIN_FAILURE_WINDOW.total_seconds()


@pytest.mark.usefixtures("three_failures_allowed")
def test_failures_below_the_limit_still_allow_the_right_password():
    fail_logins(USER, 2)
    assert auth.login(USER, PASSWORD) is not None


@pytest.mark.usefixtures("three_failures_allowed")
def test_unknown_usernames_are_limited_the_same_way():
    # Otherwise the 429 would tell which accounts exist.
    fail_logins("nobody", 3)
    with pytest.raises(auth.TooManyAttempts):
        auth.login("nobody", "wrong-password")


@pytest.mark.usefixtures("three_failures_allowed")
def test_the_limit_is_per_username():
    fail_logins(USER, 3)
    assert auth.login(OTHER_USER, OTHER_PASSWORD) is not None


@pytest.mark.usefixtures("three_failures_allowed")
def test_the_limit_lifts_after_the_window():
    fail_logins(USER, 3)
    age_attempts(auth.LOGIN_FAILURE_WINDOW)
    assert auth.login(USER, PASSWORD) is not None


@pytest.mark.usefixtures("three_failures_allowed")
def test_a_successful_login_resets_the_count():
    fail_logins(USER, 2)
    auth.login(USER, PASSWORD)
    fail_logins(USER, 2)
    assert auth.login(USER, PASSWORD) is not None


@pytest.mark.usefixtures("three_failures_allowed")
def test_a_refused_login_is_not_counted_again():
    fail_logins(USER, 3)
    for _ in range(3):
        with pytest.raises(auth.TooManyAttempts):
            auth.login(USER, PASSWORD)
    with db.read() as conn:
        assert conn.execute("SELECT count(*) AS n FROM auth_attempt").fetchone()["n"] == 3


def test_attempts_older_than_every_window_are_deleted():
    fail_logins(USER, 1)
    age_attempts(timedelta(days=1))
    fail_logins(USER, 1)
    with db.read() as conn:
        assert conn.execute("SELECT count(*) AS n FROM auth_attempt").fetchone()["n"] == 1


# ------------------------------------------------------------- sign-up limit


def test_reserve_signup_refuses_once_the_hourly_limit_is_used(monkeypatch):
    monkeypatch.setenv("SIGNUP_LIMIT_PER_HOUR", "2")
    auth.reserve_signup()
    auth.reserve_signup()
    with pytest.raises(auth.TooManyAttempts) as refused:
        auth.reserve_signup()
    assert 0 < refused.value.retry_after <= auth.SIGNUP_WINDOW.total_seconds()


def test_the_signup_limit_lifts_after_an_hour(monkeypatch):
    monkeypatch.setenv("SIGNUP_LIMIT_PER_HOUR", "1")
    auth.reserve_signup()
    age_attempts(auth.SIGNUP_WINDOW)
    auth.reserve_signup()


def test_signup_limit_defaults_to_100():
    assert auth.signup_limit() == 100


def test_a_bad_signup_limit_falls_back_to_the_default(monkeypatch, caplog):
    monkeypatch.setenv("SIGNUP_LIMIT_PER_HOUR", "lots")
    with caplog.at_level(logging.WARNING, logger="ucp-client"):
        assert auth.signup_limit() == 100
    assert "SIGNUP_LIMIT_PER_HOUR" in caplog.text
