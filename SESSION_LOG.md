# Session Log: building the Retail Availability MCP prototype

A running record of what was built and decided so far, so teammates can catch up quickly.

## 1. Starting point
- Empty folder with an empty git repo (nested one level: `AICommerceProject/AICommerceProject`).
- First scaffold was a generic FastAPI + MCP layout. It was **discarded** when the real spec arrived (flat `src/` layout, SQLite, FastMCP, `python -m src.server`).

## 2. Prototype 1 (from the one-hour spec)
Core loop: **upload CSV → validate → publish → search in chat → check stock → place order (no duplicates)**.

| File | Purpose |
|---|---|
| `src/db.py` | SQLite schema (`offers`, `validation_log`, `orders`), auto-migration for new columns |
| `src/validate.py` | Rules: price > 0, ISO currency, integer stock >= 0, required fields, no duplicate (store, sku, size), valid gender |
| `src/publish.py` | Replace a store's offers atomically; stable `offer_id` = `store:sku:size` |
| `src/freshness.py` | Offers expire after `FRESHNESS_MINUTES` (default 60) |
| `src/server.py` | FastMCP tools: `upload_catalog`, `search_products`, `get_stock`, `update_stock`, `place_order` |
| `src/sample_data.py` | Generates 4 store CSVs with fresh timestamps and deliberate dirty rows |
| `tests/` | pytest suite (68 tests at last count) |

Decisions and gotchas:
- The system Python was 3.9, so the venv uses Homebrew **Python 3.13**.
- `mcp` 2.x renamed FastMCP, so `requirements.txt` pins **`mcp<2`**.
- Stale rows (old `updated_at`) are **published but hidden**, not rejected.
- Payments are mocked; a 5% fee is recorded on each order.

## 3. Aligned to the Part B build plan
Gaps found and fixed:
- **Sync Stock**: added the `update_stock` tool (simulates a Shopify webhook).
- **R-ACC-01**: `get_stock` reports stale offers as `unconfirmed`, never in stock.
- **R-CLAR-01**: search returns clarifying questions (blank query, missing size, unavailable size, nothing found).
- **R-UX-01**: every result has a one-line `answer` naming store, price, stock.
- **R-DUP-01**: a duplicate idempotency key is **blocked** (`ok: false, duplicate: true`) and points to the original order.
- **R-PRIV-01**: no shopper data stored (tested). Location is used per query only.
- Catalog fields `category` and `attributes` added; order ids became `ORD-001`, `ORD-002`...
- Server `INSTRUCTIONS` encode the behavior rules for the chat client's LLM (Parse and Answer modules).
- README maps each plan module and rule to code.

## 4. Grocery store and simulated geolocation
- Added **`store_d` Green Grocer** (zip 02118) so the plan's "non GMO fruits" example works.
- **`src/geo.py`**: built-in table of ~14 Greater Boston zips and 4 cities, haversine distance, no geocoding API.
- `search_products` takes `location` and `radius_miles`; results sort nearest-first with `distance_miles`.
- Search tolerates plurals and hyphens ("non GMO fruits" matches `non-gmo`, `fruit`).

## 5. Teammate request: more attributes and rows
Brainstormed, then built:
- Real columns **`color`, `gender`, `brand`**. Gender values: `men`, `women`, `kids`, `unisex` (invalid values like `robot` are rejected).
- **Whole-word matching** so "men" never matches "women". Synonyms: male/female/mens/womens, etc. Unisex fits men/women searches; kids searches return only kids items.
- **One combined clarifying question** when size and/or gender is ambiguous.
- ~30 rows per store; expanded grocery with `vegan`, `gluten-free`, `dairy-free` tags.
- Natural size ordering (S, M, L; 8, 9, 10).
- **`python -m src.reset [--load]`**: wipes the database and regenerates fresh CSVs (`--load` also publishes all stores).
- README demo script rewritten around the new features.

## 6. Debugging in Claude Desktop
1. Claude Desktop config had a **missing comma** (invalid JSON); fixed.
2. Server failed with `No module named 'src'`: Claude Desktop **ignores `cwd`**. Fixed by setting `PYTHONPATH` in the config `env` (README updated).
3. A debug file from a chat session showed every search returning "couldn't find". Root cause: **the catalog was empty** (database had been reset, nothing uploaded). Fixes:
   - `search_products` now returns `status: catalog_empty` / `all_offers_stale` with an explanatory message, and every reply carries a `status`.
   - "sneakers"/"trainers" now match "shoes"; "girl/boy/toddler" mean kids.
   - Fixed a blank "I only found this for ." message.
   - Added kids sneakers and little-kid sizes 10-13.

## 7. Merchant portal (web)
`src/web.py` (Starlette, run with `python -m src.web`, http://127.0.0.1:8000):
- Merchant signup/login (scrypt hashes, server-side sessions, CSRF tokens). One account per store; `store_id` is generated from the store name.
- Upload CSV, then review a validation report (valid vs rejected rows with reasons), then **Publish**. Publishing replaces that store's offers in the same SQLite DB the MCP server reads, so chat sees it immediately.
- `store_id`/`store_name` in the CSV are overridden with the merchant's own, so one merchant can't publish into another store.
- "Mark as confirmed now" (default on) sets `updated_at` to upload time so offers aren't hidden as stale.
- New tables: `merchants` (with `address`), `sessions`, `uploads`. Tests in `tests/test_web.py` (84 total now).
- Sample file for demos: `data/true_value_hardware.csv` (47 valid rows, 3 deliberately bad).

## 8. Onshelf marketing site and onboarding
Built with the frontend-design skill, in `site/` (plain HTML/CSS/vanilla JS, no build step), served by the same server:
- `index.html`: dark, Apple-style home page. Hero is a sticky scroll-driven phone demo (`js/hero.js`); reduced-motion shows the final state.
- `about.html`, and `get-started.html` (3 steps: create store, upload inventory, preview the shopper chat) with `js/get-started.js` doing client-side CSV parsing and row-level fix messages.
- Shared `styles.css` with the design tokens; wordmark and SVG favicon.
- New endpoints: `POST /api/signup` (JSON, stores street address), `GET /api/session` (CSRF), `GET /api/schema`. Step 2 reuses `/upload` and `/uploads/{id}/publish`. `/` now serves the home page.
- Decisions: black text on the blue (white fails contrast); address must include a zip (needed for distance search); added an error red token.
- Not done: email verification, password reset, HTTPS/secure cookies, restyling the old login/dashboard pages. The "0.4 mi" in the hero is demo copy.

## 9. Dashboard restyle and web checkout (Dec 6)
Decisions (from the plan review): restyle the existing server-rendered pages rather than rebuild them in JS; **all orders go
through the website** (`place_order` removed from chat); in-store pickup with **no personal details** for now (may revisit);
orders shown on the merchant dashboard; **multi-item cart**.
- **Look and feel:** `src/web.py` dropped its own teal CSS and now uses `site/styles.css`, the Onshelf header and footer.
  Login, signup, dashboard, upload review and error pages restyled. Dashboard headline is a sentence ("37 items on the
  shelf") instead of stat tiles; drag-and-drop upload box (`site/js/dashboard.js`, works without JS). New amber `--warn` token.
- **Checkout:** new `src/orders.py` holds the cart and order rules for both chat and web. MCP tools `create_checkout`,
  `add_to_checkout`, `get_checkout_status` replace `place_order`. Shoppers open `/checkout/<token>`, adjust quantities,
  and place the order; a cart spanning stores becomes one order per store (each is a pickup). The confirmation is a
  "pickup pass" with a large order number. Payment is at the counter.
- **Schema:** new `carts`, `cart_items`, `order_items`; `orders` is now per store per cart (`cart_token`, `store_id`,
  `currency`, `picked_up_at`). An old single-item `orders` table is renamed to `orders_legacy` automatically.
- **Dashboard orders:** list with items, total, 5% fee, status; **Mark picked up** (CSRF-protected, own store only).
- Demo store pickup addresses live in `sample_data.STORE_ADDRESSES` (made up).
- Also fixed: catalog showed "Live" for sold-out items (now "Sold out").
- New env vars: `ONSHELF_BASE_URL` (where links point), `CART_MINUTES` (link lifetime, default 120).
- Tests: 90 (new `tests/test_checkout.py`; old `place_order` tests rewritten for carts).
- Demo now needs **both** `python -m src.server` (via Claude Desktop) and `python -m src.web` running.
- Demo setup tested end to end on Dec 6: Claude Desktop config `env` now has `FRESHNESS_MINUTES=1440` and
  `ONSHELF_BASE_URL=http://127.0.0.1:8000`; run the web server with the same `FRESHNESS_MINUTES` so chat and checkout agree
  on what's fresh. A demo merchant login tied to `store_b` (Back Bay Sports) was added by hand so chat orders show on a
  dashboard (`reset` wipes it). Gotcha: an old `src.web` process from Dec 4 was still holding port 8000 with stale code.

## 10. Bigger demo catalog (Dec 7)
- 8 more stores in `src/sample_catalog.py` so the demo covers big-box departments: electronics, home and kitchen, toys
  and baby, health and beauty, pets, books and office, auto and garden, fashion. 12 stores, ~430 offers. All names and
  brands are made up; each new store has 3 dirty rows and 1 stale row. Zips are all in the `geo.py` table.
- `data/demo_upload_fenway_cycle_works.csv` (generated by `sample_data`, not preloaded) for the live web-portal upload:
  28 valid, 5 rejected. Bikes are a category no other store has.
- Search fix: kids searches now return only kids items when there are any, so "toys for my daughter" doesn't list cat
  toys (non-gendered items still show when no kids item matches).
- Live demo DB was re-published store by store (not reset), keeping the demo merchant login and orders.

## 11. Tommy's web chat merged in (Dec 8)
- Tommy merged his repo (`4f51948`): a Flask web chat (`app.py`, `chat.html`) that calls the Claude API with tool use, a
  `.mcpb` extension `manifest.json`, `.env.example`, and top-level copies of an older `server.py`/`db.py`/... and CSVs.
- Cleanup: `app.py` now imports `src.server` (checkout tools, all 12 stores) instead of the old top-level copy, which
  was removed with the other duplicates and `static/portal.css`. Search tool schema gained `color`/`gender`.
  `max_tokens` 1024 -> 16000; server-side refusal fallback on (`fallbacks="default"`); refusal and missing-credential
  errors handled. `chat.html` turns URLs into links. `manifest.json` runs `python -m src.server` with paths relative to
  the package. `requirements.txt` adds `anthropic`, `flask`, `python-dotenv`.
- Tommy OK'd the changes. His original version is kept untouched on the `tommy-original` branch (commit `4f51948`).
- README now has Windows setup (PowerShell and Command Prompt), a Windows Claude Desktop config, and a demo-day checklist.
- Demo surface decided: **Claude Desktop** on Beto's Mac (the web chat is optional and needs Claude API credentials).

## 12. Git history (pushed to GitHub, `main`)
| Commit | Summary |
|---|---|
| `41968b7` | Prototype 1: MCP server |
| `5a35f0d` | Plan alignment, grocery store, simulated geolocation |
| `3e80f61` | color/gender/brand, richer data, reset command |
| `89b1c6e` | Empty-catalog replies, sneaker synonyms, kids sizes |
| `a6c7ba6` | Merchant web portal for catalog upload |
| `ba7b46d` | Onshelf marketing site and onboarding flow |
| `206f1dc` | Session log update |
| (this push) | Dashboard restyle, web checkout with multi-item carts, dashboard orders |

- GitHub blocked the first push because of the private-email setting. Fixed by using the GitHub noreply address for this repo.
- A pull showed no new teammate commits yet (as of the last check).

## 13. Known limitations
- Payments are not taken (pay at pickup); no Shopify connector (CSV only). Checkout links work for anyone who has the link (no shopper accounts). Merchant auth exists but is basic (no email verification or reset).
- ISO 4217 check uses a hardcoded list of ~24 currencies.
- Location only works for the Greater Boston table in `geo.py`.
- Unspecified searches (e.g. "running shoes") list kids sizes alongside adult sizes in the size question.
- Offers expire after an hour by default; set `FRESHNESS_MINUTES` to `1440` in the Claude Desktop config for long demos.

## 14. Demo-day checklist
1. `python -m src.reset` (or `--load` to skip uploads).
2. Start `python -m src.web` (checkout links and the merchant dashboard need it). Fully quit and reopen Claude Desktop (Cmd+Q).
3. Confirm `retail-availability` appears in the tools menu (Settings → Developer shows errors).
4. Follow the 10-step demo script in `README.md`.
5. For the merchant side, run `python -m src.web`, sign up as Fenway Cycle Works at `/get-started.html` and upload `data/demo_upload_fenway_cycle_works.csv`.
