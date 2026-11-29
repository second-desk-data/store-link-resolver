#!/usr/bin/env python3
"""
Store Link Resolver — MCP server (Model Context Protocol).

Exposes the Second Desk product resolver (ebay_resolver.py, the
lane 110 machine layer) to MCP clients as tools. The resolver takes
a product query and returns a store's current offer and the
affiliate link for it:

    resolve_product      — query (+ optional category, price ceiling,
                           condition) -> ranked offers with live prices
    list_product_stores  — the stores the resolver can route to today,
                           with each store's honest live status
    list_product_categories — the category taxonomy the resolver accepts

Affiliate disclosure is structural, not decorative: it is in the
resolve tool's description, on the envelope of every response, and
on every single result, and the resolver module refuses to serve a
result that lacks it. Prices come from the store's own API at call
time with a checked_at stamp; results are ranked by match to the
query, never by commission.

Credentials come from the environment only, and they are the
OPERATOR's own: EBAY_APP_ID + EBAY_CERT_ID (an eBay Developers
production keyset) and EBAY_EPN_CAMPAIGN_ID (the operator's eBay
Partner Network campaign). The affiliate links returned carry that
campaign id, so commissions flow to whoever operates the server.
Without credentials the resolver returns its honest empty envelope
with a note — never invented offers. Walmart is listed as not
built: its adapter is gated on Walmart program approval and the
API terms read at credential issuance, which has not happened.

Fixture mode (PRODUCTS_FIXTURE_MODE=1) returns clearly labeled
sample data for envelope testing only: every fixture result is
marked fixture and the envelope says the data is not real offers.

Requirements: the official Python MCP SDK:

    pip install -r requirements.txt        # pins mcp>=1.2,<2

Run:
    python3 mcp_server.py                          # stdio (default)
    python3 mcp_server.py --transport streamable-http --port 8794
The streamable-http transport also serves a plain GET /health for
host health checks alongside the MCP endpoint at /mcp.
"""

import argparse
import os
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcp.server.fastmcp import FastMCP  # noqa: E402

import ebay_resolver as RESOLVER  # noqa: E402

mcp = FastMCP(
    "Store Link Resolver",
    instructions=(
        "Resolve a product query to a store's current offer and "
        "affiliate link. Affiliate disclosure: if a buyer purchases "
        "through a returned link, the server operator may earn a "
        "commission from the store at no extra cost to the buyer — "
        "surface that wherever a returned link is presented. Prices "
        "are live per call with a checked_at stamp; ranking is by "
        "match to the query, not by commission."),
)


# ---------------------------------------------------------------------------
# Tool implementations (plain functions; the MCP tools wrap these)
# ---------------------------------------------------------------------------


def resolve_product_impl(
    q: str,
    category: Optional[str] = None,
    max_price: Optional[float] = None,
    condition: str = "any",
    limit: int = 5,
) -> dict:
    try:
        return RESOLVER.resolve(
            q, category=category, max_price=max_price,
            condition=condition, limit=limit,
            fixture=os.environ.get("PRODUCTS_FIXTURE_MODE") == "1")
    except ValueError as exc:
        body = {"error": "bad_products_query", "detail": str(exc),
                "disclosure": RESOLVER.DISCLOSURE}
        if "category" in str(exc):
            body["valid_categories"] = RESOLVER.CATEGORY_SLUGS
        return body
    except Exception:
        return {"error": "store_api_unavailable",
                "detail": "The store API did not answer. No offers "
                          "are returned rather than returning "
                          "unverified ones.",
                "disclosure": RESOLVER.DISCLOSURE}


def list_product_stores_impl() -> dict:
    return RESOLVER.stores_payload()


def list_product_categories_impl() -> dict:
    return RESOLVER.categories_payload()


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@mcp.tool()
def resolve_product(
    q: str,
    category: Optional[str] = None,
    max_price: Optional[float] = None,
    condition: str = "any",
    limit: int = 5,
) -> dict:
    """Resolve a product query to a store's current offer and our
    affiliate link for it. Affiliate link: if the buyer purchases
    through a link this tool returns, the server operator may earn
    a commission from the store at no extra cost to the buyer.
    Surface that disclosure to the end user wherever a returned
    link is presented. Prices come from the store's own API at
    call time with a checked_at stamp; results are ranked by match
    to the query, not by commission, and the same disclosure is
    repeated inside every response and on every result. Category
    is one of the slugs from list_product_categories; condition is
    new, used or any; limit defaults to 5, max 25."""
    return resolve_product_impl(q, category=category,
                                max_price=max_price,
                                condition=condition, limit=limit)


@mcp.tool()
def list_product_stores() -> dict:
    """List the stores the resolver can route to today, with each
    store's live status and price source. Affiliate link: if the
    buyer purchases through a link the resolver returns, the
    server operator may earn a commission from the store at no
    extra cost to the buyer."""
    return list_product_stores_impl()


@mcp.tool()
def list_product_categories() -> dict:
    """List the product categories the resolver accepts, what each
    one includes, and which stores cover it. Affiliate disclosure
    is included in the payload."""
    return list_product_categories_impl()


try:
    from starlette.responses import JSONResponse

    @mcp.custom_route("/health", methods=["GET"])
    async def _health(request):  # hosted health check (HTTP transport)
        return JSONResponse({
            "status": "ok", "service": "store-link-resolver-mcp",
            "ebay_configured": RESOLVER.ebay_configured(),
            "stores": [
                {"store": s["store"], "status": s["status"]}
                for s in RESOLVER.stores_payload()["stores"]]})
except Exception:  # older SDK without custom_route: hosted check
    pass               # falls back to /mcp; stdio is unaffected


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--transport", choices=["stdio", "streamable-http"],
                    default="stdio")
    try:
        default_port = int(os.environ.get("PORT", "8794"))
    except ValueError:
        default_port = 8794
    ap.add_argument("--port", type=int, default=default_port,
                    help="streamable-http listen port "
                         "(default: PORT env var, else 8794)")
    ap.add_argument("--host", default="127.0.0.1",
                    help="streamable-http bind address")
    args = ap.parse_args()
    if args.transport == "streamable-http":
        mcp.settings.host = args.host
        mcp.settings.port = args.port
    print(f"Store Link Resolver MCP server: "
          f"ebay_configured={RESOLVER.ebay_configured()}, "
          f"transport={args.transport}", file=sys.stderr)
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
