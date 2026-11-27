"""
Fake trading session so you can test the dashboard, the widget and ntfy alerts.

    python simulate.py --url https://your-app.onrender.com --token YOUR_DASHBOARD_TOKEN
    python simulate.py --fast          # local test against http://localhost:5000, 0.3 s between events

Fires: filtered coins, ENTER, live P/L ticks, take-profit EXIT, stop-loss hit, dev-sold/LP-pulled exit,
drawdown pause, and the session recap. Standard library only.
"""
import argparse
import json
import os
import random
import time
import urllib.request
from datetime import datetime, timezone

p = argparse.ArgumentParser()
p.add_argument("--url", default=os.environ.get("DASHBOARD_URL", "http://localhost:5000"))
p.add_argument("--token", default=os.environ.get("DASHBOARD_TOKEN", ""))
p.add_argument("--delay", type=float, default=2.0, help="seconds between events")
p.add_argument("--fast", action="store_true", help="0.3 s between events")
p.add_argument("--start", type=float, default=70.0)
p.add_argument("--leave-open", action="store_true",
               help="end with a position still open instead of the pause + recap (nice for screenshots)")
a = p.parse_args()
delay = 0.3 if a.fast else a.delay
URL = a.url.rstrip("/")


def post(path, body):
    req = urllib.request.Request(URL + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + a.token})
    with urllib.request.urlopen(req, timeout=70) as r:
        return json.loads(r.read())


S = {"mode": "PAPER", "balance": a.start, "peak_equity": a.start, "drawdown_pct": 0.0, "wins": 0, "losses": 0,
     "total_trades": 0, "open_positions": [], "paused": False,
     "agents": {"researcher": "active", "analyst": "active", "executer": "active", "journalist": "active"}}


def send(ev, agent=None, **kw):
    S.update(kw)
    S["peak_equity"] = max(S["peak_equity"], S["balance"])
    S["drawdown_pct"] = round((S["peak_equity"] - S["balance"]) / S["peak_equity"] * 100, 2)
    S["last_event"] = ev
    S["updated_at"] = datetime.now(timezone.utc).isoformat()
    body = dict(S, open_positions=[dict(x) for x in S["open_positions"]])
    if agent:
        body["active_agent"] = agent
    r = post("/api/state", body)
    print(f"{ev:<55} bal={S['balance']:.2f} alerts={r.get('alerts')}")
    time.sleep(delay)


def trade(coin, entry, path, reason, size=20.0):
    send(f"ENTER | {coin} | {reason} | 0", "executer", open_positions=[{"coin": coin, "entry": entry, "current_pl_pct": 0}])
    pl = 0.0
    for target in path[:-1]:
        pl = target + random.uniform(-1.5, 1.5)
        S["open_positions"] = [{"coin": coin, "entry": entry, "current_pl_pct": round(pl, 2)}]
        send(f"UPDATE | {coin} | price tick | {pl:+.1f}%", "researcher")
    final, why = path[-1]
    S["balance"] = round(S["balance"] + size * final / 100, 2)
    S["total_trades"] += 1
    S["wins" if final > 0 else "losses"] += 1
    send(f"EXIT | {coin} | {why} | {final:+.1f}%", "executer", open_positions=[])


print(f"Simulating against {URL}")
post("/api/session/new", {"start_balance": a.start})
send("INFO | - | session start | 0", "journalist")
send("FILTERED | RUGME | mint authority not revoked | 0", "analyst")
send("FILTERED | PEPE2 | liquidity < $5k | 0", "analyst")
send("SKIP | CATDOG | score 41 below threshold | 0", "analyst")
trade("BONK", 0.0000231, [4, 9, 15, 22, (24.0, "take profit 2x ladder")], "vol spike 4.2x score 88", size=40)
trade("WIF", 2.41, [3, -2, -6, (-8.0, "stop loss hit")], "breakout above VWAP", size=30)
send("FILTERED | MOONZ | top10 holders 62% | 0", "analyst")
trade("POPCAT", 0.84, [8, 14, 31, 48, (55.0, "take profit trailing")], "KOL mention + inflow", size=40)
trade("SCAMCOIN", 0.0031, [5, -20, (-40.0, "dev sold 80% / LP pulled")], "new launch momentum", size=25)
trade("MEW", 0.0067, [2, -4, (-9.0, "stop hit")], "range break", size=30)
if a.leave_open:
    S["open_positions"] = [{"coin": "GIGA", "entry": 0.0412, "current_pl_pct": 0}]
    send("ENTER | GIGA | smart-money wallets buying | 0", "executer")
    for pl in (3.1, 7.4, 5.2, 11.8, 16.3, 13.9):
        S["open_positions"][0]["current_pl_pct"] = pl
        send(f"UPDATE | GIGA | price tick | {pl:+.1f}%", "researcher")
    raise SystemExit("done – position left open")
S["agents"]["executer"] = "paused"
send("PAUSE | - | drawdown limit 15% hit | 0", "journalist", paused=True)
send("RECAP | - | session end | " + f"{(S['balance'] - a.start) / a.start * 100:+.1f}%", "journalist")
print("done – open the dashboard")
