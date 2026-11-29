#!/usr/bin/env python3
"""Tests for the MCP surface of the Store Link Resolver.

Covers the tool implementations in mcp_server.py (the plain
functions the FastMCP tools wrap) and the tool registry itself:
  - fixture mode flows through resolve_product_impl and stays
    clearly labeled (data_source fixture, link_type fixture);
  - without credentials and without fixture mode, resolve returns
    the honest empty envelope with a note, never invented offers;
  - a bad category comes back as a structured error carrying the
    disclosure and the valid category list;
  - stores and categories payloads carry the disclosure, report
    Walmart as not_built, and list the four start categories;
  - exactly the three expected tools are registered.

No network, no credentials, no secrets are used or printed.
Run: python3 -m unittest discover -s tests -v   (from the repo root)
"""

import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))

import mcp_server as srv  # noqa: E402
import ebay_resolver as er  # noqa: E402


class McpImpls(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in (
            "PRODUCTS_FIXTURE_MODE", "EBAY_APP_ID", "EBAY_CERT_ID",
            "EBAY_EPN_CAMPAIGN_ID")}
        for k in ("EBAY_APP_ID", "EBAY_CERT_ID", "EBAY_EPN_CAMPAIGN_ID"):
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_fixture_mode_flows_through_and_stays_labeled(self):
        os.environ["PRODUCTS_FIXTURE_MODE"] = "1"
        out = srv.resolve_product_impl("standing desk")
        self.assertEqual(out["data_source"], "fixture")
        self.assertTrue(out["results"])
        for r in out["results"]:
            self.assertEqual(r["link_type"], "fixture")
            self.assertEqual(r["disclosure"], er.DISCLOSURE)

    def test_no_credentials_honest_empty(self):
        os.environ.pop("PRODUCTS_FIXTURE_MODE", None)
        out = srv.resolve_product_impl("standing desk")
        self.assertEqual(out["results"], [])
        self.assertIn("not live", out["note"])
        self.assertEqual(out["disclosure"], er.DISCLOSURE)

    def test_bad_category_structured_error(self):
        out = srv.resolve_product_impl("desk", category="bogus")
        self.assertEqual(out["error"], "bad_products_query")
        self.assertEqual(out["valid_categories"], er.CATEGORY_SLUGS)
        self.assertEqual(out["disclosure"], er.DISCLOSURE)

    def test_stores_impl(self):
        payload = srv.list_product_stores_impl()
        self.assertEqual(payload["disclosure"], er.DISCLOSURE)
        self.assertEqual(payload["stores"][0]["status"],
                         "pending_credentials")
        self.assertEqual(payload["stores"][1]["status"], "not_built")

    def test_categories_impl(self):
        payload = srv.list_product_categories_impl()
        self.assertEqual([c["slug"] for c in payload["categories"]],
                         er.CATEGORY_SLUGS)


class McpRegistry(unittest.TestCase):
    def test_three_tools_registered(self):
        tools = asyncio.run(srv.mcp.list_tools())
        self.assertEqual(sorted(t.name for t in tools),
                         ["list_product_categories",
                          "list_product_stores", "resolve_product"])

    def test_resolve_tool_description_carries_disclosure(self):
        tools = asyncio.run(srv.mcp.list_tools())
        resolve = [t for t in tools if t.name == "resolve_product"][0]
        self.assertIn("Affiliate link", resolve.description)


if __name__ == "__main__":
    unittest.main()
