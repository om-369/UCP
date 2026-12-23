import copy
import asyncio
import json
import unittest

from cart import CARTS, create_cart
from exceptions import InvalidRequestError, OutOfStockError
from ucp_sdk.models.schemas.shopping.cart_create_request import CartCreateRequest


class CreateCartTests(unittest.TestCase):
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

    def make_request(self, line_items):
        return CartCreateRequest.model_validate({"line_items": line_items})

    def test_creates_cart_with_catalog_details_and_totals(self):
        request = self.make_request(
            [{"item": {"id": "WIDGET-001"}, "quantity": 2}]
        )

        cart = create_cart(request, self.products)

        self.assertTrue(cart.id.startswith("cart_"))
        self.assertEqual(cart.currency, "USD")
        self.assertEqual(len(cart.line_items), 1)
        line = cart.line_items[0]
        self.assertEqual(line.item.id, "WIDGET-001")
        self.assertEqual(line.item.title, "Wireless Headphones")
        self.assertEqual(line.item.price, 999)
        self.assertEqual(line.quantity, 2)
        self.assertEqual([total.amount for total in line.totals], [1998, 1998])
        self.assertEqual([total.amount for total in cart.totals], [1998, 1998])
        self.assertIs(CARTS[cart.id], cart)

    def test_rejects_unknown_product(self):
        request = self.make_request(
            [{"item": {"id": "UNKNOWN-SKU"}, "quantity": 1}]
        )

        with self.assertRaises(InvalidRequestError):
            create_cart(request, self.products)

    def test_rejects_quantity_above_stock(self):
        request = self.make_request(
            [{"item": {"id": "WIDGET-001"}, "quantity": 51}]
        )

        with self.assertRaises(OutOfStockError):
            create_cart(request, self.products)

    def test_rejects_mixed_currency_products(self):
        products = copy.deepcopy(self.products)
        products["INR-001"] = {
            **products["WIDGET-001"],
            "id": "INR-001",
            "currency": "INR",
        }
        request = self.make_request(
            [
                {"item": {"id": "WIDGET-001"}, "quantity": 1},
                {"item": {"id": "INR-001"}, "quantity": 1},
            ]
        )

        with self.assertRaises(InvalidRequestError):
            create_cart(request, products)

    def test_mcp_create_cart_tool_prints_request_and_response(self):
        # Load the app first so the server modules initialize in their normal order.
        import ucp_server  # noqa: F401
        from fastmcp import Client
        from mcp_server import mcp

        tool_arguments = {
            "cart": {
                "line_items": [
                    {"item": {"id": "WIDGET-001"}, "quantity": 2}
                ]
            },
            "meta": {
                "ucp-agent": {
                    "profile": "https://platform.example/.well-known/ucp"
                }
            },
        }

        print("\nMCP create_cart request arguments:")
        print(json.dumps(tool_arguments, indent=2))

        async def call_tool():
            async with Client(mcp) as client:
                return await client.call_tool("create_cart", tool_arguments)

        result = asyncio.run(call_tool())
        response = result.structured_content

        print("MCP create_cart response structured_content:")
        print(json.dumps(response, indent=2))

        self.assertFalse(result.is_error)
        self.assertEqual(response["line_items"][0]["item"]["id"], "WIDGET-001")
        self.assertEqual(response["line_items"][0]["quantity"], 2)
        self.assertEqual(response["totals"][0]["amount"], 1998)


if __name__ == "__main__":
    unittest.main()
