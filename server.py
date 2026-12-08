"""FastMCP server. Run: python -m src.server (stdio).

Plan modules -> code: Validate (validate.py) · Publish (publish.py) · Sync Stock (freshness.py +
update_stock) · Search (search_products) · Checkout (place_order). Parse and Answer are done by the
chat client's LLM, steered by INSTRUCTIONS below and by the structured replies of each tool.
"""
import uuid
from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP

try:
    from . import db
    from .geo import miles_between, resolve_location, zip_coords
    from .freshness import cutoff, is_fresh, normalize_ts, utcnow
    from .publish import publish
    from .validate import log_validation, read_csv, validate_rows
except ImportError:
    import db
    from geo import miles_between, resolve_location, zip_coords
    from freshness import cutoff, is_fresh, normalize_ts, utcnow
    from publish import publish
    from validate import log_validation, read_csv, validate_rows

FEE_RATE = 0.05

INSTRUCTIONS = """\
You help shoppers find products at local independent stores and order them.
- Parse the shopper's message into query (item words), size, store, zip, location and call search_products.
  Pass the shopper's stated location as `location`; for "nearby" also set radius_miles (about 2).
- R-ACC-01: only say an item is in stock if the tool reports it fresh and in stock. If a tool says
  an offer is stale/unconfirmed, say you cannot confirm availability.
- R-CLAR-01: if a tool returns needs_clarification, ask its clarifying_question and wait. Never invent results.
- R-UX-01: every answer is one short, plain reply naming the store, price and stock status.
  Use the tool's `answer` text.
- R-DUP-01: when ordering, generate one idempotency_key per purchase attempt and reuse it on retries.
  If place_order reports a duplicate, say the order was blocked as a duplicate and give the original order id.
- R-PRIV-01: never ask for or store personal identifiers.
- R-TOTAL-01: when confirming an order, always state the single combined `grand_total` from place_order
  as the amount the shopper pays. Do not list the item price and the fee as separate unexplained numbers.
- R-SCOPE-01: Only state facts that come directly from a tool's result. Never use web search, and never add
  outside reasoning, guesses, or assumptions not present in the tool's response (for example, inferring why a
  store might not carry an item). If a tool returns no match, say so plainly without speculating why.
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
    return r["name"] + (f" (size {r['size']})" if r["size"] else "")


def _offer_view(r) -> dict:
    return {"offer_id": r["offer_id"], "store_id": r["store_id"], "store_name": r["store_name"],
            "zip": r["zip"], "sku": r["sku"], "name": r["name"], "size": r["size"],
            "category": r["category"], "attributes": r["attributes"],
            "price": r["price"], "currency": r["currency"], "stock": r["stock"]}


def _clarify(question: str, **extra) -> dict:
    return {"results": [], "needs_clarification": True, "clarifying_question": question, **extra}


@mcp.tool()
def search_products(query: str, size: str | None = None, store: str | None = None,
                    zip: str | None = None, location: str | None = None,
                    radius_miles: float | None = None) -> dict:
    """Search live offers by keywords (e.g. query='running shoes', size='9').

    Keywords match product name, category and attributes (e.g. 'waterproof'). Only fresh, in-stock
    offers are returned. `store` matches store id or name; `zip` is exact. `location` (e.g. 'Boston, MA' or a zip; Greater Boston only, simulated) sorts
    results nearest-first and adds distance; `radius_miles` limits how far to look ('nearby' ~ 2). If the request is
    ambiguous or matches nothing, returns needs_clarification with a question to ask the shopper.
    """
    terms = [t[:-1] if len(t) > 3 and t.endswith("s") else t for t in query.lower().replace("-", " ").split()]
    if not terms:
        return _clarify("What product are you looking for?")

    def matches(r) -> bool:
        hay = f"{r['name']} {r['category']} {r['attributes']}".lower().replace(",", " ").replace("-", " ")
        return all(t in hay for t in terms)

    conn = db.connect()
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

    if size:
        sized = [r for r in live if r["size"] == size.strip()]
        if not sized and live:
            sizes = sorted({r["size"] for r in live if r["size"]})
            return _clarify(f"No size {size} in stock right now. Sizes available: {', '.join(sizes)}. "
                            "Would one of those work?", available_sizes=sizes)
        live = sized
    else:
        sizes = sorted({r["size"] for r in live if r["size"]})
        if len(sizes) > 1:  # a sized item with no size given is ambiguous
            return _clarify(f"What size do you need? Sizes in stock: {', '.join(sizes)}.",
                            available_sizes=sizes)

    if not live:
        if candidates:
            return _clarify("I found matching items but none are confirmed in stock right now. "
                            "Would you like to try a different item or store?")
        return _clarify(f"I couldn't find '{query}'. Can you describe it another way, or tell me the "
                        "category, size or store?")

    def answer(r) -> str:
        d = dist.get(r["offer_id"])
        away = "" if d is None else (", under 0.1 miles away," if d < 0.1 else f", {d:g} miles away,")
        return (f"{r['store_name']}{away} has {_label(r)} for "
                f"{_money(r['price'], r['currency'])}. {r['stock']} in stock.")

    results = [{**_offer_view(r), "answer": answer(r),
                **({"distance_miles": dist[r["offer_id"]]} if r["offer_id"] in dist else {})} for r in live]
    return {"results": results, "needs_clarification": False, "clarifying_question": None}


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
            "grand_total": round(order["total"] + order["fee"], 2),
            "message": "Order confirmed (payment simulated)."}


def main() -> None:
    mcp.run()  # stdio


if __name__ == "__main__":
    main()
