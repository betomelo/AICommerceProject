"""Shopper carts and in-store pickup orders, shared by the MCP server and the web checkout.

Flow: the chat assistant calls create_checkout (server.py) -> a cart row with a random token -> the shopper
opens /checkout/<token> on the website, adjusts quantities and places the order -> one order per store
(each store is a separate pickup). Payment is taken at the counter, so no payment or shopper data exists.

Rules kept here so chat and web can't drift apart:
- R-ACC-01: a line can only be ordered if its offer is fresh and has enough stock (checked again at order time).
- R-DUP-01: placing a cart twice never creates a second order; it returns the original orders.
- R-PRIV-01: carts and orders hold no shopper identifiers. The token is the only key.
"""
import os
import secrets
import sqlite3
from datetime import timedelta

from .freshness import is_fresh, utcnow

FEE_RATE = 0.05
MAX_QTY = 99


def cart_minutes() -> int:
    return int(os.environ.get("CART_MINUTES", "120"))


def base_url() -> str:
    return os.environ.get("ONSHELF_BASE_URL", "http://127.0.0.1:8000").rstrip("/")


def checkout_url(token: str) -> str:
    return f"{base_url()}/checkout/{token}"


def _now() -> str:
    return utcnow().isoformat(timespec="seconds")


def money(amount: float, currency: str = "USD") -> str:
    return f"${amount:,.2f}" if currency == "USD" else f"{amount:,.2f} {currency}"


def store_address(conn: sqlite3.Connection, store_id: str, zip_code: str = "") -> str:
    m = conn.execute("SELECT address FROM merchants WHERE store_id = ?", (store_id,)).fetchone()
    if m and m["address"]:
        return m["address"]
    from .sample_data import STORE_ADDRESSES
    return STORE_ADDRESSES.get(store_id) or (f"Zip code {zip_code}" if zip_code else "")


def line_problem(offer, qty: int) -> str | None:
    """Why this line can't be ordered right now, in shopper language, or None if it can."""
    if offer is None:
        return "This item is no longer listed by the store."
    if not is_fresh(offer["updated_at"]):
        return "The store hasn't confirmed this stock recently, so it can't be ordered right now."
    if offer["stock"] <= 0:
        return "Sold out."
    if qty > offer["stock"]:
        return f"Only {offer['stock']} left. Lower the quantity to order."
    return None


def _parse_items(items) -> tuple[dict, list[dict]]:
    """[{offer_id, qty}] -> ({offer_id: qty} with duplicates merged, errors)."""
    merged, errors = {}, []
    for it in items or []:
        if not isinstance(it, dict) or not str(it.get("offer_id", "")).strip():
            errors.append({"offer_id": "", "error": "each item needs an offer_id"})
            continue
        oid = str(it["offer_id"]).strip()
        try:
            qty = int(it.get("qty", 1))
        except (TypeError, ValueError):
            errors.append({"offer_id": oid, "error": "qty must be a whole number"})
            continue
        if qty < 1:
            errors.append({"offer_id": oid, "error": "qty must be at least 1"})
            continue
        merged[oid] = merged.get(oid, 0) + qty
    if not merged and not errors:
        errors.append({"offer_id": "", "error": "add at least one item"})
    return merged, errors


def _check_offers(conn, wanted: dict) -> list[dict]:
    errors = []
    for oid, qty in wanted.items():
        offer = conn.execute("SELECT * FROM offers WHERE offer_id = ?", (oid,)).fetchone()
        problem = "offer not found" if offer is None else line_problem(offer, qty)
        if qty > MAX_QTY:
            problem = f"qty can be at most {MAX_QTY}"
        if problem:
            errors.append({"offer_id": oid, "error": problem})
    return errors


def _status(cart) -> str:
    if cart["status"] == "open" and cart["expires_at"] <= _now():
        return "expired"
    return cart["status"]


def create_cart(conn, items) -> tuple[str | None, list[dict]]:
    """All-or-nothing: returns (token, []) or (None, errors) when any item can't be ordered."""
    wanted, errors = _parse_items(items)
    errors += _check_offers(conn, wanted)
    if errors:
        return None, errors
    token, now = secrets.token_urlsafe(18), _now()
    exp = (utcnow() + timedelta(minutes=cart_minutes())).isoformat(timespec="seconds")
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("INSERT INTO carts (token, status, created_at, expires_at) VALUES (?, 'open', ?, ?)", (token, now, exp))
    conn.executemany("INSERT INTO cart_items (token, offer_id, qty, added_at) VALUES (?,?,?,?)",
                     [(token, oid, qty, now) for oid, qty in wanted.items()])
    conn.execute("COMMIT")
    return token, []


def add_items(conn, token: str, items) -> list[dict]:
    """Add to an open cart (quantities add up). All-or-nothing; returns errors."""
    cart = conn.execute("SELECT * FROM carts WHERE token = ?", (token,)).fetchone()
    if not cart:
        return [{"offer_id": "", "error": "checkout not found"}]
    if _status(cart) != "open":
        return [{"offer_id": "", "error": f"checkout is {_status(cart)}; start a new one"}]
    wanted, errors = _parse_items(items)
    have = {r["offer_id"]: r["qty"] for r in conn.execute("SELECT * FROM cart_items WHERE token = ?", (token,))}
    total = {oid: have.get(oid, 0) + qty for oid, qty in wanted.items()}
    errors += _check_offers(conn, total)
    if errors:
        return errors
    now = _now()
    conn.execute("BEGIN IMMEDIATE")
    for oid, qty in total.items():
        conn.execute("INSERT INTO cart_items (token, offer_id, qty, added_at) VALUES (?,?,?,?) "
                     "ON CONFLICT (token, offer_id) DO UPDATE SET qty = excluded.qty", (token, oid, qty, now))
    conn.execute("COMMIT")
    return []


def set_qty(conn, token: str, offer_id: str, qty: int) -> str | None:
    """Shopper edits on the checkout page. qty 0 removes the line. Returns an error or None."""
    cart = conn.execute("SELECT * FROM carts WHERE token = ?", (token,)).fetchone()
    if not cart or _status(cart) != "open":
        return "This cart can no longer be changed."
    if not 0 <= qty <= MAX_QTY:
        return f"Choose a quantity from 0 to {MAX_QTY}."
    if qty == 0:
        conn.execute("DELETE FROM cart_items WHERE token = ? AND offer_id = ?", (token, offer_id))
    else:
        conn.execute("UPDATE cart_items SET qty = ? WHERE token = ? AND offer_id = ?", (qty, token, offer_id))
    return None


def _orders_for(conn, token: str) -> list[dict]:
    out = []
    for o in conn.execute("SELECT * FROM orders WHERE cart_token = ? ORDER BY order_id", (token,)):
        items = [dict(i) for i in conn.execute("SELECT * FROM order_items WHERE order_id = ? ORDER BY rowid",
                                               (o["order_id"],))]
        zip_row = conn.execute("SELECT zip FROM offers WHERE store_id = ? LIMIT 1", (o["store_id"],)).fetchone()
        out.append({**dict(o), "items": items,
                    "address": store_address(conn, o["store_id"], zip_row["zip"] if zip_row else "")})
    return out


def get_cart(conn, token: str) -> dict | None:
    """Everything the checkout page and get_checkout_status need, grouped by store."""
    cart = conn.execute("SELECT * FROM carts WHERE token = ?", (token,)).fetchone()
    if not cart:
        return None
    status = _status(cart)
    rows = conn.execute(
        "SELECT ci.offer_id AS cart_offer_id, ci.qty, o.* FROM cart_items ci "
        "LEFT JOIN offers o ON o.offer_id = ci.offer_id WHERE ci.token = ? ORDER BY ci.added_at, ci.rowid",
        (token,)).fetchall()
    stores: dict[str, dict] = {}
    for r in rows:
        offer = r if r["store_id"] is not None else None
        sid = r["store_id"] or r["cart_offer_id"].split(":")[0]
        st = stores.setdefault(sid, {"store_id": sid, "store_name": r["store_name"] or sid, "lines": [],
                                     "subtotal": 0.0, "currency": r["currency"] or "USD",
                                     "address": store_address(conn, sid, r["zip"] or "")})
        line = {"offer_id": r["cart_offer_id"], "qty": r["qty"], "problem": line_problem(offer, r["qty"]),
                "name": r["name"] or r["cart_offer_id"], "brand": r["brand"] or "", "size": r["size"] or "",
                "color": r["color"] or "", "gender": r["gender"] or "", "price": r["price"] or 0.0,
                "stock": r["stock"] if offer is not None and is_fresh(r["updated_at"]) else None,
                "currency": r["currency"] or "USD"}
        line["line_total"] = round(line["price"] * line["qty"], 2)
        st["lines"].append(line)
        if not line["problem"]:
            st["subtotal"] = round(st["subtotal"] + line["line_total"], 2)
    groups = list(stores.values())
    lines = [ln for g in groups for ln in g["lines"]]
    return {"token": token, "status": status, "expires_at": cart["expires_at"], "stores": groups,
            "item_count": sum(ln["qty"] for ln in lines),
            "total": round(sum(g["subtotal"] for g in groups), 2),
            "currency": groups[0]["currency"] if groups else "USD",
            "can_order": status == "open" and bool(lines) and not any(ln["problem"] for ln in lines),
            "orders": _orders_for(conn, token) if status == "completed" else []}


def _next_order_number(conn) -> int:
    row = conn.execute("SELECT MAX(CAST(SUBSTR(order_id, 5) AS INTEGER)) FROM orders "
                       "WHERE order_id LIKE 'ORD-%'").fetchone()
    return (row[0] or 0) + 1


def place_orders(conn, token: str) -> dict:
    """Turn an open cart into one pickup order per store, atomically.

    Returns {ok, duplicate, orders, error}. A completed cart returns its original orders with duplicate=True
    and changes nothing (R-DUP-01). Any line that can't be ordered stops the whole cart (nothing is placed).
    """
    conn.execute("BEGIN IMMEDIATE")  # one write transaction: re-check, decrement, insert
    try:
        cart = conn.execute("SELECT * FROM carts WHERE token = ?", (token,)).fetchone()
        if not cart:
            conn.execute("ROLLBACK")
            return {"ok": False, "duplicate": False, "orders": [], "error": "Checkout not found."}
        if cart["status"] == "completed":
            conn.execute("ROLLBACK")
            return {"ok": False, "duplicate": True, "orders": _orders_for(conn, token),
                    "error": "This cart was already ordered. No second order was placed."}
        if _status(cart) == "expired":
            conn.execute("ROLLBACK")
            return {"ok": False, "duplicate": False, "orders": [],
                    "error": "This checkout link has expired. Ask the assistant for a new one."}
        rows = conn.execute("SELECT ci.offer_id AS cart_offer_id, ci.qty, o.* FROM cart_items ci "
                            "LEFT JOIN offers o ON o.offer_id = ci.offer_id WHERE ci.token = ? "
                            "ORDER BY ci.added_at, ci.rowid", (token,)).fetchall()
        if not rows:
            conn.execute("ROLLBACK")
            return {"ok": False, "duplicate": False, "orders": [], "error": "Your cart is empty."}
        for r in rows:
            problem = line_problem(r if r["store_id"] is not None else None, r["qty"])
            if problem:
                conn.execute("ROLLBACK")
                return {"ok": False, "duplicate": False, "orders": [],
                        "error": f"{r['name'] or r['cart_offer_id']}: {problem}"}
        by_store: dict[str, list] = {}
        for r in rows:
            by_store.setdefault(r["store_id"], []).append(r)
        n, now = _next_order_number(conn), _now()
        for sid, lines in by_store.items():
            order_id = f"ORD-{n:03d}"
            n += 1
            total = round(sum(r["price"] * r["qty"] for r in lines), 2)
            conn.execute(
                "INSERT INTO orders (order_id, cart_token, store_id, store_name, total, fee, currency,"
                " idempotency_key, status, created_at) VALUES (?,?,?,?,?,?,?,?, 'confirmed', ?)",
                (order_id, token, sid, lines[0]["store_name"], total, round(total * FEE_RATE, 2),
                 lines[0]["currency"], f"{token}:{sid}", now))
            for r in lines:
                conn.execute("INSERT INTO order_items (order_id, offer_id, sku, name, size, color, price, qty,"
                             " line_total) VALUES (?,?,?,?,?,?,?,?,?)",
                             (order_id, r["offer_id"], r["sku"], r["name"], r["size"], r["color"], r["price"],
                              r["qty"], round(r["price"] * r["qty"], 2)))
                conn.execute("UPDATE offers SET stock = stock - ? WHERE offer_id = ?", (r["qty"], r["offer_id"]))
        conn.execute("UPDATE carts SET status = 'completed' WHERE token = ?", (token,))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return {"ok": True, "duplicate": False, "orders": _orders_for(conn, token), "error": None}


def mark_picked_up(conn, store_id: str, order_id: str) -> bool:
    cur = conn.execute("UPDATE orders SET status = 'picked_up', picked_up_at = ? "
                       "WHERE order_id = ? AND store_id = ? AND status = 'confirmed'", (_now(), order_id, store_id))
    return cur.rowcount == 1


def store_orders(conn, store_id: str, limit: int = 50) -> list[dict]:
    out = []
    for o in conn.execute("SELECT * FROM orders WHERE store_id = ? ORDER BY created_at DESC, order_id DESC LIMIT ?",
                          (store_id, limit)):
        items = [dict(i) for i in conn.execute("SELECT * FROM order_items WHERE order_id = ? ORDER BY rowid",
                                               (o["order_id"],))]
        out.append({**dict(o), "items": items})
    return out
