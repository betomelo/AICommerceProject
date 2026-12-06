"""Merchant portal, shopper checkout and marketing site. Run: python -m src.web  (http://127.0.0.1:8000)

Shoppers arrive at /checkout/<token> from the chat assistant's link (create_checkout in server.py) and place
in-store pickup orders; orders show up on the merchant dashboard.

Merchants sign up / log in, upload a CSV, review the validation report, then publish. Publishing uses the
same validate + publish code as the MCP `upload_catalog` tool, so the chat assistant sees the data at once.
A merchant can only publish to their own store: store_id / store_name in the CSV are overridden.
"""
import csv
import hashlib
import hmac
import io
import os
import re
import secrets
from pathlib import Path
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import quote

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import db, orders
from .orders import money
from .freshness import freshness_minutes, is_fresh, utcnow
from .publish import publish
from .sample_data import HEADER
from .attrs import GENDER_ALIASES, GENDER_LABEL
from .validate import COLUMNS, CURRENCIES, REQUIRED, log_validation, read_csv, validate_rows

MAX_UPLOAD_BYTES = 2 * 1024 * 1024
SESSION_HOURS = 8
COOKIE = "merchant_session"
SITE_DIR = Path(__file__).resolve().parent.parent / "site"

# ---------------------------------------------------------------- auth helpers


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${h.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        salt, h = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
        return hmac.compare_digest(got, bytes.fromhex(h))
    except ValueError:
        return False


def _now() -> str:
    return utcnow().isoformat(timespec="seconds")


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "store"


def unique_store_id(conn, name: str) -> str:
    base = "store_" + slugify(name)
    taken = {r[0] for r in conn.execute("SELECT store_id FROM merchants UNION SELECT store_id FROM offers")}
    sid, n = base, 2
    while sid in taken:
        sid, n = f"{base}_{n}", n + 1
    return sid


def current(request: Request, conn):
    """Return (merchant_row, session_row) or (None, None)."""
    token = request.cookies.get(COOKIE)
    if not token:
        return None, None
    s = conn.execute("SELECT * FROM sessions WHERE token = ? AND expires_at > ?", (token, _now())).fetchone()
    if not s:
        return None, None
    return conn.execute("SELECT * FROM merchants WHERE id = ?", (s["merchant_id"],)).fetchone(), s


def _new_session(conn, merchant_id: int) -> tuple[str, str]:
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(16)
    exp = (utcnow() + timedelta(hours=SESSION_HOURS)).isoformat(timespec="seconds")
    conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (_now(),))
    conn.execute("INSERT INTO sessions VALUES (?,?,?,?)", (token, merchant_id, csrf, exp))
    return token, csrf


def start_session(conn, merchant_id: int) -> Response:
    token, _ = _new_session(conn, merchant_id)
    resp = RedirectResponse("/dashboard", status_code=303)
    resp.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=SESSION_HOURS * 3600)
    return resp


# ---------------------------------------------------------------- html
# Every page uses the marketing site's stylesheet (site/styles.css), header and footer, so the merchant
# dashboard and the shopper checkout look like one product with the onboarding flow.

PUBLIC_NAV = ('<a href="/about.html">About</a><a href="/login">Log in</a>'
              '<a class="btn btn-sm" href="/get-started.html">Get started</a>')
FOOTER = ('<footer class="footer"><div class="footer-inner"><div class="footer-brand">'
          '<a class="wordmark" href="/" aria-label="Onshelf home">Onshelf</a><span>Local stock, findable by AI.</span></div>'
          '{links}</div></footer>')
FOOTER_LINKS = '<div class="footer-links"><a href="/about.html">About</a><a href="/get-started.html">Get started</a></div>'


def page(title: str, body: str, merchant=None, csrf: str = "", status: int = 200, *, nav: str | None = None,
         main_class: str = "app", shopper: bool = False, script: str = "") -> HTMLResponse:
    if nav is None:
        nav = PUBLIC_NAV
        if merchant:
            nav = (f'<span class="nav-store">{escape(merchant["store_name"])}</span>'
                   f'<form class="inline" method="post" action="/logout">{csrf_field(csrf)}'
                   f'<button class="link-btn" type="submit">Log out</button></form>')
    head_extra = '<meta name="robots" content="noindex">' if shopper else ""
    scripts = f'<script src="{script}" defer></script>' if script else ""
    html = (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{escape(title)} · Onshelf</title><meta name="theme-color" content="#000000">{head_extra}'
            f'<link rel="icon" href="/favicon.svg" type="image/svg+xml"><link rel="stylesheet" href="/styles.css">'
            f'{scripts}</head><body><a class="skip" href="#main">Skip to content</a>'
            f'<header class="nav"><div class="nav-inner"><a class="wordmark" href="/" aria-label="Onshelf home">Onshelf</a>'
            f'<nav class="nav-links" aria-label="Main">{nav}</nav></div></header>'
            f'<main id="main" class="{main_class}">{body}</main>'
            + FOOTER.format(links="" if shopper else FOOTER_LINKS) + '</body></html>')
    return HTMLResponse(html, status_code=status)


def msg(kind: str, text: str) -> str:
    return f'<div class="notice {kind}" role="alert">{escape(text)}</div>' if text else ""


def csrf_field(csrf: str) -> str:
    return f'<input type="hidden" name="csrf" value="{escape(csrf)}">'


def _field(name: str, label: str, type_: str = "text", value: str = "", hint: str = "", **attrs) -> str:
    extra = "".join(f' {k.rstrip("_").replace("_", "-")}="{escape(str(v))}"' if v is not True
                    else f' {k.rstrip("_").replace("_", "-")}' for k, v in attrs.items())
    hint_html = f'<p class="hint" id="h-{name}">{escape(hint)}</p>' if hint else ""
    described = f' aria-describedby="h-{name}"' if hint else ""
    return (f'<div class="field"><label for="{name}">{label}</label>'
            f'<input id="{name}" name="{name}" type="{type_}" value="{escape(value)}"{described}{extra}>{hint_html}</div>')


def auth_page(mode: str, error: str = "", email: str = "", store_name: str = "", zip_: str = "", status=200):
    login = mode == "login"
    fields = "" if login else (
        _field("store_name", "Store name", value=store_name, required=True, maxlength=80, autocomplete="organization")
        + _field("zip", "Store zip code", value=zip_, inputmode="numeric", maxlength=10, autocomplete="postal-code",
                 hint="It's how nearby shoppers find you."))
    fields += _field("email", "Email", "email", email, required=True, autocomplete="email")
    fields += (_field("password", "Password", "password", required=True, autocomplete="current-password") if login
               else _field("password", "Password", "password", required=True, minlength=8,
                           autocomplete="new-password", hint="At least 8 characters."))
    other = ('New to Onshelf? <a href="/get-started.html">Get started</a>' if login
             else 'Already have an account? <a href="/login">Log in</a>')
    title = "Log in to your store" if login else "Create your store"
    sub = ("See your orders and keep your inventory current." if login
           else "One account per store. It takes a minute.")
    body = (f'<h1 class="page-title">{title}</h1><p class="page-sub">{sub}</p>'
            f'<form method="post" action="/{mode}">{fields}'
            + (f'<p class="form-error" role="alert">{escape(error)}</p>' if error else "")
            + f'<div class="form-actions"><button class="btn" type="submit">{"Log in" if login else "Create store"}</button>'
            f'<span class="secondary" style="font-size:15px">{other}</span></div></form>')
    return page("Log in" if login else "Create your store", body, status=status, main_class="app narrow")


# ---------------------------------------------------------------- handlers


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


async def _form(request: Request) -> dict:
    return {k: str(v) if not hasattr(v, "read") else v for k, v in (await request.form()).items()}


def _csrf_ok(session, form) -> bool:
    return hmac.compare_digest(str(form.get("csrf", "")), session["csrf"])


async def login(request: Request):
    if request.method == "GET":
        return auth_page("login")
    f = await _form(request)
    conn = db.connect()
    email = f.get("email", "").strip().lower()
    m = conn.execute("SELECT * FROM merchants WHERE email = ?", (email,)).fetchone()
    # Always hash-check so timing doesn't reveal whether the email exists.
    ok = check_password(f.get("password", ""), m["password_hash"] if m else hash_password("x"))
    if not (m and ok):
        return auth_page("login", "Incorrect email or password.", email, status=401)
    return start_session(conn, m["id"])


def create_merchant(conn, email: str, name: str, zip_: str, pw: str, address: str = ""):
    """Validate and insert a merchant. Returns (error_field, error_message, merchant_id)."""
    email, name, zip_, address = email.strip().lower(), name.strip(), zip_.strip(), address.strip()
    if not name:
        return "store_name", "Enter your store's name.", None
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return "email", "Enter a valid email address.", None
    if len(pw) < 8:
        return "password", "Password must be at least 8 characters.", None
    if zip_ and not re.fullmatch(r"[0-9A-Za-z -]{3,10}", zip_):
        return "zip", "Zip code looks invalid.", None
    if conn.execute("SELECT 1 FROM merchants WHERE email = ?", (email,)).fetchone():
        return "email", "An account with that email already exists. Log in instead.", None
    cur = conn.execute("INSERT INTO merchants (email, password_hash, store_id, store_name, zip, address, created_at)"
                       " VALUES (?,?,?,?,?,?,?)",
                       (email, hash_password(pw), unique_store_id(conn, name), name, zip_, address[:200], _now()))
    return None, "", cur.lastrowid


async def signup(request: Request):
    if request.method == "GET":
        return auth_page("signup")
    f = await _form(request)
    conn = db.connect()
    field, err, mid = create_merchant(conn, f.get("email", ""), f.get("store_name", ""), f.get("zip", ""),
                                      f.get("password", ""))
    if err:
        return auth_page("signup", err, f.get("email", "").strip().lower(), f.get("store_name", "").strip(),
                         f.get("zip", "").strip(), status=400)
    return start_session(conn, mid)


async def api_signup(request: Request):
    """JSON signup used by the onboarding page. Sets the session cookie; returns field-level errors."""
    try:
        f = await request.json()
        assert isinstance(f, dict)
    except Exception:
        return JSONResponse({"ok": False, "field": None, "error": "Send the form as JSON."}, status_code=400)
    conn = db.connect()
    s = lambda k: str(f.get(k, ""))
    field, err, mid = create_merchant(conn, s("email"), s("store_name"), s("zip"), s("password"), s("address"))
    if err:
        return JSONResponse({"ok": False, "field": field, "error": err}, status_code=400)
    resp = JSONResponse({"ok": True})
    token, csrf = _new_session(conn, mid)
    resp.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=SESSION_HOURS * 3600)
    return resp


async def api_session(request: Request):
    conn = db.connect()
    m, s = current(request, conn)
    if not m:
        return JSONResponse({"ok": False}, status_code=401)
    return JSONResponse({"ok": True, "csrf": s["csrf"], "store_name": m["store_name"], "store_id": m["store_id"]})


async def api_schema(request: Request):
    """CSV schema for the onboarding page, so its template and checks match the server."""
    return JSONResponse({"columns": COLUMNS, "required": REQUIRED, "currencies": sorted(CURRENCIES),
                         "genders": sorted(GENDER_ALIASES),
                         "max_bytes": MAX_UPLOAD_BYTES, "freshness_minutes": freshness_minutes()})


async def logout(request: Request):
    conn = db.connect()
    _, s = current(request, conn)
    if s and _csrf_ok(s, await _form(request)):
        conn.execute("DELETE FROM sessions WHERE token = ?", (s["token"],))
    resp = _redirect("/login")
    resp.delete_cookie(COOKIE)
    return resp


def _status_tag(o) -> str:
    if not is_fresh(o["updated_at"]):
        return '<span class="tag expired">Expired</span>'
    return '<span class="tag live">Live</span>' if o["stock"] > 0 else '<span class="tag done">Sold out</span>'


def _when(ts: str) -> str:
    """'2026-12-06T14:03:00+00:00' -> 'Dec 6, 14:03 UTC'."""
    try:
        d = datetime.fromisoformat(ts)
        return f"{d:%b} {d.day}, {d:%H:%M} UTC"
    except ValueError:
        return ts


def _item_label(i) -> str:
    bits = ", ".join(x for x in (i["color"], f"size {i['size']}" if i["size"] else "") if x)
    return f'{i["qty"]} × {escape(i["name"])}' + (f' <span class="secondary">({escape(bits)})</span>' if bits else "")


def _orders_block(store_orders, csrf: str) -> str:
    if not store_orders:
        return ('<section class="block" aria-labelledby="h-orders"><div class="block-head"><h2 id="h-orders">Orders</h2>'
                '</div><p class="empty">No orders yet. When a shopper places a pickup order from chat, it shows up here '
                'with everything you need to set aside.</p></section>')
    rows = []
    for o in store_orders:
        waiting = o["status"] == "confirmed"
        action = (f'<form method="post" action="/orders/{escape(o["order_id"])}/picked-up">{csrf_field(csrf)}'
                  f'<button class="btn btn-sm" type="submit">Mark picked up</button></form>' if waiting
                  else f'<small>{escape(_when(o["picked_up_at"]))}</small>' if o["picked_up_at"] else "")
        tag = '<span class="tag waiting">Waiting for pickup</span>' if waiting else '<span class="tag done">Picked up</span>'
        items = "<br>".join(_item_label(i) for i in o["items"])
        rows.append(f'<tr{"" if waiting else " class=dim"}><td><strong>{escape(o["order_id"])}</strong></td>'
                    f'<td>{escape(_when(o["created_at"]))}</td><td class="wrap">{items}</td>'
                    f'<td class="r">{money(o["total"], o["currency"])}<small>{money(o["fee"], o["currency"])} fee</small></td>'
                    f'<td>{tag}</td><td>{action}</td></tr>')
    waiting_n = sum(1 for o in store_orders if o["status"] == "confirmed")
    return (f'<section class="block" aria-labelledby="h-orders"><div class="block-head"><h2 id="h-orders">Orders</h2>'
            f'<p>{waiting_n} waiting for pickup</p></div><div class="table-wrap"><table><thead><tr>'
            f'<th scope="col">Order</th><th scope="col">Placed</th><th scope="col">Items</th>'
            f'<th scope="col" class="r">Total</th><th scope="col">Status</th><th scope="col"><span class="sr-only">Action</span></th>'
            f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
            f'<p class="footnote">Shoppers pay you at the counter. Onshelf records a 5% fee per order.</p></section>')


async def dashboard(request: Request):
    conn = db.connect()
    m, s = current(request, conn)
    if not m:
        return _redirect("/login")
    flash = request.query_params.get("published")
    offers = conn.execute("SELECT * FROM offers WHERE store_id = ? ORDER BY name, size", (m["store_id"],)).fetchall()
    live = sum(1 for o in offers if is_fresh(o["updated_at"]) and o["stock"] > 0)
    expired = sum(1 for o in offers if not is_fresh(o["updated_at"]))
    my_orders = orders.store_orders(conn, m["store_id"])
    waiting = sum(1 for o in my_orders if o["status"] == "confirmed")
    pending = conn.execute("SELECT id FROM uploads WHERE merchant_id = ? AND status = 'pending' ORDER BY id DESC LIMIT 1",
                           (m["id"],)).fetchone()
    err = request.query_params.get("error", "")
    notice = ""
    if flash:
        notice = msg("ok", f"Published {int(flash) if flash.isdigit() else ''} items. Shoppers can find them in chat now.")
    if request.query_params.get("picked_up"):
        notice += msg("ok", f"Marked {request.query_params['picked_up'][:20]} as picked up.")
    if pending:
        notice += (f'<div class="notice warn">You have an upload waiting for review. '
                   f'<a href="/uploads/{pending["id"]}">Review it</a></div>')

    if offers:
        headline = f'{len(offers)} item{"s" if len(offers) != 1 else ""} on the shelf'
        parts = [f"<b>{live}</b> live in chat right now."]
        if expired:
            parts.append(f"<b>{expired}</b> expired and hidden from shoppers.")
        if waiting:
            parts.append(f'<b>{waiting}</b> order{"s" if waiting != 1 else ""} waiting for pickup.')
        sub = " ".join(parts)
    else:
        headline = "Your shelf is empty"
        sub = "Upload a CSV of your inventory and shoppers can find it in chat."
    hero = (f'<p class="shelf-store">{escape(m["store_name"])}, store ID {escape(m["store_id"])}</p>'
            f'<h1 class="shelf-line">{headline}</h1><p class="shelf-sub">{sub}</p>{notice}{msg("err", err)}')

    upload_block = (
        f'<section class="block" aria-labelledby="h-upload"><div class="block-head"><h2 id="h-upload">Update inventory</h2>'
        f'<p>Publishing replaces your current catalog.</p></div>'
        f'<form method="post" action="/upload" enctype="multipart/form-data" id="upload-form">{csrf_field(s["csrf"])}'
        f'<input type="file" id="file" name="file" accept=".csv,text/csv" class="sr-only" required>'
        f'<label class="dropzone" for="file" id="dropzone"><strong id="drop-title">Drag your CSV here</strong>'
        f'<p id="drop-sub">or choose a file. You\'ll see what passed before anything goes live.</p>'
        f'<span class="btn">Choose a CSV</span></label>'
        f'<label class="check"><input type="checkbox" name="stamp_now" value="1" checked>'
        f'<span>Mark these prices and stock as confirmed now. Shoppers don\'t see items older than '
        f'{freshness_minutes()} minutes, so leave this on unless your file has accurate <code>updated_at</code> times.</span></label>'
        f'<div class="form-actions"><button class="btn" type="submit">Check file</button>'
        f'<a href="/template.csv">Download CSV template</a></div></form></section>')

    rows = "".join(
        f'<tr><td>{escape(o["sku"])}</td><td>{escape(o["name"])}</td><td>{escape(o["size"])}</td>'
        f'<td>{escape(o["color"])}</td><td>{escape(o["gender"])}</td><td class="r">{money(o["price"], o["currency"])}</td>'
        f'<td class="r">{o["stock"]}</td><td>{_status_tag(o)}</td></tr>' for o in offers[:200])
    table = (f'<div class="table-wrap"><table><thead><tr><th scope="col">SKU</th><th scope="col">Product</th>'
             f'<th scope="col">Size</th><th scope="col">Color</th><th scope="col">For</th><th scope="col" class="r">Price</th>'
             f'<th scope="col" class="r">Stock</th><th scope="col">Status</th></tr></thead><tbody>{rows}</tbody></table></div>'
             + (f'<p class="footnote">Showing the first 200 of {len(offers)}.</p>' if len(offers) > 200 else "")
             if offers else '<p class="empty">Nothing published yet. Upload a CSV above to get started.</p>')
    catalog_block = (f'<section class="block" aria-labelledby="h-catalog"><div class="block-head">'
                     f'<h2 id="h-catalog">Your catalog</h2><p>Expired items reappear when you upload fresh stock.</p></div>'
                     f'{table}</section>')

    hist = conn.execute("SELECT * FROM uploads WHERE merchant_id = ? AND status != 'pending' ORDER BY id DESC LIMIT 8",
                        (m["id"],)).fetchall()
    hrows = "".join(
        f'<tr><td>{escape(_when(h["created_at"]))}</td><td>{escape(h["filename"])}</td>'
        f'<td class="r">{h["clean"]} of {h["total"]}</td><td class="r">{h["rejected"]}</td>'
        f'<td>{escape(h["status"].capitalize())}</td></tr>' for h in hist)
    history = (f'<section class="block" aria-labelledby="h-history"><div class="block-head"><h2 id="h-history">Recent uploads</h2>'
               f'</div><div class="table-wrap"><table><thead><tr><th scope="col">When</th><th scope="col">File</th>'
               f'<th scope="col" class="r">Valid</th><th scope="col" class="r">Skipped</th><th scope="col">Status</th></tr></thead>'
               f'<tbody>{hrows}</tbody></table></div></section>' if hist else "")
    body = hero + _orders_block(my_orders, s["csrf"]) + upload_block + catalog_block + history
    return page("Dashboard", body, m, s["csrf"], script="/js/dashboard.js")


async def picked_up(request: Request):
    conn = db.connect()
    m, s = current(request, conn)
    if not m:
        return _redirect("/login")
    if not _csrf_ok(s, await _form(request)):
        return PlainTextResponse("Invalid request token. Reload the page and try again.", status_code=403)
    oid = request.path_params["order_id"]
    if not orders.mark_picked_up(conn, m["store_id"], oid):
        return _redirect("/dashboard?error=That+order+isn%27t+waiting+for+pickup.")
    return _redirect(f"/dashboard?picked_up={quote(oid)}")


def _template() -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(HEADER)
    w.writerow(["", "", "02115", "SH100-BLU", "Nimbus Running Shoes", "9", "129.99", "USD", "4", "",
                "footwear", "running", "blue", "women", "Nimbus"])
    return buf.getvalue()


async def template(request: Request):
    return Response(_template(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="catalog_template.csv"'})


def _prepare(content: str, m, stamp_now: bool):
    """Parse + validate an upload for this merchant. Raises ValueError for unreadable files."""
    try:
        rows = read_csv(io.StringIO(content))
    except Exception as e:
        raise ValueError(f"Could not read this file as CSV ({type(e).__name__}).") from e
    if not rows:
        raise ValueError("The file has no data rows.")
    now = _now()
    for r in rows:
        r["store_id"], r["store_name"] = m["store_id"], m["store_name"]
        if not str(r.get("zip", "")).strip():
            r["zip"] = m["zip"]
        if stamp_now or not str(r.get("updated_at", "")).strip():
            r["updated_at"] = now
    return rows, validate_rows(rows, m["store_id"])


async def upload(request: Request):
    conn = db.connect()
    m, s = current(request, conn)
    if not m:
        return _redirect("/login")
    form = await request.form()
    if not _csrf_ok(s, form):
        return PlainTextResponse("Invalid request token. Reload the page and try again.", status_code=403)
    f = form.get("file")
    if f is None or not hasattr(f, "read"):
        return _redirect("/dashboard?error=Choose+a+CSV+file+to+upload.")
    raw = await f.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        return _redirect("/dashboard?error=File+is+too+large+%28max+2+MB%29.")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return _redirect("/dashboard?error=File+must+be+UTF-8+text+%28save+as+CSV+UTF-8%29.")
    stamp = form.get("stamp_now") == "1"
    try:
        rows, result = _prepare(content, m, stamp)
    except ValueError as e:
        return page("Upload", f'<h1 class="page-title">This file can\'t be read</h1>{msg("err", str(e))}'
                    '<div class="form-actions"><a class="btn" href="/dashboard">Back to dashboard</a></div>',
                    m, s["csrf"], 400)
    conn.execute("UPDATE uploads SET status = 'discarded' WHERE merchant_id = ? AND status = 'pending'", (m["id"],))
    cur = conn.execute(
        "INSERT INTO uploads (merchant_id, filename, content, stamp_now, status, total, clean, rejected, created_at)"
        " VALUES (?,?,?,?,'pending',?,?,?,?)",
        (m["id"], os.path.basename(getattr(f, "filename", "") or "upload.csv")[:120], content, int(stamp),
         len(rows), len(result["clean_rows"]), len(result["rejected_rows"]), _now()))
    return _redirect(f"/uploads/{cur.lastrowid}")


def _get_upload(conn, m, upload_id: str):
    if not upload_id.isdigit():
        return None
    return conn.execute("SELECT * FROM uploads WHERE id = ? AND merchant_id = ?", (int(upload_id), m["id"])).fetchone()


async def review(request: Request):
    conn = db.connect()
    m, s = current(request, conn)
    if not m:
        return _redirect("/login")
    u = _get_upload(conn, m, request.path_params["id"])
    if not u:
        return page("Not found", '<h1 class="page-title">Upload not found</h1><p class="page-sub">It may belong to '
                    'another account or have been replaced by a newer upload.</p>'
                    '<a class="btn" href="/dashboard">Back to dashboard</a>', m, s["csrf"], 404)
    rows, result = _prepare(u["content"], m, bool(u["stamp_now"]))
    clean, rej = result["clean_rows"], result["rejected_rows"]
    pending = u["status"] == "pending"
    prev = "".join(
        f'<tr><td>{escape(r["sku"])}</td><td>{escape(r["name"])}</td><td>{escape(r["size"])}</td>'
        f'<td class="r">{money(r["price"], r["currency"])}</td><td class="r">{r["stock"]}</td></tr>' for r in clean[:15])
    prev_html = (f'<div class="table-wrap"><table><thead><tr><th scope="col">SKU</th><th scope="col">Product</th>'
                 f'<th scope="col">Size</th><th scope="col" class="r">Price</th><th scope="col" class="r">Stock</th></tr></thead>'
                 f'<tbody>{prev}</tbody></table></div>'
                 + (f'<p class="hint">Showing the first 15 of {len(clean)}.</p>' if len(clean) > 15 else "")
                 if clean else "")
    rej_items = "".join(f'<li>Row {r["row"]}{", " + escape(r["sku"]) if r["sku"] else ""}: '
                        f'<span>{escape(r["reason"])}</span></li>' for r in rej[:100])
    rej_html = (f'<div class="problems"><h2>{len(rej)} row{"s" if len(rej) != 1 else ""} will be skipped</h2>'
                f'<p class="hint">Fix these in your file and upload it again, or publish without them.</p>'
                f'<ul>{rej_items}</ul>'
                + (f'<p class="hint">Showing the first 100 of {len(rej)}.</p>' if len(rej) > 100 else "") + '</div>'
                if rej else "")
    stale = sum(1 for r in clean if not is_fresh(r["updated_at"]))
    warn = msg("warn", f"{stale} valid rows have an updated_at older than {freshness_minutes()} minutes, so shoppers "
                       "won't see them. Upload again with 'Mark as confirmed now' ticked to fix this.") if stale else ""
    if pending and clean:
        actions = (f'<form method="post" action="/uploads/{u["id"]}/publish" class="form-actions">{csrf_field(s["csrf"])}'
                   f'<button class="btn" type="submit">Publish {len(clean)} items</button>'
                   f'<a class="btn btn-quiet" href="/dashboard">Cancel</a></form>'
                   f'<p class="footnote">This replaces your {escape(m["store_name"])} catalog.</p>')
    elif pending:
        actions = ('<p class="form-error">No rows can be published. Fix the file and upload it again.</p>'
                   '<div class="form-actions"><a class="btn" href="/dashboard">Back to dashboard</a></div>')
    else:
        actions = (f'<p class="footnote">This upload was {escape(u["status"])}.</p>'
                   '<div class="form-actions"><a class="btn" href="/dashboard">Back to dashboard</a></div>')
    body = (f'<h1 class="page-title">Review {escape(u["filename"])}</h1>'
            f'<p class="page-sub">Nothing is live until you publish.</p>'
            f'<div class="file-meta"><strong class="num">{len(clean)} of {len(rows)} rows ready</strong></div>'
            f'{warn}{prev_html}{rej_html}{actions}')
    return page("Review upload", body, m, s["csrf"], main_class="app narrow")


async def publish_upload(request: Request):
    conn = db.connect()
    m, s = current(request, conn)
    if not m:
        return _redirect("/login")
    if not _csrf_ok(s, await _form(request)):
        return PlainTextResponse("Invalid request token. Reload the page and try again.", status_code=403)
    u = _get_upload(conn, m, request.path_params["id"])
    if not u or u["status"] != "pending":
        return _redirect("/dashboard?error=That+upload+is+no+longer+pending.")
    rows, result = _prepare(u["content"], m, bool(u["stamp_now"]))
    if not result["clean_rows"]:
        return _redirect(f"/uploads/{u['id']}")
    n = publish(conn, m["store_id"], result["clean_rows"])
    log_validation(conn, m["store_id"], len(rows), n, len(result["rejected_rows"]))
    conn.execute("UPDATE uploads SET status = 'published', total=?, clean=?, rejected=? WHERE id = ?",
                 (len(rows), n, len(result["rejected_rows"]), u["id"]))
    return _redirect(f"/dashboard?published={n}")


# ---------------------------------------------------------------- shopper checkout (link from chat)

TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{10,64}")


def _product_name(ln) -> str:
    name = ln["name"]
    if ln["brand"] and ln["brand"].lower() not in name.lower():
        name = f'{ln["brand"]} {name}'
    return name


def _product_meta(ln) -> str:
    return ", ".join(x for x in (GENDER_LABEL.get(ln["gender"], ""), ln["color"],
                                 f'size {ln["size"]}' if ln["size"] else "") if x)


def _line_html(token: str, ln, editable: bool) -> str:
    name, meta, q = _product_name(ln), _product_meta(ln), ln["qty"]
    each = f'<span>{money(ln["price"], ln["currency"])} each</span>' if q > 1 else ""
    badge = (f'<span class="badge"><span><span class="num">{ln["stock"]}</span> in stock</span></span>'
             if ln["stock"] and not ln["problem"] else "<span></span>")
    if editable:
        at_max = ln["stock"] is not None and q >= ln["stock"]
        control = (f'<form class="qty-form" method="post" action="/checkout/{token}/items">'
                   f'<input type="hidden" name="offer_id" value="{escape(ln["offer_id"])}">'
                   f'<div class="qty" role="group" aria-label="Quantity of {escape(name)}">'
                   f'<button type="submit" name="qty" value="{q - 1}" aria-label="{"Remove" if q == 1 else "One fewer"}">&minus;</button>'
                   f'<output class="num">{q}</output>'
                   f'<button type="submit" name="qty" value="{q + 1}" aria-label="One more"{" disabled" if at_max else ""}>+</button>'
                   f'</div><button class="btn btn-quiet btn-sm" type="submit" name="qty" value="0">Remove</button></form>')
    else:
        control = f'<span class="secondary">Qty {q}</span>'
    problem = f'<p class="line-problem">{escape(ln["problem"])}</p>' if ln["problem"] else ""
    return (f'<li class="line{" blocked" if ln["problem"] else ""}"><div><div class="line-name">{escape(name)}</div>'
            f'<div class="line-meta">{escape(meta)}</div></div>'
            f'<div class="line-price">{money(ln["line_total"], ln["currency"])}{each}</div>{problem}'
            f'<div class="line-foot">{badge}{control}</div></li>')


def _pass_html(o, arrive: bool) -> str:
    items = "".join(
        f'<li><span>{i["qty"]} × {escape(i["name"])}'
        f'{" (" + escape(", ".join(x for x in (i["color"], "size " + i["size"] if i["size"] else "") if x)) + ")" if (i["color"] or i["size"]) else ""}'
        f'</span><span>{money(i["line_total"], o["currency"])}</span></li>' for i in o["items"])
    status = ' <span class="tag done">Picked up</span>' if o["status"] == "picked_up" else ""
    return (f'<article class="pass{" arrive" if arrive else ""}" aria-labelledby="p-{escape(o["order_id"])}">'
            f'<p class="pass-label">Pickup order{status}</p>'
            f'<p class="pass-code" id="p-{escape(o["order_id"])}">{escape(o["order_id"])}</p>'
            f'<p class="pass-store">{escape(o["store_name"])}</p><p class="pass-addr">{escape(o["address"])}</p>'
            f'<ul class="pass-items">{items}</ul>'
            f'<div class="pass-total"><span>Pay at pickup</span><span>{money(o["total"], o["currency"])}</span></div></article>')


def _shop_page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return page(title, body, status=status, nav="", main_class="co", shopper=True)


def _checkout_missing() -> HTMLResponse:
    return _shop_page("Checkout not found", '<h1 class="page-title">Checkout not found</h1><p class="page-sub">Check '
                      'that you opened the whole link from your chat, or ask the shopping assistant for a new one.</p>', 404)


async def checkout_page(request: Request):
    token = request.path_params["token"]
    if not TOKEN_RE.fullmatch(token):
        return _checkout_missing()
    conn = db.connect()
    cart = orders.get_cart(conn, token)
    if cart is None:
        return _checkout_missing()
    q = request.query_params
    error = q.get("error", "")[:300]

    if cart["status"] == "completed":
        placed = bool(q.get("placed"))
        n = len(cart["orders"])
        if placed:
            title = "Order placed"
            sub = ("Show the order number at the counter and pay when you pick up." if n == 1 else
                   f"Your cart became {n} orders, one for each store. Show each number at its counter and pay there.")
        else:
            title = "You already placed this order"
            sub = "Here are your pickup orders. Show the number at the counter and pay when you pick up."
        dup = msg("ok", "This cart was already ordered, so no second order was placed.") if q.get("dup") else ""
        body = (f'<h1 class="page-title">{title}</h1><p class="page-sub">{sub}</p>{dup}'
                f'<div class="passes">{"".join(_pass_html(o, placed) for o in cart["orders"])}</div>'
                f'<p class="footnote">Keep this page open, or come back to the same link anytime.</p>')
        return _shop_page(title, body)

    if cart["status"] == "expired":
        return _shop_page("Checkout expired", '<h1 class="page-title">This checkout link expired</h1>'
                          f'<p class="page-sub">Links last {orders.cart_minutes()} minutes so stock stays accurate. '
                          'Nothing was ordered. Ask the shopping assistant for a new link.</p>', 410)

    if not cart["item_count"]:
        return _shop_page("Your cart is empty", f'<h1 class="page-title">Your cart is empty</h1>{msg("err", error)}'
                          '<p class="page-sub">Ask the shopping assistant to add items, then open the link it sends.</p>')

    groups = cart["stores"]
    sections = "".join(
        f'<section class="pickup" aria-labelledby="s-{i}"><div class="pickup-head"><div>'
        f'<h2 id="s-{i}">Pick up at {escape(g["store_name"])}</h2><p class="addr">{escape(g["address"])}</p></div>'
        f'<span class="num">{money(g["subtotal"], g["currency"])}</span></div>'
        f'<ul class="lines">{"".join(_line_html(token, ln, True) for ln in g["lines"])}</ul></section>'
        for i, g in enumerate(groups))
    blocked = any(ln["problem"] for g in groups for ln in g["lines"])
    warn = msg("warn", "Some items can't be ordered right now. Remove them or lower the quantity to continue.") if blocked else ""
    n = cart["item_count"]
    count = f'{n} item{"s" if n != 1 else ""}' + (f", {len(groups)} pickups" if len(groups) > 1 else "")
    note = ("Each store gets its own order. " if len(groups) > 1 else "") + \
        "You pay at the counter. No account or card needed."
    summary = (f'<div class="co-summary"><div class="co-summary-inner"><div class="co-total"><span>Total, {count}</span>'
               f'<strong>{money(cart["total"], cart["currency"])}</strong></div>'
               f'<form method="post" action="/checkout/{token}/order" onsubmit="this.querySelector(\'button\').disabled=true">'
               f'<button class="btn" type="submit"{"" if cart["can_order"] else " disabled"}>Place pickup order</button>'
               f'</form></div><p class="pay-note">{note}</p></div>')
    body = (f'<h1 class="page-title">Your pickup order</h1>'
            f'<p class="page-sub" style="margin-bottom:0">Check your items, then place the order.</p>'
            f'{msg("err", error)}{warn}{sections}{summary}')
    return _shop_page("Checkout", body)


async def checkout_items(request: Request):
    token = request.path_params["token"]
    if not TOKEN_RE.fullmatch(token):
        return _checkout_missing()
    f = await _form(request)
    try:
        qty = int(f.get("qty", ""))
    except ValueError:
        return _redirect(f"/checkout/{token}?error=" + quote("Choose a quantity."))
    err = orders.set_qty(db.connect(), token, str(f.get("offer_id", "")), qty)
    return _redirect(f"/checkout/{token}" + (f"?error={quote(err)}" if err else ""))


async def checkout_order(request: Request):
    token = request.path_params["token"]
    if not TOKEN_RE.fullmatch(token):
        return _checkout_missing()
    res = orders.place_orders(db.connect(), token)
    if res["ok"]:
        return _redirect(f"/checkout/{token}?placed=1")
    if res["duplicate"]:
        return _redirect(f"/checkout/{token}?dup=1")
    return _redirect(f"/checkout/{token}?error={quote(res['error'])}")


def create_app() -> Starlette:
    return Starlette(routes=[
        Route("/login", login, methods=["GET", "POST"]),
        Route("/signup", signup, methods=["GET", "POST"]),
        Route("/logout", logout, methods=["POST"]),
        Route("/dashboard", dashboard),
        Route("/template.csv", template),
        Route("/upload", upload, methods=["POST"]),
        Route("/uploads/{id}", review),
        Route("/uploads/{id}/publish", publish_upload, methods=["POST"]),
        Route("/orders/{order_id}/picked-up", picked_up, methods=["POST"]),
        Route("/checkout/{token}", checkout_page),
        Route("/checkout/{token}/items", checkout_items, methods=["POST"]),
        Route("/checkout/{token}/order", checkout_order, methods=["POST"]),
        Route("/api/signup", api_signup, methods=["POST"]),
        Route("/api/session", api_session),
        Route("/api/schema", api_schema),
        # Marketing site (site/): "/" -> index.html, plus about.html, get-started.html, styles.css, js/. Keep last.
        Mount("/", StaticFiles(directory=SITE_DIR, html=True), name="site"),
    ])


app = create_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")))
