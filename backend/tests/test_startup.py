"""The app's startup creates its tables, and shutdown closes what startup opened."""
from fastapi.testclient import TestClient

import client
import db
import http_client


def tables() -> set[str]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = %s", (db.SCHEMA,)
        ).fetchall()
    return {row["table_name"] for row in rows}


def test_startup_creates_tables_and_shutdown_closes_resources(monkeypatch):
    async def no_discovery(profile):          # keep the test off the network: no store calls
        pass
    monkeypatch.setattr(client.registry, "discover_all", no_discovery)

    with db.connect() as conn:
        conn.execute("DROP TABLE buyer_profile")   # startup must create it again (the init_db() regression)

    with TestClient(client.app) as api:            # `with` runs lifespan: startup now, shutdown on exit
        assert {"app_user", "app_user_tokens", "buyer_profile"} <= tables()
        assert api.get("/api/merchants").status_code == 200

    assert db._pool is None                        # shutdown closed the DB pool...
    assert http_client._client is None             # ...and the shared HTTP client
