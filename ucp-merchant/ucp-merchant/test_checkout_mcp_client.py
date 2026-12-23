#!/usr/bin/env python3
"""End-to-end test of the checkout tools over the real MCP transport,
mirroring how ucp-client's call_mcp() builds requests (meta + idempotency-key)."""

import asyncio
import json
import sys
import uuid

from fastmcp import Client

MCP_URL = "http://localhost:8000/ucpmcp/mcp"
IDEMPOTENT_TOOLS = {"complete_checkout", "cancel_checkout"}


def build_arguments(tool: str, arguments: dict) -> dict:
    meta = {"ucp-agent": {"profile": "http://localhost:7000/profile.json"}}
    if tool in IDEMPOTENT_TOOLS:
        meta["idempotency-key"] = str(uuid.uuid4())
    return {"meta": meta, **arguments}


async def call(client: Client, tool: str, arguments: dict) -> dict:
    args = build_arguments(tool, arguments)
    result = await client.call_tool(tool, args)
    response = result.structured_content
    if response is None:
        text = next((b.text for b in result.content if hasattr(b, "text")), "")
        response = json.loads(text)
    print(f"  -> {tool}({json.dumps({k: v for k, v in arguments.items()})})")
    print(f"  <- status={response.get('status')} ucp.status={response.get('ucp', {}).get('status')}")
    return response


async def main():
    ok = True
    async with Client(MCP_URL) as client:

        print("=" * 60)
        print("End-to-end checkout lifecycle over real MCP transport")
        print("=" * 60)

        print("\n[1] create_checkout")
        created = await call(client, "create_checkout", {"checkout": {
            "line_items": [{"item": {"id": "WIDGET-001"}, "quantity": 1}]
        }})
        checkout_id = created["id"]
        assert created["status"] == "incomplete"

        print("\n[2] update_checkout (line items only)")
        updated = await call(client, "update_checkout", {
            "id": checkout_id,
            "checkout": {
                "line_items": [
                    {"item": {"id": "WIDGET-001"}, "quantity": 2},
                    {"item": {"id": "WIDGET-002"}, "quantity": 1},
                ]
            }
        })
        assert updated["status"] == "incomplete", updated["status"]
        assert len(updated["line_items"]) == 2

        print("\n[3] update_checkout (with buyer -> ready_for_complete)")
        updated = await call(client, "update_checkout", {
            "id": checkout_id,
            "checkout": {
                "line_items": [
                    {"item": {"id": "WIDGET-001"}, "quantity": 2},
                    {"item": {"id": "WIDGET-002"}, "quantity": 1},
                ],
                "buyer": {"email": "shopper@example.com", "first_name": "Ada"}
            }
        })
        assert updated["status"] == "ready_for_complete", updated["status"]

        print("\n[4] get_checkout (sanity check of persisted state)")
        fetched = await call(client, "get_checkout", {"id": checkout_id})
        assert fetched["status"] == "ready_for_complete"
        assert fetched["buyer"]["email"] == "shopper@example.com"

        print("\n[5] complete_checkout")
        completed = await call(client, "complete_checkout", {
            "id": checkout_id,
            "checkout": {"payment": {"instrument": {"type": "mock_instrument"}}}
        })
        assert completed["status"] == "completed", completed["status"]
        assert completed.get("order", {}).get("id")

        print("\n[6] cancel_checkout on a fresh checkout")
        created_2 = await call(client, "create_checkout", {"checkout": {
            "line_items": [{"item": {"id": "WIDGET-003"}, "quantity": 1}]
        }})
        canceled = await call(client, "cancel_checkout", {"id": created_2["id"]})
        assert canceled["status"] == "canceled", canceled["status"]

        print("\n[7] cancel_checkout on the already-completed checkout (error path)")
        err = await call(client, "cancel_checkout", {"id": checkout_id})
        assert err.get("ucp", {}).get("status") == "error" or "messages" in err, err

    print("\n" + "=" * 60)
    print("All end-to-end MCP checkout tests passed!" if ok else "FAILED")
    print("=" * 60)
    return ok


if __name__ == "__main__":
    success = asyncio.run(main())
    sys.exit(0 if success else 1)
