from src import db, orders, server
from tests.conftest import make_row, ts


def count(table):
    return db.connect().execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def stock_of(offer_id):
    return db.connect().execute("SELECT stock FROM offers WHERE offer_id=?", (offer_id,)).fetchone()[0]


def hits(*args, **kw):
    return server.search_products(*args, **kw)["results"]


# ---- upload / publish ----
def test_upload_reports_status_and_rejects(upload):
    res = upload([make_row(), make_row(sku="B", price="-1")])
    assert (res["status"], res["store"], res["items"]) == ("published", "Shop One", 1)
    assert res["rejected"] == 1 and res["rejected_rows"][0]["sku"] == "B"


def test_republish_replaces_store_offers(upload):
    upload([make_row(sku="A"), make_row(sku="B")])
    upload([make_row(sku="C")])
    assert count("offers") == 1


# ---- search ----
def test_size_filter(upload):
    upload([make_row(size="9"), make_row(size="10")])
    assert [h["size"] for h in hits("running shoes", size="9")] == ["9"]


def test_keyword_store_and_zip_filters(upload):
    upload([make_row()])
    assert hits("shoes", store="s1") and hits("shoes", zip="02115")
    assert not hits("shoes", zip="99999") and not hits("sandals")


def test_search_matches_category_and_attributes(upload):
    upload([make_row(category="footwear", attributes="waterproof,trail")])
    assert hits("waterproof") and hits("footwear")


def test_answer_states_store_price_and_stock(upload):
    upload([make_row(price="100", stock="5")])
    answer = hits("shoes")[0]["answer"]
    assert "Shop One" in answer and "$100.00" in answer and "5 in stock" in answer


def test_stale_offer_excluded_from_search_and_not_orderable(upload):
    upload([make_row(updated_at=ts(minutes_ago=180))])
    assert hits("shoes") == []
    res = server.create_checkout([{"offer_id": "s1:SH1:9", "qty": 1}])
    assert not res["ok"] and "confirmed" in res["error"]


def test_freshness_window_is_configurable(upload, monkeypatch):
    upload([make_row(updated_at=ts(minutes_ago=30))])
    assert hits("shoes")
    monkeypatch.setenv("FRESHNESS_MINUTES", "10")
    assert hits("shoes") == []


def test_out_of_stock_not_returned_and_not_orderable(upload):
    upload([make_row(stock="0")])
    assert hits("shoes") == []
    assert not server.create_checkout([{"offer_id": "s1:SH1:9", "qty": 1}])["ok"]


# ---- R-CLAR-01 ----
def test_no_match_asks_clarifying_question(upload):
    upload([make_row()])
    res = server.search_products("sandals")
    assert res["needs_clarification"] and res["results"] == [] and res["clarifying_question"]


def test_blank_query_asks_clarifying_question():
    assert server.search_products("  ")["needs_clarification"]


def test_missing_size_asks_which_size(upload):
    upload([make_row(size="9"), make_row(size="10")])
    res = server.search_products("running shoes")
    assert res["needs_clarification"] and res["available_sizes"] == ["9", "10"]


def test_unavailable_size_offers_alternatives(upload):
    upload([make_row(size="9")])
    res = server.search_products("shoes", size="12")
    assert res["needs_clarification"] and res["available_sizes"] == ["9"]


# ---- R-ACC-01: get_stock never claims stale stock ----
def test_get_stock_fresh_vs_expired(upload):
    upload([make_row(sku="F"), make_row(sku="S", updated_at=ts(minutes_ago=180))])
    fresh = server.get_stock("F", "s1", "9")[0]
    stale = server.get_stock("S", "s1", "9")[0]
    assert fresh["status"] == "in_stock" and fresh["in_stock"] is True
    assert stale["status"] == "unconfirmed" and stale["in_stock"] is False and stale["stock"] is None


def test_get_stock_out_of_stock(upload):
    upload([make_row(stock="0")])
    assert server.get_stock("SH1", "s1", "9")[0]["status"] == "out_of_stock"


# ---- Sync Stock ----
def test_update_stock_changes_count_and_revives_stale_offer(upload):
    upload([make_row(updated_at=ts(minutes_ago=180), stock="5")])
    assert hits("shoes") == []
    res = server.update_stock("s1", "SH1", 8, size="9")
    assert res["ok"] and res["offers_updated"] == 1
    assert hits("shoes")[0]["stock"] == 8


def test_update_stock_unknown_sku_and_negative(upload):
    upload([make_row()])
    assert not server.update_stock("s1", "NOPE", 3)["ok"]
    assert not server.update_stock("s1", "SH1", -1)["ok"]


# ---- checkout: chat builds a cart, the shopper orders on the website (orders.place_orders) ----
def cart(*items):
    return server.create_checkout([{"offer_id": o, "qty": q} for o, q in items])


def place(token):
    return orders.place_orders(db.connect(), token)


def test_qty_over_stock_rejected(upload):
    upload([make_row(stock="2")])
    res = cart(("s1:SH1:9", 3))
    assert not res["ok"] and "Only 2 left" in res["error"] and count("carts") == 0


def test_create_checkout_returns_link_and_orders_nothing(upload, monkeypatch):
    monkeypatch.setenv("ONSHELF_BASE_URL", "https://onshelf.test/")
    upload([make_row(price="100", stock="5")])
    res = cart(("s1:SH1:9", 2))
    assert res["ok"] and res["checkout_url"] == f"https://onshelf.test/checkout/{res['checkout_id']}"
    assert res["total"] == 200.0 and res["checkout_url"] in res["answer"]
    assert count("orders") == 0 and stock_of("s1:SH1:9") == 5
    assert server.get_checkout_status(res["checkout_id"])["status"] == "open"


def test_multi_store_cart_becomes_one_order_per_store(upload):
    upload([make_row(price="100", stock="5")])
    upload([make_row(store_id="s2", store_name="Shop Two", sku="HAT", name="Hat", size="", price="20")], "s2")
    res = cart(("s1:SH1:9", 2), ("s2:HAT:-", 1))
    assert res["ok"] and res["item_count"] == 3 and len(res["pickup_stores"]) == 2
    placed = place(res["checkout_id"])
    assert placed["ok"] and [o["order_id"] for o in placed["orders"]] == ["ORD-001", "ORD-002"]
    first = placed["orders"][0]
    assert (first["total"], first["fee"], first["store_id"]) == (200.0, 10.0, "s1")
    assert stock_of("s1:SH1:9") == 3 and count("order_items") == 2
    status = server.get_checkout_status(res["checkout_id"])
    assert status["status"] == "completed" and "ORD-001" in status["answer"] and "ORD-002" in status["answer"]


def test_add_to_checkout_merges_quantities(upload):
    upload([make_row(stock="5")])
    res = cart(("s1:SH1:9", 1))
    more = server.add_to_checkout(res["checkout_id"], [{"offer_id": "s1:SH1:9", "qty": 2}])
    assert more["ok"] and more["item_count"] == 3
    assert not server.add_to_checkout(res["checkout_id"], [{"offer_id": "s1:SH1:9", "qty": 9}])["ok"]


def test_placing_a_cart_twice_is_blocked_not_confirmed(upload):  # R-DUP-01
    upload([make_row(stock="5")])
    token = cart(("s1:SH1:9", 2))["checkout_id"]
    first, second = place(token), place(token)
    assert first["ok"] is True
    assert second["ok"] is False and second["duplicate"] is True
    assert [o["order_id"] for o in second["orders"]] == [o["order_id"] for o in first["orders"]]
    assert count("orders") == 1 and stock_of("s1:SH1:9") == 3  # decremented once
    assert not server.add_to_checkout(token, [{"offer_id": "s1:SH1:9", "qty": 1}])["ok"]  # closed


def test_stock_rechecked_when_ordering(upload):  # R-ACC-01 at order time
    upload([make_row(stock="2")])
    token = cart(("s1:SH1:9", 2))["checkout_id"]
    server.update_stock("s1", "SH1", 1, size="9")
    res = place(token)
    assert not res["ok"] and "Only 1 left" in res["error"] and count("orders") == 0


def test_expired_checkout_cannot_be_ordered(upload, monkeypatch):
    upload([make_row()])
    monkeypatch.setenv("CART_MINUTES", "0")
    token = cart(("s1:SH1:9", 1))["checkout_id"]
    assert not place(token)["ok"] and server.get_checkout_status(token)["status"] == "expired"


def test_no_shopper_identifiers_stored():  # R-PRIV-01
    conn = db.connect()
    cols = {t: {r["name"] for r in conn.execute(f"PRAGMA table_info({t})")}
            for t in ("orders", "order_items", "carts", "cart_items")}
    assert cols["orders"] == {"order_id", "cart_token", "store_id", "store_name", "total", "fee", "currency",
                              "idempotency_key", "status", "created_at", "picked_up_at"}
    assert cols["carts"] == {"token", "status", "created_at", "expires_at"}
    assert cols["cart_items"] == {"token", "offer_id", "qty", "added_at"}
    assert not any({"name", "email", "phone", "address"} & c for t, c in cols.items() if t != "order_items")


def test_old_orders_table_is_kept_as_legacy(tmp_path, monkeypatch):
    import sqlite3
    path = tmp_path / "old.sqlite3"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE orders (order_id TEXT PRIMARY KEY, offer_id TEXT, qty INTEGER)")
    old.execute("INSERT INTO orders VALUES ('ORD-001', 'x', 1)")
    old.commit()
    old.close()
    monkeypatch.setenv("AICOMMERCE_DB", str(path))
    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM orders_legacy").fetchone()[0] == 1
    assert "cart_token" in {r["name"] for r in conn.execute("PRAGMA table_info(orders)")}
