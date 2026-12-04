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

## 7. Git history (pushed to GitHub, `main`)
| Commit | Summary |
|---|---|
| `41968b7` | Prototype 1: MCP server |
| `5a35f0d` | Plan alignment, grocery store, simulated geolocation |
| `3e80f61` | color/gender/brand, richer data, reset command |
| `89b1c6e` | Empty-catalog replies, sneaker synonyms, kids sizes |

- GitHub blocked the first push because of the private-email setting. Fixed by using the GitHub noreply address for this repo.
- A pull showed no new teammate commits yet (as of the last check).

## 8. Known limitations
- Payments are simulated; no Shopify connector (CSV only); no auth.
- ISO 4217 check uses a hardcoded list of ~24 currencies.
- Location only works for the Greater Boston table in `geo.py`.
- Unspecified searches (e.g. "running shoes") list kids sizes alongside adult sizes in the size question.
- Offers expire after an hour by default; set `FRESHNESS_MINUTES` to `1440` in the Claude Desktop config for long demos.

## 9. Demo-day checklist
1. `python -m src.reset` (or `--load` to skip uploads).
2. Fully quit and reopen Claude Desktop (Cmd+Q).
3. Confirm `retail-availability` appears in the tools menu (Settings → Developer shows errors).
4. Follow the 10-step demo script in `README.md`.
