# Retail Availability MCP Server (Prototype 1)

An MCP server that lets retail SMBs publish live product availability to AI chat clients.

**Core loop:** upload CSV → validate → publish → search in chat → check stock → chat sends a checkout link → shopper places an in-store pickup order on the Onshelf website (no duplicates) → merchant sees it on the dashboard

## Setup (Python 3.11+)

**macOS / Linux**
```bash
python3.13 -m venv .venv && source .venv/bin/activate   # any 3.11+ works
pip install -r requirements.txt                          # pins mcp<2 (FastMCP API)
python -m src.reset --load     # fresh CSVs + publish all 12 stores (wipes the database)
pytest                         # 91 tests
FRESHNESS_MINUTES=1440 python -m src.web   # merchant portal + checkout, http://127.0.0.1:8000 (keep it running)
```

**Windows (PowerShell)**
```powershell
py -3.13 -m venv .venv          # any 3.11+ works; install Python from python.org if `py` is missing
.venv\Scripts\Activate.ps1      # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt
python -m src.reset --load
pytest
$env:FRESHNESS_MINUTES = "1440"; python -m src.web
```
(Command Prompt instead of PowerShell: `.venv\Scripts\activate.bat`, then `set FRESHNESS_MINUTES=1440` before `python -m src.web`.)

Other commands (same on both): `python -m src.server` (stdio MCP server, normally started by Claude Desktop),
`python -m src.sample_data` (regenerate CSVs only), `python -m src.reset` (wipe database + regenerate CSVs; `--load` also
publishes every store), `npx @modelcontextprotocol/inspector <venv python> -m src.server` (optional MCP Inspector).

Sample rows are stamped "now" and expire after `FRESHNESS_MINUTES` (default 60), so use `1440` (24 h) for demos, in both
the web server and the Claude Desktop config, so chat and checkout agree on what's in stock.
Config env vars: `FRESHNESS_MINUTES` (default 60), `AICOMMERCE_DB` (default `data/commerce.sqlite3`),
`ONSHELF_BASE_URL` (default `http://127.0.0.1:8000`, the site that checkout links point to), `CART_MINUTES` (default 120, how long a checkout link stays open).

## Web chat demo (no Claude Desktop needed)
`app.py` + `chat.html` (from Tommy): a Flask chat page at http://localhost:5000 that calls the Claude API (`claude-sonnet-5-5`,
override with `ANTHROPIC_MODEL`) and runs the same tools as the MCP server (`src/server.py`), checkout included.
```bash
ant auth login                 # or put ANTHROPIC_API_KEY in .env (see .env.example)
FRESHNESS_MINUTES=1440 python -m src.web   # checkout links open here
FRESHNESS_MINUTES=1440 python app.py       # republishes every sample store on startup, then serves the chat
```
Windows PowerShell: `$env:FRESHNESS_MINUTES = "1440"` once, then `python -m src.web` and `python app.py` in two windows.
Links in replies are clickable. If the model declines a request, the API retries it on a fallback model
(`fallbacks="default"`); a reply that is still refused gets a short apology instead of an error.
`manifest.json` packages the MCP server as a Claude Desktop extension (`.mcpb`); its `command` is a Windows Python path, so
change it to your own Python before packaging on another machine.

## Claude Desktop config
Settings → Developer → Edit Config opens `claude_desktop_config.json`
(macOS: `~/Library/Application Support/Claude/`, Windows: `%APPDATA%\Claude\`). Add the server, save, then **fully quit**
Claude Desktop (macOS: Cmd+Q; Windows: right-click the tray icon → Quit) and reopen it. Use your own project path.

macOS:
```json
{
  "mcpServers": {
    "retail-availability": {
      "command": "/Users/you/path/to/AICommerceProject/.venv/bin/python",
      "args": ["-m", "src.server"],
      "env": {
        "PYTHONPATH": "/Users/you/path/to/AICommerceProject",
        "FRESHNESS_MINUTES": "1440",
        "ONSHELF_BASE_URL": "http://127.0.0.1:8000"
      }
    }
  }
}
```
Windows (JSON needs doubled backslashes):
```json
{
  "mcpServers": {
    "retail-availability": {
      "command": "C:\\Users\\you\\path\\to\\AICommerceProject\\.venv\\Scripts\\python.exe",
      "args": ["-m", "src.server"],
      "env": {
        "PYTHONPATH": "C:\\Users\\you\\path\\to\\AICommerceProject",
        "FRESHNESS_MINUTES": "1440",
        "ONSHELF_BASE_URL": "http://127.0.0.1:8000"
      }
    }
  }
}
```
Claude Desktop ignores `cwd`, so `PYTHONPATH` must point at the project folder. If the server doesn't appear, Settings →
Developer shows its error; the usual causes are a JSON typo (missing comma) or a wrong `command` path.

### Demo day checklist
1. `python -m src.reset --load` for clean data (this deletes merchant accounts and orders; skip it to keep them).
2. Make sure nothing old is holding port 8000 (macOS: `lsof -iTCP:8000 -sTCP:LISTEN`; Windows:
   `netstat -ano | findstr :8000`, then `taskkill /PID <pid> /F`), then start the web server with `FRESHNESS_MINUTES=1440`.
3. Fully quit and reopen Claude Desktop; check `retail-availability` is in the tools menu.
4. Open http://127.0.0.1:8000 and follow the demo script below.

## Sample stores
12 stores, ~30 to 40 rows each, covering the main big-box departments. All names, brands, titles and addresses are made up.
`store_a` Boston Running Co (02115) and `store_b` Back Bay Sports (02116): shoes, apparel, accessories.
`store_c` Cambridge Outfitters (02139): trail/outdoor gear incl. kids shoes. `store_d` Green Grocer (02118): fruit,
vegetables, dairy, bakery, pantry with `organic`/`non-gmo`/`vegan`/`gluten-free`/`dairy-free` tags.
Defined in `src/sample_catalog.py`: `store_e` Circuit Corner Electronics (02110: headphones, TVs, laptops, phone
accessories, smart home, gaming, cameras), `store_f` Hearth & Home Goods (02134: cookware, small appliances, bedding,
bath, storage, cleaning), `store_g` Little Wonders Toys & Baby (02446: toys, games, puzzles, baby gear, kids clothes),
`store_h` Corner Apothecary (02114: vitamins, medicine, oral care, skincare, hair care, makeup), `store_i` Paws & Pantry
Pet Supply (02144: dog, cat, fish, small animals), `store_j` Beacon Page Books & Office (02108: books, school and office
supplies, art supplies), `store_k` Southie Auto & Garden (02127: car care, plants, garden tools, grills, snow gear),
`store_l` Brattle Street Threads (02138: jeans, dresses, outerwear, kids clothes, bags, jewelry, watches).
Every store includes dirty rows (store_b also has an invalid gender, `robot`) and most have one stale row.

**Live upload demo file:** `data/demo_upload_fenway_cycle_works.csv` (Fenway Cycle Works, 02215, address
1260 Boylston St, Boston, MA 02215) is *not* preloaded. Sign up as that store at `/get-started.html` and upload it:
28 valid rows and 5 rejected (negative price, `US$` currency, stock "a few", duplicate SKU+size, gender "everyone").
Bikes aren't sold anywhere else, so asking the chat for "a commuter bike, size M" afterwards proves it went live.

**Matching rules:** "sneakers"/"trainers" match "shoes"; "girl/boy/toddler" mean kids (kids shoes come in sizes 2 and 10-13); whole words only (so "men" never matches "women"); unisex and non-gendered items fit men/women
searches; kids searches return kids items (non-gendered items only when no kids item matches). If size and/or gender is ambiguous the assistant gets one
combined question, e.g. "What size do you need (in stock: 8, 9, 10) and is it for men or women?".

**Empty or expired catalog:** `search_products` returns `status: catalog_empty` (nothing uploaded) or `all_offers_stale` with a `message`, instead of blaming the shopper's query. If chat searches return nothing, run `python -m src.reset --load` or upload the CSVs first.

## Tools
| Tool | Plan module | What it does |
|---|---|---|
| `upload_catalog(store_id, csv_path)` | Validate + Publish | Validate, publish; returns `{store, status, items}` plus rejected rows with reasons |
| `update_stock(store_id, sku, stock, size?)` | Sync Stock | Simulated stock update (stands in for a Shopify webhook); refreshes the offer's timestamp |
| `search_products(query, size?, color?, gender?, store?, zip?, location?, radius_miles?)` | Search | Fresh, in-stock offers matching whole words in name/brand/category/color/attributes ("women's", "male" etc. act as a gender filter), nearest-first with `distance_miles` when `location` is given; each has a one-line `answer`. Returns `needs_clarification` + a question when ambiguous or empty |
| `get_stock(sku, store_id, size?)` | Sync Stock check | `in_stock` / `out_of_stock` / `unconfirmed` (stale) |
| `create_checkout(items)` | Checkout | Builds a cart from `[{offer_id, qty}]` (items may span stores) and returns a `checkout_url` to the Onshelf checkout page. All-or-nothing: any stale/sold-out item is rejected with a reason. Orders nothing by itself |
| `add_to_checkout(checkout_id, items)` | Checkout | Adds items to an open cart (quantities add up) |
| `get_checkout_status(checkout_id)` | Checkout | `open` / `completed` (with order ids, pickup stores, addresses) / `expired` |

## How this maps to the build plan (Part B)
| Plan item | Where it lives |
|---|---|
| Module 1 Validate | `validate.py` (rules) |
| Module 2 Publish | `publish.py` (replace-store-offers) |
| Module 3 Sync Stock | `freshness.py`, `update_stock`, `get_stock` |
| Module 4 Parse | The chat client's LLM turns the message into tool args (steered by the server `INSTRUCTIONS`) |
| Module 5 Search | `search_products` |
| Module 6 Answer | Tools return a plain-language `answer`; the client LLM relays it |
| Module 7 Checkout | `create_checkout` → `/checkout/<token>` web page → `orders.place_orders` (one order per store, UNIQUE idempotency key per cart+store) |

| Rule | How it is enforced |
|---|---|
| R-ACC-01 never say in stock unless fresh | Search/order filter on freshness; `get_stock` reports stale as `unconfirmed` with no stock count |
| R-CLAR-01 clarify when ambiguous / no match | `search_products` returns `needs_clarification` + question and withholds results (blank query, sized item with no size, size unavailable, nothing found) |
| R-UX-01 store, price, stock in one reply | Every result carries an `answer` string in that format |
| R-DUP-01 never confirm a duplicate | A cart can be ordered once: resubmitting, refreshing or reopening the link shows the original orders and creates nothing |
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
6. **Checkout link.** *"I'll take the cheapest pair, and add 2 almond milks."* → the assistant calls `create_checkout` and
   replies with a link. Open it (`python -m src.web` must be running): items grouped by pickup store, live stock, quantity
   controls. Click **Place pickup order** → pickup passes `ORD-001` (shoes store) and `ORD-002` (Green Grocer).
7. **No duplicates.** Press back and click **Place pickup order** again, or reopen the link → "already ordered", no second
   order, stock decremented once. Ask the assistant *"Did my order go through?"* → `get_checkout_status` gives the order ids.
   Log in as a merchant to see the order under **Orders** and click **Mark picked up**.
8. **Grocery.** *"Do you have vegan dairy-free options?"* → Green Grocer: Almond Milk $4.50. Also *"non GMO fruits nearby, I'm in Boston, MA"*.
9. **Sync stock.** *"Update stock for SH100-BLU size 8 at store_a to 1."* → search shows the new count.
10. *(Optional)* Set `FRESHNESS_MINUTES` to a very small number to show everything expiring and ordering refused.

**Demo-day tip:** offers expire after `FRESHNESS_MINUTES` (default 60). For a long session set it to `1440` in the Claude Desktop config `env`.

## What works / what's faked
**Works:** CSV validation (price, ISO currency, integer stock, required fields, duplicates) with a
`validation_log`; per-store replace-on-publish with stable offer ids (`store:sku:size`); freshness
filtering in search and orders; atomic order transactions with UNIQUE idempotency keys.
**Faked / simplified:** payments (shoppers pay at the counter; no card is taken); 5% fee is recorded, not collected; ISO 4217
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
validation report (valid rows, rejected rows with reasons), then click **Publish**. The dashboard uses the same
Onshelf look as the marketing site (`site/styles.css`) and lists the store's pickup **Orders** with a
**Mark picked up** button. Publishing replaces that
store's catalog in the same SQLite database the MCP server reads, so the chat assistant sees it immediately.
`store_id` / `store_name` in the CSV are overridden with the merchant's own, so a merchant can't publish to
another store. "Mark as confirmed now" (default on) sets `updated_at` to the upload time so offers aren't hidden
as stale. Passwords are scrypt-hashed; sessions are server-side with CSRF tokens. Tests: `tests/test_web.py`.

### Marketing site and onboarding (`site/`)

Plain HTML/CSS/JS, no build step, served by the same server (`/`, `/about.html`, `/get-started.html`).
Get started creates the store via `POST /api/signup`, then reuses `/upload` and `/uploads/{id}/publish`.
Helper endpoints: `GET /api/session` (CSRF token) and `GET /api/schema` (CSV columns, currencies).

### Shopper checkout (`/checkout/<token>`)

The chat assistant never places orders itself. `create_checkout` stores a cart (random token, no shopper data) and
returns a link. The page groups items by pickup store, shows live stock, and lets the shopper change quantities or
remove items. **Place pickup order** re-checks freshness and stock, then creates one order per store in a single
transaction and shows a pickup pass (order number, store address, amount to pay at the counter). Expired links
(`CART_MINUTES`), sold-out or stale items are explained on the page and block the order. Code: `src/orders.py`
(shared cart/order rules), checkout handlers in `src/web.py`. Tests: `tests/test_checkout.py`.
