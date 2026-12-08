"""Demo web chat: Flask chat endpoint + Claude tool use over the MCP server's tool functions (src/server.py).

A way to demo the shopper chat without Claude Desktop. Run from the project root:

    python -m src.web     # merchant portal + checkout pages (http://127.0.0.1:8000); checkout links point here
    python app.py         # this chat (http://localhost:5000)

Needs Claude API credentials: `ant auth login`, or ANTHROPIC_API_KEY in a .env file (see .env.example).
"""
import json
import os
import threading
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory

HERE = Path(__file__).resolve().parent
load_dotenv(HERE / ".env")

# The MCP server's business logic, imported as-is (the @mcp.tool() decorator returns the plain function).
from src import sample_data, server  # noqa: E402
from src.freshness import freshness_minutes  # noqa: E402

MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")
DATA_DIR = HERE / "data"
MAX_TOOL_ROUNDS = 8

ITEMS = {"type": "array", "description": "items to buy, using offer_id values from search_products",
         "items": {"type": "object", "properties": {"offer_id": {"type": "string"},
                                                     "qty": {"type": "integer", "minimum": 1}},
                   "required": ["offer_id", "qty"]}}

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
         "size": {"type": "string"}, "color": {"type": "string"},
         "gender": {"type": "string", "description": "men, women or kids"},
         "store": {"type": "string"}, "zip": {"type": "string"},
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
    {"name": "create_checkout",
     "description": server.create_checkout.__doc__.strip(),
     "input_schema": {"type": "object", "properties": {"items": ITEMS}, "required": ["items"]}},
    {"name": "add_to_checkout",
     "description": server.add_to_checkout.__doc__.strip(),
     "input_schema": {"type": "object", "properties": {"checkout_id": {"type": "string"}, "items": ITEMS},
                      "required": ["checkout_id", "items"]}},
    {"name": "get_checkout_status",
     "description": server.get_checkout_status.__doc__.strip(),
     "input_schema": {"type": "object", "properties": {"checkout_id": {"type": "string"}},
                      "required": ["checkout_id"]}},
]
IMPLS = {t["name"]: getattr(server, t["name"]) for t in TOOLS}

app = Flask(__name__)
client = anthropic.Anthropic()  # ANTHROPIC_API_KEY (.env) or an `ant auth login` profile
sessions: dict[str, list] = {}
lock = threading.Lock()  # one chat turn at a time: keeps the demo's sqlite writes simple


def run_tool(name: str, args: dict) -> str:
    try:
        return json.dumps(IMPLS[name](**args), default=str)
    except Exception as e:  # report to the model instead of crashing the turn
        return json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"})


def chat_turn(history: list) -> str:
    for _ in range(MAX_TOOL_ROUNDS):
        resp = client.beta.messages.create(
            model=MODEL, max_tokens=16000, system=server.INSTRUCTIONS, tools=TOOLS, messages=history,
            # If the model declines a request, the API retries it on a fallback model in the same call.
            betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        # Keep every block (thinking, fallback, tool_use) in the history, not just the text.
        history.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in resp.content]})
        if resp.stop_reason == "refusal":
            return "Sorry, I can't help with that request. Try asking about products at nearby stores."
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
        except anthropic.AuthenticationError:
            del history[mark:]
            return jsonify(error="No valid Claude API credentials. Run `ant auth login` or set "
                                 "ANTHROPIC_API_KEY in .env, then restart."), 500
        except Exception as e:
            del history[mark:]  # drop the half-finished turn so the session stays valid
            return jsonify(error=f"{type(e).__name__}: {e}"), 500
    return jsonify(reply=reply)


def startup_upload() -> None:
    """Publish every sample store's CSV so the chat has fresh data (replaces those stores' current offers)."""
    print("Uploading catalogs...")
    total_fresh = 0
    for store_id in sample_data.STORES:
        r = server.upload_catalog(store_id, str(DATA_DIR / f"{store_id}.csv"))
        if r.get("ok"):
            fresh = r["items"] - r["published_but_stale"]
            total_fresh += fresh
            print(f"  {store_id}: {r['items']} published ({fresh} fresh, {r['published_but_stale']} stale), "
                  f"{r['rejected']} rejected")
        else:
            print(f"  {store_id}: FAILED - {r.get('error')}")
    if total_fresh == 0:
        print(f"\nWARNING: no fresh offers. CSV timestamps are older than the freshness window "
              f"({freshness_minutes()} min). Run 'python -m src.sample_data' then restart.\n")


if __name__ == "__main__":
    startup_upload()
    app.run(host="127.0.0.1", port=5000, debug=False)
