from src import db, server
from tests.conftest import make_row, ts


def count(table):
    return db.connect().execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def stock_of(offer_id):
    return db.connect().execute("SELECT stock FROM offers WHERE offer_id=?", (offer_id,)).fetchone()[0]


def test_upload_reports_rejects(upload):
    res = upload([make_row(), make_row(sku="B", price="-1")])
    assert res["published"] == 1 and res["rejected"] == 1 and res["rejected_rows"][0]["sku"] == "B"


def test_republish_replaces_store_offers(upload):
    upload([make_row(sku="A"), make_row(sku="B")])
    upload([make_row(sku="C")])
    assert count("offers") == 1


def test_size_filter(upload):
    upload([make_row(size="9"), make_row(size="10")])
    hits = server.search_products("running shoes", size="9")
    assert [h["size"] for h in hits] == ["9"]


def test_keyword_store_and_zip_filters(upload):
    upload([make_row()])
    assert server.search_products("shoes", store="s1")
    assert server.search_products("shoes", zip="02115")
    assert not server.search_products("shoes", zip="99999")
    assert not server.search_products("sandals")


def test_stale_offer_excluded_from_search_and_not_orderable(upload):
    upload([make_row(updated_at=ts(minutes_ago=180))])
    assert server.search_products("shoes") == []
    stock = server.get_stock("SH1", "s1", "9")
    assert stock[0]["freshness"] == "expired"
    res = server.place_order("s1:SH1:9", 1, "k")
    assert not res["ok"] and "expired" in res["error"]


def test_freshness_window_is_configurable(upload, monkeypatch):
    upload([make_row(updated_at=ts(minutes_ago=30))])
    assert server.search_products("shoes")
    monkeypatch.setenv("FRESHNESS_MINUTES", "10")
    assert server.search_products("shoes") == []


def test_out_of_stock_not_returned_and_not_orderable(upload):
    upload([make_row(stock="0")])
    assert server.search_products("shoes") == []
    assert server.get_stock("SH1", "s1", "9")[0]["in_stock"] is False
    assert not server.place_order("s1:SH1:9", 1, "k")["ok"]


def test_qty_over_stock_rejected(upload):
    upload([make_row(stock="2")])
    res = server.place_order("s1:SH1:9", 3, "k")
    assert not res["ok"] and stock_of("s1:SH1:9") == 2 and count("orders") == 0


def test_order_computes_total_and_fee(upload):
    upload([make_row(price="100", stock="5")])
    res = server.place_order("s1:SH1:9", 2, "k")
    assert res["ok"] and res["total"] == 200.0 and res["fee"] == 10.0
    assert stock_of("s1:SH1:9") == 3


def test_idempotent_order_same_key(upload):
    upload([make_row(stock="5")])
    first = server.place_order("s1:SH1:9", 2, "same-key")
    second = server.place_order("s1:SH1:9", 2, "same-key")
    assert first["order_id"] == second["order_id"] and second["duplicate"] is True
    assert count("orders") == 1
    assert stock_of("s1:SH1:9") == 3  # decremented once


def test_replay_returns_original_even_after_sellout(upload):
    upload([make_row(stock="1")])
    first = server.place_order("s1:SH1:9", 1, "k")
    again = server.place_order("s1:SH1:9", 1, "k")
    assert again["order_id"] == first["order_id"]
