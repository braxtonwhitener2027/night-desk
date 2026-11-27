// Variables used by Scriptable.
// icon-color: deep-green; icon-glyph: moon;
// ─────────────────────────────────────────────────────────────
//  Night Desk – iPhone widget for your Solana bot dashboard
//  Works on: Lock Screen (rectangular, inline, circular)
//            Home Screen (small, medium, large)
//  Paste this whole file into a new Scriptable script.
// ─────────────────────────────────────────────────────────────

// 1) EDIT THESE TWO LINES ─────────────────────────────────────
const DASHBOARD_URL = "https://YOUR-APP.onrender.com"   // no slash at the end
const READ_TOKEN    = "PASTE_YOUR_READ_TOKEN_HERE"      // the READ token – never the write token, never a wallet key
// ─────────────────────────────────────────────────────────────

const STALE_MIN = 10   // show a warning if no update for this many minutes
const C = {
  bg: new Color("#0b0f14"), text: new Color("#e8edf3"), muted: new Color("#8a96a8"),
  green: new Color("#22c55e"), red: new Color("#ef4444"), yellow: new Color("#f5b83d"), blue: new Color("#60a5fa"),
}

async function fetchState() {
  const req = new Request(DASHBOARD_URL + "/api/state")
  req.headers = { "X-Read-Token": READ_TOKEN }
  req.timeoutInterval = 25
  try {
    const d = await req.loadJSON()
    if (req.response && req.response.statusCode === 401) return { error: "Wrong READ_TOKEN" }
    if (!d || !d.state) return { error: "No data yet" }
    return d
  } catch (e) {
    return { error: "Can't reach server" }
  }
}

const money = v => "$" + Number(v).toFixed(2)
const pct = v => (v > 0 ? "+" : "") + Number(v).toFixed(1) + "%"
const plColor = v => (v >= 0 ? C.green : C.red)
function botsLine(agents) {
  const n = Object.values(agents).filter(v => v === "active").length
  return `${n}/4 bots`
}
function botsDots(agents) {
  return ["researcher", "analyst", "executer", "journalist"].map(k => {
    const s = (agents[k] || "").toLowerCase()
    return s === "active" ? "●" : (["idle", "paused", "waiting"].includes(s) ? "◐" : "○")
  }).join("")
}
function posLine(st) {
  if (!st.open_positions || !st.open_positions.length) return "flat"
  const p = st.open_positions[0]
  return `${p.coin} ${pct(p.current_pl_pct)}` + (st.open_positions.length > 1 ? ` +${st.open_positions.length - 1}` : "")
}
function ageMin(d) { return (d.server_time - d.received_at) / 60 }

function addText(stack, txt, size, color, weight = "regular") {
  const t = stack.addText(txt)
  t.font = weight === "bold" ? Font.boldRoundedSystemFont(size) : (weight === "semibold" ? Font.semiboldSystemFont(size) : Font.systemFont(size))
  if (color) t.textColor = color
  t.lineLimit = 1
  t.minimumScaleFactor = 0.6
  return t
}

async function build(d) {
  const fam = config.widgetFamily || "medium"
  const w = new ListWidget()
  w.url = DASHBOARD_URL + "/"          // tap opens the full dashboard
  w.refreshAfterDate = new Date(Date.now() + 5 * 60 * 1000)  // iOS decides the real timing (usually 5-15 min)

  // ── error state
  if (d.error) {
    if (fam === "accessoryInline") { w.addText("🌙 " + d.error); return w }
    if (!fam.startsWith("accessory")) w.backgroundColor = C.bg
    addText(w, "🌙 Night Desk", 12, fam.startsWith("accessory") ? null : C.muted, "semibold")
    addText(w, d.error, 13, fam.startsWith("accessory") ? null : C.red)
    return w
  }

  const st = d.state, stale = ageMin(d) > STALE_MIN
  const flag = st.paused ? "⏸ " : (stale ? "⚠️ " : "")

  // ── LOCK SCREEN: one line next to the clock
  if (fam === "accessoryInline") {
    w.addText(`${flag}${money(st.balance)} ${pct(d.pl_pct)} · ${posLine(st)}`)
    return w
  }
  // ── LOCK SCREEN: small circle
  if (fam === "accessoryCircular") {
    w.addAccessoryWidgetBackground = true
    const s = w.addStack(); s.layoutVertically(); s.centerAlignContent()
    addText(s, st.paused ? "⏸" : "SOL", 9, null, "semibold").centerAlignText()
    addText(s, pct(d.pl_pct), 12, null, "bold").centerAlignText()
    return w
  }
  // ── LOCK SCREEN: rectangle (the main one)
  if (fam === "accessoryRectangular") {
    const top = w.addStack(); top.centerAlignContent()
    addText(top, `${flag}${money(st.balance)}`, 17, null, "bold")
    top.addSpacer(4)
    addText(top, pct(d.pl_pct), 13, null, "semibold")
    addText(w, `${st.mode} · ${posLine(st)}`, 12)
    addText(w, `${botsDots(st.agents)} ${botsLine(st.agents)} · ${st.wins}W/${st.losses}L`, 11)
    return w
  }

  // ── HOME SCREEN (small / medium / large)
  w.backgroundColor = C.bg
  w.setPadding(12, 14, 12, 14)
  const head = w.addStack(); head.centerAlignContent()
  addText(head, "🌙 Night Desk", 11, C.muted, "semibold")
  head.addSpacer()
  addText(head, st.paused ? "PAUSED" : st.mode, 10, st.paused ? C.yellow : (st.mode === "LIVE" ? C.red : C.blue), "bold")
  w.addSpacer(4)
  addText(w, money(st.balance), fam === "small" ? 26 : 32, C.text, "bold")
  addText(w, `${pct(d.pl_pct)}  (${d.pl >= 0 ? "+" : "-"}$${Math.abs(d.pl).toFixed(2)})`, 13, plColor(d.pl), "semibold")
  w.addSpacer(6)
  const p = st.open_positions && st.open_positions[0]
  const ps = w.addStack()
  addText(ps, p ? p.coin + " " : "No open position", 13, C.text, "semibold")
  if (p) addText(ps, pct(p.current_pl_pct), 13, plColor(p.current_pl_pct), "semibold")
  if (fam !== "small") {
    addText(w, `DD ${Number(st.drawdown_pct).toFixed(1)}% · ${st.wins}W/${st.losses}L · ${st.total_trades} trades`, 11, C.muted)
  }
  w.addSpacer()
  const bots = w.addStack(); bots.centerAlignContent()
  ;[["R", "researcher"], ["A", "analyst"], ["E", "executer"], ["J", "journalist"]].forEach(([l, k]) => {
    const s = (st.agents[k] || "").toLowerCase()
    const col = s === "active" ? C.green : (["idle", "paused", "waiting"].includes(s) ? C.yellow : C.red)
    addText(bots, "● ", 10, col); addText(bots, l + "  ", 10, C.muted, "semibold")
  })
  bots.addSpacer()
  const age = ageMin(d)
  addText(bots, stale ? `⚠️ ${Math.round(age)}m` : `${Math.max(0, Math.round(age))}m ago`, 9, stale ? C.red : C.muted)
  if (fam === "large" && st.last_event) {
    w.addSpacer(6)
    addText(w, st.last_event, 11, C.muted)
  }
  return w
}

const data = await fetchState()
const widget = await build(data)
if (config.runsInWidget || config.runsInAccessoryWidget) {
  Script.setWidget(widget)
} else {
  // running inside the Scriptable app: show a preview
  await widget.presentMedium()
}
Script.complete()
