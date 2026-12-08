"""Demo web app: Flask chat endpoint + Claude tool use over the existing server.py tool functions.

Run from this folder:  python app.py   then open http://localhost:5000
"""
import json
import os
import threading
from pathlib import Path

from anthropic import Anthropic
from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory

HERE = Path(__file__).resolve().parent
load_dotenv(HERE / ".env")
load_dotenv(HERE.parent / ".env")  # also accept a .env at the project root

# The existing business logic, imported as-is (the @mcp.tool() decorator returns the plain function).
import server  # noqa: E402

MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")
DATA_DIR = HERE.parent / "data"
STORES = ["store_a", "store_b", "store_c", "store_d"]
MAX_TOOL_ROUNDS = 8

TOOLS = [
    {"name": "upload_catalog",
     "description": server.upload_catalog.__doc__.strip(),
     "input_schema": {"type": "object", "properties": {
         "store_id": {"type": "string"}, "csv_path": {"type": "string"}},
         "required": ["store_id", "csv_path"]}},
    {"name": "search_products",
     "description": server.search_products.__doc__.strip(),
     "input_schema": {"type": "object", "properties": {
         "query": {"type": "string", "description": "item words, e.g. 'running shoes'"},
         "size": {"type": "string"}, "store": {"type": "string"}, "zip": {"type": "string"},
         "location": {"type": "string"}, "radius_miles": {"type": "number"}},
         "required": ["query"]}},
    {"name": "get_stock",
     "description": server.get_stock.__doc__.strip(),
     "input_schema": {"type": "object", "properties": {
         "sku": {"type": "string"}, "store_id": {"type": "string"}, "size": {"type": "string"}},
         "required": ["sku", "store_id"]}},
    {"name": "update_stock",
     "description": server.update_stock.__doc__.strip(),
     "input_schema": {"type": "object", "properties": {
         "store_id": {"type": "string"}, "sku": {"type": "string"},
         "stock": {"type": "integer"}, "size": {"type": "string"}},
         "required": ["store_id", "sku", "stock"]}},
    {"name": "place_order",
     "description": server.place_order.__doc__.strip(),
     "input_schema": {"type": "object", "properties": {
         "offer_id": {"type": "string"}, "qty": {"type": "integer"},
         "idempotency_key": {"type": "string"}},
         "required": ["offer_id", "qty", "idempotency_key"]}},
]
IMPLS = {t: getattr(server, t) for t in
         ("upload_catalog", "search_products", "get_stock", "update_stock", "place_order")}

app = Flask(__name__)
client = Anthropic()  # reads ANTHROPIC_API_KEY from the environment (.env)
sessions: dict[str, list] = {}
lock = threading.Lock()  # one chat turn at a time: keeps the demo's sqlite writes simple


def run_tool(name: str, args: dict) -> str:
    try:
        return json.dumps(IMPLS[name](**args), default=str)
    except Exception as e:  # report to the model instead of crashing the turn
        return json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"})


def chat_turn(history: list) -> str:
    for _ in range(MAX_TOOL_ROUNDS):
        resp = client.messages.create(model=MODEL, max_tokens=1024, system=server.INSTRUCTIONS,
                                      tools=TOOLS, messages=history)
        history.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in resp.content]})
        if resp.stop_reason != "tool_use":
            return "".join(b.text for b in resp.content if b.type == "text").strip()
        results = [{"type": "tool_result", "tool_use_id": b.id, "content": run_tool(b.name, b.input)}
                   for b in resp.content if b.type == "tool_use"]
        history.append({"role": "user", "content": results})
    return "Sorry, that took too many steps. Please try rephrasing."


@app.get("/")
def index():
    return send_from_directory(HERE, "chat.html")


@app.post("/chat")
def chat():
    data = request.get_json(force=True)
    message = (data.get("message") or "").strip()
    sid = data.get("session_id") or "default"
    if not message:
        return jsonify(error="empty message"), 400
    with lock:
        history = sessions.setdefault(sid, [])
        mark = len(history)
        history.append({"role": "user", "content": message})
        try:
            reply = chat_turn(history)
        except Exception as e:
            del history[mark:]  # drop the half-finished turn so the session stays valid
            return jsonify(error=f"{type(e).__name__}: {e}"), 500
    return jsonify(reply=reply)


def startup_upload() -> None:
    print("Uploading catalogs...")
    total_fresh = 0
    for store_id in STORES:
        r = server.upload_catalog(store_id, str(DATA_DIR / f"{store_id}.csv"))
        if r.get("ok"):
            fresh = r["items"] - r["published_but_stale"]
            total_fresh += fresh
            print(f"  {store_id}: {r['items']} published ({fresh} fresh, {r['published_but_stale']} stale), "
                  f"{r['rejected']} rejected")
        else:
            print(f"  {store_id}: FAILED - {r.get('error')}")
    if total_fresh == 0:
        print("\nWARNING: no fresh offers. CSV timestamps are older than the freshness window "
              "(60 min). Run 'python sample_data.py' then restart.\n")


if __name__ == "__main__":
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("ANTHROPIC_API_KEY not found. Put it in a .env file (see .env.example).")
    startup_upload()
    app.run(host="127.0.0.1", port=5000, debug=False)
