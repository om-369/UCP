import asyncio
import json
import unittest

from cart import CARTS, create_cart, get_cart
from exceptions import ResourceNotFoundError
from ucp_sdk.models.schemas.shopping.cart_create_request import CartCreateRequest


class GetCartTests(unittest.TestCase):
    def setUp(self):
        CARTS.clear()
        self.products = {
            "WIDGET-001": {
                "id": "WIDGET-001",
                "title": "Wireless Headphones",
                "price_in_minor_units": 999,
                "currency": "USD",
                "stock": 50,
                "image_url": "https://example.com/headphones.jpg",
            }
        }

    def create_sample_cart(self):
        request = CartCreateRequest.model_validate(
            {
                "line_items": [
                    {"item": {"id": "WIDGET-001"}, "quantity": 2}
                ]
            }
        )
        return create_cart(request, self.products)

    def test_returns_existing_cart(self):
        created = self.create_sample_cart()

        retrieved = get_cart(created.id)

        self.assertIs(retrieved, created)
        self.assertEqual(retrieved.id, created.id)
        self.assertEqual(retrieved.line_items[0].item.id, "WIDGET-001")
        self.assertEqual(retrieved.totals[0].amount, 1998)

    def test_unknown_cart_raises_not_found(self):
        with self.assertRaises(ResourceNotFoundError):
            get_cart("cart_does_not_exist")

    def test_mcp_get_cart_returns_created_cart(self):
        # Load app modules in server startup order before connecting in-process.
        import ucp_server  # noqa: F401
        from fastmcp import Client
        from mcp_server import mcp

        meta = {
            "ucp-agent": {
                "profile": "https://platform.example/.well-known/ucp"
            }
        }

        async def create_then_get():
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
                cart_id = created.structured_content["id"]
                get_arguments = {"id": cart_id, "meta": meta}
                print("\nMCP get_cart request arguments:")
                print(json.dumps(get_arguments, indent=2))

                retrieved = await client.call_tool("get_cart", get_arguments)
                return created.structured_content, retrieved

        created_data, result = asyncio.run(create_then_get())
        response = result.structured_content

        print("MCP get_cart response structured_content:")
        print(json.dumps(response, indent=2))

        self.assertFalse(result.is_error)
        self.assertEqual(response["id"], created_data["id"])
        self.assertEqual(
            response["line_items"],
            created_data["line_items"],
        )
        self.assertEqual(response["totals"], created_data["totals"])


if __name__ == "__main__":
    unittest.main()
