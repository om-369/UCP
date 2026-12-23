import asyncio
import json
import unittest

from cart import CARTS


class CancelCartTests(unittest.TestCase):
    def setUp(self):
        CARTS.clear()

    def test_mcp_cancel_cart_prints_request_and_response(self):
        # Import the app first so server modules initialize in startup order.
        import ucp_server  # noqa: F401
        from fastmcp import Client
        from mcp_server import mcp

        meta = {
            "ucp-agent": {
                "profile": "https://platform.example/.well-known/ucp"
            },
            "idempotency-key": "cancel-test-key-001",
        }

        async def create_then_cancel():
            async with Client(mcp) as client:
                created = await client.call_tool(
                    "create_cart",
                    {
                        "cart": {
                            "line_items": [
                                {"item": {"id": "WIDGET-001"}, "quantity": 2}
                            ]
                        },
                        "meta": {
                            "ucp-agent": meta["ucp-agent"],
                        },
                    },
                )
                created_cart = created.structured_content
                cancel_arguments = {
                    "id": created_cart["id"],
                    "meta": meta,
                }

                print("\nMCP cancel_cart request arguments:")
                print(json.dumps(cancel_arguments, indent=2))

                result = await client.call_tool("cancel_cart", cancel_arguments)
                return created_cart, cancel_arguments, result

        created_cart, request, result = asyncio.run(create_then_cancel())
        response = result.structured_content

        print("MCP cancel_cart response structured_content:")
        print(json.dumps(response, indent=2))

        self.assertFalse(result.is_error)
        self.assertEqual(response["id"], request["id"])
        self.assertEqual(response["line_items"], created_cart["line_items"])
        self.assertEqual(response["currency"], created_cart["currency"])
        self.assertEqual(response["totals"], created_cart["totals"])
        self.assertNotIn(request["id"], CARTS)


if __name__ == "__main__":
    unittest.main()
