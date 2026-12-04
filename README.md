# Retail Availability MCP Server (Prototype 1)

An MCP server that lets retail SMBs publish live product availability to AI chat clients.

**Core loop:** upload CSV → validate → publish → search in chat → check stock → place order (no duplicates)

## Setup (Python 3.11+)
```bash
python3.13 -m venv .venv && source .venv/bin/activate   # any 3.11+ works
pip install -r requirements.txt                          # pins mcp<2 (FastMCP API)
python -m src.sample_data      # regenerate sample CSVs with fresh timestamps
pytest                         # 68 tests
python -m src.server           # stdio MCP server
python -m src.reset            # wipe database + regenerate fresh CSVs (add --load to pre-publish all stores)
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
      "env": {
        "PYTHONPATH": "/Users/iambetomelo/Documents/School_work/Fall 2026/CBVDAI/AICommerceProject/AICommerceProject",
        "FRESHNESS_MINUTES": "60"
      }
    }
  }
}
```
Claude Desktop ignores `cwd`, so `PYTHONPATH` must point at the project folder. Use your own absolute paths in `command` and `PYTHONPATH`.

## Sample stores
~30 rows each, with `color`, `gender` (men/women/kids/unisex) and `brand` columns on sized goods.
`store_a` Boston Running Co (02115) and `store_b` Back Bay Sports (02116): shoes, apparel, accessories.
`store_c` Cambridge Outfitters (02139): trail/outdoor gear incl. kids shoes. `store_d` Green Grocer (02118): fruit,
vegetables, dairy, bakery, pantry with `organic`/`non-gmo`/`vegan`/`gluten-free`/`dairy-free` tags.
Every store includes dirty rows (store_b also has an invalid gender, `robot`).

**Matching rules:** "sneakers"/"trainers" match "shoes"; "girl/boy/toddler" mean kids (kids shoes come in sizes 2 and 10-13); whole words only (so "men" never matches "women"); unisex and non-gendered items fit men/women
searches; kids searches only return kids items. If size and/or gender is ambiguous the assistant gets one
combined question, e.g. "What size do you need (in stock: 8, 9, 10) and is it for men or women?".

**Empty or expired catalog:** `search_products` returns `status: catalog_empty` (nothing uploaded) or `all_offers_stale` with a `message`, instead of blaming the shopper's query. If chat searches return nothing, run `python -m src.reset --load` or upload the CSVs first.

## Tools
| Tool | Plan module | What it does |
|---|---|---|
| `upload_catalog(store_id, csv_path)` | Validate + Publish | Validate, publish; returns `{store, status, items}` plus rejected rows with reasons |
| `update_stock(store_id, sku, stock, size?)` | Sync Stock | Simulated stock update (stands in for a Shopify webhook); refreshes the offer's timestamp |
| `search_products(query, size?, color?, gender?, store?, zip?, location?, radius_miles?)` | Search | Fresh, in-stock offers matching whole words in name/brand/category/color/attributes ("women's", "male" etc. act as a gender filter), nearest-first with `distance_miles` when `location` is given; each has a one-line `answer`. Returns `needs_clarification` + a question when ambiguous or empty |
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
Run `python -m src.reset` first (fresh data, clean orders). In Claude Desktop use absolute paths in chat.

1. **Upload dirty CSV.** *"Upload the catalog for store_b from /…/data/store_b.csv."*
   → 37 published, 4 rejected: non-integer stock, negative stock, duplicate SKU+size, **invalid gender `robot`**;
   plus 1 stale row (published but hidden). Upload store_a, store_c and **store_d (Green Grocer)** too.
2. **Show rejected rows.** *"Show me the rejected rows and why."*
3. **Clarifying question.** *"I want running shoes."* → one combined question about size and men/women.
4. **Search with attributes + location.** *"Women's blue running shoes, size 8, I'm in Boston, MA."*
   → Back Bay Sports (1 mile) $134.99, Boston Running Co (2.1 mi) $129.99, Cambridge Outfitters (2.3 mi) $109.00; out-of-stock and stale offers are absent.
5. **Check stock.** *"Is SH100-BLU size 8 in stock at store_a?"* → count, fresh. Ask about store_b's stale `BAD6` and it says it can't confirm.
6. **Buy.** *"Buy 1 of the cheapest, idempotency key demo-001."* → `ORD-001`, total, 5% fee.
7. **Retry.** *"Submit the same order again with key demo-001."* → blocked as a duplicate, original order shown, stock decremented once.
8. **Grocery.** *"Do you have vegan dairy-free options?"* → Green Grocer: Almond Milk $4.50. Also *"non GMO fruits nearby, I'm in Boston, MA"*.
9. **Sync stock.** *"Update stock for SH100-BLU size 8 at store_a to 1."* → search shows the new count.
10. *(Optional)* Set `FRESHNESS_MINUTES` to a very small number to show everything expiring and ordering refused.

**Demo-day tip:** offers expire after `FRESHNESS_MINUTES` (default 60). For a long session set it to `1440` in the Claude Desktop config `env`.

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

## Merchant portal (web)

```
python -m src.web        # http://127.0.0.1:8000  (HOST / PORT env vars override)
```

Merchants sign up (one account per store; a unique `store_id` is generated), log in, upload a CSV, review the
validation report (valid rows, rejected rows with reasons), then click **Publish**. Publishing replaces that
store's catalog in the same SQLite database the MCP server reads, so the chat assistant sees it immediately.
`store_id` / `store_name` in the CSV are overridden with the merchant's own, so a merchant can't publish to
another store. "Mark as confirmed now" (default on) sets `updated_at` to the upload time so offers aren't hidden
as stale. Passwords are scrypt-hashed; sessions are server-side with CSRF tokens. Tests: `tests/test_web.py`.

### Marketing site and onboarding (`site/`)

Plain HTML/CSS/JS, no build step, served by the same server (`/`, `/about.html`, `/get-started.html`).
Get started creates the store via `POST /api/signup`, then reuses `/upload` and `/uploads/{id}/publish`.
Helper endpoints: `GET /api/session` (CSRF token) and `GET /api/schema` (CSV columns, currencies).
