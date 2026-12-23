"""
Merkle Clothing UCP Server - Provide UCP shopping capabilities for the Merkle clothing catalog

Usage:
  # Default (Merkle Clothing Store on port 8000)
  python ucp_server_multi.py

  # Custom name on port 9000
  python ucp_server_multi.py --name "Merkle Apparel" --port 9000
"""

import json
import pathlib
import argparse
import os
from typing import Annotated, Dict, Any

from fastapi import FastAPI, Request, Response, HTTPException, Body, Depends
from fastapi.middleware.cors import CORSMiddleware
from ucp_sdk.models.schemas.capability import ResponseSchema
from ucp_sdk.models.schemas.shopping.catalog_search import SearchResponse, SearchRequest
from ucp_sdk.models.schemas.ucp import ResponseCatalogSchema
from uvicorn import run

from ucp_sdk.models.schemas.common.types.description import Description
from ucp_sdk.models.schemas.common.types.media import Media
from ucp_sdk.models.schemas.shopping.catalog_lookup import Product, Variant
from ucp_sdk.models.schemas.common.types.price import Price
from ucp_sdk.models.schemas.common.types.price_range import PriceRange
from ucp_sdk.models.schemas.shopping.types.availability import Availability

import dependencies
import config

SERVER_VERSION = config.get_server_version()

# ============================================================================
# PRODUCT CATALOG - MERKLE CLOTHING
# ============================================================================

PRODUCTS = {
    "1": {
        "id": "1",
        "title": "Merkle Zip Jacket - Orange",
        "description": "A bright orange Merkle zip jacket with a comfortable hood and practical front pockets.",
        "price_in_minor_units": 12900,
        "currency": "USD",
        "stock": 18,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-jacket-orange.png",
    },
    "2": {
        "id": "2",
        "title": "Merkle Zip Jacket - Pink",
        "description": "A vivid pink zip jacket with a hood and an easy fit for everyday layering.",
        "price_in_minor_units": 14500,
        "currency": "USD",
        "stock": 12,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-jacket-pink.png",
    },
    "3": {
        "id": "3",
        "title": "Merkle Zip Jacket - Purple",
        "description": "A purple Merkle zip jacket with a hood, front pockets, and a relaxed everyday fit.",
        "price_in_minor_units": 13800,
        "currency": "USD",
        "stock": 9,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-jacket-purple.png",
    },
    "4": {
        "id": "4",
        "title": "Merkle Zip Jacket - Blue",
        "description": "A bold blue hooded jacket with a full zip and handy front pockets.",
        "price_in_minor_units": 15900,
        "currency": "USD",
        "stock": 7,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-jacket-blue.png",
    },
    "5": {
        "id": "5",
        "title": "Merkle Zip Jacket - Yellow",
        "description": "A bright yellow Merkle jacket with a hood and zip closure for lightweight coverage.",
        "price_in_minor_units": 11900,
        "currency": "USD",
        "stock": 15,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-jacket-yellow.png",
    },
    "6": {
        "id": "6",
        "title": "Core Pullover Hoodie - Black",
        "description": "A black Merkle pullover hoodie with a roomy hood and comfortable everyday fit.",
        "price_in_minor_units": 7400,
        "currency": "USD",
        "stock": 24,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-hoodie-black.png",
    },
    "7": {
        "id": "7",
        "title": "Merkle Pullover Hoodie - Orange",
        "description": "An orange Merkle pullover hoodie with a soft feel and relaxed fit.",
        "price_in_minor_units": 7400,
        "currency": "USD",
        "stock": 20,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-hoodie-orange.png",
    },
    "8": {
        "id": "8",
        "title": "Merkle Pullover Hoodie - Blue",
        "description": "A vivid blue Merkle pullover hoodie with a comfortable hood and soft finish.",
        "price_in_minor_units": 8200,
        "currency": "USD",
        "stock": 16,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-hoodie-blue.png",
    },
    "9": {
        "id": "9",
        "title": "Merkle Pullover Hoodie - Grey",
        "description": "A grey Merkle pullover hoodie made for easy layering and all-day comfort.",
        "price_in_minor_units": 7800,
        "currency": "USD",
        "stock": 11,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-hoodie-grey.png",
    },
    "10": {
        "id": "10",
        "title": "Merkle Pullover Hoodie - Red",
        "description": "A bright red Merkle pullover hoodie with a soft, comfortable everyday fit.",
        "price_in_minor_units": 7900,
        "currency": "USD",
        "stock": 14,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-hoodie-red.png",
    },
    "11": {
        "id": "11",
        "title": "Merkle Long-Sleeve Tee - Pink",
        "description": "A pink long-sleeve Merkle tee with a classic crew neck and comfortable fit.",
        "price_in_minor_units": 3800,
        "currency": "USD",
        "stock": 30,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-long-tee-pink.png",
    },
    "12": {
        "id": "12",
        "title": "Merkle Long-Sleeve Tee - Slate",
        "description": "A slate-grey long-sleeve Merkle tee with a clean crew neckline.",
        "price_in_minor_units": 3800,
        "currency": "USD",
        "stock": 25,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-long-tee-slate.png",
    },
    "13": {
        "id": "13",
        "title": "Merkle Long-Sleeve Tee - Green",
        "description": "A green long-sleeve Merkle tee with a simple design and easy everyday fit.",
        "price_in_minor_units": 4200,
        "currency": "USD",
        "stock": 22,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-long-tee-green.png",
    },
    "14": {
        "id": "14",
        "title": "Merkle Long-Sleeve Tee - White",
        "description": "A white long-sleeve Merkle tee with a classic crew neck and clean finish.",
        "price_in_minor_units": 4000,
        "currency": "USD",
        "stock": 19,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-long-tee-white.png",
    },
    "15": {
        "id": "15",
        "title": "Merkle Long-Sleeve Tee - Purple",
        "description": "A purple long-sleeve Merkle tee with a soft feel and standout color.",
        "price_in_minor_units": 4600,
        "currency": "USD",
        "stock": 13,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-long-tee-purple.png",
    },
    "16": {
        "id": "16",
        "title": "Merkle Logo Tee - White",
        "description": "A white Merkle logo T-shirt in soft cotton with a classic everyday fit.",
        "price_in_minor_units": 3200,
        "currency": "USD",
        "stock": 40,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-tee-white.png",
    },
    "17": {
        "id": "17",
        "title": "Merkle Logo Tee - Black",
        "description": "A black Merkle logo T-shirt in soft cotton with a classic everyday fit.",
        "price_in_minor_units": 3200,
        "currency": "USD",
        "stock": 35,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-tee-black.png",
    },
    "18": {
        "id": "18",
        "title": "Merkle Logo Tee - Red",
        "description": "A bright red Merkle logo T-shirt that adds a bold pop of color.",
        "price_in_minor_units": 3400,
        "currency": "USD",
        "stock": 28,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-tee-red.png",
    },
    "19": {
        "id": "19",
        "title": "Merkle Logo Tee - Green",
        "description": "A green Merkle logo T-shirt in soft cotton with a comfortable classic fit.",
        "price_in_minor_units": 3400,
        "currency": "USD",
        "stock": 21,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-tee-green.png",
    },
    "20": {
        "id": "20",
        "title": "Merkle Logo Tee - Brown",
        "description": "A brown Merkle logo T-shirt with a relaxed feel and understated color.",
        "price_in_minor_units": 3400,
        "currency": "USD",
        "stock": 17,
        "image_url": "https://raw.githubusercontent.com/varad-merkle/ucp-merchant/refs/heads/master/public/assets/products/merkle-tee-brown.png",
    },
}


# ============================================================================
# SERVER FACTORY
# ============================================================================

def create_app(merchant_type: str = "clothing", merchant_name: str = None) -> FastAPI:
    """
    Create a FastAPI app for the Merkle clothing catalog.

    Args:
        merchant_type: Ignored (kept for backward compatibility)
        merchant_name: Override merchant name (optional)

    Returns:
        Configured FastAPI app
    """

    PRODUCTS_DB = PRODUCTS
    MERCHANT_NAME = merchant_name or "Merkle Clothing Store"
    MERCHANT_DESCRIPTION = "Premium Merkle clothing and apparel"

    # Create app
    app = FastAPI(title=f"{MERCHANT_NAME} - UCP Service")

    # Add CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_headers=["*"],
        allow_methods=["*"],
    )

    # Constants
    PROFILE_CACHE_CONTROL = "public, max-age=3600"
    PROFILE_PATH = pathlib.Path(__file__).parent / "discovery_profile.json"

    # ========================================================================
    # HELPERS
    # ========================================================================

    def build_product_from_db(db_entry: dict) -> Product:
        """Convert database entry to UCP Product model."""
        price_in_minor = db_entry["price_in_minor_units"]

        price_obj = Price(
            amount=price_in_minor,
            currency=db_entry["currency"],
        )

        price_range = PriceRange(
            min=price_obj,
            max=price_obj,
        )

        # Create a synthetic variant from the product
        variant = Variant(
            id=f"{db_entry['id']}-default",
            price=price_obj,
            availability=Availability(
                available=db_entry["stock"] > 0
            ),
        )

        return Product(
            id=db_entry["id"],
            title=db_entry["title"],
            description=Description(plain=db_entry["description"]),
            price_range=price_range,
            media=[Media(type="image", url=db_entry["image_url"])],
            variants=[variant],
            metadata={"stock": "in_stock" if db_entry["stock"] > 0 else "out_of_stock"},
        )

    # ========================================================================
    # ENDPOINTS
    # ========================================================================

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
                    "version": "2026-04-08",
                    "capabilities": {
                        "dev.ucp.shopping.catalog.lookup": [
                            {
                                "version": "2026-04-08",
                                "description": "Look up products by ID",
                                "endpoint": "/catalog/lookup",
                                "method": "POST",
                            }
                        ],
                        "dev.ucp.shopping.catalog.product": [
                            {
                                "version": "2026-04-08",
                                "description": "Get product details",
                                "endpoint": "/catalog/product",
                                "method": "POST",
                            }
                        ],
                    },
                },
                "service_info": {
                    "name": MERCHANT_NAME,
                    "description": MERCHANT_DESCRIPTION,
                }
            }

        profile_json = template.replace(
            "{{ENDPOINT}}", str(request.base_url).rstrip("/")
        )

        profile_data = json.loads(profile_json)

        # Ensure proper structure
        ucp = profile_data.setdefault("ucp", {})
        ucp.setdefault("payment_handlers", [])

        # Add service info
        service_info = profile_data.setdefault("service_info", {})
        service_info["name"] = MERCHANT_NAME
        service_info["description"] = MERCHANT_DESCRIPTION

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
        results = await search_products(query)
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


    async def search_products(query: str) -> list[Product]:
        """Search all products in the catalog."""
        results = []
        query_lower = query.lower()

        for product in PRODUCTS_DB.values():
            if (query_lower in product["title"].lower() or
                    query_lower in product["description"].lower()):
                results.append(build_product_from_db(product))

        return results

    # TODO: Not implemented in a UCP compliant manner
    @app.post("/catalog/product")
    async def product_lookup(request: Request) -> dict:
        """Get a single product by ID."""
        try:
            request_data = await request.json()
        except:
            raise HTTPException(status_code=400, detail="Invalid JSON")

        try:
            if not isinstance(request_data, dict) or "id" not in request_data:
                raise HTTPException(status_code=400, detail="Request must include 'id' field")

            product_id = request_data.get("id")

            if product_id not in PRODUCTS_DB:
                raise HTTPException(status_code=404, detail=f"Product '{product_id}' not found")

            product = build_product_from_db(PRODUCTS_DB[product_id])

            return {
                "ucp": {
                    "version": "2026-04-08",
                },
                "product": product.model_dump(exclude_none=True),
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))


    # TODO: Not implemented in a UCP compliant manner
    @app.post("/catalog/lookup")
    async def products_lookup(request: Request) -> dict:
        """Look up multiple products or search."""
        try:
            request_data = await request.json()
        except:
            raise HTTPException(status_code=400, detail="Invalid JSON")

        try:
            # Support both "ids" (lookup) and "query" (search)
            product_ids = request_data.get("ids", [])
            query = request_data.get("query", "").lower()

            products = []

            if product_ids:
                # Lookup by IDs
                for product_id in product_ids:
                    if product_id in PRODUCTS_DB:
                        products.append(build_product_from_db(PRODUCTS_DB[product_id]))
            elif query:
                # Search by query
                for db_entry in PRODUCTS_DB.values():
                    if (query in db_entry["title"].lower() or
                            query in db_entry["description"].lower()):
                        products.append(build_product_from_db(db_entry))
            else:
                # Return all products
                products = [build_product_from_db(db) for db in PRODUCTS_DB.values()]

            return {
                "ucp": {
                    "version": "2026-04-08",
                },
                "products": [product.model_dump(exclude_none=True) for product in products],
            }
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    return app


# ============================================================================
# CLI & MAIN
# ============================================================================

def main():
    """Parse arguments and start the server."""
    parser = argparse.ArgumentParser(
        description="UCP Merchant Server - Run multiple instances with different products"
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port to run on (default: 8000)"
    )
    parser.add_argument(
        "--name",
        type=str,
        default=None,
        help="Override merchant name"
    )

    args = parser.parse_args()

    merchant_name = args.name or "Merkle Clothing Store"

    print("\n" + "=" * 70)
    print(f"🏪 {merchant_name}")
    print("=" * 70)
    print(f"📍 URL: http://localhost:{args.port}")
    print(f"📍 Discovery: http://localhost:{args.port}/.well-known/ucp")
    print(f"📍 Products: {len(PRODUCTS)} available")
    print("=" * 70 + "\n")

    # Create and run app
    app = create_app(merchant_name=args.name)

    run(
        app,
        host="0.0.0.0",
        port=args.port,
        log_level="info"
    )


if __name__ == "__main__":
    main()