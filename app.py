"""
Night Desk – live dashboard server for a 4-bot Solana meme-coin trading system.

The Journalist bot POSTs its state JSON here after every event.
This server: stores latest state + full session log (SQLite), serves the dashboard page,
JSON for the page / iPhone widget, and pushes ntfy.sh notifications (Android lock screen).

SECURITY: this service never needs, and actively refuses to store, wallet private keys or
seed phrases. Anything that looks like one is stripped before saving.
"""
import hmac
import json
import logging
import os
import queue
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone

import requests
from flask import Flask, jsonify, request, send_from_directory, abort

# ----------------------------------------------------------------------------- config
DASHBOARD_TOKEN = os.environ.get("DASHBOARD_TOKEN", "").strip()   # write (Journalist)
READ_TOKEN = os.environ.get("READ_TOKEN", "").strip()             # read (page / widget)
NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
NTFY_ALERT_TOPIC = os.environ.get("NTFY_ALERT_TOPIC", "").strip() or NTFY_TOPIC
NTFY_TOKEN = os.environ.get("NTFY_TOKEN", "").strip()
NTFY_STATUS_MIN_SECONDS = int(os.environ.get("NTFY_STATUS_MIN_SECONDS", "60"))
NTFY_DAILY_LIMIT = int(os.environ.get("NTFY_DAILY_LIMIT", "250"))   # ntfy.sh anonymous = 250/day
NTFY_ALERT_RESERVE = int(os.environ.get("NTFY_ALERT_RESERVE", "50"))  # keep this many for alerts
DASHBOARD_URL = os.environ.get("DASHBOARD_URL", "").rstrip("/")
STARTING_BALANCE = os.environ.get("STARTING_BALANCE", "").strip()
DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))
STATUS_SEQUENCE_ID = os.environ.get("NTFY_STATUS_ID", "nightdesk-status")

os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "dashboard.db")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("nightdesk")

app = Flask(__name__, static_folder="static")
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024  # 64 KB is plenty for a state update

# ----------------------------------------------------------------------------- secrets filter
SECRET_KEY_RE = re.compile(
    r"(priv|secret|seed|mnemonic|passphrase|password|keypair|key_?pair|wallet_?key|signer|api_?key|^sk$)",
    re.I,
)
BASE58_LONG_RE = re.compile(r"\b[1-9A-HJ-NP-Za-km-z]{64,}\b")  # Solana secret keys are ~87-88 chars
HEX_LONG_RE = re.compile(r"\b(0x)?[0-9a-fA-F]{64,}\b")
WORD = r"[a-z]{3,8}"
MNEMONIC_RE = re.compile(rf"\b{WORD}(?:[\s,]+{WORD}){{11,}}\b")  # 12-24 lowercase words in a row
STOPWORDS = {"the", "and", "with", "for", "from", "this", "that", "was", "are", "has", "have", "but", "not",
             "into", "over", "than", "then", "its", "our", "your", "too", "very", "now", "low", "high"}


def _mnemonic_sub(m):
    """Redact any run of 12+ lowercase words that contains no everyday filler words (= looks like a seed phrase)."""
    words = re.split(r"[\s,]+", m.group().strip())
    out, seg = [], []

    def flush():
        out.extend(["[REDACTED]"] if len(seg) >= 12 else seg)
        seg.clear()
    for w in words:
        if w in STOPWORDS:
            flush()
            out.append(w)
        else:
            seg.append(w)
    flush()
    return " ".join(out)


ALLOWED_TOP = {
    "mode", "balance", "peak_equity", "drawdown_pct", "wins", "losses", "total_trades",
    "open_positions", "agents", "last_event", "paused", "updated_at",
    # optional extras
    "alert", "active_agent", "session_id", "note", "price",
}


def _scrub_str(s, counter):
    if not isinstance(s, str):
        return s
    s = s[:500]
    for rx in (BASE58_LONG_RE, HEX_LONG_RE):
        s, n = rx.subn("[REDACTED]", s)
        counter[0] += n
    s2 = MNEMONIC_RE.sub(_mnemonic_sub, s)
    counter[0] += s2.count("[REDACTED]") - s.count("[REDACTED]")
    return s2


def scrub(obj, counter, depth=0):
    """Recursively drop secret-looking keys / values. Never logs the removed content."""
    if depth > 5:
        return None
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if SECRET_KEY_RE.search(str(k)):
                counter[0] += 1
                continue
            out[str(k)[:40]] = scrub(v, counter, depth + 1)
        return out
    if isinstance(obj, list):
        # a 64-number array is a raw Solana keypair
        if len(obj) >= 32 and all(isinstance(x, int) for x in obj):
            counter[0] += 1
            return None
        return [scrub(x, counter, depth + 1) for x in obj[:50]]
    if isinstance(obj, str):
        return _scrub_str(obj, counter)
    return obj


def _num(v, default=0.0):
    try:
        if isinstance(v, str):
            v = v.replace("$", "").replace("%", "").replace(",", "").strip()
        f = float(v)
        return f if f == f and abs(f) < 1e12 else default
    except (TypeError, ValueError):
        return default


def normalize(raw):
    counter = [0]
    raw = {k: v for k, v in raw.items() if k in ALLOWED_TOP or SECRET_KEY_RE.search(str(k))}
    s = scrub(raw, counter)
    st = {
        "mode": "LIVE" if str(s.get("mode", "PAPER")).upper() == "LIVE" else "PAPER",
        "balance": round(_num(s.get("balance")), 6),
        "peak_equity": round(_num(s.get("peak_equity")), 6),
        "drawdown_pct": round(_num(s.get("drawdown_pct")), 4),
        "wins": int(_num(s.get("wins"))),
        "losses": int(_num(s.get("losses"))),
        "total_trades": int(_num(s.get("total_trades"))),
        "open_positions": [],
        "agents": {},
        "last_event": str(s.get("last_event") or "")[:300],
        "paused": bool(s.get("paused")) if not isinstance(s.get("paused"), str)
        else s.get("paused").lower() in ("true", "1", "yes"),
        "updated_at": str(s.get("updated_at") or "")[:40] or datetime.now(timezone.utc).isoformat(),
    }
    for p in (s.get("open_positions") or []):
        if isinstance(p, dict) and str(p.get("coin") or "").strip():
            st["open_positions"].append({
                "coin": str(p.get("coin"))[:24],
                "entry": _num(p.get("entry")),
                "current_pl_pct": round(_num(p.get("current_pl_pct")), 4),
            })
    agents = s.get("agents") if isinstance(s.get("agents"), dict) else {}
    for name in ("researcher", "analyst", "executer", "journalist"):
        st["agents"][name] = str(agents.get(name, "unknown"))[:30].lower()
    for extra in ("alert", "active_agent", "session_id", "note"):
        if s.get(extra) is not None:
            st[extra] = str(s.get(extra))[:200]
    return st, counter[0]


# ----------------------------------------------------------------------------- event parsing
def parse_event(text):
    """'ENTER | BONK | reason | +3.2%' -> dict(type, coin, reason, pl_raw, pl)"""
    parts = [p.strip() for p in (text or "").split("|")]
    while len(parts) < 4:
        parts.append("")
    etype = parts[0].upper()
    pl_raw = parts[3]
    m = re.search(r"[-+]?\d+(?:\.\d+)?", pl_raw or "")
    pl = float(m.group()) if m else None
    return {"type": etype, "coin": parts[1], "reason": parts[2], "pl_raw": pl_raw, "pl": pl}


RUG_RE = re.compile(r"(dev[\s_-]*sold|dev[\s_-]*dump|lp[\s_-]*(pulled|removed|pull)|rug)", re.I)
STOP_RE = re.compile(r"(stop|sl[\s_-]*hit|stoploss)", re.I)


def classify_alerts(prev, st, ev):
    """Return list of alert kinds triggered by this update."""
    kinds = []
    explicit = (st.get("alert") or "").lower().strip()
    t, reason = ev["type"], ev["reason"]
    if explicit in ("enter", "exit", "stop", "rug", "pause", "recap"):
        kinds.append(explicit)
    else:
        if t in ("RUG", "DEV_SOLD", "LP_PULLED") or (t in ("EXIT", "SELL", "ALERT") and RUG_RE.search(reason)):
            kinds.append("rug")
        elif t == "STOP" or (t in ("EXIT", "SELL") and STOP_RE.search(reason)):
            kinds.append("stop")
        elif t in ("EXIT", "SELL"):
            kinds.append("exit")
        elif t in ("ENTER", "BUY"):
            kinds.append("enter")
        elif t == "RECAP":
            kinds.append("recap")
        if t == "PAUSE" and "pause" not in kinds:
            kinds.append("pause")
    if st["paused"] and not (prev or {}).get("paused") and "pause" not in kinds:
        kinds.append("pause")
    return kinds


# ----------------------------------------------------------------------------- storage
_db_lock = threading.Lock()


def db():
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with _db_lock, db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS sessions(
            id INTEGER PRIMARY KEY AUTOINCREMENT, started_at REAL, start_balance REAL);
        CREATE TABLE IF NOT EXISTS events(
            id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER, received_at REAL,
            state TEXT, last_event TEXT, balance REAL, alerts TEXT);
        CREATE INDEX IF NOT EXISTS ix_ev_sess ON events(session_id, id);
        """)


def current_session(con):
    row = con.execute("SELECT * FROM sessions ORDER BY id DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def new_session(con, start_balance=None):
    cur = con.execute("INSERT INTO sessions(started_at,start_balance) VALUES(?,?)", (time.time(), start_balance))
    return {"id": cur.lastrowid, "started_at": time.time(), "start_balance": start_balance}


def latest_event(con, sid):
    row = con.execute("SELECT * FROM events WHERE session_id=? ORDER BY id DESC LIMIT 1", (sid,)).fetchone()
    return dict(row) if row else None


init_db()

# ----------------------------------------------------------------------------- auth
def _given_token(header_names, allow_query):
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        yield auth[7:].strip()
    for h in header_names:
        v = request.headers.get(h)
        if v:
            yield v.strip()
    if allow_query:
        for q in ("key", "token"):
            v = request.args.get(q)
            if v:
                yield v.strip()


def _match(candidates, secrets):
    secrets = [s for s in secrets if s]
    for c in candidates:
        for s in secrets:
            if hmac.compare_digest(c.encode(), s.encode()):
                return True
    return False


def require_write():
    if not DASHBOARD_TOKEN:
        abort(503, "DASHBOARD_TOKEN is not set on the server")
    if not _match(_given_token(["X-Auth-Token"], allow_query=False), [DASHBOARD_TOKEN]):
        abort(401)


def require_read():
    # the write token also works for reading; the read token never works for writing
    if not (READ_TOKEN or DASHBOARD_TOKEN):
        abort(503, "READ_TOKEN is not set on the server")
    if not _match(_given_token(["X-Read-Token", "X-Auth-Token"], allow_query=True), [READ_TOKEN, DASHBOARD_TOKEN]):
        abort(401)


@app.errorhandler(401)
def _e401(e):
    return jsonify(error="unauthorized"), 401


@app.errorhandler(503)
def _e503(e):
    return jsonify(error=str(e.description)), 503


@app.errorhandler(413)
def _e413(e):
    return jsonify(error="payload too large"), 413


# ----------------------------------------------------------------------------- ntfy
_ntfy_q = queue.Queue(maxsize=500)
_ntfy_state = {"day": None, "sent": 0, "last_status": 0.0, "pending_status": None}
_ntfy_lock = threading.Lock()


def _budget_ok(is_alert):
    today = datetime.now(timezone.utc).date().isoformat()
    with _ntfy_lock:
        if _ntfy_state["day"] != today:
            _ntfy_state.update(day=today, sent=0)
        limit = NTFY_DAILY_LIMIT if is_alert else NTFY_DAILY_LIMIT - NTFY_ALERT_RESERVE
        if _ntfy_state["sent"] >= limit:
            return False
        _ntfy_state["sent"] += 1
        return True


def _ntfy_post(topic, title, body, priority=3, tags="", sequence_id=None, is_alert=False):
    if not topic:
        return
    if not _budget_ok(is_alert):
        log.warning("ntfy daily budget reached; skipped %s", "alert" if is_alert else "status")
        return
    headers = {"Priority": str(priority)}
    if tags:
        headers["Tags"] = tags
    if sequence_id:
        headers["X-Sequence-ID"] = sequence_id   # same id => Android replaces the notification in place
    if DASHBOARD_URL:
        headers["Click"] = DASHBOARD_URL + "/"
    if NTFY_TOKEN:
        headers["Authorization"] = "Bearer " + NTFY_TOKEN
    # ntfy accepts UTF-8 headers but 'requests' needs latin-1; encode title as RFC 2047 to be safe
    headers["Title"] = "=?UTF-8?B?" + __import__("base64").b64encode(title.encode()).decode() + "?="
    try:
        r = requests.post(f"{NTFY_SERVER}/{topic}", data=body.encode("utf-8"), headers=headers, timeout=10)
        if r.status_code >= 300:
            log.warning("ntfy returned %s", r.status_code)
    except requests.RequestException as ex:
        log.warning("ntfy error: %s", type(ex).__name__)


def _ntfy_worker():
    while True:
        try:
            job = _ntfy_q.get(timeout=5)
            _ntfy_post(**job)
        except queue.Empty:
            pass
        # flush a throttled status update when its time comes
        with _ntfy_lock:
            pend = _ntfy_state["pending_status"]
            due = pend and time.time() - _ntfy_state["last_status"] >= NTFY_STATUS_MIN_SECONDS
            if due:
                _ntfy_state["pending_status"] = None
                _ntfy_state["last_status"] = time.time()
        if due:
            _ntfy_post(**pend)


if NTFY_TOPIC:
    threading.Thread(target=_ntfy_worker, daemon=True).start()


def fmt_money(x):
    return f"${x:,.2f}"


def status_lines(st, start_bal):
    pl = st["balance"] - start_bal if start_bal else 0.0
    plp = (pl / start_bal * 100) if start_bal else 0.0
    dot = "⏸" if st["paused"] else ("🟢" if all(v == "active" for v in st["agents"].values()) else "🟡")
    title = f"{dot} {st['mode']} {fmt_money(st['balance'])} ({plp:+.1f}%)"
    if st["open_positions"]:
        pos = ", ".join(f"{p['coin']} {p['current_pl_pct']:+.1f}%" for p in st["open_positions"][:3])
    else:
        pos = "none"
    bots = " ".join(f"{n[0].upper()}{'✅' if v == 'active' else ('⚠️' if v in ('idle', 'paused', 'waiting') else '❌')}"
                    for n, v in st["agents"].items())
    wr = (st["wins"] / max(1, st["wins"] + st["losses"])) * 100
    body = (f"P/L {pl:+.2f} · DD {st['drawdown_pct']:.1f}% · {st['wins']}W/{st['losses']}L ({wr:.0f}%)\n"
            f"Open: {pos}\nBots: {bots}\nUpdated {datetime.now(timezone.utc).strftime('%H:%M UTC')}")
    if st["paused"]:
        body = "PAUSED – " + body
    return title, body


def queue_status(st, start_bal, urgent):
    if not NTFY_TOPIC:
        return
    title, body = status_lines(st, start_bal)
    job = dict(topic=NTFY_TOPIC, title=title, body=body, priority=2, tags="chart_with_upwards_trend",
               sequence_id=STATUS_SEQUENCE_ID, is_alert=False)
    with _ntfy_lock:
        if urgent or time.time() - _ntfy_state["last_status"] >= NTFY_STATUS_MIN_SECONDS:
            _ntfy_state["last_status"] = time.time()
            _ntfy_state["pending_status"] = None
            send_now = True
        else:
            _ntfy_state["pending_status"] = job
            send_now = False
    if send_now:
        try:
            _ntfy_q.put_nowait(job)
        except queue.Full:
            pass


ALERT_STYLE = {
    "enter": ("🟢 ENTERED", 4, "green_circle"),
    "exit": ("💰 EXITED", 4, "moneybag"),
    "stop": ("🛑 STOP HIT", 5, "octagonal_sign"),
    "rug": ("☠️ DEV SOLD / LP PULLED", 5, "skull,warning"),
    "pause": ("⏸ DRAWDOWN PAUSE", 5, "warning,rotating_light"),
    "recap": ("📒 SESSION RECAP", 3, "notebook"),
}


def queue_alert(kind, title_suffix, body):
    if not NTFY_ALERT_TOPIC:
        return
    t, prio, tags = ALERT_STYLE[kind]
    try:
        _ntfy_q.put_nowait(dict(topic=NTFY_ALERT_TOPIC, title=f"{t} {title_suffix}".strip(), body=body,
                                priority=prio, tags=tags, sequence_id=None, is_alert=True))
    except queue.Full:
        log.warning("ntfy queue full; alert dropped")


# ----------------------------------------------------------------------------- recap
def build_recap(con, sess):
    rows = con.execute("SELECT * FROM events WHERE session_id=? ORDER BY id", (sess["id"],)).fetchall()
    if not rows:
        return {"text": "No events this session yet."}
    last = json.loads(rows[-1]["state"])
    start = sess["start_balance"] or rows[0]["balance"]
    bal = last["balance"]
    peak = max(r["balance"] for r in rows)
    maxdd, hi = 0.0, rows[0]["balance"]
    exits = []
    for r in rows:
        hi = max(hi, r["balance"])
        if hi > 0:
            maxdd = max(maxdd, (hi - r["balance"]) / hi * 100)
        ev = parse_event(r["last_event"])
        if ev["type"] in ("EXIT", "SELL", "STOP") and ev["pl"] is not None:
            exits.append((ev["pl"], ev["coin"], ev["pl_raw"]))
    dur = time.time() - sess["started_at"]
    w, l = last["wins"], last["losses"]
    rec = {
        "duration_min": round(dur / 60),
        "start_balance": start, "end_balance": bal, "pl": round(bal - start, 4),
        "pl_pct": round((bal - start) / start * 100, 2) if start else 0,
        "trades": last["total_trades"], "wins": w, "losses": l,
        "win_rate": round(w / max(1, w + l) * 100, 1),
        "peak_equity": peak, "max_drawdown_pct": round(maxdd, 2),
        "best": max(exits)[1] + " " + max(exits)[2] if exits else "-",
        "worst": min(exits)[1] + " " + min(exits)[2] if exits else "-",
        "events": len(rows),
    }
    h, m = divmod(rec["duration_min"], 60)
    rec["text"] = (f"{last['mode']} session {h}h{m:02d}m\n"
                   f"{fmt_money(start)} → {fmt_money(bal)} ({rec['pl']:+.2f}, {rec['pl_pct']:+.1f}%)\n"
                   f"{rec['trades']} trades · {w}W/{l}L ({rec['win_rate']:.0f}%)\n"
                   f"Peak {fmt_money(peak)} · Max DD {rec['max_drawdown_pct']:.1f}%\n"
                   f"Best {rec['best']} · Worst {rec['worst']}")
    return rec


# ----------------------------------------------------------------------------- routes
@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/healthz")
def healthz():
    return jsonify(ok=True)  # public, contains no trading data


@app.post("/api/state")
def post_state():
    require_write()
    raw = request.get_json(silent=True)
    if not isinstance(raw, dict):
        return jsonify(error="body must be a JSON object"), 400
    st, redacted = normalize(raw)
    if redacted:
        log.warning("Stripped %d secret-looking field(s) from a state update (content not logged)", redacted)
    ev = parse_event(st["last_event"])
    with _db_lock, db() as con:
        sess = current_session(con)
        if not sess or (raw.get("new_session") is True):
            sb = _num(STARTING_BALANCE, 0) or st["balance"]
            sess = new_session(con, sb)
        if not sess["start_balance"]:
            sb = _num(STARTING_BALANCE, 0) or st["balance"]
            con.execute("UPDATE sessions SET start_balance=? WHERE id=?", (sb, sess["id"]))
            sess["start_balance"] = sb
        prev_row = latest_event(con, sess["id"])
        prev = json.loads(prev_row["state"]) if prev_row else None
        duplicate = bool(prev and prev.get("last_event") == st["last_event"]
                         and prev.get("updated_at") == st["updated_at"])
        kinds = [] if duplicate else classify_alerts(prev, st, ev)
        cur = con.execute(
            "INSERT INTO events(session_id,received_at,state,last_event,balance,alerts) VALUES(?,?,?,?,?,?)",
            (sess["id"], time.time(), json.dumps(st), st["last_event"], st["balance"], ",".join(kinds)))
        event_id = cur.lastrowid
        recap = build_recap(con, sess) if "recap" in kinds else None

    start_bal = sess["start_balance"]
    for k in kinds:
        coin = ev["coin"] if ev["coin"] not in ("", "-") else ""
        if k == "recap":
            queue_alert(k, "", recap["text"])
        elif k == "pause":
            queue_alert(k, "", f"Trading paused. Drawdown {st['drawdown_pct']:.1f}% · balance "
                               f"{fmt_money(st['balance'])} (peak {fmt_money(st['peak_equity'])})\n{ev['reason']}")
        else:
            body = f"{coin} · {ev['reason']}" + (f" · P/L {ev['pl_raw']}" if ev["pl_raw"] else "")
            body += f"\nBalance {fmt_money(st['balance'])} · {st['wins']}W/{st['losses']}L"
            queue_alert(k, coin, body)
    if not duplicate:
        queue_status(st, start_bal, urgent=bool(kinds))
    return jsonify(ok=True, event_id=event_id, session_id=sess["id"], alerts=kinds, redacted_fields=redacted)


@app.post("/api/recap")
def post_recap():
    """Ask the server to compute + push the session recap. Optional JSON {"text": "..."} overrides it."""
    require_write()
    body = request.get_json(silent=True) or {}
    with _db_lock, db() as con:
        sess = current_session(con)
        if not sess:
            return jsonify(error="no session yet"), 404
        rec = build_recap(con, sess)
    if isinstance(body, dict) and body.get("text"):
        c = [0]
        rec["text"] = _scrub_str(str(body["text"])[:1000], c)
    queue_alert("recap", "", rec["text"])
    return jsonify(ok=True, recap=rec)


@app.post("/api/test-notify")
def test_notify():
    """Send one test alert + refresh the lock-screen status (checks your ntfy setup)."""
    require_write()
    if not NTFY_TOPIC:
        return jsonify(ok=False, error="NTFY_TOPIC is not set"), 400
    queue_alert("recap", "test", "If you can read this, Night Desk alerts work. 🎉")
    with _db_lock, db() as con:
        sess = current_session(con)
        row = latest_event(con, sess["id"]) if sess else None
    if row:
        queue_status(json.loads(row["state"]), sess["start_balance"], urgent=True)
    return jsonify(ok=True)


@app.post("/api/session/new")
def post_new_session():
    """Start a fresh session (new equity curve + log). Old sessions stay in the database."""
    require_write()
    body = request.get_json(silent=True) or {}
    sb = _num(body.get("start_balance"), 0) or _num(STARTING_BALANCE, 0) or None
    with _db_lock, db() as con:
        s = new_session(con, sb)
    return jsonify(ok=True, session_id=s["id"])


NOISE_SQL = ("AND upper(last_event) NOT LIKE 'UPDATE%' AND upper(last_event) NOT LIKE 'TICK%' "
             "AND upper(last_event) NOT LIKE 'HEARTBEAT%' ")


def _log_rows(con, sid, limit, since_id=0, skip_noise=False):
    rows = con.execute(
        "SELECT id,received_at,last_event,balance,alerts FROM events WHERE session_id=? AND id>? "
        + (NOISE_SQL if skip_noise else "") + "ORDER BY id DESC LIMIT ?", (sid, since_id, limit)).fetchall()
    out = []
    for r in rows:
        ev = parse_event(r["last_event"])
        out.append({"id": r["id"], "t": r["received_at"], "event": r["last_event"], "type": ev["type"],
                    "coin": ev["coin"], "reason": ev["reason"], "pl": ev["pl_raw"], "pl_num": ev["pl"],
                    "balance": r["balance"], "alerts": [a for a in (r["alerts"] or "").split(",") if a]})
    return out


def _downsample(points, n=400):
    if len(points) <= n:
        return points
    step = len(points) / n
    res = [points[int(i * step)] for i in range(n)]
    res[-1] = points[-1]
    return res


@app.get("/api/state")
def get_state():
    require_read()
    with _db_lock, db() as con:
        sess = current_session(con)
        row = latest_event(con, sess["id"]) if sess else None
    if not row:
        return jsonify(state=None, start_balance=None, received_at=None)
    st = json.loads(row["state"])
    sb = sess["start_balance"] or st["balance"]
    pl = st["balance"] - sb
    return jsonify(state=st, start_balance=sb, pl=round(pl, 4),
                   pl_pct=round(pl / sb * 100, 2) if sb else 0,
                   received_at=row["received_at"], server_time=time.time(), session_started=sess["started_at"])


@app.get("/api/log")
def get_log():
    require_read()
    limit = max(1, min(1000, int(_num(request.args.get("limit"), 200))))
    since = int(_num(request.args.get("since_id"), 0))
    skip = request.args.get("all") not in ("1", "true")   # price ticks hidden unless ?all=1
    with _db_lock, db() as con:
        sess = current_session(con)
        rows = _log_rows(con, sess["id"], limit, since, skip_noise=skip) if sess else []
    return jsonify(log=rows)


@app.get("/api/dashboard")
def get_dashboard():
    """Everything the page needs in one call."""
    require_read()
    with _db_lock, db() as con:
        sess = current_session(con)
        if not sess:
            return jsonify(state=None, server_time=time.time())
        rows = con.execute("SELECT id,received_at,state,balance FROM events WHERE session_id=? ORDER BY id",
                           (sess["id"],)).fetchall()
        logrows = _log_rows(con, sess["id"], 150, skip_noise=True)
    if not rows:
        return jsonify(state=None, server_time=time.time())
    st = json.loads(rows[-1]["state"])
    sb = sess["start_balance"] or rows[0]["balance"]
    equity = _downsample([[r["received_at"], r["balance"]] for r in rows])

    # position chart: P/L% history of the open coin (or the most recently traded coin)
    coin = st["open_positions"][0]["coin"] if st["open_positions"] else None
    if not coin:
        for r in reversed(rows):
            e = parse_event(json.loads(r["state"])["last_event"])
            if e["type"] in ("ENTER", "BUY", "EXIT", "SELL", "STOP", "RUG") and e["coin"]:
                coin = e["coin"]
                break
    series, markers = [], []
    if coin:
        # walk back to the last ENTER of this coin
        start_idx = 0
        for i in range(len(rows) - 1, -1, -1):
            e = parse_event(json.loads(rows[i]["state"])["last_event"])
            if e["coin"] == coin and e["type"] in ("ENTER", "BUY"):
                start_idx = i
                break
        for r in rows[start_idx:]:
            s = json.loads(r["state"])
            e = parse_event(s["last_event"])
            p = next((x for x in s["open_positions"] if x["coin"] == coin), None)
            if p:
                series.append([r["received_at"], p["current_pl_pct"]])
            elif e["coin"] == coin and e["type"] in ("EXIT", "SELL", "STOP", "RUG") and e["pl"] is not None:
                series.append([r["received_at"], e["pl"]])
            if e["coin"] == coin and e["type"] in ("ENTER", "BUY"):
                markers.append({"t": r["received_at"], "kind": "buy", "pl": 0})
            if e["coin"] == coin and e["type"] in ("EXIT", "SELL", "STOP", "RUG"):
                markers.append({"t": r["received_at"], "kind": "sell", "pl": e["pl"] or 0})
                if not p:
                    break
    pos = next((x for x in st["open_positions"] if x["coin"] == coin), None)
    return jsonify(
        state=st, start_balance=sb, pl=round(st["balance"] - sb, 4),
        pl_pct=round((st["balance"] - sb) / sb * 100, 2) if sb else 0,
        multiple=round(st["balance"] / sb, 3) if sb else None,
        received_at=rows[-1]["received_at"], server_time=time.time(), session_started=sess["started_at"],
        equity=equity, log=logrows, last=parse_event(st["last_event"]),
        position={"coin": coin, "open": bool(pos), "entry": pos["entry"] if pos else None,
                  "series": _downsample(series, 300), "markers": markers[-20:]},
    )


@app.get("/api/export")
def export():
    """Download the full current-session log as JSON (handy because free hosting disks are temporary)."""
    require_read()
    with _db_lock, db() as con:
        sess = current_session(con)
        rows = con.execute("SELECT received_at,state FROM events WHERE session_id=? ORDER BY id",
                           (sess["id"] if sess else -1,)).fetchall()
    data = [{"received_at": r["received_at"], "state": json.loads(r["state"])} for r in rows]
    resp = jsonify(session=sess, events=data)
    resp.headers["Content-Disposition"] = "attachment; filename=nightdesk-session.json"
    return resp


@app.after_request
def headers(resp):
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


if __name__ == "__main__":
    if not DASHBOARD_TOKEN:
        log.warning("DASHBOARD_TOKEN not set – POSTs will be refused")
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), threaded=True)
