"""Latency profile of the app's own work per request, for the performance report.

    uv run python scripts/profile_api.py              # timings and pass/fail
    uv run python scripts/profile_api.py --html       # also writes scripts/profile_api.html (pyinstrument)
    uv run python scripts/profile_api.py --json FILE  # also writes the raw figures as JSON

Creates a throwaway database schema, calls the real API through FastAPI's test client,
and drops the schema at the end, so real data is never touched. Partner stores and the
AI model are not called: their response times are outside the app's control.

Method: each endpoint is called RUNS times. The first call is reported separately (it
includes opening the database pool); the median and maximum of the others are reported.

Pass criteria:
- a read-only request (no database write) finishes in under READ_BUDGET_MS;
- with LOAD_REQUESTS requests at once, no endpoint stalls the event loop for more than
  STALL_BUDGET_MS, so one slow request never holds up other shoppers.
"""

import argparse
import asyncio
import json
import os
import statistics
import sys
import time
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND / ".env")
for setting in ("DEMO_USER", "DEMO_PASSWORD", "PROFILE", "ENABLE_DEV_ROUTES", "SIGNUP_LIMIT_PER_HOUR"):
    os.environ.pop(setting, None)

import httpx  # noqa: E402
import psycopg  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import client  # noqa: E402
import db  # noqa: E402
import profile_store  # noqa: E402

RUNS = 6
READ_BUDGET_MS = 150
STALL_BUDGET_MS = 50
LOAD_REQUESTS = 8
USER, PASSWORD = "profiler", "profiler-password"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200_000   # a ~200 KB upload, the size of a downscaled photo


async def fake_reply(*args, **kwargs) -> dict:
    """Stands in for the AI model, so only the app's own upload handling is timed."""
    return {"session_id": "s", "blocks": [], "suggestions": [], "state": {}}


def timed(call) -> float:
    started = time.perf_counter()
    response = call()
    elapsed = (time.perf_counter() - started) * 1000
    if response.status_code >= 400:
        raise RuntimeError(f"{response.request.method} {response.request.url.path}: {response.status_code}")
    return elapsed


def measure(name: str, work: str, writes: bool, call) -> dict:
    times = [timed(call) for _ in range(RUNS)]
    rest = times[1:]
    median = statistics.median(rest)
    result = {"endpoint": name, "work": work, "writes": writes, "first_ms": round(times[0]),
              "median_ms": round(median), "max_ms": round(max(rest))}
    result["status"] = "write" if writes else ("pass" if median < READ_BUDGET_MS else "over budget")
    return result


async def worst_stall(make_request) -> tuple[float, float]:
    """Longest event-loop stall (ms) and total time (s) while LOAD_REQUESTS run at once."""
    stalls: list[float] = []
    done = asyncio.Event()
    tick_s = 0.005

    async def ticker():
        # Each wait should time out after tick_s; any lateness is time the loop was blocked.
        while not done.is_set():
            started = time.perf_counter()
            try:
                await asyncio.wait_for(done.wait(), timeout=tick_s)
            except TimeoutError:
                stalls.append((time.perf_counter() - started - tick_s) * 1000)

    transport = httpx.ASGITransport(app=client.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://profile") as http:
        tick = asyncio.create_task(ticker())
        started = time.perf_counter()
        responses = await asyncio.gather(*(make_request(http, n) for n in range(LOAD_REQUESTS)))
        wall = time.perf_counter() - started
        done.set()
        await tick
    failed = [r.status_code for r in responses if r.status_code >= 400]
    if failed:
        raise RuntimeError(f"load run failed: {failed}")
    return max(stalls), wall


def load_checks(token: str) -> list[dict]:
    headers = {"Authorization": f"Bearer {token}"}
    run_id = uuid.uuid4().hex[:6]
    cases = {
        "POST /api/login": lambda http, n: http.post("/api/login", json={"username": USER, "password": PASSWORD}),
        "POST /api/signup": lambda http, n: http.post("/api/signup", json={"username": f"load{run_id}{n}",
                                                                          "password": "load-password"}),
        "GET /api/profile": lambda http, n: http.get("/api/profile", headers=headers),
        "PATCH /api/profile": lambda http, n: http.patch("/api/profile", headers=headers,
                                                         json={"address": {"city": f"City {n}"}}),
    }
    results = []
    for name, make in cases.items():
        stall, wall = asyncio.run(worst_stall(make))
        results.append({"endpoint": name, "max_stall_ms": round(stall), "total_s": round(wall, 2),
                        "status": "pass" if stall < STALL_BUDGET_MS else "stalls"})
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--html", action="store_true", help="also write a pyinstrument call profile")
    parser.add_argument("--json", type=Path, help="also write the raw figures to this file")
    args = parser.parse_args()

    schema = f"profile_{uuid.uuid4().hex}"
    with psycopg.connect(**db.settings(), autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema}"')
    db.SCHEMA = schema
    client.agent.reply = fake_reply
    try:
        started = time.perf_counter()
        with psycopg.connect(**db.settings()) as conn:
            conn.execute("SELECT 1")
        new_connection_ms = round((time.perf_counter() - started) * 1000)

        auth.init_auth()
        profile_store.init_db()
        auth.create_user(USER, PASSWORD)
        api = TestClient(client.app)
        token = api.post("/api/login", json={"username": USER, "password": PASSWORD}).json()["token"]
        api.headers["Authorization"] = f"Bearer {token}"
        signups = iter(range(10_000))

        profiler = None
        if args.html:
            from pyinstrument import Profiler
            profiler = Profiler(interval=0.001)
            profiler.start()

        results = [
            measure("GET /api/me", "login check", False, lambda: api.get("/api/me")),
            measure("GET /api/profile", "login check + profile read", False, lambda: api.get("/api/profile")),
            measure("POST /api/cart", "login check + session lookup (no store call)", False,
                    lambda: api.post("/api/cart", json={"session_id": None})),
            measure("POST /api/checkout/status", "login check + session (no open checkout)", False,
                    lambda: api.post("/api/checkout/status", json={"session_id": "s"})),
            measure("POST /api/chat/image", "login check + upload checks + encoding (model not called)", False,
                    lambda: api.post("/api/chat/image", data={"message": "like this"},
                                     files={"image": ("photo.jpg", JPEG, "image/jpeg")})),
            measure("PATCH /api/profile", "writes the profile and address", True,
                    lambda: api.patch("/api/profile", json={"address": {"city": "Los Angeles"}})),
            measure("POST /api/login", "rate-limit check + password hash + token write", True,
                    lambda: api.post("/api/login", json={"username": USER, "password": PASSWORD})),
            measure("POST /api/signup", "sign-up cap + account + profile + token", True,
                    lambda: api.post("/api/signup", json={"username": f"new{uuid.uuid4().hex[:8]}{next(signups)}",
                                                          "password": "new-password"})),
        ]
        if profiler:
            profiler.stop()
            out = Path(__file__).with_suffix(".html")
            out.write_text(profiler.output_html(), encoding="utf-8")
            print(f"Call profile written to {out.name}")

        loads = load_checks(token)
    finally:
        db.close_pool()
        with psycopg.connect(**db.settings(), autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA "{schema}" CASCADE')

    print(f"New database connection (no pool): {new_connection_ms} ms\n")
    print(f"{'ENDPOINT':28} {'FIRST':>7} {'MEDIAN':>7} {'MAX':>7}  RESULT")
    for r in results:
        print(f"{r['endpoint']:28} {r['first_ms']:>5} ms {r['median_ms']:>5} ms {r['max_ms']:>5} ms  {r['status']}")
    print(f"\nEvent loop with {LOAD_REQUESTS} requests at once (budget {STALL_BUDGET_MS} ms):")
    for r in loads:
        print(f"{r['endpoint']:28} longest stall {r['max_stall_ms']:>4} ms, all done in {r['total_s']} s  {r['status']}")

    reads_ok = all(r["status"] != "over budget" for r in results)
    loop_ok = all(r["status"] == "pass" for r in loads)
    print(f"\nRead budget ({READ_BUDGET_MS} ms): {'PASS' if reads_ok else 'FAIL'}"
          f"   Event loop: {'PASS' if loop_ok else 'FAIL'}")
    if args.json:
        args.json.write_text(json.dumps({"new_connection_ms": new_connection_ms, "endpoints": results,
                                         "load": loads, "reads_ok": reads_ok, "loop_ok": loop_ok}, indent=2))
    return 0 if reads_ok and loop_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
