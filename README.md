# Retail Availability MCP Server (Prototype 1)

An MCP server that lets retail SMBs publish live product availability to AI chat clients.

**Core loop:** upload CSV → validate → publish → search in chat → check stock → place order (no duplicates)

## Setup (Python 3.11+)
```bash
python3.13 -m venv .venv && source .venv/bin/activate   # any 3.11+ works
pip install -r requirements.txt                          # pins mcp<2 (FastMCP API)
python -m src.sample_data      # regenerate sample CSVs with fresh timestamps
pytest                         # 26 tests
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

## Tools
| Tool | What it does |
|---|---|
| `upload_catalog(store_id, csv_path)` | Validate + publish; returns counts and rejected rows with reasons |
| `search_products(query, size?, store?, zip?)` | Live, fresh, in-stock offers matching name keywords |
| `get_stock(sku, store_id, size?)` | Current stock + fresh/expired flag |
| `place_order(offer_id, qty, idempotency_key)` | Atomic order; same key returns the original order |

## Layout
`src/db.py` SQLite schema · `validate.py` rules · `publish.py` replace-store-offers · `freshness.py` stale logic ·
`server.py` tools · `sample_data.py` CSV generator · `tests/` pytest.

## 2-minute demo script
Run `python -m src.sample_data` first. In Claude Desktop (paths are relative to the repo; use absolute paths in chat):

1. **Upload dirty CSV.** *"Upload the catalog for store_a from /Users/iambetomelo/Documents/School_work/Fall 2026/CBVDAI/AICommerceProject/AICommerceProject/data/store_a.csv."*
   → 15 published, 4 rejected: negative price, missing currency, invalid currency (XYZ), duplicate SKU+size.
   Upload store_b and store_c too. store_b/store_c each have a stale row that is published but hidden.
2. **Show rejected rows.** *"Show me the rejected rows and why."*
3. **Search.** *"Find size 9 running shoes."* → Offers from several stores, cheapest first; out-of-stock and stale ones are absent.
4. **Check stock.** *"Is SH100 size 9 in stock at store_a?"* → stock count + `fresh`.
5. **Buy.** *"Buy 1 of the cheapest, idempotency key demo-001."* → order id, total, 5% fee.
6. **Retry.** *"Submit the same order again with key demo-001."* → `duplicate: true`, same order id, stock decremented only once.
7. *(Optional)* Set `FRESHNESS_MINUTES=1`, wait, and search again: everything expires and ordering is refused.

## What works / what's faked
**Works:** CSV validation (price, ISO currency, integer stock, required fields, duplicates) with a
`validation_log`; per-store replace-on-publish with stable offer ids (`store:sku:size`); freshness
filtering in search and orders; atomic order transactions with UNIQUE idempotency keys.
**Faked / simplified:** payments (mock confirmation only); 5% fee is recorded, not collected; ISO 4217
is a hardcoded list of ~24 common codes; no auth (any caller can upload for any store); zip is exact
match, no geolocation; `csv_path` must be readable by the server process; stale rows are published
but hidden (not rejected).

## Next steps
Shopify integration (OAuth + inventory webhooks) to replace CSV uploads; real payments; auth per store.
