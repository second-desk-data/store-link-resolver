#!/usr/bin/env python3
"""Tests for ebay_resolver.py (lane 110, tally item 88).

Pins the MACHINE-LAYER.md rules as tests, not conventions:
  - disclosure on the envelope AND on every result, always;
  - a served URL is the itemAffiliateWebUrl exactly as eBay returned
    it (byte for byte, no wrapper, no shortener);
  - price comes only from the same API response, with checked_at;
    no price field in the response means price is None, never invented;
  - items with no affiliate URL, and dead listings, are dropped;
  - the Browse request carries the EPN campaign header and refuses
    to build without a campaign id;
  - stores_payload is honest: eBay is "live" only with all three
    credential values present, otherwise "pending_credentials";
    Walmart is "not_built" (its adapter is gated on the I/O API
    terms read at credential issuance, which has not happened);
  - resolve() without credentials or a fetch callable returns an
    empty envelope with an explanatory note, never fabricated offers;
  - resolve() with a stub fetch returns the mapped envelope.

Run: python3 -m unittest test_ebay_resolver -v   (from this folder)
No network, no credentials, no secrets are used or printed.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))
import ebay_resolver as er

STAMP = "2026-11-28T18:00:00Z"
ENV = {"EBAY_APP_ID": "app", "EBAY_CERT_ID": "cert",
       "EBAY_EPN_CAMPAIGN_ID": "camp-123"}


def stub_response():
    return {"itemSummaries": [
        {"title": "Standing desk 48 inch",
         "itemAffiliateWebUrl": "https://www.ebay.com/itm/123?mkcid=1",
         "price": {"value": "199.99", "currency": "USD"},
         "condition": "New", "buyingOptions": ["FIXED_PRICE"]},
        {"title": "No affiliate URL item",
         "price": {"value": "10.00", "currency": "USD"},
         "condition": "Used", "buyingOptions": ["FIXED_PRICE"]},
        {"title": "Dead listing",
         "itemAffiliateWebUrl": "https://www.ebay.com/itm/999",
         "price": {"value": "5.00", "currency": "USD"},
         "buyingOptions": []},
        {"title": "No price item",
         "itemAffiliateWebUrl": "https://www.ebay.com/itm/555",
         "condition": "Used", "buyingOptions": ["AUCTION"]},
    ]}


class EnvelopeRules(unittest.TestCase):
    def setUp(self):
        self.env = er.envelope_from_browse_response(
            "standing desk", stub_response(), checked_at=STAMP)

    def test_disclosure_on_envelope_and_every_result(self):
        self.assertEqual(self.env["disclosure"], er.DISCLOSURE)
        for r in self.env["results"]:
            self.assertEqual(r["disclosure"], er.DISCLOSURE)

    def test_ranking_note_present(self):
        self.assertEqual(self.env["ranking"], er.RANKING_NOTE)

    def test_only_items_with_affiliate_url_and_buying_option(self):
        titles = [r["title"] for r in self.env["results"]]
        self.assertEqual(titles, ["Standing desk 48 inch", "No price item"])

    def test_url_served_byte_for_byte(self):
        self.assertEqual(self.env["results"][0]["url"],
                         "https://www.ebay.com/itm/123?mkcid=1")
        self.assertEqual(self.env["results"][0]["link_type"], "affiliate")
        self.assertEqual(self.env["results"][0]["store"], "eBay")

    def test_price_from_response_with_checked_at(self):
        p = self.env["results"][0]["price"]
        self.assertEqual(p["amount"], 199.99)
        self.assertEqual(p["currency"], "USD")
        self.assertEqual(p["checked_at"], STAMP)
        self.assertEqual(p["source"], "eBay Browse API")

    def test_missing_price_is_none_never_invented(self):
        self.assertIsNone(self.env["results"][1]["price"])

    def test_empty_response_gives_empty_results(self):
        env = er.envelope_from_browse_response("x", {}, checked_at=STAMP)
        self.assertEqual(env["results"], [])
        self.assertEqual(env["disclosure"], er.DISCLOSURE)


class RequestShape(unittest.TestCase):
    def test_campaign_header_and_filters(self):
        url, headers, params = er.build_browse_request(
            "desk", category="123", max_price=300, condition="new",
            limit=5, env=ENV)
        self.assertEqual(url, er.BROWSE_SEARCH_URL)
        self.assertEqual(headers["X-EBAY-C-ENDUSERCTX"],
                         "affiliateCampaignId=camp-123")
        self.assertEqual(headers["X-EBAY-C-MARKETPLACE-ID"], "EBAY_US")
        self.assertEqual(params["q"], "desk")
        self.assertEqual(params["category_ids"], "123")
        self.assertIn("conditions:{NEW}", params["filter"])
        self.assertIn("price:[..300]", params["filter"])
        self.assertEqual(params["priceCurrency"], "USD")

    def test_no_campaign_id_refuses(self):
        with self.assertRaises(ValueError):
            er.build_browse_request("desk", env={})

    def test_cert_id_never_in_request(self):
        _, headers, params = er.build_browse_request("desk", env=ENV)
        self.assertNotIn("cert", str(headers) + str(params))


class StoresAndResolve(unittest.TestCase):
    def test_stores_pending_without_credentials(self):
        payload = er.stores_payload(env={})
        ebay = payload["stores"][0]
        self.assertEqual(ebay["status"], "pending_credentials")
        self.assertIn("in review", ebay["pending"])

    def test_stores_live_with_credentials(self):
        payload = er.stores_payload(env=ENV)
        self.assertEqual(payload["stores"][0]["status"], "live")

    def test_walmart_not_built(self):
        payload = er.stores_payload(env=ENV)
        self.assertEqual(payload["stores"][1]["status"], "not_built")

    def test_resolve_without_credentials_is_honest_empty(self):
        out = er.resolve("desk", env={})
        self.assertEqual(out["results"], [])
        self.assertIn("not live", out["note"])
        self.assertEqual(out["disclosure"], er.DISCLOSURE)

    def test_resolve_with_stub_fetch(self):
        seen = {}

        def fetch(url, headers, params):
            seen.update(url=url, headers=headers, params=params)
            return stub_response()

        out = er.resolve("desk", browse_fetch=fetch, env=ENV)
        self.assertEqual(len(out["results"]), 2)
        self.assertEqual(seen["headers"]["X-EBAY-C-ENDUSERCTX"],
                         "affiliateCampaignId=camp-123")


class CategoriesValidationAndFixture(unittest.TestCase):
    """Added with the Nov 28, 2026 resolver completion build:
    categories payload, query validation, and fixture labeling."""

    def test_categories_are_the_four_start_categories(self):
        cats = er.categories_payload()
        self.assertEqual(cats["disclosure"], er.DISCLOSURE)
        self.assertEqual([c["slug"] for c in cats["categories"]],
                         ["tech-for-small-business",
                          "office-and-desk-gear", "tools", "home-office"])
        for c in cats["categories"]:
            self.assertEqual(c["stores"], ["eBay"])

    def test_stores_payload_shape_for_the_endpoint(self):
        payload = er.stores_payload(env={})
        ebay = payload["stores"][0]
        self.assertEqual(ebay["price_data"], "live_per_call")
        self.assertEqual(ebay["categories"], er.CATEGORY_SLUGS)

    def test_validation_rejects_bad_inputs(self):
        for kwargs in ({"condition": "broken"}, {"max_price": -1},
                       {"max_price": "abc"}, {"category": "bogus"}):
            with self.assertRaises(ValueError):
                er.validate_query("desk", **kwargs)
        with self.assertRaises(ValueError):
            er.validate_query("")

    def test_limit_is_clamped(self):
        self.assertEqual(er.validate_query("desk", limit=999)["limit"],
                         er.MAX_LIMIT)
        self.assertEqual(er.validate_query("desk", limit=0)["limit"], 1)

    def test_fixture_mode_is_clearly_labeled(self):
        fx = er.resolve("standing desk", fixture=True)
        self.assertEqual(fx["data_source"], "fixture")
        self.assertIn("not real offers", fx["note"])
        self.assertTrue(fx["results"])
        for r in fx["results"]:
            self.assertTrue(r["fixture"])
            self.assertEqual(r["link_type"], "fixture")
            self.assertEqual(r["disclosure"], er.DISCLOSURE)

    def test_fixture_drops_and_price_note(self):
        fx = er.resolve("standing desk", fixture=True)
        urls = [r["url"] for r in fx["results"]]
        self.assertEqual(len(urls), 3)  # C has no affiliate URL, D is dead
        no_price = [r for r in fx["results"] if r["price"] is None]
        self.assertEqual(len(no_price), 1)
        self.assertIn("price_note", no_price[0])

    def test_resolve_with_slug_category_and_filters(self):
        seen = {}

        def fetch(url, headers, params):
            seen.update(params=params)
            return stub_response()

        out = er.resolve("desk", browse_fetch=fetch, env=ENV,
                         category="tools", condition="used", limit=2)
        self.assertEqual(len(out["results"]), 2)
        self.assertEqual(seen["params"]["filter"], "conditions:{USED}")
        self.assertEqual(seen["params"]["limit"], 2)


if __name__ == "__main__":
    unittest.main()
