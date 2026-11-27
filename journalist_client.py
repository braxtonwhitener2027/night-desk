"""
Drop-in helper for your Journalist bot: send the current state to the Night Desk dashboard.

Usage inside the Journalist:
    from journalist_client import post_state, post_recap
    post_state(state_dict)          # after every event
    post_recap()                    # at session end (server builds the recap + pushes it)

Set two environment variables where the Journalist runs (NOT wallet keys!):
    DASHBOARD_URL   = https://your-app.onrender.com
    DASHBOARD_TOKEN = the write token from Render/Railway

Uses only the Python standard library. Never raises – a dashboard outage must never stop trading.
"""
import json
import os
import urllib.request
from datetime import datetime, timezone

DASHBOARD_URL = os.environ.get("DASHBOARD_URL", "http://localhost:5000").rstrip("/")
DASHBOARD_TOKEN = os.environ.get("DASHBOARD_TOKEN", "")

# Fields the dashboard understands. Anything else is ignored by the server.
# NEVER add private keys, seed phrases or keypair files here.
ALLOWED = {"mode", "balance", "peak_equity", "drawdown_pct", "wins", "losses", "total_trades",
           "open_positions", "agents", "last_event", "paused", "updated_at", "alert", "active_agent"}


def _post(path, payload, timeout=8, retries=2):
    data = json.dumps(payload).encode()
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                DASHBOARD_URL + path, data=data, method="POST",
                headers={"Content-Type": "application/json", "Authorization": "Bearer " + DASHBOARD_TOKEN})
            # first request after Render's free tier slept can take ~50 s – allow it once
            with urllib.request.urlopen(req, timeout=timeout if attempt == 0 else 60) as r:
                return json.loads(r.read() or b"{}")
        except Exception as ex:  # noqa: BLE001 – never crash the bot
            last = ex
    print(f"[dashboard] post failed: {type(last).__name__}")
    return None


def post_state(state: dict):
    clean = {k: v for k, v in state.items() if k in ALLOWED}
    clean.setdefault("updated_at", datetime.now(timezone.utc).isoformat())
    return _post("/api/state", clean)


def post_recap(text: str | None = None):
    return _post("/api/recap", {"text": text} if text else {})


def new_session(start_balance: float | None = None):
    return _post("/api/session/new", {"start_balance": start_balance} if start_balance else {})


def event(kind: str, coin: str = "-", reason: str = "", pl: str = "0") -> str:
    """Build the last_event string: event('EXIT','BONK','take profit','+18.4%')"""
    return f"{kind.upper()} | {coin} | {reason} | {pl}"


if __name__ == "__main__":
    # quick manual test:  python journalist_client.py
    print(post_state({
        "mode": "PAPER", "balance": 70.0, "peak_equity": 70.0, "drawdown_pct": 0,
        "wins": 0, "losses": 0, "total_trades": 0, "open_positions": [],
        "agents": {"researcher": "active", "analyst": "active", "executer": "active", "journalist": "active"},
        "last_event": event("INFO", "-", "journalist online", "0"), "paused": False,
    }))
