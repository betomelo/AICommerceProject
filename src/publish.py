"""Publish clean rows to the live offers table."""
import sqlite3


def offer_id_for(store_id: str, sku: str, size: str) -> str:
    """Stable id: same store+sku+size always maps to the same offer_id."""
    return f"{store_id}:{sku}:{size or '-'}"


def publish(conn: sqlite3.Connection, store_id: str, clean_rows: list[dict]) -> int:
    """Replace all of a store's offers with clean_rows, atomically."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DELETE FROM offers WHERE store_id = ?", (store_id,))
        conn.executemany(
            "INSERT INTO offers (offer_id, store_id, store_name, zip, sku, name, size, price,"
            " currency, stock, updated_at, category, attributes, color, gender, brand) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (offer_id_for(r["store_id"], r["sku"], r["size"]), r["store_id"], r["store_name"],
                 r["zip"], r["sku"], r["name"], r["size"], r["price"], r["currency"], r["stock"],
                 r["updated_at"], r.get("category", ""), r.get("attributes", ""), r.get("color", ""),
                 r.get("gender", ""), r.get("brand", ""))
                for r in clean_rows
            ],
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return len(clean_rows)
