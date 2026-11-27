# 🌙 Night Desk – live dashboard for your 4-bot Solana meme-coin system

Researcher → Analyst → Executer → Journalist. The **Journalist** posts its state here after every event;
you watch it on a phone-friendly dark dashboard, a lock-screen widget (iPhone) or a lock-screen
notification (Android), and you get push alerts for the moments that matter.

> 🔐 **This dashboard never needs your wallet.** Never put a private key, seed phrase, or keypair file in
> this project, its settings, or anything the Journalist sends. The server also strips anything that looks
> like one before saving.

👉 **Setting it up for the first time? Read [SETUP.md](SETUP.md).** It's step by step, no coding needed.

## What's in the folder

| File | What it is |
|---|---|
| `app.py` | The server (Python/Flask). Receives state, stores the log, serves the page, sends ntfy pushes |
| `static/index.html` | The dashboard page (dark theme, refreshes every 5 s) |
| `iphone/NightDesk-widget.js` | Scriptable script for iPhone lock-screen and home-screen widgets |
| `journalist_client.py` | Copy-paste helper your Journalist bot uses to send its state |
| `simulate.py` | Sends a fake trading session so you can test everything |
| `requirements.txt`, `Procfile`, `render.yaml`, `railway.json`, `.python-version` | Hosting files (Render / Railway) |
| `.env.example` | List of settings (for local testing) |
| `screenshot.png`, `screenshot-desktop.png` | What the page looks like (from the simulator) |

## Settings (environment variables)

| Name | Needed? | What it does |
|---|---|---|
| `DASHBOARD_TOKEN` | **yes** | Secret the **Journalist** uses to send updates (write access) |
| `READ_TOKEN` | **yes** | Secret your **page / widget** uses to read. Can't be used to write |
| `NTFY_TOPIC` | for push | Your private ntfy topic name, e.g. `nightdesk-7f3k9q2m4x8v` (make it random) |
| `NTFY_TOKEN` | optional | ntfy access token (`tk_...`) if you made a free ntfy.sh account (recommended, see caveats) |
| `NTFY_ALERT_TOPIC` | optional | Put alerts on a different topic than the lock-screen status (default: same topic) |
| `NTFY_SERVER` | optional | Default `https://ntfy.sh` |
| `DASHBOARD_URL` | optional | Your app's address; makes notifications open the dashboard when tapped |
| `STARTING_BALANCE` | optional | e.g. `70`. Otherwise the first balance received counts as the start |
| `NTFY_STATUS_MIN_SECONDS` | optional | Minimum seconds between lock-screen status refreshes (default 60; trades refresh at once) |
| `NTFY_DAILY_LIMIT` / `NTFY_ALERT_RESERVE` | optional | Daily push budget (default 250) and how many to keep for alerts (default 50) |
| `DATA_DIR` | optional | Where the SQLite log lives (default `./data`; on Railway use a volume such as `/data`) |

## API

Every write needs `Authorization: Bearer <DASHBOARD_TOKEN>` (or the `X-Auth-Token` header).
Every read needs the read token (or the write token) as `X-Read-Token: <READ_TOKEN>`, `Authorization: Bearer …`, or `?key=<READ_TOKEN>`.

| Method | Path | |
|---|---|---|
| POST | `/api/state` | The Journalist's state JSON (below). Returns `{ok, event_id, alerts:[…], redacted_fields}` |
| POST | `/api/recap` | Build + push the session recap. Optional `{"text": "..."}` to send your own |
| POST | `/api/session/new` | Start a fresh session (new equity curve/log). Optional `{"start_balance": 70}` |
| POST | `/api/test-notify` | Send a test push to check ntfy |
| GET | `/api/state` | Latest state + `pl`, `pl_pct`, `start_balance` (used by the iPhone widget) |
| GET | `/api/log?limit=200` | Session log, newest first (price ticks hidden; add `&all=1` to include them) |
| GET | `/api/dashboard` | Everything the page needs in one call |
| GET | `/api/export` | Download the whole session log as JSON (save it before a redeploy) |
| GET | `/healthz` | Public "I'm alive" check (no trading data) for uptime pingers |

### State JSON (send after every event)

```json
{
  "mode": "PAPER",
  "balance": 70.00, "peak_equity": 70.00, "drawdown_pct": 0,
  "wins": 0, "losses": 0, "total_trades": 0,
  "open_positions": [{"coin": "BONK", "entry": 0.0000231, "current_pl_pct": 4.2}],
  "agents": {"researcher": "active", "analyst": "active", "executer": "active", "journalist": "active"},
  "last_event": "ENTER | BONK | vol spike 4.2x | 0",
  "paused": false,
  "updated_at": "2026-11-27T19:45:00Z"
}
```
Optional extras: `"alert": "enter|exit|stop|rug|pause|recap"` forces a specific alert;
`"active_agent": "analyst"` highlights that bot in the Agent orbit.
Agent status words: `active` = green, `idle`/`paused`/`waiting` = yellow, anything else (e.g. `down`, `error`) = red.

### `last_event` strings → what happens

Format: `TYPE | coin | reason | P/L`

| Send this | Log badge | Push alert |
|---|---|---|
| `ENTER \| BONK \| vol spike score 88 \| 0` | BUY | 🟢 ENTERED (high) |
| `EXIT \| BONK \| take profit \| +24.0%` | SELL | 💰 EXITED (high) |
| `EXIT \| WIF \| stop loss hit \| -8.0%` (reason contains **stop**) or `STOP \| WIF \| … \| -8%` | STOP | 🛑 STOP HIT (urgent) |
| `EXIT \| XYZ \| dev sold \| -40%`, `… \| LP pulled \| …`, `… \| rug \| …`, or `RUG \| XYZ \| … \| …` | RUG | ☠️ DEV SOLD / LP PULLED (urgent) |
| `PAUSE \| - \| drawdown limit 15% hit \| 0` **or** `paused` changes false → true | PAUSE | ⏸ DRAWDOWN PAUSE (urgent) |
| `RECAP \| - \| session end \| +23.6%` or POST `/api/recap` | RECAP | 📒 SESSION RECAP (computed from the log) |
| `FILTERED \| ABC \| low liquidity \| 0` / `SKIP \| … ` | FILTERED / SKIP | none |
| `UPDATE \| BONK \| price tick \| +5.1%` | (hidden from log, feeds charts) | none |

The same `last_event` + `updated_at` sent twice is treated as a duplicate, so you don't get two alerts.
Alert words are matched case-insensitively.
