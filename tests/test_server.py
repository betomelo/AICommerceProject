from src import db, server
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
    res = server.place_order("s1:SH1:9", 1, "k")
    assert not res["ok"] and "expired" in res["error"]


def test_freshness_window_is_configurable(upload, monkeypatch):
    upload([make_row(updated_at=ts(minutes_ago=30))])
    assert hits("shoes")
    monkeypatch.setenv("FRESHNESS_MINUTES", "10")
    assert hits("shoes") == []


def test_out_of_stock_not_returned_and_not_orderable(upload):
    upload([make_row(stock="0")])
    assert hits("shoes") == []
    assert not server.place_order("s1:SH1:9", 1, "k")["ok"]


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
    assert res["needs_clarification"] and res["available_sizes"] == ["10", "9"]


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


# ---- checkout ----
def test_qty_over_stock_rejected(upload):
    upload([make_row(stock="2")])
    res = server.place_order("s1:SH1:9", 3, "k")
    assert not res["ok"] and stock_of("s1:SH1:9") == 2 and count("orders") == 0


def test_order_computes_total_fee_and_readable_id(upload):
    upload([make_row(price="100", stock="5")])
    res = server.place_order("s1:SH1:9", 2, "k")
    assert res["ok"] and res["total"] == 200.0 and res["fee"] == 10.0 and res["order_id"] == "ORD-001"
    assert stock_of("s1:SH1:9") == 3
    assert server.place_order("s1:SH1:9", 1, "k2")["order_id"] == "ORD-002"


def test_duplicate_key_is_blocked_not_confirmed(upload):
    upload([make_row(stock="5")])
    first = server.place_order("s1:SH1:9", 2, "same-key")
    second = server.place_order("s1:SH1:9", 2, "same-key")
    assert first["ok"] is True
    assert second["ok"] is False and second["duplicate"] is True  # R-DUP-01: never confirm a duplicate
    assert second["order_id"] == first["order_id"] == second["original_order"]["order_id"]
    assert count("orders") == 1 and stock_of("s1:SH1:9") == 3  # decremented once


def test_duplicate_replay_after_sellout_still_blocked_with_original(upload):
    upload([make_row(stock="1")])
    first = server.place_order("s1:SH1:9", 1, "k")
    again = server.place_order("s1:SH1:9", 1, "k")
    assert again["duplicate"] and again["order_id"] == first["order_id"]


def test_no_shopper_identifiers_stored():  # R-PRIV-01
    cols = {r["name"] for r in db.connect().execute("PRAGMA table_info(orders)")}
    assert cols == {"order_id", "offer_id", "qty", "total", "fee", "idempotency_key", "status", "created_at"}


# ---- sample data / grocery store ----
def test_sample_stores_validate_and_grocery_query_works(tmp_path):
    import csv
    from datetime import datetime, timezone
    from src import sample_data
    from src.validate import COLUMNS

    for sid in sample_data.STORES:
        path = tmp_path / f"{sid}.csv"
        with path.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(COLUMNS)
            w.writerows(sample_data.build_rows(sid, datetime.now(timezone.utc)))
        res = server.upload_catalog(sid, str(path))
        assert res["rejected"] >= 3 and res["items"] >= 14
    res = server.search_products("non GMO fruits", zip="02118")
    names = {r["name"] for r in res["results"]}
    assert "Organic Apples" in names and "Navel Oranges" in names
    assert "Organic Strawberries" not in names  # out of stock
    apples = next(r for r in res["results"] if r["name"] == "Organic Apples")
    assert apples["answer"] == "Green Grocer has Organic Apples for $4.99. 12 in stock."
    assert server.search_products("non-gmo fruit")["results"]  # hyphen/plural tolerant


# ---- simulated geolocation ----
def _stores(upload):
    upload([make_row(store_id="near", store_name="Near Shop", zip="02118", price="50")], "near")
    upload([make_row(store_id="far", store_name="Far Shop", zip="02139", price="10")], "far")


def test_location_sorts_nearest_first_and_adds_distance(upload):
    _stores(upload)
    res = hits("shoes", location="Boston, MA 02116")  # Back Bay: South End is closer than Cambridge
    assert [r["store_id"] for r in res] == ["near", "far"]
    assert res[0]["distance_miles"] < res[1]["distance_miles"]
    assert "miles away" in res[0]["answer"] and "Near Shop" in res[0]["answer"]


def test_without_location_sorted_by_price_no_distance(upload):
    _stores(upload)
    res = hits("shoes")
    assert [r["store_id"] for r in res] == ["far", "near"] and "distance_miles" not in res[0]


def test_radius_limits_results_and_suggests_widening(upload):
    _stores(upload)
    assert [r["store_id"] for r in hits("shoes", location="02116", radius_miles=1.5)] == ["near"]
    res = server.search_products("shoes", location="02134", radius_miles=0.5)  # Allston
    assert res["needs_clarification"] and "closest match" in res["clarifying_question"]


def test_unknown_location_asks_clarifying_question(upload):
    _stores(upload)
    assert server.search_products("shoes", location="Atlantis")["needs_clarification"]


def test_geo_helpers():
    from src.geo import miles_between, resolve_location
    assert resolve_location("Boston, MA") and resolve_location("CAMBRIDGE") and resolve_location("02118")
    assert resolve_location("Nowhere") is None and resolve_location("99999") is None
    assert miles_between((42.0, -71.0), (42.0, -71.0)) == 0
    assert 2.0 < miles_between(resolve_location("02118"), resolve_location("02139")) < 2.5  # ~2.2 mi
