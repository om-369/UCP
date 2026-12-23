import httpx

_client: httpx.AsyncClient | None = None

def open_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            timeout=15.0,
            follow_redirects=False,
            limits=httpx.Limits(max_connections=50, max_keepalive_connections=10),
        )
    return _client

def shared() -> httpx.AsyncClient:
    return _client or open_client()

async def close_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
