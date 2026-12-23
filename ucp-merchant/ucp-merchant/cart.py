from uuid import uuid4
import config
from exceptions import InvalidRequestError
from ucp_sdk.models.schemas.capability import ResponseSchema
from ucp_sdk.models.schemas.common.types.totals import Total as CartTotal
from ucp_sdk.models.schemas.ucp import ResponseCartSchema
from ucp_sdk.models.schemas.shopping.cart import Cart
from ucp_sdk.models.schemas.shopping.cart_create_request import CartCreateRequest
from ucp_sdk.models.schemas.shopping.cart_update_request import CartUpdateRequest
from ucp_sdk.models.schemas.shopping.types.line_item import LineItem
from ucp_sdk.models.schemas.shopping.types.item import Item
from ucp_sdk.models.schemas.common.types.total import Total as LineTotal
from exceptions import InvalidRequestError, OutOfStockError, ResourceNotFoundError

SERVER_VERSION = config.get_server_version()
CARTS: dict[str,Cart]={}

from exceptions import InvalidRequestError,OutOfStockError


def get_product_for_cart(
    product_id: str,
    quantity: int,
    products: dict[str, dict]
) -> dict:
    product = products.get(product_id)
    # Catalog responses expose each product as a single synthetic variant with
    # the ID "<product-id>-default". The client correctly sends that variant
    # ID when adding it to the cart; resolve it back to this catalog's product.
    if product is None and product_id.endswith("-default"):
        product = products.get(product_id[:-len("-default")])
    if product is None:
        raise InvalidRequestError(f"Product {product_id} not found")

    if quantity <= 0:
        raise InvalidRequestError("Quantity must be greater than zero")

    stock = product["stock"]
    if stock <= 0 or quantity > stock:
        raise OutOfStockError(
            f"Insufficient stock for product {product_id}"
        )

    return product

def build_line_item(line_request, product: dict) -> LineItem:
    quantity = line_request.quantity
    amount = product["price_in_minor_units"] * quantity

    return LineItem(
        id=f"li_{uuid4().hex}",
        item=Item(
            id=line_request.item.id,
            title=product["title"],
            price=product["price_in_minor_units"],
            image_url=product["image_url"],
        ),
        quantity=quantity,
        totals=[
            LineTotal(type="subtotal", amount=amount),
            LineTotal(type="total", amount=amount),
        ],
    )

def create_cart(
        cart_req:CartCreateRequest,
        products:dict[str,dict],
)-> Cart:
    if not cart_req.line_items:
        raise InvalidRequestError("Cart must contain at least one item")

    line_items = []
    currencies = set()
    subtotal=0
    optional_fields={}

    # Request signals are optional and the SDK model currently normalizes
    # dotted signal names when dumping them. Do not echo them into the Cart.
    for field_name in ("context", "attribution", "buyer"):
        value = getattr(cart_req, field_name, None)
        if value is not None:
            optional_fields[field_name] = value.model_dump(
                mode="python",
                exclude_none=True,
            )

    for line_request in cart_req.line_items:
        product=get_product_for_cart(
            product_id=line_request.item.id,
            quantity=line_request.quantity,
            products=products,
        )
        currencies.add(product["currency"])
        subtotal+=(
            product["price_in_minor_units"]*line_request.quantity
        )

        line_items.append(build_line_item(line_request,product))

    if len(currencies) != 1:
        raise InvalidRequestError("All cart items must use the same currency")

    currency=next(iter(currencies))
    cart_id=f"cart_{uuid4().hex}"

    cart=Cart(
        ucp=ResponseCartSchema(
            version=SERVER_VERSION,
            capabilities={
                "dev.ucp.shopping.cart": [
                    ResponseSchema(version=SERVER_VERSION)
                ]
            },
        ),
        id=cart_id,
        line_items=line_items,
        currency=currency,
        totals=[
            CartTotal(type="subtotal", amount=subtotal),
            CartTotal(type="total", amount=subtotal),
        ],
        **optional_fields
    )

    CARTS[cart_id]=cart
    return cart

def get_cart(cart_id:str)-> Cart:
    cart=CARTS.get(cart_id)
    if cart is None:
        raise ResourceNotFoundError(f"Cart session {cart_id} not found")
    return cart

def update_cart(
        cart_id:str,
        cart_req:CartUpdateRequest,
        products:dict[str:dict],
)-> Cart:
    """Replace a cart's line items, preserving matching line IDs when possible.

    An empty line_items list clears the active cart but keeps its session; use
    cancel_cart to remove the session entirely.
    """
    existing_cart=CARTS.get(cart_id)
    if existing_cart is None:
        raise ResourceNotFoundError(f"Cart session {cart_id} not found")

    line_items=[]
    currencies=set()
    subtotal=0
    used_line_ids = set()

    for line_request in cart_req.line_items:
        product=get_product_for_cart(
            product_id=line_request.item.id,
            quantity=line_request.quantity,
            products=products
        )
        
        currencies.add(product["currency"])
        line_total = product["price_in_minor_units"] * line_request.quantity
        subtotal+=line_total

        if line_request.id is not None:
            line_id = line_request.id
        else:
            existing_line = next(
                (
                    line for line in existing_cart.line_items
                    if line.item.id == line_request.item.id
                    and line.id not in used_line_ids
                ),
                None,
            )

            line_id = (
                existing_line.id
                if existing_line is not None
                else f"li_{uuid4().hex}"
            )

        if line_id in used_line_ids:
            raise InvalidRequestError(f"Duplicate line item ID: {line_id}")

        used_line_ids.add(line_id)

        line_items.append(
            LineItem(
                id=line_id,
                item=Item(
                    id=line_request.item.id,
                    title=product["title"],
                    price=product["price_in_minor_units"],
                    image_url=product["image_url"],
                ),
                quantity=line_request.quantity,
                totals=[
                    LineTotal(type="subtotal", amount=line_total),
                    LineTotal(type="total", amount=line_total),
                ],
            )
        )

    if len(currencies) > 1:
        raise InvalidRequestError("All cart items must use the same currency")

    # An empty update clears the cart's items but keeps the session active;
    # retain its currency because there are no remaining items to infer it from.
    currency = next(iter(currencies)) if currencies else existing_cart.currency

    updated_data = existing_cart.model_dump(mode="python")
    # Signals are request metadata; don't echo them with SDK-normalized keys.
    updated_data.pop("signals", None)
    updated_data.update({
        "line_items": line_items,
        "currency": currency,
        "totals": [
            CartTotal(type="subtotal", amount=subtotal),
            CartTotal(type="total", amount=subtotal),
        ],
        "context": (
            cart_req.context.model_dump(mode="python", exclude_none=True)
            if cart_req.context is not None else None
        ),
        "attribution": (
            cart_req.attribution.model_dump(mode="python", exclude_none=True)
            if cart_req.attribution is not None else None
        ),
        "buyer": (
            cart_req.buyer.model_dump(mode="python", exclude_none=True)
            if cart_req.buyer is not None else None
        ),
    })

    updated_cart = Cart.model_validate(updated_data)
    CARTS[cart_id] = updated_cart
    return updated_cart

def cancel_cart(cart_id: str) -> Cart:
    cart = CARTS.pop(cart_id, None)
    if cart is None:
        raise ResourceNotFoundError(f"Cart session {cart_id} not found")
    return cart
