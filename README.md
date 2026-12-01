# Store Link Resolver

Give an AI assistant a product name and get back a store's current offer for it: the real price, checked at call time, and the affiliate link to buy it.

Built for shopping assistants, buying agents, and any MCP client that needs to turn a request like a 48 inch standing desk under 300 dollars into a link a person can actually click. Affiliate disclosure, up front: if a buyer purchases through a link this server returns, the server's operator may earn a commission from the store at no extra cost to the buyer. That disclosure is not just on this page. The resolver puts it in the tool description, on every response envelope, and on every single result, and it refuses to serve a result that lacks a lawful affiliate URL. Results are ranked by match to the query, exactly in the order the store's search returned them. The code contains no commission data and never re-sorts.

## Tools

| Tool | What it returns |
|---|---|
| `resolve_product` | Current offers for a product query: title, store, live price with a `checked_at` stamp, condition, and the affiliate URL served byte for byte as the store returned it. Condition is `new`, `used`, or `any`; `limit` defaults to 5, max 25. |
| `list_product_stores` | The stores the resolver can route to today, each with its honest live status and price source. |
| `list_product_categories` | The category taxonomy the resolver accepts, what each category includes, and which stores cover it. |

Categories: `tech-for-small-business` (laptops, monitors, docking stations, networking, printers), `office-and-desk-gear` (desks, chairs, monitor arms, lighting), `tools` (power tools, hand tools), and `home-office` (home office furniture, desk decor).

## Setup

1. Clone this repo.
2. Install the one dependency, the MCP SDK: `pip install -r requirements.txt`
3. Run it: `python3 mcp_server.py` for stdio, or `python3 mcp_server.py --transport streamable-http --port 8794` for HTTP. The HTTP transport also answers `GET /health` with the service status and each store's status.

Live eBay resolution needs three environment values, all from the operator's own accounts: `EBAY_APP_ID` and `EBAY_CERT_ID` (an eBay Developers production keyset, used only for the OAuth client credentials grant) and `EBAY_EPN_CAMPAIGN_ID` (the operator's eBay Partner Network campaign id; it is what makes the returned URLs affiliate URLs, and commissions flow to that campaign's owner). Without them the server still runs and answers, as the example shows. For envelope testing without credentials, `PRODUCTS_FIXTURE_MODE=1` returns the bundled sample Browse response.

Run the tests with `python3 -m unittest discover -s tests -v`.

## Example

Request, `resolve_product` with `{"q": "standing desk"}`, on a server with no eBay credentials set. The response is an empty result set with a note explaining the resolver is built but not live. It never fabricates offers to fill the gap. In fixture mode, the same call returns the bundled sample offers, each marked `"fixture": true`, with the envelope carrying `data_source: "fixture"` and a note saying the data is not real offers and the URLs are not affiliate links.

## Limits

- One store today: eBay, on the eBay Browse API, live only when the operator's own credentials are in the environment. Walmart is not built. Its adapter is gated on Walmart program approval and on reading the Walmart I/O API terms at credential issuance, and until both happen `list_product_stores` reports it as `not_built` and no Walmart offer is ever returned.
- Prices are live per call and cached for at most a two minute quota protection window. Every price carries its `checked_at` stamp, and a listing can sell out or reprice between the call and the click.
- Category coverage is by keyword match. The resolver validates the category slug and describes its scope, but leaf eBay taxonomy ids are deliberately not hardcoded: a wrong id would silently misroute queries.
- No credentials, no offers. By design, the honest empty envelope is the answer until a real keyset is present.

## Pricing (Ladder B)

Pricing (Ladder B): Free tier 50 requests per day. City Heavy $129 per month, 5,000 requests per month included, overage $0.025 per request. Full State Heavy $349 per month, 20,000 requests per month included, overage $0.020 per request. National Pro $899 per month, 60,000 requests per month included, overage $0.012 per request. Enterprise from $12,000 per year, sold directly, with custom volume, bulk delivery, multi key, and invoice billing. Annual billing costs ten months. Founding subscribers from the first year keep their locked rate for life while their plan stays active; these prices apply to new buyers and new keys only.

## License

MIT. See LICENSE.
