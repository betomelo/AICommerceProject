"""FastMCP server. Run: python -m src.server (stdio).

Plan modules -> code: Validate (validate.py) · Publish (publish.py) · Sync Stock (freshness.py +
update_stock) · Search (search_products) · Checkout (place_order). Parse and Answer are done by the
chat client's LLM, steered by INSTRUCTIONS below and by the structured replies of each tool.
"""
import uuid
from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP

from . import db
from .attrs import GENDER_ALIASES, GENDER_LABEL, normalize_gender, norm_word, raw_tokens, size_key, tokens
from .geo import miles_between, resolve_location, zip_coords
from .freshness import cutoff, freshness_minutes, is_fresh, normalize_ts, utcnow
from .publish import publish
from .validate import log_validation, read_csv, validate_rows

FEE_RATE = 0.05

INSTRUCTIONS = """\
You help shoppers find products at local independent stores and order them.
- Parse the shopper's message into query (item words), size, color, gender (men/women/kids), store, zip,
  location and call search_products.
  Pass the shopper's stated location as `location`; for "nearby" also set radius_miles (about 2).
- R-ACC-01: only say an item is in stock if the tool reports it fresh and in stock. If a tool says
  an offer is stale/unconfirmed, say you cannot confirm availability.
- If search_products returns status catalog_empty or all_offers_stale, tell the user the catalog is
  unavailable and why (use `message`); do not ask the shopper to rephrase.
- R-CLAR-01: if a tool returns needs_clarification, ask its clarifying_question and wait. Never invent results.
- R-UX-01: every answer is one short, plain reply naming the store, price and stock status.
  Use the tool's `answer` text.
- R-DUP-01: when ordering, generate one idempotency_key per purchase attempt and reuse it on retries.
  If place_order reports a duplicate, say the order was blocked as a duplicate and give the original order id.
- R-PRIV-01: never ask for or store personal identifiers.
"""

mcp = FastMCP("retail-availability", instructions=INSTRUCTIONS)


@mcp.tool()
def upload_catalog(store_id: str, csv_path: str) -> dict:
    """Validate a store's CSV and publish the clean rows as live offers.

    Replaces the store's previous offers. Returns publication status, counts and rejected rows.
    """
    try:
        rows = read_csv(csv_path)
    except (OSError, ValueError) as e:
        return {"ok": False, "error": f"could not read CSV: {e}"}
    result = validate_rows(rows, store_id)
    conn = db.connect()
    log_validation(conn, store_id, len(rows), len(result["clean_rows"]), len(result["rejected_rows"]))
    published = publish(conn, store_id, result["clean_rows"])
    stale = sum(1 for r in result["clean_rows"] if not is_fresh(r["updated_at"]))
    store_name = result["clean_rows"][0]["store_name"] if result["clean_rows"] else store_id
    return {
        "ok": True,
        "store": store_name,
        "store_id": store_id,
        "status": "published",
        "items": published,
        "total_rows": len(rows),
        "rejected": len(result["rejected_rows"]),
        "published_but_stale": stale,  # published, but hidden from search until refreshed
        "rejected_rows": result["rejected_rows"],
    }


def _money(price: float, currency: str) -> str:
    return f"${price:.2f}" if currency == "USD" else f"{price:.2f} {currency}"


def _label(r) -> str:
    name = r["name"]
    if r["brand"] and r["brand"].lower() not in name.lower():
        name = f"{r['brand']} {name}"
    parts = []
    if r["gender"] in GENDER_LABEL:
        parts.append(GENDER_LABEL[r["gender"]])
    if r["color"]:
        parts.append(r["color"])
    if r["size"]:
        parts.append(f"size {r['size']}")
    return name + (f" ({', '.join(parts)})" if parts else "")


def _offer_view(r) -> dict:
    return {"offer_id": r["offer_id"], "store_id": r["store_id"], "store_name": r["store_name"],
            "zip": r["zip"], "sku": r["sku"], "name": r["name"], "brand": r["brand"],
            "gender": r["gender"], "color": r["color"], "size": r["size"],
            "category": r["category"], "attributes": r["attributes"],
            "price": r["price"], "currency": r["currency"], "stock": r["stock"]}


def _clarify(question: str, **extra) -> dict:
    return {"results": [], "needs_clarification": True, "clarifying_question": question,
            "status": "needs_clarification", **extra}


@mcp.tool()
def search_products(query: str, size: str | None = None, store: str | None = None,
                    zip: str | None = None, location: str | None = None,
                    radius_miles: float | None = None, color: str | None = None,
                    gender: str | None = None) -> dict:
    """Search live offers by keywords (e.g. query='running shoes', size='9', gender='women', color='blue').

    Keywords match whole words in name, brand, category, color and attributes (e.g. 'waterproof',
    'non-gmo'). Gender words in the query ("women's", "male") also work as a filter; unisex and
    non-gendered items match everyone. Only fresh, in-stock offers are returned. `store` matches
    store id or name; `zip` is exact. `location` (e.g. 'Boston, MA' or a zip; Greater Boston only,
    simulated) sorts results nearest-first and adds distance; `radius_miles` limits how far to look
    ('nearby' ~ 2). If the request is ambiguous (size or gender missing) or matches nothing, returns
    needs_clarification with a question to ask the shopper.
    """
    words = raw_tokens(query)
    want = {GENDER_ALIASES[w] for w in words if w in GENDER_ALIASES}
    if gender:
        g = normalize_gender(gender)
        if not g:
            return _clarify("Is this for men, women, kids or unisex?")
        want.add(g)
    terms = [norm_word(w) for w in words if w not in GENDER_ALIASES]
    if not terms:
        return _clarify("What product are you looking for?")

    def matches(r) -> bool:
        return set(terms) <= tokens(f"{r['name']} {r['brand']} {r['category']} {r['attributes']} {r['color']}")

    conn = db.connect()
    total = conn.execute("SELECT COUNT(*) FROM offers").fetchone()[0]
    if total == 0:
        return {"results": [], "needs_clarification": False, "clarifying_question": None,
                "status": "catalog_empty",
                "message": "No store catalog has been published yet, so there is nothing to search. "
                           "A merchant must run upload_catalog first. This is not a problem with the query."}
    if conn.execute("SELECT COUNT(*) FROM offers WHERE updated_at >= ?", (cutoff(),)).fetchone()[0] == 0:
        return {"results": [], "needs_clarification": False, "clarifying_question": None,
                "status": "all_offers_stale",
                "message": f"All {total} published offers are older than {freshness_minutes()} minutes, so none "
                           "can be confirmed. A merchant must re-upload the catalog or run update_stock."}
    sql = "SELECT * FROM offers WHERE 1=1"
    args: list = []
    if zip:
        sql += " AND zip = ?"
        args.append(zip.strip())
    if store:
        sql += " AND (LOWER(store_id) = ? OR LOWER(store_name) LIKE ?)"
        args += [store.strip().lower(), f"%{store.strip().lower()}%"]
    candidates = [r for r in conn.execute(sql + " ORDER BY price", args).fetchall() if matches(r)]
    live = [r for r in candidates if r["stock"] > 0 and r["updated_at"] >= cutoff()]

    # Location is used only for this query; it is never stored (R-PRIV-01).
    dist: dict[str, float] = {}
    if location:
        here = resolve_location(location)
        if here is None:
            return _clarify(f"I don't recognize '{location}'. Try a Greater Boston city or zip code.")
        for r in live:
            there = zip_coords(r["zip"])
            if there:
                dist[r["offer_id"]] = round(miles_between(here, there), 1)
        live.sort(key=lambda r: dist.get(r["offer_id"], float("inf")))
        if radius_miles is not None:
            near = [r for r in live if dist.get(r["offer_id"], float("inf")) <= radius_miles]
            if not near and live:
                closest = live[0]
                return _clarify(f"Nothing within {radius_miles:g} miles. The closest match is "
                                f"{closest['store_name']}, {dist.get(closest['offer_id'], '?')} miles away. "
                                "Want to widen the search?")
            live = near

    if want:  # unisex items fit men/women; kids searches only match kids (or non-gendered) items
        ok = ("kids", "") if "kids" in want else ("", "unisex", *want)
        fits = [r for r in live if r["gender"] in ok]
        if not fits and live:
            have = sorted({r["gender"] for r in live if r["gender"] in GENDER_LABEL})
            wanted = " / ".join(GENDER_LABEL.get(g, g) for g in sorted(want))
            if have:
                return _clarify(f"I couldn't find that for {wanted} in stock, only for "
                                f"{' and '.join(GENDER_LABEL[g] for g in have)}. Want to see those?",
                                available_genders=have)
            return _clarify(f"I couldn't find a {wanted} version in stock right now. "
                            "Want me to look for something else?")
        live = fits

    if color:
        c = color.strip().lower()
        colored = [r for r in live if r["color"] == c]
        if not colored and live:
            colors = sorted({r["color"] for r in live if r["color"]})
            return _clarify(f"No {c} option in stock right now. Colors available: {', '.join(colors)}. "
                            "Would one of those work?", available_colors=colors)
        live = colored

    if size:
        sized = [r for r in live if r["size"] == size.strip().upper() or r["size"] == size.strip()]
        if not sized and live:
            sizes = sorted({r["size"] for r in live if r["size"]}, key=size_key)
            return _clarify(f"No size {size} in stock right now. Sizes available: {', '.join(sizes)}. "
                            "Would one of those work?", available_sizes=sizes)
        live = sized

    if not live:
        if candidates:
            return _clarify("I found matching items but none are confirmed in stock right now. "
                            "Would you like to try a different item or store?")
        return _clarify(f"I couldn't find '{query}'. Can you describe it another way, or tell me the "
                        "category, size or store?")

    # One combined question when size and/or gender is still ambiguous.
    sizes = sorted({r["size"] for r in live if r["size"]}, key=size_key)
    genders = sorted({r["gender"] for r in live if r["gender"] in ("men", "women")})
    need_size = not size and len(sizes) > 1
    need_gender = not want and len(genders) > 1
    if need_size or need_gender:
        asks = []
        if need_size:
            asks.append(f"what size do you need (in stock: {', '.join(sizes)})")
        if need_gender:
            asks.append("is it for men or women")
        question = " and ".join(asks)
        return _clarify(question[0].upper() + question[1:] + "?",
                        **({"available_sizes": sizes} if need_size else {}),
                        **({"available_genders": genders} if need_gender else {}))

    def answer(r) -> str:
        d = dist.get(r["offer_id"])
        away = "" if d is None else (", under 0.1 miles away," if d < 0.1 else f", {d:g} {'mile' if d == 1 else 'miles'} away,")
        return (f"{r['store_name']}{away} has {_label(r)} for "
                f"{_money(r['price'], r['currency'])}. {r['stock']} in stock.")

    results = [{**_offer_view(r), "answer": answer(r),
                **({"distance_miles": dist[r["offer_id"]]} if r["offer_id"] in dist else {})} for r in live]
    return {"results": results, "needs_clarification": False, "clarifying_question": None, "status": "ok"}


@mcp.tool()
def get_stock(sku: str, store_id: str, size: str | None = None) -> list[dict]:
    """Current availability for a SKU at a store. Stale offers are reported as unconfirmed, never in stock."""
    sql = "SELECT * FROM offers WHERE sku = ? AND store_id = ?"
    args = [sku, store_id]
    if size:
        sql += " AND size = ?"
        args.append(size.strip())
    out = []
    for r in db.connect().execute(sql, args).fetchall():
        view = _offer_view(r)
        if not is_fresh(r["updated_at"]):
            view.update(stock=None, last_known_stock=r["stock"], in_stock=False, freshness="expired",
                        status="unconfirmed",
                        answer=f"{r['store_name']}'s listing for {_label(r)} was last updated "
                               f"{r['updated_at']}; I can't confirm it's available.")
        else:
            status = "in_stock" if r["stock"] > 0 else "out_of_stock"
            tail = f"{r['stock']} in stock." if r["stock"] > 0 else "Out of stock."
            view.update(in_stock=r["stock"] > 0, freshness="fresh", status=status,
                        answer=f"{r['store_name']} has {_label(r)} for "
                               f"{_money(r['price'], r['currency'])}. {tail}")
        view["updated_at"] = r["updated_at"]
        out.append(view)
    return out


@mcp.tool()
def update_stock(store_id: str, sku: str, stock: int, size: str | None = None) -> dict:
    """Sync Stock: set a new stock count for a SKU (simulates a Shopify webhook / merchant re-upload).

    Refreshes the offer's timestamp, so a stale offer becomes current again.
    """
    if stock < 0:
        return {"ok": False, "error": "stock must be >= 0"}
    sql = "UPDATE offers SET stock = ?, updated_at = ? WHERE store_id = ? AND sku = ?"
    args = [stock, normalize_ts(utcnow().isoformat()), store_id, sku]
    if size:
        sql += " AND size = ?"
        args.append(size.strip())
    updated = db.connect().execute(sql, args).rowcount
    if not updated:
        return {"ok": False, "error": f"no offer found for sku {sku} at {store_id}"}
    return {"ok": True, "store_id": store_id, "sku": sku, "stock": stock, "offers_updated": updated}


def _order_view(o) -> dict:
    return {"order_id": o["order_id"], "offer_id": o["offer_id"], "qty": o["qty"],
            "total": o["total"], "fee": o["fee"], "status": o["status"]}


@mcp.tool()
def place_order(offer_id: str, qty: int, idempotency_key: str) -> dict:
    """Place a simulated order. Reusing an idempotency_key is blocked as a duplicate (nothing re-charged)
    and the original order is returned."""
    if qty < 1:
        return {"ok": False, "error": "qty must be >= 1"}
    if not idempotency_key.strip():
        return {"ok": False, "error": "idempotency_key is required"}
    conn = db.connect()
    conn.execute("BEGIN IMMEDIATE")  # one write transaction: check + decrement + insert
    try:
        existing = conn.execute("SELECT * FROM orders WHERE idempotency_key = ?",
                                (idempotency_key,)).fetchone()
        if existing:
            conn.execute("ROLLBACK")
            return {"ok": False, "duplicate": True, "order_id": existing["order_id"],
                    "error": f"Duplicate order blocked: already placed as {existing['order_id']}. "
                             "Nothing was charged again.",
                    "original_order": _order_view(existing)}
        offer = conn.execute("SELECT * FROM offers WHERE offer_id = ?", (offer_id,)).fetchone()
        error = None
        if offer is None:
            error = "offer not found"
        elif not is_fresh(offer["updated_at"]):
            error = "offer is expired (stale data)"
        elif offer["stock"] <= 0:
            error = "out of stock"
        elif qty > offer["stock"]:
            error = f"only {offer['stock']} in stock"
        if error:
            conn.execute("ROLLBACK")
            return {"ok": False, "error": error}
        total = round(offer["price"] * qty, 2)
        n = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] + 1
        order_id = f"ORD-{n:03d}"
        conn.execute("UPDATE offers SET stock = stock - ? WHERE offer_id = ?", (qty, offer_id))
        conn.execute(
            "INSERT INTO orders (order_id, offer_id, qty, total, fee, idempotency_key, status, created_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (order_id, offer_id, qty, total, round(total * FEE_RATE, 2), idempotency_key,
             "confirmed", datetime.now(timezone.utc).isoformat(timespec="seconds")))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    order = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    return {"ok": True, "duplicate": False, **_order_view(order),
            "message": "Order confirmed (payment simulated)."}


def main() -> None:
    mcp.run()  # stdio


if __name__ == "__main__":
    main()
