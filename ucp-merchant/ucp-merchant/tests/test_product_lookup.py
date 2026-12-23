import asyncio
import unittest


class ProductLookupTests(unittest.TestCase):
    def call_get_product(self, product_id):
        import ucp_server  # noqa: F401
        from fastmcp import Client
        from mcp_server import mcp

        async def call():
            async with Client(mcp) as client:
                return await client.call_tool(
                    "get_product",
                    {"catalog": {"id": product_id}, "meta": {}},
                )

        return asyncio.run(call())

    def test_returns_catalog_lookup_and_client_product_shapes(self):
        result = self.call_get_product("1")

        self.assertFalse(result.is_error)
        response = result.structured_content
        self.assertEqual(response["products"][0]["id"], "1")
        self.assertEqual(response["product"]["id"], "1")
        self.assertEqual(response["product"]["variants"][0]["id"], "1-default")

    def test_resolves_the_default_variant_id(self):
        result = self.call_get_product("1-default")

        self.assertFalse(result.is_error)
        self.assertEqual(result.structured_content["product"]["id"], "1")

    def test_returns_not_found_for_unknown_product(self):
        result = self.call_get_product("missing")

        self.assertFalse(result.is_error)
        response = result.structured_content
        self.assertEqual(response["ucp"]["status"], "error")
        self.assertEqual(response["messages"][0]["code"], "not_found")

    def test_discovery_advertises_request_local_mcp_endpoint(self):
        from fastapi.testclient import TestClient
        from ucp_server import app

        with TestClient(app, base_url="http://merchant.test") as client:
            response = client.get("/.well-known/ucp")

        self.assertEqual(response.status_code, 200)
        services = response.json()["ucp"]["services"]["dev.ucp.shopping"]
        mcp_service = next(service for service in services if service["transport"] == "mcp")
        self.assertEqual(mcp_service["endpoint"], "http://merchant.test/ucpmcp/mcp")

    def test_discovery_uses_forwarded_https_scheme(self):
        from fastapi.testclient import TestClient
        from ucp_server import app

        with TestClient(app, base_url="http://merchant.test") as client:
            response = client.get(
                "/.well-known/ucp",
                headers={"x-forwarded-proto": "https"},
            )

        self.assertEqual(response.status_code, 200)
        services = response.json()["ucp"]["services"]["dev.ucp.shopping"]
        mcp_service = next(service for service in services if service["transport"] == "mcp")
        self.assertEqual(mcp_service["endpoint"], "https://merchant.test/ucpmcp/mcp")

    def test_discovery_uses_https_for_cloud_run_hosts(self):
        from fastapi.testclient import TestClient
        from ucp_server import app

        with TestClient(
            app,
            base_url="http://ucp-merchant-783848715572.asia-south1.run.app",
        ) as client:
            response = client.get(
                "/.well-known/ucp",
                headers={"x-forwarded-proto": "http"},
            )

        self.assertEqual(response.status_code, 200)
        services = response.json()["ucp"]["services"]["dev.ucp.shopping"]
        mcp_service = next(service for service in services if service["transport"] == "mcp")
        self.assertEqual(
            mcp_service["endpoint"],
            "https://ucp-merchant-783848715572.asia-south1.run.app/ucpmcp/mcp",
        )
