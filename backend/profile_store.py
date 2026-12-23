"""PostgreSQL persistence for the buyer profile: one record per logged-in user.

Schema version 2: buyer information, market/language preferences and a saved
delivery address (version 1 had no address).
The table is created automatically when init_db() is called at startup, and a
user's empty profile appears the first time it is read.

Every function takes the username that owns the profile, so one user never sees
or overwrites another's details. Who that user is comes from auth.py; this module
only trusts the name it is given.

The address is where orders are delivered; the market fields are only hints sent
to stores for pricing and availability. Both have a country, region and postal
code, so the address columns carry a ship_ prefix and the two never collide.

Timestamps are stored as ISO 8601 UTC strings (ending in 'Z').
"""

import logging
import re
from datetime import datetime, timezone

import psycopg

import db

logger = logging.getLogger("ucp-client")

SCHEMA_VERSION = 2

# Accepted field names per section. Used to reject unknown keys.
BUYER_FIELDS = frozenset({"first_name", "last_name", "email", "phone"})
MARKET_FIELDS = frozenset({"country", "preferred_currency", "language", "region", "postal_code"})
# The saved delivery address: profile field name -> database column.
ADDRESS_COLUMNS = {
    "street_address": "ship_street_address",
    "city": "ship_city",
    "region": "ship_region",
    "postal_code": "ship_postal_code",
    "country": "ship_country",
}
ADDRESS_FIELDS = frozenset(ADDRESS_COLUMNS)
# Longest value accepted for each address field.
ADDRESS_MAX_LENGTH = {"street_address": 200, "city": 100, "region": 100, "postal_code": 20, "country": 3}

# Validation patterns
_PHONE_RE = re.compile(r"^\+?[\d\s\-().]{6,20}$")
_COUNTRY_RE = re.compile(r"^[A-Z]{2,3}$")          # ISO 3166-1 alpha-2 or alpha-3
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")            # ISO 4217
_LANGUAGE_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")  # BCP 47 subset


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _drop_shared_table(conn: psycopg.Connection) -> None:
    """Remove the pre-login table, which held one profile shared by everyone at id = 1.

    That single row has no owner, so there is nothing to carry over: each user
    now starts with an empty profile of their own. Runs once; after the table has
    been rebuilt with a username column there is nothing left to match.
    """
    shared = conn.execute(
        """SELECT 1 FROM information_schema.columns
           WHERE table_schema = %s AND table_name = 'buyer_profile' AND column_name = 'id'""",
        (db.SCHEMA,),
    ).fetchone()
    if shared:
        conn.execute("DROP TABLE buyer_profile")
        logger.info("Replaced the old shared buyer profile with per-user profiles")


def init_db() -> None:
    """Create the profile table. Call after auth.init_auth(), which creates app_user.

    Safe to call on every startup: existing profiles are never overwritten.
    Future schema changes should add an explicit migration here rather than
    altering this function, so the upgrade path stays visible and deliberate.
    """
    with db.connect() as conn:
        _drop_shared_table(conn)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS buyer_profile (
                username            TEXT PRIMARY KEY REFERENCES app_user(username) ON DELETE CASCADE,
                schema_version      INTEGER NOT NULL DEFAULT 1,
                first_name          TEXT,
                last_name           TEXT,
                email               TEXT,
                phone               TEXT,
                country             TEXT,
                preferred_currency  TEXT,
                language            TEXT,
                region              TEXT,
                postal_code         TEXT,
                updated_at          TEXT NOT NULL
            )
        """)
        _add_address_columns(conn)


def _add_address_columns(conn: psycopg.Connection) -> None:
    """Migration to schema version 2: the saved delivery address.

    Nullable columns added in place, so existing profiles keep every value and
    simply have no address yet. Safe to run on every startup.
    """
    for column in ADDRESS_COLUMNS.values():
        conn.execute(f"ALTER TABLE buyer_profile ADD COLUMN IF NOT EXISTS {column} TEXT")  # noqa: S608 - fixed names
    conn.execute("UPDATE buyer_profile SET schema_version = %s WHERE schema_version < %s",
                 (SCHEMA_VERSION, SCHEMA_VERSION))


def _create_if_absent(conn: psycopg.Connection, username: str) -> None:
    """Give this user an empty profile if they do not have one yet."""
    conn.execute(
        """INSERT INTO buyer_profile (username, schema_version, updated_at) VALUES (%s, %s, %s)
           ON CONFLICT (username) DO NOTHING""",
        (username, SCHEMA_VERSION, _now()),
    )


def _row_to_dict(r: dict) -> dict:
    return {
        "username": r["username"],
        "schema_version": r["schema_version"],
        "buyer": {
            "first_name": r["first_name"],
            "last_name": r["last_name"],
            "email": r["email"],
            "phone": r["phone"],
        },
        "market": {
            "country": r["country"],
            "preferred_currency": r["preferred_currency"],
            "language": r["language"],
            "region": r["region"],
            "postal_code": r["postal_code"],
        },
        "address": {field: r[column] for field, column in ADDRESS_COLUMNS.items()},
        "updated_at": r["updated_at"],
    }


def _select(conn: psycopg.Connection, username: str) -> dict | None:
    return conn.execute("SELECT * FROM buyer_profile WHERE username = %s", (username,)).fetchone()


def get_profile(username: str) -> dict:
    """Return this user's profile as a structured dict, empty on first use.

    The usual path is one SELECT in one round trip. Only a user's very first read
    writes, creating the empty profile in a transaction of its own.
    """
    with db.read() as conn:
        row = _select(conn, username)
    if row is None:
        with db.connect() as conn:
            _create_if_absent(conn, username)
            row = _select(conn, username)
    return _row_to_dict(row)


def _looks_like_email(value: str) -> bool:
    """name@domain.tld with no spaces: one @, something before it, and a dot inside the domain.

    Plain string checks instead of a regular expression, so a long hostile value cannot
    make validation slow (backtracking). Accepts what the earlier pattern accepted, except
    a value ending in a newline, which that pattern let through by mistake.
    """
    if any(char.isspace() for char in value) or value.count("@") != 1:
        return False
    local, domain = value.split("@")
    return bool(local) and "." in domain[1:-1]


def _validate(buyer: dict, market: dict, address: dict | None = None) -> list[str]:
    errors: list[str] = []
    for name, value in (address or {}).items():
        if value is None:
            continue
        if not isinstance(value, str) or not value.strip():
            errors.append(f"address.{name}: leave it out or give a value")
        elif len(value) > ADDRESS_MAX_LENGTH[name]:
            errors.append(f"address.{name}: at most {ADDRESS_MAX_LENGTH[name]} characters")
        elif name == "country" and not _COUNTRY_RE.match(value.strip().upper()):
            errors.append("address.country: use a 2-letter ISO 3166-1 alpha-2 code (e.g. US, IN, GB)")
    if "email" in buyer and buyer["email"] is not None:
        if not _looks_like_email(buyer["email"]):
            errors.append("email: invalid format")
    if "phone" in buyer and buyer["phone"] is not None:
        if not _PHONE_RE.match(str(buyer["phone"])):
            errors.append("phone: invalid format (use digits, spaces, hyphens, parentheses, or leading +)")
    if "country" in market and market["country"] is not None:
        if not _COUNTRY_RE.match(str(market["country"]).upper()):
            errors.append("country: use a 2-letter ISO 3166-1 alpha-2 code (e.g. US, IN, GB)")
    if "preferred_currency" in market and market["preferred_currency"] is not None:
        if not _CURRENCY_RE.match(str(market["preferred_currency"]).upper()):
            errors.append("preferred_currency: use a 3-letter ISO 4217 code (e.g. USD, INR, GBP)")
    if "language" in market and market["language"] is not None:
        if not _LANGUAGE_RE.match(str(market["language"])):
            errors.append("language: use a BCP 47 tag (e.g. en, en-US, en-IN, fr-CA)")
    return errors


def update_profile(username: str, buyer: dict | None = None, market: dict | None = None,
                   address: dict | None = None) -> dict:
    """Partial update of one user's profile: only fields present in buyer/market/address change.

    Semantics:
    - A key present with a non-None value sets that field.
    - A key present with None clears (nulls) that field.
    - A key absent from the dict leaves the stored value unchanged.

    Raises ValueError for unknown field names or invalid values.
    Returns the user's complete updated profile.
    """
    buyer = buyer or {}
    market = market or {}
    address = address or {}

    unknown_buyer = set(buyer) - BUYER_FIELDS
    unknown_market = set(market) - MARKET_FIELDS
    unknown_address = {f"address.{name}" for name in set(address) - ADDRESS_FIELDS}
    if unknown_buyer or unknown_market or unknown_address:
        raise ValueError(f"Unknown fields: {', '.join(sorted(unknown_buyer | unknown_market | unknown_address))}")

    errors = _validate(buyer, market, address)
    if errors:
        raise ValueError("; ".join(errors))

    # Normalize to canonical casing before storing.
    if "country" in market and market["country"] is not None:
        market = {**market, "country": market["country"].upper()}
    if "preferred_currency" in market and market["preferred_currency"] is not None:
        market = {**market, "preferred_currency": market["preferred_currency"].upper()}

    # Address values are trimmed, the country upper-cased, and stored in their ship_ columns.
    address_columns = {ADDRESS_COLUMNS[name]: (value.strip().upper() if name == "country" else value.strip())
                       if value is not None else None
                       for name, value in address.items()}

    columns: dict = {**buyer, **market, **address_columns}
    if not columns:
        return get_profile(username)  # nothing to change

    columns["updated_at"] = _now()
    set_clause = ", ".join(f"{col} = %s" for col in columns)
    values = [*columns.values(), username]

    with db.connect() as conn:
        _create_if_absent(conn, username)
        conn.execute(f"UPDATE buyer_profile SET {set_clause} WHERE username = %s", values)  # noqa: S608
    return get_profile(username)
