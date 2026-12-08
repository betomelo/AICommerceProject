import csv
import sqlite3
from datetime import datetime, timezone

from src import db, reset, sample_data, server
from src.attrs import normalize_gender, size_key
from src.validate import COLUMNS, validate_rows
from tests.conftest import make_row


def hits(*a, **kw):
    return server.search_products(*a, **kw)["results"]


def shoes(upload, **extra):
    """Men's + women's running shoes in blue/black, size 9 only (so size never needs asking)."""
    upload([make_row(sku="W", gender="women", color="blue", brand="Nimbus", size="9", **extra),
            make_row(sku="M", gender="men", color="black", brand="Velo", size="9", **extra)])


# ---- gender: whole-word matching, never "men" inside "women" ----
def test_men_does_not_match_women(upload):
    shoes(upload)
    assert [h["sku"] for h in hits("men's running shoes")] == ["M"]  # not ["M", "W"]
    assert [h["sku"] for h in hits("men's shoes")] == ["M"]
    assert [h["sku"] for h in hits("women's shoes")] == ["W"]


def test_gender_synonyms(upload):
    shoes(upload)
    for q in ("male shoes", "mens shoes", "man shoes"):
        assert [h["sku"] for h in hits(q)] == ["M"], q
    for q in ("female shoes", "womens shoes", "woman shoes"):
        assert [h["sku"] for h in hits(q)] == ["W"], q
    assert [h["sku"] for h in hits("shoes", gender="Women")] == ["W"]


def test_unisex_and_ungendered_match_everyone(upload):
    upload([make_row(sku="U", gender="unisex"), make_row(sku="N", gender="")])
    assert {h["sku"] for h in hits("women's shoes")} == {"U", "N"}


def test_kids_only_match_kids(upload):
    upload([make_row(sku="K", gender="kids"), make_row(sku="M", gender="men")])
    assert [h["sku"] for h in hits("kids shoes")] == ["K"]
    assert [h["sku"] for h in hits("men shoes")] == ["M"]


def test_kids_search_prefers_kids_items_over_non_gendered(upload):
    upload([make_row(sku="K", name="Plush Toy", gender="kids", size=""),
            make_row(sku="C", name="Cat Toy", gender="", size="")])
    assert [r["sku"] for r in server.search_products("toy", gender="kids")["results"]] == ["K"]
    upload([make_row(sku="B", name="Water Bottle", gender="", size="")])
    assert [r["sku"] for r in server.search_products("water bottle", gender="kids")["results"]] == ["B"]


def test_adult_unisex_never_matches_kids_search(upload):
    upload([make_row(sku="U", gender="unisex"), make_row(sku="K", gender="kids")])
    assert [h["sku"] for h in hits("kids shoes")] == ["K"]


def test_gender_missing_in_stock_gives_alternative(upload):
    upload([make_row(gender="men")])
    res = server.search_products("women's shoes")
    assert res["needs_clarification"] and res["available_genders"] == ["men"]


# ---- color / brand ----
def test_color_in_query_and_as_filter(upload):
    shoes(upload)
    assert [h["sku"] for h in hits("blue shoes women")] == ["W"]
    assert [h["sku"] for h in hits("shoes", gender="men", color="BLACK")] == ["M"]


def test_unavailable_color_lists_alternatives(upload):
    shoes(upload)
    res = server.search_products("shoes", gender="women", color="red")
    assert res["needs_clarification"] and res["available_colors"] == ["blue"]


def test_brand_search_and_answer_label(upload):
    shoes(upload)
    h = hits("velo shoes")[0]
    assert h["sku"] == "M"
    assert "Velo Running Shoes (men's, black, size 9)" in h["answer"]


# ---- combined clarifying question ----
def test_combined_size_and_gender_question(upload):
    upload([make_row(sku="W", gender="women", size="8"), make_row(sku="M", gender="men", size="10")])
    res = server.search_products("running shoes")
    q = res["clarifying_question"]
    assert res["needs_clarification"] and "size" in q and "men or women" in q
    assert res["available_sizes"] == ["8", "10"] and res["available_genders"] == ["men", "women"]
    assert q.count("?") == 1  # one question, not two


def test_only_gender_missing_asks_only_gender(upload):
    shoes(upload)
    res = server.search_products("running shoes", size="9")
    assert res["clarifying_question"] == "Is it for men or women?"


def test_fully_specified_request_returns_results(upload):
    upload([make_row(sku="W", gender="women", color="blue", size="8"),
            make_row(sku="M", gender="men", color="blue", size="8")])
    res = server.search_products("blue running shoes", size="8", gender="women")
    assert [r["sku"] for r in res["results"]] == ["W"] and not res["needs_clarification"]


# ---- validation ----
def test_invalid_gender_rejected_and_values_normalized():
    out = validate_rows([make_row(gender="robot"), make_row(sku="B", gender="Women's", color="Blue")], "s1")
    assert "invalid gender" in out["rejected_rows"][0]["reason"]
    assert out["clean_rows"][0]["gender"] == "women" and out["clean_rows"][0]["color"] == "blue"


def test_helpers():
    assert normalize_gender("") == "" and normalize_gender("MALE") == "men" and normalize_gender("x") is None
    assert sorted(["10", "9", "8"], key=size_key) == ["8", "9", "10"]
    assert sorted(["L", "S", "XL", "M"], key=size_key) == ["S", "M", "L", "XL"]


# ---- old databases keep working ----
def test_existing_database_without_new_columns_is_migrated(tmp_path, monkeypatch):
    path = tmp_path / "old.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE offers (offer_id TEXT PRIMARY KEY, store_id TEXT NOT NULL, store_name TEXT NOT NULL,"
                 " zip TEXT, sku TEXT NOT NULL, name TEXT NOT NULL, size TEXT NOT NULL DEFAULT '',"
                 " price REAL NOT NULL, currency TEXT NOT NULL, stock INTEGER NOT NULL, updated_at TEXT NOT NULL)")
    conn.commit()
    conn.close()
    monkeypatch.setenv("AICOMMERCE_DB", str(path))
    cols = {r["name"] for r in db.connect().execute("PRAGMA table_info(offers)")}
    assert {"category", "attributes", "color", "gender", "brand"} <= cols


# ---- sample data + demo flow ----
def load_samples(tmp_path):
    for sid in sample_data.STORES:
        path = tmp_path / f"{sid}.csv"
        with path.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(COLUMNS)
            w.writerows(sample_data.build_rows(sid, datetime.now(timezone.utc)))
        yield sid, server.upload_catalog(sid, str(path))


def test_sample_data_is_rich_and_dirty(tmp_path):
    for sid, res in load_samples(tmp_path):
        assert res["items"] >= 28 and res["rejected"] >= 3, sid
    reasons = {r["reason"] for sid in ("store_b",) for r in
               validate_rows([dict(zip(COLUMNS, row)) for row in sample_data.build_rows(sid, datetime.now(timezone.utc))],
                             sid)["rejected_rows"]}
    assert any("invalid gender" in r for r in reasons)


def test_demo_queries(tmp_path):
    list(load_samples(tmp_path))
    res = server.search_products("blue running shoes", size="8", gender="women")
    stores = {r["store_name"] for r in res["results"]}
    assert len(res["results"]) >= 2 and "Boston Running Co" in stores
    assert all("women's, blue, size 8" in r["answer"] for r in res["results"])
    assert server.search_products("vegan dairy-free", zip="02118")["results"][0]["name"] == "Almond Milk"
    gf = {r["name"] for r in server.search_products("gluten-free", zip="02118")["results"]}
    assert {"Gluten-Free Bread", "Brown Rice"} <= gf
    kids = server.search_products("kids shoes")  # two kids sizes in stock -> asks size, never asks gender
    assert kids["available_sizes"] == ["2", "10", "11", "12", "13"] and "men or women" not in kids["clarifying_question"]


def test_reset_wipes_orders_and_can_reload(tmp_path, monkeypatch):
    monkeypatch.setattr(sample_data, "DATA", tmp_path)
    res = server.upload_catalog("s1", str(tmp_path / "missing.csv"))
    assert not res["ok"]
    conn = db.connect()
    conn.execute("INSERT INTO validation_log (store_id,total,clean,rejected,run_at) VALUES ('x',1,1,0,'t')")
    conn.close()
    reset.main(["--load"])
    c = db.connect()
    assert c.execute("SELECT COUNT(*) FROM validation_log").fetchone()[0] == len(sample_data.STORES)  # fresh log
    assert c.execute("SELECT COUNT(*) FROM offers").fetchone()[0] > 300
    assert c.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0


# ---- regressions from the live debug session (retail-availability-debug.md) ----
def test_empty_catalog_says_so_instead_of_blaming_the_query():
    res = server.search_products("running shoes")
    assert res["status"] == "catalog_empty" and not res["needs_clarification"]
    assert "upload_catalog" in res["message"] and "couldn't find" not in str(res)


def test_all_stale_catalog_says_so(upload):
    from tests.conftest import ts
    upload([make_row(updated_at=ts(minutes_ago=500))])
    res = server.search_products("shoes")
    assert res["status"] == "all_offers_stale" and "re-upload" in res["message"]


def test_status_field_on_normal_replies(upload):
    upload([make_row()])
    assert server.search_products("shoes")["status"] == "ok"
    assert server.search_products("sandals")["status"] == "needs_clarification"


def test_sneakers_and_shoes_are_synonyms(upload):
    upload([make_row(sku="A", name="Court Sneakers", size="9"), make_row(sku="B", name="Trail Shoes", size="9")])
    assert {h["sku"] for h in hits("sneakers")} == {"A", "B"}
    assert {h["sku"] for h in hits("shoes")} == {"A", "B"}


def test_girl_boy_toddler_words_mean_kids(upload):
    upload([make_row(sku="K", gender="kids"), make_row(sku="M", gender="men")])
    for q, kw in [("shoes", {"gender": "girls"}), ("girl shoes", {}), ("boys shoes", {}), ("toddler shoes", {})]:
        assert [h["sku"] for h in hits(q, **kw)] == ["K"], (q, kw)


def test_gender_filter_with_no_such_gender_never_prints_blank_message(upload):
    upload([make_row(sku="U", gender="unisex")])  # only adult unisex in stock, shopper wants kids
    res = server.search_products("shoes", gender="girls")
    assert res["needs_clarification"] and "for ." not in res["clarifying_question"]
    assert "kids'" in res["clarifying_question"]


def test_debug_session_scenario_size_12_girls_sneakers_boston(tmp_path):
    list(load_samples(tmp_path))
    res = server.search_products("sneakers", gender="girls", size="12", location="Boston, MA")
    assert not res["needs_clarification"] and len(res["results"]) >= 2
    assert all("kids'" in r["answer"] and "size 12" in r["answer"] for r in res["results"])
    assert res["results"][0]["store_name"] == "Boston Running Co"
