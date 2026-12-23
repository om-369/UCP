import asyncio

import geoip2.database
import pytest
from fastapi.testclient import TestClient
from geoip2.errors import AddressNotFoundError

import auth
import client
import location as location_module
from conftest import PASSWORD, USER


def authenticated_client():
    test_client = TestClient(client.app)
    token = auth.login(USER, PASSWORD)
    test_client.headers["Authorization"] = f"Bearer {token}"
    return test_client


def test_location_uses_real_geoip2_database(monkeypatch):
    """Look up a public IP using the project's actual GeoLite2 database."""
    database_path = location_module.GEOIP_DB_PATH
    assert database_path.is_file(), f"GeoIP2 database not found: {database_path}"

    # Open a fresh real Reader so this test verifies the configured mmdb file,
    # rather than a fake response or a Reader left over from application import.
    with geoip2.database.Reader(str(database_path)) as reader:
        record = reader.city("8.8.8.8")
        monkeypatch.setattr(location_module, "_geo_reader", reader)

        response = authenticated_client().get(
            "/api/auto-detect-location",
            headers={
                "X-Forwarded-For": "203.0.113.10, 8.8.8.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )

    assert response.status_code == 200
    detected_location = response.json()
    assert detected_location == {
        "city": record.city.names.get("en", "").strip(),
        "country": (record.country.iso_code or "").upper(),
        "preferred_currency": location_module._currency_for_country(
            (record.country.iso_code or "").upper()
        ),
        "language": "en-US",
        "region": record.city.names.get("en", "").strip(),
        "postal_code": (record.postal.code or "").strip(),
    }
    # This IP is present in the checked-in database and gives concrete values.
    assert detected_location["country"] == "US"
    assert detected_location["preferred_currency"] == "USD"


def test_location_skips_non_public_forwarded_ip(monkeypatch):
    def unexpected_lookup(ip):
        raise AssertionError("GeoIP2 lookup should not run for a private IP")

    monkeypatch.setattr(location_module, "_lookup_location", unexpected_lookup)
    response = authenticated_client().get(
        "/api/auto-detect-location",
        headers={"X-Forwarded-For": "127.0.0.1"},
    )

    assert response.status_code == 200
    assert response.json()["country"] == ""


def test_location_requires_authentication():
    response = TestClient(client.app).get("/api/auto-detect-location")

    assert response.status_code == 401


@pytest.mark.parametrize(
    "lookup_error",
    [
        AddressNotFoundError("IP address not found"),
        ValueError("invalid IP address"),
        RuntimeError("database read failed"),
    ],
)
def test_geoip_lookup_errors_return_empty_location(monkeypatch, lookup_error):
    class FailingReader:
        def city(self, ip):
            raise lookup_error

    monkeypatch.setattr(location_module, "_geo_reader", FailingReader())
    location_result = asyncio.run(location_module._lookup_location("8.8.8.8", "fr-CA"))

    assert location_result == {
        "city": "",
        "country": "",
        "preferred_currency": "",
        "language": "fr-CA",
        "region": "",
        "postal_code": "",
    }


def test_geoip_lookup_without_reader_returns_empty_location(monkeypatch):
    monkeypatch.setattr(location_module, "_geo_reader", None)

    location_result = asyncio.run(location_module._lookup_location("8.8.8.8", "en"))

    assert location_result == {
        "city": "",
        "country": "",
        "preferred_currency": "",
        "language": "en",
        "region": "",
        "postal_code": "",
    }
