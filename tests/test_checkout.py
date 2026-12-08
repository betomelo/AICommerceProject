"""Web checkout (/checkout/<token>) and the merchant dashboard's orders section."""
import csv
import re

import pytest
from starlette.testclient import TestClient

from src import db, server
from src.validate import COLUMNS
from src.web import create_app
from tests.conftest import make_row


@pytest.fixture
def client():
    return TestClient(create_app(), follow_redirects=False)


def cart(*items):
    return server.create_checkout([{"offer_id": o, "qty": q} for o, q in items])["checkout_id"]


def test_checkout_page_lists_items_by_store(upload, client):
    upload([make_row(price="100", stock="5", color="blue")])
    token = cart(("s1:SH1:9", 2))
    page = client.get(f"/checkout/{token}").text
    assert "Pick up at Shop One" in page and "$200.00" in page and "Place pickup order" in page
    assert "5</span> in stock" in page and 'name="robots" content="noindex"' in page


def test_shopper_can_change_quantity_and_remove(upload, client):
    upload([make_row(stock="5")])
    token = cart(("s1:SH1:9", 1))
    r = client.post(f"/checkout/{token}/items", data={"offer_id": "s1:SH1:9", "qty": "3"})
    assert r.status_code == 303 and server.get_checkout_status(token)["item_count"] == 3
    client.post(f"/checkout/{token}/items", data={"offer_id": "s1:SH1:9", "qty": "0"})
    assert "Your cart is empty" in client.get(f"/checkout/{token}").text


def test_place_order_shows_pickup_pass_and_blocks_resubmit(upload, client):
    upload([make_row(price="50", stock="5")])
    token = cart(("s1:SH1:9", 2))
    r = client.post(f"/checkout/{token}/order")
    assert r.headers["location"] == f"/checkout/{token}?placed=1"
    page = client.get(r.headers["location"]).text
    assert "Order placed" in page and "ORD-001" in page and "Pay at pickup" in page
    again = client.post(f"/checkout/{token}/order")
    assert again.headers["location"].endswith("?dup=1")
    assert "no second order" in client.get(again.headers["location"]).text
    assert db.connect().execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1
    assert "You already placed this order" in client.get(f"/checkout/{token}").text


def test_item_that_sold_out_blocks_order_with_reason(upload, client):
    upload([make_row(stock="2")])
    token = cart(("s1:SH1:9", 2))
    server.update_stock("s1", "SH1", 0, size="9")
    page = client.get(f"/checkout/{token}").text
    assert "Sold out." in page and "can&#x27;t be ordered right now" in page and " disabled>Place pickup order" in page
    r = client.post(f"/checkout/{token}/order")
    assert "error=" in r.headers["location"]
    assert db.connect().execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0


def test_unknown_and_malformed_tokens_404(client):
    assert client.get("/checkout/nope-not-a-real-token").status_code == 404
    assert client.get("/checkout/bad!").status_code == 404


def test_expired_link(upload, client, monkeypatch):
    upload([make_row()])
    monkeypatch.setenv("CART_MINUTES", "0")
    token = cart(("s1:SH1:9", 1))
    r = client.get(f"/checkout/{token}")
    assert r.status_code == 410 and "expired" in r.text


def _merchant_with_catalog(client, tmp_path) -> str:
    """Sign up 'Trail House' on the web portal and publish one item for it; returns its store_id."""
    client.post("/signup", data={"email": "a@shop.com", "password": "password123", "store_name": "Trail House",
                                 "zip": "02116"})
    sid = db.connect().execute("SELECT store_id FROM merchants").fetchone()[0]
    f = tmp_path / "c.csv"
    with f.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerow(make_row(store_id=sid, store_name="Trail House", stock="4"))
    server.upload_catalog(sid, str(f))
    return sid


def test_dashboard_shows_orders_and_marks_picked_up(client, tmp_path):
    sid = _merchant_with_catalog(client, tmp_path)
    token = cart((f"{sid}:SH1:9", 1))
    client.post(f"/checkout/{token}/order")
    page = client.get("/dashboard").text
    assert "ORD-001" in page and "Waiting for pickup" in page and "1</b> order waiting for pickup" in page
    csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    assert client.post("/orders/ORD-001/picked-up", data={"csrf": "bad"}).status_code == 403
    r = client.post("/orders/ORD-001/picked-up", data={"csrf": csrf})
    assert r.headers["location"] == "/dashboard?picked_up=ORD-001"
    assert "Picked up" in client.get("/dashboard").text


def test_merchant_cannot_mark_another_stores_order(upload, client):
    upload([make_row(stock="3")])
    token = cart(("s1:SH1:9", 1))
    client.post(f"/checkout/{token}/order")
    client.post("/signup", data={"email": "b@shop.com", "password": "password123", "store_name": "Other"})
    csrf = re.search(r'name="csrf" value="([^"]+)"', client.get("/dashboard").text).group(1)
    r = client.post("/orders/ORD-001/picked-up", data={"csrf": csrf})
    assert "error=" in r.headers["location"]
    assert db.connect().execute("SELECT status FROM orders").fetchone()[0] == "confirmed"
