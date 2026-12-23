import asyncio
import re
import unittest

from dependencies import search_products_across_merchants
from ucp_server_multi import PRODUCTS


class CatalogSearchTests(unittest.TestCase):
    def test_t_shirt_query_returns_every_matching_catalog_variant(self):
        expected_ids = {
            product_id
            for product_id, product in PRODUCTS.items()
            if re.search(r"\bt[- ]?shirts?\b", product["description"], re.IGNORECASE)
        }
        self.assertTrue(expected_ids)

        products = asyncio.run(search_products_across_merchants("t shirts"))
        actual_ids = {product.id for product in products}

        self.assertTrue(expected_ids.issubset(actual_ids))

    def test_search_matches_every_catalog_product_regardless_of_word_order(self):
        for product_id, product in PRODUCTS.items():
            with self.subTest(product_id=product_id):
                words = re.findall(r"[a-z0-9]+", product["title"], re.IGNORECASE)
                query = " ".join(reversed(words))
                results = asyncio.run(search_products_across_merchants(query))

                self.assertIn(product_id, {result.id for result in results})

    def test_mcp_search_returns_matching_products(self):
        import ucp_server  # noqa: F401
        from fastmcp import Client
        from mcp_server import mcp

        product_id, product = next(iter(PRODUCTS.items()))

        async def search():
            async with Client(mcp) as client:
                return await client.call_tool(
                    "search_catalog",
                    {"catalog": {"query": product["title"]}, "meta": {}},
                )

        result = asyncio.run(search())

        self.assertFalse(result.is_error)
        self.assertEqual(
            {product["id"] for product in result.structured_content["products"]},
            {product_id},
        )

    def test_empty_query_returns_no_products(self):
        products = asyncio.run(search_products_across_merchants(" - "))

        self.assertEqual(products, [])


if __name__ == "__main__":
    unittest.main()
