"""FastMCP server. Run: python -m src.server (stdio)."""
import uuid
from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP

from . import db
from .freshness import cutoff, is_fresh
from .publish import publish
from .validate import log_validation, read_csv, validate_rows

FEE_RATE = 0.05

mcp = FastMCP("retail-availability")


@mcp.tool()
def upload_catalog(store_id: str, csv_path: str) -> dict:
    """Validate a store's CSV and publish the clean rows as live offers.

    Replaces the store's previous offers. Returns counts and rejected rows with reasons.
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
    return {
        "ok": True,
        "store_id": store_id,
        "total_rows": len(rows),
        "published": published,
        "rejected": len(result["rejected_rows"]),
        "published_but_stale": stale,  # published, but hidden from search until refreshed
        "rejected_rows": result["rejected_rows"],
    }


def _offer_view(r) -> dict:
    return {"offer_id": r["offer_id"], "store_id": r["store_id"], "store_name": r["store_name"],
            "zip": r["zip"], "sku": r["sku"], "name": r["name"], "size": r["size"],
            "price": r["price"], "currency": r["currency"], "stock": r["stock"]}


@mcp.tool()
def search_products(query: str, size: str | None = None, store: str | None = None,
                    zip: str | None = None) -> list[dict]:
    """Search live offers by product name keywords (e.g. query='running shoes', size='9').

    Only fresh, in-stock offers are returned. `store` matches store id or name; `zip` is exact.
    """
    sql = "SELECT * FROM offers WHERE stock > 0 AND updated_at >= ?"
    args: list = [cutoff()]
    if size:
        sql += " AND size = ?"
        args.append(size.strip())
    if zip:
        sql += " AND zip = ?"
        args.append(zip.strip())
    if store:
        sql += " AND (LOWER(store_id) = ? OR LOWER(store_name) LIKE ?)"
        args += [store.strip().lower(), f"%{store.strip().lower()}%"]
    terms = query.lower().split()
    rows = db.connect().execute(sql + " ORDER BY price", args).fetchall()
    return [_offer_view(r) for r in rows if all(t in r["name"].lower() for t in terms)]


@mcp.tool()
def get_stock(sku: str, store_id: str, size: str | None = None) -> list[dict]:
    """Current availability for a SKU at a store, including whether each offer is fresh or expired."""
    sql = "SELECT * FROM offers WHERE sku = ? AND store_id = ?"
    args = [sku, store_id]
    if size:
        sql += " AND size = ?"
        args.append(size.strip())
    rows = db.connect().execute(sql, args).fetchall()
    return [{**_offer_view(r), "in_stock": r["stock"] > 0, "updated_at": r["updated_at"],
             "freshness": "fresh" if is_fresh(r["updated_at"]) else "expired"} for r in rows]


def _order_view(o, duplicate: bool) -> dict:
    return {"ok": True, "order_id": o["order_id"], "offer_id": o["offer_id"], "qty": o["qty"],
            "total": o["total"], "fee": o["fee"], "status": o["status"],
            "duplicate": duplicate,
            "message": ("Duplicate request: returning the original order, nothing charged again."
                        if duplicate else "Order confirmed (payment mocked).")}


@mcp.tool()
def place_order(offer_id: str, qty: int, idempotency_key: str) -> dict:
    """Place an order. Reusing an idempotency_key returns the original order without re-charging."""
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
            return _order_view(existing, duplicate=True)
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
        order_id = "ord_" + uuid.uuid4().hex[:10]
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
    return _order_view(conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone(),
                       duplicate=False)


def main() -> None:
    mcp.run()  # stdio


if __name__ == "__main__":
    main()
