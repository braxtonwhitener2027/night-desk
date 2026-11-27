# Night Desk setup guide (no coding needed)

You'll set up three things:

1. **The dashboard server.** It runs free on the internet (Render) and your Journalist bot sends it updates.
2. **Your phone.** The dashboard page, plus a lock-screen view: the **ntfy** app on Android or the **Scriptable** widget on iPhone.
3. **The Journalist.** Two settings and a few lines of code that tell it where to send updates.

Total time: about 20–30 minutes. Everything is free.

---

## ⚠️ Read this first: keep your wallet out of it

- The dashboard only shows numbers. It **never** needs your wallet.
- **Never** paste a private key, seed phrase / recovery words, or a keypair file into: this project, Render or Railway settings, ntfy, Scriptable, or anything the Journalist sends to the dashboard.
- The only secrets here are two passwords that are made up just for the dashboard (`DASHBOARD_TOKEN` and `READ_TOKEN`). If one ever leaks, just change it. Your money is not at risk.
- As a safety net, the server deletes anything that looks like a key or seed phrase before saving it.

---

## Step 1. Make up your private notification name (ntfy "topic")

Anyone who knows your topic name can read your notifications, so treat it like a password.

- Make one like this: `nightdesk-` followed by 16 random letters and numbers, e.g. `nightdesk-q7m2x9k4v8p3t6w1`
  (mash the keyboard; don't reuse the example).
- Write it down. You'll need it in Step 3 and Step 6.

## Step 2. Put the files on GitHub (free)

1. Go to **github.com** and sign up (free).
2. Click **+** (top right) → **New repository**. Name: `night-desk`. Choose **Private**. Click **Create repository**.
3. On the new page, click **uploading an existing file**.
4. Unzip `solana-dashboard.zip` on your computer. Open the `solana-dashboard` folder, select **everything inside it**
   (`app.py`, `static`, `iphone`, `render.yaml`, …), and drag it into the GitHub page.
   *Hidden files like `.python-version` might not upload. That's fine.*
5. Click **Commit changes**.

## Step 3. Deploy on Render (free)

1. Go to **render.com** → **Get Started** → **Sign up with GitHub** and allow access to the `night-desk` repo.
2. In Render, click **New +** → **Blueprint**. Pick the `night-desk` repo. Render reads `render.yaml` and
   sets up a free web service called **solana-bot-dashboard**.
3. It asks for a few values:
   - `NTFY_TOPIC`: your topic name from Step 1 (if you'll only use the iPhone widget you can leave it blank).
   - `NTFY_TOKEN`, `DASHBOARD_URL`, `STARTING_BALANCE`: you can leave these blank for now (`STARTING_BALANCE` = e.g. `70`).
   - `DASHBOARD_TOKEN` and `READ_TOKEN` are **made for you automatically** (long random passwords).
4. Click **Apply** / **Deploy**. Wait 2–4 minutes until it says **Live**.
5. At the top of the service page you'll see your address, like `https://solana-bot-dashboard-xxxx.onrender.com`. Copy it.
6. Open **Environment** (left menu). Click the eye icon to reveal and copy:
   - `DASHBOARD_TOKEN`: give this **only to the Journalist bot**.
   - `READ_TOKEN`: use this on **your phone**.
7. *(Nice to have)* Still in **Environment**, set `DASHBOARD_URL` to your address from step 5 so that tapping
   a notification opens the dashboard. Click **Save changes** (Render redeploys in a minute).

> If you'd rather click through it by hand: **New +** → **Web Service** → pick the repo → Language **Python 3**,
> Build command `pip install -r requirements.txt`, Start command
> `gunicorn app:app --workers 1 --threads 8 --timeout 60 --bind 0.0.0.0:$PORT`, Instance type **Free**, then add the
> environment variables yourself. Make each token a 32+ character random password (from a password manager).

## Step 4. Open the dashboard on your phone

1. On your phone, open: `https://YOUR-ADDRESS.onrender.com/?key=YOUR_READ_TOKEN`
   The token is saved on the phone and then hidden from the address bar. After this you can just open `https://YOUR-ADDRESS.onrender.com`.
   (You can also open the plain address and paste the token into the box.)
2. Put it on your home screen:
   - **iPhone (Safari):** Share button → **Add to Home Screen**.
   - **Android (Chrome):** ⋮ menu → **Add to Home screen**.
3. It'll say "Waiting for the Journalist…" until the first update arrives. Step 5 (or the test in Step 8) fixes that.

## Step 5. Connect the Journalist bot

Wherever your Journalist bot runs, add two settings (environment variables):

```
DASHBOARD_URL   = https://YOUR-ADDRESS.onrender.com
DASHBOARD_TOKEN = (the DASHBOARD_TOKEN from Render)
```

Copy `journalist_client.py` next to the Journalist's code. Then, after **every** event, the Journalist does:

```python
from journalist_client import post_state, post_recap, event

post_state({
    "mode": "PAPER",
    "balance": 72.40, "peak_equity": 74.10, "drawdown_pct": 2.3,
    "wins": 3, "losses": 1, "total_trades": 4,
    "open_positions": [{"coin": "BONK", "entry": 0.0000231, "current_pl_pct": 5.2}],
    "agents": {"researcher": "active", "analyst": "active", "executer": "active", "journalist": "active"},
    "last_event": event("ENTER", "BONK", "vol spike score 88", "0"),
    "paused": False,
})

# at the end of the session:
post_recap()
```

`post_state` never crashes your bot. If the dashboard is down, it prints a warning and moves on.

**Which words trigger which alert** (the `last_event` text, format `TYPE | coin | reason | P/L`):

| Journalist sends | You get |
|---|---|
| `ENTER \| BONK \| why \| 0` | 🟢 Trade entered |
| `EXIT \| BONK \| take profit \| +24%` | 💰 Trade exited |
| `EXIT \| WIF \| stop loss hit \| -8%` (reason contains "stop") | 🛑 Stop hit |
| `EXIT \| XYZ \| dev sold \| -40%` or `… LP pulled …` or `… rug …` | ☠️ Dev sold / LP pulled |
| `PAUSE \| - \| drawdown limit hit \| 0`, or `"paused": true` | ⏸ Drawdown pause |
| `RECAP \| - \| session end \| +12%`, or `post_recap()` | 📒 Session recap with stats |
| `FILTERED \| ABC \| low liquidity \| 0` | Shows in the log only (no buzz) |
| `UPDATE \| BONK \| price tick \| +5%` | Updates the charts only |

**Not using Python?** Any language works. It's one web request:

```bash
curl -X POST https://YOUR-ADDRESS.onrender.com/api/state \
  -H "Authorization: Bearer YOUR_DASHBOARD_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"mode":"PAPER","balance":70,"peak_equity":70,"drawdown_pct":0,"wins":0,"losses":0,"total_trades":0,"open_positions":[],"agents":{"researcher":"active","analyst":"active","executer":"active","journalist":"active"},"last_event":"INFO | - | journalist online | 0","paused":false}'
```

## Step 6. Android: lock-screen status + alerts with ntfy

1. Install **ntfy** from the Google Play Store (or F-Droid).
2. Open it → **+** → Topic name: your topic from Step 1. Leave "Use another server" **off** (it uses ntfy.sh). Tap **Subscribe**.
3. You'll get two kinds of notifications:
   - **One status card** (balance, P/L %, open position, bot lights). It **updates in place** instead of
     piling up, so it's always the latest. It's quiet (low priority, no sound).
   - **Alerts** (entered, exited, stop hit, dev sold/LP pulled, drawdown pause, recap). They're loud, high or urgent priority.
4. To make sure it shows on the lock screen: Android **Settings → Notifications → Lock screen → Show all notification content**
   (wording varies by phone). In ntfy, tap your topic → ⋮ → **Settings** and turn on **Instant delivery** if alerts arrive late.
5. Test it from a computer (replace the address and token):
   ```bash
   curl -X POST https://YOUR-ADDRESS.onrender.com/api/test-notify -H "Authorization: Bearer YOUR_DASHBOARD_TOKEN"
   ```
   Or just run the simulator in Step 8.

> **Optional:** if you'd like alerts and the status card in separate channels (for example, mute the status but keep
> alerts loud), set `NTFY_ALERT_TOPIC` in Render to a second random topic name and subscribe to both.

## Step 7. iPhone: lock-screen widget with Scriptable

1. Install **Scriptable** (free) from the App Store.
2. Open Scriptable → **+** (new script). Open `iphone/NightDesk-widget.js` from the zip (or from GitHub, then tap **Raw**),
   copy everything, and paste it in.
3. Edit the two lines at the top:
   ```js
   const DASHBOARD_URL = "https://YOUR-ADDRESS.onrender.com"
   const READ_TOKEN    = "your READ_TOKEN"      // the READ token, NOT the Journalist's token
   ```
4. Tap the title at the top to rename it **Night Desk**. Tap ▶︎ to preview. You should see your balance.
5. **Lock screen:** lock the phone, long-press the lock screen → **Customize** → **Lock Screen** → tap the widget
   row under the clock → choose **Scriptable** → pick the **rectangle** size (or the one-line one above the clock).
   Tap the new widget → **Script: Night Desk** → **When Interacting: Open URL** (opens your dashboard). Tap **Done**.
   - Rectangle shows: balance, P/L %, mode + open position, bot lights (●●●●) and W/L.
   - One-line (above the clock) shows: balance, P/L %, open position.
6. **Home screen (optional):** long-press home screen → **+** → Scriptable → small or medium → tap it → choose Night Desk.
7. **Alerts on iPhone:** install the **ntfy** iPhone app and subscribe to your topic like in Step 6.
   *(iPhone widgets refresh when iOS lets them, usually every 5–15 minutes. For the instant view, open the dashboard.)*

## Step 8. Test everything with the simulator

On a computer with Python 3 installed (Mac: already there or from python.org; Windows: python.org, and tick "Add to PATH"):

1. Open Terminal (Mac) or Command Prompt (Windows) inside the unzipped `solana-dashboard` folder.
2. Run:
   ```bash
   python simulate.py --url https://YOUR-ADDRESS.onrender.com --token YOUR_DASHBOARD_TOKEN
   ```
   (Mac may need `python3` instead of `python`.)
3. Over about a minute it plays a fake **PAPER** session: filtered coins, a win, a stop-loss, a big win, a
   "dev sold / LP pulled" rug, another stop, then a drawdown pause and the recap. Watch the dashboard, the widget and the alerts.
4. To start clean afterwards (real session):
   ```bash
   curl -X POST https://YOUR-ADDRESS.onrender.com/api/session/new -H "Authorization: Bearer YOUR_DASHBOARD_TOKEN"
   ```
   (The Journalist can call `new_session()` from `journalist_client.py` at the start of each session.)

---

## Good to know (free-tier facts)

**Render's free plan goes to sleep.** After 15 minutes with no visits, it sleeps. The next visit wakes it in about a minute.
- While your bots are trading, the Journalist's updates keep it awake.
- `journalist_client.py` retries with a long wait, so the first update after a sleep still gets through.
- If you want it always awake, add a free monitor at **uptimerobot.com** (HTTP monitor, every 5 minutes) pointing at
  `https://YOUR-ADDRESS.onrender.com/healthz`. Render gives 750 free hours a month, enough for one service running all the time.

**Render's free plan forgets the log.** The disk is temporary. Each sleep, restart or redeploy wipes the saved log and equity curve.
- The **current** state comes back on the Journalist's next update, because it sends the full state every time.
- The history (log and chart) starts over. To keep a session, open
  `https://YOUR-ADDRESS.onrender.com/api/export?key=YOUR_READ_TOKEN` before a redeploy and save the file,
  or use the UptimeRobot pinger so it doesn't sleep.
- If you want history that survives restarts, use **Railway** (below) with a volume.

**ntfy.sh free limits.** Without an account, ntfy.sh allows **250 messages a day per internet address**, and on Render that address can be shared
with other apps. Status updates are capped at one per minute (trades update at once), and the server stops status updates
first so that **50 a day are always kept for alerts**. For a more reliable setup, make a free account on **ntfy.sh**, create an
**access token** (Account → Access tokens) and paste it into Render as `NTFY_TOKEN`.

---

## Alternative: Railway (log survives restarts)

Railway's Free plan is $0 with a small monthly usage credit ($1/month at the time of writing; new accounts get a 30-day trial).
It sleeps when idle and wakes on the next request. It can keep a small **volume**, so your log survives restarts.

1. Sign up at **railway.com** with GitHub.
2. **New Project** → **Deploy from GitHub repo** → pick `night-desk`. It uses `railway.json` automatically.
3. Open the service → **Variables** → add `DASHBOARD_TOKEN`, `READ_TOKEN` (long random passwords from a password manager;
   Railway can also generate one if you type `${{secret(32)}}` as the value), `NTFY_TOPIC`, and **`DATA_DIR` = `/data`**.
4. Right-click the service (or **+ New**) → **Volume** → mount path **`/data`**.
5. **Settings → Networking → Generate Domain**. That's your address. Continue from **Step 4** above.

## Cloudflare?

Cloudflare Workers is free and fast, but it needs this server rewritten in JavaScript with Cloudflare's own storage (KV or D1).
It's more work, so start with Render or Railway.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Page asks for a token again / "Wrong token" | Use **READ_TOKEN** (copy it again from Render → Environment, with no spaces) |
| Journalist gets `401` | It must use **DASHBOARD_TOKEN** as `Authorization: Bearer …` |
| Server returns `503 DASHBOARD_TOKEN is not set` | Add the variable in Render → Environment |
| Red "No update from the Journalist" banner | The Journalist stopped sending for 3+ minutes. Check the bots |
| First load takes about a minute | Render was asleep (see above) |
| No ntfy notifications | Check that `NTFY_TOPIC` in Render matches the app *exactly*. Run the `test-notify` command. Check Render → Logs for "ntfy" |
| Status card stopped updating late at night | You hit the daily ntfy limit. Add `NTFY_TOKEN` or raise `NTFY_STATUS_MIN_SECONDS` (e.g. `300`) |
| Widget says "Can't reach server" | Check `DASHBOARD_URL` in the script (https, no slash at the end). Open the dashboard once to wake the server |
| Log is empty after a while | Render free restarted (temporary disk). See "Good to know" |

Changing a token: edit it in Render → Environment → Save, then update it in the Journalist (write token) or on your phone/widget (read token).
