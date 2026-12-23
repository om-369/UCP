"""Request location detection used to prefill a buyer's market and address."""

import ipaddress
import logging
import os
from pathlib import Path

import geoip2.database
from babel.numbers import get_territory_currencies
from dotenv import load_dotenv
from fastapi import Request
from geoip2.errors import AddressNotFoundError

# Load GEOIP_DB_PATH from the backend .env even when this module is imported before
# client.py has initialized its other environment-dependent settings.
load_dotenv()

logger = logging.getLogger("ucp-client")
BASE_DIR = Path(__file__).resolve().parent
_raw_db_path = Path(os.getenv("GEOIP_DB_PATH", "data/GeoLite2-City.mmdb"))
GEOIP_DB_PATH = _raw_db_path if _raw_db_path.is_absolute() else BASE_DIR / _raw_db_path

try:
    _geo_reader: geoip2.database.Reader | None = (
        geoip2.database.Reader(str(GEOIP_DB_PATH)) if GEOIP_DB_PATH.exists() else None
    )
    if _geo_reader is None:
        logger.warning("Geolocation unavailable: GeoLite2 database not found at %s", GEOIP_DB_PATH)
except Exception as exc:
    logger.warning("Geolocation unavailable: failed to open GeoLite2 database (%s)", type(exc).__name__)
    _geo_reader = None


def _forwarded_client_ip(request: Request) -> str | None:
    """Get the rightmost public IP from X-Forwarded-For."""
    forwarded_values = request.headers.getlist("x-forwarded-for")
    forwarded_for = ",".join(forwarded_values)
    if not forwarded_for:
        logger.info("Geolocation skipped: X-Forwarded-For header is missing")
        return None

    # Heroku appends the connecting client IP to the right side of this header.
    candidate = forwarded_for.rsplit(",", 1)[-1].strip()
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        logger.warning("Geolocation skipped: rightmost X-Forwarded-For value is not a valid IP")
        return None

    if not address.is_global:
        logger.info(
            "Geolocation skipped: forwarded address is not globally routable (IPv%s)",
            address.version,
        )
        return None

    logger.info("Geolocation accepted forwarded client IP (IPv%s)", address.version)
    return str(address)


def _browser_language(request: Request) -> str:
    accept_language = request.headers.get("accept-language", "")
    language = accept_language.split(",", 1)[0].split(";", 1)[0].strip()
    return language if language and language != "*" else "en"


def _currency_for_country(country_code: str) -> str:
    if not country_code:
        return ""
    try:
        currencies = get_territory_currencies(country_code)
    except Exception:
        return ""
    return currencies[0].strip().upper() if currencies else ""


async def _lookup_location(client_ip: str, language: str) -> dict[str, str]:
    location = {
        "city": "",
        "country": "",
        "preferred_currency": "",
        "language": language,
        "region": "",
        "postal_code": "",
    }

    if _geo_reader is None:
        logger.warning("Geolocation unavailable: GeoLite2 reader is not initialized")
        return location

    logger.info("Local GeoIP lookup started")
    try:
        record = _geo_reader.city(client_ip)
    except AddressNotFoundError:
        logger.info("Local GeoIP lookup: IP address not found in GeoLite2 database")
        return location
    except ValueError:
        logger.warning("Local GeoIP lookup skipped: invalid IP address format")
        return location
    except Exception as exc:
        logger.warning("Local GeoIP lookup failed (%s)", type(exc).__name__)
        return location

    city_names = record.city.names or {}
    subdivisions = [
        {"iso_code": subdivision.iso_code, "name": subdivision.name}
        for subdivision in record.subdivisions
    ]
    postal_code = record.postal.code

    logger.info(
        "GeoIP2 fields (city_names=%r, country_iso_code=%r, subdivisions=%r, postal_code=%r)",
        city_names,
        record.country.iso_code,
        subdivisions,
        postal_code,
    )

    country = record.country.iso_code
    if isinstance(country, str) and country.strip():
        location["country"] = country.strip().upper()
        location["preferred_currency"] = _currency_for_country(location["country"])

        city_en = city_names.get("en")
        if isinstance(city_en, str) and city_en.strip():
            location["city"] = city_en.strip()

        # City remains distinct from the subdivision because checkout uses city
        # as the delivery locality and region as the state/province.
        if record.subdivisions:
            subdivision = record.subdivisions[-1]
            subdivision_names = subdivision.names or {}
            region = subdivision_names.get("en") or subdivision.iso_code or ""
            if isinstance(region, str) and region.strip():
                location["region"] = region.strip()

        if isinstance(postal_code, str) and postal_code.strip():
            location["postal_code"] = postal_code.strip()

    logger.info(
        "Geolocation lookup complete (city=%r, country=%r, currency=%r, region=%r, postal_code=%r)",
        location["city"],
        location["country"],
        location["preferred_currency"],
        location["region"],
        location["postal_code"],
    )
    return location
