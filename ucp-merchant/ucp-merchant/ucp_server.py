import json
import pathlib
from http.client import HTTPException
from typing import Annotated

from fastapi import FastAPI, Request, Response, HTTPException, Body, Depends
from ucp_sdk.models.schemas.capability import ResponseSchema
from ucp_sdk.models.schemas.shopping.catalog_search import SearchResponse, SearchRequest
from ucp_sdk.models.schemas.ucp import ResponseCatalogSchema
from fastapi.middleware.cors import CORSMiddleware

import config
import dependencies
from mcp_server import mcp_app

# Import UCP SDK models
from ucp_sdk.models.schemas.shopping.catalog_lookup import (
    LookupRequest,
    LookupResponse,
    Product,
    Variant
)

SERVER_VERSION = config.get_server_version()

app = FastAPI(lifespan=mcp_app.lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_headers=["*"],
    allow_methods=["*"],
)

PROFILE_CACHE_CONTROL = "public, max-age=3600"
PROFILE_PATH = pathlib.Path(__file__).parent /  "discovery_profile.json"


# discovery
@app.get("/.well-known/ucp")
async def get_merchant_profile(request: Request, response: Response):
    """Discover merchant capabilities."""
    response.headers["Cache-Control"] = PROFILE_CACHE_CONTROL

    try:
        with PROFILE_PATH.open(encoding="utf-8") as f:
            template = f.read()
    except FileNotFoundError:
        # Return minimal profile if file not found
        return {
            "ucp": {
                "version": "2026-08-25",
                "capabilities": {
                    "dev.ucp.shopping.catalog.lookup": [
                        {
                            "version": "2026-08-25",
                            "description": "Look up products by ID",
                            "endpoint": "/catalog/lookup",
                            "method": "POST",
                        }
                    ],
                    "dev.ucp.shopping.catalog.product": [
                        {
                            "version": "2026-08-25",
                            "description": "Get product details",
                            "endpoint": "/catalog/product",
                            "method": "POST",
                        }
                    ],
                },
            },
        }

    # host = request.url.hostname or ""
    # forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower()
    # if host.lower().endswith(".run.app"):
    #     scheme = "https"
    # elif forwarded_proto in {"http", "https"}:
    #     scheme = forwarded_proto
    # else:
    #     scheme = request.url.scheme
    # base_url = f"{scheme}://{request.url.netloc}"

    # profile_json = template.replace("{{ENDPOINT}}", base_url)

    profile_data = json.loads(profile_json)

    # Ensure proper structure
    ucp = profile_data.setdefault("ucp", {})
    ucp.setdefault("payment_handlers", [])

    return profile_data


@app.post("/catalog/search")
async def product_search(
        search_req: Annotated[
            SearchRequest,
            Body(...),
        ],
        common_headers: Annotated[
            dependencies.CommonHeaders, Depends(dependencies.common_headers)
        ],
) -> SearchResponse:
    query = search_req.query
    results = await dependencies.search_products_across_merchants(query)
    response = SearchResponse(
        ucp=ResponseCatalogSchema(
            version=SERVER_VERSION,
            capabilities={
                dependencies.get_required_capability("/catalog/search"): [ResponseSchema(version=SERVER_VERSION)],
            }
        ),
        products=results,
    )
    return response


# TODO: Not implemented in a UCP compliant manner
@app.post("/catalog/product")
async def product_lookup(request: Request) -> dict:
    """Get a single product by ID."""
    pass


# TODO: Not implemented in a UCP compliant manner
@app.post("/catalog/lookup")
async def products_lookup(request: Request) -> dict:
    """Look up multiple products or search."""
    pass

app.mount("/ucpmcp", mcp_app)