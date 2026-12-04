"""Merchant portal + marketing site. Run: python -m src.web  (http://127.0.0.1:8000)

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

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import db
from .freshness import freshness_minutes, is_fresh, utcnow
from .publish import publish
from .sample_data import HEADER
from .attrs import GENDER_ALIASES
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

CSS = """
:root{--ink:#1b2430;--muted:#5d6b7c;--line:#e2e8f0;--bg:#f6f8fb;--brand:#0f766e;--brand-d:#0b5a54;--bad:#b42318;--ok:#067647;--warn:#b54708}
*{box-sizing:border-box}body{margin:0;font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;color:var(--ink);background:var(--bg)}
header{background:#fff;border-bottom:1px solid var(--line)}
.bar{max-width:960px;margin:auto;padding:14px 20px;display:flex;align-items:center;justify-content:space-between;gap:12px}
.logo{font-weight:700;color:var(--brand);text-decoration:none;font-size:18px}
main{max-width:960px;margin:28px auto;padding:0 20px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:0 0 12px}
.card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:22px;margin-bottom:20px}
.sub{color:var(--muted);margin:0 0 18px}
label{display:block;font-weight:600;margin:14px 0 4px}
input[type=text],input[type=email],input[type=password],input[type=file]{width:100%;padding:10px 12px;border:1px solid #c7d0dc;border-radius:8px;font:inherit;background:#fff}
input:focus,button:focus-visible,a:focus-visible{outline:3px solid #99d5cf;outline-offset:1px}
.btn{display:inline-block;background:var(--brand);color:#fff;border:0;border-radius:8px;padding:10px 18px;font:inherit;font-weight:600;cursor:pointer;text-decoration:none}
.btn:hover{background:var(--brand-d)}.btn.ghost{background:#fff;color:var(--ink);border:1px solid #c7d0dc}.btn.ghost:hover{background:var(--bg)}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:16px}
.check{display:flex;gap:8px;align-items:flex-start;font-weight:400;margin-top:14px}.check input{margin-top:5px}
.stats{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:18px}
.stat{flex:1;min-width:130px;border:1px solid var(--line);border-radius:10px;padding:12px 14px;background:#fff}
.stat b{display:block;font-size:26px;line-height:1.2}.stat span{color:var(--muted);font-size:14px}
.msg{padding:10px 14px;border-radius:8px;margin-bottom:16px}.msg.err{background:#fef3f2;color:var(--bad);border:1px solid #fecdca}
.msg.ok{background:#ecfdf3;color:var(--ok);border:1px solid #abefc6}.msg.warn{background:#fffaeb;color:var(--warn);border:1px solid #fedf89}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:13px}.scroll{overflow-x:auto}
.tag{display:inline-block;padding:1px 8px;border-radius:99px;font-size:12px;font-weight:600}
.tag.ok{background:#ecfdf3;color:var(--ok)}.tag.warn{background:#fffaeb;color:var(--warn)}.tag.bad{background:#fef3f2;color:var(--bad)}
a{color:var(--brand)}small,.muted{color:var(--muted)}form.inline{display:inline}
.link{background:none;border:0;color:var(--brand);font:inherit;cursor:pointer;text-decoration:underline;padding:0}
"""


def page(title: str, body: str, merchant=None, csrf: str = "", status: int = 200) -> HTMLResponse:
    nav = ""
    if merchant:
        nav = (f'<span class="muted">{escape(merchant["store_name"])} · {escape(merchant["email"])}</span>'
               f'<form class="inline" method="post" action="/logout">'
               f'<input type="hidden" name="csrf" value="{escape(csrf)}">'
               f'<button class="link" type="submit">Log out</button></form>')
    html = (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(title)} · Merchant Portal</title><style>{CSS}</style></head><body>'
            f'<header><div class="bar"><a class="logo" href="/">Merchant Portal</a><div>{nav}</div></div></header>'
            f'<main>{body}</main></body></html>')
    return HTMLResponse(html, status_code=status)


def msg(kind: str, text: str) -> str:
    return f'<div class="msg {kind}" role="alert">{escape(text)}</div>' if text else ""


def csrf_field(csrf: str) -> str:
    return f'<input type="hidden" name="csrf" value="{escape(csrf)}">'


def auth_page(mode: str, error: str = "", email: str = "", store_name: str = "", zip_: str = "", status=200):
    login = mode == "login"
    extra = "" if login else (
        f'<label for="store_name">Store name</label>'
        f'<input type="text" id="store_name" name="store_name" required maxlength="80" value="{escape(store_name)}">'
        f'<label for="zip">Store zip code</label>'
        f'<input type="text" id="zip" name="zip" inputmode="numeric" maxlength="10" value="{escape(zip_)}">')
    pw_hint = "" if login else '<small>At least 8 characters.</small>'
    other = ('No account? <a href="/signup">Create one</a>' if login
             else 'Already registered? <a href="/login">Log in</a>')
    body = (f'<div class="card" style="max-width:460px;margin:auto"><h1>{"Merchant log in" if login else "Create your merchant account"}</h1>'
            f'<p class="sub">{"Upload your catalog so shoppers can find your stock." if login else "One account per store."}</p>'
            f'{msg("err", error)}<form method="post" action="/{mode}">{extra}'
            f'<label for="email">Email</label><input type="email" id="email" name="email" required value="{escape(email)}">'
            f'<label for="password">Password</label><input type="password" id="password" name="password" required'
            f'{"" if login else " minlength=8"} autocomplete="{"current-password" if login else "new-password"}">{pw_hint}'
            f'<div class="row"><button class="btn" type="submit">{"Log in" if login else "Create account"}</button>'
            f'<span class="muted">{other}</span></div></form></div>')
    return page("Log in" if login else "Sign up", body, status=status)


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


def _status_tag(updated_at: str) -> str:
    return '<span class="tag ok">live</span>' if is_fresh(updated_at) else '<span class="tag warn">expired</span>'


async def dashboard(request: Request):
    conn = db.connect()
    m, s = current(request, conn)
    if not m:
        return _redirect("/login")
    flash = request.query_params.get("published")
    offers = conn.execute("SELECT * FROM offers WHERE store_id = ? ORDER BY name, size", (m["store_id"],)).fetchall()
    live = sum(1 for o in offers if is_fresh(o["updated_at"]) and o["stock"] > 0)
    expired = sum(1 for o in offers if not is_fresh(o["updated_at"]))
    pending = conn.execute("SELECT id FROM uploads WHERE merchant_id = ? AND status = 'pending' ORDER BY id DESC LIMIT 1",
                           (m["id"],)).fetchone()
    err = request.query_params.get("error", "")
    notice = ""
    if flash:
        notice = msg("ok", f"Published {int(flash) if flash.isdigit() else ''} items. They are now searchable in chat.")
    if pending:
        notice += (f'<div class="msg warn">You have an upload waiting for review. '
                   f'<a href="/uploads/{pending["id"]}">Review it</a></div>')
    rows = "".join(
        f'<tr><td>{escape(o["sku"])}</td><td>{escape(o["name"])}</td><td>{escape(o["size"])}</td>'
        f'<td>{escape(o["color"])}</td><td>{escape(o["gender"])}</td><td>{o["price"]:.2f} {escape(o["currency"])}</td>'
        f'<td>{o["stock"]}</td><td>{_status_tag(o["updated_at"])}</td></tr>' for o in offers[:200])
    table = (f'<div class="scroll"><table><thead><tr><th>SKU</th><th>Name</th><th>Size</th><th>Color</th><th>For</th>'
             f'<th>Price</th><th>Stock</th><th>Status</th></tr></thead><tbody>{rows}</tbody></table></div>'
             + (f'<p class="muted">Showing first 200 of {len(offers)}.</p>' if len(offers) > 200 else "")
             if offers else '<p class="muted">Nothing published yet. Upload a CSV above to get started.</p>')
    hist = conn.execute("SELECT * FROM uploads WHERE merchant_id = ? AND status != 'pending' ORDER BY id DESC LIMIT 8",
                        (m["id"],)).fetchall()
    hrows = "".join(
        f'<tr><td>{escape(h["created_at"][:16].replace("T", " "))} UTC</td><td>{escape(h["filename"])}</td>'
        f'<td>{h["clean"]} / {h["total"]}</td><td>{h["rejected"]}</td><td>{escape(h["status"])}</td></tr>' for h in hist)
    history = (f'<div class="card"><h2>Recent uploads</h2><div class="scroll"><table><thead><tr><th>When</th><th>File</th>'
               f'<th>Valid / total</th><th>Rejected</th><th>Status</th></tr></thead><tbody>{hrows}</tbody></table></div></div>'
               if hist else "")
    body = (f'<h1>{escape(m["store_name"])}</h1><p class="sub">Store ID <code>{escape(m["store_id"])}</code></p>'
            f'{notice}{msg("err", err)}'
            f'<div class="stats"><div class="stat"><b>{len(offers)}</b><span>items published</span></div>'
            f'<div class="stat"><b>{live}</b><span>live &amp; in stock</span></div>'
            f'<div class="stat"><b>{expired}</b><span>expired (hidden from shoppers)</span></div></div>'
            f'<div class="card"><h2>Upload a catalog</h2>'
            f'<p class="sub">Upload a CSV of your products. You will see a validation report before anything goes live. '
            f'Publishing replaces your previous catalog. <a href="/template.csv">Download a template</a></p>'
            f'<form method="post" action="/upload" enctype="multipart/form-data">{csrf_field(s["csrf"])}'
            f'<label for="file">CSV file</label><input type="file" id="file" name="file" accept=".csv,text/csv" required>'
            f'<label class="check"><input type="checkbox" name="stamp_now" value="1" checked>'
            f'<span>Mark these prices and stock as confirmed now. Offers older than {freshness_minutes()} minutes are '
            f'hidden from shoppers, so leave this on unless your file has accurate <code>updated_at</code> times.</span></label>'
            f'<div class="row"><button class="btn" type="submit">Validate file</button></div></form></div>'
            f'<div class="card"><h2>Your live catalog</h2>{table}</div>{history}')
    return page("Dashboard", body, m, s["csrf"])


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
        return page("Upload", f'<h1>Upload problem</h1>{msg("err", str(e))}<a class="btn ghost" href="/dashboard">Back</a>',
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
        return page("Not found", '<h1>Upload not found</h1><a class="btn ghost" href="/dashboard">Back</a>', m, s["csrf"], 404)
    rows, result = _prepare(u["content"], m, bool(u["stamp_now"]))
    clean, rej = result["clean_rows"], result["rejected_rows"]
    pending = u["status"] == "pending"
    rej_rows = "".join(f'<tr><td>{r["row"]}</td><td>{escape(r["sku"])}</td><td>{escape(r["reason"])}</td></tr>'
                       for r in rej[:100])
    rej_html = (f'<div class="card"><h2>Rows that will be skipped</h2>'
                f'<p class="sub">Fix these in your file and upload again, or publish without them.</p>'
                f'<div class="scroll"><table><thead><tr><th>CSV row</th><th>SKU</th><th>Problem</th></tr></thead>'
                f'<tbody>{rej_rows}</tbody></table></div>'
                + (f'<p class="muted">Showing first 100 of {len(rej)}.</p>' if len(rej) > 100 else "") + '</div>'
                if rej else "")
    prev = "".join(
        f'<tr><td>{escape(r["sku"])}</td><td>{escape(r["name"])}</td><td>{escape(r["size"])}</td>'
        f'<td>{r["price"]:.2f} {escape(r["currency"])}</td><td>{r["stock"]}</td></tr>' for r in clean[:15])
    prev_html = (f'<div class="card"><h2>Preview of valid rows</h2><div class="scroll"><table><thead><tr><th>SKU</th>'
                 f'<th>Name</th><th>Size</th><th>Price</th><th>Stock</th></tr></thead><tbody>{prev}</tbody></table></div>'
                 + (f'<p class="muted">Showing first 15 of {len(clean)}.</p>' if len(clean) > 15 else "") + '</div>'
                 if clean else "")
    stale = sum(1 for r in clean if not is_fresh(r["updated_at"]))
    warn = msg("warn", f"{stale} valid rows have an updated_at older than {freshness_minutes()} minutes and would be "
                       "hidden from shoppers. Go back and tick 'Mark as confirmed now' to avoid this.") if stale else ""
    if pending and clean:
        actions = (f'<form method="post" action="/uploads/{u["id"]}/publish" class="row">{csrf_field(s["csrf"])}'
                   f'<button class="btn" type="submit">Publish {len(clean)} items</button>'
                   f'<a class="btn ghost" href="/dashboard">Cancel</a></form>'
                   f'<p class="muted">This replaces your {escape(m["store_name"])} catalog.</p>')
    elif pending:
        actions = '<div class="msg err">No valid rows to publish.</div><a class="btn ghost" href="/dashboard">Back</a>'
    else:
        actions = f'<p class="muted">This upload was {escape(u["status"])}.</p><a class="btn ghost" href="/dashboard">Back</a>'
    body = (f'<h1>Review: {escape(u["filename"])}</h1><p class="sub">Nothing is live until you publish.</p>'
            f'<div class="stats"><div class="stat"><b>{len(rows)}</b><span>rows read</span></div>'
            f'<div class="stat"><b style="color:var(--ok)">{len(clean)}</b><span>valid</span></div>'
            f'<div class="stat"><b style="color:{"var(--bad)" if rej else "inherit"}">{len(rej)}</b><span>rejected</span></div></div>'
            f'{warn}{prev_html}{rej_html}{actions}')
    return page("Review upload", body, m, s["csrf"])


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
