"""Accounts and login for the shopping client: accounts live in the database, one profile each.

The app_user table is the single source of truth for who can sign in, and an
account already in it is never overwritten - the database always wins over
configuration.

Accounts are created by create_user(), whether from the sign-up endpoint or from
DEMO_USER and DEMO_PASSWORD in .env the first time the server starts. The .env
account is a bootstrap, not a second source of truth: changing those values later
does not touch an account that already exists. A username that differs from an
existing one only in case ("Ada" next to "ada") counts as taken.

Passwords are stored as a salted PBKDF2 hash, never in plain text. Logging in
returns a token; only its SHA-256 hash is stored, in app_user_tokens, so tokens
survive a restart and are shared by every worker. A token expires after
SESSION_TTL or when its user logs out.

Guessing is throttled in the database, so the limits hold across workers and
restarts: after LOGIN_MAX_FAILURES wrong passwords for one username within
LOGIN_FAILURE_WINDOW, login() refuses that username without checking the password
until the window has passed, and reserve_signup() caps new accounts app-wide at
SIGNUP_LIMIT_PER_HOUR (default 100). Both raise TooManyAttempts.

Every function here is synchronous (blocking database calls and a deliberately
slow password hash), so endpoints that call them are plain def: FastAPI runs them
in its threadpool instead of blocking the event loop.
"""

import hashlib
import logging
import math
import os
import secrets
from datetime import timedelta

import db

logger = logging.getLogger("ucp-client")

_HASH_ROUNDS = 200_000
SESSION_TTL = timedelta(days=5)

LOGIN_MAX_FAILURES = 10
LOGIN_FAILURE_WINDOW = timedelta(minutes=15)
SIGNUP_WINDOW = timedelta(hours=1)
_DEFAULT_SIGNUP_LIMIT = 100
# Attempts older than every window can no longer count, so they are deleted.
_ATTEMPT_RETENTION = max(LOGIN_FAILURE_WINDOW, SIGNUP_WINDOW)


class TooManyAttempts(Exception):
    """Refused by a rate limit; retry_after is how many seconds until it lifts."""

    def __init__(self, retry_after: int):
        super().__init__(f"Too many attempts; retry in {retry_after}s")
        self.retry_after = retry_after


def _seconds(value) -> int:
    """Whole seconds until a limit lifts, never less than 1."""
    return max(1, math.ceil(float(value or 0)))


def _hash_password(password: str, salt: str) -> str:
    """Derive the stored hash for a password. Same salt and password always give the same hash."""
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), _HASH_ROUNDS).hex()

def _token_hash(token: str):
    return hashlib.sha256(token.encode()).hexdigest()


def create_user(username: str, password: str) -> bool:
    """Add an account, returning False if the username is already taken.

    The single place an account is created. The .env bootstrap and the sign-up
    endpoint both call it, so there is one code path to trust. A name that matches
    an existing one ignoring case is taken too; the advisory lock makes that check
    and the insert one step, so two sign-ups for "Ada" and "ada" cannot both win.
    """
    salt = secrets.token_hex(16)
    password_hash = _hash_password(password, salt)    # slow: done before borrowing a connection
    with db.connect() as conn:
        # A statement of its own: the check below must take its snapshot after the
        # lock is held, or it could miss a lookalike committed while it waited.
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(lower(%s)))", (username,))
        result = conn.execute(
            """INSERT INTO app_user (username, password_salt, password_hash)
               SELECT %(username)s, %(salt)s, %(hash)s
               WHERE NOT EXISTS (SELECT 1 FROM app_user WHERE lower(username) = lower(%(username)s))
               ON CONFLICT (username) DO NOTHING""",
            {"username": username, "salt": salt, "hash": password_hash},
        )
    return result.rowcount == 1


def init_auth() -> None:
    """Create the user table, then the .env account if it is not there yet."""
    with db.connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS app_user (
                username       TEXT PRIMARY KEY,
                password_salt  TEXT NOT NULL,
                password_hash  TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS app_user_tokens (
                token_hash TEXT PRIMARY KEY,
                username TEXT NOT NULL REFERENCES app_user(username) ON DELETE CASCADE,
                expires_at TIMESTAMPTZ NOT NULL
            )
        """)

        # Failed logins and sign-ups, counted by the rate limits. Not tied to
        # app_user: guesses at usernames that do not exist count too.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS auth_attempt (
                kind TEXT NOT NULL,
                key  TEXT NOT NULL,
                at   TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)

        # Every login deletes expired tokens, deleting a user cascades to its
        # tokens, and sign-up looks names up ignoring case: none of these should
        # scan a whole table as it grows.
        conn.execute("CREATE INDEX IF NOT EXISTS app_user_tokens_expires_at ON app_user_tokens (expires_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS app_user_tokens_username ON app_user_tokens (username)")
        conn.execute("CREATE INDEX IF NOT EXISTS app_user_lower_username ON app_user (lower(username))")
        conn.execute("CREATE INDEX IF NOT EXISTS auth_attempt_lookup ON auth_attempt (kind, key, at)")
        conn.execute("CREATE INDEX IF NOT EXISTS auth_attempt_at ON auth_attempt (at)")

    username = os.environ.get("DEMO_USER")
    password = os.environ.get("DEMO_PASSWORD")
    if not username or not password:
        logger.warning("No DEMO_USER / DEMO_PASSWORD in .env: no account was created, so nobody can log in.")
        return
    if create_user(username, password):
        logger.info(f"Created the account {username!r} from .env")
    else:
        # Deliberate: the database wins, so a password changed in the app is never
        # reset by a restart. Drop the row to re-create the account from .env.
        logger.info(f"Account {username!r} already exists; .env left it unchanged")


def login(username: str, password: str) -> str | None:
    """Check the credentials and return a new token, or None if they do not match.

    Raises TooManyAttempts once this username has had LOGIN_MAX_FAILURES wrong
    passwords within LOGIN_FAILURE_WINDOW. The password is not even checked then,
    so the right one does not get through either, and no hashing time is spent.
    """
    with db.read() as conn:
        # One round trip: the account (if any) and its recent failures.
        row = conn.execute(
            """SELECT u.password_salt, u.password_hash, f.failures,
                      extract(epoch FROM f.oldest + %(window)s - now()) AS retry_after
               FROM (SELECT count(*) AS failures, min(at) AS oldest FROM auth_attempt
                     WHERE kind = 'login' AND key = %(username)s AND at > now() - %(window)s) f
               LEFT JOIN app_user u ON u.username = %(username)s""",
            {"username": username, "window": LOGIN_FAILURE_WINDOW},
        ).fetchone()
    if row["failures"] >= LOGIN_MAX_FAILURES:
        raise TooManyAttempts(_seconds(row["retry_after"]))

    # Hash even when the user does not exist, so a wrong username and a wrong
    # password take the same time and neither can be told apart from outside.
    # Failures are recorded either way, so the limit does not tell them apart either.
    salt = row["password_salt"] or secrets.token_hex(16)
    expected = row["password_hash"] or ""
    if not secrets.compare_digest(_hash_password(password, salt), expected):
        _record_attempt("login", username)
        return None
    return issue_token(username)


def _record_attempt(kind: str, key: str) -> None:
    """Count one attempt, dropping those too old to count, in a single statement."""
    with db.connect() as conn:
        conn.execute(
            """WITH cleanup AS (DELETE FROM auth_attempt WHERE at < now() - %(retention)s)
               INSERT INTO auth_attempt (kind, key) VALUES (%(kind)s, %(key)s)""",
            {"retention": _ATTEMPT_RETENTION, "kind": kind, "key": key},
        )


def signup_limit() -> int:
    """New accounts allowed per hour across the app: SIGNUP_LIMIT_PER_HOUR in .env, default 100."""
    value = os.environ.get("SIGNUP_LIMIT_PER_HOUR", "")
    try:
        return int(value) if value else _DEFAULT_SIGNUP_LIMIT
    except ValueError:
        logger.warning(f"SIGNUP_LIMIT_PER_HOUR={value!r} is not a number; using {_DEFAULT_SIGNUP_LIMIT}")
        return _DEFAULT_SIGNUP_LIMIT


def reserve_signup() -> None:
    """Count one sign-up against the hourly limit, or raise TooManyAttempts if it is used up.

    Call before create_user(), so a flood of sign-ups is refused before any hashing.
    Count, cleanup and reservation are one statement with no lock, so concurrent
    sign-ups never queue behind each other. The price is that sign-ups arriving at
    the very same moment can overshoot the cap by a few, which is fine for a limit
    meant to stop floods, not to count exactly.
    """
    with db.connect() as conn:
        row = conn.execute(
            """WITH recent AS (
                   SELECT count(*) AS n, min(at) AS oldest FROM auth_attempt
                   WHERE kind = 'signup' AND at > now() - %(window)s),
               cleanup AS (DELETE FROM auth_attempt WHERE at < now() - %(retention)s),
               reserved AS (
                   INSERT INTO auth_attempt (kind, key) SELECT 'signup', '' FROM recent WHERE n < %(limit)s
                   RETURNING 1)
               SELECT (SELECT count(*) FROM reserved) AS reserved,
                      extract(epoch FROM oldest + %(window)s - now()) AS retry_after
               FROM recent""",
            {"window": SIGNUP_WINDOW, "retention": _ATTEMPT_RETENTION, "limit": signup_limit()},
        ).fetchone()
    if not row["reserved"]:
        raise TooManyAttempts(_seconds(row["retry_after"]))


def issue_token(username: str) -> str:
    """Start a session for an account whose password has already been checked.

    Used by login() and by sign-up, which has just set the password, so the slow
    hash is not paid twice. Also clears out expired tokens, and this user's failed
    logins: a successful login starts the count again.
    """
    token = secrets.token_urlsafe(32)
    with db.connect() as conn:
        # One statement, so the cleanup costs no extra round trips to the database.
        conn.execute(
            """WITH expired AS (DELETE FROM app_user_tokens WHERE expires_at < now()),
                    failures AS (DELETE FROM auth_attempt WHERE kind = 'login' AND key = %(username)s)
               INSERT INTO app_user_tokens (token_hash, username, expires_at)
               VALUES (%(token_hash)s, %(username)s, now() + %(ttl)s)""",
            {"token_hash": _token_hash(token), "username": username, "ttl": SESSION_TTL},
        )
    return token


def delete_user(username: str) -> None:
    """Remove an account; its tokens and buyer profile go with it (ON DELETE CASCADE)."""
    with db.connect() as conn:
        conn.execute("DELETE FROM app_user WHERE username = %s", (username,))


def username_for(token: str) -> str | None:
    """The logged-in user for a token, or None if the token is unknown or logged out."""
    with db.read() as conn:
        row = conn.execute(
            "SELECT username FROM app_user_tokens WHERE token_hash = %s AND expires_at > now()", (_token_hash(token),)
        ).fetchone()
    return row["username"] if row else None


def logout(token: str) -> None:
    """Invalidate a token. Logging out twice is not an error."""
    with db.connect() as conn:
        conn.execute("DELETE FROM app_user_tokens WHERE token_hash = %s", (_token_hash(token),))


def logout_all() -> None:
    """Invalidate every token at once."""
    with db.connect() as conn:
        conn.execute("DELETE FROM app_user_tokens")
