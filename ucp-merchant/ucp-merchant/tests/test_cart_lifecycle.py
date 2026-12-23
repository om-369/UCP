import asyncio
import json
import unittest

from cart import CARTS


class CartLifecycleTests(unittest.TestCase):
    def setUp(self):
        CARTS.clear()

    def test_create_get_update_cancel_get_same_cart_id(self):
        # Load app modules first so the MCP server initializes in startup order.
        import ucp_server  # noqa: F401
        from fastmcp import Client
        from mcp_server import mcp

        meta = {
            "ucp-agent": {
                "profile": "https://platform.example/.well-known/ucp"
            }
        }

        async def run_cart_lifecycle():
            async with Client(mcp) as client:
                created = await self.call_and_print(
                    client,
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
                self.assertFalse(created.is_error)
                cart_id = created.structured_content["id"]

                first_get = await self.call_and_print(
                    client,
                    "get_cart",
                    {"id": cart_id, "meta": meta},
                )
                self.assertFalse(first_get.is_error)
                self.assertEqual(first_get.structured_content["id"], cart_id)

                updated = await self.call_and_print(
                    client,
                    "update_cart",
                    {
                        "id": cart_id,
                        "cart": {
                            "line_items": [
                                {
                                    "item": {"id": "WIDGET-001"},
                                    "quantity": 2,
                                },
                                {
                                    "item": {"id": "WIDGET-002"},
                                    "quantity": 1,
                                },
                            ]
                        },
                        "meta": meta,
                    },
                )
                self.assertFalse(updated.is_error)
                self.assertEqual(updated.structured_content["id"], cart_id)
                self.assertEqual(len(updated.structured_content["line_items"]), 2)
                self.assertEqual(updated.structured_content["totals"][0]["amount"], 3997)
                updated_lines = updated.structured_content["line_items"]
                self.assertEqual(
                    updated_lines[0]["id"],
                    created.structured_content["line_items"][0]["id"],
                )
                self.assertTrue(updated_lines[1]["id"])
                self.assertNotEqual(updated_lines[0]["id"], updated_lines[1]["id"])

                second_get = await self.call_and_print(
                    client,
                    "get_cart",
                    {"id": cart_id, "meta": meta},
                )
                self.assertFalse(second_get.is_error)
                self.assertEqual(second_get.structured_content["id"], cart_id)
                self.assertEqual(
                    second_get.structured_content["totals"][0]["amount"],
                    3997,
                )

                canceled = await self.call_and_print(
                    client,
                    "cancel_cart",
                    {
                        "id": cart_id,
                        "meta": {
                            **meta,
                            "idempotency-key": "cancel-lifecycle-test-001",
                        },
                    },
                )
                self.assertFalse(canceled.is_error)
                self.assertEqual(canceled.structured_content["id"], cart_id)
                self.assertEqual(len(canceled.structured_content["line_items"]), 2)
                self.assertNotIn(cart_id, CARTS)

                after_cancel = await self.call_and_print(
                    client,
                    "get_cart",
                    {"id": cart_id, "meta": meta},
                )
                self.assertFalse(after_cancel.is_error)

                error_response = after_cancel.structured_content
                self.assertEqual(error_response["ucp"]["status"], "error")
                self.assertEqual(
                    error_response["messages"][0]["code"],
                    "not_found",
                )

        asyncio.run(run_cart_lifecycle())

    async def call_and_print(self, client, tool_name, arguments):
        print(f"\nMCP {tool_name} request arguments:")
        print(json.dumps(arguments, indent=2))

        result = await client.call_tool(tool_name, arguments)
        if result.structured_content is not None:
            response = result.structured_content
        else:
            response = {
                "is_error": result.is_error,
                "content": [
                    getattr(block, "text", str(block))
                    for block in result.content
                ],
            }

        print(f"MCP {tool_name} response:")
        print(json.dumps(response, indent=2))
        return result


if __name__ == "__main__":
    unittest.main()
