"""UCP client (platform) for the stores in merchants.json, and the backend of ucp-frontend.

On startup it exposes our public profile over the Heroku endpoint (PUBLIC_URL) then reads
each store's /.well-known/ucp to find its MCP endpoint (merchants.py). Every store call
goes through call_mcp(), which adds meta.ucp-agent (and an idempotency key where UCP
requires one), logs the call and records it in the exchange log.

Each user logs in with an account from the app_user table (auth.py) and gets a token. The
endpoints marked (auth) below need it as `Authorization: Bearer <token>`, and act on
the buyer profile belonging to that user - their own name, email and market
preferences are what reach the stores over UCP.

    GET  /profile.json                our UCP platform profile
    POST /api/signup                  create an account (and its profile), returns a token
    POST /api/login                   log in, returns a token
    POST /api/logout                  (auth) invalidate the token
    GET  /api/me                      (auth) who the token belongs to
    GET  /api/profile                 (auth) get this user's buyer profile
    PATCH /api/profile                (auth) update this user's buyer or market preferences
    GET  /api/auto-detect-location    (auth) geolocate the request IP for profile autofill
    POST /api/chat                    (auth) one chat turn (agent.py + shop.py)
    POST /api/checkout/details        (auth) the checkout card's delivery details form
    POST /api/checkout/start          (auth) a cart card's Checkout button, for one store
    POST /api/checkout/cancel         (auth) the checkout card's Cancel checkout button
    POST /api/checkout/complete       (auth) the checkout card's Place the order button (no continue_url)
    POST /api/checkout/status         (auth) whether the store took the payment (polled)
    POST /api/cart                    (auth) the cart popup: carts, open checkout, orders placed
    POST /api/cart/quantity           (auth) the cart popup's quantity and remove controls
    GET  /api/health                  status of this client and the stores
    GET  /api/merchants               the stores, their categories and what discovery found

Developer tools, only with ENABLE_DEV_ROUTES=1 (never in production: they need no login,
and the exchange log holds every shopper's details):
    GET  /api/exchanges               recent store calls (exchange log)
    DELETE /api/exchanges
    POST /api/mcp/catalog/...         direct catalog, cart and checkout calls to one store,
    POST /api/mcp/cart/...            chosen with ?merchant=<id> (default pier1)
    POST /api/mcp/checkout/...

Run:  uv run python client.py
"""

import asyncio
import hashlib
import json
import logging
import os
import re
import time
import uuid
import base64
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

import httpx
import psycopg
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request, Response, Form, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from mcp import Client
from mcp_types import TextContent
from pydantic import BaseModel, Field
from ucp_sdk.models.schemas.shopping.cart_create_request import CartCreateRequest
from ucp_sdk.models.schemas.shopping.cart_update_request import CartUpdateRequest
from ucp_sdk.models.schemas.shopping.catalog_lookup import GetProductRequest, LookupRequest
from ucp_sdk.models.schemas.shopping.catalog_search import SearchRequest
# from ucp_sdk.models.schemas.shopping.checkout_complete_request import CheckoutCompleteRequest  # payment, switched off
from ucp_sdk.models.schemas.shopping.checkout_create_request import CheckoutCreateRequest
from ucp_sdk.models.schemas.shopping.checkout_update_request import CheckoutUpdateRequest
from ucp_sdk.models.schemas.shopping.types.line_item_create_request import LineItemCreateRequest

import auth
import db
import http_client
import profiling
from agent import Agent
from merchants import Merchant, Registry
from profile_store import get_profile, init_db, update_profile
from shop import Shop, notice

import location

load_dotenv()
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("ucp-client")

# Keep the terminal readable: hide the libraries' own request-by-request logs.
for noisy in ("httpx", "httpx2", "mcp"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

PORT = 7000
PROFILE_PATH = Path(__file__).parent / "profile.json"

# The store used by the direct /api/mcp/... endpoints when no ?merchant= is given.
DEFAULT_MERCHANT = "pier1"

TOOL_CAPABILITIES = {
    "search_catalog": "dev.ucp.shopping.catalog.search",
    "lookup_catalog": "dev.ucp.shopping.catalog.lookup",
    "get_product": "dev.ucp.shopping.catalog.lookup",
    "create_cart": "dev.ucp.shopping.cart",
    "get_cart": "dev.ucp.shopping.cart",
    "update_cart": "dev.ucp.shopping.cart",
    "cancel_cart": "dev.ucp.shopping.cart",
    "create_checkout": "dev.ucp.shopping.checkout",
    "get_checkout": "dev.ucp.shopping.checkout",
    "update_checkout": "dev.ucp.shopping.checkout",
    "complete_checkout": "dev.ucp.shopping.checkout",
    "cancel_checkout": "dev.ucp.shopping.checkout",
}

# The UCP spec requires meta.idempotency-key for these tools.
IDEMPOTENT_TOOLS = {"cancel_cart", "complete_checkout", "cancel_checkout"}

# Stores now and then fail a call with a passing "Internal error"; the same call
# usually works a moment later, so it is tried once more before giving up.
RETRY_ERRORS = {"internal error"}
RETRY_DELAY = 1.0  # seconds

PUBLIC_URL: str = "https://ucp-client-a11f47bfe734.herokuapp.com"

# The stores, from merchants.json; discovered on startup.
registry = Registry()

# Recent calls to the stores, newest first, served by /api/exchanges.
exchanges: list[dict] = []
MAX_EXCHANGES = 200


@asynccontextmanager
async def lifespan(app: FastAPI):

    # 1. Prepare the database before any request is served. Accounts come first:
    #    a buyer profile belongs to a user, so app_user must exist before it.
    db.open_pool()
    http_client.open_client()
    auth.init_auth()
    init_db()
    logger.info("Buyer profile database ready")

    logger.info(f"Public profile URL: {PUBLIC_URL}/profile.json")

    # 3. Read each store's /.well-known/ucp for its MCP endpoint, version and capabilities.
    await registry.discover_all(read_profile())
    available = [m.name for m in registry.all() if not m.error]
    logger.info(f"{len(available)} of {len(registry.all())} stores available: {', '.join(available)}")
    logger.info(f"Ready on http://localhost:{PORT} - start the frontend and open http://localhost:5173")

    yield
    await http_client.close_client()
    db.close_pool()
    profiling.write_report()


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_headers=["*"],
    allow_methods=["*"],
)

profiling.install(app)   # after the other middleware, so the profile covers them too

def read_profile() -> dict:
    with PROFILE_PATH.open(encoding="utf-8") as f:
        return json.load(f)


# ----------------------------------------------------------- store calls

def error_message(exc: BaseException) -> str:
    # The MCP client wraps errors in exception groups; show the real one.
    while isinstance(exc, BaseExceptionGroup):
        exc = exc.exceptions[0]
    return str(exc) or type(exc).__name__


def summarize(response: dict) -> str:
    """A one-line description of a store response, for the terminal."""
    parts = []
    if "products" in response:
        parts.append(f"{len(response['products'] or [])} products")
    if response.get("product"):
        parts.append(f"product '{response['product'].get('title')}'")
    if "line_items" in response:
        # Checkouts carry a status (incomplete, ready_for_complete, ...); carts don't.
        kind = f"checkout ({response['status']})" if response.get("status") else "cart"
        parts.append(f"{kind} {response.get('id')} with {len(response['line_items'] or [])} line items")
    if (response.get("pagination") or {}).get("has_next_page"):
        parts.append("more pages available")
    for message in response.get("messages") or []:
        parts.append(f"{message.get('type')}: {message.get('content')}")
    return ", ".join(parts) or "empty response"


def log_exchange(merchant: Merchant, tool: str, arguments: dict, started: float, status: int,
                 response=None, error=None, linked: bool = False):
    exchanges.insert(0, {
        "id": str(uuid.uuid4()),
        "merchant": merchant.id,
        "capability": TOOL_CAPABILITIES.get(tool, "discovery"),
        "method": tool,
        "url": merchant.endpoint,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "ok": error is None and (response or {}).get("ucp", {}).get("status") != "error",
        "duration_ms": round((time.perf_counter() - started) * 1000),
        "request_headers": {"UCP-Agent": f'profile="{PUBLIC_URL}/profile.json"',
                            # The token itself is never logged.
                            **({"Authorization": "Bearer ***"} if linked else {})},
        "request_body": arguments,
        "response_body": response,
        "error": error,
    })
    del exchanges[MAX_EXCHANGES:]


async def call_mcp(merchant: Merchant, tool: str, arguments: dict) -> dict:
    """
    Call one of a store's UCP MCP tools and return its JSON result.
    `arguments` are the tool's own parameters; the `meta` block is added here,
    with an idempotency key for the tools whose spec requires one.
    """
    meta: dict = {"ucp-agent": {"profile": f"{PUBLIC_URL}/profile.json"}}
    if tool in IDEMPOTENT_TOOLS:
        meta["idempotency-key"] = str(uuid.uuid4())
    arguments = {"meta": meta, **arguments}

    retried_error = False
    while True:
        logger.info(f"  -> {merchant.id}.{tool}"
                    f"{json.dumps({k: v for k, v in arguments.items() if k != 'meta'})}")
        started = time.perf_counter()
        try:
            async with Client(merchant.endpoint) as mcp_client:
                result = await mcp_client.call_tool(tool, arguments)
            text = next((block.text for block in result.content if isinstance(block, TextContent)), "")
            # UCP returns its response in structuredContent; the text block is the same data as JSON.
            try:
                response = result.structured_content or json.loads(text)
            except json.JSONDecodeError:
                response = None
            # Business outcomes (e.g. cart not found) still come back as a UCP response,
            # even when the tool call is flagged as an error. Anything else is a real failure.
            if not isinstance(response, dict) or (result.is_error and "ucp" not in response):
                raise RuntimeError(text or "the store returned a tool error")
            break
        except Exception as exc:
            message = error_message(exc)
            logger.error(f"  <- {merchant.id}.{tool} failed: {message}")
            log_exchange(merchant, tool, arguments, started, 502, error=message)
            if not retried_error and message.strip().lower() in RETRY_ERRORS:
                retried_error = True
                await asyncio.sleep(RETRY_DELAY)
                continue
            raise HTTPException(status_code=502, detail=f"{merchant.name} {tool} failed: {message}")
    log_exchange(merchant, tool, arguments, started, 200, response)
    elapsed = round((time.perf_counter() - started) * 1000)
    outcome = "returned an error" if response.get("ucp", {}).get("status") == "error" else "OK"
    logger.info(f"  <- {merchant.id}.{tool} {outcome} in {elapsed} ms: {summarize(response)}")
    return response



def merchant_or_404(merchant_id: str) -> Merchant:
    merchant = registry.get(merchant_id)
    if not merchant:
        raise HTTPException(status_code=404, detail=f"Unknown merchant {merchant_id}")
    if merchant.error:
        raise HTTPException(status_code=503, detail=f"{merchant.name} is unavailable: {merchant.error}")
    return merchant


async def call_catalog(merchant_id: str, tool: str, catalog: dict) -> dict:
    """Catalog tools take their parameters under `catalog`."""
    return await call_mcp(merchant_or_404(merchant_id), tool, {"catalog": catalog})


async def call_store(merchant_id: str, tool: str, arguments: dict) -> dict:
    return await call_mcp(merchant_or_404(merchant_id), tool, arguments)


def check_ucp_status(response: dict, action: str) -> dict:
    """
    UCP reports business outcomes (e.g. cart not found) as a normal result with
    ucp.status "error" and the reason in `messages`. Turn those into HTTP errors.
    """
    if response.get("ucp", {}).get("status") != "error":
        return response
    msgs = response.get("messages") or []
    detail = "; ".join(m.get("content", "") for m in msgs) or f"{action} failed"
    status = 404 if any(str(m.get("code", "")).endswith("not_found") for m in msgs) else 422
    raise HTTPException(status_code=status, detail=detail)


shop = Shop(registry, call_mcp)
agent = Agent(shop)


# ------------------------------------------------------------ endpoints

@app.get("/")
def root():
    return "Hi, the ucp-client backend is running!"

@app.get("/profile.json")
async def get_agent_profile(request: Request):
    """
    Return this agent's UCP profile. UCP requires Cache-Control with `public` and a
    max-age of at least 60 seconds, and recommends a validator such as ETag.
    """
    logger.info(f"Profile fetched by: {request.client.host} ({request.headers.get('user-agent')})")
    profile = read_profile()
    etag = '"' + hashlib.sha256(json.dumps(profile, sort_keys=True).encode()).hexdigest()[:32] + '"'
    headers = {"Cache-Control": "public, max-age=3600", "ETag": etag}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return JSONResponse(profile, headers=headers)


# ------------------------------------------------------------ login


# Upper bounds on what the login and sign-up forms may send, so an oversized body
# is refused (422) before any hashing or database work. Login allows longer
# usernames than sign-up: the .env account is not held to the sign-up rules.
MAX_LOGIN_USERNAME_LENGTH = 256
MAX_PASSWORD_LENGTH = 1024
MAX_NAME_LENGTH = 100
MAX_EMAIL_LENGTH = 254      # the longest address RFC 5321 allows

# Login and sign-up responses carry a token: no browser or proxy may cache them.
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


class LoginRequest(BaseModel):
    username: str = Field(max_length=MAX_LOGIN_USERNAME_LENGTH)
    password: str = Field(max_length=MAX_PASSWORD_LENGTH)


# The same rules the sign-up form checks before it sends anything (LoginPage.tsx).
USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
MIN_PASSWORD_LENGTH = 8


class SignupRequest(BaseModel):
    username: str = Field(max_length=MAX_LOGIN_USERNAME_LENGTH)     # USERNAME_RE then allows 32
    password: str = Field(max_length=MAX_PASSWORD_LENGTH)
    first_name: str | None = Field(default=None, max_length=MAX_NAME_LENGTH)
    last_name: str | None = Field(default=None, max_length=MAX_NAME_LENGTH)
    email: str | None = Field(default=None, max_length=MAX_EMAIL_LENGTH)


def too_many_attempts(exc: auth.TooManyAttempts, what: str) -> HTTPException:
    """The 429 for a rate limit, with Retry-After so clients know when to try again."""
    minutes = -(-exc.retry_after // 60)     # rounded up
    return HTTPException(
        status_code=429,
        detail=f"Too many {what}. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
        headers={"Retry-After": str(exc.retry_after)},
    )


def current_user(authorization: str = Header(default="")) -> str:
    """The logged-in user for this request, from `Authorization: Bearer <token>`.

    Endpoints that touch a buyer profile depend on this, so the username they act
    on always comes from a verified token and never from the request body.
    """
    token = authorization.removeprefix("Bearer ").strip()
    username = auth.username_for(token) if token else None
    if not username:
        raise HTTPException(status_code=401, detail="Log in to continue")
    return username

@app.get("/api/auto-detect-location", dependencies=[Depends(current_user)])
async def auto_detect_location(request: Request) -> dict[str, str]:
    """Geolocate the rightmost public IP in the forwarded-for header."""
    logger.info("Location detection request received")
    language = location._browser_language(request)
    client_ip = location._forwarded_client_ip(request)
    if not client_ip:
        return {
            "city": "",
            "country": "",
            "preferred_currency": "",
            "language": language,
            "region": "",
            "postal_code": "",
        }
    return await location._lookup_location(client_ip, language)


@app.post("/api/signup", status_code=201)
def sign_up(body: SignupRequest, response: Response):
    """Create an account, put the name and email on its profile, and log in as it.

    A plain def on purpose: hashing the password and the database calls are
    synchronous, so FastAPI runs this in its threadpool instead of blocking the
    event loop. The same goes for log_in and log_out.

    Sign-ups are capped app-wide per hour (auth.reserve_signup), and a username
    that differs from an existing one only in case is taken.
    """
    response.headers.update(NO_STORE)
    username = body.username.strip()
    problems = []
    if not USERNAME_RE.match(username):
        problems.append("username: use 3-32 letters, numbers, dots, dashes or underscores")
    if len(body.password) < MIN_PASSWORD_LENGTH:
        problems.append(f"password: use at least {MIN_PASSWORD_LENGTH} characters")
    if problems:
        raise HTTPException(status_code=422, detail="; ".join(problems))

    # Blank fields are simply left off the profile.
    buyer = {name: value.strip() for name, value in
             {"first_name": body.first_name, "last_name": body.last_name, "email": body.email}.items()
             if value and value.strip()}

    try:
        auth.reserve_signup()
    except auth.TooManyAttempts as exc:
        logger.warning("Sign-up refused: the hourly sign-up limit is used up")
        raise too_many_attempts(exc, "sign-ups right now") from exc

    if not auth.create_user(username, body.password):
        raise HTTPException(status_code=409, detail="That username is already taken")
    try:
        update_profile(username, buyer=buyer)
    except ValueError as exc:
        # An invalid email must not leave a half-made account behind.
        try:
            auth.delete_user(username)
        except psycopg.Error:
            logger.exception(f"Sign-up of {username!r} was rejected but its account could not be removed")
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    logger.info(f"Signed up: {username}")
    return {"token": auth.issue_token(username), "username": username}


@app.post("/api/login")
def log_in(body: LoginRequest, response: Response):
    """Exchange an account's username and password for a token.

    After too many wrong passwords for one username the login is refused with 429
    for a while, whether or not that account exists (auth.login).
    """
    response.headers.update(NO_STORE)
    username = body.username.strip()
    try:
        token = auth.login(username, body.password)
    except auth.TooManyAttempts as exc:
        logger.warning(f"Login refused for {username!r}: too many failed attempts")
        raise too_many_attempts(exc, "failed sign-in attempts") from exc
    if not token:
        # The same message either way: it must not reveal which accounts exist.
        logger.info(f"Login failed for {username!r}")
        raise HTTPException(status_code=401, detail="Wrong username or password")
    logger.info(f"Logged in: {username}")
    return {"token": token, "username": username}


@app.post("/api/logout")
def log_out(authorization: str = Header(default=""), username: str = Depends(current_user)):
    """Invalidate this token. The user's saved profile is untouched."""
    auth.logout(authorization.removeprefix("Bearer ").strip())
    logger.info(f"Logged out: {username}")
    return {"status": "logged out"}


@app.get("/api/me")
async def who_am_i(username: str = Depends(current_user)):
    """Who the token belongs to. Lets the frontend check a stored token on page load."""
    return {"username": username}


# ------------------------------------------------------------ buyer profile


class BuyerUpdate(BaseModel):
    model_config = {"extra": "forbid"}
    first_name: str | None = None
    last_name: str | None = None
    email: str | None = None
    phone: str | None = None


class MarketUpdate(BaseModel):
    model_config = {"extra": "forbid"}
    country: str | None = None
    preferred_currency: str | None = None
    language: str | None = None
    region: str | None = None
    postal_code: str | None = None


class AddressUpdate(BaseModel):
    """The saved delivery address; pre-fills every store's checkout (profile_store.ADDRESS_COLUMNS)."""
    model_config = {"extra": "forbid"}
    street_address: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=100)
    region: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=20)
    country: str | None = Field(default=None, max_length=3)


class ProfilePatch(BaseModel):
    model_config = {"extra": "forbid"}
    buyer: BuyerUpdate | None = None
    market: MarketUpdate | None = None
    address: AddressUpdate | None = None


@app.get("/api/profile")
def read_buyer_profile(username: str = Depends(current_user)):
    """Return this user's buyer profile (buyer info + market preferences).

    A plain def on purpose: the database call is synchronous, so FastAPI runs this
    in its threadpool instead of blocking the event loop.
    """
    return get_profile(username)


@app.patch("/api/profile")
def patch_buyer_profile(body: ProfilePatch, username: str = Depends(current_user)):
    """Partially update this user's buyer profile.

    Only explicitly provided fields are changed. An explicit null clears a field.
    Fields absent from the request body are preserved unchanged.
    A plain def on purpose: see read_buyer_profile.
    """
    buyer = body.buyer.model_dump(exclude_unset=True) if body.buyer else {}
    market = body.market.model_dump(exclude_unset=True) if body.market else {}
    address = body.address.model_dump(exclude_unset=True) if body.address else {}
    try:
        return update_profile(username, buyer, market, address)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))



# ------------------------------------------------------------ chat


def _extract_signals(request: Request) -> dict:
    """Build a UCP signals dict from the HTTP request.

    Uses the direct client address (request.client.host) rather than X-Forwarded-For
    to avoid blindly trusting proxy headers without a configured trust relationship.
    These signals are forwarded to the store in UCP requests; they are not stored in
    the buyer profile database.

    Supported by the official UCP SignalsCreateRequest schema:
      - dev.ucp.buyer_ip
      - dev.ucp.user_agent
    """
    signals: dict = {}
    if request.client and request.client.host:
        signals["dev.ucp.buyer_ip"] = request.client.host
    user_agent = request.headers.get("user-agent")
    if user_agent:
        signals["dev.ucp.user_agent"] = user_agent
    return signals



# Longest chat message accepted (the frontend's message box has the same limit).
MAX_MESSAGE_LENGTH = 2000
# Largest image accepted. The frontend downscales photos to about 1600 px JPEG first,
# which is usually well under 1 MB, so this only stops oversized or abusive uploads.
MAX_IMAGE_BYTES = 5 * 1024 * 1024


class ChatRequest(BaseModel):
    message: str = Field(max_length=MAX_MESSAGE_LENGTH)
    session_id: str | None = Field(default=None, max_length=512)


def image_type(data: bytes) -> str | None:
    """The image's media type from its first bytes, or None if it is not a supported image.

    Read from the content, not the file name or the browser's content type, either of which
    the client controls.
    """
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


@app.post("/api/chat")
async def chat_turn(body: ChatRequest, request: Request, username: str = Depends(current_user)):
    """One chat turn: the reply is a list of blocks the frontend renders."""
    logger.info(f"Chat [{username}]: {body.message!r}")
    signals = _extract_signals(request)
    reply = await agent.reply(body.message, body.session_id, username, signals)
    logger.info(f"Reply: {', '.join(block['type'] for block in reply['blocks'])}")
    return reply

@app.post("/api/chat/image")
async def process_image_input(
        request: Request,
        message: str = Form(..., max_length=MAX_MESSAGE_LENGTH),
        session_id: str | None = Form(None, max_length=512),
        image: UploadFile = File(...),
        username: str = Depends(current_user),
):
    """One chat turn with a photo attached (the composer's image search).

    The image is checked before it goes to the model: at most MAX_IMAGE_BYTES, and a
    JPEG, PNG, WebP or GIF by its content. It is passed on as a data URL for this turn
    only; the session history records just that an image was attached.
    """
    # Read one byte past the limit: enough to know it is too large without reading it all.
    image_bytes = await image.read(MAX_IMAGE_BYTES + 1)
    await image.close()
    if not image_bytes:
        raise HTTPException(status_code=422, detail="The image is empty. Attach a photo and try again.")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413,
                            detail=f"That image is too large. Use one under {MAX_IMAGE_BYTES // (1024 * 1024)} MB.")
    media_type = image_type(image_bytes)
    if not media_type:
        raise HTTPException(status_code=415, detail="That file isn't a supported image. Use a JPEG, PNG, WebP or GIF.")
    img_url = f"data:{media_type};base64," + base64.b64encode(image_bytes).decode()
    logger.info(f"Chat [{username}]: {message!r} (+ {media_type}, {len(image_bytes) // 1024} KB)")
    signals = _extract_signals(request)
    reply = await agent.reply(message, session_id, username, signals, img_url)
    logger.info(f"Reply: {', '.join(block['type'] for block in reply['blocks'])}")
    return reply

class CheckoutDetails(BaseModel):
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    phone: str | None = None
    street_address: str | None = None
    city: str | None = None
    region: str | None = None
    postal_code: str | None = None
    country: str | None = None


class CheckoutDetailsRequest(BaseModel):
    session_id: str
    details: CheckoutDetails
    save_to_profile: bool = False   # the form's "Save these details to my profile for next time" box


def save_details_to_profile(username: str, details: dict) -> None:
    """Keep the checkout form's details on the profile, so the next checkout at any store starts with them.

    Only filled-in fields are saved: a blank field never wipes what the profile has. The
    country, region and postal code also update the market hints, as the profile panel does.
    Raises ValueError (from update_profile) when a value is invalid; nothing is saved then.
    """
    buyer = {name: details[name] for name in ("first_name", "last_name", "email", "phone") if details.get(name)}
    address = {name: details[name] for name in ("street_address", "city", "region", "postal_code", "country")
               if details.get(name)}
    market = {name: address[name] for name in ("country", "region", "postal_code") if name in address}
    if buyer or address:
        update_profile(username, buyer, market, address)


@app.post("/api/checkout/details")
async def checkout_details(body: CheckoutDetailsRequest, request: Request,
                           username: str = Depends(current_user)):
    """The checkout card's delivery details form: saved on the checkout in one update,
    and on the profile too when the shopper ticks the box."""
    logger.info(f"Chat [{username}]: delivery details form submitted")
    details = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in body.details.model_dump().items()}
    signals = _extract_signals(request)
    reply = await agent.submit_details(body.session_id, details, username, signals)
    if body.save_to_profile:
        try:
            # A database write: run on a worker thread so other shoppers are not held up meanwhile.
            await asyncio.to_thread(save_details_to_profile, username, details)
            logger.info(f"Profile [{username}]: saved the checkout details")
        except ValueError as exc:
            # The checkout itself went through; only the profile copy was refused.
            reply["blocks"].append(notice("warning", f"Your details weren't saved to your profile: {exc}"))
    return reply


class StartCheckoutRequest(BaseModel):
    session_id: str
    store: str


@app.post("/api/checkout/start")
async def start_checkout(body: StartCheckoutRequest, request: Request,
                         username: str = Depends(current_user)):
    """A cart card's Checkout button: opens the checkout for that card's store."""
    if not registry.get(body.store):
        raise HTTPException(status_code=404, detail=f"Unknown store {body.store}")
    logger.info(f"Chat [{username}]: checkout button pressed for {body.store}")
    reply = await agent.start_checkout(body.session_id, body.store, username, _extract_signals(request))
    logger.info(f"Reply: {', '.join(block['type'] for block in reply['blocks'])}")
    return reply


# ------------------------------------------------------------ cart popup and payment

# Bounds on what the cart popup sends, so a bad request is refused (422) before any store call.
MAX_ID_LENGTH = 512         # session ids are UUIDs; store variant ids are Shopify GIDs
MAX_CART_QUANTITY = 999


class SessionRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=MAX_ID_LENGTH)


class CartQuantityRequest(BaseModel):
    session_id: str = Field(max_length=MAX_ID_LENGTH)
    variant_id: str = Field(min_length=1, max_length=MAX_ID_LENGTH)
    quantity: int = Field(ge=0, le=MAX_CART_QUANTITY)    # 0 removes the line


@app.post("/api/cart")
async def view_cart(body: SessionRequest, request: Request, username: str = Depends(current_user)):
    """The cart popup: every store's cart for this session, the open checkout and the orders placed."""
    return await agent.view_cart(body.session_id, username, _extract_signals(request))


@app.post("/api/cart/quantity")
async def cart_quantity(body: CartQuantityRequest, request: Request, username: str = Depends(current_user)):
    """The cart popup's quantity and remove controls."""
    logger.info(f"Cart [{username}]: {body.variant_id} -> {body.quantity}")
    return await agent.set_cart_quantity(body.session_id, body.variant_id, body.quantity, username,
                                         _extract_signals(request))


@app.post("/api/checkout/cancel")
async def cancel_checkout(body: SessionRequest, request: Request, username: str = Depends(current_user)):
    """The checkout card's Cancel checkout button."""
    logger.info(f"Chat [{username}]: cancel checkout button pressed")
    return await agent.cancel_checkout(body.session_id, username, _extract_signals(request))


@app.post("/api/checkout/complete")
async def complete_checkout(body: SessionRequest, request: Request, username: str = Depends(current_user)):
    """The checkout card's Place the order button (a store with no payment page of its own)."""
    logger.info(f"Chat [{username}]: place the order button pressed")
    return await agent.complete_checkout(body.session_id, username, _extract_signals(request))


@app.post("/api/checkout/status")
async def checkout_status(body: SessionRequest, request: Request, username: str = Depends(current_user)):
    """Whether the shopper has paid on the store's own checkout page (polled by the frontend)."""
    reply = await agent.checkout_status(body.session_id, username, _extract_signals(request))
    logger.info(f"Checkout status [{username}]: {reply['payment']['status']}")
    return reply


async def probe(merchant: Merchant) -> tuple[int, int]:
    """A store's /.well-known/ucp status code and latency in ms (status 0 if unreachable)."""
    started = time.perf_counter()
    try:
        # async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
        status = (await http_client.shared().get(f"{merchant.url}/.well-known/ucp")).status_code
    except httpx.HTTPError:
        status = 0
    return status, round((time.perf_counter() - started) * 1000)


@app.get("/api/health")
async def health():
    """Status of this client and of the stores it talks to (the sidebar shows one summary)."""
    merchants = registry.all()
    probes = await asyncio.gather(*(probe(m) for m in merchants))
    online = [m for m, (status, _) in zip(merchants, probes) if status == 200 and not m.error]
    return {
        "agent": {
            "status": "ok",
            "version": read_profile()["ucp"]["version"],
            "profile_url": f"{PUBLIC_URL}/profile.json",
            "merchant_url": ", ".join(m.url for m in merchants),
        },
        "merchant": {
            "reachable": bool(online),
            "status": 200 if online else 0,
            "latency_ms": max(latency for _, latency in probes),
            "name": f"{len(online)} of {len(merchants)} stores online",
        },
        # One row per store for the sidebar; the first listed category is the main one.
        "stores": [
            {
                "id": m.id,
                "name": m.name,
                "url": m.url,
                "logo": m.logo,
                "category": m.categories[0] if m.categories else None,
                "online": status == 200 and not m.error,
            }
            for m, (status, _) in zip(merchants, probes)
        ],
    }


@app.get("/api/merchants")
async def list_merchants():
    return [m.summary() for m in registry.all()]


# ------------------------------------------------------------ developer routes

# Not attached to the app unless ENABLE_DEV_ROUTES=1 (see include_dev_routes at the end of
# this file). They need no login: the exchange log holds every shopper's names, emails,
# addresses and cart and checkout keys, and /api/mcp/* acts on stores under this platform's
# identity. Without the setting these paths do not exist and answer 404.
dev_routes = APIRouter()


@dev_routes.get("/api/exchanges")
async def list_exchanges(limit: int = 40):
    return {"exchanges": exchanges[:max(1, min(limit, MAX_EXCHANGES))], "total": len(exchanges)}


@dev_routes.delete("/api/exchanges")
async def clear_exchanges():
    exchanges.clear()
    return Response(status_code=204)


# ------------------------------------------- direct catalog, cart, checkout


class GetCartRequest(BaseModel):
    id: str


class MCPUpdateCartRequest(BaseModel):
    id: str
    cart: CartUpdateRequest


class CancelCartRequest(BaseModel):
    id: str


class CheckoutCreateMCPRequest(CheckoutCreateRequest):
    # UCP lets a checkout start from an existing cart (cart_id) instead of line items.
    line_items: list[LineItemCreateRequest] | None = None
    cart_id: str | None = None


class GetCheckoutRequest(BaseModel):
    id: str


class MCPUpdateCheckoutRequest(BaseModel):
    id: str
    checkout: CheckoutUpdateRequest


# Used by the complete (payment) endpoint, which is switched off for now.
# class MCPCompleteCheckoutRequest(BaseModel):
#     id: str
#     checkout: CheckoutCompleteRequest


class CancelCheckoutRequest(BaseModel):
    id: str


@dev_routes.post("/api/mcp/catalog/search/")
async def search_products_mcp(query: SearchRequest, merchant: str = DEFAULT_MERCHANT):
    """Search products via an MCP client."""
    response = await call_catalog(merchant, "search_catalog", {"query": query.query})
    return response.get("products")


@dev_routes.post("/api/mcp/catalog/lookup")
async def lookup_products_mcp(request: LookupRequest, merchant: str = DEFAULT_MERCHANT):
    """
    Lookup one or more products via an MCP client.
    Requires a list of one or more valid product IDs.
    The response from the MCP server can be one of three possible options:
        1. Success: A list of one or more products.
        2. Partial success: Not all specified products were found. Messages data indicates which products could not be found and why.
        3. Error: Not a single product specified by the product IDs could be found.
    """
    response = await call_catalog(merchant, "lookup_catalog", {"ids": sorted(set(request.ids))})
    products = response.get("products") or []
    messages = response.get("messages") or []
    if not products:
        logger.info("No products found. Ensure entered IDs are valid.")
        return messages
    if not messages:
        return products
    logger.info("Product search returned partial results. Some IDs are invalid.")
    for message in messages:
        logger.info(f"Type: {message.get('type')}, Code: {message.get('code')}, Content: {message.get('content')}")
    return {"products": products, "messages": messages}


@dev_routes.post("/api/mcp/catalog/product")
async def get_product_detail(request: GetProductRequest, merchant: str = DEFAULT_MERCHANT):
    response = await call_catalog(merchant, "get_product", {"id": request.id})
    if response.get("product"):
        return response["product"]
    logger.info("No products found. Ensure entered IDs are valid.")
    return response.get("messages") or []


@dev_routes.post("/api/mcp/cart/create")
async def create_cart_mcp(request: CartCreateRequest, merchant: str = DEFAULT_MERCHANT):
    """
    Create a new cart via an MCP client.
    Expects a list of Variant IDs and quantities.
    """
    cart = request.model_dump(mode="json", exclude_none=True)
    return check_ucp_status(await call_store(merchant, "create_cart", {"cart": cart}), "Cart creation")


@dev_routes.post("/api/mcp/cart/get")
async def get_cart_mcp(request: GetCartRequest, merchant: str = DEFAULT_MERCHANT):
    """
    Fetch an existing cart via an MCP client.
    Expects a valid Cart ID.
    """
    return check_ucp_status(await call_store(merchant, "get_cart", {"id": request.id}), "Cart fetch")


@dev_routes.post("/api/mcp/cart/update")
async def update_cart_mcp(request: MCPUpdateCartRequest, merchant: str = DEFAULT_MERCHANT):
    """
    Update an existing cart via an MCP client.
    UCP: the platform must send the entire cart; line_items fully replaces the cart's contents.
    """
    cart = request.cart.model_dump(mode="json", exclude_none=True)
    return check_ucp_status(await call_store(merchant, "update_cart", {"id": request.id, "cart": cart}), "Cart update")


@dev_routes.post("/api/mcp/cart/cancel")
async def cancel_cart_mcp(request: CancelCartRequest, merchant: str = DEFAULT_MERCHANT):
    """Cancel an existing cart via an MCP client."""
    response = check_ucp_status(await call_store(merchant, "cancel_cart", {"id": request.id}), "Cart cancellation")
    logger.info(f"Cart cancelled: {request.id}")
    return response


@dev_routes.post("/api/mcp/checkout/create")
async def create_checkout_mcp(request: CheckoutCreateMCPRequest, merchant: str = DEFAULT_MERCHANT):
    """
    Create a checkout via an MCP client.
    Accepts either a cart_id (cart-to-checkout conversion) or line_items directly.
    """
    checkout = request.model_dump(mode="json", exclude_none=True)
    if not checkout.get("cart_id") and not checkout.get("line_items"):
        raise HTTPException(status_code=400, detail="Provide either cart_id or line_items")
    if checkout.get("cart_id"):
        # The store takes the items from the cart; line_items is still a required field.
        checkout.setdefault("line_items", [])
    return check_ucp_status(await call_store(merchant, "create_checkout", {"checkout": checkout}), "Checkout creation")


@dev_routes.post("/api/mcp/checkout/get")
async def get_checkout_mcp(request: GetCheckoutRequest, merchant: str = DEFAULT_MERCHANT):
    """
    Fetch an existing checkout via an MCP client.
    Expects a valid Checkout ID.
    """
    return check_ucp_status(await call_store(merchant, "get_checkout", {"id": request.id}), "Checkout fetch")


@dev_routes.post("/api/mcp/checkout/update")
async def update_checkout_mcp(request: MCPUpdateCheckoutRequest, merchant: str = DEFAULT_MERCHANT):
    """
    Update an existing checkout via an MCP client.
    Note: The checkout payload is a full replacement of the session state.
    """
    checkout = request.checkout.model_dump(mode="json", exclude_none=True)
    return check_ucp_status(
        await call_store(merchant, "update_checkout", {"id": request.id, "checkout": checkout}), "Checkout update"
    )


# Payment is switched off for now; uncomment to bring back placing the order
# (also uncomment MCPCompleteCheckoutRequest and the CheckoutCompleteRequest import).
# @dev_routes.post("/api/mcp/checkout/complete")
# async def complete_checkout_mcp(request: MCPCompleteCheckoutRequest, merchant: str = DEFAULT_MERCHANT):
#     ...


@dev_routes.post("/api/mcp/checkout/cancel")
async def cancel_checkout_mcp(request: CancelCheckoutRequest, merchant: str = DEFAULT_MERCHANT):
    """Cancel an existing checkout via an MCP client."""
    response = check_ucp_status(await call_store(merchant, "cancel_checkout", {"id": request.id}), "Checkout cancellation")
    logger.info(f"Checkout cancelled: {request.id}")
    return response


def include_dev_routes(target: FastAPI) -> bool:
    """Attach the developer routes when ENABLE_DEV_ROUTES=1; returns whether it did.

    Read after load_dotenv(), so the setting can live in .env for local work. Leave it
    unset on Heroku.
    """
    if os.getenv("ENABLE_DEV_ROUTES") != "1":
        return False
    target.include_router(dev_routes)
    logger.warning("Developer routes are on (/api/exchanges, /api/mcp/*): they need no login. "
                   "Never set ENABLE_DEV_ROUTES in production.")
    return True


include_dev_routes(app)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("client:app", host="127.0.0.1", port=PORT)
