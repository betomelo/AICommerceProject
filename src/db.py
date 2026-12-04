"""SQLite setup + helpers. DB path comes from AICOMMERCE_DB (tests override it)."""
import os
import sqlite3
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "commerce.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS offers (
    offer_id   TEXT PRIMARY KEY,
    store_id   TEXT NOT NULL,
    store_name TEXT NOT NULL,
    zip        TEXT,
    sku        TEXT NOT NULL,
    name       TEXT NOT NULL,
    size       TEXT NOT NULL DEFAULT '',
    price      REAL NOT NULL,
    currency   TEXT NOT NULL,
    stock      INTEGER NOT NULL,
    category   TEXT NOT NULL DEFAULT '',
    attributes TEXT NOT NULL DEFAULT '',   -- comma-separated tags, e.g. 'waterproof,vegan'
    color      TEXT NOT NULL DEFAULT '',
    gender     TEXT NOT NULL DEFAULT '',   -- men | women | kids | unisex | ''
    brand      TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL            -- UTC ISO-8601, e.g. 2026-12-01T14:30:00+00:00
);
CREATE INDEX IF NOT EXISTS idx_offers_store ON offers(store_id);

CREATE TABLE IF NOT EXISTS validation_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    store_id TEXT NOT NULL,
    total    INTEGER NOT NULL,
    clean    INTEGER NOT NULL,
    rejected INTEGER NOT NULL,
    run_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_id        TEXT PRIMARY KEY,
    offer_id        TEXT NOT NULL,
    qty             INTEGER NOT NULL,
    total           REAL NOT NULL,
    fee             REAL NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS merchants (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    store_id      TEXT NOT NULL UNIQUE,
    store_name    TEXT NOT NULL,
    zip           TEXT NOT NULL DEFAULT '',
    address       TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token       TEXT PRIMARY KEY,
    merchant_id INTEGER NOT NULL,
    csrf        TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS uploads (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    merchant_id INTEGER NOT NULL,
    filename    TEXT NOT NULL,
    content     TEXT NOT NULL,
    stamp_now   INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL,          -- pending | published | discarded
    total       INTEGER NOT NULL DEFAULT 0,
    clean       INTEGER NOT NULL DEFAULT 0,
    rejected    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
"""


OPTIONAL_COLUMNS = ["category", "attributes", "color", "gender", "brand"]


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after a database file was first created."""
    have = {r["name"] for r in conn.execute("PRAGMA table_info(offers)")}
    for col in OPTIONAL_COLUMNS:
        if col not in have:
            conn.execute(f"ALTER TABLE offers ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
    if "address" not in {r["name"] for r in conn.execute("PRAGMA table_info(merchants)")}:
        conn.execute("ALTER TABLE merchants ADD COLUMN address TEXT NOT NULL DEFAULT ''")


def connect() -> sqlite3.Connection:
    """New connection with schema ready. Autocommit mode; use explicit BEGIN for transactions."""
    path = os.environ.get("AICOMMERCE_DB", str(DEFAULT_DB))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn
