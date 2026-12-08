"""Rule-based CSV validation. Returns {clean_rows, rejected_rows}; each reject has a reason."""
import sqlite3
from datetime import datetime, timezone

import pandas as pd

from .attrs import normalize_gender
from .freshness import normalize_ts

REQUIRED = ["store_id", "store_name", "sku", "name", "price", "currency", "stock", "updated_at"]
COLUMNS = ["store_id", "store_name", "zip", "sku", "name", "size", "price", "currency", "stock", "updated_at",
           "category", "attributes", "color", "gender", "brand"]

# Common ISO 4217 codes (enough for a prototype).
CURRENCIES = {
    "USD", "EUR", "GBP", "CAD", "AUD", "NZD", "JPY", "CNY", "INR", "MXN", "BRL", "CHF",
    "SEK", "NOK", "DKK", "PLN", "CZK", "HUF", "ZAR", "KRW", "SGD", "HKD", "TRY", "ILS",
}


def read_csv(path) -> list[dict]:
    """Read everything as strings so we can judge bad values ourselves. `path` may be a file-like object."""
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    for col in COLUMNS:
        if col not in df.columns:
            df[col] = ""
    return df[COLUMNS].to_dict("records")


def _check(row: dict, store_id: str) -> str | None:
    """Return a rejection reason for this row, or None if valid (except duplicates)."""
    missing = [f for f in REQUIRED if not str(row.get(f, "")).strip()]
    if missing:
        return f"missing required field(s): {', '.join(missing)}"
    if row["store_id"].strip() != store_id:
        return f"store_id '{row['store_id']}' does not match upload store '{store_id}'"
    try:
        price = float(row["price"])
    except ValueError:
        return f"price '{row['price']}' is not a number"
    if not price > 0:  # also catches NaN
        return f"price must be > 0 (got {row['price']})"
    if row["currency"].strip().upper() not in CURRENCIES:
        return f"invalid currency '{row['currency']}'"
    stock = row["stock"].strip()
    if not stock.lstrip("-").isdigit():
        return f"stock '{row['stock']}' is not an integer"
    if int(stock) < 0:
        return f"stock must be >= 0 (got {stock})"
    if normalize_gender(row.get("gender", "")) is None:
        return f"invalid gender '{row['gender']}' (use men, women, kids or unisex)"
    try:
        normalize_ts(row["updated_at"])
    except ValueError:
        return f"updated_at '{row['updated_at']}' is not a valid timestamp"
    return None


def validate_rows(rows: list[dict], store_id: str) -> dict:
    clean, rejected, seen = [], [], set()
    for i, raw in enumerate(rows, start=2):  # row 1 is the header
        row = {k: str(v).strip() for k, v in raw.items()}
        reason = _check(row, store_id)
        if reason is None:
            key = (row["store_id"], row["sku"], row["size"])
            if key in seen:
                reason = f"duplicate (store_id, sku, size) = {key}"
            else:
                seen.add(key)
        if reason:
            rejected.append({"row": i, "sku": row.get("sku", ""), "reason": reason})
        else:
            row["currency"] = row["currency"].upper()
            row["price"] = float(row["price"])
            row["stock"] = int(row["stock"])
            row["updated_at"] = normalize_ts(row["updated_at"])
            row["gender"] = normalize_gender(row.get("gender", ""))
            row["color"] = row.get("color", "").lower()
            clean.append(row)
    return {"clean_rows": clean, "rejected_rows": rejected}


def log_validation(conn: sqlite3.Connection, store_id: str, total: int, clean: int, rejected: int) -> None:
    conn.execute(
        "INSERT INTO validation_log (store_id, total, clean, rejected, run_at) VALUES (?,?,?,?,?)",
        (store_id, total, clean, rejected, datetime.now(timezone.utc).isoformat(timespec="seconds")),
    )
