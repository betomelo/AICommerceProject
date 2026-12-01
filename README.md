# Retail Availability MCP Server (Prototype 1)

An MCP server that lets retail SMBs publish live product availability to AI chat clients.

**Core loop:** upload CSV → validate → publish → search in chat → check stock → place order (no duplicates)

## Setup (Python 3.11+)
```bash
python3.13 -m venv .venv && source .venv/bin/activate   # any 3.11+ works
pip install -r requirements.txt                          # pins mcp<2 (FastMCP API)
python -m src.sample_data      # regenerate sample CSVs with fresh timestamps
pytest                         # 43 tests
python -m src.server           # stdio MCP server
npx @modelcontextprotocol/inspector .venv/bin/python -m src.server   # optional: MCP Inspector
```
Sample rows are stamped "now", so they expire after `FRESHNESS_MINUTES` (default 60).
**Re-run `python -m src.sample_data` right before a demo.**
Config env vars: `FRESHNESS_MINUTES` (default 60), `AICOMMERCE_DB` (default `data/commerce.sqlite3`).

## Claude Desktop config
Edit `claude_desktop_config.json` (Settings → Developer → Edit Config), then restart Claude Desktop:
```json
{
  "mcpServers": {
    "retail-availability": {
      "command": "/Users/iambetomelo/Documents/School_work/Fall 2026/CBVDAI/AICommerceProject/AICommerceProject/.venv/bin/python",
      "args": ["-m", "src.server"],
      "cwd": "/Users/iambetomelo/Documents/School_work/Fall 2026/CBVDAI/AICommerceProject/AICommerceProject",
      "env": { "FRESHNESS_MINUTES": "60" }
    }
  }
}
```
(If your client ignores `cwd`, use `"args": ["-m", "src.server"]` with `"env": {"PYTHONPATH": "/Users/iambetomelo/Documents/School_work/Fall 2026/CBVDAI/AICommerceProject/AICommerceProject"}`.)

## Sample stores
`store_a`/`store_b`/`store_c`: shoes, apparel, accessories (sized). `store_d` Green Grocer (zip 02118): fruit, vegetables, dairy, bakery, pantry with `organic`/`non-gmo` attributes, no sizes.

## Tools
| Tool | Plan module | What it does |
|---|---|---|
| `upload_catalog(store_id, csv_path)` | Validate + Publish | Validate, publish; returns `{store, status, items}` plus rejected rows with reasons |
| `update_stock(store_id, sku, stock, size?)` | Sync Stock | Simulated stock update (stands in for a Shopify webhook); refreshes the offer's timestamp |
| `search_products(query, size?, store?, zip?, location?, radius_miles?)` | Search | Fresh, in-stock offers matching name/category/attributes, nearest-first with `distance_miles` when `location` is given; each has a one-line `answer`. Returns `needs_clarification` + a question when ambiguous or empty |
| `get_stock(sku, store_id, size?)` | Sync Stock check | `in_stock` / `out_of_stock` / `unconfirmed` (stale) |
| `place_order(offer_id, qty, idempotency_key)` | Checkout | Simulated order `ORD-001`…; duplicate key is blocked and points to the original order |

## How this maps to the build plan (Part B)
| Plan item | Where it lives |
|---|---|
| Module 1 Validate | `validate.py` (rules) |
| Module 2 Publish | `publish.py` (replace-store-offers) |
| Module 3 Sync Stock | `freshness.py`, `update_stock`, `get_stock` |
| Module 4 Parse | The chat client's LLM turns the message into tool args (steered by the server `INSTRUCTIONS`) |
| Module 5 Search | `search_products` |
| Module 6 Answer | Tools return a plain-language `answer`; the client LLM relays it |
| Module 7 Checkout | `place_order` (idempotency key, UNIQUE constraint) |

| Rule | How it is enforced |
|---|---|
| R-ACC-01 never say in stock unless fresh | Search/order filter on freshness; `get_stock` reports stale as `unconfirmed` with no stock count |
| R-CLAR-01 clarify when ambiguous / no match | `search_products` returns `needs_clarification` + question and withholds results (blank query, sized item with no size, size unavailable, nothing found) |
| R-UX-01 store, price, stock in one reply | Every result carries an `answer` string in that format |
| R-DUP-01 never confirm a duplicate | Duplicate key returns `ok: false, duplicate: true` with the original order id |
| R-PRIV-01 no shopper identifiers | No shopper data is collected; orders table holds none (tested) |

## Simulated geolocation
`src/geo.py` has a built-in table of ~14 Greater Boston zips and 4 cities (approximate centroids) and a haversine distance function, so there is no geocoding API. `location` accepts "Boston, MA", "Cambridge" or a zip. Anything else triggers a clarifying question. The shopper's location is used only for the query and never stored (R-PRIV-01). To go beyond Boston, extend the tables or swap `resolve_location` for a real geocoder.

## Layout
`src/db.py` SQLite schema · `validate.py` rules · `publish.py` replace-store-offers · `freshness.py` stale logic ·
`server.py` tools · `sample_data.py` CSV generator · `tests/` pytest.

## 2-minute demo script
Run `python -m src.sample_data` first. In Claude Desktop (paths are relative to the repo; use absolute paths in chat):

1. **Upload dirty CSV.** *"Upload the catalog for store_a from /Users/iambetomelo/Documents/School_work/Fall 2026/CBVDAI/AICommerceProject/AICommerceProject/data/store_a.csv."*
   → 15 published, 4 rejected: negative price, missing currency, invalid currency (XYZ), duplicate SKU+size.
   Upload store_b, store_c and **store_d (Green Grocer, groceries)** too. store_b, store_c and store_d each have a stale row that is published but hidden.
2. **Show rejected rows.** *"Show me the rejected rows and why."*
3. **Search.** *"Find running shoes."* → the assistant asks which size (R-CLAR-01). *"Size 9."* → offers from several stores, cheapest first; out-of-stock and stale ones are absent.
4. **Check stock.** *"Is SH100 size 9 in stock at store_a?"* → stock count, fresh. Ask about store_b's stale SKU `BAD6` and it says it can't confirm.
5. **Buy.** *"Buy 1 of the cheapest, idempotency key demo-001."* → `ORD-001`, total, 5% fee.
6. **Retry.** *"Submit the same order again with key demo-001."* → blocked as a duplicate, original order id shown, stock decremented only once.
7. **Grocery + location.** *"Do you have non GMO fruits nearby? I'm in Boston, MA."* → "Green Grocer, 1.6 miles away, has Organic Apples for $4.99. 12 in stock." (out-of-stock strawberries are skipped).
8. **Sync stock.** *"Update stock for SH100 size 9 at store_a to 2."* → search shows the new count.
9. *(Optional)* Set `FRESHNESS_MINUTES=1`, wait, and search again: everything expires and ordering is refused.

## What works / what's faked
**Works:** CSV validation (price, ISO currency, integer stock, required fields, duplicates) with a
`validation_log`; per-store replace-on-publish with stable offer ids (`store:sku:size`); freshness
filtering in search and orders; atomic order transactions with UNIQUE idempotency keys.
**Faked / simplified:** payments (mock confirmation only); 5% fee is recorded, not collected; ISO 4217
is a hardcoded list of ~24 common codes; no Shopify connector (CSV only); no auth (any caller can upload for any store); location is simulated (Greater Boston table only, no
geocoding API); `csv_path` must be readable by the server process; stale rows are published
but hidden (not rejected).

## Next steps
Shopify integration (OAuth + inventory webhooks) to replace CSV uploads; real payments; auth per store.
