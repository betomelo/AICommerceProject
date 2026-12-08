import re

import pytest
from starlette.testclient import TestClient

from src import db, server
from src.web import create_app

GOOD = ("store_id,store_name,zip,sku,name,size,price,currency,stock,updated_at,category,attributes,color,gender,brand\n"
        "x,x,,SH1,Trail Running Shoes,9,99.50,USD,4,2020-01-01T00:00:00+00:00,footwear,running,blue,men,Acme\n"
        "x,x,,SH1,Trail Running Shoes,10,99.50,USD,2,,footwear,running,blue,men,Acme\n"
        "x,x,,BAD,Broken,9,-5,USD,1,,footwear,,,,\n")


@pytest.fixture
def client():
    return TestClient(create_app(), follow_redirects=False)


def signup(c, email="a@shop.com", name="Trail House"):
    return c.post("/signup", data={"email": email, "password": "password123", "store_name": name, "zip": "02115"})


def csrf(c):
    return re.search(r'name="csrf" value="([^"]+)"', c.get("/dashboard").text).group(1)


def upload(c, content=GOOD, stamp=True):
    data = {"csrf": csrf(c)}
    if stamp:
        data["stamp_now"] = "1"
    return c.post("/upload", data=data, files={"file": ("cat.csv", content, "text/csv")})


def test_requires_login(client):
    assert client.get("/dashboard").headers["location"] == "/login"
    assert client.post("/upload", files={"file": ("a.csv", "x")}).headers["location"] == "/login"


def test_signup_login_logout(client):
    r = signup(client)
    assert r.status_code == 303 and "Trail House" in client.get("/dashboard").text
    client.post("/logout", data={"csrf": csrf(client)})
    assert client.get("/dashboard").status_code == 303
    assert client.post("/login", data={"email": "a@shop.com", "password": "nope"}).status_code == 401
    assert client.post("/login", data={"email": "a@shop.com", "password": "password123"}).status_code == 303


def test_signup_validation_and_duplicate(client):
    assert client.post("/signup", data={"email": "bad", "password": "password123", "store_name": "S"}).status_code == 400
    assert client.post("/signup", data={"email": "a@b.co", "password": "short", "store_name": "S"}).status_code == 400
    signup(client)
    assert signup(TestClient(create_app()), name="Other").status_code == 400  # same email


def test_same_store_name_gets_unique_ids(client):
    signup(client)
    c2 = TestClient(create_app(), follow_redirects=False)
    signup(c2, email="b@shop.com")
    conn = db.connect()
    ids = [r[0] for r in conn.execute("SELECT store_id FROM merchants")]
    assert len(set(ids)) == 2


def test_upload_requires_review_then_publish_reaches_mcp(client):
    signup(client)
    r = upload(client)
    assert r.status_code == 303
    page = client.get(r.headers["location"]).text
    assert "Publish 2 items" in page and "price must be" in page
    assert db.connect().execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 0  # nothing live yet
    pub = client.post(r.headers["location"] + "/publish", data={"csrf": csrf(client)})
    assert pub.headers["location"] == "/dashboard?published=2"
    res = server.search_products("trail running shoes", size="9", gender="men")
    assert res["results"] and res["results"][0]["store_name"] == "Trail House"


def test_stamp_now_off_hides_stale_rows(client):
    signup(client)
    r = upload(client, stamp=False)
    assert "older than" in client.get(r.headers["location"]).text


def test_csv_cannot_publish_to_another_store(client):
    signup(client)
    evil = GOOD.replace("x,x,,SH1", "store_a,Boston Running Co,,SH1")
    r = upload(client, evil)
    client.post(r.headers["location"] + "/publish", data={"csrf": csrf(client)})
    stores = {r[0] for r in db.connect().execute("SELECT DISTINCT store_id FROM offers")}
    assert stores and all(s.startswith("store_trail_house") for s in stores)


def test_publish_replaces_previous_catalog(client):
    signup(client)
    for content in (GOOD, GOOD.splitlines()[0] + "\nx,x,,ONLY,Only Item,,5,USD,1,,,,,,\n"):
        r = upload(client, content)
        client.post(r.headers["location"] + "/publish", data={"csrf": csrf(client)})
    skus = [r[0] for r in db.connect().execute("SELECT sku FROM offers")]
    assert skus == ["ONLY"]


def test_csrf_enforced(client):
    signup(client)
    assert client.post("/upload", data={"csrf": "bad"}, files={"file": ("a.csv", GOOD)}).status_code == 403
    r = upload(client)
    assert client.post(r.headers["location"] + "/publish", data={"csrf": "bad"}).status_code == 403


def test_other_merchant_cannot_see_upload(client):
    signup(client)
    r = upload(client)
    c2 = TestClient(create_app(), follow_redirects=False)
    signup(c2, email="b@shop.com", name="Other")
    assert c2.get(r.headers["location"]).status_code == 404
    assert c2.post(r.headers["location"] + "/publish", data={"csrf": csrf(c2)}).status_code == 303
    assert db.connect().execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 0


def test_bad_files(client):
    signup(client)
    assert upload(client, "").status_code == 400
    r = client.post("/upload", data={"csrf": csrf(client)}, files={"file": ("a.csv", b"\xff\xfe\x00bad")})
    assert "UTF-8" in r.headers["location"]
    r = upload(client, GOOD.splitlines()[0] + "\n")
    assert r.status_code == 400


def test_html_escaped(client):
    signup(client, name="<script>alert(1)</script>")
    assert "<script>alert(1)" not in client.get("/dashboard").text


def test_template_download(client):
    r = client.get("/template.csv")
    assert r.text.startswith("store_id,store_name,zip,sku")


# ---- marketing site + onboarding API ----

def test_marketing_pages_served(client):
    for path, text in [("/", "Be the answer"), ("/about.html", "Your shelves"), ("/get-started.html", "Create your store"),
                       ("/styles.css", "--accent"), ("/js/hero.js", "render"), ("/favicon.svg", "svg")]:
        r = client.get(path)
        assert r.status_code == 200 and text in r.text, path
    assert client.get("/login").status_code == 200  # app routes still win over the static mount


def test_api_signup_session_schema_and_full_flow(client):
    body = {"store_name": "Corner Run Co.", "address": "1 Main St, Boston, MA 02116", "zip": "02116",
            "email": "o@corner.com", "password": "password123"}
    assert client.get("/api/session").status_code == 401
    r = client.post("/api/signup", json=body)
    assert r.status_code == 200 and r.json()["ok"]
    sess = client.get("/api/session").json()
    assert sess["ok"] and sess["csrf"]
    row = db.connect().execute("SELECT address, zip FROM merchants").fetchone()
    assert row["address"].startswith("1 Main St") and row["zip"] == "02116"
    schema = client.get("/api/schema").json()
    assert "price" in schema["columns"] and "USD" in schema["currencies"] and "men" in schema["genders"]
    # the same two calls the onboarding page makes
    r = client.post("/upload", data={"csrf": sess["csrf"], "stamp_now": "1"}, files={"file": ("c.csv", GOOD)})
    r = client.post(r.headers["location"] + "/publish", data={"csrf": sess["csrf"]})
    assert r.headers["location"] == "/dashboard?published=2"


def test_api_signup_errors(client):
    ok = {"store_name": "S", "email": "a@b.co", "password": "password123"}
    assert client.post("/api/signup", json={**ok, "email": "nope"}).json()["field"] == "email"
    assert client.post("/api/signup", json={**ok, "password": "x"}).json()["field"] == "password"
    assert client.post("/api/signup", json={**ok, "store_name": " "}).json()["field"] == "store_name"
    assert client.post("/api/signup", content="not json").status_code == 400
    assert client.post("/api/signup", json=ok).status_code == 200
    r = client.post("/api/signup", json=ok)
    assert r.status_code == 400 and r.json()["field"] == "email"
