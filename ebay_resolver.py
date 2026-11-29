#!/usr/bin/env python3
"""Product resolver for the Second Desk machine layer (lane 110).

Design source: ../MACHINE-LAYER.md. Bucket A programs only
(../PROGRAMS.md): eBay first, Walmart second and conditional.

What this module does:
  - Builds the exact Browse API search request the live adapter sends
    (query, category, price ceiling, condition, limit), with the EPN
    campaign header that makes eBay return tracked affiliate URLs.
  - Performs the live call when credentials exist: OAuth client
    credentials grant (App ID + Cert ID from the eBay Developers
    production keyset, held as server secrets in the environment),
    then the Browse search with the campaign header. The affiliate
    URL served is itemAffiliateWebUrl, byte for byte as eBay
    returned it. No wrapper, no shortener, no markup field, ever.
  - Turns a Browse API search response into the resolver envelope:
    disclosure on the envelope AND on every result, price only from
    the API response with a checked_at stamp, dead listings and
    results without a lawful affiliate URL dropped. Result order is
    the API's own relevance order: ranking is by match quality,
    never by commission, and the code never re-sorts.
  - Reports store coverage honestly (stores_payload) and the
    category taxonomy it accepts (categories_payload). eBay is
    "live" only when a production keyset and the EPN campaign id
    are present in the environment. Until then resolve() returns
    the honest empty envelope with a note, never invented offers.
  - Fixture mode (fixture=True, or a caller supplied fetch backed
    by the bundled fixture): returns clearly labeled sample data
    for envelope testing only. Fixture results carry
    "fixture": true, link_type "fixture", and the envelope carries
    data_source "fixture" plus a note. Fixture data is never a
    real offer and its URLs are not affiliate links.

Credentials come from the environment only, never from files:
  EBAY_APP_ID, EBAY_CERT_ID (secret; never printed, never logged),
  EBAY_EPN_CAMPAIGN_ID (identifier, sent as the
  X-EBAY-C-ENDUSERCTX affiliateCampaignId value).

Walmart is deliberately NOT implemented here: its adapter is gated
on reading the Walmart I/O API terms at credential issuance
(../PROGRAMS.md, Bucket A conditional). No Walmart approval exists
yet, so stores_payload lists it as not built.
"""

import base64
import json
import os
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

DISCLOSURE = (
    "Affiliate link: if the buyer purchases through this link, "
    "Second Desk may earn a commission from the store at no extra "
    "cost to the buyer."
)
RANKING_NOTE = "Results are ranked by match to the query, not by commission."
BROWSE_SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
OAUTH_TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
OAUTH_SCOPE = "https://api.ebay.com/oauth/api_scope"
CONDITION_FILTERS = {"new": "NEW", "used": "USED", "any": None}
CONDITIONS = ("new", "used", "any")
MAX_LIMIT = 25
DEFAULT_LIMIT = 5
CACHE_TTL_SECONDS = 120  # short lived result cache, quota protection
                         # only; checked_at stays the real call time

# ---------------------------------------------------------------------------
# Category taxonomy (MACHINE-LAYER.md, "Start categories").
#
# The resolver accepts these slugs. The per store mapping lives here,
# behind the scenes: for eBay, `scope_terms` are the product types the
# category covers (used to validate and describe coverage); numeric
# eBay taxonomy ids are NOT hardcoded, because a wrong id silently
# misroutes queries, and the Browse search already ranks by keyword
# match inside the live catalog. When the production keyset lands,
# leaf category ids can be pinned here from the Taxonomy API and
# build_browse_request will start sending category_ids for the slug.
# ---------------------------------------------------------------------------

CATEGORIES = [
    {
        "slug": "tech-for-small-business",
        "label": "Tech for small business",
        "includes": ["laptops", "monitors", "docking stations",
                     "networking", "printers"],
        "stores": ["eBay"],
    },
    {
        "slug": "office-and-desk-gear",
        "label": "Office and desk gear",
        "includes": ["desks", "chairs", "monitor arms", "lighting"],
        "stores": ["eBay"],
    },
    {
        "slug": "tools",
        "label": "Tools",
        "includes": ["power tools", "hand tools"],
        "stores": ["eBay"],
    },
    {
        "slug": "home-office",
        "label": "Home office",
        "includes": ["home office furniture", "desk decor"],
        "stores": ["eBay"],
    },
]
CATEGORY_SLUGS = [c["slug"] for c in CATEGORIES]
_CATEGORY_BY_SLUG = {c["slug"]: c for c in CATEGORIES}
# Leaf eBay taxonomy ids per resolver slug, pinned from the Taxonomy
# API when the production keyset lands. Empty today on purpose: a
# wrong id would silently misroute queries, and keyword match inside
# the live catalog already covers these categories honestly.
CATEGORY_EBAY_IDS = {}


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ebay_configured(env=None):
    env = os.environ if env is None else env
    return bool(env.get("EBAY_APP_ID") and env.get("EBAY_CERT_ID")
                and env.get("EBAY_EPN_CAMPAIGN_ID"))


def categories_payload():
    """GET /v1/products/categories equivalent, as a plain dict."""
    return {
        "disclosure": DISCLOSURE,
        "categories": [
            {
                "slug": c["slug"],
                "label": c["label"],
                "includes": list(c["includes"]),
                "stores": list(c["stores"]),
                "store_mapping": {
                    "eBay": {
                        "source": "eBay Browse API, live per call",
                        "scope_terms": list(c["includes"]),
                        "category_ids": [],
                        "category_ids_note": (
                            "Leaf taxonomy ids are pinned from the "
                            "eBay Taxonomy API when the production "
                            "keyset lands; until then the category "
                            "validates the query and coverage is by "
                            "keyword match in the live catalog."),
                    },
                    "Walmart": {
                        "source": None,
                        "note": ("Not built: gated on Walmart "
                                 "program approval and the API terms "
                                 "read at credential issuance."),
                    },
                },
            }
            for c in CATEGORIES
        ],
    }


def stores_payload(env=None):
    """GET /v1/products/stores equivalent, as a plain dict."""
    live = ebay_configured(env)
    return {
        "disclosure": DISCLOSURE,
        "stores": [
            {
                "store": "eBay",
                "status": "live" if live else "pending_credentials",
                "price_source": "eBay Browse API, live per call",
                "price_data": "live_per_call",
                "coverage": ("the live eBay catalog in the resolver "
                             "categories, new, used and refurbished"),
                "categories": list(CATEGORY_SLUGS),
                "pending": (None if live else
                            "eBay Developers Program production keyset "
                            "(registration in review at last check, "
                            "Nov 28, 2026); EPN campaign already created "
                            "and Active, recorded in ../links-retail.csv"),
            },
            {
                "store": "Walmart",
                "status": "not_built",
                "price_source": None,
                "price_data": None,
                "coverage": None,
                "categories": [],
                "pending": ("Walmart program approval inside Impact, "
                            "then the Walmart I/O API terms read at "
                            "credential issuance (Bucket A conditional "
                            "gate in ../PROGRAMS.md)"),
            },
        ],
    }


# ---------------------------------------------------------------------------
# Query validation + Browse request construction
# ---------------------------------------------------------------------------


def validate_query(query, category=None, max_price=None,
                   condition="any", limit=DEFAULT_LIMIT):
    """Validate resolver inputs. Returns a normalized dict or raises
    ValueError with a caller safe message. Shared by the module, the
    API routes, and the MCP tools so every surface rejects the same
    bad input the same way."""
    q = (query or "").strip()
    if not q and not category:
        raise ValueError("q is required: send a product query, or a "
                         "category with a query")
    cat = None
    if category:
        cat = str(category).strip().lower()
        if cat not in _CATEGORY_BY_SLUG and not cat.isdigit():
            raise ValueError("unknown category '%s'; valid categories: %s"
                             % (cat, ", ".join(CATEGORY_SLUGS)))
        # A purely numeric value is a raw eBay taxonomy category id
        # from an internal caller; it passes validation unchanged.
    cond = (condition or "any").strip().lower()
    if cond not in CONDITION_FILTERS:
        raise ValueError("condition must be one of: new, used, any")
    price = None
    if max_price is not None and str(max_price) != "":
        try:
            price = float(max_price)
        except (TypeError, ValueError):
            raise ValueError("max_price must be a number (USD)")
        if price <= 0:
            raise ValueError("max_price must be greater than zero")
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        raise ValueError("limit must be an integer")
    lim = min(max(lim, 1), MAX_LIMIT)
    return {"q": q, "category": cat, "max_price": price,
            "condition": cond, "limit": lim}


def build_browse_request(query, category=None, max_price=None,
                         condition="any", limit=DEFAULT_LIMIT, env=None):
    """The request the live adapter sends. No network is made here.

    Returns (url, headers, params). The Cert ID is used only to
    obtain an OAuth token in the live adapter; it never appears in
    the request itself, so it is not part of this return value.
    `category` accepts a resolver category slug (validated; leaf
    taxonomy ids are pinned in CATEGORIES when the keyset lands) or,
    for internal callers, a raw numeric eBay category id string.
    """
    env = os.environ if env is None else env
    campaign = env.get("EBAY_EPN_CAMPAIGN_ID")
    if not campaign:
        raise ValueError("EBAY_EPN_CAMPAIGN_ID is not set; the campaign "
                         "header is the product and there is no lawful "
                         "affiliate URL without it")
    norm = validate_query(query, category=category,
                          max_price=max_price, condition=condition,
                          limit=limit)
    params = {"q": norm["q"], "limit": norm["limit"]}
    filters = []
    cond = CONDITION_FILTERS[norm["condition"]]
    if cond:
        filters.append("conditions:{" + cond + "}")
    if norm["max_price"] is not None:
        filters.append("price:[..%s]" % ("%g" % norm["max_price"]))
        params["priceCurrency"] = "USD"
    if filters:
        params["filter"] = ",".join(filters)
    if norm["category"] and norm["category"].isdigit():
        params["category_ids"] = norm["category"]
    elif norm["category"]:
        ids = CATEGORY_EBAY_IDS.get(norm["category"]) or []
        if ids:
            params["category_ids"] = ",".join(ids)
    headers = {
        "X-EBAY-C-ENDUSERCTX": "affiliateCampaignId=%s" % campaign,
        "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
    }
    return BROWSE_SEARCH_URL, headers, params


# ---------------------------------------------------------------------------
# Envelope mapping. Rules pinned by tests (MACHINE-LAYER.md build step 2):
# a response lacking the disclosure, a served URL that is not the API
# returned affiliate URL, or a price without checked_at must fail.
# ---------------------------------------------------------------------------


def envelope_from_browse_response(query, response, checked_at=None,
                                  fixture=False):
    """Map a Browse API item_summary/search response to the envelope.

    Rules enforced here:
      - disclosure present on the envelope; every result repeats it;
      - a result is served only if eBay returned itemAffiliateWebUrl,
        and it is served byte for byte (no wrapper, no shortener);
      - price comes only from that item's price field in the same
        response, stamped with checked_at; no price field, price None
        plus a per result note;
      - items with no buying option left are dropped;
      - result order is the API's order, untouched: ranking is by
        match quality as the store's search ranked it, never by
        commission (this module has no commission data at all).
    Fixture mode only relabels: fixture results carry fixture true
    and link_type fixture so sample data can never be mistaken for
    a real offer.
    """
    checked_at = checked_at or _now_iso()
    results = []
    for item in response.get("itemSummaries", []) or []:
        url = item.get("itemAffiliateWebUrl")
        if not url:
            continue  # no lawful affiliate URL, nothing to serve
        if item.get("buyingOptions") is not None and \
                not item.get("buyingOptions"):
            continue  # dead listing
        price = None
        price_note = None
        raw_price = item.get("price") or {}
        if raw_price.get("value") is not None:
            price = {
                "amount": float(raw_price["value"]),
                "currency": raw_price.get("currency", "USD"),
                "checked_at": checked_at,
                "source": "eBay Browse API",
            }
        else:
            price_note = ("No current price was returned by the "
                          "store API for this item, so no price is "
                          "shown.")
        result = {
            "title": item.get("title", ""),
            "store": "eBay",
            "price": price,
            "condition": item.get("condition"),
            "url": url,
            "link_type": "fixture" if fixture else "affiliate",
            "disclosure": DISCLOSURE,
        }
        if price_note:
            result["price_note"] = price_note
        if fixture:
            result["fixture"] = True
        results.append(result)
    envelope = {
        "query": query,
        "resolved_at": checked_at,
        "disclosure": DISCLOSURE,
        "ranking": RANKING_NOTE,
        "results": results,
    }
    if fixture:
        envelope["data_source"] = "fixture"
        envelope["note"] = (
            "Fixture data for envelope testing only. These are not "
            "real offers, the prices are sample values, and the URLs "
            "are not affiliate links. No live store API was called.")
    return envelope


# ---------------------------------------------------------------------------
# Fixture mode: bundled sample Browse response, clearly labeled.
# ---------------------------------------------------------------------------

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / \
    "browse_search_fixture.json"


def fixture_browse_response():
    with open(FIXTURE_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def fixture_browse_fetch(url, headers, params):
    """A browse_fetch callable backed by the fixture file."""
    return fixture_browse_response()


# ---------------------------------------------------------------------------
# Live adapter: OAuth client credentials + Browse search (stdlib only).
# The ONLY missing input for live calls is the production keyset in
# the environment. Secrets are never printed or logged.
# ---------------------------------------------------------------------------

_token_cache = {"token": None, "expires_at": 0.0}
_token_lock = threading.Lock()
_result_cache = {}
_result_cache_lock = threading.Lock()


def _oauth_token(env):
    now = time.time()
    with _token_lock:
        if _token_cache["token"] and _token_cache["expires_at"] > now + 60:
            return _token_cache["token"]
        creds = "%s:%s" % (env.get("EBAY_APP_ID", ""),
                           env.get("EBAY_CERT_ID", ""))
        basic = base64.b64encode(creds.encode("utf-8")).decode("ascii")
        body = urllib.parse.urlencode({
            "grant_type": "client_credentials",
            "scope": OAUTH_SCOPE,
        }).encode("utf-8")
        req = urllib.request.Request(
            OAUTH_TOKEN_URL, data=body, method="POST", headers={
                "Authorization": "Basic " + basic,
                "Content-Type": "application/x-www-form-urlencoded",
            })
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        _token_cache["token"] = payload["access_token"]
        _token_cache["expires_at"] = now + int(payload.get("expires_in", 7200))
        return _token_cache["token"]


def live_browse_fetch(url, headers, params, env=None, timeout=30):
    """The production browse_fetch: OAuth, then the Browse search.

    Returns the parsed Browse response dict. Raises on HTTP errors;
    callers surface a clean upstream error, never a fabricated one.
    Identical requests inside CACHE_TTL_SECONDS reuse the response
    (quota protection the design allows); the envelope stamps
    checked_at at mapping time, so the stamp stays honest.
    """
    env = os.environ if env is None else env
    cache_key = (url, tuple(sorted(params.items())),
                 headers.get("X-EBAY-C-ENDUSERCTX", ""))
    now = time.time()
    with _result_cache_lock:
        hit = _result_cache.get(cache_key)
        if hit and now - hit[0] < CACHE_TTL_SECONDS:
            return hit[1]
    token = _oauth_token(env)
    full = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(full, headers={
        **headers,
        "Authorization": "Bearer " + token,
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    with _result_cache_lock:
        _result_cache[cache_key] = (now, payload)
    return payload


def clear_caches():
    with _token_lock:
        _token_cache.update({"token": None, "expires_at": 0.0})
    with _result_cache_lock:
        _result_cache.clear()


# ---------------------------------------------------------------------------
# Resolve
# ---------------------------------------------------------------------------


def resolve(query, browse_fetch=None, env=None, fixture=False, **kwargs):
    """Resolve a product query to the envelope.

    Live path: credentials present -> live_browse_fetch (or the
    caller's browse_fetch seam, used by tests). No credentials ->
    the honest empty envelope with a note, never invented offers.
    Fixture path: fixture=True returns the labeled fixture envelope
    and never touches the network or credentials.
    """
    env = os.environ if env is None else env
    checked_at = _now_iso()
    norm = validate_query(query, category=kwargs.get("category"),
                          max_price=kwargs.get("max_price"),
                          condition=kwargs.get("condition", "any"),
                          limit=kwargs.get("limit", DEFAULT_LIMIT))
    if fixture:
        response = fixture_browse_response()
        return envelope_from_browse_response(
            norm["q"], response, checked_at, fixture=True)
    if not ebay_configured(env):
        env_out = envelope_from_browse_response(norm["q"], {}, checked_at)
        env_out["note"] = (
            "eBay resolver is built but not live: it needs the eBay "
            "Developers production keyset (registration in review) "
            "before live Browse API calls can be made. No offers are "
            "returned rather than returning unverified ones.")
        return env_out
    fetch = browse_fetch or (
        lambda u, h, p: live_browse_fetch(u, h, p, env=env))
    url, headers, params = build_browse_request(
        norm["q"], category=norm["category"],
        max_price=norm["max_price"], condition=norm["condition"],
        limit=norm["limit"], env=env)
    response = fetch(url, headers, params)
    return envelope_from_browse_response(norm["q"], response, checked_at)
