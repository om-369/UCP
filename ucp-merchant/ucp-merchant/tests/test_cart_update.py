import asyncio
import json
import unittest

from cart import CARTS


class UpdateCartTests(unittest.TestCase):
    def setUp(self):
        CARTS.clear()

    def test_mcp_update_cart_prints_request_and_response(self):
        # Import the app first so server modules initialize in startup order.
        import ucp_server  # noqa: F401
        from fastmcp import Client
        from mcp_server import mcp

        meta = {
            "ucp-agent": {
                "profile": "https://platform.example/.well-known/ucp"
            }
        }

        async def create_then_update():
            async with Client(mcp) as client:
                created = await client.call_tool(
                    "create_cart",
                    {
                        "cart": {
                            "line_items": [
                                {"item": {"id": "WIDGET-001"}, "quantity": 2}
                            ]
                        },
                        "meta": meta,
                    },
                )
                created_cart = created.structured_content
                cart_id = created_cart["id"]

                # update_cart receives the complete desired item list:
                # the existing product and the newly added product.
                update_arguments = {
                    "id": cart_id,
                    "cart": {
                        "line_items": [
                            {
                                "id": created_cart["line_items"][0]["id"],
                                "item": {"id": "WIDGET-001"},
                                "quantity": 2,
                            },
                            {
                                "id": "li_widget_002",
                                "item": {"id": "WIDGET-002"},
                                "quantity": 1,
                            },
                        ]
                    },
                    "meta": meta,
                }

                print("\nMCP update_cart request arguments:")
                print(json.dumps(update_arguments, indent=2))

                result = await client.call_tool("update_cart", update_arguments)
                return update_arguments, result

        request, result = asyncio.run(create_then_update())
        response = result.structured_content

        print("MCP update_cart response structured_content:")
        print(json.dumps(response, indent=2))

        self.assertFalse(result.is_error)
        self.assertEqual(response["id"], request["id"])
        self.assertEqual(len(response["line_items"]), 2)
        self.assertEqual(
            [line["item"]["id"] for line in response["line_items"]],
            ["WIDGET-001", "WIDGET-002"],
        )
        self.assertEqual(
            [line["quantity"] for line in response["line_items"]],
            [2, 1],
        )
        self.assertEqual(response["line_items"][1]["id"], "li_widget_002")
        self.assertEqual(response["totals"][0]["amount"], 3997)
        self.assertEqual(response["totals"][1]["amount"], 3997)


if __name__ == "__main__":
    unittest.main()
