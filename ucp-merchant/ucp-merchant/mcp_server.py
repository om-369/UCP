from fastmcp import FastMCP, Context
import logging
import sys
import uuid
from exceptions import ResourceNotFoundError
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from ucp_sdk.models.schemas.shopping.catalog_search import SearchResponse
from ucp_sdk.models.schemas.shopping.catalog_lookup import LookupResponse
from ucp_sdk.models.schemas.ucp import ResponseCatalogSchema
from ucp_sdk.models.schemas.capability import ResponseSchema
from ucp_sdk.models.schemas.shopping.checkout import Checkout
from ucp_sdk.models.schemas.ucp import ResponseCheckoutSchema
from ucp_sdk.models.schemas.shopping.checkout_create_request import CheckoutCreateRequest
from ucp_sdk.models.schemas.shopping.types.line_item import LineItem
from ucp_sdk.models.schemas.shopping.types.item import Item
from ucp_sdk.models.schemas.common.types.totals import Total
from ucp_sdk.models.schemas.common.types.link import Link
from ucp_sdk.models.schemas.common.types.available_payment_instrument import AvailablePaymentInstrument
from ucp_sdk.models.schemas.payment_handler import ResponseSchema as PaymentHandlerResponse
from ucp_sdk.models.schemas.shopping.cart_create_request import CartCreateRequest
from ucp_sdk.models.schemas.shopping.cart_update_request import CartUpdateRequest
from ucp_sdk.models.schemas.shopping.types.buyer import Buyer
from ucp_sdk.models.schemas.shopping.types.order_confirmation import OrderConfirmation

from ucp_server_multi import PRODUCTS

from cart import create_cart as create_cart_service
from cart import get_cart as get_cart_service
from cart import update_cart as update_cart_service
from cart import cancel_cart as cancel_cart_service

import config
import dependencies

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stderr,  # Directing to stderr is safest for MCP servers
    force=True
)

logger = logging.getLogger("ucpmcp")

logger.info("MCP SERVER INITIALIZED")

SERVER_VERSION = config.get_server_version()

mcp = FastMCP("ucp-mcp-server")


checkout_sessions = {}
checkout_cart_ids = {}  # checkout session id -> the cart it was created from, if any

# Configure available payment handlers.
# We advertise support for a generic mock payment handler.
payment_handlers = {
    "com.example.mock_pay": [
        PaymentHandlerResponse(
            id="mock_pay_handler_1",
            version="2026-08-25",
            available_instruments=[
                AvailablePaymentInstrument(type="mock_instrument")
            ]
        )
    ]
}


middleware = [
    Middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["mcp-session-id"],
    )
]

@mcp.tool(
    name="search_catalog",
    description="Search for products from Merkle's store",
    tags={"catalog", "search"}
)
async def catalog_search(
        catalog: dict,
        ctx: Context,
        meta: dict | None = None
):
    await ctx.info(f"ARGUMENTS: {catalog}")
    logger.info(f"ARGUMENTS RECEIVED: {catalog}")
    try:
        query = catalog.get("query")
        if not query:
            error_msg = "No query provided in catalog"
            logger.error(error_msg)
            await ctx.info(f"ERROR: {error_msg}")
            raise ValueError(error_msg)

        logger.info(f"Executing search for query: {query}")
        logger.debug(f"Pagination: {catalog.get('pagination')}")
        logger.debug(f"Signals: {catalog.get('signals')}")

        products = await dependencies.search_products_across_merchants(query)
        logger.info(f"Found {len(products)} products")

        response = SearchResponse(
            ucp=ResponseCatalogSchema(
                version=SERVER_VERSION,
                capabilities={
                    dependencies.get_required_capability("/catalog/search"): [
                        ResponseSchema(version=SERVER_VERSION)
                    ],
                }
            ),
            products=products,
        )

        await ctx.info(f"Found {len(products)} products")
        logger.info(f"Sending response = {response}")
        return response.model_dump(mode='json', exclude_none=True)

    except Exception as e:
        logger.exception(f"Error in catalog_search: {str(e)}")
        await ctx.info(f"Search failed: {str(e)}")
        raise


@mcp.tool(
    name="get_product",
    description="Get full details for a product from Merkle's store",
    tags={"catalog", "lookup"},
)
async def get_product(
        catalog: dict,
        ctx: Context,
        meta: dict | None = None
):
    product_id = catalog.get("id")
    if not isinstance(product_id, str) or not product_id.strip():
        raise ValueError("No product ID provided in catalog")

    product_id = product_id.strip()
    if product_id.endswith("-default"):
        product_id = product_id[:-len("-default")]

    entry = PRODUCTS.get(product_id)
    if entry is None:
        return {
            "ucp": {
                "version": SERVER_VERSION,
                "status": "error",
                "capabilities": {
                    "dev.ucp.shopping.catalog.lookup": [
                        {"version": SERVER_VERSION}
                    ]
                },
            },
            "messages": [
                {
                    "type": "error",
                    "code": "not_found",
                    "content": f"Product '{product_id}' not found",
                    "severity": "unrecoverable",
                }
            ],
        }

    product = dependencies.build_product_from_db(entry)
    lookup = LookupResponse(
        ucp=ResponseCatalogSchema(
            version=SERVER_VERSION,
            capabilities={
                dependencies.get_required_capability("/catalog/lookup"): [
                    ResponseSchema(version=SERVER_VERSION)
                ],
            },
        ),
        products=[product],
    )
    response = lookup.model_dump(mode="json", exclude_none=True)
    response["product"] = response["products"][0]
    await ctx.info(f"Found product {product_id}")
    return response


@mcp.tool(
    name="create_cart",
    description="Create a cart with products from this merchant's catalog",
    tags={"cart", "create"},

)
async def create_cart_tool(
        cart: CartCreateRequest,
        ctx: Context,
        meta: dict
):
    created_cart = create_cart_service(cart, PRODUCTS)

    await ctx.info(f"Created cart {created_cart.id}")
    return created_cart.model_dump(mode="json", exclude_none=True)


@mcp.tool(
    name="get_cart",
    description="Get the current state of a cart",
    tags={"cart", "read"},
)
async def get_cart_tool(
        id: str,
        meta: dict
):
    try:
        cart = get_cart_service(id)
        return cart.model_dump(mode="json", exclude_none=True)
    except ResourceNotFoundError as error:
        return {
            "ucp": {
                "version": SERVER_VERSION,
                "status": "error",
                "capabilities": {
                    "dev.ucp.shopping.cart": [
                        {"version": SERVER_VERSION}
                    ]
                },
            },
            "messages": [
                {
                    "type": "error",
                    "code": "not_found",
                    "content": str(error),
                    "severity": "unrecoverable",
                }
            ],
        }


@mcp.tool(
    name="update_cart",
    description="Replace the items and update the state of an existing cart",
    tags={"cart", "update"},
)
async def update_cart_tool(
        id: str,
        cart: CartUpdateRequest,
        meta: dict
):
    updated_cart = update_cart_service(id, cart, PRODUCTS)
    return updated_cart.model_dump(mode="json", exclude_none=True)


@mcp.tool(
    name="cancel_cart",
    description="Cancel a cart and return its final state",
    tags={"cart", "cancel"},
)
async def cancel_cart_tool(
        id: str,
        meta: dict,
):
    cart = cancel_cart_service(id)
    return cart.model_dump(mode="json", exclude_none=True)

@mcp.tool(
    name="create_checkout",
    description="Create a checkout from cart or inline line items",
    tags={"checkout", "create"}
)
async def create_checkout(
        checkout: dict,
        ctx: Context,
        meta: dict | None = None
):
    """Create a new UCP checkout session from cart or inline line items."""
    try:
        # Determine data source: cart_id or inline line_items
        cart_id = checkout.get('cart_id')

        if cart_id:
            # Mode 1: Use cart data
            try:
                cart = get_cart_service(cart_id)
                # extract item details to enable conversion to checkout
                line_items_source = cart.line_items
                context = cart.context
                buyer = cart.buyer
                currency = cart.currency
                logger.info(f"Converting cart {cart_id} to checkout")
                await ctx.info(f"Converting cart {cart_id} to checkout")
            except ResourceNotFoundError:
                error_msg = f"Cart '{cart_id}' not found"
                logger.error(error_msg)
                await ctx.info(f"{error_msg}")
                raise ValueError(error_msg)
        else:
            # Mode 2: Use inline line_items (backward compatibility)
            if not checkout.get('line_items'):
                error_msg = "Must provide cart_id or line_items"
                logger.error(error_msg)
                await ctx.info(f"{error_msg}")
                raise ValueError(error_msg)
            # fallback to use line-items directly
            line_items_source = checkout.get('line_items', [])
            context = checkout.get('context')
            buyer = checkout.get('buyer')
            currency = checkout.get('currency', 'USD')
            logger.info("Creating checkout with inline line_items")
            await ctx.info("Creating checkout with inline line_items")

        await ctx.info(f"Processing {len(line_items_source)} items")

        session_id = f"chk_{uuid.uuid4().hex[:10]}"
        output_line_items = []
        subtotal = 0
        tax = 0

        # Process each line item with tax calculation
        for index, item_req in enumerate(line_items_source):
            product_id = item_req.item.id
            quantity = item_req.quantity
            price = item_req.item.price

            item_subtotal = price * quantity
            item_tax = int(item_subtotal * 0.08)  # 8% tax
            item_total = item_subtotal + item_tax

            subtotal += item_subtotal
            tax += item_tax

            line_item_id = item_req.id

            output_line_items.append(
                LineItem(
                    id=line_item_id,
                    item=Item(
                        id=product_id,
                        title=item_req.item.title,
                        price=price,
                        image_url=item_req.item.image_url
                    ),
                    quantity=quantity,
                    totals=[
                        Total(type="subtotal", amount=item_subtotal),
                        Total(type="tax", amount=item_tax),
                        Total(type="total", amount=item_total)
                    ]
                )
            )

        total = subtotal + tax

        # Configure payment handlers
        payment_handlers = {
            "com.example.mock_pay": [
                PaymentHandlerResponse(
                    id="mock_pay_handler_1",
                    version=SERVER_VERSION,
                    available_instruments=[
                        AvailablePaymentInstrument(type="mock_instrument")
                    ]
                )
            ]
        }

        # Construct UCP protocol metadata
        ucp_metadata = ResponseCheckoutSchema(
            version=SERVER_VERSION,
            status="success",
            payment_handlers=payment_handlers,
            capabilities={
                dependencies.get_required_capability("/checkout/create"): [
                    ResponseSchema(version=SERVER_VERSION)
                ],
            }
        )

        # Assemble the final Checkout payload
        checkout_resp = Checkout(
            ucp=ucp_metadata,
            id=session_id,
            status="incomplete",
            currency=currency,
            context=context,
            buyer=buyer,
            line_items=output_line_items,
            totals=[
                Total(type="subtotal", amount=subtotal),
                Total(type="tax", amount=tax),
                Total(type="total", amount=total)
            ],
            links=[Link(type="privacy_policy", url="https://business.example.com/privacy")]
        )

        # Save to storage and return
        checkout_sessions[session_id] = checkout_resp
        if cart_id:
            checkout_cart_ids[session_id] = cart_id
        logger.info(f"Checkout created: {session_id}, total: {total}")
        await ctx.info(f"✓ Checkout created: {session_id}")
        return checkout_resp.model_dump(mode='json', exclude_none=True)

    except Exception as e:
        logger.exception(f"Error creating checkout: {str(e)}")
        await ctx.info(f"Checkout creation failed: {str(e)}")
        raise

@mcp.tool(
    name="get_checkout",
    description="Get a checkout session",
    tags={"checkout"}
)
async def get_checkout(
        id: str,
        ctx: Context,
        meta: dict | None = None
):
    """Retrieve an existing checkout session by ID."""
    try:
        session_id = id

        if not session_id:
            error_msg = "No checkout session ID provided"
            logger.error(error_msg)
            await ctx.info(f"{error_msg}")
            raise ValueError(error_msg)

        logger.info(f"Retrieving checkout: {session_id}")
        await ctx.info(f"Retrieving checkout: {session_id}")

        if session_id not in checkout_sessions:
            error_msg = f"Checkout session '{session_id}' not found"
            logger.error(error_msg)
            await ctx.info(f"{error_msg}")
            raise ValueError(error_msg)

        checkout = checkout_sessions[session_id]

        logger.info(f"Checkout retrieved: {session_id}")
        await ctx.info(f"Checkout retrieved: {session_id}")

        return checkout.model_dump(mode='json', exclude_none=True)

    except Exception as e:
        logger.exception(f"Error retrieving checkout: {str(e)}")
        await ctx.info(f"Failed to retrieve checkout: {str(e)}")
        raise

@mcp.tool(
    name="update_checkout",
    description="Update a checkout session",
    tags={"checkout"}
)
async def update_checkout(
        id: str,
        checkout: dict,
        ctx: Context,
        meta: dict | None = None
):
    """Replace an existing checkout session's line items and buyer details."""
    try:
        session_id = id

        if not session_id:
            error_msg = "No checkout session ID provided"
            logger.error(error_msg)
            await ctx.info(f"{error_msg}")
            raise ValueError(error_msg)

        if session_id not in checkout_sessions:
            error_msg = f"Checkout session '{session_id}' not found"
            logger.error(error_msg)
            await ctx.info(f"{error_msg}")
            raise ValueError(error_msg)

        existing = checkout_sessions[session_id]
        logger.info(f"### Existing checkout session: {existing}")
        logger.info(f"### Existing checkout items: {existing.line_items}")
        logger.info(f"### Existing checkout totals: {existing.totals}")
        if existing.status == "complete_in_progress":
            error_msg = f"Checkout session '{session_id}' is completing and cannot be updated"
            logger.error(error_msg)
            await ctx.info(f"{error_msg}")
            raise ValueError(error_msg)

        update = checkout
        logger.info(f"Updating checkout {session_id}: {update}")
        await ctx.info(f"Updating checkout: {session_id}")

        # Update is a full replacement of the checked-out line items.
        output_line_items = []
        subtotal = 0
        tax = 0
        logger.info(f"### update_checkout: {update}")
        line_items_source = update.get('line_items', [])
        logger.info(f"### line items in update checkout - {line_items_source}")
        logger.info(f"### li item: {line_items_source[0].get('item')}")

        # Process each line item with tax calculation
        for index, item_req in enumerate(line_items_source):
            product_id = item_req['item']['id']
            quantity = item_req['quantity']

            # Look up price from existing checkout's line items
            existing_item = next(
                (li for li in existing.line_items if li.item.id == product_id),
                None
            )
            if not existing_item:
                raise ValueError(f"Item {product_id} not found in existing checkout")

            price = existing_item.item.price

            item_subtotal = price * quantity
            item_tax = int(item_subtotal * 0.08)  # 8% tax
            item_total = item_subtotal + item_tax

            subtotal += item_subtotal
            tax += item_tax

            line_item_id = existing_item.id

            output_line_items.append(
                LineItem(
                    id=line_item_id,
                    item=Item(
                        id=product_id,
                        title=existing_item.item.title,
                        price=price,
                        image_url=existing_item.item.image_url
                    ),
                    quantity=quantity,
                    totals=[
                        Total(type="subtotal", amount=item_subtotal),
                        Total(type="tax", amount=item_tax),
                        Total(type="total", amount=item_total)
                    ]
                )
            )

        total = subtotal + tax

        buyer = Buyer(**update['buyer']) if update.get('buyer') else existing.buyer

        # Once the buyer is known, the checkout has what it needs to be completed.
        status = "ready_for_complete" if buyer else "incomplete"

        updated_checkout = existing.model_copy(update={
            "line_items": output_line_items,
            "buyer": buyer,
            "status": status,
            "totals": [
                Total(type="subtotal", amount=subtotal),
                Total(type="tax", amount=tax),
                Total(type="total", amount=total)
            ],
        })

        checkout_sessions[session_id] = updated_checkout
        return updated_checkout.model_dump(mode='json', exclude_none=True)

    except Exception as e:
        logger.exception(f"Error updating checkout: {str(e)}")
        await ctx.info(f"Checkout update failed: {str(e)}")
        raise

@mcp.tool(
    name="complete_checkout",
    description="Complete a checkout session and place the order",
    tags={"checkout"}
)
async def complete_checkout(
        id: str,
        checkout: dict,
        ctx: Context,
        meta: dict | None = None
):
    """Finalize a checkout session with payment, creating an order."""
    try:
        session_id = id

        if not session_id:
            error_msg = "No checkout session ID provided"
            logger.error(error_msg)
            await ctx.info(f"{error_msg}")
            raise ValueError(error_msg)

        if session_id not in checkout_sessions:
            error_msg = f"Checkout session '{session_id}' not found"
            logger.error(error_msg)
            await ctx.info(f"{error_msg}")
            raise ValueError(error_msg)

        existing = checkout_sessions[session_id]

        if existing.status != "ready_for_complete":
            error_msg = f"Checkout session '{session_id}' is not ready to be completed (status: {existing.status})"
            logger.error(error_msg)
            await ctx.info(f"{error_msg}")
            raise ValueError(error_msg)

        payment = checkout.get('payment')
        if not payment:
            error_msg = "No payment provided to complete checkout"
            logger.error(error_msg)
            await ctx.info(f"{error_msg}")
            raise ValueError(error_msg)

        logger.info(f"Completing checkout: {session_id}")
        await ctx.info(f"Completing checkout: {session_id}")

        # Mock order placement
        # In production: capture payment and create the order in the order management system
        order_id = f"order_{uuid.uuid4().hex[:10]}"
        order = OrderConfirmation(
            id=order_id,
            permalink_url=f"https://business.example.com/orders/{order_id}"
        )

        completed_checkout = existing.model_copy(update={
            "status": "completed",
            "order": order,
        })

        checkout_sessions[session_id] = completed_checkout
        return completed_checkout.model_dump(mode='json', exclude_none=True)

    except Exception as e:
        logger.exception(f"Error completing checkout: {str(e)}")
        await ctx.info(f"Checkout completion failed: {str(e)}")
        raise

@mcp.tool(
    name="cancel_checkout",
    description="Cancel a checkout session",
    tags={"checkout"}
)
async def cancel_checkout(
        id: str,
        ctx: Context,
        meta: dict | None = None
):
    """Cancel an existing checkout session."""
    try:
        session_id = id

        if not session_id:
            error_msg = "No checkout session ID provided"
            logger.error(error_msg)
            await ctx.info(f"{error_msg}")
            raise ValueError(error_msg)

        if session_id not in checkout_sessions:
            error_msg = f"Checkout session '{session_id}' not found"
            logger.error(error_msg)
            await ctx.info(f"{error_msg}")
            raise ValueError(error_msg)

        existing = checkout_sessions[session_id]

        if existing.status in ("completed", "canceled"):
            error_msg = f"Checkout session '{session_id}' cannot be canceled (status: {existing.status})"
            logger.error(error_msg)
            await ctx.info(f"{error_msg}")
            raise ValueError(error_msg)

        logger.info(f"Canceling checkout: {session_id}")
        await ctx.info(f"Canceling checkout: {session_id}")

        canceled_checkout = existing.model_copy(update={"status": "canceled"})
        checkout_sessions[session_id] = canceled_checkout

        # Close the cart this checkout was created from, same as completing it does, so
        # platforms that check "is the cart still there" after cancel see it is gone too.
        cart_id = checkout_cart_ids.pop(session_id, None)
        if cart_id:
            try:
                cancel_cart_service(cart_id)
            except ResourceNotFoundError:
                pass

        return canceled_checkout.model_dump(mode='json', exclude_none=True)

    except Exception as e:
        logger.exception(f"Error canceling checkout: {str(e)}")
        await ctx.info(f"Checkout cancellation failed: {str(e)}")
        raise
               
mcp_app = mcp.http_app(path="/mcp")
