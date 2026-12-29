/* Stockway live scanner pages (plugs into app.js: PAGES, api, post, esc, toast, main, C, plotLayout, plotCfg) */
"use strict";

const L = {
  snap: null, alerts: [], lastId: 0, primed: false, timer: null, pageTimer: null,
  scanner: [], sort: { key: "heat", dir: -1 }, filter: "all", q: "",
  sevFilter: 1, sym: null, expiry: null, chainAt: 0,
};
const LS = {
  get(k, d) { try { const v = localStorage.getItem("sw." + k); return v == null ? d : JSON.parse(v); } catch (_) { return d; } },
  set(k, v) { try { localStorage.setItem("sw." + k, JSON.stringify(v)); } catch (_) {} },
};
L.sevFilter = LS.get("sevFilter2", 0);

/* ---------------- formatting (live values are already in %) */
const fp = (v, d = 2) => (v == null || isNaN(v) ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(d)}%`);
const fpc = (v, d = 2) => (v == null || isNaN(v) ? `<span class="muted">–</span>` : `<span class="${v > 0 ? "up" : v < 0 ? "down" : ""}">${fp(v, d)}</span>`);
const fx = (v, d = 2) => {
  if (v == null || isNaN(v)) return "–";
  return Math.abs(v) >= 1000 ? v.toLocaleString("en-IN", { maximumFractionDigits: 1 }) : v.toFixed(d);
};
const fk = (v) => (v == null || isNaN(v) ? "–" : Number.isInteger(v) ? v.toLocaleString("en-IN") : v.toLocaleString("en-IN", { maximumFractionDigits: 2 }));
const compact = (v) => {
  if (v == null || isNaN(v)) return "–";
  const a = Math.abs(v), s = v < 0 ? "-" : "";
  if (a >= 1e7) return `${s}${(a / 1e7).toFixed(2)} Cr`;
  if (a >= 1e5) return `${s}${(a / 1e5).toFixed(2)} L`;
  if (a >= 1e3) return `${s}${(a / 1e3).toFixed(1)}K`;
  return `${s}${Math.round(a)}`;
};
const rupees = (v) => (v == null || isNaN(v) ? "–" : `${v < 0 ? "-" : ""}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}`);
const hms = (ts) => new Date(ts * 1000).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });
const hm = (ts) => new Date(ts * 1000).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });
/* 2.38: when a block's data was fetched, and whether its market is trading now (rules/market_hours.json) */
const clockTs = (ts) => ts ? new Date(ts * 1000).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }) : "";
const pxTime = (m) => { const t = m && (m.px_ts || (m.ltt ? m.ltt / 1000 : m.t)); return t ? `<small class="asof" title="Time of this price (exchange trade time when known)">${clockTs(t)}</small>` : ""; };
const asOf = (ts, what = "Data fetched at") => ts ? `<small class="asof" title="${esc(what)}">⟳ ${clockTs(ts)}</small>` : "";
const mkPill = (m) => !m ? "" : `<span class="mk ${m.open && !m.stale ? "mk-open" : (m.label === "Break" || m.stale) ? "mk-pause" : "mk-closed"}" title="${esc((m.session || "") + " market: " + m.label)}">${esc(m.label)}</span>`;
const arrow = (d) => (d === "up" ? `<span class="up" aria-label="up">▲</span>` : d === "down" ? `<span class="down" aria-label="down">▼</span>` : `<span class="amber" aria-label="watch">●</span>`);
const SEV = { 1: "Watch", 2: "Important", 3: "Act now" };
const KIND = { manual: "By hand", opening_volume: "Opening volume", range_sell: "Range-day sell (Lab)", expiry_sell: "Expiry-day sell (paper)", router: "Day Router (paper)",
  sharp_move: "Sharp move", orb: "Opening-range breakout", day_high: "New day high", day_low: "New day low",
  vwap_cross: "VWAP cross", volume_surge: "Volume surge", oi_buildup: "Futures OI buildup", unusual_options: "Unusual options",
  oi_wall: "OI wall shift", pcr_shift: "PCR shift", iv_spike: "IV spike", beyond_priced: "Bigger than priced",
  vix_jump: "VIX jump", vix_drop: "VIX drop", news: "News", order_flow: "Order flow", absorption: "Absorption",
  gamma_flip: "Gamma flip", big_print: "Big trade", filing: "Company filing", macro: "Global / macro",
  setup_ema_pullback: "Setup: EMA pullback", setup_vwap_reclaim: "Setup: VWAP reclaim", setup_cpr_breakout: "Setup: CPR breakout",
  setup_pdh_break: "Setup: prev-day break", setup_wall_fade: "Setup: OI wall rejection",
  pattern_double_top: "Pattern: double top", pattern_double_bottom: "Pattern: double bottom", pattern_head_shoulders: "Pattern: head & shoulders",
  pattern_inv_hs: "Pattern: inverse H&S", pattern_triangle: "Pattern: triangle", pattern_flag: "Pattern: flag",
  insider: "Insider trade", flat_by: "Square-off reminder",
  pattern_breakout_retest: "Pattern: breakout + retest", pattern_rsi_divergence: "Pattern: RSI divergence", pattern_candle_at_level: "Pattern: candle at level",
};

// labels come from the bullet catalogue (live/registry.py); the table above is the fallback
api("/api/registry").then((r) => (r.kinds || []).forEach((k) => { if (k.label) KIND[k.kind] = k.label; })).catch(() => {});

/* ---------------- polling + notifications */
function livePage() { return ["live", "chart", "world", "desk", "scanner", "sym", "alerts", "paper", "ghanshyam", "connect", "context", "scorecard", "briefs", "insiders"].includes(state.page); }

/* 2.56.2 (live QA 11 Nov): two snapshot loops could run side by side (a page or button started one while another was
   waiting for its answer; each answer takes ~1.5 s, longer than the 1 s pause), so every second asked twice. Now one at a
   time: a second caller shares the answer already on its way. */
/* 2.72 (Mandeep: "aisi delays dobara na aaye"): new alerts and paper trade changes arrive over /ws/events the moment
   the app has them (~0.2 s): pop-ups, the alert list and the paper pages update at once; the snapshot refresh stays
   for everything else and as the fallback. */
function evStream() {
  if (!window.WebSocket || L.evWs) return;
  let ws; try { ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/events`); } catch (_) { return; }
  L.evWs = ws;
  ws.onopen = () => { try { ws.send(JSON.stringify({ since: L.lastId || 0 })); } catch (_) {} };
  ws.onmessage = (ev) => {
    let d; try { d = JSON.parse(ev.data); } catch (_) { return; }
    if (d.alerts && d.alerts.length && L.primed) {
      const fresh = d.alerts.filter((a) => a.id > L.lastId);
      if (fresh.length) {
        L.lastId = Math.max(L.lastId, ...fresh.map((a) => a.id));
        L.alerts = [...fresh, ...L.alerts.filter((a) => !fresh.some((f) => f.id === a.id))].slice(0, 400);
        fresh.slice().reverse().forEach(notify);
        try { railLive(); if (state.page === "live") renderLive(); } catch (_) {}
      }
    }
    if (d.pv != null) {
      try { navPnl(); } catch (_) {}
      if (typeof L.pageKick === "function") L.pageKick();
    }
  };
  ws.onclose = () => { if (L.evWs === ws) { L.evWs = null; setTimeout(evStream, 5000); } };
}

function pollSnapshot() {
  if (L.polling) return L.polling;
  L.polling = pollSnapshotOnce().finally(() => { L.polling = null; });
  return L.polling;
}

async function pollSnapshotOnce() {
  try {
    const s = await api(`/api/live/snapshot?since=${L.lastId}`);
    s.fetched = s.fetched || Date.now() / 1000;
    L.snap = s;
    document.documentElement.dataset.practice = String(["sim","replay"].includes(s.status?.source));
    if (s.alerts.length) {
      const fresh = s.alerts.filter((a) => a.id > L.lastId);
      L.lastId = Math.max(L.lastId, ...s.alerts.map((a) => a.id));
      L.alerts = [...fresh, ...L.alerts.filter((a) => !fresh.some((f) => f.id === a.id))].slice(0, 400);
      if (L.primed) fresh.slice().reverse().forEach(notify);
    }
    L.primed = true;
    if (!L.brainAt || Date.now() - L.brainAt > 30000) { L.brainAt = Date.now(); api("/api/brain").then((b) => { L.brain = b.latest; }).catch(() => {}); }
    railLive();
    if (state.page === "live") renderLive();
  } catch (_) { /* server restarting */ }
  clearTimeout(L.timer);
  L.timer = setTimeout(pollSnapshot, livePage() ? 1000 : 4000);
}

const isFocus = (a) => (a.data && a.data.focus !== undefined) ? !!a.data.focus : (a.severity >= 3 && !(a.data && a.data.muted));
const SEVSEG = [[0, "Focus"], [1, "All"], [2, "Important"], [3, "Act now"]];
const sevPass = (a, f) => f === 0 ? isFocus(a) : a.severity >= f;

function notify(a) {
  const min = LS.get("notifySev", 2);
  if (a.severity < min) return;
  const agree = !!(a.data && a.data.notify);                  // 2.59: "Signals agree" always pops up and beeps
  if (!LS.get("notifyAll", false) && !isFocus(a) && !agree) return;     // pop-ups and sounds for Focus alerts only
  if (LS.get("sound", true) && (a.severity >= 3 || agree)) beep();
  if ("Notification" in window && Notification.permission === "granted" && document.visibilityState !== "visible" || (LS.get("notifyAlways", false) && "Notification" in window && Notification.permission === "granted")) {
    const n = new Notification(`${a.direction === "up" ? "▲" : a.direction === "down" ? "▼" : "●"} ${a.title}`, { body: a.detail + (a.option ? `\nIdea: ${a.option.label} @ ₹${a.option.ltp}` : ""), tag: `sw-${a.id}` });
    n.onclick = () => { window.focus(); location.hash = `#/sym?s=${encodeURIComponent(a.sym)}`; };
  } else if (!livePage() || state.page !== "live") {
    alertPop(a);
  }
}

function alertPop(a) {
  // a small corner card (not over the page content); click opens the alert, closes by itself after 7 s
  const box = $("#alert-pops"); if (!box) return;
  const el = document.createElement("a");
  el.className = `alert-pop sev${a.severity}`; el.href = "#/alerts";
  el.innerHTML = `<span class="sevtag s${a.severity}">${SEV[a.severity]}</span> ${arrow(a.direction)} ${esc(a.title)}`;
  el.onclick = () => el.remove();
  box.prepend(el);
  while (box.children.length > 3) box.lastChild.remove();
  setTimeout(() => el.remove(), 7000);
}

let _ac = null;
function beep() {
  try {
    _ac = _ac || new (window.AudioContext || window.webkitAudioContext)();
    const o = _ac.createOscillator(), g = _ac.createGain();
    o.frequency.value = 880; o.connect(g); g.connect(_ac.destination);
    g.gain.setValueAtTime(0.0001, _ac.currentTime);
    g.gain.exponentialRampToValueAtTime(0.2, _ac.currentTime + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, _ac.currentTime + 0.35);
    o.start(); o.stop(_ac.currentTime + 0.4);
  } catch (_) {}
}

function railLive() {
  const el = $("#rail-live");
  if (!el || !L.snap) return;
  const st = L.snap.status;
  const label = { running: "Live", starting: "Starting", stopped: "Off", closed: "Closed", error: "Error", login_needed: "Login needed" }[st.state] || st.state;
  el.innerHTML = `<span class="dot-st st-${esc(st.state)}"></span>${esc(label)}${st.source === "sim" && st.running ? " · Sim" : st.source === "replay" && st.running ? " · Replay" : ""}`;
}

/* 2.76: practice sources (the simulator, the replay of a recorded day) */
function srcName(src) { return src === "sim" ? "simulator" : src === "replay" ? "replay" : "live paper"; }
function replayText(st) {
  const r = st.replay || {};
  const d = r.day ? new Date(r.day + "T12:00:00+05:30").toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" }) : "";
  return `Replay ${esc(d)} · ${r.speed || "?"}× · ${r.progress != null ? r.progress + "% of the day" : ""}`;
}

/* ---------------- shared pieces */
/* 2.48: when the scanner starts next, from the NSE calendar (holidays, special sessions such as the Diwali Muhurat) */
function nextSessionText(ses) {
  ses = ses || {};
  const nx = ses.next || {};
  if (ses.open_now) return ses.paused_today ? "Paused by you for today: press Resume to start it again." : "It starts by itself in a moment.";
  if (!nx.open) return "It starts by itself before every NSE session.";
  return `${ses.holiday ? "NSE holiday today. " : ""}It starts by itself at ${esc((nx.start_scanner || "").slice(-5))} ${esc((nx.start_scanner || "").slice(0, 10))}${nx.kind === "special" ? ` (${esc(nx.name)}, ${esc(nx.open.slice(-5))}–${esc((nx.close || "").slice(-5))})` : ""}.`;
}

function statusBar() {
  const s = L.snap;
  if (!s) return `<div class="livebar"><span class="muted">Connecting…</span></div>`;
  const st = s.status;
  const clock = s.clock ? new Date(s.clock).toLocaleTimeString("en-IN", { hour12: false, timeZone: "Asia/Kolkata" }) : "";
  const feed = st.feed;
  const lag = feed && feed.last_msg_age != null ? (feed.last_msg_age < 5 ? "streaming" : `no data for ${Math.round(feed.last_msg_age)}s`) : "";
  const subs = feed ? `${(feed.subs.full || 0) + (feed.subs.option_greeks || 0)} instruments` : "";
  const vix = s.vix && st.running ? `<span class="vixchip" title="India VIX: the market's fear gauge">VIX <b>${s.vix.ltp.toFixed(2)}</b> ${fpc(s.vix.chg_pct, 1)}</span>` : "";
  const dl = feed && feed.lag_ms != null ? feed.lag_ms : null;
  const speed = st.running ? ` · <span class="${dl != null && dl > 3000 ? "down" : "muted"}" title="Delay from Upstox's server to this app, and how long one full analysis of every instrument takes">${dl != null ? `data delay ${(dl / 1000).toFixed(1)}s · ` : ""}analysis ${st.loop_ms != null ? st.loop_ms + " ms" : "–"}</span>` : "";
  // 2.48: no Start button. The scanner starts and stops by itself by the NSE calendar (holidays, special sessions such as
  // the Diwali Muhurat). Pause stops it for the rest of today; Resume brings it back.
  const ses = s.session || {}, nx = ses.next || {};
  const sesMsg = ses.today && ses.open_now ? (ses.paused_today ? "Paused by you for today." : "Starting by itself…")
    : nx.open ? `${ses.holiday ? "NSE holiday today. " : ""}Next session ${esc(nx.open)}${nx.kind === "special" ? ` (${esc(nx.name)})` : ""}.` : "";
  const msg = st.state === "running" ? `${st.source === "sim" ? "Simulator" : st.source === "replay" ? replayText(st) : "Upstox"} · ${subs} · ${lag}${speed}`
    : esc(st.message || "") + (st.logged_in && sesMsg ? ` <span class="muted">${sesMsg}</span>` : "");
  let btns = "";
  if (st.running) btns = st.source === "replay" ? `<button class="btn" data-live-stop title="Stops the replay. The live scanner still starts by itself at the next session.">Stop replay</button>`
    : `<button class="btn" data-live-stop title="Stops the scanner for the rest of today. It starts by itself again at the next session.">${st.source === "sim" ? "Stop simulator" : "Pause for today"}</button>`;
  else {
    if (!st.logged_in) btns += `<a class="btn primary" href="/upstox/login">Log in with Upstox</a>`;
    else if (ses.open_now && (ses.paused_today || ses.auto_start === false || st.state === "error")) btns += `<button class="btn primary" data-live-start="upstox">${ses.paused_today ? "Resume" : "Start live"}</button>`;
    btns += `<button class="btn" data-live-start="sim" title="A made-up market for trying the app; never mixed with real data">Run simulator</button>`;
    btns += `<button class="btn" data-replay-open title="Play a recorded market day through the same scanner, alerts and paper trades">Replay a past day</button>`;
  }
  return `<div class="livebar"><div class="lb-left"><span class="dot-st st-${esc(st.state)}"></span>
    <b>${st.running ? (st.source === "sim" ? "Simulator" : st.source === "replay" ? "Replay" : "Live") : ({ stopped: "Scanner off", closed: "Market closed", error: "Error", login_needed: "Login needed", starting: "Starting" }[st.state] || st.state)}</b>
    ${st.running ? `<span class="clock">${clock}</span>` : ""}${vix}<span class="muted small">${msg}</span></div>
    <div class="btn-row">${btns}</div></div>`;
}

function bindLiveButtons(root = main) {
  root.querySelectorAll("[data-live-start]").forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    try { await post("/api/live/start", { source: b.dataset.liveStart }); toast(b.dataset.liveStart === "sim" ? "Simulator starting" : "Live scanner starting"); L.alerts = []; L.lastId = 0; L.primed = false; }
    catch (e) { toast(e.message); }
    b.disabled = false; pollSnapshot();
  }));
  root.querySelectorAll("[data-replay-open]").forEach((b) => b.addEventListener("click", () => openReplayPick(root)));
  root.querySelectorAll("[data-live-stop]").forEach((b) => b.addEventListener("click", async () => {
    try { await post("/api/live/stop", {}); toast("Stopped"); } catch (e) { toast(e.message); }
    pollSnapshot();
  }));
}

/* 2.76: Replay a past day. The picker sits under the status bar (which redraws every second), so it keeps its choices. */
async function openReplayPick(bar) {
  let box = document.getElementById("lv-replay");
  if (box) { box.remove(); return; }
  box = document.createElement("div");
  box.id = "lv-replay"; box.className = "panel replay-pick";
  box.innerHTML = `<p class="muted small">Loading the recorded days…</p>`;
  (bar.closest("#lv-bar") || bar).insertAdjacentElement("afterend", box);
  let d;
  try { d = await api("/api/live/replay/days"); } catch (e) { box.innerHTML = `<p class="down">${esc(e.message)}</p>`; return; }
  const days = d.days || [];
  const sp = d.speeds || [10];
  box.innerHTML = `<h3>Replay a past day</h3>
    <p class="small">Plays a day the scanner recorded through the same scanner, alerts, risk check and paper trades, faster than real time.
      Its alerts and paper trades are kept apart from the real ones (shown as "replay") and cleared at the next replay. No orders, no Telegram, no AI notes.</p>
    ${days.length ? `<div class="replay-row">
      <label class="field">Day<select id="rp-day">${days.map((x) => `<option value="${esc(dayLabel(x.day))}">${esc(x.label)}${x.news ? "" : " (no headlines)"}</option>`).join("")}</select></label>
      <label class="field">Speed<select id="rp-speed">${sp.map((v) => `<option value="${v}" ${v === d.default_speed ? "selected" : ""}>${v}× (about ${Math.round(375 / v)} min)</option>`).join("")}</select></label>
      <div class="btn-row"><button class="btn primary" id="rp-go">Start replay</button><button class="btn" id="rp-close">Close</button></div></div>`
      : `<p class="muted">No finished recording yet. A day is ready to replay after the live scanner has recorded it and the market has closed.</p>
      <div class="btn-row"><button class="btn" id="rp-close">Close</button></div>`}
    <p class="small muted">A rehearsal of the system, not a fair test: one price path per minute, the models in use were trained after that day, and world markets and FII figures are today's. The Strategy Lab's holdout is the fair test.</p>`;
  box.querySelector("#rp-close").onclick = () => box.remove();
  const go = box.querySelector("#rp-go");
  if (go) go.onclick = async () => {
    go.disabled = true;
    try {
      await post("/api/live/start", { source: "replay", day: $("#rp-day").value, speed: Number($("#rp-speed").value) });
      toast("Replay starting"); L.alerts = []; L.lastId = 0; L.primed = false; box.remove();
    } catch (e) { toast(e.message); go.disabled = false; }
    pollSnapshot();
  };
}

function biasMeter(score) {
  if (score == null) return "";
  const w = Math.abs(score) / 2, left = score >= 0 ? 50 : 50 - w;
  const label = score >= 40 ? "Bullish" : score >= 15 ? "Leaning up" : score <= -40 ? "Bearish" : score <= -15 ? "Leaning down" : "Neutral";
  return `<div class="bias"><div class="bias-track"><i class="${score >= 0 ? "pos" : "neg"}" style="left:${left}%;width:${w}%"></i><b></b></div>
    <span class="${score >= 15 ? "up" : score <= -15 ? "down" : "muted"}">${label} ${score > 0 ? "+" : ""}${score}</span></div>`;
}

function rangeBar(m) {
  const lo = m.day_l, hi = m.day_h;
  if (!lo || !hi || hi <= lo) return "";
  const p = (v) => Math.max(0, Math.min(100, ((v - lo) / (hi - lo)) * 100));
  const or = m.or_high && m.or_low ? `<span class="rb-or" style="left:${p(m.or_low)}%;width:${p(m.or_high) - p(m.or_low)}%" title="Opening range"></span>` : "";
  const vw = m.vwap ? `<span class="rb-vwap" style="left:${p(m.vwap)}%" title="VWAP ${fx(m.vwap)}"></span>` : "";
  return `<div class="rangebar" aria-label="Day range">${or}${vw}<span class="rb-spot" style="left:${p(m.spot)}%"></span></div>
    <div class="rb-labels"><span>L ${fx(lo)}</span><span>H ${fx(hi)}</span></div>`;
}

function dhanStrip(x) {
  if (!x) return "";
  const dep = x.depth ? Object.entries(x.depth).map(([k, v]) => `${esc(k)} ${v === "live" ? "✓" : esc(v)}`).join(", ") : "off";
  const mv = x.movers ? Object.values(x.movers).reduce((a, b) => a + b, 0) : 0;
  const err = Object.entries(x.errors || {}).map(([k, v]) => `${k}: ${v}`).join(" · ");
  return `<p class="small muted" style="margin:6px 0">Dhan Pro: order book ${dep} · market movers ${mv ? `${mv} names` : "waiting"}${(x.in_play || []).length ? ` · in play: <b>${x.in_play.map((s) => `<a href="#/chart?s=${encodeURIComponent(s)}">${esc(s)}</a>`).join(", ")}</b>` : ""}${err ? ` · <span class="down">${esc(err)}</span>` : ""}</p>`;
}

function depthLine(d) {
  if (!d) return "";
  const buy = Math.round((1 + d.imb_near) / 2 * 100);
  return `<p class="small" style="margin:4px 0" title="Dhan 200-level order book of the future: quantity waiting to buy vs sell within ±0.25% of the price (all 200 levels: ${Math.round((1 + d.imb) / 2 * 100)}% buyers). Biggest walls: buy ${fx(d.wall_bid)} (${d.wall_bid_qty.toLocaleString("en-IN")}), sell ${fx(d.wall_ask)} (${d.wall_ask_qty.toLocaleString("en-IN")}).">Order book: <b class="${buy >= 55 ? "up" : buy <= 45 ? "down" : ""}">${buy}% buyers</b> near price · walls ${fx(d.wall_bid)} / ${fx(d.wall_ask)}</p>`;
}

function indexCard(m) {
  const o = m.opt || {}, f = m.fut || {};
  const bu = f.buildup_label ? `<span class="pill ${f.buildup_sign > 0 ? "p-up" : "p-down"}">${esc(f.buildup_label)}</span>` : "";
  return `<a class="icard" href="#/sym?s=${encodeURIComponent(m.sym)}">
    <div class="ic-head"><b>${esc(m.name)} ${mkPill(L.snap && L.snap.nse)}</b>${bu}</div>
    <div class="ic-price"><span data-lp="${esc(m.sym)}">${fx(m.spot)}</span> <span data-lpc="${esc(m.sym)}">${fpc(m.chg_pct)}</span> ${pxTime(m)}</div>
    ${rangeBar(m)}
    <dl class="ic-grid">
      <div><dt>PCR</dt><dd>${o.pcr != null ? o.pcr.toFixed(2) : "–"}</dd></div>
      <div><dt>Max pain</dt><dd>${o.max_pain ? fk(o.max_pain) : "–"}</dd></div>
      <div><dt>Support</dt><dd class="up">${o.support ? fk(o.support) : "–"}</dd></div>
      <div><dt>Resistance</dt><dd class="down">${o.resistance ? fk(o.resistance) : "–"}</dd></div>
      <div><dt>IV</dt><dd>${o.atm_iv ? o.atm_iv.toFixed(1) + "%" : "–"}${o.iv_chg_15m != null ? ` <small class="${o.iv_chg_15m > 0 ? "down" : "up"}">${o.iv_chg_15m > 0 ? "+" : ""}${o.iv_chg_15m.toFixed(1)}</small>` : ""}</dd></div>
      <div><dt>Move</dt><dd>${o.exp_move_pct ? "±" + o.exp_move_pct.toFixed(2) + "%" : "–"}<small class="muted"> ${o.days_to_expiry != null ? o.days_to_expiry + "d" : ""}</small></dd></div>
      ${m.gex ? `<div title="Dealer gamma: pinning = moves get absorbed, accelerating = moves run"><dt>Gamma</dt><dd class="${m.gex.regime === "pinning" ? "" : "amber"}">${m.gex.regime === "pinning" ? "Pinning" : "Accelerating"}</dd></div>
      <div><dt>Flip</dt><dd>${m.gex.flip ? fk(Math.round(m.gex.flip)) : "–"}</dd></div>` : ""}
    </dl>
    ${m.regime && m.regime.code !== "opening" ? `<p class="ic-regime"><b>${esc(m.regime.label)}</b></p>` : ""}
    ${ixLine(m.ixflow)}
    ${xLine(m.xread)}
    ${idxMore(m)}
    ${depthLine(L.snap && L.snap.depth ? L.snap.depth[m.sym] : null)}
    ${biasMeter(m.score)}
    ${m.reasons && m.reasons.length ? `<p class="ic-why">${esc(m.reasons.slice(0, 3).join(" · "))}</p>` : ""}
    <p class="ic-asof">${L.snap ? asOf(L.snap.status && !L.snap.status.running && L.snap.last_session ? L.snap.last_session.asof : L.snap.fetched, L.snap.status && !L.snap.status.running ? "Last session's data" : "Data fetched at") : ""}</p>
  </a>`;
}

/* 3.11: the index's volume, breadth and buyer / seller flow, made from its member stocks (information only) */
function ixLine(x) {
  if (!x || !x.words) return "";
  const rv = x.rvol_day;
  return `<p class="ic-why" title="Made from the ${x.members} stocks of the index: their rupee volume vs the usual for this time of day (20 days), how many are up, and the buyer / seller split of their trades. Information only.">📊 <b>Stocks' volume</b> <span class="${rv == null ? "" : rv >= 1.3 ? "amber" : rv <= 0.8 ? "muted" : ""}">${esc(x.words)}</span></p>`;
}

function ixPanel(x) {
  if (!x) return "";
  const pc = (v) => v == null ? "–" : `${v > 0 ? "+" : ""}${Math.round(v)}%`;
  const share = (b) => b == null ? "–" : `${Math.round(50 * (b + 1))}%`;
  return `<div class="panel tight"><h3>Index volume <small class="muted">(from its ${x.members} stocks)</small></h3><dl class="kvs">
    <div><dt>Traded today</dt><dd>${x.val_day_cr != null ? "₹" + fk(x.val_day_cr) + " cr" : "–"} ${x.rvol_day != null ? `<small class="${x.rvol_day >= 1.3 ? "amber" : "muted"}">${x.rvol_day.toFixed(2)}× usual by now</small>` : `<small class="muted">usual level needs the 5-year download</small>`}</dd></div>
    <div><dt>Last 5-min bar</dt><dd>${x.val_bar_cr != null ? "₹" + fk(x.val_bar_cr) + " cr" : "–"} ${x.rvol_bar != null ? `<small class="muted">${x.rvol_bar.toFixed(2)}×</small>` : ""}</dd></div>
    <div><dt>Stocks up vs yesterday</dt><dd>${x.up_n} of ${x.with_price} <small class="muted">weight ${share(x.breadth)} up; since the open ${share(x.breadth_open)}</small></dd></div>
    <div><dt>Buyers vs sellers, 5 min</dt><dd>${x.delta_5m != null ? `<span class="${x.delta_5m > 0 ? "up" : "down"}">${pc(x.delta_5m)}</span>` : "–"}</dd></div>
    <div title="From when the app started today"><dt>Buyers' share today</dt><dd>${x.buy_share_day != null ? x.buy_share_day + "%" : "–"} ${x.cvd_cr != null ? `<small class="${x.cvd_cr >= 0 ? "up" : "down"}">net ₹${fk(x.cvd_cr)} cr</small>` : ""}</dd></div>
  </dl><p class="muted small" style="margin:6px 0 0">Information only (3.11, on trial): nothing trades on it until the Lab shows it helps on days it never saw.</p></div>`;
}

/* 3.14: the 11:00 check: has today's low (or high) already been made? Odds from our own 1-minute history */
function xLine(x) {
  if (!x || !x.kind || x.kind === "quiet") return "";
  const lowIn = x.kind === "low_in";
  return `<p class="ic-why" title="${esc(x.words)} Information for stops and targets, not a buy or sell signal.">🕚 <b>${esc(x.at)} check</b> ${x.move > 0 ? "+" : ""}${x.move}%: today's ${lowIn ? "low" : "high"} <b>${fk(Math.round(x.level))}</b> already in on <b>${x.odds}%</b> of such days <small class="muted">(${x.n} days)</small></p>`;
}

function xPanel(x) {
  if (!x) return "";
  const lowIn = x.kind === "low_in", quiet = x.kind === "quiet";
  const halves = (x.halves || []).filter((v) => v != null);
  return `<div class="panel tight"><h3>${esc(x.at)} check <small class="muted">(has today's ${quiet ? "low or high" : lowIn ? "low" : "high"} been made?)</small></h3><dl class="kvs">
    <div><dt>Move from the open at ${esc(x.at)}</dt><dd class="${x.move > 0 ? "up" : x.move < 0 ? "down" : ""}">${x.move > 0 ? "+" : ""}${x.move}%</dd></div>
    <div><dt>Morning low / high</dt><dd>${fk(Math.round(x.low))} / ${fk(Math.round(x.high))}</dd></div>
    ${quiet ? `<div><dt>Quiet morning</dt><dd>low already in on ${x.low_in}%, high on ${x.high_in}% <small class="muted">(${x.n} days)</small></dd></div>` : `
    <div><dt>Today's ${lowIn ? "low" : "high"} already in</dt><dd><b>${x.odds}%</b> <small class="muted">of ${x.n} days ${lowIn ? "≥ +" : "≤ −"}${x.threshold}% · all days ${lowIn ? x.base_low_in : x.base_high_in}%${halves.length === 2 ? ` · each half of the years ${halves[0]}% / ${halves[1]}%` : ""}</small></dd></div>
    <div><dt>Closed ${lowIn ? "above" : "below"} the ${esc(x.at)} price</dt><dd>${x.close_beyond}% <small class="muted">${x.close_beyond >= 40 && x.close_beyond <= 60 ? "close to a coin flip: " : ""}the extreme, not the direction</small></dd></div>`}
  </dl><p class="muted small" style="margin:6px 0 0">From ${esc(x.from || "")} to ${esc(x.to || "")} (${x.days} days of 1-minute history). Use: a stop beyond this ${quiet ? "level" : lowIn ? "low" : "high"}; a target beyond it is unlikely today. Information only (3.14): no alert, score or trade uses it.</p></div>`;
}

/* 2.29: day / 52-week / all-time range, merged support and resistance, daily and weekly trend */
function idxMore(m) {
  const e = m.ext || {}, lv = m.levels || {}, tr = m.trend || {};
  const arrowT = (v) => v == null ? "–" : v > 0 ? `<span class="up">↑ up</span>` : v < 0 ? `<span class="down">↓ down</span>` : "sideways";
  const zone = (z) => `<li title="${esc(z.names.join(" + "))}"><b>${fk(Math.round(z.price))}</b> <small class="${Math.abs(z.dist_pct) < 0.3 ? "amber" : "muted"}">${z.dist_pct > 0 ? "+" : ""}${z.dist_pct}%</small>${z.names.length > 1 ? ` <small class="muted" title="${esc(z.names.join(" + "))}">×${z.names.length}</small>` : ""}</li>`;
  const rows = [
    m.day_h && m.day_l ? `<div><dt>Day</dt><dd>${fk(Math.round(m.day_l))} – ${fk(Math.round(m.day_h))}</dd></div>` : "",
    e.hi52 ? `<div><dt>52 weeks</dt><dd>${fk(Math.round(e.lo52))} – ${fk(Math.round(e.hi52))}</dd></div>` : "",
    e.ath && Number(e.since) <= new Date().getFullYear() - 3 ? `<div title="All-time high (${esc(e.ath_date || "")}) and low (${esc(e.atl_date || "")}) since ${esc(e.since || "")}, Yahoo"><dt>All-time high</dt><dd>${fk(Math.round(e.ath))} <small class="${(e.from_ath_pct ?? -1) >= -1 ? "up" : "muted"}">${e.from_ath_pct != null ? e.from_ath_pct + "%" : ""}</small></dd></div>
      <div><dt>All-time low</dt><dd>${fk(Math.round(e.atl))} <small class="muted">${esc(e.atl_date || "")}</small></dd></div>` : "",
    tr.daily !== undefined ? `<div><dt>Daily trend</dt><dd>${arrowT(tr.daily)}</dd></div><div><dt>Weekly</dt><dd>${arrowT(tr.weekly)}</dd></div>` : ""].join("");
  const sr = (lv.support || []).length || (lv.resistance || []).length ? `<div class="ic-sr"><div><span class="down">Resistance</span><ul>${(lv.resistance || []).slice(0, 2).map(zone).join("") || `<li class="muted">–</li>`}</ul></div>
      <div><span class="up">Support</span><ul>${(lv.support || []).slice(0, 2).map(zone).join("") || `<li class="muted">–</li>`}</ul></div></div>` : "";
  // 3.33: the two nearest levels each side stay; the day / 52-week / all-time / trend rows fold away (open state kept)
  return sr + (rows ? `<details class="fold" style="margin:6px 0 0;padding:4px 8px" ${L.idxMore ? "open" : ""} ontoggle="L.idxMore=this.open"><summary>Day, 52 weeks, all-time, trend</summary><dl class="ic-grid ic-more">${rows}</dl></details>` : "");
}

/* 3.56: the technical funnel's grade on an alert (live/funnel.py; chart facts only: VWAP side, last 15 minutes, opening
   range, volume, order flow, chart reward; no model, news or AI) */
function taChip(t) {
  if (!t || !t.grade) return "";
  const tip = (t.checks || []).map((c) => `${c.ok ? "✓" : "✗"} ${c.label}${c.must ? " (must)" : ""}`).join("\n");
  return `<span class="pill ta-grade ta-${t.grade}" title="Technical grade ${t.grade}: ${t.score} of ${t.of} chart checks pass (chart facts only)\n${esc(tip)}">TA ${t.grade} · ${t.score}/${t.of}</span>`;
}
function taLine(t) {
  if (!t || !t.checks) return "";
  const c = (x) => `<span class="ev ${x.ok ? "yes" : "no"}">${x.ok ? "✓" : "✗"} ${esc(x.label)}${x.must ? " <small>(must)</small>" : ""}</span>`;
  const i = (x) => x.ok == null ? "" : `<span class="ev" title="Shown, not scored: it did not help on the recorded days">${x.ok ? "✓" : "✗"} ${esc(x.label)} <small>(info)</small></span>`;
  return `<p class="small" style="margin:4px 0 2px"><b>Technical grade ${esc(t.grade)}</b> <span class="muted">${t.score} of ${t.of} chart checks</span></p><div class="evs">${(t.checks || []).map(c).join("")}${(t.info || []).map(i).join("")}</div>`;
}
function alertItem(a, full = false, extra = "") {
  const o = a.option, d = a.data || {};
  const lv = d.levels || {}, st = d.structure, tr = d.track;
  const link = d.link ? ` <a href="${esc(d.link)}" target="_blank" rel="noopener">Read</a>` : "";
  const score = d.score != null ? `<span class="score" style="--s:${d.score}" title="Signal score: confluence, track record, market type${d.model_p != null ? " and the learned model" : ""}">${d.score}</span>` : "";
  const track = tr && tr.decided ? `<span class="track ${tr.hit_rate >= 60 ? "good" : tr.hit_rate < 45 ? "bad" : ""}" title="Option +20% before −20% within an hour, among ${tr.decided} decided of ${tr.n} alerts">Worked ${tr.hit_rate}% of ${tr.decided} decided</span>` :
    tr && tr.n && tr.decided === undefined ? `<span class="track muted">Worked ${tr.hit_rate}% of ${tr.n} times (old count)</span>` :
    (a.direction === "up" || a.direction === "down") ? `<span class="track muted">New signal type: no track record yet</span>` : "";
  const ev = (d.evidence || []).map((e) => `<span class="ev ${e.agree ? "yes" : "no"}">${e.agree ? "✓" : "✗"} ${esc(e.label)}</span>`).join("");
  const plan = lv.stop ? `<div class="plan"><span>Target <b>${fx(lv.target)}</b> <small>(${lv.target_pct}%)</small></span><span>Wrong ${a.direction === "up" ? "below" : "above"} <b>${fx(lv.stop)}</b> <small>(${lv.stop_pct}%)</small></span>${lv.rr ? `<span>Reward:risk <b>${lv.rr}</b></span>` : ""}</div>` : "";
  const pp = d.plan;
  const pro = pp && (a.direction === "up" || a.direction === "down") ? `<details class="pro-plan"><summary><b>Pro plan</b> <span class="pill p-amber" title="Shown to learn from; paper trades keep the current exits until this wins on live results">testing</span> <small class="muted">${esc(pp.who)}</small></summary>
      <div class="plan"><span>Chart entry <b>${fx(pp.und_entry)}</b></span><span>Stop-loss <b>${fx(pp.und_stop)}</b> <small>(1R = ${fx(pp.R_pts)} pts, ATR ${fx(pp.atr)})</small></span><span>1R <b>${fx(pp.und_1r)}</b></span>${pp.und_target ? `<span>Target <b>${fx(pp.und_target)}</b> <small>(${pp.rr}R)</small></span>` : `<span>Trail: best − 2.5 ATR</span>`}</div>
      ${pp.opt_entry ? `<div class="plan"><span>Option: buy up to <b>₹${fx(pp.opt_entry_max)}</b></span><span>SL ≈ <b>₹${fx(pp.opt_stop)}</b></span>${pp.opt_target ? `<span>Target ≈ <b>₹${fx(pp.opt_target)}</b></span>` : ""}<span>Max loss <b>${rupees(pp.max_loss)}</b>/lot</span><span class="${pp.lots ? "up" : "down"}">${esc(pp.fits)}</span></div>` : ""}
      <p class="small muted" style="margin:2px 0 0">${esc(pp.words)}. Option levels are estimates from delta; the chart levels decide.</p></details>` : "";
  const nowTs = L.snap && L.snap.clock ? Date.parse(L.snap.clock) / 1000 : Date.now() / 1000;
  const ageMin = (nowTs - a.ts) / 60;
  const stale = ageMin > 5;
  const px = L.snap && L.snap.px ? L.snap.px[a.sym] : null;
  const since = px && a.price ? (px[0] / a.price - 1) * 100 : null;
  const live = px ? `<span class="live-px" title="Live price now">Now <b>${fx(px[0])}</b> <small class="${px[1] >= 0 ? "up" : "down"}">${px[1] >= 0 ? "+" : ""}${px[1].toFixed(2)}% today</small>${since != null ? ` · <small class="${since * (a.direction === "down" ? -1 : 1) >= 0 ? "up" : "down"}">${since >= 0 ? "+" : ""}${since.toFixed(2)}% since alert</small>` : ""}</span>` : "";
  let trade = "";
  if (o) {
    const s2 = st && st.type === "spread" && st.spread ? ` · or spread ${fk(st.spread.buy)}/${fk(st.spread.sell)} for ${rupees(st.spread.cost)}, max ${rupees(st.spread.max_profit)}` : "";
    const tag = st ? `<span class="pill ${st.type === "buy" ? "p-up" : st.type === "spread" ? "p-amber" : "p-down"}">${st.type === "buy" ? "Buy option" : st.type === "spread" ? "Use a spread" : "Skip"}</span>` : "";
    const gk = o.greek;                   /* 3.65: the Greek check at the alert (live/greekcheck.py), recorded only */
    const GKN = { expiry_day: "expiry day", iv_dear: "IV dear", iv_falling: "IV falling", theta_heavy: "theta heavy" };
    const gChip = gk ? ` <span class="ev ${gk.pass ? "yes" : "no"}" title="Greek check (recorded only, nothing blocked): ${gk.dte != null ? gk.dte + " days to expiry" : ""}${gk.iv_hv != null ? ` · IV/HV ${gk.iv_hv}` : ""}${gk.iv_chg != null ? ` · IV ${gk.iv_chg >= 0 ? "+" : ""}${gk.iv_chg} in 15 min` : ""}${gk.theta_pct != null ? ` · theta ${gk.theta_pct}% of the premium a day` : ""}">${gk.pass ? "✓ Greeks" : "✗ " + (gk.fails || []).map((f) => GKN[f] || f).join(", ")}</span>` : "";
    trade = `<div class="idea"><span>${tag} <b>${esc(o.label)}</b> @ ₹${fx(o.ltp)} · ${rupees(o.cost_per_lot)}/lot${s2}${gChip}${st ? `<br><small class="muted">${esc(st.why)}</small>` : ""}</span>
      <span class="btn-row">${lv.stop ? `<button class="link-btn" data-tm="${a.id}">Time Machine</button>` : ""}${stale ? `<span class="muted small" title="Signals older than 5 minutes can't be paper-traded: the price has moved">${Math.round(ageMin)} min old</span>` : `<button class="link-btn${d.risk && d.risk.verdict !== "PASS" ? " muted" : ""}" data-paper="${a.id}" title="${d.risk && d.risk.verdict !== "PASS" ? "Risk check said BLOCK: re-checked when you click" : "Paper trade at the live price"}">${d.risk && d.risk.verdict !== "PASS" ? "Paper trade (blocked)" : "Paper trade"}</button>`}<button class="link-btn" data-explain="${a.id}">Why?</button></span></div>`;
  } else trade = `<div class="idea"><span class="muted small">${esc(d.regime ? "Market: " + d.regime : "")}</span><span class="btn-row"><button class="link-btn" data-explain="${a.id}">Why?</button></span></div>`;
  const cx = d.context || {};
  const ag = (v, label) => v == null || v === 0 ? "" : `<span class="ev ${v > 0 ? "yes" : "no"}">${v > 0 ? "✓" : "✗"} ${label}</span>`;
  const ctxChips = [ag(cx.nifty_al, "Nifty"), ag(cx.sector_al, "sector"), ag(cx.global_al, "global"), ag(cx.breadth_al, "breadth"),
    cx.news_n ? `<span class="ev ${cx.news_al > 0 ? "yes" : cx.news_al < 0 ? "no" : ""}">📰 ${cx.news_n} news</span>` : ""].join("");
  const mr = d.morning && d.morning.read ? d.morning.read : null;     // 3.14: the index's 11:00 check when the alert came
  const xChip = mr ? `<span class="ev" title="When this alert came: today's ${mr.kind === "low_in" ? "low" : "high"} was already in by ${esc(d.morning.at)} on ${mr.odds}% of such days (${mr.n} days). Information only.">🕚 ${mr.kind === "low_in" ? "low" : "high"} ${fk(Math.round(mr.level))} likely in (${mr.odds}%)</span>` : "";
  const rc = d.reach;                                  // 3.32: target / stop within the hour, day's high / low in (lab/reach.py)
  const reachChip = rc && (rc.target_1h != null || rc.end_in != null) ? `<span class="ev" title="From our own history (same time of day, same activity): the chance the target / stop is touched within an hour, and that the day's ${a.direction === "up" ? "high" : "low"} is already in. Information only.">🎯 ${rc.target_1h != null ? `target ${rc.target_1h}% in 1h` : ""}${rc.stop_1h != null ? ` · stop ${rc.stop_1h}%` : ""}${rc.end_in != null ? ` · day's ${a.direction === "up" ? "high" : "low"} in ${rc.end_in}%` : ""}</span>` : "";
  const strictP = d.strict ? `<a class="pill p-up" href="#/strict" title="This alert type passed the strict test: profit after every real cost on days it was never tuned on, beyond luck and beyond coin flips">✅ Strict</a>` : "";
  const conv = d.conviction != null ? `<span class="pill ${d.conviction >= 85 ? "p-up" : ""}" title="Conviction: where this alert ranks among all graded alerts by the learned model (90 = top 10%)">Conviction ${d.conviction}</span>` : "";
  const fits = "";                                  // 2.48: no ₹40K pill; the risk check sizes every idea for your capital
  if (!LS.get("al_full", false)) {                      // 3.33: compact card (Mandeep, 5 Dec: "pages ke andar bhi bhot khichpich")
    const cxv = [cx.nifty_al, cx.sector_al, cx.global_al, cx.breadth_al];
    const yes = (d.evidence || []).filter((e) => e.agree).length + cxv.filter((v) => v > 0).length;
    const no = (d.evidence || []).filter((e) => !e.agree).length + cxv.filter((v) => v < 0).length;
    const facts = [
      lv.stop ? `Target <b>${fx(lv.target)}</b> <small class="muted">${lv.target_pct}%</small>` : "",
      lv.stop ? `Stop <b>${fx(lv.stop)}</b> <small class="muted">${lv.stop_pct}%</small>` : "",
      lv.rr ? `R:R <b>${lv.rr}</b>` : "",
      rc && rc.target_1h != null ? `<span title="Chance the target is touched within an hour (our own history)">🎯 <b>${rc.target_1h}%</b> in 1h</span>` : "",
      rc && rc.end_in != null ? `<span title="Chance the day's ${a.direction === "up" ? "high" : "low"} is already in">day's ${a.direction === "up" ? "high" : "low"} in ${rc.end_in}%</span>` : "",
      yes || no ? `<span title="Checks that agree / disagree with this alert (in More)"><span class="up">✓${yes}</span> <span class="down">✗${no}</span></span>` : "",
    ].filter(Boolean).join(" · ");
    const r = d.risk;
    const risk = !r ? "" : r.verdict === "PASS"
      ? `<p class="risk pass small" title="${esc((r.warnings || []).join(" "))}"><b>Risk PASS</b> · ${r.lots} lot${r.lots > 1 ? "s" : ""} · max loss ${rupees(r.max_loss)}</p>`
      : `<p class="risk block small" title="${esc((r.reasons || []).join(" "))}"><b>Risk BLOCK</b> · ${esc(String((r.reasons || [])[0] || "").slice(0, 90))}</p>`;
    const chips = `${strictP}${conv}${ev}${xChip}${reachChip}${ctxChips}`;
    const more = [taLine(d.ta), track ? `<p class="small" style="margin:2px 0">${track}</p>` : "", d.muted ? `<p class="muted small">⤓ ${esc(d.muted)}</p>` : "",
      bigLine(d.bigger), eventLine(d.event_risk), chips ? `<div class="evs">${chips}</div>` : "", pro, mvLine(d.mv),
      r && r.verdict === "PASS" && (r.warnings || []).length ? riskLine(r) : "",
      a.ai ? `<div class="ai-text">${fmtAI(a.ai)}</div>` : ""].filter(Boolean).join("");
    return `<li class="alert sev${a.severity} compact" data-aid="${a.id}">
    <div class="al-time">${hms(a.ts)}<span class="sevtag s${a.severity}">${SEV[a.severity]}</span>${score}</div>
    <div class="al-body"><div class="al-title">${arrow(a.direction)} <a href="${a.sym === "GLOBAL" ? "#/world" : `#/chart?s=${encodeURIComponent(a.sym)}`}">${esc(a.title)}</a>${strictP ? " " + strictP : ""} ${taChip(d.ta)}</div>
      <p class="al-detail">${esc(a.detail)}${link}</p>${live ? `<p class="small" style="margin:2px 0">${live}</p>` : ""}
      ${facts ? `<p class="small al-facts">${facts}</p>` : ""}${trade}${risk}
      ${more ? `<details class="al-more"><summary>More: checks, bigger picture${pro ? ", Pro plan" : ""}${a.ai ? ", AI" : ""}</summary>${more}</details>` : ""}${extra}</div></li>`;
  }
  return `<li class="alert sev${a.severity}" data-aid="${a.id}">
    <div class="al-time">${hms(a.ts)}<span class="sevtag s${a.severity}">${SEV[a.severity]}</span>${score}</div>
    <div class="al-body"><div class="al-title">${arrow(a.direction)} <a href="${a.sym === "GLOBAL" ? "#/world" : `#/chart?s=${encodeURIComponent(a.sym)}`}">${esc(a.title)}</a> ${taChip(d.ta)}</div>
      <p>${esc(a.detail)}${link} <span class="muted small">${esc(KIND[a.kind] || a.kind)}</span> ${track}</p>${taLine(d.ta)}${live ? `<p class="small" style="margin:2px 0 6px">${live}</p>` : ""}
      ${d.muted ? `<p class="muted small">⤓ ${esc(d.muted)}</p>` : ""}${bigLine(d.bigger)}${eventLine(d.event_risk)}
      ${ev || ctxChips || conv || fits || strictP || xChip || reachChip ? `<div class="evs">${strictP}${conv}${fits}${ev}${xChip}${reachChip}${ctxChips}</div>` : ""}${plan}${pro}${mvLine(d.mv)}${trade}${riskLine(d.risk)}
      ${a.ai ? `<div class="ai-text">${fmtAI(a.ai)}</div>` : ""}${extra}</div></li>`;
}

/* 2.61: the multiverse's verdict on an alert: how signals like it did on the recorded days, the best way to trade them */
function mvLine(m) {
  if (!m || (!m.best && !m.brain)) return "";
  const b = m.best, pc = (x) => x == null ? "–" : `<span class="${x >= 0 ? "up" : "down"}">${x >= 0 ? "+" : ""}${Number(x).toFixed(1)}%</span>`;
  const br = m.brain ? `<br>🧠 <b>Brain</b>: expects ${pc(m.brain.expect)} on this one${m.brain.pct != null ? ` (better than ${m.brain.pct}% of signals)` : ""}
    ${m.brain.trusted ? `<span class="pill p-up">trusted</span>` : `<span class="pill p-amber" title="Information only until its top 10% beat the rest on most days it never saw">on trial</span>`}` : "";
  return `<p class="small mv-verdict" title="The multiverse replays every signal of the recorded days down every timeline; information only">${b ? `🌌 <b>Multiverse</b> (${m.days} day${m.days > 1 ? "s" : ""}):
    ${esc(b.like)}: ${pc(b.avg)} a trade × ${b.n}, lower bound ${pc(b.lcb)} ${m.proven ? `<span class="pill p-up">proven</span>` : `<span class="pill">not proven</span>`}
    <br><span class="muted">Best way: ${esc(b.how)}${m.base ? ` · all ${esc(m.base.like)}: ${pc(m.base.avg)} × ${m.base.n}` : ""}</span>` : ""}${br}</p>`;
}

/* The bigger picture (live/htf.py + results calendar): information only, not in the score until it proves itself */
/* 2.35: event risk on an alert (information and warnings only) */
function eventLine(r) {
  if (!r || !(r.items || []).length) return "";
  const col = r.level === "high" ? "down" : r.level === "medium" ? "amber" : "muted";
  return `<p class="small" style="margin:2px 0 6px" title="Information only: never blocks an alert or a trade"><span class="${col}">⚡ Event risk${r.level ? ` (${esc(r.level)})` : ""}:</span> ${r.items.slice(0, 3).map((i) => esc(i.what)).join(" · ")}</p>`;
}

function bigLine(b) {
  if (!b || !(b.line || b.event || b.index_event || b.corp)) return "";
  const ev = b.event ? `${b.event.results ? "Results" : esc(b.event.purpose || "Board meeting")} ${b.event.days === 0 ? "today" : b.event.days === 1 ? "tomorrow" : `in ${b.event.days} trading days`} (${esc(dayLabel(b.event.date))})` : "";
  const ca = b.corp ? `<span class="${b.corp.days <= 1 && b.corp.level !== "low" ? "amber" : ""}" title="${esc(b.corp.purpose || "")}">${esc(b.corp.what || "")}</span>` : "";   // 3.06
  const parts = [b.line ? esc(b.line) : "", ev ? `<span class="${b.event.days <= 1 ? "amber" : ""}">${ev}</span>` : "", ca, b.index_event ? `<span class="amber">${esc(b.index_event)} today</span>` : ""].filter(Boolean);
  return `<p class="small muted" style="margin:2px 0 6px" title="Information only: recorded with every alert and tested by a challenger model before it can change scores or Focus">🔭 ${parts.join(" · ")}</p>`;
}

function exitBoardLive(x) {
  if (!x || !(x.styles || []).length) return `<div class="panel tight" style="margin-top:14px"><h3>Stop-loss &amp; target styles <span class="pill p-amber">shadow</span></h3><p class="small muted">Every directional alert's option is followed under the current exit and 4 chart-level styles (ATR 2R, signal candle 2R, breakeven 3R, Chandelier trail). Results appear after the first live session.</p></div>`;
  const rs = (v) => v == null ? "–" : `<span class="${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : "−"}₹${Math.abs(v).toLocaleString("en-IN")}</span>`;
  return `<div class="panel tight" style="margin-top:14px"><h3>Stop-loss &amp; target styles on live alerts <span class="pill p-amber">shadow</span></h3>
    <p class="small muted">${esc(x.note)}</p>
    <div class="table-wrap"><table class="mini"><thead><tr><th>Exit style</th><th class="r">Alerts</th><th class="r">Days</th><th class="r">Option avg</th><th class="r">Won</th><th class="r">₹ per lot</th></tr></thead><tbody>
    ${x.styles.map((r) => `<tr><td>${r.style === "current" ? "<b>Current exit</b> (champion)" : esc(r.style)} <small class="muted">${esc(r.who)}</small></td><td class="r">${r.n}</td><td class="r">${r.days}</td><td class="r">${r.avg_pct >= 0 ? "+" : ""}${r.avg_pct}%</td><td class="r">${r.win_pct}%</td><td class="r">${rs(r.avg_rs)}</td></tr>`).join("")}</tbody></table></div></div>`;
}

function riskLine(r) {
  if (!r) return "";
  if (r.verdict === "PASS") return `<p class="risk pass small"><b>Risk check: PASS</b> · ${r.lots} lot${r.lots > 1 ? "s" : ""} · max loss ${rupees(r.max_loss)} at the stop · uses ${rupees(r.capital_used)}${(r.warnings || []).length ? ` · <span class="amber">${r.warnings.map(esc).join(" ")}</span>` : ""}</p>`;
  return `<p class="risk block small"><b>Risk check: BLOCK</b> · ${(r.reasons || []).map(esc).join(" ")} <span class="muted">${r.can_override ? "No paper trade unless you override." : "No paper trade."}</span></p>`;
}

function storyList(alerts) {
  const groups = new Map();
  alerts.forEach((a) => { const k = a.story || a.id; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(a); });
  return [...groups.values()].map((g) => {
    const [top, ...rest] = g;
    const more = rest.length ? `<details class="story"><summary>${rest.length} earlier signal${rest.length > 1 ? "s" : ""} in this ${esc(top.sym)} story</summary><ul>${rest.map((a) => `<li>${hm(a.ts)} ${arrow(a.direction)} ${esc(a.title)}</li>`).join("")}</ul></details>` : "";
    return alertItem(top, false, more);
  }).join("");
}

function fmtAI(t) {
  return esc(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").split(/\n+/).map((l) => l.replace(/^\s*[-*•]\s*/, "")).filter(Boolean).map((l) => `<p>${l}</p>`).join("");
}

function bindAlertButtons(root) {
  root.querySelectorAll("[data-paper]").forEach((b) => b.onclick = async (e) => {
    e.preventDefault(); b.disabled = true;
    try { await post(`/api/live/alerts/${b.dataset.paper}/paper`, {}); toast("Paper trade opened (risk check PASS)"); }
    catch (err) {
      if (err.status === 409 && err.detail && err.detail.can_override) {
        const ok = window.confirm(`${err.message}\n\nTake it anyway as an OVERRIDE? 1 lot only, tagged "override" so its record stays separate.`);
        if (ok) { try { await post(`/api/live/alerts/${b.dataset.paper}/paper`, { override: true }); toast("Override paper trade opened (1 lot)"); } catch (e2) { toast(e2.message); } }
      } else toast(err.message);
    }
    b.disabled = false;
  });
  root.querySelectorAll("[data-tm]").forEach((b) => b.onclick = (e) => { e.preventDefault(); location.hash = `#/timemachine?alert=${b.dataset.tm}`; });
  root.querySelectorAll("[data-explain]").forEach((b) => b.onclick = async (e) => {
    e.preventDefault(); b.disabled = true; b.textContent = "Thinking…";
    try {
      const r = await post(`/api/live/alerts/${b.dataset.explain}/explain`, {});
      const a = L.alerts.find((x) => x.id === Number(b.dataset.explain)); if (a) a.ai = r.text;
      const li = b.closest(".alert");
      let box = li.querySelector(".ai-text");
      if (!box) { box = document.createElement("div"); box.className = "ai-text"; li.querySelector(".al-body").appendChild(box); }
      box.innerHTML = fmtAI(r.text);
      b.remove();
    } catch (err) { toast(err.message); b.disabled = false; b.textContent = "Why?"; }
  });
}

function stopPageTimer() { clearTimeout(L.pageTimer); L.pageTimer = null; L.pageKick = null; chStreamStop(); lpStreamStop(); qStreamStop(); if (typeof CH !== "undefined") clearTimeout(CH.mindTimer); }

/* 2.69 (Mandeep: "jitna fast price chart par chalta hai utna hi fast live feed mein bhi"): the Live page's prices come
   over their own websocket (/ws/prices, ~0.2 s) like the chart's, on top of the 1-second page refresh. */
L.lp = L.lp || {};
function lpStreamStop() { if (L.lpWs) { try { L.lpWs.onclose = null; L.lpWs.close(); } catch (_) {} L.lpWs = null; L.lpSyms = ""; } }
function lpApply(only) {
  const now = Date.now();
  Object.entries(only || L.lp).forEach(([sym, v]) => {
    if (!v || now - v.at > 5000) return;
    document.querySelectorAll(`[data-lp="${CSS.escape(sym)}"]`).forEach((el) => { el.textContent = fx(v.p); });
    if (v.c != null) document.querySelectorAll(`[data-lpc="${CSS.escape(sym)}"]`).forEach((el) => { el.innerHTML = fpc(v.c); });
  });
}
function lpStream() {
  if (!window.WebSocket) return;                  // 2.91: any page with [data-lp] prices (Live, Scanner, Watchlist, ...)
  const syms = [...new Set([...document.querySelectorAll("[data-lp]")].map((el) => el.dataset.lp))].slice(0, 250);
  const key = syms.join(",");
  if (!syms.length) return;
  if (L.lpWs && L.lpWs.readyState <= 1) { if (key !== L.lpSyms && L.lpWs.readyState === 1) { L.lpSyms = key; L.lpWs.send(JSON.stringify({ syms })); } return; }
  let ws; try { ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/prices`); } catch (_) { return; }
  L.lpWs = ws; L.lpSyms = key;
  ws.onopen = () => { try { ws.send(JSON.stringify({ syms })); } catch (_) {} };
  ws.onmessage = (ev) => { let d; try { d = JSON.parse(ev.data); } catch (_) { return; }
    if (!d.px) return; const got = {};
    Object.entries(d.px).forEach(([sym, a]) => { got[sym] = L.lp[sym] = { p: a[0], c: a[1], tt: a[2], at: Date.now() }; });
    lpApply(got); };
  ws.onclose = () => { if (L.lpWs === ws) { L.lpWs = null; setTimeout(() => { if (document.querySelector("[data-lp]")) lpStream(); }, 5000); } };
}

/* 2.91 (Mandeep: "prices live aa rhe ho saari jagah par ... sab same speed as upstox"): one watcher for every page. Any
   price on screen marked [data-lp] (a symbol) or [data-qk] / [data-qx] (an option or any instrument) is streamed from the
   app's own live prices (~0.1 s), on every page, whatever the page's own refresh is. */
function liveStreams() {
  try {
    if (document.querySelector("[data-lp]")) { lpStream(); lpApply(); } else if (L.lpWs) lpStreamStop();
    if (document.querySelector("[data-qk],[data-qx]")) { qStream(state.page); qApply(); } else if (L.qWs) qStreamStop();
  } catch (_) {}
}
setInterval(liveStreams, 1000);

/* 2.71 (Mandeep: "paper trading slow capturing price ... use websockets where it can be"): live quotes of any instrument
   keys (open paper trades' options, the option chain's streamed strikes) over /ws/quotes, ~every 0.2 s, applied to the
   cells in place ([data-qk] rows on the Paper page, [data-qx] prices in the chain). The page's own refresh stays as the
   fallback (and for new / closed trades). */
function qStreamStop() { if (L.qWs) { try { L.qWs.onclose = null; L.qWs.close(); } catch (_) {} L.qWs = null; L.qKeys = ""; } }
function qKeysOnPage() { return [...new Set([...document.querySelectorAll("[data-qk],[data-qx]")].map((el) => el.dataset.qk || el.dataset.qx))].filter(Boolean).slice(0, 300); }
function qApply(only) {
  const now = Date.now();
  Object.entries(only || L.qx || {}).forEach(([k, v]) => {
    if (!v || now - v.at > 8000) return;
    const sel = CSS.escape(k);
    document.querySelectorAll(`[data-qx="${sel}"]`).forEach((el) => { el.textContent = fx(v.p); el.classList.add("q-live"); });
    document.querySelectorAll(`tr[data-qk="${sel}"]`).forEach((tr) => {
      const entry = +tr.dataset.entry, qty = +tr.dataset.qty, dir = +tr.dataset.dir || 1;
      const nowEl = tr.querySelector("[data-q=now]"), pnlEl = tr.querySelector("[data-q=pnl]");
      if (nowEl) nowEl.innerHTML = `${fx(v.p)} ${fpc(entry ? (v.p / entry - 1) * 100 : null, 1)}${v.tt ? `<br><small class="muted" title="Exchange time of this price (live stream)">at ${hms(v.tt)}</small>` : ""}`;
      if (pnlEl && entry && qty) { const pnl = dir * (v.p - entry) * qty; pnlEl.className = `r ${pnl >= 0 ? "up" : "down"}`; pnlEl.innerHTML = `<b>${rupees(pnl)}</b>`; }
    });
  });
}
function qStream(page) {
  if (!window.WebSocket || state.page !== page) return;
  const keys = qKeysOnPage(), key = keys.join(",");
  if (!keys.length) return;
  if (L.qWs && L.qWs.readyState <= 1) { if (key !== L.qKeys && L.qWs.readyState === 1) { L.qKeys = key; L.qWs.send(JSON.stringify({ keys })); } return; }
  let ws; try { ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/quotes`); } catch (_) { return; }
  L.qWs = ws; L.qKeys = key; L.qx = L.qx || {};
  ws.onopen = () => { try { ws.send(JSON.stringify({ keys })); } catch (_) {} };
  ws.onmessage = (ev) => { let d; try { d = JSON.parse(ev.data); } catch (_) { return; }
    if (!d.q) return; const got = {};
    Object.entries(d.q).forEach(([k, a]) => { got[k] = L.qx[k] = { p: a[0], bid: a[1], ask: a[2], oi: a[3], tt: a[4], at: Date.now() }; });
    qApply(got); };
  ws.onclose = () => { if (L.qWs === ws) { L.qWs = null; if (state.page === page) setTimeout(() => qStream(page), 5000); } };
}

/* 2.51 (Mandeep: "websocket for charting, tick-by-tick and price at the same time"): an open chart keeps a websocket to
   this app (/ws/ticks) and moves with every new price (~0.1 s) instead of asking every 2 seconds. The app reads its own
   prices; nothing new connects to a broker. Falls back to asking every 2 s if the stream drops. */
const CH_LONG_TFS = ["1D", "1W", "1M"];
// 3.55: a chart time (IST written as UTC seconds; a "YYYY-MM-DD" string or {year, month, day} also accepted) as seconds
function chTimeSec(t) {
  if (typeof t === "number") return t;
  if (typeof t === "string") return Date.parse(t.slice(0, 10) + "T00:00:00Z") / 1000;
  if (t && t.year) return Date.UTC(t.year, t.month - 1, t.day) / 1000;
  return 0;
}
// the day / week (Monday) / month a chart-time second belongs to, and its HH:MM
function chPeriod(sec, tf) {
  const d = new Date(sec * 1000), y = d.getUTCFullYear(), m = d.getUTCMonth(), dd = d.getUTCDate();
  if (tf === "1M") return `${y}-${m}`;
  if (tf === "1W") return new Date(Date.UTC(y, m, dd - ((d.getUTCDay() + 6) % 7))).toISOString().slice(0, 10);
  return `${y}-${m}-${dd}`;
}
function chHM(sec) { return new Date(sec * 1000).toISOString().slice(11, 16); }
// 3.55: what a bare price (no forming candle) does to the chart. Before 09:15 the stream has no candle yet, and every
// pre-open price used to be written into the last candle, even yesterday's 15:25 bar. Now: intraday and seconds
// charts wait for the day's first candle ("none"); a daily / weekly / monthly candle moves only with a price of its
// own day / week / month ("move"); a new day's daily candle starts at 09:15 ("new").
function chPriceBar(lastBar, p, ttUtc, tf) {
  if (!CH_LONG_TFS.includes(tf) || !lastBar) return { act: "none" };
  const tick = ttUtc + 19800;                                    // IST written as UTC, like the chart's times
  const last = chTimeSec(lastBar.time);
  if (chPeriod(last, tf) === chPeriod(tick, tf))
    return { act: "move", bar: { ...lastBar, close: p, high: Math.max(lastBar.high, p), low: Math.min(lastBar.low, p) } };
  if (tf === "1D" && last < tick && chHM(tick) >= "09:15") {
    const day = new Date(tick * 1000), t0 = Date.UTC(day.getUTCFullYear(), day.getUTCMonth(), day.getUTCDate(), 9, 15) / 1000;
    return { act: "new", bar: { time: t0, open: p, high: p, low: p, close: p } };
  }
  return { act: "none" };
}
function chStreamStop() { if (typeof CH !== "undefined" && CH.ws) { try { CH.ws.onclose = null; CH.ws.close(); } catch (_) {} CH.ws = null; CH.wsAt = 0; } }
function chStream() {
  chStreamStop();
  if (!window.WebSocket) return;
  let ws;
  try { ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/ticks`); } catch (_) { return; }
  CH.ws = ws; CH.wsAt = 0;
  const sym = CH.sym, tf = CH.tf;
  ws.onopen = () => { try { ws.send(JSON.stringify({ sym, tf })); } catch (_) {} };
  ws.onmessage = (ev) => {
    let d; try { d = JSON.parse(ev.data); } catch (_) { return; }
    if (d.hb) { if (d.running === false) CH.wsAt = 0; return; }
    if (d.error || d.sym !== CH.sym || d.tf !== CH.tf || !CH.series.candle || !CH.bars.length) return;
    CH.wsAt = Date.now();
    const lastBar = CH.bars[CH.bars.length - 1];
    if (d.candle) {
      const c = { time: d.candle.time, open: d.candle.open, high: d.candle.high, low: d.candle.low, close: d.candle.close };
      if (c.time < lastBar.time) return;
      CH.series.candle.update(c);
      const v = { time: c.time, value: d.candle.volume || 0, color: c.close >= c.open ? alpha(C.up, .35) : alpha(C.down, .35) };
      if (c.time > lastBar.time) { CH.bars.push(c); CH.vol.push(v); } else { CH.bars[CH.bars.length - 1] = c; CH.vol[CH.vol.length - 1] = v; }
      if (CH.series.vol && CH.hasVol) CH.series.vol.update(v);
    } else if (d.p) {                                   // daily / weekly / monthly: move the last candle's close
      // 3.55 (Mandeep, 11 Dec 2026 09:06: "new day 11 dec but showing 10 dec"): see chPriceBar
      const r = chPriceBar(lastBar, d.p, d.tt || Date.now() / 1000, CH.tf);
      if (r.act === "move") { CH.bars[CH.bars.length - 1] = r.bar; CH.series.candle.update(r.bar); }
      else if (r.act === "new") { CH.bars.push(r.bar); CH.vol.push({ time: r.bar.time, value: 0, color: alpha(C.up, .35) }); CH.series.candle.update(r.bar); }
    }
    const old = $("#ch-price"); if (old) old.style.display = "none";          // one price on screen: the streamed one
    const el = $("#ch-live"); if (el) el.innerHTML = `<b>${fx(d.p)}</b> ${d.chg_pct != null ? fpc(d.chg_pct) : ""} <small class="muted" title="Exchange time of this price · streamed live">● ${d.tt ? clockTs(d.tt) : ""}</small>`;
  };
  ws.onclose = () => { if (CH.ws === ws) { CH.ws = null; CH.wsAt = 0; const o = $("#ch-price"), l = $("#ch-live"); if (o) o.style.display = ""; if (l) l.innerHTML = ""; if (state.page === "chart") setTimeout(() => { if (state.page === "chart" && !CH.ws && CH.sym === sym && CH.tf === tf) chStream(); }, 5000); } };
}

/* ---------------- page: Live */
async function pageLive() {
  stopPageTimer();
  if (!L.snap) await pollSnapshot();
  main.innerHTML = `<div class="live-head"><div><h1 class="page-title">Live market</h1>
      <p class="lede" style="margin-bottom:14px">Nifty, Bank Nifty and every F&amp;O stock with its options, checked every second.</p></div></div>
    <div id="lv-bar"></div><div id="lv-temp" class="panel tight" style="margin-bottom:12px;display:none"></div><div id="lv-mread" class="panel tight" style="margin-bottom:12px"></div><div id="lv-gap" class="panel tight" style="margin-bottom:12px;display:none"></div><div id="lv-inplay" class="panel tight" style="margin-bottom:12px;display:none"></div><div id="lv-body"></div>`;
  renderLive(true);
  loadTempMini(); loadMreadMini(); loadInplayMini(); loadGapMini();
  loadWorldBoard(); loadBoardMini(); loadEventsMini();
  let k = 0;
  const tick = () => { if (state.page !== "live") return; loadWorldBoard(); loadTempMini(); loadMreadMini(); loadInplayMini(); loadGapMini(); if (++k % 2 === 0) { loadBoardMini(); loadEventsMini(); } L.pageTimer = setTimeout(tick, 30000); };
  L.pageTimer = setTimeout(tick, 30000);
}

async function loadMreadMini() {
  const el = $("#lv-mread"); if (!el) return;
  const out = [];
  for (const sym of ["NIFTY", "BANKNIFTY"]) {
    try { const v = await api(`/api/live/market_read/${sym}`); out.push(`<div style="margin:2px 0"><a href="#/chart/${sym}"><b>${sym === "NIFTY" ? "Nifty" : "Bank Nifty"}</b></a>: ${mreadHtml(v, true).replace(/^<p[^>]*>|<\/p>$/g, "")}</div>`); }
    catch (_) { /* keep the page quiet */ }
  }
  if ($("#lv-mread")) $("#lv-mread").innerHTML = out.length ? `<h3 style="margin:0 0 4px">Market read <span class="muted small">every direction read, counted (chart page: each one with its record)</span></h3>${out.join("")}` : "";
}

/* 3.32 Market temperature: which side has the heat now (red / green) and how hot (live/temperature.py) */
function tempHtml(t, small) {
  if (!t || t.temp == null) return "";
  const pos = Math.max(0, Math.min(100, 50 + t.temp / 2));
  const col = t.side === "green" ? "up" : t.side === "red" ? "down" : "muted";
  const bar = `<div title="−100 red (sellers) … +100 green (buyers)" style="position:relative;height:8px;border-radius:4px;margin:6px 0;background:linear-gradient(90deg,var(--down,#d64545),var(--line,#8888) 50%,var(--up,#1f9d55))"><i style="position:absolute;left:calc(${pos}% - 5px);top:-3px;width:10px;height:14px;border-radius:3px;background:var(--fg,#222);border:2px solid var(--bg,#fff)"></i></div>`;
  const parts = t.parts ? Object.entries({ breadth: "stocks up", vwap: "above VWAP", last30: "up in 30 min", nifty_vwap: "Nifty vs VWAP", bank_vwap: "Bank Nifty vs VWAP", vix: "VIX", highs_lows: "at highs vs lows" })
    .filter(([k]) => t.parts[k] != null).map(([k, l]) => `<span class="nw" style="display:inline-block;margin-right:10px"><span class="${t.parts[k] > 0 ? "up" : t.parts[k] < 0 ? "down" : "muted"}">${t.parts[k] > 0 ? "+" : ""}${t.parts[k]}</span> ${l}</span>`).join(" ") : "";
  return `<p style="margin:0"><b class="${col}" style="font-size:1.25em">${t.temp > 0 ? "+" : ""}${t.temp}</b> <b>${esc(t.text || "")}</b> · heat <b>${t.heat ?? "–"}</b>/100${t.heat_word ? ` (${esc(t.heat_word)})` : ""}</p>${bar}
    ${small ? "" : `<p class="small" style="margin:2px 0">${parts}</p>`}${t.tip ? `<p class="small muted" style="margin:2px 0">${esc(t.tip)}</p>` : ""}`;
}
async function loadTempMini() {
  const el = $("#lv-temp"); if (!el) return;
  let d; try { d = await api("/api/temperature"); } catch (_) { return; }
  if (!d.now || d.now.temp == null) { el.style.display = "none"; return; }
  el.style.display = "";
  const sec = (d.now.sectors || []);
  const ups = sec.filter((x) => x.temp > 0).slice(0, 3), dns = sec.filter((x) => x.temp < 0).slice(-3).reverse();
  const chips = sec.length ? `<p class="small" style="margin:4px 0 0">${ups.map((x) => `<span class="nw up" style="display:inline-block;margin-right:10px">▲ ${esc(x.sector)} ${x.chg >= 0 ? "+" : ""}${x.chg}%</span>`).join(" ")} ${dns.map((x) => `<span class="nw down" style="display:inline-block;margin-right:10px">▼ ${esc(x.sector)} ${x.chg >= 0 ? "+" : ""}${x.chg}%</span>`).join(" ")}</p>` : "";
  el.innerHTML = `<h3 style="margin:0 0 4px">Market temperature <span class="muted small">${d.now.stocks} F&amp;O stocks, now · <a href="#/moves">details</a></span></h3>${tempHtml(d.now)}${chips}`;
}

/* 3.31 Expected move today: how big the index's day should be (lab/expmove.py), from the facts known before the open */
function emLine(em) {
  if (!em || !Object.keys(em).length) return "";
  const one = (s, r) => `<b>${s === "NIFTY" ? "Nifty" : "Bank Nifty"}</b> ~${r.pct}% <small class="muted">(${fk(r.pts)} pts; ${r.lo_pct}–${r.hi_pct}%, normal ${r.normal_pct}%)</small>`;
  const n = em.NIFTY || em.BANKNIFTY;
  return `<p style="margin:2px 0">Expected move today: <b>${esc(n.word)}</b> · ${Object.entries(em).map(([s, r]) => one(s, r)).join(" · ")}${(n.why || []).length ? `<br><small class="muted">Why: ${esc(n.why.join("; "))}. Size only, not direction.</small>` : ""}</p>`;
}

/* 3.28 Opening estimate: where Nifty opens (GIFT Nifty since Nifty's close, or the pre-open), shown 08:30-10:30 */
async function loadGapMini() {
  const el = $("#lv-gap"); if (!el) return;
  let d; try { d = await api("/api/opengap"); } catch (_) { return; }
  const now = new Date(); const ist = new Date(now.getTime() + (now.getTimezoneOffset() + 330) * 60000);
  const hm = `${String(ist.getHours()).padStart(2, "0")}:${String(ist.getMinutes()).padStart(2, "0")}`;
  const r = d.rules || {}, e = d.est, a = d.after_open, rec = d.record || {}, g = d.today;
  if (!e || !e.open || hm < (r.show_from || "00:00") || hm > (r.show_until || "10:30")) { el.style.display = "none"; return; }
  const cls = e.pts >= 0 ? "up" : "down";
  el.style.display = "";
  const done = g && g.open ? `<p style="margin:2px 0"><b>Opened ${Number(g.open).toLocaleString("en-IN")}</b> (${g.gap_pct >= 0 ? "+" : ""}${g.gap_pct}%): ${esc(g.src || "")}${g.at ? ` at ${esc(g.at)}` : ""} said ${Number(g.est_open).toLocaleString("en-IN")} (${g.miss_pts >= 0 ? "+" : ""}${g.miss_pts} points)${g.gift_open ? `; GIFT Nifty${g.gift_at ? ` at ${esc(g.gift_at)}` : ""} said ${Number(g.gift_open).toLocaleString("en-IN")} (${g.gift_miss_pts >= 0 ? "+" : ""}${g.gift_miss_pts})` : ""}.</p>` : "";
  el.innerHTML = `<h3 style="margin:0 0 4px">Opening estimate <span class="muted small">Nifty, from ${esc(e.src || "")} at ${esc(e.at || "")} · updated ${hm}</span></h3>${done}
    <p style="margin:2px 0"><b>${esc(e.word)}</b>: Nifty around <b>${Number(e.open).toLocaleString("en-IN")}</b> <span class="${cls}">(${e.pts >= 0 ? "+" : ""}${e.pts} points, ${e.gap_pct >= 0 ? "+" : ""}${e.gap_pct}%)</span> <small class="muted">± ${e.band_pts} usually · yesterday ${Number(e.prev).toLocaleString("en-IN")}</small></p>
    ${e.gift_now ? `<p class="small muted" style="margin:2px 0">GIFT Nifty ${Number(e.gift_now).toLocaleString("en-IN")}${e.gift_at ? ` (last trade ${esc(e.gift_at)})` : " now"} vs ${Number(e.gift_ref).toLocaleString("en-IN")} at Nifty's close (${e.gift_gap_pct >= 0 ? "+" : ""}${e.gift_gap_pct}%)${d.pressure && d.pressure.implied_pct != null ? ` · global markets ${d.pressure.implied_pct >= 0 ? "+" : ""}${d.pressure.implied_pct}% (weak read)` : ""}</p>` : ""}
    ${a ? `<p class="small" style="margin:2px 0">A ${esc(d.bucket)} gap, ${a.days} days since ${esc((d.stats_span || [])[0] || "")}: filled by 10:00 on <b>${a.fill_by_10}%</b>, by noon ${a.fill_by_12}%, by the close ${a.fill_by_close}%; the day closed beyond its open the gap's way ${a.closed_gap_way}% (the gap doesn't tell the day's direction).</p>` : ""}
    ${(d.gapfill || []).length ? `<p class="small muted" style="margin:2px 0">Every F&amp;O stock and index on ${esc(daySpan(d.gapfill_dates) || "the recorded days")}, gap filled the same day: ${d.gapfill.map((g_) => `${esc(g_.bin)} <b>${g_.filled_pct}%</b>`).join(" · ")}.</p>` : ""}
    ${emLine(d.expmove)}
    ${vix16Line(d.vix16)}
    ${rec.days ? `<p class="small muted" style="margin:2px 0">Record: ${rec.days} morning${rec.days === 1 ? "" : "s"}: the last estimate before 9:15 missed ${rec.avg_miss_pts} points on average${rec.gift_days ? `; GIFT alone (before 9:05) ${rec.gift_avg_miss_pts}, direction right ${rec.gift_sign_right} of ${rec.gift_sign_n}` : ""}.</p>` : ""}`;
}

/* 3.27 In play today: the 09:20 list of stocks most likely to make the day's big moves (live/inplay.py) */
async function loadInplayMini() {
  const el = $("#lv-inplay"); if (!el) return;
  let d; try { d = await api("/api/inplay"); } catch (_) { return; }
  const rows = (d && d.rows) || [];
  if (!rows.length) { el.style.display = "none"; return; }
  const pc = (x) => x == null ? "–" : `<span class="${x >= 0 ? "up" : "down"}">${x >= 0 ? "+" : ""}${Number(x).toFixed(2)}%</span>`;
  el.style.display = "";
  el.innerHTML = `<h3 style="margin:0 0 4px">In play today <span class="muted small">picked at ${esc(d.at || "09:20")}: the stocks most likely to make today's big moves (not which way)</span></h3>
    <div class="small">${rows.map((r) => `<span class="nw" style="display:inline-block;margin:2px 10px 2px 0"><a href="#/chart/${encodeURIComponent(r.sym)}"><b>${esc(r.sym)}</b></a> ${pc(r.chg_now ?? r.chg_pct)}${(r.up || r.down) ? ` <small class="muted">alerts ${r.up}↑ ${r.down}↓</small>` : ""}</span>`).join("")}</div>`;
}

function setupCard() {
  const s = L.snap.status;
  return `<div class="empty" style="max-width:none"><h2>Connect live data</h2>
    <p>Live prices come from your free Upstox account. Set it up once, then log in each morning (Upstox needs a fresh login every day).</p>
    <div class="btn-row"><a class="btn primary" href="#/connect">Set up Upstox</a><button class="btn" data-live-start="sim">Try the simulator first</button></div>
    <p class="note">The simulator plays a made-up trading day with real-looking moves, so you can learn the screens before connecting. ${s.state === "error" ? `<br><b class="down">${esc(s.message)}</b>` : ""}</p></div>`;
}

function extraIdx(x) {
  // Sensex (Upstox live, else Yahoo) and GIFT Nifty (NSE IX near-month future) beside the main index cards
  if (!x || !x.length) return "";
  const row = (k, v) => v ? `<div><dt>${k}</dt><dd>${v}</dd></div>` : "";
  const pts = (v) => v == null ? "" : `<small class="${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : ""}${fx(v)}</small>`;
  return `<div class="xcards">${x.map((c) => {
    const e = c.ext || {};
    const giftGap = c.vs_nifty != null ? `<span class="${c.vs_nifty >= 0 ? "up" : "down"}" title="GIFT Nifty minus Nifty ${c.vs_nifty_when === "now" ? "now (futures premium)" : "at its last close (hint for the next open)"}">${c.vs_nifty >= 0 ? "+" : ""}${fx(c.vs_nifty)} pts</span> <small class="muted">${c.vs_nifty_when === "now" ? "now" : "close"} ${fx(c.nifty_ref)}</small>` : "";
    const grid = [row("Change", c.chg != null ? pts(c.chg) : ""), row("Open", c.open ? fx(c.open) : ""), row("Prev close", c.prev ? fx(c.prev) : ""),
      row("Day range", c.day_l && c.day_h ? `${fx(c.day_l)} – ${fx(c.day_h)}` : ""), row("52 weeks", e.hi52 ? `${fk(Math.round(e.lo52))} – ${fk(Math.round(e.hi52))}` : ""),
      row("All-time high", e.ath ? `${fk(Math.round(e.ath))} <small class="muted">${esc(e.ath_date || "")}</small>` : ""),
      row("Avg price", c.atp ? fx(c.atp) : ""), row("Contracts", c.contracts ? fk(Math.round(c.contracts)) : ""),
      row(c.name === "GIFT Nifty" ? "vs Nifty" : "", giftGap)].join("");
    const lv = c.levels || {};
    const sr = (lv.support || []).length ? `<p class="small" style="margin:6px 0 0"><span class="down">R</span> ${(lv.resistance || []).slice(0, 2).map((z) => fk(Math.round(z.price))).join(" · ") || "–"} &nbsp; <span class="up">S</span> ${(lv.support || []).slice(0, 2).map((z) => fk(Math.round(z.price))).join(" · ")}</p>` : "";
    return `<div class="xcard"><span>${esc(c.name)} ${mkPill(c.mkt)}</span>
      <b>${c.spot != null ? fx(c.spot) : "–"}</b> ${c.chg_pct != null ? `<em class="${c.chg_pct >= 0 ? "up" : "down"}">${c.chg_pct >= 0 ? "+" : ""}${c.chg_pct.toFixed(2)}%</em>` : ""}
      ${grid ? `<dl class="ic-grid xc-grid">${grid}</dl>` : ""}${sr}
      <small class="muted">${esc(c.src || "")}${c.expiry ? ` · expiry ${esc(c.expiry)}` : ""}${c.at ? ` · ${esc(c.at.slice(-8, -3))}` : ""}</small></div>`; }).join("")}</div>`;
}

/* 2.40: the indication tile takes whatever is left of its row in the market strip (no empty box beside it) */
function fitIndTile() {
  const strip = document.querySelector(".mstrip"), tile = strip && strip.querySelector(".ms-ind");
  if (!tile) return;
  tile.style.gridColumn = "";
  const cols = getComputedStyle(strip).gridTemplateColumns.split(" ").filter(Boolean).length || 1;
  let used = 0;
  for (const el of strip.children) {
    if (el === tile) break;
    const span = /span (\d+)/.exec(getComputedStyle(el).gridColumnStart + " " + getComputedStyle(el).gridColumnEnd);
    const w = Math.min(cols, span ? parseInt(span[1], 10) : 1);
    used = (used % cols) + w > cols ? w : used + w;          // an item that does not fit starts a new row
  }
  const left = cols - (used % cols);
  tile.style.gridColumn = `span ${left === 0 ? cols : left}`;
}
window.addEventListener("resize", () => { clearTimeout(window._fitT); window._fitT = setTimeout(fitIndTile, 150); });

/* 2.40: India market indication (live/indication.py): one word for the whole Indian market, AI every 15 min */
function indTile(v) {
  if (!v) return "";
  const x = v.latest;
  const col = (w) => (w === "Gap up" || w === "Positive" ? "up" : w === "Gap down" || w === "Negative" ? "down" : "");
  const hhmm = (iso) => { try { return new Date(iso).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false }); } catch (_) { return ""; } };
  const nextTxt = v.next ? (new Date(v.next).toDateString() === new Date().toDateString() ? hhmm(v.next) : `${new Date(v.next).toLocaleDateString("en-IN", { weekday: "short" })} ${hhmm(v.next)}`) : "";
  const rec = v.record || {};
  const ph = x ? ({ "pre-open": "pre-open", session: "market hours", closed: "after the close" }[x.phase] || x.phase) : "";
  const tag = x ? (x.by === "AI" ? `<em class="ind-tag">AI suggestion</em>` : `<em class="ind-tag rules" title="${esc(x.error || "AI off")}">rules</em>`) : "";
  return `<div class="ms-item ms-ind"><span>India market ${tag}</span>
    ${x ? `<b class="ind-word ${col(x.word)}">${esc(x.word)}</b><small class="ind-line">${esc(x.line)}</small>
      ${x.insiders && x.insiders.n ? `<small class="ind-ins" title="Promoters, directors and key managers trading in the market (SEBI disclosures, ₹50 lakh+), last ${x.insiders.days} days. Background only."><a href="#/insiders">Insiders ${x.insiders.days}d</a>: bought ₹${x.insiders.buy_cr} cr · sold ₹${x.insiders.sell_cr} cr${(x.insiders.top || []).length ? ` · ${x.insiders.top.slice(0, 2).map((t) => `${esc(t.sym)} ${t.net_cr >= 0 ? "+" : ""}${t.net_cr}`).join(", ")}` : ""}</small>` : ""}
      <small>${esc(ph)} · ${esc(x.day === todayIso() ? x.at : `${dayShort(x.day)} ${x.at}`)}${v.busy ? " · updating…" : nextTxt ? ` · next ${esc(nextTxt)}` : ""}${rec.open_n ? ` · open call right ${rec.open_right} of ${rec.open_n} days` : ""}</small>`
      : `<b class="ind-word">–</b><small>${v.busy ? "Reading the market…" : `First reading at ${esc(nextTxt || "8:30")}.`}</small>`}</div>`;
}

/* World markets that move India (Yahoo, about a minute behind): grouped cards, refreshed every 30 s */
function worldBoard(w) {
  if (!w || !(w.groups || []).length) return `<div id="lv-world"></div>`;
  const sp = (a, up) => { if (!a || a.length < 2) return ""; const lo = Math.min(...a), hi = Math.max(...a), r = hi - lo || 1;
    return `<svg viewBox="0 0 60 16" class="spark" aria-hidden="true"><polyline fill="none" stroke="${up ? C.up : C.down}" stroke-width="1.3" points="${a.map((v, i) => `${(i / (a.length - 1)) * 60},${15 - ((v - lo) / r) * 13}`).join(" ")}"/></svg>`; };
  const pr = w.pressure || {};
  const word = pr.label ? pr.label.charAt(0).toUpperCase() + pr.label.slice(1) : "";
  const drv = (pr.drivers || []).slice(0, 3).map((d) => `${esc(d.name)} ${d.move >= 0 ? "+" : ""}${Number(d.move).toFixed(1)}%`).join(", ");
  return `<div id="lv-world" class="panel tight wboard"><div class="toolbar" style="margin:0 0 6px"><h3 style="margin:0">World markets ${asOf(w.fetched)}</h3>
      ${pr.implied_pct != null ? `<span class="small">Global pressure on Nifty: <b class="${pr.implied_pct > 0.1 ? "up" : pr.implied_pct < -0.1 ? "down" : ""}">${esc(word)}</b> <span class="${pr.implied_pct >= 0 ? "up" : "down"}">(${pr.implied_pct >= 0 ? "+" : ""}${pr.implied_pct}%)</span>${drv ? ` <span class="muted">· from ${drv}</span>` : ""}</span>` : ""}
      <a class="small" href="#/world">World page →</a></div>
    ${w.groups.map((g) => `<h4 class="wb-group">${esc(g.group)}</h4><div class="wb-grid">${g.items.map((x) => `<a class="wb" href="#/world" title="${x.day_l && x.day_h ? `Day ${fx(x.day_l)} – ${fx(x.day_h)}` : ""}${x.hi52 ? ` · 52 weeks ${fx(x.lo52)} – ${fx(x.hi52)}` : ""}${x.ath ? ` · all-time high ${fx(x.ath)}` : ""}">
        <span>${esc(x.name)} ${mkPill(x.mkt)}</span><b>${fx(x.last)}</b> ${fpc(x.chg_pct)}${sp(x.spark, (x.chg_pct || 0) >= 0)}
        ${x.day_l && x.day_h ? `<small class="muted">${fx(x.day_l)} – ${fx(x.day_h)}</small>` : ""}${x.ts ? `<small class="muted">price at ${clockTs(x.ts).slice(0, 5)}</small>` : ""}</a>`).join("")}</div>`).join("")}
    <p class="muted small" style="margin:6px 0 0">Yahoo, about 1 minute behind${w.updated ? ` · updated ${hm(w.updated)}` : ""}. Hover a card for its day, 52-week and all-time range.</p></div>`;
}

async function loadWorldBoard() {
  try { L.world = await api("/api/live/markets"); } catch (_) { return; }
  const el = $("#lv-world"); if (el) el.outerHTML = worldBoard(L.world);
}

function watchStrip(w) {
  if (!w || !w.length) return "";
  const sp = (a) => { if (!a || a.length < 2) return ""; const lo = Math.min(...a), hi = Math.max(...a), r = hi - lo || 1;
    return `<svg viewBox="0 0 60 18" class="spark" aria-hidden="true"><polyline fill="none" stroke="${a[a.length - 1] >= a[0] ? C.up : C.down}" stroke-width="1.4" points="${a.map((v, i) => `${(i / (a.length - 1)) * 60},${16 - ((v - lo) / r) * 14}`).join(" ")}"/></svg>`; };
  return `<div class="watch-strip" aria-label="US markets">${w.map((x) => `<a class="watch" href="#/world"><span>${esc(x.name)}</span><b>${fx(x.last)}</b> ${fpc(x.chg_pct)}${sp(x.spark)}<small>${x.ts ? hm(x.ts) : ""}</small></a>`).join("")}
    <span class="muted small watch-note">Yahoo, about 1 min behind</span></div>`;
}

function renderLive(force = false) {
  const bar = $("#lv-bar"), body = $("#lv-body");
  if (!bar || !body || !L.snap) return;
  const ae = document.activeElement;
  if (!force && ae && body.contains(ae) && ae.tagName === "BUTTON") return;   // don't re-render under a click
  if (!force && body.querySelector("details.story[open]")) return;             // reading a story: hold still
  bar.innerHTML = statusBar(); bindLiveButtons(bar);
  const s = L.snap;
  if (!s.status.running && !s.indices.length && !s.status.logged_in) {
    body.innerHTML = extraIdx(s.extra) + worldBoard(L.world) + setupCard();
    bindLiveButtons(body); return;
  }
  const nx = (s.session || {}).next, autoTxt = nextSessionText(s.session);       // 2.48: by the NSE calendar
  const closedNote = !s.status.running && s.last_session && s.last_session.asof ? `<p class="banner small">Scanner off: showing the last session (${new Date(s.last_session.asof * 1000).toLocaleString("en-IN", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false })}). ${autoTxt}</p>` : !s.status.running ? `<p class="banner small">Scanner off. ${autoTxt}</p>` : "";
  const pulse = s.pulse || {};
  const pulseHTML = pulse.ai ? fmtAI(pulse.ai) + `<p class="muted small">AI pulse at ${hm(pulse.ts)}</p>` : (pulse.lines || []).map((l) => `<p>${esc(l)}</p>`).join("") || `<p class="muted">Building the picture…</p>`;
  const nFocus = L.alerts.filter(isFocus).length;
  const mv = s.movers || { hot: [], gainers: [], losers: [] };
  const tab = LS.get("moversTab", "hot");
  const mrows = (mv[tab] || []).map((m) => `<tr class="click" data-sym="${esc(m.sym)}"><td><b>${esc(m.sym)}</b></td><td class="r" data-lp="${esc(m.sym)}">${fx(m.spot)}</td><td class="r" data-lpc="${esc(m.sym)}">${fpc(m.chg_pct)}</td><td class="r">${m.rel_vol ? m.rel_vol.toFixed(1) + "×" : "–"}</td><td class="r">${m.heat ?? "–"}</td></tr>`).join("");
  const pp = s.paper;
  const news = (s.news || []).slice(0, 8).map((n) => `<li><a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.title)}</a><span class="muted small"> ${esc(n.source)} · ${hm(n.ts)}${n.syms && n.syms.length ? " · " + n.syms.map(esc).join(", ") : ""}</span></li>`).join("");
  const mk = s.market || {}, br = mk.breadth, cx = s.context || {};
  const off = s.status && !s.status.running && s.last_session;      // 2.38: each block says when its data is from
  const T = asOf(off ? s.last_session.asof : s.fetched, off ? "Last session's data" : "Data fetched at");
  const fii = cx.fii, fd = cx.fii_dii || {};
  const g = Object.fromEntries((cx.global || []).map((x) => [x.name, x]));
  const reg = mk.regime;
  const strip = `<div class="mstrip">
    <div class="ms-item"><span>NSE ${mkPill(s.nse)}</span><b>${clockTs(off ? s.last_session.asof : s.fetched)}</b><small>${off ? "last session's data" : "data fetched"}</small></div>
    ${reg ? `<div class="ms-item ms-wide"><span>Day type</span><b>${esc(reg.label)}</b><small>${esc(reg.detail || "")}</small></div>` : ""}
    ${br ? `<div class="ms-item"><span>Breadth</span><b><span class="up">${br.adv}</span> / <span class="down">${br.dec}</span></b>
      <div class="adbar"><i style="width:${(br.adv / Math.max(1, br.adv + br.dec)) * 100}%"></i></div><small>${br.above_vwap} of ${br.n} above VWAP</small></div>
      <div class="ms-item"><span>F&amp;O buildups</span><b><span class="up">${br.long_buildup}</span> long · <span class="down">${br.short_buildup}</span> short</b><small>${br.short_covering} covering · ${br.long_unwinding} unwinding</small></div>` : ""}
    ${fii ? `<div class="ms-item"><span>FII index futures</span><b class="${fii.fut_long_pct >= 50 ? "up" : "down"}">${fii.fut_long_pct}% long</b><small>${fii.fut_net_chg != null ? `${fii.fut_net_chg > 0 ? "+" : ""}${fk(fii.fut_net_chg)} contracts ${cx.fii_date ? `on ${esc(dayLabel(cx.fii_date))}` : "in the last report"}` : ""}</small></div>` : ""}
    ${fd.FII ? `<div class="ms-item"><span>Cash (${esc(dayLabel(fd.FII.date))})</span><b>FII <span class="${fd.FII.net >= 0 ? "up" : "down"}">${fd.FII.net >= 0 ? "+" : ""}${fk(Math.round(fd.FII.net))}</span> · DII <span class="${(fd.DII || {}).net >= 0 ? "up" : "down"}">${(fd.DII || {}).net >= 0 ? "+" : ""}${fk(Math.round((fd.DII || {}).net || 0))}</span></b><small>₹ crore</small></div>` : ""}
    ${g["US S&P 500 fut"] ? `<div class="ms-item"><span>Global</span><b>US ${fpc(g["US S&P 500 fut"].chg_pct, 1)} · Crude ${fpc((g["Brent crude"] || {}).chg_pct, 1)}</b><small>USD/INR ${g["USD/INR"] ? g["USD/INR"].last.toFixed(2) : "–"}</small></div>` : ""}
    ${cx.ban && cx.ban.length ? `<div class="ms-item"><span>F&amp;O ban</span><b class="down">${cx.ban.slice(0, 4).map(esc).join(", ")}${cx.ban.length > 4 ? "…" : ""}</b><small><a href="#/context">Market context →</a></small></div>` : ""}
    ${indTile(s.indication)}
  </div>`;
  const secs = (mk.sectors || []).filter((x) => x.n >= 2);
  const secHTML = secs.length ? `<div class="panel tight"><h3>Sectors ${T}</h3><div class="sectors">${secs.slice(0, 12).map((x) => `<div class="sec" style="--c:${Math.max(-3, Math.min(3, x.chg))}" title="${x.up} of ${x.n} up · best ${esc(x.best[0])} ${x.best[1].toFixed(1)}% · worst ${esc(x.worst[0])} ${x.worst[1].toFixed(1)}%"><span>${esc(x.sector)}</span><b>${x.chg > 0 ? "+" : ""}${x.chg.toFixed(2)}%</b></div>`).join("")}</div></div>` : "";
  const ctab = LS.get("contribTab", "BANKNIFTY");
  const cb = (mk.contrib || {})[ctab];
  const maxPts = cb ? Math.max(1, ...cb.rows.map((r) => Math.abs(r.points))) : 1;
  const contribHTML = mk.contrib && Object.keys(mk.contrib).length ? `<div class="panel tight"><div class="toolbar" style="margin:0 0 6px"><h3>Who is moving the index ${T}</h3>
      <div class="seg small-seg">${Object.keys(mk.contrib).map((k) => `<button data-ctab="${k}" aria-pressed="${ctab === k}">${k === "BANKNIFTY" ? "Bank Nifty" : "Nifty"}</button>`).join("")}</div></div>
    ${cb ? `<div class="contrib">${cb.rows.slice(0, 8).map((r) => `<div class="cb-row"><span>${esc(r.sym)}</span><div class="cb-bar"><i class="${r.points >= 0 ? "pos" : "neg"}" style="width:${Math.abs(r.points) / maxPts * 50}%;${r.points >= 0 ? "left:50%" : `right:50%`}"></i></div><b class="${r.points >= 0 ? "up" : "down"}">${r.points > 0 ? "+" : ""}${r.points.toFixed(0)}</b></div>`).join("")}</div>
      <p class="muted small" style="margin:6px 0 0">Points from index moves × approximate weights. These explain ${cb.explained > 0 ? "+" : ""}${cb.explained.toFixed(0)} of the ${cb.actual > 0 ? "+" : ""}${cb.actual.toFixed(0)}-point move.</p>` : ""}</div>` : "";
  body.innerHTML = `${closedNote}${strip}
    <div class="icards">${s.indices.slice(0, 4).map(indexCard).join("")}</div>
    ${extraIdx(s.extra)}${dhanStrip(s.dhan)}
    ${worldBoard(L.world)}
    <div class="live-grid">
      <section>
        ${eventsMini(L.eventsMini)}
        ${boardMini(L.boardMini)}
        ${brainCard(L.brain, { button: true })}
        <div class="panel pulse"><h3>Market pulse ${T}</h3>${pulseHTML}</div>
        ${contribHTML}${secHTML}
        <p class="small"><a href="#/alerts">Alerts${L.alerts.length ? ` (${nFocus} in focus · ${L.alerts.length} today)` : ""} →</a></p>
      </section>
      <aside>
        <div class="panel tight"><div class="toolbar" style="margin:0 0 6px"><h3>Movers ${T}</h3>
          <div class="seg small-seg">${[["hot", "Most active"], ["gainers", "Gainers"], ["losers", "Losers"]].map(([k, l]) => `<button data-mtab="${k}" aria-pressed="${tab === k}">${l}</button>`).join("")}</div></div>
          <table class="mini"><thead><tr><th>Stock</th><th class="r">Price</th><th class="r">Chg</th><th class="r">Vol</th><th class="r">Heat</th></tr></thead><tbody>${mrows}</tbody></table>
          <a class="small" href="#/scanner">Open full scanner →</a></div>
        ${pp ? `<a class="panel tight paperbox" href="#/paper"><h3>${["sim","replay"].includes(s.status?.source) ? "Paper trading" : "Paper A"}${pp.guard && pp.guard.blocked ? ` <span class="pill p-down">Stopped for today</span>` : ""} ${T}</h3><div class="pb-row"><div><span>Booked</span><b class="${pp.net >= 0 ? "up" : "down"}">${rupees(pp.net)}</b></div><div><span>Open</span><b class="${pp.unreal >= 0 ? "up" : "down"}">${rupees(pp.unreal)}</b></div><div><span>Trades</span><b>${pp.n}${pp.open ? ` <small class="muted">+${pp.open} open</small>` : ""}</b></div><div><span>Win rate</span><b>${pp.win_rate != null ? pp.win_rate + "%" : "–"}</b></div></div></a>` : ""}
        <div class="panel tight"><h3>Market news ${asOf(s.fetched)}</h3><ul class="news">${news || `<li class="muted">Loading headlines…</li>`}</ul></div>
      </aside>
    </div>`;
  bindLiveButtons(body);
  body.querySelectorAll("[data-mtab]").forEach((b) => b.onclick = () => { LS.set("moversTab", b.dataset.mtab); renderLive(true); });
  body.querySelectorAll("[data-ctab]").forEach((b) => b.onclick = () => { LS.set("contribTab", b.dataset.ctab); renderLive(true); });
  body.querySelectorAll("[data-brain-run]").forEach((b) => b.onclick = async () => { b.disabled = true; b.textContent = "Thinking…"; try { L.brain = await post("/api/brain/run", {}); renderLive(true); } catch (e) { toast(e.message); b.disabled = false; } });
  body.querySelectorAll("tr[data-sym]").forEach((tr) => tr.onclick = () => { location.hash = `#/sym?s=${encodeURIComponent(tr.dataset.sym)}`; });
  fitIndTile();
  lpApply(); if (L.snap.status && L.snap.status.running) lpStream();      // 2.69: the streamed prices stay on top
}

/* ---------------- page: Scanner */
const SCAN_COLS = [
  ["sym", "Symbol", (m) => `<b>${esc(m.sym)}</b>${m.is_index ? ` <span class="pill p-idx">Index</span>` : ""}`, false],
  ["spot", "Price", (m) => `${fx(m.spot)}${m.px_ts ? `<br>${pxTime(m)}` : ""}`, true],
  ["chg_pct", "Day", (m) => fpc(m.chg_pct), true],
  ["ret_5m", "5 min", (m) => fpc(m.ret_5m), true],
  ["vs_vwap_pct", "vs VWAP", (m) => fpc(m.vs_vwap_pct), true],
  ["rel_vol", "Volume", (m) => (m.rel_vol ? `<span class="${m.rel_vol >= 2 ? "hot" : ""}">${m.rel_vol.toFixed(1)}×</span>` : "–"), true],
  ["fut_oi_chg", "Fut OI", (m) => fpc(m.fut_oi_chg, 1), true],
  ["buildup", "Buildup", (m) => (m.buildup ? `<span class="pill ${m.buildup_sign > 0 ? "p-up" : "p-down"}">${esc(m.buildup)}</span>` : ""), false],
  ["atm_iv", "ATM IV", (m) => (m.atm_iv ? m.atm_iv.toFixed(1) + "%" : "–"), true],
  ["iv_chg_15m", "IV 15m", (m) => (m.iv_chg_15m != null ? `<span class="${m.iv_chg_15m > 1 ? "down" : ""}">${m.iv_chg_15m > 0 ? "+" : ""}${m.iv_chg_15m.toFixed(1)}</span>` : "–"), true],
  ["pcr", "PCR", (m) => (m.pcr != null ? m.pcr.toFixed(2) : "–"), true],
  ["iv_hv", "IV/HV", (m) => (m.iv_hv ? `<span class="${m.iv_hv >= 1.3 ? "down" : m.iv_hv <= 1 ? "up" : ""}" title="Option IV vs 20-day realised volatility: above 1.3 = options expensive">${m.iv_hv.toFixed(2)}</span>` : "–"), true],
  ["flow", "Flow 5m", (m) => (m.flow != null ? `<span class="${m.flow > 30 ? "up" : m.flow < -30 ? "down" : "muted"}" title="Buyer minus seller initiated volume, last 5 minutes">${m.flow > 0 ? "+" : ""}${Math.round(m.flow)}%</span>` : "–"), true],
  ["unusual", "Unusual", (m) => (m.unusual ? `<span class="pill p-sig">${m.unusual}</span>` : ""), true],
  ["score", "Bias", (m) => (m.score != null ? `<span class="${m.score >= 15 ? "up" : m.score <= -15 ? "down" : "muted"}">${m.score > 0 ? "+" : ""}${m.score}</span>` : "–"), true],
  ["heat", "Heat", (m) => (m.heat != null ? `<span class="heat" style="--h:${m.heat}">${m.heat}</span>` : "–"), true],
];
const SCAN_FILTERS = {
  all: ["All", () => true],
  long: ["Long buildup", (m) => m.buildup === "Long buildup"],
  short: ["Short buildup", (m) => m.buildup === "Short buildup"],
  cover: ["Short covering", (m) => m.buildup === "Short covering"],
  unusual: ["Unusual options", (m) => m.unusual > 0],
  volume: ["Volume 2×+", (m) => (m.rel_vol || 0) >= 2],
  buyers: ["Buyers aggressive", (m) => (m.flow || 0) >= 40],
  sellers: ["Sellers aggressive", (m) => (m.flow || 0) <= -40],
  cheap: ["Options cheap", (m) => m.iv_hv != null && m.iv_hv <= 1],
  bull: ["Bullish bias", (m) => (m.score || 0) >= 40],
  bear: ["Bearish bias", (m) => (m.score || 0) <= -40],
};

async function pageScanner() {
  stopPageTimer();
  L.scanMode = LS.get("scanMode", "simple");
  main.innerHTML = `<div class="toolbar"><h1 class="page-title" style="margin:0">Scanner</h1>
      <div class="seg" role="group" aria-label="View">${[["simple", "Simple"], ["detail", "Detailed"]].map(([k, l]) => `<button data-mode="${k}" aria-pressed="${L.scanMode === k}">${l}</button>`).join("")}</div></div>
    <p class="lede">Every F&amp;O stock and index, ranked by how much is happening right now. Simple view says it in words; Detailed shows the numbers. Click a row for its chart.</p>
    <details class="panel tight scan-help"><summary><b>How to read this</b></summary><ul class="small">
      <li><b>Bullish / Bearish / Mixed</b>: the scanner's combined read of trend vs VWAP, futures activity, momentum and the opening range (Bias −100 to +100).</li>
      <li><b>Volume ×</b>: today's pace vs a normal day at this time. 2× or more = big players are active.</li>
      <li><b>Fresh buying / selling</b>: futures open interest rising with price up (buyers adding) or down (sellers adding). <b>Short covering</b> = sellers exiting, often a fast rally; <b>long unwinding</b> = buyers exiting.</li>
      <li><b>Above / below VWAP</b>: above the day's average traded price = buyers in control so far.</li>
      <li><b>Unusual options</b>: heavy option trading at one strike in 5 minutes. <b>Heat</b> = how unusual all of this is together.</li>
      <li>This is a radar, not a trade: trade ideas come as alerts with a risk check.</li></ul></details>
    <div id="lv-bar"></div>
    <div class="toolbar"><div class="chips">${Object.entries(SCAN_FILTERS).map(([k, [l]]) => `<button class="chip" data-f="${k}" aria-pressed="${L.filter === k}">${l}</button>`).join("")}</div>
      <input type="search" id="scan-q" placeholder="Find a stock" value="${esc(L.q)}" aria-label="Find a stock"></div>
    <div class="table-wrap scan"><table><thead id="scan-head"></thead><tbody id="scan-body"></tbody></table></div>
    <p class="note">Heat = how unusual activity is right now (volume pace, speed of the move, futures OI change, unusual option trades). Bias = −100 (bearish) to +100 (bullish) from VWAP, buildup, momentum and opening range.</p>`;
  $("#lv-bar").innerHTML = statusBar(); bindLiveButtons($("#lv-bar"));
  main.querySelectorAll("[data-f]").forEach((b) => b.onclick = () => { L.filter = b.dataset.f; main.querySelectorAll("[data-f]").forEach((x) => x.setAttribute("aria-pressed", x === b)); drawScanner(); });
  main.querySelectorAll("[data-mode]").forEach((b) => b.onclick = () => { L.scanMode = b.dataset.mode; LS.set("scanMode", L.scanMode);
    main.querySelectorAll("[data-mode]").forEach((x) => x.setAttribute("aria-pressed", x === b)); drawScanHead(); drawScanner(); });
  drawScanHead();
  $("#scan-q").oninput = (e) => { L.q = e.target.value; drawScanner(); };
  const tick = async () => {
    if (state.page !== "scanner") return;
    try { L.scanner = await api("/api/live/scanner"); drawScanner(); } catch (_) {}
    if (state.page !== "scanner") return;                               // 2.56.2: don't take over the next page's timer
    const bar = $("#lv-bar"); if (bar && L.snap) { bar.innerHTML = statusBar(); bindLiveButtons(bar); }
    L.pageTimer = setTimeout(tick, 2000);
  };
  tick();
}

function drawScanHead() {
  const h = $("#scan-head"); if (!h) return;
  if (L.scanMode === "simple") { h.innerHTML = `<tr><th>Stock</th><th class="r">Price</th><th>Read</th><th>What is happening</th><th></th></tr>`; return; }
  h.innerHTML = `<tr>${SCAN_COLS.map(([k, l, , r]) => `<th class="${r ? "r" : ""} sortable" data-k="${k}" aria-sort="${L.sort.key === k ? (L.sort.dir > 0 ? "ascending" : "descending") : "none"}">${l}</th>`).join("")}</tr>`;
  h.querySelectorAll("th[data-k]").forEach((th) => th.onclick = () => {
    const k = th.dataset.k; L.sort = { key: k, dir: L.sort.key === k ? -L.sort.dir : (k === "sym" ? 1 : -1) };
    h.querySelectorAll("th[data-k]").forEach((x) => x.setAttribute("aria-sort", x.dataset.k === k ? (L.sort.dir > 0 ? "ascending" : "descending") : "none"));
    drawScanner();
  });
}

const BUILDUP_WORDS = { "Long buildup": "fresh buying in futures", "Short buildup": "fresh selling in futures", "Short covering": "sellers exiting (short covering)", "Long unwinding": "buyers exiting (long unwinding)" };
function scanWords(m) {
  const out = [];
  if (m.chg_pct != null) out.push(`${m.chg_pct >= 0 ? "up" : "down"} ${Math.abs(m.chg_pct).toFixed(2)}% today`);
  if (m.ret_15m != null && Math.abs(m.ret_15m) >= 0.4) out.push(`${m.ret_15m > 0 ? "rising" : "falling"} ${Math.abs(m.ret_15m).toFixed(2)}% in 15 min`);
  if (m.rel_vol != null && m.rel_vol >= 1.5) out.push(`volume ${m.rel_vol.toFixed(1)}× normal${m.rel_vol >= 2 ? " (big players active)" : ""}`);
  if (m.buildup) out.push(BUILDUP_WORDS[m.buildup] || m.buildup.toLowerCase());
  if (m.vs_vwap_pct != null) out.push(`${m.vs_vwap_pct >= 0 ? "above" : "below"} VWAP${Math.abs(m.vs_vwap_pct) >= 0.5 ? ` by ${Math.abs(m.vs_vwap_pct).toFixed(1)}%` : ""}`);
  if (m.unusual) out.push(`${m.unusual} unusual option trade${m.unusual > 1 ? "s" : ""}`);
  if (m.iv_chg_15m != null && m.iv_chg_15m >= 2) out.push(`options getting pricier (IV +${m.iv_chg_15m.toFixed(1)})`);
  return out.join(" · ");
}
function scanRead(score) {
  if (score == null) return `<span class="pill">–</span>`;
  return score >= 30 ? `<span class="pill p-up">Bullish</span>` : score <= -30 ? `<span class="pill p-down">Bearish</span>` : `<span class="pill">Mixed</span>`;
}

function drawScanner() {
  const tb = $("#scan-body"); if (!tb) return;
  const simple = L.scanMode === "simple";
  const q = L.q.trim().toUpperCase(), f = SCAN_FILTERS[L.filter][1];
  const { key, dir } = simple ? { key: "heat", dir: -1 } : L.sort;
  const rows = L.scanner.filter((m) => f(m) && (!q || m.sym.includes(q) || (m.name || "").toUpperCase().includes(q)))
    .sort((a, b) => { const x = a[key], y = b[key]; if (x == null) return 1; if (y == null) return -1; return (x > y ? 1 : x < y ? -1 : 0) * dir; });
  const cols = simple ? 5 : SCAN_COLS.length;
  tb.innerHTML = (simple
    ? rows.slice(0, 150).map((m) => `<tr class="click" data-sym="${esc(m.sym)}"><td><b>${esc(m.sym)}</b><br><small class="muted">${esc(m.name || "")}</small></td>
        <td class="r"><b data-lp="${esc(m.sym)}">${fx(m.spot)}</b> ${pxTime(m)}<br><small data-lpc="${esc(m.sym)}">${fpc(m.chg_pct)}</small></td>
        <td>${scanRead(m.score)}</td><td class="small">${esc(scanWords(m)) || "<span class='muted'>quiet</span>"}</td>
        <td class="nw small"><a href="#/chart?s=${encodeURIComponent(m.sym)}">Chart</a> · <a href="#/sym?s=${encodeURIComponent(m.sym)}">Chain</a> · <a href="#" data-watch="${esc(m.sym)}">+ Watch</a></td></tr>`).join("")
    : rows.map((m) => `<tr class="click" data-sym="${esc(m.sym)}">${SCAN_COLS.map(([k, , fn, r]) => `<td class="${r ? "r" : ""}">${fn(m)}</td>`).join("")}</tr>`).join("")) ||
    `<tr><td colspan="${cols}" class="muted">${L.scanner.length ? "Nothing matches this filter right now." : "Fills in while the live scanner runs (it starts by itself before every NSE session)."}</td></tr>`;
  tb.querySelectorAll("[data-watch]").forEach((a) => a.onclick = async (ev) => { ev.preventDefault(); ev.stopPropagation();
    try { await post("/api/watchlist", { add: a.dataset.watch }); toast(`${a.dataset.watch} added to Watchlist`); } catch (e) { toast(e.message); } });
  tb.querySelectorAll("tr[data-sym]").forEach((tr) => tr.onclick = (ev) => { if (ev.target.closest("a")) return; location.hash = `#/${simple ? "chart" : "sym"}?s=${encodeURIComponent(tr.dataset.sym)}`; });
}

/* ---------------- page: Symbol / option chain */
/* ---------------- symbol picker (indices + F&O stocks), works before the scanner starts */
async function symbolList() {
  if (L.symList && Date.now() - L.symList._at < 300000) return L.symList;
  try { L.symList = { ...(await api("/api/symbols")), _at: Date.now() }; } catch (_) { L.symList = { indices: ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"], stocks: [], _at: Date.now() }; }
  return L.symList;
}
function symbolOptions(list, sel) {
  return `<optgroup label="Indices">${list.indices.map((x) => `<option value="${esc(x)}" ${x === sel ? "selected" : ""}>${esc(x)}</option>`).join("")}</optgroup>
    <optgroup label="F&amp;O stocks">${list.stocks.map((x) => `<option value="${esc(x)}" ${x === sel ? "selected" : ""}>${esc(x)}</option>`).join("")}</optgroup>`;
}

async function pageSym() {
  stopPageTimer();
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  const sym = (params.get("s") || LS.get("lastSym", "NIFTY")).toUpperCase();
  if (L.sym !== sym) { L.sym = sym; L.expiry = null; }
  LS.set("lastSym", sym);
  const list = await symbolList();
  if (![...list.indices, ...list.stocks].includes(sym)) list.stocks = [sym, ...list.stocks];
  main.innerHTML = `<div class="sym-pick"><label class="sr-only" for="sym-pick">Symbol</label><select id="sym-pick" aria-label="Symbol">${symbolOptions(list, sym)}</select>
      <a class="btn" href="#/chart?s=${encodeURIComponent(sym)}">Chart</a><a class="btn" href="#/timemachine?s=${encodeURIComponent(sym)}">Time Machine</a></div>
    <div id="sym-body"><p class="muted">Loading ${esc(sym)}…</p></div>`;
  $("#sym-pick").onchange = (e) => { location.hash = `#/sym?s=${encodeURIComponent(e.target.value)}`; };
  const tick = async (first) => {
    if (state.page !== "sym" || L.sym !== sym) return;
    try {
      const d = await api(`/api/live/symbol/${encodeURIComponent(sym)}${L.expiry ? `?expiry=${L.expiry}` : ""}`);
      if (d && d.closed) throw new Error(d.message || "No live data yet.");
      drawSym(d, first);
      qApply(); qStream("sym");                                           // 2.71: streamed strikes move live in place
    } catch (e) {
      if (first) $("#sym-body").innerHTML = `<div class="empty"><h2>${esc(sym)}: option chain needs the live feed</h2><p>${esc(e.message)} The live scanner starts by itself before every NSE session. Meanwhile the chart shows the last session.</p><div class="btn-row"><a class="btn primary" href="#/chart?s=${encodeURIComponent(sym)}">Open last chart</a><a class="btn" href="#/live">Go to Live</a></div></div>`;
    }
    L.pageTimer = setTimeout(() => tick(false), $("#sym-body .empty") ? 20000 : 3000);
  };
  tick(true);
}

function drawSym(d, first) {
  const m = d.metrics, o = m.opt || {}, f = m.fut || {}, ch = d.chain;
  const body = $("#sym-body"); if (!body) return;
  const keepScroll = !first && $(".chain-wrap") ? $(".chain-wrap").scrollTop : null;
  const rows = ch ? ch.rows : (o.rows || []);
  const maxOI = Math.max(1, ...rows.flatMap((r) => [r.CE && r.CE.oi || 0, r.PE && r.PE.oi || 0]));
  const atm = o.atm;
  const expiries = ch ? ch.expiries : [o.expiry];
  const side = (x, s) => {
    if (!x) return s === "CE" ? `<td colspan="6"></td>` : `<td colspan="6"></td>`;
    const bar = `<span class="oibar ${s}" style="width:${((x.oi || 0) / maxOI) * 100}%"></span>`;
    const oiChg = x.oi_chg != null ? `<small class="${x.oi_chg >= 0 ? "up" : "down"}">${x.oi_chg >= 0 ? "+" : ""}${compact(x.oi_chg)}</small>` : "";
    const cells = [`<td class="r oi">${bar}<span>${compact(x.oi)}</span>${oiChg}</td>`, `<td class="r">${compact(x.vol)}</td>`, `<td class="r">${x.iv ? x.iv.toFixed(1) : "–"}</td>`,
      `<td class="r ltp">${x.live && x.key ? `<span data-qx="${esc(x.key)}" class="q-live" title="Live (streamed)">${fx(x.ltp)}</span>` : fx(x.ltp)}${x.key ? `<span class="bs"><button class="b" data-bs="${esc(x.key)}" data-d="1" title="Paper BUY 1 lot">B</button><button class="s" data-bs="${esc(x.key)}" data-d="-1" title="Paper SELL (exit if you hold it, else short)">S</button></span>` : ""}</td>`, `<td class="r">${fpc(x.chg_pct, 1)}</td>`, `<td class="r muted">${x.delta != null ? x.delta.toFixed(2) : ""}</td>`];
    return (s === "CE" ? cells : cells.slice().reverse()).join("");
  };
  const chainRows = rows.map((r) => {
    const itmCE = r.strike < m.spot, itmPE = r.strike > m.spot;
    const tags = [r.strike === o.max_pain ? `<span class="tag">Max pain</span>` : "", r.strike === o.resistance ? `<span class="tag t-down">Resistance</span>` : "", r.strike === o.support ? `<span class="tag t-up">Support</span>` : ""].join("");
    return `<tr class="${r.strike === atm ? "atm" : ""}"><td class="ce-side ${itmCE ? "itm" : ""}" hidden></td>${side(r.CE, "CE").replace(/<td class="/g, `<td class="${itmCE ? "itm " : ""}`)}<td class="strike">${fk(r.strike)}${tags}</td>${side(r.PE, "PE").replace(/<td class="/g, `<td class="${itmPE ? "itm " : ""}`)}</tr>`;
  }).join("");
  const unusual = (o.unusual || []).map((u) => `<li>${arrow(u.direction)} <b>${fk(u.strike)} ${u.side}</b> — heavy ${u.kind}: ${u.lots_5m} lots in 5 min (${u.x_pace}× pace), premium ${fp(u.prem_chg_5m, 1)}</li>`).join("");
  body.innerHTML = `
    <div class="sym-head"><div><a class="small" href="#/scanner">← Scanner</a> · <a class="small" href="#/chart?s=${encodeURIComponent(m.sym)}">Open chart</a>
      <h1 class="page-title">${esc(m.name)} <span class="muted" style="font-weight:500">${esc(m.sym)}</span></h1>
      <div class="sym-price">${fx(m.spot)} ${fpc(m.chg_pct)} ${pxTime(m)} ${f.buildup_label ? `<span class="pill ${f.buildup_sign > 0 ? "p-up" : "p-down"}">${esc(f.buildup_label)}</span>` : ""}</div></div>
      <div class="sym-bias">${biasMeter(m.score)}${m.reasons && m.reasons.length ? `<p class="ic-why">${esc(m.reasons.join(" · "))}</p>` : ""}</div></div>
    <div class="statgrid">
      ${[["VWAP", fx(m.vwap)], ["Day range", `${fx(m.day_l)} – ${fx(m.day_h)}`], ["Opening range", m.or_low ? `${fx(m.or_low)} – ${fx(m.or_high)}` : "after 9:30"],
         ["Volume pace", m.rel_vol ? m.rel_vol.toFixed(1) + "× normal" : "–"], ["5 / 15 min", `${fp(m.ret_5m)} / ${fp(m.ret_15m)}`],
         ["Futures OI", f.oi_chg_pct != null ? `${fp(f.oi_chg_pct, 1)} <small class="muted">vs ${esc(f.oi_since)}</small>` : "–"],
         ["ATM IV", o.atm_iv ? `${o.atm_iv.toFixed(1)}%${o.iv_chg_15m != null ? ` <small>(${o.iv_chg_15m > 0 ? "+" : ""}${o.iv_chg_15m.toFixed(1)} in 15m)</small>` : ""}` : "–"],
         ["Straddle / priced move", o.straddle ? `₹${fx(o.straddle)} · ±${o.exp_move_pct.toFixed(2)}%` : "–"],
         ["PCR", o.pcr != null ? o.pcr.toFixed(2) + (o.pcr_open != null ? ` <small class="muted">open ${o.pcr_open.toFixed(2)}</small>` : "") : "–"],
         ["Max pain", o.max_pain ? fk(o.max_pain) : "–"], ["Support / resistance", `<span class="up">${o.support ? fk(o.support) : "–"}</span> / <span class="down">${o.resistance ? fk(o.resistance) : "–"}</span>`],
         ["Fresh writing", `CE ${o.ce_writing ? fk(o.ce_writing) : "–"} · PE ${o.pe_writing ? fk(o.pe_writing) : "–"}`]].map(([k, v]) => `<div><span>${k}</span><b>${v}</b></div>`).join("")}
    </div>
    ${symInsights(d)}
    <div class="sym-grid">
      <div class="chart" id="sym-chart" style="height:300px"></div>
      <div class="panel tight"><h3>Unusual option activity</h3><ul class="plain">${unusual || `<li class="muted">Nothing unusual in the watched strikes right now.</li>`}</ul>
        <h3 style="margin-top:14px">Alerts</h3><ul class="plain">${d.alerts.slice(0, 6).map((a) => `<li>${hm(a.ts)} ${arrow(a.direction)} ${esc(a.title)}</li>`).join("") || `<li class="muted">None yet today.</li>`}</ul>
        ${d.news.length ? `<h3 style="margin-top:14px">News</h3><ul class="plain">${d.news.slice(0, 5).map((n) => `<li><a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.title)}</a></li>`).join("")}</ul>` : ""}</div>
    </div>
    <div class="toolbar" style="margin-top:22px"><h2 style="margin:0">Option chain <span class="muted small">${ch ? "all strikes" : esc(o.oi_scope || "")}${ch ? ` · updated ${hms(ch.fetched)}` : ""}${ch && ch.live_n ? ` · <span class="q-live">${ch.live_n} prices live</span>` : ""}</span></h2>
      <label class="field inline" title="Lots for the B / S paper buttons">Lots <input type="number" id="bs-lots" min="1" max="50" value="${L.bsLots || 1}" style="width:64px"></label>
      <label class="field inline">Expiry <select id="exp-sel">${expiries.filter(Boolean).map((e) => `<option value="${e}" ${e === (ch ? ch.expiry : o.expiry) ? "selected" : ""}>${new Date(e + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" })}</option>`).join("")}</select></label></div>
    <div class="chain-sides"><b class="ce-h">← CALLS (CE)</b><b class="pe-h">PUTS (PE) →</b></div>
    <div class="table-wrap chain-wrap"><table class="chain"><thead>
      <tr><th class="r">OI · change</th><th class="r">Volume</th><th class="r">IV</th><th class="r">LTP</th><th class="r">Chg</th><th class="r">Δ</th><th class="strike">Strike</th>
          <th class="r">Δ</th><th class="r">Chg</th><th class="r">LTP</th><th class="r">IV</th><th class="r">Volume</th><th class="r">OI · change</th></tr></thead>
      <tbody>${chainRows}</tbody></table></div>
    <p class="note"><span class="practice-only"><b>B / S</b> = paper Buy / Sell at the live price (S closes a position you hold, otherwise opens a paper short). </span>Shaded = in the money. Biggest call OI above price acts as resistance, biggest put OI below acts as support. Max pain = the expiry price where option buyers collectively lose the most.</p>`;
  $("#exp-sel").onchange = (e) => { L.expiry = e.target.value; pageSym(); };
  $("#bs-lots").onchange = (e) => { L.bsLots = Math.max(1, Number(e.target.value) || 1); };
  if (!body.dataset.bsBound) {          // paper Buy / Sell straight from the chain (one handler, survives refreshes)
    body.dataset.bsBound = "1";
    body.addEventListener("click", async (ev) => {
      const b = ev.target.closest("[data-bs]"); if (!b) return;
      ev.preventDefault(); b.disabled = true;
      try {
        const r = await post("/api/live/paper/open", { key: b.dataset.bs, direction: Number(b.dataset.d), lots: L.bsLots || 1 });
        toast(r.closed ? `Paper position closed · net ${rupees(r.closed.net)}` : `Paper ${Number(b.dataset.d) > 0 ? "BUY" : "SELL"} done · see Paper trades`);
        navPnl();
      } catch (e) { toast(e.message); }
      b.disabled = false;
    });
  }
  const wrap = $(".chain-wrap");
  if (keepScroll != null) wrap.scrollTop = keepScroll;
  else { const a = wrap.querySelector("tr.atm"); if (a) wrap.scrollTop = a.offsetTop - wrap.clientHeight / 2; }
  drawSymChart(d);
  drawGex(d);
}

function planCard(dir, lv, st) {
  if (!lv || !lv.stop) return "";
  const up = dir === "up";
  const sp = st && st.spread;
  return `<div class="plan-card ${up ? "pc-up" : "pc-down"}"><h4>${up ? "▲ If it goes up" : "▼ If it goes down"}</h4>
    <dl><div><dt>Target</dt><dd>${fx(lv.target)} <small>${lv.target_pct}%</small></dd></div>
    <div><dt>Idea wrong ${up ? "below" : "above"}</dt><dd>${fx(lv.stop)} <small>${lv.stop_pct}%</small></dd></div>
    <div><dt>Reward : risk</dt><dd>${lv.rr ?? "–"}</dd></div></dl>
    ${st ? `<p><span class="pill ${st.type === "buy" ? "p-up" : st.type === "spread" ? "p-amber" : "p-down"}">${st.type === "buy" ? "Buy the option" : st.type === "spread" ? "Use a spread" : "Skip"}</span> <small class="muted">${esc(st.why)}</small></p>
    ${st.buy ? `<p class="small">Buy ${fk(st.buy.strike)} ${st.side} @ ₹${fx(st.buy.ltp)} = ${rupees(st.buy.cost)}/lot${sp ? `<br>Spread: buy ${fk(sp.buy)} sell ${fk(sp.sell)} for ${rupees(sp.cost)}, max profit ${rupees(sp.max_profit)}, breakeven ${fx(sp.breakeven)}` : ""}</p>` : ""}` : ""}</div>`;
}

function symInsights(d) {
  const m = d.metrics, v = m.vol || {}, fl = m.flow || {}, g = d.gex, r = d.regime, dl = d.daily || {};
  const ivhv = v.iv_hv != null ? `${v.iv_hv.toFixed(2)}× <small class="${v.iv_hv >= 1.3 ? "down" : v.iv_hv <= 1 ? "up" : "muted"}">${v.iv_hv >= 1.3 ? "options expensive" : v.iv_hv <= 1 ? "options cheap" : "fair"}</small>` : "–";
  const volBox = `<div class="panel tight"><h3>Volatility</h3><dl class="kvs">
    <div><dt>Option IV (ATM)</dt><dd>${v.iv ? v.iv.toFixed(1) + "%" : "–"}</dd></div>
    <div><dt>Actual moves, 20 days</dt><dd>${v.hv20 ? v.hv20.toFixed(1) + "%" : "–"}</dd></div>
    <div><dt>IV ÷ actual</dt><dd>${ivhv}</dd></div>
    <div><dt>${v.iv_pct != null ? "IV rank (own history)" : m.is_index ? "India VIX, 1-year rank" : "IV rank"}</dt><dd>${v.iv_pct != null ? v.iv_pct + "%" : v.vix_pct != null ? v.vix_pct + "%" : "<small class=muted>builds after ~15 days</small>"}</dd></div>
    <div><dt>Actual-move rank, 1 year</dt><dd>${v.hv_pct != null ? v.hv_pct + "%" : "–"}</dd></div>
    <div><dt>Put skew</dt><dd>${v.skew != null ? `${v.skew > 0 ? "+" : ""}${v.skew.toFixed(1)} pts <small class="muted">${v.skew > 2 ? "fear priced in" : v.skew < -1 ? "calls in demand" : "normal"}</small>` : "–"}</dd></div>
    ${v.term != null ? `<div><dt>Next expiry IV</dt><dd>${v.next_iv.toFixed(1)}% <small class="muted">${v.term < -0.5 ? "near expiry stressed" : "normal"}</small></dd></div>` : ""}
    ${dl.close_1y_hi ? `<div><dt>1-year range</dt><dd>${fx(dl.close_1y_lo)} – ${fx(dl.close_1y_hi)}</dd></div>` : ""}
  </dl></div>`;
  const flowBox = `<div class="panel tight"><h3>Order flow ${m.is_index ? "<small class=muted>(futures)</small>" : ""}</h3><dl class="kvs">
    <div><dt>Buyers vs sellers, 5 min</dt><dd>${fl.delta_pct_5m != null ? `<span class="${fl.delta_pct_5m > 0 ? "up" : "down"}">${fl.delta_pct_5m > 0 ? "+" : ""}${Math.round(fl.delta_pct_5m)}%</span> <small class="muted">${fl.delta_pct_5m > 30 ? "buyers lifting offers" : fl.delta_pct_5m < -30 ? "sellers hitting bids" : "balanced"}</small>` : "–"}</dd></div>
    <div><dt>5-min volume pace</dt><dd>${fl.rel_5m ? fl.rel_5m.toFixed(1) + "×" : "–"}</dd></div>
    <div><dt>Net aggressive volume today</dt><dd class="${(fl.cvd || 0) >= 0 ? "up" : "down"}">${fl.cvd != null ? compact(fl.cvd) : "–"}</dd></div>
    <div><dt>Order book</dt><dd>${fl.book_imb != null ? `${fl.book_imb > 0 ? "+" : ""}${fl.book_imb}% <small class="muted">${fl.book_imb > 15 ? "more buyers waiting" : fl.book_imb < -15 ? "more sellers waiting" : "even"}</small>` : "–"}</dd></div>
  </dl>${d.prints.length ? `<h3 style="margin-top:10px">Big trades</h3><ul class="plain">${d.prints.slice().reverse().slice(0, 5).map((p) => `<li>${hm(p.ts)} ${p.side > 0 ? '<span class="up">Buy</span>' : '<span class="down">Sell</span>'} ₹${(p.qty * p.price / 1e7).toFixed(1)} cr ${esc(p.what)} @ ${fx(p.price)}</li>`).join("")}</ul>` : ""}</div>`;
  const gBox = g ? `<div class="panel tight"><h3>Dealer gamma</h3><dl class="kvs">
    <div><dt>Mode</dt><dd class="${g.regime === "pinning" ? "" : "amber"}"><b>${g.regime === "pinning" ? "Pinning" : "Accelerating"}</b></dd></div>
    <div><dt>Net gamma</dt><dd>₹${fk(g.net_cr)} cr per 1%</dd></div>
    <div><dt>Gamma flip</dt><dd>${g.flip ? fk(Math.round(g.flip)) : "none nearby"}</dd></div>
    <div><dt>Call wall / put wall</dt><dd><span class="down">${g.call_wall ? fk(g.call_wall) : "–"}</span> / <span class="up">${g.put_wall ? fk(g.put_wall) : "–"}</span></dd></div>
  </dl><p class="muted small" style="margin:6px 0 0">${g.regime === "pinning" ? "Dealers hedge against the move: dips get bought, rallies sold. Price tends to stick near big strikes." : "Dealers hedge with the move: breaks can run fast. Below the flip, volatility rises."} Standard assumption: dealers are long calls and short puts.</p></div>` : "";
  const regBox = r && r.code !== "opening" ? `<div class="panel tight"><h3>Day type: ${esc(r.label)}</h3><p class="small" style="margin:0">${esc(r.detail)}</p></div>` : "";
  return `<div class="insights">${volBox}${flowBox}${m.is_index ? ixPanel(m.ixflow) + xPanel(m.xread) : ""}${gBox}${regBox}</div>
    <div class="plans">${planCard("up", d.levels.up, d.structure.up)}${planCard("down", d.levels.down, d.structure.down)}</div>
    ${g && g.profile ? `<div class="chart" id="gex-chart" style="height:220px;margin-top:14px"></div>` : ""}`;
}

// Plotly keeps the width it first measured; when the layout settles later, refit it to its box
const plotFit = (el) => requestAnimationFrame(() => { try { if (el && el._fullLayout && Math.abs(el._fullLayout.width - el.clientWidth) > 4) Plotly.Plots.resize(el); } catch (_) {} });

function drawGex(d) {
  const el = $("#gex-chart"); if (!el || !window.Plotly || !d.gex) return;
  const spot = d.metrics.spot;
  const prof = d.gex.profile.filter((p) => Math.abs(p.strike / spot - 1) < 0.04);
  Plotly.react(el, [{ type: "bar", x: prof.map((p) => p.strike), y: prof.map((p) => p.gex_cr), marker: { color: prof.map((p) => (p.gex_cr >= 0 ? C.signal : C.down)) }, hovertemplate: "%{x}: ₹%{y:,.0f} cr<extra></extra>" }],
    plotLayout({ margin: { l: 60, r: 12, t: 24, b: 30 }, title: { text: "Gamma by strike (purple = calls dampen, red = puts accelerate)", font: { size: 12 }, x: 0 },
      yaxis: { gridcolor: C.grid, ticksuffix: " cr" }, xaxis: { gridcolor: C.grid },
      shapes: [{ type: "line", x0: spot, x1: spot, yref: "paper", y0: 0, y1: 1, line: { color: C.ink, width: 1.5 } },
        ...(d.gex.flip ? [{ type: "line", x0: d.gex.flip, x1: d.gex.flip, yref: "paper", y0: 0, y1: 1, line: { color: C.amber, width: 1.5, dash: "dash" } }] : [])],
      annotations: [{ x: spot, yref: "paper", y: 1, text: "Now", showarrow: false, yanchor: "bottom", font: { size: 11 } },
        ...(d.gex.flip ? [{ x: d.gex.flip, yref: "paper", y: 0.9, text: "Flip", showarrow: false, font: { size: 11, color: C.amber } }] : [])] }), plotCfg);
  plotFit(el);
}

function drawSymChart(d) {
  const el = $("#sym-chart"); if (!el || !window.Plotly) return;
  const b = d.bars, m = d.metrics, o = m.opt || {};
  if (!b.length) { el.innerHTML = `<p class="muted" style="padding:16px">Chart fills in as minutes pass.</p>`; return; }
  const x = b.map((r) => new Date(r[0] * 1000));
  const lines = [];
  const hl = (y, color, name, dash = "dot") => y && lines.push({ type: "line", xref: "paper", x0: 0, x1: 1, y0: y, y1: y, line: { color, width: 1, dash }, name });
  hl(m.vwap, C.signal, "VWAP", "solid"); hl(m.or_high, C.muted, "OR high"); hl(m.or_low, C.muted, "OR low");
  hl(o.resistance, C.down, "Resistance", "dash"); hl(o.support, C.up, "Support", "dash");
  const ann = [["VWAP", m.vwap, C.signal], ["Resistance", o.resistance, C.down], ["Support", o.support, C.up]].filter((a) => a[1]).map(([t, y, c]) => ({ xref: "paper", x: 1, y, text: t, showarrow: false, xanchor: "right", yanchor: "bottom", font: { size: 11, color: c } }));
  const lo = Math.min(...b.map((r) => r[3])), hi = Math.max(...b.map((r) => r[2]));
  const pad = (hi - lo) * 0.15 || hi * 0.002;
  const inRange = (v) => v && v > lo - pad * 3 && v < hi + pad * 3;
  Plotly.react(el, [{ type: "candlestick", x, open: b.map((r) => r[1]), high: b.map((r) => r[2]), low: b.map((r) => r[3]), close: b.map((r) => r[4]),
    increasing: { line: { color: C.up } }, decreasing: { line: { color: C.down } }, hoverinfo: "x+y" }],
    plotLayout({ margin: { l: 56, r: 12, t: 8, b: 30 }, xaxis: { rangeslider: { visible: false }, gridcolor: C.grid, type: "date", tickformat: "%H:%M" },
      yaxis: { gridcolor: C.grid, range: [Math.min(lo, ...[o.support, m.vwap].filter(inRange)) - pad, Math.max(hi, ...[o.resistance, m.vwap].filter(inRange)) + pad] },
      shapes: lines.filter((l) => inRange(l.y0)), annotations: ann.filter((a) => inRange(a.y)), hovermode: "x" }), plotCfg);
  plotFit(el);
}

/* ---------------- page: Alerts history */
const AL_PAGE = 150;
async function pageAlerts() {
  stopPageTimer();
  // 2.29: Act now → Focus (with the other important ones) → All; type chips filter; choices remembered
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  const VIEWS = [["act", "Act now", "Strongest alerts (act now)"], ["focus", "Focus", "Focus alerts plus the other important ones that are not demoted"], ["all", "All", "Every alert"]];
  const view = params.get("view") || LS.get("alertsView", "focus");
  const sym = params.has("sym") ? params.get("sym") : LS.get("alertsSym", "");
  const kind = params.has("kind") ? params.get("kind") : LS.get("alertsKind", "");
  const ta = params.has("ta") ? params.get("ta") : LS.get("alertsTA", "B");   // 3.56: technical funnel (A / B and up / all)
  const day = params.get("day") || "latest";
  const rep = params.has("rep") ? params.get("rep") === "1" : LS.get("alertsRep", "0") === "1";   // 3.05: repeats shown?
  LS.set("alertsView", view); LS.set("alertsSym", sym); LS.set("alertsKind", kind); LS.set("alertsRep", rep ? "1" : "0"); LS.set("alertsTA", ta);
  const d = await api(`/api/live/alerts?day=${day}&view=${view}${sym ? `&sym=${encodeURIComponent(sym)}` : ""}${rep ? "&repeats=1" : ""}`);
  if (d.shadow) VIEWS.push(["shadow", "Shadow Focus", `On trial: ${d.shadow.label}. Recorded only: nothing you see, get on Telegram or paper-trade changes`]);
  const cnt = d.counts || {};
  const byKind = {};
  const gOf = (a) => ((a.data || {}).ta || {}).grade;
  const taOk = (a) => !(a.direction === "up" || a.direction === "down") || ta === "all" || (ta === "A" ? gOf(a) === "A" : gOf(a) === "A" || gOf(a) === "B");
  const taN = { A: d.alerts.filter((a) => gOf(a) === "A").length, B: d.alerts.filter((a) => gOf(a) === "A" || gOf(a) === "B").length, all: d.alerts.length };
  const graded = d.alerts.filter(taOk);
  graded.forEach((a) => { byKind[a.kind] = (byKind[a.kind] || 0) + 1; });
  const shown = kind ? graded.filter((a) => a.kind === kind) : graded;
  const go = (p) => { const q = new URLSearchParams({ day: d.day || "", view, sym, kind, ta, rep: rep ? "1" : "0", ...p }); location.hash = `#/alerts?${q}`; };
  const R = d.repeats || {};
  const repLine = R.hidden ? `<p class="small muted" style="margin:0 0 8px">${rep ? `Showing every alert, repeats included (${R.hidden}).` : `${R.hidden} repeat${R.hidden > 1 ? "s" : ""} hidden: one alert per stock every ${esc(String(R.window_min || 30))} minutes unless a stronger or Focus one comes. All are still saved, graded and paper traded as before.`} <button class="link-btn small" id="al-rep">${rep ? "Hide repeats" : "Show them"}</button></p>` : "";
  const vName = (VIEWS.find((v) => v[0] === (d.view || view)) || VIEWS[1])[1];
  main.innerHTML = `<h1 class="page-title">Alerts</h1><p class="lede">Every alert, saved by day. ${d.day ? `${shown.length} ${esc(vName.toLowerCase())}${kind ? ` · ${esc(KIND[kind] || kind)}` : ""} (of ${d.total}) on ${new Date(d.day + "T00:00:00").toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" })}.` : "None yet: they appear here as the scanner finds them."}</p>
    <div class="toolbar"><div class="btn-row">
      <label class="field inline">Day <select id="al-day">${d.days.map((x) => `<option value="${x.day}" ${x.day === d.day ? "selected" : ""}>${x.day} (${x.n})</option>`).join("") || `<option>No alerts yet</option>`}</select></label>
      <div class="seg">${VIEWS.map(([v, l, t]) => `<button data-v="${v}" aria-pressed="${(d.view || view) === v}" title="${esc(t)}">${l}${cnt[v] != null ? ` <small class="muted">${cnt[v]}</small>` : ""}</button>`).join("")}</div>
      <div class="seg" role="group" aria-label="Technical grade" title="Technical funnel: chart facts only (VWAP side, last 15 minutes, opening range, volume, order flow, chart reward). Market news and global alerts always show.">${[["A", "Grade A"], ["B", "A + B"], ["all", "All grades"]].map(([v, l]) => `<button data-ta="${v}" aria-pressed="${ta === v}">${l} <small class="muted">${taN[v]}</small></button>`).join("")}</div>
      <input type="search" id="al-sym" placeholder="Symbol" value="${esc(sym)}" aria-label="Filter by symbol"></div>
      <button class="btn" id="al-dens" title="Compact shows the essentials; the rest is under More on each alert">${LS.get("al_full", false) ? "Compact cards" : "Full cards"}</button></div>
    <div class="chips small al-kinds" role="group" aria-label="Filter by alert type">
      <button class="chip${kind ? "" : " on"}" data-k="" aria-pressed="${!kind}">All types ${graded.length}</button>
      ${Object.entries(byKind).sort((a, b) => b[1] - a[1]).map(([k, n]) => `<button class="chip${kind === k ? " on" : ""}" data-k="${esc(k)}" aria-pressed="${kind === k}">${esc(KIND[k] || k)} ${n}</button>`).join("")}
      ${kind && !byKind[kind] ? `<button class="chip on" data-k="${esc(kind)}" aria-pressed="true">${esc(KIND[kind] || kind)} 0</button>` : ""}</div>
    ${repLine}
    ${d.view === "shadow" && d.shadow ? `<p class="small muted" style="margin:0 0 8px"><span class="pill">shadow</span> What the challenger <b>${esc(d.shadow.label)}</b> picks (or would have picked, on days before it existed). On trial only: the current Focus is still the one that reaches you. <a href="#/scorecard">Compare them →</a></p>` : ""}
    <ul class="alerts" id="al-list">${shown.slice(0, AL_PAGE).map((a) => alertItem(a, true)).join("") || `<li class="muted" style="padding:18px">No alerts for this filter.</li>`}</ul>
    ${shown.length > AL_PAGE ? `<div class="btn-row" style="margin:10px 0"><button class="btn" id="al-more">Show ${Math.min(AL_PAGE, shown.length - AL_PAGE)} more <small class="muted">(${shown.length - AL_PAGE} left)</small></button></div>` : ""}`;
  {                                                       // 3.00: 150 at a time (all ~5,000 at once froze the page)
    let n = AL_PAGE;
    const more = $("#al-more");
    if (more) more.onclick = () => {
      const next = shown.slice(n, n + AL_PAGE); n += next.length;
      $("#al-list").insertAdjacentHTML("beforeend", next.map((a) => alertItem(a, true)).join(""));
      bindAlertButtons($("#al-list"));
      if (n >= shown.length) more.parentElement.remove();
      else more.innerHTML = `Show ${Math.min(AL_PAGE, shown.length - n)} more <small class="muted">(${shown.length - n} left)</small>`;
    };
  }
  $("#al-day").onchange = (e) => go({ day: e.target.value });
  const rb = $("#al-rep"); if (rb) rb.onclick = () => go({ rep: rep ? "0" : "1" });
  main.querySelectorAll("[data-v]").forEach((b) => b.onclick = () => go({ view: b.dataset.v }));
  main.querySelectorAll("[data-k]").forEach((b) => b.onclick = () => go({ kind: b.dataset.k }));
  main.querySelectorAll("[data-ta]").forEach((b) => b.onclick = () => go({ ta: b.dataset.ta }));
  $("#al-sym").onchange = (e) => go({ sym: e.target.value.trim().toUpperCase() });
  $("#al-dens").onclick = () => { LS.set("al_full", !LS.get("al_full", false)); route(); };
  bindAlertButtons(main);
}

/* 2.38: lot size, quantity in a lot, lots, and the money the trade took (and the account size then) */
function sizeLine(t) {
  const lot = t.lot || 0, lots = t.lots || 1, qty = t.qty || lot * lots;
  const used = t.capital != null ? t.capital : (t.entry && qty && (t.dir || 1) > 0 ? t.entry * qty : null);
  return `<small class="muted">Lot ${lot ? lot.toLocaleString("en-IN") : "–"} qty × ${lots} = <b>${qty ? qty.toLocaleString("en-IN") : "–"}</b> qty${used != null ? ` · ${(t.dir || 1) < 0 ? "margin ~" : "used "}${rupees(used)}` : ""}${t.acct_capital ? ` of ${rupees(t.acct_capital)}` : ""}</small><br>`;
}

function trialMoney(n) {
  return Number.isFinite(n) ? `<b class="${n < 0 ? "down" : n > 0 ? "up" : ""}">${sgnR(n)}</b>` : "–";
}
function trialPanel(view) {
  const days = view.days || [], valid = days.filter(r => r.mode === "forward");
  const old = days.filter(r => r.mode === "diagnostic"), pending = days.filter(r => r.mode === "incomplete");
  const fold = (id, label, body) => `<details class="fold" data-review="${id}"><summary>${label}</summary>${body}</details>`;
  const summary = rows => {
    if (!rows.length) return "";
    const good = rows.filter(r => Number.isFinite(r.net) && Number.isFinite(r.a_net));
    if (!good.length) return "";
    const row = (name, k, qty) => `<tr><td><b>${name}</b></td><td class="r">${good.reduce((n,r)=>n+qty(r),0)}</td>
      <td class="r nw">${trialMoney(good.reduce((n,r)=>n+r[k],0))}</td><td class="r">${good.filter(r=>r[k]>0).length}/${good.length}</td>
      <td class="r">${good.filter(r=>r[k]>=view.objective).length}/${good.length}</td></tr>`;
    return `<div class="table-wrap"><table><thead><tr><th>Account</th><th class="r">Trades</th><th class="r">Net after costs</th><th class="r">Green days</th><th class="r">${rupees(view.objective)}+ days</th></tr></thead><tbody>
      ${row("A · Paper","a_net",r=>r.a_count)}${row("GPT · Replay","net",r=>r.trades.length)}</tbody></table></div>`;
  };
  const detail = r => {
    const caution = [r.missing_minutes ? `${r.missing_minutes} missing minutes` : "", r.quote_halt ? "quote gap" : "",
      r.unresolved?.length ? "unresolved exits" : "", r.failures ? "evaluation errors" : "",
      r.mode!=="diagnostic" && r.context_missing ? "missing signal context" : "",r.regraded?"grades reconstructed":""].filter(Boolean);
    const reasons = Object.entries(r.reasons || {}).sort((a,b)=>b[1]-a[1]).slice(0,6);
    return fold(r.mode+r.day, `${esc(dayLabel(r.day))} · A ${trialMoney(r.a_net)} · GPT replay ${trialMoney(r.net)} ${caution.length || r.mode==="incomplete" ? '<span class="pill p-amber">Check data</span>' : ""}`,
      `${caution.length ? `<p class="amber small">${esc(caution.join(" · "))}</p>` : ""}
       <p class="small">${r.a_count} paper trades · ${r.trades.length} shadow trades · One lot each, A ${trialMoney(r.a_one_lot)} / GPT replay ${trialMoney(r.one_lot)}</p>
       ${r.trades.length ? `<div class="table-wrap"><table><thead><tr><th>Symbol</th><th>Setup</th><th>Entry → exit</th><th class="r">Qty</th><th class="r">Premium</th><th>Exit reason</th><th class="r">Net</th></tr></thead>
       <tbody>${r.trades.map(t=>`<tr><td><b>${esc(t.sym)}</b></td><td>${esc(t.setup)}</td><td class="nw">${hm(t.entry_ts)} → ${hm(t.exit_ts)}</td><td class="r">${t.qty}</td><td class="r nw">${fx(t.entry)} → ${fx(t.exit)}</td><td>${esc(t.reason)}</td><td class="r nw">${trialMoney(t.net)}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">No closed shadow trades.</p>`}
       ${reasons.length ? `<p class="small muted">Top reasons for skipping alerts · ${reasons.map(([k,n])=>`${esc(k)} (${n})`).join(" · ")}</p>` : ""}`);
  };
  const history = old.length ? `<h3 style="margin:12px 0 6px">Recorded replay · ${old.length} sessions</h3>${summary(old)}
    <p class="small muted">Replay estimates include days with quote gaps. Open a date to check data quality and exit reasons.</p>
    ${fold("replay","Replay trades by day",old.map(detail).join(""))}` : "";
  return `<section class="panel tight" style="margin-top:16px"><div class="toolbar" style="margin:0"><h2 style="margin:0">A vs GPT replay</h2><span class="pill">Shadow only</span></div>
    <p class="small muted">Replay checks the selection rules after close at minute intervals. The GPT paper account above uses live quotes and exits. Results can differ.</p>
    ${view.errors ? `<p class="amber">${view.errors} report(s) could not be loaded.</p>` : ""}
    ${valid.length ? `<h3>New sessions · ${valid.length} complete</h3>${summary(valid)}${fold("forward","Compare daily results",valid.map(detail).join(""))}` : '<p class="note">Waiting for the first complete session after activation.</p>'}
    ${pending.length ? fold("incomplete",`Incomplete sessions (${pending.length}) · excluded from totals`,pending.map(detail).join("")) : ""}
    ${valid.length && old.length ? fold("history","Earlier replay results",history) : history}</section>`;
}
function accountLine(v, p) {
  const f = v.portfolio || {}, current = p.book || "main";
  const accounts = [v.entry_only, f.id, v.ranked_id, v.openvol?.id].filter(Boolean);
  const ready = (v.enabled || []).includes(current);
  const stateText = !v.running ? "Scanner off" : ready ? "Paper entries enabled" : "Entries paused";
  const choices = (v.books || []).filter(b=>accounts.includes(b.id));
  const order = id => accounts.indexOf(id);
  const link = accounts.filter(id=>id!==current).map(id=>
    `<a href="${id===v.entry_only?"#/paper":"#/paper?b="+encodeURIComponent(id)}">Open ${id===v.entry_only?"Paper A":id===f.id?"F · Selected alerts":id===v.openvol?.id?esc(v.openvol.name):"GPT"}</a>`).join(" · ");
  const note = current === v.openvol?.id ? "Separate paper balance · 4 lots a trade, sold in parts · Its rules stay fixed until the test ends." :
    current === v.ranked_id ? "Independent option buying · Ranked every minute · Paper fills only." :
    current === f.id ? "Separate paper balance · A–E rules only · One trade per option per day." :
    "Size switch · Trail the full position on a big opening. Otherwise keep A’s usual exit.";
  return `<div class="toolbar" style="margin:10px 0"><div><b>${esc(p.name || "Paper account")}</b> <span class="pill ${ready && v.running ? "p-up" : ""}">${stateText}</span></div>
    <label class="small">View account <select id="pp-history">${choices.sort((a,b)=>order(a.id)-order(b.id)).map(b=>`<option value="${esc(b.id)}" ${b.id===current?"selected":""}>${esc(b.name)}</option>`).join("")}</select></label></div>
    <p class="small muted">${note} ${link} ${current===v.ranked_id && v.running && !v.trial?"GPT signal capture unavailable.":""}</p>`;
}
/* 4.05: the same trades at the quantity that was really there (live/fillcheck.py): shown next to the paper result, changes nothing */
function realQuantityLine(q) {
  if (!q) return "";
  const missing = q.n - q.measured;
  return `<p class="note" id="pp-realq"><b>At the real quantity: ${rupees(q.real)}</b> · on paper ${rupees(q.paper)}, since ${esc(dayLabel(q.since))}.
    Paper buys and sells every lot at the best price. Here the lots are taken through the five prices Dhan shows with their quantities.
    ${q.measured} of ${q.n} sales measured${missing ? `; the other ${missing} count${missing === 1 ? "s" : ""} at the paper price` : ""}${q.beyond ? `; ${q.beyond} needed more lots than all five prices held` : ""}.${q.judge ? ` <b>${esc(q.judge)}</b>` : ""}</p>`;
}
/* 3.99 (Mandeep, 25 Dec 2026): V · Opening Volume: today's list and how the four lots leave */
function openvolPanel(v) {
  if (v.error) return `<p class="banner">Opening Volume: today's list could not be read (${esc(v.error)}).</p>`;
  const r = v.rules, lots = r.lots - r.free_lots - r.peak_lots;
  const day = v.stopped != null ? `<span class="pill p-down">Stopped for today at ${rupees(v.stopped)}</span>` : v.locked != null ? `<span class="pill p-up">${rupees(v.day_lock)} booked today</span>` : "";
  const rows = v.picks.map((x) => `<tr><td class="r">${x.rank}</td><td><a href="#/chart?s=${encodeURIComponent(x.sym)}"><b>${esc(x.sym)}</b></a></td><td class="r">${x.ratio.toFixed(1)}x</td>
    <td>${x.side > 0 ? `<span class="up">Call above ${fx(x.level)}</span>` : x.side < 0 ? `<span class="down">Put below ${fx(x.level)}</span>` : "–"}</td><td>${esc(x.state)}</td></tr>`).join("");
  return `<section class="panel tight" style="margin-top:16px"><h2 style="margin-top:0">Today's opening volume list ${day}</h2>
    ${v.status ? `<p class="note">${esc(v.status[0].toUpperCase() + v.status.slice(1))}.</p>` : ""}
    ${rows ? `<div class="table-wrap" style="max-height:420px"><table><thead><tr><th class="r">Rank</th><th>Stock</th><th class="r">Volume vs usual</th><th>Buy</th><th>State</th></tr></thead><tbody>${rows}</tbody></table></div>` : ""}
    <details class="fold" data-review="openvol"><summary>How a trade is sold</summary><ul class="small">
      <li>Stop: 4 lots may lose at most ${Math.round(100 * r.loss_share_of_profit)}% of the profit a very good move would bring, and never more than ${r.max_stop_pct}% of the premium.</li>
      <li>At +${r.free_at_pct}%: ${r.free_lots} lot is sold. The stop of the rest moves to where the whole trade ends at zero after charges. If the price jumps over that stop, a small loss is still possible.</li>
      <li>After a very good move, when the stock slows: ${r.peak_lots} lots are sold.</li>
      <li>The last ${lots} lot keeps ${Math.round(100 * r.trail_keep)}% of its best gain, and is out at 15:15.</li>
      <li>When the day is ${rupees(v.day_lock)} up, that much is booked. After that only rank 1–${r.strong_rank} with ${r.strong_ratio}x volume or more is bought.</li>
      <li>Loss limit for the whole day: ${r.day_loss ? rupees(r.day_loss) : "none"}.</li></ul>
      <p class="small muted">Paper test from ${esc(dayLabel(v.valid_from))} to ${esc(dayLabel(v.test_until))}. ${v.history?.length ? `Usual volume: average of ${v.history.length} recorded days (${esc(dayLabel(v.history[0]))} to ${esc(dayLabel(v.history[v.history.length - 1]))}).` : ""}</p></details></section>`;
}
function routePanel(f, p) {
  const exits = {all_trail:"All trail", size15:"Size switch", own:"Original exit"};
  const rows = f.routes.map(r => {
    const {n,net} = p.by_route?.[r.label] || {n:0,net:0};
    const kinds = Object.entries(r.alerts).map(([k,e]) => `${esc(KIND[k]||k)} · ${esc(exits[e]||e)}`).join("<br>");
    return `<tr><td><b>${esc(r.label)}</b></td><td>${kinds}</td><td class="r">${n}</td><td class="r ${net<0?"down":net>0?"up":""}">${n?sgnR(net):"–"}</td></tr>`;
  }).join("");
  return `<section class="panel tight" style="margin-top:16px"><h2>Selected alerts by account</h2>
    <p class="small muted">Selected from ${esc(f.selected_from)} to ${esc(f.selected_through)}. Only new F trades count here. If several rules qualify, the first match below wins.</p>
    <div class="table-wrap"><table><thead><tr><th>Source</th><th>Alert · exit</th><th class="r">Closed</th><th class="r">Net</th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
}
function routeLabel(t) {
  if (!t.mode?.startsWith("route:")) return "";
  const [,source,exit] = t.mode.split(":");
  const words = {big:"Size switch · full trail",all_trail:"All trail",own:"Original exit",
    base_normal:"Normal opening · original exit",base_small:"Small opening · original exit",
    base_early:"Before opening read · original exit",base_missing:"Opening unavailable · original exit"};
  return ` · ${esc(source)} · ${esc(words[exit]||exit)}`;
}
function rangeReview(v) {
  if (!v) return "";
  const tip = `Opening range · First ${v.minutes} minutes from the exchange open. Missing or duplicate minutes block a new range alert.`;
  if (v.pending) return `<p class="note">${tip} Verification uses the saved session after close.</p>`;
  const issues = v.rows.filter(r=>r.match!==true || r.confirmed!==true);
  const fmt = n=>Number.isFinite(n)?n.toLocaleString("en-IN",{minimumFractionDigits:2,maximumFractionDigits:2}):"–";
  const rows = issues.concat(v.rows.filter(r=>r.match && r.confirmed));
  return `<details class="fold" data-review="range"><summary>Opening range · ${esc(dayLabel(v.day))} · ${v.rows.length} alerts <span class="pill ${issues.length?"p-amber":"p-up"}">${issues.length} to verify</span></summary>
    <p class="small muted">${tip} ${v.rows.filter(r=>r.confirmed===false).length} closes did not clear the recorded range. These are historical checks.</p>
    <div class="table-wrap" style="max-height:340px"><table><thead><tr><th>Time</th><th>Symbol</th><th>Level</th><th class="r">Saved</th><th class="r">Recorded</th><th>Check</th></tr></thead>
    <tbody>${rows.map(r=>`<tr><td>${hm(r.ts)}</td><td>${esc(r.sym)}</td><td>${r.side==="up"?"High":"Low"}</td><td class="r">${fmt(r.saved)}</td><td class="r">${fmt(r.level)}</td><td>${r.match==null||r.confirmed==null?"Missing data":!r.confirmed?"Close inside":!r.match?"Level differs":"Matched"}</td></tr>`).join("")}</tbody></table></div></details>`;
}
function keepFolds(el) {
  const scrolls = Array.from(el.querySelectorAll("details[data-review] .table-wrap"), t=>[t.scrollTop,t.scrollLeft]);
  const opened = new Set(Array.from(el.querySelectorAll("details[data-review][open]"), node=>node.dataset.review));
  return () => {
    el.querySelectorAll("details[data-review]").forEach(node=>{if(opened.has(node.dataset.review)) node.open=true;});
    el.querySelectorAll("details[data-review] .table-wrap").forEach((t,i)=>{if(scrolls[i]) [t.scrollTop,t.scrollLeft]=scrolls[i];});
  };
}


/* ---------------- page: Paper trades */
async function pagePaper() {
  stopPageTimer();
  const requested = new URLSearchParams(location.hash.split("?")[1] || "").get("b");
  let reviewAt = 0, view;
  const route = location.hash;
  main.innerHTML = `<div id="pp-main"><h1 class="page-title">Paper trading</h1><p class="muted" id="pp-wait">Loading paper trades…</p></div><div id="pp-top"></div>`;     // the top (capital, challenge) is not redrawn every 3 s
  let lastBooks = 0, drawn = false;
  const slow = setTimeout(() => {                                         // 2.78.1: never a blank page while the app is busy
    const w = $("#pp-wait");
    if (w && !drawn) w.innerHTML = "The app is busy right now (just after a start it loads chart history and today's candles for a few minutes). This page fills in by itself as soon as the trades arrive.";
  }, 5000);
  const side = (url, set) => api(url).then((v) => { set(v); if (drawn && L.pageKick) L.pageKick(); }).catch(() => null);
  const tick = async (first) => {
    if (state.page !== "paper") return;
    let busy = false;
    try {
      if (first || Date.now() - reviewAt > 30000) {
        try { view = await api("/api/live/paper/buyer-review"); }
        catch (_) { view = { unavailable: true }; }
        if (state.page !== "paper" || route !== location.hash) return;
        reviewAt = Date.now();
        const account = requested || view.entry_only || "main";
        L.paperBook = view.entry_only && ![view.entry_only,view.portfolio?.id,view.ranked_id,view.openvol?.id].includes(account)
          ? view.entry_only : account;
      }
      if (!view.entry_only && (first || Date.now() - lastBooks > 15000)) {                     // 2.49: the accounts + their comparison
        lastBooks = Date.now();                                           // 2.78.1: never held up waiting for them
        side("/api/live/paper/books", (v) => { L.books = v || L.books || null; });
      }
      if ((!view.entry_only || L.paperBook === view.entry_only) && (first || !L.ppXsAt || Date.now() - L.ppXsAt > 120000)) {       // 3.59: the exit shadow, made once a day
        L.ppXsAt = Date.now();
        side("/api/live/paper/exit_shadow", (v) => { L.ppXs = v || L.ppXs || null; });
      }
      if (!view.entry_only && (first || !L.ppTotAt || Date.now() - L.ppTotAt > 6000)) {        // 2.69: every account added up
        L.ppTotAt = Date.now();
        side("/api/live/paper/total", (v) => { L.ppTotal = v || L.ppTotal || null; });
      }
      const bk = L.paperBook;
      if (!view.entry_only && bk !== "main" && L.books && !((L.books || {}).books || []).some((b) => b.id === bk)) L.paperBook = "main";
      const p = await api(L.paperBook === "main" ? "/api/live/paper" : `/api/live/paper?book=${encodeURIComponent(L.paperBook)}`);
      if (state.page !== "paper") return;                                 // 2.56.2: you moved on while it loaded: don't draw over the new page
      if (route !== location.hash) return;
      busy = (p.open || []).length > 0; drawPaper(p, first || !drawn, view); drawn = true; clearTimeout(slow);
      qApply(); qStream("paper");                                         // 2.71: live prices / P&L stream in place
    } catch (e) {
      const w = $("#pp-wait");                                            // 2.78.1: say it, and keep trying
      if (!drawn && w && state.page === "paper") w.innerHTML = `${esc(e.message)}. Trying again…`;
    }
    if (state.page !== "paper") return;
    const live = L.qWs && L.qWs.readyState === 1;                         // streaming: the full refresh can be slower
    L.pageTimer = setTimeout(() => tick(false), busy ? (live ? 3000 : 1500) : 3000);
  };
  L.pageKick = () => { if (state.page === "paper") { clearTimeout(L.pageTimer); L.pageTimer = setTimeout(() => tick(false), 150); } };   // 2.72
  tick(true);
}

/* 2.49: the paper accounts (main + Best only + 3% a day) as tabs, and how they compare on the same days.
   3.53 (Mandeep, 11 Dec 2026: "dropdown nahi main chips banado ... green red status ke hisab se ... current open trades /
   booked dikhao same day ki or neeche net same chip mein"): one chip per account, coloured by today's net (booked
   today + open now), with today's open trades and booked trades and the net under them. */
const sgnR = (v) => (v == null || isNaN(v) ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}`);
function bookTabs() {
  const bs = (L.books || {}).books || [];
  if (!bs.length) return "";
  const all = [{ id: "main", name: "Main account" }, ...bs.filter((b) => !b.error || b.name)];
  const tot = {};
  ((L.ppTotal || {}).accounts || []).forEach((a) => { tot[a.id] = a; });
  const chip = (b) => {
    const a = tot[b.id];
    const ok = a && !a.error;
    const open = ok ? a.open || 0 : null, openPnl = ok ? a.open_pnl || 0 : null;
    const booked = ok ? a.today_booked || 0 : null, nBooked = ok ? a.closed_today || 0 : null;
    const net = ok ? booked + openPnl : null;
    const moved = ok && (open || nBooked || Math.round(net));
    const tone = !moved ? "flat" : net > 0 ? "up" : net < 0 ? "down" : "flat";
    const line = (label, n, v) => `<span class="pp-chip-line"><span>${label} ${ok ? n : "–"}</span><b>${ok ? sgnR(v) : "–"}</b></span>`;
    return `<button class="pp-chip ${tone}" data-book="${esc(b.id)}" aria-pressed="${L.paperBook === b.id}" title="${esc(b.name)}: today's open trades and booked trades, net = booked today + open now">
      <span class="pp-chip-name">${esc(b.name)}</span>
      ${a && a.error ? `<span class="pp-chip-line down">${esc(a.error)}</span>` : line("Open", open, openPnl) + line("Booked", nBooked, booked)}
      <span class="pp-chip-net">Net today <b>${ok ? sgnR(net) : "–"}</b></span></button>`;
  };
  return `<div class="pp-chips" role="group" aria-label="Paper accounts">${all.map(chip).join("")}</div>`;
}

/* 3.05 (Mandeep: "okay sab karo"): every account against the main account on the same days; after 20 market days the
   ones behind and losing money are switched off (their record kept), the rest get a verdict */
const REV_V = { ahead: ["p-up", "Ahead of main"], behind: ["p-down", "Behind main"], level: ["", "Level"], learning: ["", "Learning"], "no trades yet": ["", "No trades"] };
function bookReview() {
  const B_ = L.books || {}, rows = B_.review || [], ret = (B_.retired || {}).retired || {}, need = (B_.review_rules || {}).min_days || 20;
  if (!rows.length) return "";
  const tr = rows.map((r) => { const v = REV_V[r.verdict] || ["", r.verdict], off = ret[r.id];
    return `<tr><td><b>${esc(r.name)}</b>${r.mode === "show" ? ` <small class="muted">your call</small>` : ""}${off ? `<br><small class="down">Switched off ${esc(dayLabel(off.since))}</small>` : ""}</td>
      <td class="r">${r.days ? `${r.days}<small class="muted"> / ${need}</small>` : "–"}</td>
      <td class="r nw ${!r.days ? "muted" : (r.net || 0) >= 0 ? "up" : "down"}">${r.days ? rupees(r.net) : "–"}</td>
      <td class="r nw">${r.days ? rupees(r.main_net) : "–"}</td>
      <td class="r nw ${!r.days ? "muted" : (r.diff || 0) >= 0 ? "up" : "down"}"><b>${r.days ? (r.diff >= 0 ? "+" : "") + rupees(r.diff) : "–"}</b></td>
      <td class="r">${r.days ? `${r.ahead_days} / ${r.behind_days}` : "–"}</td>
      <td class="nw">${off ? `<button class="link-btn small" data-keep="${esc(r.id)}">Turn back on</button>` : v[0] ? `<span class="pill ${v[0]}">${v[1]}</span>` : `<span class="muted small">${v[1]}</span>`}</td></tr>`; }).join("");
  return `<h2>Scorecard against the main account</h2>
    <p class="muted small" style="margin-top:-6px">Each account from its first trade, on the same days as the main account (every day the app traded). After ${need} market days: ahead or behind. An account behind the main one <b>and</b> losing money is switched off after the close; its trades stay in every record and you can turn it back on. Pro accounts only get the verdict: that call is yours.</p>
    <div class="table-wrap"><table class="mini"><thead><tr><th>Account</th><th class="r">Days</th><th class="r">Its net</th><th class="r">Main, same days</th><th class="r">Difference</th><th class="r">Days ahead / behind</th><th>Verdict</th></tr></thead><tbody>${tr}</tbody></table></div>`;
}

function bookCompare() {
  const rows = (L.books || {}).compare || [];
  if (rows.length < 2) return "";
  const pc = (v) => v == null ? "–" : `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;
  return `<h2>Accounts side by side</h2>
    <p class="muted small" style="margin-top:-6px">Each account has its own money and trades; none of them mixes with another. After a month this shows whether picking only the best alerts beats taking them all.</p>
    <div class="table-wrap"><table><thead><tr><th>Account</th><th class="r">Trades</th><th class="r">Won</th><th class="r">Net</th><th class="r">Return</th><th class="r">Avg / trade</th><th class="r">Worst drop</th><th class="r">Green days</th><th class="r">+3% days</th><th>Since</th></tr></thead><tbody>
    ${rows.map((r) => `<tr${r.id === L.paperBook ? ` class="hl"` : ""}><td><b>${esc(r.name)}</b>${r.open ? ` <small class="muted">${r.open} open</small>` : ""}</td><td class="r">${r.trades}</td><td class="r">${r.won_pct != null ? r.won_pct + "%" : "–"}</td>
      <td class="r ${(r.net || 0) >= 0 ? "up" : "down"}"><b>${rupees(r.net)}</b></td><td class="r">${pc(r.return_pct)}</td><td class="r">${r.avg != null ? rupees(r.avg) : "–"}</td>
      <td class="r down">${r.max_drop ? rupees(r.max_drop) : "–"}</td><td class="r">${r.days ? `${r.green_days} of ${r.days}` : "–"}</td><td class="r">${r.target_days != null ? `${r.target_days} of ${r.days}` : "–"}</td><td class="nw">${esc(r.since || "–")}</td></tr>`).join("")}</tbody></table></div>`;
}

function bookHead(p) {
  const d = p.day || {}, why = Object.entries(p.today_why || {});
  const prog = d.target != null ? `<div class="kpis kpi3" style="margin-top:12px">
      <div class="kpi"><b>${rupees(d.start)}</b><span>Money this morning${p.compound ? " (yesterday's result added)" : ""}</span></div>
      <div class="kpi"><b class="${(d.now || 0) >= 0 ? "up" : "down"}">${rupees(d.now)} <small>${d.pct != null ? (d.pct >= 0 ? "+" : "") + d.pct.toFixed(2) + "%" : ""}</small></b><span>Today so far (booked + open)</span></div>
      <div class="kpi"><b>${rupees(d.target)}</b><span>Day target +${d.target_pct}% · stop −${d.stop_pct}% (${rupees(-d.stop)})</span></div></div>` : "";
  return `<div class="panel tight" style="margin-top:12px"><b>${esc(p.name)}</b>: ${esc(p.explain || p.short || "")}
      <form class="btn-row" id="bk-cap-form" style="margin:10px 0 0;align-items:center"><label class="small" for="bk-cap">Capital for this account</label>
        <input id="bk-cap" inputmode="text" autocomplete="off" style="max-width:160px" placeholder="${esc(String(p.account && p.account.capital || ""))}">
        <button class="btn" type="submit">Save</button><small class="muted">Now ${rupees((p.account || {}).capital)}. Type 1 lakh, 2,00,000 or 5L.</small></form></div>
    ${prog}
    <p class="note">${p.parts != null ? "Breaks" : "Alerts"} looked at${p.today_from ? ` since ${esc(p.today_from)}` : " today"}: <b>${p.today_seen || 0}</b>, taken today: <b>${p.today_taken || 0}</b>${why.length ? `. Not taken: ${why.map(([k, n]) => `${n} × ${esc(k)}`).join(" · ")}` : ""}. Paper only.</p>
    ${p.error ? `<div class="banner">This account had an error and was skipped: ${esc(p.error)}</div>` : ""}`;
}

/* 3.59 exit shadow (live/exitshadow.py; Mandeep, 12 Dec 2026: "Pending wala complete karo"): each of the five accounts'
   closed trades with half the lots booked by its own exit and half trailed like the main account, and all trailed.
   Replayed after the close on the day's recording; nothing is traded. */
function trendExit(test) {
  if (!test?.groups?.length && !test?.held?.length) return "";
  const amount = (x) => `<span class="nw ${x >= 0 ? "up" : "down"}">${sgnR(x)}</span>`;
  const groups = [...test.groups].sort((a,b) => Number(b.forward)-Number(a.forward) || a.account.localeCompare(b.account) || b.window-a.window);
  const rows = groups.map(g => `<tr>
    <td><b>${esc(g.account)} · ${esc(g.asset)}</b><br><small class="muted">${g.forward ? "Forward" : "Historical"} · ${g.window} min</small></td>
    <td class="r">${g.paired}/${g.trades}<br><small class="muted">${g.switched} switched</small></td>
    <td class="r">${g.paired ? amount(g.own) : "–"}</td><td class="r">${g.paired ? amount(g.net) : "–"}</td>
    <td class="r">${g.paired ? amount(g.delta) : "–"}</td><td class="r">${g.switched ? amount(g.without_best) : "–"}</td>
    <td class="r">${g.better_days}/${g.days || "–"}</td></tr>`).join("");
  return `<h3>Trend exit · shadow only</h3>
    <p class="note">Same entries and lots. After a new high or low, a close beyond the opening range and VWAP must agree with the trade. The trail starts only while the position is open. At +${test.arm_pct}% the exit aims to keep ${test.keep_pct}% of peak gain. Minute bids can miss intraminute moves.</p>
    ${rows ? `<div class="table-wrap"><table><thead><tr><th>Account · range</th><th>Paired</th><th>Original</th><th>Trend exit</th><th>Change</th><th>Change without best trade</th><th>Better days</th></tr></thead><tbody>${rows}</tbody></table></div>` : ""}
    <p class="note">Forward from ${esc(test.forward_from)}. Review after ${test.review_days} days with switches and ${test.review_switches} switches per group. Missing data excluded from both results. No automatic changes.${test.held?.length ? " Held days · "+esc(test.held.join(", ")) : ""}</p>`;
}

function exitShadow(x, accounts, compact=false) {
  if (!x) return "";
  const nm = x.names || {}, ch = x.challengers || Object.keys(nm);
  const rs = (v) => v == null ? "–" : `<span class="nw ${v >= 0 ? "up" : "down"}">${sgnR(v)}</span>`;
  const bk = (accounts || (L.books || {}).books || []).reduce((o, b) => { o[b.id] = b.name; return o; }, {});
  const accts = (x.accounts || []).filter((a) => a.trades && (!compact || bk[a.acct]));
  const t = x.total || {};
  const days = Math.max(0, ...accts.map((a) => a.days || 0));
  /* 3.74: which days, and when it was made (it is made once a day after the close) */
  const when = `${esc(daySpan(t.dates, days))}${x.made ? ` · made ${esc(madeAt(x.made))}` : ""}`;
  const head = !accts.length ? `made once a day after the close (${esc(x.after || "15:50")}); the first table follows the next closed trades`
    : `${when}, ${t.trades} trades: own exit ${rs(t.actual)} · ${ch.map((c) => `${esc(nm[c] || c)} ${rs(t[c])}`).join(" · ")}`;
  const rows = accts.map((a) => `<tr><td><b>${esc(bk[a.acct] || a.acct)}</b></td><td class="r">${a.trades}</td><td class="r">${rs(a.actual)}</td>
      ${ch.map((c) => `<td class="r">${rs(a[c])}<br><small class="muted nw">better ${(a.better_days || {})[c] || 0} of ${a.days} day${a.days === 1 ? "" : "s"}</small></td>`).join("")}</tr>`).join("");
  return `<details class="fold" id="pp-xs" ${L.ppXsOpen ? "open" : ""}><summary>${compact ? "Compare exits on recorded trades" : "Shadow tests: "+head}</summary>${compact ? `<p class="note">${head}</p>` : ""}
    ${accts.length ? `<div class="table-wrap"><table><thead><tr><th>Account</th><th class="r">Trades</th><th class="r">Own exit</th>${ch.map((c) => `<th class="r">${esc(nm[c] || c)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>` : ""}
    <p class="note">Same trades, nothing traded. Half book · half trail: half the lots (rounded down) keep the account's own exit, the rest trail like the main account (stop 1.5 × ATR of the stock / index, then 2.5 × ATR behind its best price, option −40%, out 15:15); a one-lot trade trails whole. All trail: every lot like the main account. Doors: the whole trade trails when its symbol's opening door read a trend in its direction at 09:45 (trades from 09:45 on), else its own exit. Gap day: a trade before 09:45 on a symbol that opened 0.6%+ away from yesterday's close is not taken. Delta: a trade is not taken when the last closed 5-minute footprint candle before it had delta against it. Regime: the whole trade trails when its symbol's last half hour was trending its way. Size switch: the whole trade trails when its symbol's first 15 minutes were big against its usual (trades from 09:30 on). Greek check: a trade that fails it at entry (expiry day, IV dear, IV falling) is not taken (the check's own record is on Results &gt; Alert quality). Replayed on the day's recording, minute by minute (not tick by tick), sold at the recorded bid, after charges. The accounts keep their own exit until you switch. Rules: rules/exit_shadow.json, rules/doors.json, rules/regime.json, rules/effort.json, rules/open_facts.json, rules/greek_check.json, rules/mover_shadow.json.</p>
    ${trendExit(x.trend_exit)}
    ${entryShadow(x, bk)}
    ${moverShadow(x)}
    <p class="small">The day reads (opening doors, regime, opening size, effort vs result) are on <a href="#/dayread">Day read &gt; Today</a>.</p></details>`;
}

/* 3.73 entry shadow (Mandeep, 15 Dec: "or entry ?"): the same trades bought another way, recorded only */
function entryShadow(x, bk) {
  const E = x.entries || {}, W = x.entry_ways || {}, ways = E.ways || Object.keys(W);
  const accts = (E.accounts || []).filter((a) => a.trades);
  if (!ways.length) return "";
  if (!accts.length) return `<h3>Entry tests</h3><p class="small muted">The same trades bought another way (later, on a 1-minute close past the level, on a retest, with a lower limit): made after the close from the first day the five accounts trade with it.</p>`;
  const rs = (v) => v == null ? "–" : `<span class="nw ${v >= 0 ? "up" : "down"}">${sgnR(v)}</span>`;
  const filt = (k) => ["confirm", "retest"].includes((W[k] || {}).kind);
  const cell = (a, k) => {
    const w = (a.ways || {})[k] || {};
    const keep = filt(k) ? `<br><small class="muted nw">keeps ${w.taken} of ${a.trades}: ${rs(w.own)}</small><br><small class="muted nw">better ${w.better_own || 0} of ${a.days} (own exit)</small>`
      : `<br><small class="muted nw">${(W[k] || {}).kind === "dip" ? `fills ${w.taken} of ${a.trades}` : `takes ${w.taken}`}</small>`;
    return `<td class="r">${rs(w.trail)}<br><small class="muted nw">better ${w.better_trail || 0} of ${a.days} (trail)</small>${keep}</td>`;
  };
  const rows = accts.map((a) => `<tr><td><b>${esc(bk[a.acct] || a.acct)}</b></td><td class="r">${a.trades}</td><td class="r">${rs(a.actual)}</td><td class="r">${rs(a.all_trail)}</td>${ways.map((k) => cell(a, k)).join("")}</tr>`).join("");
  const T = E.total || {};
  return `<h3>Entry tests: ${T.trades} trades bought another way <span class="muted small">· ${esc(daySpan(T.dates) || `${T.days || "?"} days`)}${x.made ? ` · made ${esc(madeAt(x.made))}` : ""}</span></h3>
    <div class="table-wrap"><table><thead><tr><th>Account</th><th class="r">Trades</th><th class="r">Own exit</th><th class="r">Real entry, trailed</th>${ways.map((k) => `<th class="r">${esc((W[k] || {}).name || k)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>
    <p class="note">Same trades, nothing traded. Each way's top number: bought where that way buys (the option's recorded ask), then the main account's trail exit, to compare with "Real entry, trailed": only the entry differs. 2 / 5 min later: the ask that many minutes after the real buy. 1-min close past the level: the first 1-minute candle of the stock / index that closes past the alert's level its way within 5 minutes, else no trade. Retest: after a 1-minute close at least 0.15% past the level, the price comes back to it and a 1-minute candle closes past it its way, within 15 minutes; a close back through it, or no retest, means no trade. Limit 5% lower: a buy 5% below the price paid, filled if the ask reaches it within 10 minutes. For the two filters, "keeps" is the real result (own exit) of the trades they would have taken. Rules: rules/exit_shadow.json (entries).</p>`;
}



/* 3.80 mover-timing shadow (live/mover_shadow.py): the day's top movers replayed against five lists, recorded only -
   when each first listed each mover and which breaks it would have noticed in time. Nothing trades; the switch to a
   live rolling in-play refresh and/or the price-led nazar source is a later, approved change (champion vs challenger). */
function moverShadow(x) {
  const m = x.movers || {};
  if (!m.days) return "";
  const V = [
    ["inplay_static", "In-play, frozen 09:20 (today's list)"],
    ["inplay_rolling", "In-play on a rolling refresh"],
    ["price_led", "Price-led (top 30-min move, any volume)"],
    ["nazar_base", "Nazar base (09:20 in-play + heat movers)"],
    ["nazar_priceled", "Nazar base + price-led source"],
    ["dhan_movers", "Dhan market movers (price, option volume, OI lists)"],     // 3.84
  ];
  const pct = (v) => v == null ? "–" : `${(v * 100).toFixed(0)}%`;
  const rows = V.map(([k, label]) => {
    const v = m[k] || {};
    if (k === "dhan_movers" && !v.days) return `<tr><td>${label}</td><td class="r muted" colspan="3">recorded from the first session on 3.84</td></tr>`;
    return `<tr><td>${label}${v.days && v.days !== m.days ? ` <small class="muted">(${v.days} days)</small>` : ""}</td><td class="r">${v.movers_listed_per_day != null ? v.movers_listed_per_day : "–"} of 10</td>
      <td class="r">${v.mean_minutes_start_to_listing != null ? (v.mean_minutes_start_to_listing > 0 ? "+" : "") + v.mean_minutes_start_to_listing + " min" : "–"}</td>
      <td class="r">${pct(v.breaks_noticed_share)} <small class="muted">(${v.breaks_noticed || 0} of ${v.breaks_total || 0})</small></td></tr>`;
  }).join("");
  return `<h3>Mover-timing shadow ${m.made ? `<span class="muted small">· ${esc(m.days)} recorded days · made ${esc(madeAt(m.made))}</span>` : ""}</h3>
    <p class="small muted">How much earlier a list that is <b>refreshed</b> (or led by price, at any volume) catches the day's top-10 movers, against the frozen 09:20 list. "Breaks noticed" = the list already held the stock ≥5 min before it broke its day high/low or its opening range. Recorded only: nothing trades, no live list changes; the switch is a later, approved change. Rules: rules/mover_shadow.json.</p>
    <div class="table-wrap"><table><thead><tr><th>List</th><th class="r">Movers listed / day</th><th class="r">Start → first listing</th><th class="r">Breaks noticed in time</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}


/* 3.67 Day read (claude/fit_audit_1213.md items 4-5): the day reads lifted off the Paper card, shared by the Day read page */
function dayReadSections(x) {
  x = x || {};
  const pc = (v) => v == null ? "–" : `${v}%`;
  /* 3.60: the opening doors and effort vs result, recorded only */
  const D = x.doors || {}, DN = { balance: "Inside value (balance)", lean_up: "Above value, inside range", lean_dn: "Below value, inside range", gap_up: "Gap up (above the range)", gap_dn: "Gap down (below the range)" };
  const drows = Object.entries(D.by_door || {}).map(([k, v]) => `<tr><td>${esc(DN[k] || k)}</td><td class="r">${v.n}</td><td class="r">${pc(v.trend_day_pct)}</td>
      <td class="r">${v.trend_reads ? `${v.trend_reads} · ${pc(v.trend_right_pct)}` : "–"}</td><td class="r">${v.trend_reads ? `${pc(v.follow_pct)} <small class="muted">${v.after_avg_pct >= 0 ? "+" : ""}${v.after_avg_pct}%</small>` : "–"}</td></tr>`).join("");
  const when = (o) => `<span class="muted small">${esc(daySpan(o.dates, o.days))}${o.made ? ` · made ${esc(madeAt(o.made))}` : ""}</span>`;   // 3.74
  const doorsSect = D.n ? `<h3>Opening doors (where each symbol opened against yesterday's value area and range) ${when(D)}</h3>
    <p class="small">${D.n} symbol-days on ${D.days} recorded days (a day counts only with the day before it recorded too: the door is read against yesterday's value area); trend days (close − open at least half the day's range) ${pc(D.base_trend_day_pct)} of all. A trend read at ${esc(D.check || "09:45")} is worth something only if its symbols trend in that direction more often and keep going after the read.</p>
    <div class="table-wrap"><table><thead><tr><th>Door</th><th class="r">Symbol-days</th><th class="r">Trend days</th><th class="r">Trend reads · right</th><th class="r">Kept going after the read</th></tr></thead><tbody>${drows}</tbody></table></div>` : "";
  const E = x.effort || {}, ee = E.effort || {}, et = E.touch || {};
  const effSect = (ee.n || et.n) ? `<h3>Effort vs result at a level (footprint) ${when(E)}</h3>
    <p class="small">Heavy selling at support (or buying at resistance) that does not move price, then the other side takes over: <b>${ee.n || 0}</b> signals on ${E.days || 0} day${E.days === 1 ? "" : "s"}, +${esc(String((E.rules || {}).target_r || 1.5))}R first ${pc(ee.target_pct)}, stop first ${pc(ee.stop_pct)}, average ${ee.avg_r != null ? ee.avg_r + "R" : "–"}. The same setup without the footprint (a plain level touch and takeover): ${et.n || 0} signals, +${esc(String((E.rules || {}).target_r || 1.5))}R first ${pc(et.target_pct)}, average ${et.avg_r != null ? et.avg_r + "R" : "–"}. The footprint is worth something only if the first beats the second over many days.</p>` : "";
  /* 3.61: the clustering regime of the last half hour, and whether the rest of the day followed it */
  const RG = x.regime || {}, RN = { trending: "Trending", choppy: "Choppy", dead: "Dead (quiet)" };
  const rrows = Object.entries(RG.checks || {}).map(([chk, v]) => ["trending", "choppy", "dead"].filter((k) => (v.by || {})[k]).map((k) => {
    const b = v.by[k];
    return `<tr><td class="nw">${esc(chk)}</td><td>${esc(RN[k])}</td><td class="r">${b.n}</td><td class="r">${pc(b.follow_pct)}</td><td class="r">${b.move_avg_pct >= 0 ? "+" : ""}${b.move_avg_pct}%</td><td class="r">${b.rest_eff}</td></tr>`;
  }).join("")).join("");
  const regSect = rrows ? `<h3>Market regime of the last half hour (clusters found from the data) ${when(RG)}</h3>
    <p class="small">${RG.n} symbol-days on ${RG.days} recorded days, each read with clusters fitted only on the days before it. Worth something only if a trending half hour goes on in its direction after the check more than half the time.</p>
    <div class="table-wrap"><table><thead><tr><th>Check</th><th>Regime</th><th class="r">Reads</th><th class="r">Went on after</th><th class="r">Move after</th><th class="r">Rest of day efficiency</th></tr></thead><tbody>${rrows}</tbody></table></div>` : "";
  /* 3.63: opening size, gap fill by size, VIX/16 and the Greek check, recorded only */
  const OP = x.open || {}, sz = OP.size || [], SN = { big: "Big", normal: "Normal", small: "Small" };
  const sizeSect = sz.length ? `<h3>Opening size: the first 15 minutes against each symbol's usual ${when(OP)}</h3>
    <p class="small">${OP.size_n} symbol-days on ${OP.days} recorded days, each compared only with the days before it. Big = ${esc(String(OP.big_ratio))}× usual or more, small = ${esc(String(OP.small_ratio))}× or less. Worth something only if a big opening is followed by a big rest of the day more often (rank link ${OP.size_link != null ? OP.size_link : "–"}; 1 = always, 0 = no link).</p>
    <div class="table-wrap"><table><thead><tr><th>Opening</th><th class="r">Symbol-days</th><th class="r">Rest of day vs usual (median)</th><th class="r">Rest ${esc(String(OP.big_rest))}× usual or more</th></tr></thead><tbody>
    ${sz.map((r) => `<tr><td>${esc(SN[r.size] || r.size)}</td><td class="r">${r.n}</td><td class="r">${r.rest_median}×</td><td class="r">${pc(r.big_rest_pct)}</td></tr>`).join("")}</tbody></table></div>` : "";
  return { doorsSect, regSect, effSect, sizeSect };
}
/* 3.69 Research > Replay Lab: each recorded day replayed unseen through the whole system, its branches, its pattern */
async function pageReplayLab() {
  stopPageTimer();
  const v = await api("/api/replay_lab");
  const N = v.names || {}, nm = (k) => esc(N[k] || k);
  const rs = (x) => x == null ? "–" : `<span class="nw ${x >= 0 ? "up" : "down"}">${rupees(x)}</span>`;
  const sc = (S, title, unseen) => {
    if (!S || !S.days) return `<p class="small muted">${title}: no day yet.</p>`;
    const fixed = Object.entries(S.fixed || {}).sort((a, b) => b[1] - a[1]);
    const ds = (v.rows || []).filter((r) => !!r.unseen === unseen).map((r) => r.day);   // 3.74: which days, not only how many
    return `<h3>${title} <span class="muted small">${esc(daySpan(ds.length === S.days ? ds : null, S.days))}</span></h3>
      <div class="kpis"><div class="kpi"><b>${rs(S.actual)}</b><span>own exits, as traded</span></div>
        <div class="kpi"><b>${rs(S.picker)}</b><span>the picker (pattern, walk-forward): beat own exits on ${S.picker_beat_actual} days, lost on ${S.picker_lost_to_actual}</span></div>
        <div class="kpi"><b>${rs(S.hindsight)}</b><span>best branch each day in hindsight (no one could trade this)</span></div></div>
      <div class="table-wrap"><table><thead><tr><th>Every day the same branch</th><th class="r">Five accounts</th></tr></thead><tbody>
      ${fixed.map(([k, x]) => `<tr><td>${nm(k)}</td><td class="r">${rs(x)}</td></tr>`).join("")}</tbody></table></div>`;
  };
  const R = v.rules || {};
  /* 3.77: a day's fidelity against its own live day (the five paper accounts: same trades? P&L gap?) - shadow, shown only */
  const explainReplay = (f) => {
    const d = f.diagnosis || {}, cov = f.coverage || {}, lines = [];
    if (!f.side_checked) lines.push("Older score · call and put sides were not checked separately.");
    if (f.policy_mismatch) lines.push("A, F and GPT · account list or decision evidence does not match.");
    if (f.rehearsal) lines.push("Morning snapshot missing · rehearsal only.");
    if (cov.missing) lines.push(`Missing recording · ${cov.missing} min · ${(cov.first || []).join(", ")} IST`);
    if (cov.error) lines.push(cov.error);
    if (f.contract_changes) lines.push(`Different option contracts in ${f.contract_changes} matched trades`);
    if (d.errors) lines.push(...d.errors);
    const warnings = lines.map(x => `<br><small class="amber">${esc(x)}</small>`).join("");
    if (!d.counts || !Object.keys(d.counts).length) return warnings;
    const counts = Object.entries(d.counts).map(([k, n]) => esc(k) + " · " + esc(String(n))).join("<br>");
    const examples = (d.examples || []).map(e => {
      const who = e.side === "live" ? "Live only" : "Replay only";
      const what = [e.time, who, e.book, e.option || e.symbol, e.kind].filter(Boolean).join(" · ");
      return `<li>${esc(what)}<br>${esc([e.other_time, e.category, e.reason].filter(Boolean).join(" · "))}</li>`;
    }).join("");
    return warnings + `<details><summary>Unmatched trades</summary><div style="min-width:min(68vw,17rem);max-width:29rem;overflow-wrap:anywhere">
      ${counts}<br><small>Decision rows · live ${d.live_decisions} · replay ${d.replay_decisions}. First differences in IST.</small>
      <ol style="padding-left:1.3rem">${examples}</ol></div></details>`;
  };
  const fCell = (r) => {
    const f = r.fidelity;
    if (f && f.error) {                                           // 3.78: the fidelity could not be scored; its error is shown, and one retry is allowed
      const tries = r.fidelity_tries || 1;
      return `<td class="small down" title="${esc(String(f.error))}">Not scored: ${esc(String(f.error).slice(0, 50))}<br>
        <small class="muted">${tries >= 2 ? "2nd failure: it counts as done, shown here" : "one more replay will re-score it"}</small></td>`;
    }
    if (!f) return `<td class="muted">–</td>`;
    if (!f.live_trades && !f.replay_trades) return `<td class="muted">No trades on either side${explainReplay(f)}</td>`;
    const tag = f.policy_mismatch || f.rehearsal || f.coverage?.missing || f.coverage?.error ? '<span class="chip down">incomplete</span>' : f.pass ? `<span class="chip up">pass</span>` : `<span class="chip down">below bar</span>`;
    return `<td class="small">${f.live_trades ? `${f.matched}/${f.live_trades} live reproduced · ${f.replay_trades ? `${f.matched}/${f.replay_trades} replay were live` : "no replay trades"} (${f.both_ways_pct ?? "–"}%)` : `live traded nothing${f.replay_trades ? ` · ${f.replay_trades} replay trades` : ""}`}<br>
      <small class="muted">P&L ${rs(f.five_accounts_live_net)} → ${rs(f.five_accounts_replay_net)}, gap ${f.pnl_gap_pct}% (${R.fidelity_min_match_pct ?? 90}% / ${R.fidelity_max_pnl_gap_pct ?? 15}%)</small> ${tag}${explainReplay(f)}</td>`;
  };
  const rows = (v.rows || []).map((r) => `<tr><td class="nw">${esc(dayLabel(r.day))}<br><small class="${r.unseen ? "up" : "muted"}">${r.unseen ? "unseen" : "rehearsal"}</small></td>
      <td class="small">${esc((r.pattern || {}).key || "–")}<br><small class="muted">gap ${r.pattern && r.pattern.gap_pct != null ? r.pattern.gap_pct + "%" : "–"} · VIX ${r.pattern && r.pattern.vix_open != null ? r.pattern.vix_open : "–"} · door ${esc((r.pattern || {}).door || "–")}</small></td>
      <td class="r">${r.alerts ?? "–"}<br><small class="muted">${r.trades ?? 0} trades</small></td><td class="r">${rs(r.actual)}</td>
      <td>${nm(r.pick)} ${rs(r.picked)}<br><small class="muted">${esc(r.why)}</small></td><td>${nm(r.best)} ${rs(r.best_value)}</td>
      ${fCell(r)}</tr>`).join("");
  const extra = (v.fidelity_only || []).map(r => `<tr><td class="nw">${esc(dayLabel(r.day))}</td>
    <td colspan="5" class="muted">${r.fidelity?.account_policy ? "A · F · GPT" + ((r.fidelity.account_policy.books || []).length > 3 ? " · V" : "") : "No priced branches"} · comparison only</td>${fCell(r)}</tr>`).join("");
  const pats = (v.patterns || []).map((p) => `<tr><td>${esc(p.pattern)}</td><td class="r">${p.days}</td><td class="r">${rs(p.actual)}</td><td>${p.best ? `${nm(p.best)} ${rs(p.best_value)}` : "–"}</td></tr>`).join("");
  /* 3.77: the fidelity so far across all replayed days (each day checked against its own live day, five accounts) */
  const fSum = () => {
    const F = v.fidelity || {};
    if (!F.days) return F.unscored_days ? `Trade comparison unavailable · ${F.unscored_days} days with errors` : "No day with trades to compare yet.";
    const d = F.dated;
    const dated = d?.days ? `<b>A · F · GPT</b> · ${d.eligible} of ${d.days} days comparable · ${d.passed} passed · average match ${d.match == null ? "pending" : d.match + "%"}<br>` : "";
    return dated + `<b>Fidelity vs the live day · all accounts over time</b> (${F.days} days): ${F.pass_days || 0} pass the bar (${esc(String(R.fidelity_min_match_pct ?? 90))}% of trades matched both ways, P&L gap &le; ${esc(String(R.fidelity_max_pnl_gap_pct ?? 15))}% of that day's total |trade P&L|)${F.legacy_days ? ` · ${F.legacy_days} older scores` : ""} · average both-ways ${F.avg_both_pct ?? "–"}% · average P&L gap ${F.avg_gap_pct ?? "–"}%${F.unscored_days ? ` · <span class="down">${F.unscored_days} day${F.unscored_days > 1 ? "s" : ""} not scored (see the day's row)</span>` : ""}. Shadow only: it is shown, nothing trades on it.`;
  };

  /* 3.70: every way (exit shadow branches, written stacks, the AI's stacks) against the own exits, fair days apart */
  const byChip = (b) => `<span class="chip static">${b === "AI" ? "AI" : b === "written" ? "written" : "exit shadow"}</span>`;
  const lk = (L) => L && L.days ? `p ${L.p_adj < 0.001 ? "<0.001" : L.p_adj}<br><small class="muted">${L.days} day${L.days === 1 ? "" : "s"}</small>` : "–";
  const ideaRows = (v.ideas || []).map((r) => `<tr><td>${byChip(r.by)} <b>${esc(r.name || r.id)}</b>${r.words ? `<br><small class="muted">${esc(r.words)}</small>` : ""}${r.why ? `<br><small>${esc(r.why)}</small>` : ""}${r.born_day ? `<br><small class="muted">proposed ${esc(dayLabel(r.born_day))}</small>` : ""}</td>
      <td class="r">${r.fair_days}${r.fair_days ? `<br><small class="muted">better ${r.fair_better} · worse ${r.fair_worse}</small>` : ""}</td>
      <td class="r">${r.fair_days ? `${rs(r.fair)}<br><small class="muted">own ${rupees(r.fair_own)}</small>` : "–"}</td><td class="r">${lk(r.luck)}</td>
      <td class="small">${esc(r.verdict)}</td>
      <td class="r">${r.insample_days ? `${rs(r.insample)}<br><small class="muted">own ${rupees(r.insample_own)} · ${r.insample_days} day${r.insample_days === 1 ? "" : "s"}</small>` : "–"}</td></tr>`).join("");
  const AIx = v.ai || {}, asks = AIx.asks || [];
  const askLine = asks.length ? `Last asked ${esc(dayLabel(asks[0].day))}: ${asks[0].queued} new${(asks[0].rejected || []).length ? `, ${asks[0].rejected.length} refused (${esc(asks[0].rejected.slice(0, 3).map((x) => `${x.name || "?"}: ${x.why}`).join("; "))})` : ""}${asks[0].error ? ` (${esc(asks[0].error)})` : ""}.` : "Not asked yet: the first call comes the night after a day is replayed.";
  const errs = (v.stack_errors || []).length ? `<p class="small amber">Not scored (outside the grammar): ${esc(v.stack_errors.map((x) => `${x.id}: ${x.why}`).join("; "))}</p>` : "";
  /* 3.96: the day's own recorded ticks through the whole app again, against what the app did live (lab/tickreplay.py) */
  const TK = v.tick || {}, TR = TK.rules || {}, hm = (t) => new Date(t * 1000).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });
  const both = (s) => s && s.live ? `${s.same}/${s.live} live again (${s.live_pct}%)<br><small class="muted">${s.same}/${s.replay} replay were live (${s.replay_pct ?? "–"}%)</small>` : "–";
  const tickRows = (TK.days || []).map((d) => {
    const a = d.settled || {}, t = d.trades || {}, w = d.answers || {}, fm = d.first_minutes || {}, cv = d.coverage || {};
    const top = (o) => Object.entries(o || {}).map(([k, n]) => `${esc(k)} ${n}`).join(", ") || "none";
    return `<tr><td class="nw">${esc(dayLabel(d.day))}<br>${d.pass ? '<span class="chip up">pass</span>' : '<span class="chip down">not yet</span>'}</td>
      <td class="small">${(d.parts || []).map((p) => `${hm(p.from)}–${hm(p.to)}`).join(", ")}<br><small class="muted">${cv.pct}% of the session</small></td>
      <td class="small">${both(a)}</td><td class="small">${a.with_option ? `${a.same_option}/${a.with_option}` : "–"}</td>
      <td class="small">${w.answers ? `${w.same}/${w.answers} (${w.pct}%)` : "–"}</td>
      <td class="small">${t.live_trades || t.replay_trades ? `${t.matched}/${t.live_trades} live again · ${t.matched}/${t.replay_trades} replay were live<br><small class="muted">P&L ${rs(t.five_accounts_live_net)} → ${rs(t.five_accounts_replay_net)}${t.by_hand ? `<br>${t.by_hand} closed by you: its result is not compared` : ""}</small>` : "no new trades in these hours"}${(d.held || {}).live ? `<br>Exits of trades open at a restart: ${d.held.same_time}/${d.held.live} same time, ${d.held.same_price}/${d.held.live} same price` : ""}</td>
      <td class="small" style="min-width:14rem">${(d.why_not || []).map(esc).join("<br>") || "Everything within the bar"}
        <details><summary>Where it differs</summary><small>Only live: ${top(a.only_live)}<br>Only replay: ${top(a.only_replay)}${fm.live ? `<br>First minutes after a restart, counted apart: ${fm.same}/${fm.live}` : ""}${(w.differ || []).length ? "<br>" + w.differ.map(([k, n]) => `${esc(k)} (${n})`).join("<br>") : ""}</small></details></td></tr>`;
  }).join("");
  const tickSect = `<h2>Tick replay: does the replay do what the app did live?</h2>
    <p class="small">Each evening the day's recorded ticks, chains, order books and headlines go through the whole app again, at the moments the live scanner looked. A day with app restarts is played part by part. Pass: ${esc(String(TR.min_match_pct ?? 90))}% of alerts and trades the same both ways, P&L gap at most ${esc(String(TR.max_pnl_gap_pct ?? 15))}%, ${esc(String(TR.min_coverage_pct ?? 99))}% of the session recorded.</p>
    <div class="table-wrap"><table><thead><tr><th>Day</th><th>Recorded</th><th>Same alerts (within ${esc(String(TR.alert_s ?? 15))} s)</th><th>Same option</th><th>Accounts' answers</th><th>Trades</th><th>Why not a pass</th></tr></thead>
    <tbody>${tickRows || `<tr><td colspan="7" class="muted">No day played yet. The first one runs tonight.</td></tr>`}</tbody></table></div>`;
  main.innerHTML = `<h1 class="page-title">Replay Lab</h1>
    <p class="lede">Replay Lab runs the historical five paper accounts in an isolated copy. It uses the morning snapshot when available. The comparison below shows whether those trades matched the live day. A change in account rules can prevent a match.</p>
    <p class="small">${v.days || 0} day${v.days === 1 ? "" : "s"} with priced exits · ${(v.waiting || []).length} waiting${(v.waiting || []).length ? ` (${esc(v.waiting.slice(0, 5).map(dayShort).join(", "))})` : ""} · morning snapshots kept: ${v.snapshot_days || 0}${(v.snapshots || []).length ? ` (latest ${esc(dayLabel(v.snapshots[v.snapshots.length - 1]))})` : ""}. Runs each night after the Fusion Lab, ${esc(String(R.per_night))} days a night (${esc(String(R.per_weekend_night))} at the weekend), never past ${esc(String(R.stop_before))}.</p>
    <p class="small muted">A day needs its full recording (minutes, bars and option chains) to be replayed. A day replayed with today's models is a rehearsal: shown, but not counted as a fair test. Morning snapshots start on 14 Dec 2026, so fair tests start then.</p>
    ${tickSect}
    ${v.fidelity && v.fidelity.days > v.fidelity.pass_days ? '<p class="small amber">Some replays differ from live trading. Review Day by day before relying on simulated gains.</p>' : ""}
    ${sc(v.unseen, "Morning snapshots", true)}
    ${sc(v.rehearsal, "Rehearsals (today's models)", false)}
    <h2>Every way against the own exits: branches, stacks and the AI's ideas</h2>
    <p class="small">A stack mixes gates (skip a trade) and exits (own, trail, half), and can be limited to some accounts or some kinds of day. Each is scored on every replayed day's trades, without replaying. <b>Fair days</b> are unseen days the way was not written after: the written stacks count only after ${esc(String(((v.ideas || []).find((r) => r.by === "written") || {}).seen_through || "the day they were written"))}, each AI stack only on days it did not see. The luck test flips the sign of each day's difference at random; p is after the best-of-${(v.ideas || []).length} correction, so a lead under ${esc(String(R.luck_p ?? 0.05))} is hard to get by chance.</p>
    <p class="small">The AI (deep tier) reads only the replayed days and proposes up to ${esc(String(R.ai_ideas ?? 5))} new stacks a night, one call, only after a new replayed day. ${AIx.ideas || 0} AI stack${AIx.ideas === 1 ? "" : "s"} so far. ${askLine}</p>${errs}
    <div class="table-wrap"><table><thead><tr><th>Way</th><th class="r">Fair days</th><th class="r">Fair: way</th><th class="r">Luck</th><th>Verdict</th><th class="r">Seen days (in-sample)</th></tr></thead>
    <tbody>${ideaRows || `<tr><td colspan="6" class="muted">No replayed day yet.</td></tr>`}</tbody></table></div>
    <h2>Day by day</h2>
    <p class="small">${fSum()}</p>
    <div class="table-wrap"><table><thead><tr><th>Day</th><th>Pattern by 09:45 (${esc((R.pattern_keys || []).join(" · "))})</th><th class="r">Alerts</th><th class="r">Own exits</th><th>Picker's branch</th><th>Best in hindsight</th><th>Fidelity (vs live)</th></tr></thead>
    <tbody>${(extra + rows) || `<tr><td colspan="7" class="muted">No day replayed yet: the first runs tonight after the Fusion Lab.</td></tr>`}</tbody></table></div>
    <h2>By pattern</h2>
    <div class="table-wrap"><table><thead><tr><th>Pattern</th><th class="r">Days</th><th class="r">Own exits</th><th>Best branch so far</th></tr></thead>
    <tbody>${pats || `<tr><td colspan="4" class="muted">No pattern yet.</td></tr>`}</tbody></table></div>
    <p class="note">The picker uses a pattern once ${esc(String(R.min_pattern_days))} earlier days share it, otherwise all earlier days once there are ${esc(String(R.min_days))}, otherwise the accounts' own exits. It never offers a stack on a day that stack was written after. Nothing here changes what the accounts trade: promoting a branch or stack needs it to beat the own exits on fair days, pass the luck test, and your say-so. Rules: rules/replay_lab.json, rules/exit_shadow.json, rules/stacks.json.</p>`;
}

/* 3.67 Day read > Today: every reading of how today's day will go, with each forecaster's record (information only) */
async function pageDayRead() {
  stopPageTimer();
  const v = await api("/api/dayread");
  const pc = (x) => x == null ? "–" : `${x}%`;
  const S = dayReadSections(v);
  const em = v.expmove || {}, eml = v.expmove_live || {}, OP = v.open || {}, V = OP.vix || {}, D = (v.doors || {}).all || {};
  const RGc = ((v.regime || {}).checks) || {};
  const nm = (s) => s === "NIFTY" ? "Nifty" : s === "BANKNIFTY" ? "Bank Nifty" : s;
  const emRow = Object.entries(em).filter(([, r]) => r && r.pct != null).map(([s, r]) => `<div class="kpi"><b>${esc(r.word || "")}</b><span>${esc(nm(s))}: ±${r.pct}% (${r.lo_pct}–${r.hi_pct}%), about ${Number(r.pts || 0).toLocaleString("en-IN")} points high to low</span></div>`).join("");
  const st = v.size_today || {};
  const sizeNow = st.wait ? `<p class="small muted">Opening size: readable ${esc(st.wait)} (the first 15 minutes against each index's usual).</p>`
    : (st.rows || []).length ? `<p class="small">Opening size (first 15 minutes against the usual): ${st.rows.map((r) => `${esc(nm(r.sym))} <b class="${r.size === "big" ? "up" : r.size === "small" ? "muted" : ""}">${esc(r.size)}</b> <small class="muted">${r.ratio}×</small>`).join(" · ")}. A big opening was followed by a big rest of the day ${pc(((OP.size || []).find((x) => x.size === "big") || {}).big_rest_pct)} of the time, a small one ${pc(((OP.size || []).find((x) => x.size === "small") || {}).big_rest_pct)}.</p>` : "";
  const trend = (chk) => (((RGc[chk] || {}).by || {}).trending || {});
  const board = [
    ["Expected move (model)", "the index day's size, before 09:15", eml.graded ? `${eml.inside} of ${eml.graded} days inside its band` : "no graded day yet"],
    ["VIX/16", "Nifty's one-day move (one standard deviation)", V.days ? `close inside it ${pc(V.inside_pct)} of ${esc(daySpan(V.dates, V.days))} (about 68% if right); range ${V.ratio_median}× it` : "no recorded day yet"],
    ["Opening size", "the rest of the day's size, from the first 15 minutes", OP.size_n ? `rank link ${OP.size_link ?? "–"}; big opening → big rest ${pc(((OP.size || []).find((x) => x.size === "big") || {}).big_rest_pct)}, small ${pc(((OP.size || []).find((x) => x.size === "small") || {}).big_rest_pct)}` : "no read yet"],
    ["Opening doors", "a trend day, from where it opened (read 09:45)", D.trend_reads ? `trend reads right ${pc(D.trend_right_pct)}; kept going after the read ${pc(D.follow_pct)} (${D.trend_reads} reads)` : "no read yet"],
    ["Regime (last half hour)", "does a trending half hour go on", Object.keys(RGc).length ? Object.keys(RGc).map((k) => `${esc(k)}: ${pc(trend(k).follow_pct)} of ${trend(k).n || 0}`).join(" · ") : "no read yet"],
    ["Daily radar", "big-move chance and direction lean (old history model, frozen)", `<a href="#/check">its record on Radar check</a>`],
  ].map(([a, b, c]) => `<tr><td><b>${a}</b></td><td class="small">${b}</td><td class="small">${c}</td></tr>`).join("");
  main.innerHTML = `<h1 class="page-title">Day read</h1>
    <p class="lede">How today's day may go: its size, how it opened, and the regime. Each reading shows its own record on the recorded days, so you can see which ones are worth a look. Size can be read; direction mostly can't. Information only: nothing here alerts or trades.</p>
    <h2>Today <span class="muted small">${esc(dayLabel((v.phase || {}).day || todayIso()))}${(v.phase || {}).words ? ` · ${esc(v.phase.words)}` : ""}</span></h2>
    ${emRow ? `<div class="kpis">${emRow}</div>` : `<p class="muted small">The expected move appears before the open${(v.phase || {}).phase === "after_close" || (v.phase || {}).phase === "no_session" ? `; the next one before ${esc(dayLabel(v.phase.next_session))} 09:15` : ""}.</p>`}
    ${vix16Line(v.vix16)}${sizeNow}
    <h2>Which forecaster has been right</h2>
    <div class="table-wrap"><table><thead><tr><th>Reading</th><th>What it says</th><th>Its record on the recorded days</th></tr></thead><tbody>${board}</tbody></table></div>
    ${S.sizeSect}${(OP.gaps || []).length ? `<h3>Gap fill by gap size (every F&amp;O stock and index) <span class="muted small">${esc(daySpan(OP.dates, OP.days))}</span></h3>${gapFillTable(OP.gaps, OP.fill_within)}` : ""}${S.doorsSect}${S.regSect}${S.effSect}
    <p class="note">Rules: rules/open_facts.json, rules/doors.json, rules/regime.json, rules/effort.json. Built after each close from the day's recording.</p>`;
}

/* 3.65: shared sections moved off the Paper card (claude/fit_audit_1213.md item 3): every stock's gap fill (Live opening
   estimate, Moves & news), VIX/16 (Today's expected move) and the Greek check with the alert grade (Alert quality) */
function gapFillTable(gp, within) {
  const pc = (v) => v == null ? "–" : `${v}%`;
  if (!(gp || []).length) return "";
  return `<div class="table-wrap"><table><thead><tr><th>Gap</th><th class="r">Gaps</th><th class="r">Filled that day</th><th class="r">Filled within ${esc(String(within || 60))} min</th><th class="r">Closed beyond the open the gap's way</th></tr></thead><tbody>
    ${gp.map((r) => `<tr><td class="nw">${esc(r.bin)}</td><td class="r">${r.n}</td><td class="r">${pc(r.filled_pct)}</td><td class="r">${pc(r.within_pct)}</td><td class="r">${pc(r.kept_pct)}</td></tr>`).join("")}</tbody></table></div>`;
}
function vix16Line(v) {
  if (!v || (!v.implied_pts && !(v.record || {}).days)) return "";
  const R = v.record || {};
  return `<p class="small" style="margin:2px 0">VIX/16: ${v.implied_pts ? `India VIX ${v.vix} → Nifty <b>±${Number(v.implied_pts).toLocaleString("en-IN")} points</b> (${v.implied_pct}%, ${Number(v.lo).toLocaleString("en-IN")} – ${Number(v.hi).toLocaleString("en-IN")}) for one standard deviation. ` : ""}${R.days ? `On ${R.days} recorded days the close stayed inside it ${R.inside_pct}% of the time (about 68% expected) and the day's range was ${R.ratio_median}× it.${R.both_days ? ` Range forecast error: VIX ${R.both_vix_err}% vs the expected-move model ${R.both_em_err}%.` : ""}` : ""}</p>`;
}
function vix16Table(v) {
  const rows = (v && v.rows) || [];
  if (!rows.length) return "";
  return `<div class="table-wrap"><table><thead><tr><th>Day</th><th class="r">VIX</th><th class="r">Implied</th><th class="r">Close move</th><th class="r">Range</th><th class="r">VIX range forecast</th><th class="r">Model forecast</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td class="nw">${esc(dayLabel(r.day))}</td><td class="r">${r.vix}</td><td class="r">${r.implied}</td><td class="r ${r.inside ? "" : "amber"}">${r.move}</td><td class="r">${r.range}</td><td class="r">${r.vix_fc != null ? r.vix_fc : "–"}</td><td class="r">${r.em_fc != null ? r.em_fc : "–"}</td></tr>`).join("")}</tbody></table></div>`;
}
function greekSection(G) {
  G = G || {};
  if (!G.n) return "";
  const pc = (v) => v == null ? "–" : `${v}%`;
  const gl = (v) => v && v.n ? `${v.n} · ${pc(v.worked)} / ${pc(v.failed)} / ${pc(v.neither)} · <span class="${v.ret >= 0 ? "up" : "down"}">${v.ret >= 0 ? "+" : ""}${v.ret}%</span>` : "–";
  const half = (v) => v && v.n ? `<small class="muted nw">older ${v.old != null ? (v.old >= 0 ? "+" : "") + v.old + "%" : "–"} · newer ${v.new != null ? (v.new >= 0 ? "+" : "") + v.new + "%" : "–"}</small>` : "";
  return `<h2>Alert grade by days to expiry, and the Greek check</h2>
    <p class="small">${G.n} graded alerts with an option on ${G.days} recorded day${G.days === 1 ? "" : "s"}. Each cell: alerts · worked (+20% first) / failed (−20% first) / neither in 60 min · average result in % of the premium (+20, −20 or the 60-minute change). Worked % alone flatters expiry-day options: they hit both sides fast.</p>
    <div class="table-wrap"><table><thead><tr><th>Days to expiry</th><th>All alerts</th><th>Model ${esc(String(G.model_p_min))}+</th></tr></thead><tbody>
    ${(G.by_dte || []).map((r) => `<tr><td class="nw">${esc(r.bucket)}</td><td>${gl(r)}</td><td>${gl(r.model)}</td></tr>`).join("")}</tbody></table></div>
    <div class="table-wrap"><table><thead><tr><th>Greek check</th><th>Alerts · worked / failed / neither · result</th><th>Older vs newer half</th></tr></thead><tbody>
    <tr><td><b>Pass</b></td><td>${gl(G.pass)}</td><td>${half(G.pass)}</td></tr><tr><td><b>Fail</b></td><td>${gl(G.fail)}</td><td>${half(G.fail)}</td></tr>
    ${(G.checks || []).map((r) => `<tr><td>&nbsp;· ${esc(r.name)}</td><td>${gl(r)}</td><td>${half(r)}</td></tr>`).join("")}</tbody></table></div>
    <p class="small muted">Fails on: expiry day, IV / HV above ${esc(String((G.rules || {}).iv_hv_max))}, IV falling (${esc(String((G.rules || {}).iv_chg_min))} IV points or less in 15 min). Pass beat fail on ${G.pass_beat_days} of ${G.both_days} days. Theta's share of the premium is recorded and shown by band, not yet part of the check.${G.rebuilt ? ` ${G.rebuilt} alerts from before 3.63 had their facts rebuilt from the recording.` : ""}</p>`;
}

/* 2.69 (Mandeep: "sabhi trades ka mila ke bhi dikhao"): every paper account added up, on every tab */
function paperTotal(t) {
  if (!t || !t.total) return "";
  const T = t.total, cls = (v) => (v || 0) >= 0 ? "up" : "down";
  /* 3.74: "Best today" ranked the accounts by their whole record (since the fresh start), not by today: today's money now,
     and the record's own total is named with the day it starts */
  const acc = (t.accounts || []).filter((a) => !a.error).map((a) => ({ ...a, v: a.today || 0, all: (a.booked || 0) + (a.open_pnl || 0) }));
  const one = (a) => `${esc(a.name)} <b class="${cls(a.v)}">${rupees(a.v)}</b>`;
  const oneAll = (a) => `${esc(a.name)} <b class="${cls(a.all)}">${rupees(a.all)}</b>`;
  const ranked = [...acc].sort((a, b) => b.v - a.v), moved = ranked.filter((a) => a.v);
  const since = T.since ? `since ${dayLabel(T.since)}` : "since the record began";
  const today = T.day ? dayLabel(T.day) : "today";
  const per = (moved.length ? `Best on ${today}: ${moved.slice(0, 3).map(one).join(" · ")}${moved.length > 3 ? ` &nbsp; Worst: ${moved.slice(-3).reverse().map(one).join(" · ")}` : ""}` : `No account has moved on ${today}.`)
    + `<details class="fold" style="margin:6px 0 0;padding:4px 10px"><summary>Every account, ${since} (${acc.length})</summary><p class="small muted" style="margin:4px 0">${[...acc].sort((a, b) => b.all - a.all).map(oneAll).join(" · ")}</p></details>`;
  return `<div class="panel tight pp-total" style="margin:10px 0"><div class="kpis kpi4" style="margin:0">
      <div class="kpi"><b class="${cls(T.net)}">${rupees(T.net)}</b><span>All accounts, ${esc(since)}: net (booked + open)</span></div>
      <div class="kpi"><b class="${cls(T.today)}">${rupees(T.today)}</b><span>${esc(today)}, all accounts (booked + open)</span></div>
      <div class="kpi"><b>${(T.trades || 0).toLocaleString("en-IN")}</b><span>Closed trades ${esc(since)}${T.won_pct != null ? ` · ${T.won_pct}% won` : ""}</span></div>
      <div class="kpi"><b>${T.open || 0}</b><span>Open now · ${rupees(T.open_pnl)}</span></div></div>
    ${T.today_once != null && T.today_all_n ? `<p class="small" style="margin:8px 0 0">${esc(T.day ? dayLabel(T.day) : "Today")}, each option once (the first account that took it, 1 lot): <b class="${cls(T.today_once)}">${rupees(T.today_once)}</b> on ${T.today_once_n} options. The accounts took ${T.today_all_n} trades between them: many copy the same option, so "Today, all accounts" counts one idea several times.</p>` : ""}
    <div class="small muted" style="margin:8px 0 0">${per}</div></div>`;
}

/* 2.48: why paper trades were not taken today (no free money, market closed, old quote) */
function skippedLine(sk) {
  const e = Object.entries(sk || {});
  if (!e.length) return "";
  return `<div class="note">Not taken today: ${e.map(([k, n]) => `<b>${n}</b> × ${esc(k)}`).join(" · ")}. Paper trades never use more than the free money and never open outside an NSE session or on an old price.</div>`;
}

/* 3.09: a chart exit waits for the stock / index price, not a premium %: show that (the stored premium target of a chart
   exit is only a placeholder and its premium stop only the emergency one) */
function exitCell(t) {
  const v = t.exit_view;
  if (v?.style === "parts") return `<span title="${esc(v.words)}">${esc(v.next)}<br><small class="muted">stop ${fx(t.stop)}</small></span>`;
  if (!v || v.stop == null) return `${fx(t.target)} / ${fx(t.stop)}`;
  const und = esc(t.sym || ""), side = v.d > 0 ? "below" : "above";
  const tgt = v.target != null ? `${v.hit1 ? "T2" : (v.t1 != null ? "T1" : "target")} ${fx(v.target)}` : "no fixed target · trails";
  return `<span title="${esc(v.words || "")}">${und} ${tgt}<br><small class="muted">stop: ${und} ${side} ${fx(v.stop)} · emergency ${fx(t.stop)}</small></span>`;
}

function drawPaper(p, first, view = {}) {
  const focused = !!view.entry_only && p.source !== "sim" && p.source !== "replay";
  const isA = focused && p.book === view.entry_only;
  const isGPT = focused && !!view.ranked_id && p.book === view.ranked_id;
  const isF = focused && !!view.portfolio?.id && p.book === view.portfolio.id;
  const isV = focused && !!view.openvol && p.book === view.openvol.id;
  if ($("#pp-main")?.contains(document.activeElement) && ["INPUT","SELECT"].includes(document.activeElement.tagName)) return;
  const restore = keepFolds(main);
  const s = p.settings || {}, A = p.account || {};
  const mode = (t) => t.mode?.startsWith("ov:") ? ` · rank ${esc(t.mode.split(":")[1])} · ${esc(t.mode.split(":")[2])}x volume` : t.mode?.startsWith("gpt:") ? " · GPT · "+esc(t.mode.split(":")[1]) : t.mode?.startsWith("route:") ? routeLabel(t) : t.manual === 3 ? ` · <span class="amber">aggressive</span>` : t.manual === 2 ? ` · <span class="down">override</span>` : t.manual === 4 ? " · by you (chain/chart)" : t.manual ? " · by you" : " · auto";
  const sideTag = (t) => (t.dir || 1) > 0 ? `<span class="pill p-up">BUY</span>` : `<span class="pill p-down">SELL</span>`;
  const links = (t) => `<span class="row-links"><a href="#/chart?s=${encodeURIComponent(t.sym)}">Chart</a> · <a href="#/sym?s=${encodeURIComponent(t.sym)}">Option chain</a></span>`;
  const stockNow = (t) => {
    const u = t.und_now || {}, now = t.und_last || u.spot;
    const since = t.und_entry && now ? (now / t.und_entry - 1) * 100 : null;
    return `<b>${esc(t.sym)}</b> ${now ? fx(now) : "–"} ${u.chg_pct != null ? `<small class="${u.chg_pct >= 0 ? "up" : "down"}">${u.chg_pct >= 0 ? "+" : ""}${u.chg_pct.toFixed(2)}% today</small>` : ""}${since != null ? `<br><small class="muted">since entry ${since >= 0 ? "+" : ""}${since.toFixed(2)}%</small>` : ""}`;
  };
  const stockClosed = (t) => {
    if (t.und_entry && t.und_exit) { const m = (t.und_exit / t.und_entry - 1) * 100;
      return `<b>${esc(t.sym)}</b> ${fx(t.und_entry)} → ${fx(t.und_exit)} <small class="${m >= 0 ? "up" : "down"}">${m >= 0 ? "+" : ""}${m.toFixed(2)}%</small>`; }
    const u = t.und_now || {};
    return `<b>${esc(t.sym)}</b> ${u.spot ? `now ${fx(u.spot)}` : ""} ${u.chg_pct != null ? `<small class="${u.chg_pct >= 0 ? "up" : "down"}">${u.chg_pct >= 0 ? "+" : ""}${u.chg_pct.toFixed(2)}% today</small>` : ""}`;
  };
  const open = p.open.map((t) => {
    const chg = t.last && t.entry ? (t.last / t.entry - 1) * 100 : null;
    return `<tr data-qk="${esc(t.opt_key || "")}" data-entry="${t.entry}" data-qty="${(t.lot || 0) * (t.lots || 0)}" data-dir="${t.dir || 1}"><td>${sideTag(t)} <b>${esc(t.label)}</b> × ${t.lots}<br><small class="muted">${esc(KIND[t.kind] || t.kind)}${mode(t)}</small><br>${sizeLine(t)}${links(t)}</td><td>${stockNow(t)}</td><td>${esc((t.day || "").slice(5))} ${hm(t.entry_ts)}</td><td class="r">${fx(t.entry)}</td><td class="r" data-q="now">${fx(t.last)} ${fpc(chg, 1)}${t.px_ts ? `<br><small class="muted" title="Exchange time of this price">at ${hms(t.px_ts)}</small>` : ""}</td>
      <td class="r">${exitCell(t)}</td><td class="r ${t.unreal >= 0 ? "up" : "down"}" data-q="pnl"><b>${rupees(t.unreal)}</b></td><td>${p.book ? `<button class="link-btn" data-close-book="${t.id}">Exit</button>` : `<button class="link-btn" data-close="${t.id}">Exit</button>`}</td></tr>`;
  }).join("");
  // 2.40: the latest 25 closed trades (the rest one tap away), dates short and on one line
  const shortDay = (d) => { try { return new Date(d + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" }); } catch (_) { return d; } };
  const nShow = window.innerWidth < 700 ? 10 : 25;
  const allClosed = L.paperAll || p.closed.length <= nShow;
  const closed = (allClosed ? p.closed : p.closed.slice(0, nShow)).map((t) => `<tr><td>${sideTag(t)} <b>${esc(t.label)}</b><br><small class="muted">${esc(KIND[t.kind] || t.kind)}${mode(t)}</small><br>${sizeLine(t)}${links(t)}</td><td>${stockClosed(t)}</td><td class="nw">${esc(shortDay(t.day))}<br><small class="muted">${hm(t.entry_ts)}–${hm(t.exit_ts)}</small></td><td class="r nw">${fx(t.entry)} → ${fx(t.exit)}</td><td class="nw">${esc(t.reason)}</td><td class="r muted">${rupees(t.costs)}</td><td class="r ${t.net >= 0 ? "up" : "down"}"><b>${rupees(t.net)}</b>${t.real_net != null ? `<br><small class="muted" title="At the real quantity">real ${rupees(t.real_net)}</small>` : ""}</td></tr>`).join("");
  const kinds = p.by_kind.map((b) => `<tr><td>${esc(KIND[b.kind] || b.kind)}</td><td class="r">${b.n}</td><td class="r">${b.win_rate}%</td><td class="r ${b.avg >= 0 ? "up" : "down"}">${rupees(b.avg)}</td><td class="r ${b.net >= 0 ? "up" : "down"}"><b>${rupees(b.net)}</b></td></tr>`).join("");
  const cls = (v) => v >= 0 ? "up" : "down";
  const keepTop = $("#pp-top"); if (keepTop) main.appendChild(keepTop);       // out of the way while the rest redraws
  if (!$("#pp-main")) main.insertAdjacentHTML("afterbegin", `<div id="pp-main"></div>`);
  const isMain = !p.book;                                      // 2.49: Main account or an extra one (Best only, 3% a day)
  $("#pp-main").innerHTML = `<div class="toolbar"><h1 class="page-title" style="margin:0">Paper trading</h1>
      <div class="btn-row" style="margin:0">${p.open.length ? `<button class="btn danger" id="pp-closeall">Exit all${isMain ? "" : ` in ${esc(p.name || "this account")}`} (${p.open.length})</button>` : ""}
        <a class="btn" href="#/briefs">Day report</a></div></div>
    ${view.unavailable ? '<p class="banner">Buyer review unavailable. If the server was updated, restart Stockway to load the new code.</p>' : ""}
    ${focused ? accountLine(view,p) : paperTotal(L.ppTotal)+bookTabs()+exitShadow(L.ppXs)}
    ${!focused && !isMain ? bookHead(p) : ""}
    ${!focused ? skippedLine(p.skipped_today) : ""}
    <div class="kpis kpi6 acct">
      <div class="kpi"><b>${rupees(A.equity)}</b><span>Account value now <small class="${cls(A.return_pct || 0)}">${A.return_pct >= 0 ? "+" : ""}${(A.return_pct || 0).toFixed(2)}%</small></span></div>
      <div class="kpi"><b class="${cls(A.today || 0)}">${rupees(A.today)}</b><span>Today: booked ${rupees(A.today_booked)} + open ${rupees(A.unrealised)}</span></div>
      <div class="kpi"><b>${rupees(A.free)}</b><span>Free to use</span></div>
      <div class="kpi"><b>${rupees(A.used)}</b><span>In open positions (${p.open.length})</span></div>
      <div class="kpi"><b class="${cls(A.realised || 0)}">${rupees(A.realised)}</b><span>All booked P&amp;L (${p.n} trades, ${p.win_rate != null ? p.win_rate + "% won" : "–"})</span></div>
      <div class="kpi"><b>${rupees(A.capital)}</b><span>Starting capital</span></div></div>
    ${realQuantityLine(p.real_quantity)}
    ${!focused && !isMain ? bookCompare() : ""}
    ${isA || isF || isGPT || isV ? `<details class="fold" data-review="rules"><summary>Account ${isV?"V":isGPT?"GPT":isF?"F":"A"} · Rules, capital and skipped alerts</summary>${bookHead(p)}${skippedLine(p.skipped_today)}</details>` : ""}
    <details class="fold" id="pp-fold" ${L.ppFold ? "open" : ""} style="${isMain && !focused ? "" : "display:none"}"><summary>Capital, prop-firm challenge and auto trading${p.aggressive ? ` <span class="pill p-amber">aggressive ON</span>` : ""}</summary>
    <div id="pp-slot"></div>
    <div class="panel tight agg ${p.aggressive ? "on" : ""}" style="margin-top:14px;${isMain ? "" : "display:none"}"><label class="check"><input type="checkbox" id="pp-agg" ${p.aggressive ? "checked" : ""}>
      <span><b>Aggressive auto trading</b> ${p.aggressive ? `<span class="pill p-amber">ON</span>` : ""}<small>Paper only. The system takes every up/down idea automatically (Important and Act-now), even when the risk check says BLOCK; up to ${s.aggressive_max_open || 15} open at once, between 09:16 and ${esc(s.exit_time || "15:15")}. Tagged "aggressive" so the Day report shows what it earns apart. Day 1 data: trades against the risk check lost money, so watch this record before trusting it.</small></span></label></div>
    </details>
    ${p.guard && (!focused || ((isA || isF || isGPT) && view.running)) ? `<div class="${p.guard.blocked ? "banner" : "note"}" style="${p.guard.blocked ? "margin-top:14px" : ""}">${p.guard.blocked ? "⛔ " + esc(p.guard.why) + (p.aggressive ? " (aggressive mode keeps trading)" : "") : `Risk guard: ₹${fk(p.guard.risk_per_trade)} at risk per trade, stops new trades after a ₹${fk(Math.abs(p.guard.loss_limit))} loss or ${s.max_trades_day} trades in a day. Today: ${p.guard.trades_today} trades.`}</div>` : ""}
    <h2>Open positions</h2>
    <div class="table-wrap"><table><thead><tr><th>Option</th><th>Stock</th><th>In at</th><th class="r">Entry</th><th class="r">Now</th><th class="r">Target / stop</th><th class="r">P&amp;L</th><th></th></tr></thead><tbody>${open || `<tr><td colspan="8" class="muted">No open paper trades.${focused ? "" : " Buy from an alert, the option chain or the chart."}</td></tr>`}</tbody></table></div>
    ${isF ? routePanel(view.portfolio,p) : ""}
    ${isV ? openvolPanel(view.openvol) : ""}
    ${isGPT && !view.unavailable ? `<details class="fold" data-review="replay-check"><summary>GPT replay vs Paper A · Excluded from GPT balance</summary>${trialPanel(view)}</details>` : ""}
    ${isA ? exitShadow(L.ppXs,view.books,true) : ""}
    <div class="split" style="margin-top:28px"><div><h2 style="margin-top:0">Which alerts make money${p.first_day ? ` <span class="muted small">closed trades since ${esc(dayLabel(p.first_day))}</span>` : ""}</h2>
      <div class="table-wrap"><table><thead><tr><th>Alert type</th><th class="r">Trades</th><th class="r">Win</th><th class="r">Avg</th><th class="r">Total</th></tr></thead><tbody>${kinds || `<tr><td colspan="5" class="muted">Fills in as trades close.</td></tr>`}</tbody></table></div></div>
      <div><h2 style="margin-top:0">Equity</h2><div class="chart" id="eq-chart" style="height:240px"></div></div></div>
    <h2>Closed trades <span class="muted small">${(p.n != null ? p.n : p.closed.length).toLocaleString("en-IN")}${p.first_day ? ` since ${esc(dayLabel(p.first_day))}` : ""}${p.n > p.closed.length ? ` · latest ${p.closed.length} shown` : ""}</span></h2>
    <div class="table-wrap"><table class="pp-closed"><thead><tr><th>Option</th><th>Stock</th><th>When</th><th class="r">Price</th><th>Exit</th><th class="r">Charges</th><th class="r">Net</th></tr></thead><tbody>${closed || `<tr><td colspan="7" class="muted">None yet.</td></tr>`}</tbody></table></div>
    ${p.closed.length > nShow ? `<p style="margin:8px 0 0"><button class="btn" id="pp-all">${allClosed ? `Show the latest ${nShow} only` : `Show all ${p.closed.length.toLocaleString("en-IN")} closed trades`}</button></p>` : ""}
    ${!focused && isMain ? bookCompare() + bookReview() : ""}
    <p class="note">Paper only: no order ever reaches a broker. Charges are real (brokerage, STT, exchange, GST, stamp). ${focused ? "" : p.exit_words ? `Exit on the chart of the stock or index (the base since 26 Nov), on its 5-minute ATR: ${esc(p.exit_words)}; no time limit; all out by ${esc(s.exit_time)}. The old +${s.target_pct}% / −${s.stop_pct}% / ${s.max_hold_min} min exit keeps running on the same trades in "Main · old exit (%)", to compare.` : `Target +${s.target_pct}% / stop −${s.stop_pct}% on the option; alert trades exit after ${s.max_hold_min} min, all by ${esc(s.exit_time)}.`} ${p.source === "sim" ? "<b>Showing simulator trades.</b>" : p.source === "replay" ? "<b>Showing replay trades (a recorded day played again).</b>" : ""}</p>`;
  restore();
  const history = $("#pp-history");
  if (history) history.onchange = () => {
    L.paperAll = false;
    location.hash = history.value === view.entry_only ? "#/paper" : "#/paper?b=" + encodeURIComponent(history.value);
  };
  main.querySelectorAll("[data-close]").forEach((b) => b.onclick = async () => { try { await post(`/api/live/paper/${b.dataset.close}/close`, {}); toast("Closed"); pagePaper(); } catch (e) { toast(e.message); } });
  main.querySelectorAll("[data-close-book]").forEach((b) => b.onclick = async () => { b.disabled = true;
    try { const r = await post(`/api/live/paper/books/${encodeURIComponent(p.book)}/${b.dataset.closeBook}/close`, {}); toast(`Closed · ${rupees(r.net)}`); L.ppTotAt = 0; pagePaper(); } catch (e) { toast(e.message); b.disabled = false; } });
  main.querySelectorAll("[data-keep]").forEach((b) => b.onclick = async () => { b.disabled = true;
    try { await post(`/api/live/paper/books/${encodeURIComponent(b.dataset.keep)}/keep`, {}); toast("Turned back on"); L.books = null; pagePaper(); } catch (e) { toast(e.message); b.disabled = false; } });
  main.querySelectorAll("[data-book]").forEach((b) => b.onclick = () => { L.paperBook = b.dataset.book; L.paperAll = false;
    location.hash = L.paperBook === "main" ? "#/paper" : `#/paper?b=${encodeURIComponent(L.paperBook)}`; });
  { const sel = $("#pp-book-sel"); if (sel) sel.onchange = () => { if (!sel.value) return; L.paperBook = sel.value; L.paperAll = false;
      location.hash = L.paperBook === "main" ? "#/paper" : `#/paper?b=${encodeURIComponent(L.paperBook)}`; }; }
  { const fd = $("#pp-fold"); if (fd) fd.ontoggle = () => { L.ppFold = fd.open; }; }
  { const fx = $("#pp-xs"); if (fx) fx.ontoggle = () => { L.ppXsOpen = fx.open; }; }
  { const f = $("#bk-cap-form"); if (f) f.onsubmit = async (ev) => { ev.preventDefault();
      const v = ($("#bk-cap").value || "").trim(); if (!v) return;
      try { const r = await post(`/api/live/paper/books/${encodeURIComponent(p.book)}`, { amount: v }); toast(`${p.name}: capital ${rupees(r.capital)}`); L.books = null; pagePaper(); } catch (e) { toast(e.message); } }; }
  { const b = $("#pp-all"); if (b) b.onclick = () => { L.paperAll = !L.paperAll; pagePaper(); }; }
  // capital box + challenge + patterns: built once, then moved into place on every redraw (typing is never reset)
  let top = $("#pp-top");
  if (!top) { main.insertAdjacentHTML("beforeend", `<div id="pp-top"></div>`); top = $("#pp-top"); }
  if (!focused && (first || !top.firstChild)) {
    top.innerHTML = capitalBox(A.capital) + `<div id="pp-coach"></div>`;
    bindCapitalBox(() => pagePaper());
    api("/api/live/coach").then((c) => { const el = $("#pp-coach"); if (el) { el.innerHTML = coachBox(c);
      const b = $("#ch-new"); if (b) b.onclick = async () => { if (!window.confirm("Start a new challenge from today? Earlier trades stop counting for it.")) return;
        try { await post("/api/live/coach/challenge", {}); toast("New challenge started today"); pagePaper(); } catch (e) { toast(e.message); } }; } }).catch(() => {});
  }
  const slot = $("#pp-slot"); if (slot && top) { slot.appendChild(top); top.style.display = isMain ? "" : "none"; }
  const ca = $("#pp-closeall");
  if (ca) ca.onclick = async () => { if (!window.confirm(`Exit all ${p.open.length} open paper positions${isMain ? "" : ` of ${p.name || "this account"}`} at the live price?`)) return;
    ca.disabled = true; try { const r = await post(isMain ? "/api/live/paper/close_all" : `/api/live/paper/books/${encodeURIComponent(p.book)}/close_all`, {}); toast(`Closed ${r.closed} · net ${rupees(r.net)}`); L.ppTotAt = 0; pagePaper(); } catch (e) { toast(e.message); ca.disabled = false; } };
  $("#pp-agg").onchange = async (e) => {
    const on = e.target.checked;
    if (on && !window.confirm("Aggressive auto trading (paper only): the system will take every up/down idea, even ones the risk check blocks. Turn on?")) { e.target.checked = false; return; }
    try { await post("/api/live/paper/settings", { aggressive: on }); toast(on ? "Aggressive auto trading ON (paper)" : "Aggressive auto trading off"); pagePaper(); } catch (err) { toast(err.message); e.target.checked = !on; } };
  const el = $("#eq-chart");
  if (p.equity.length && window.Plotly) {
    const first = p.closed.length ? Math.min(...p.closed.map((t) => t.entry_ts)) : p.equity[0].ts - 60;
    const eq = [{ ts: first, equity: 0 }, ...p.equity];
    Plotly.react(el, [{ x: eq.map((e) => new Date(e.ts * 1000)), y: eq.map((e) => e.equity), type: "scatter", mode: "lines", line: { color: C.signal, width: 2, shape: "hv" }, fill: "tozeroy", fillcolor: alpha(C.signal, .08) }],
      plotLayout({ margin: { l: 60, r: 12, t: 8, b: 30 }, xaxis: { gridcolor: C.grid, type: "date", tickformat: "%d %b %H:%M" }, yaxis: { gridcolor: C.grid, tickprefix: "₹", zeroline: true, zerolinecolor: C.rule } }), plotCfg);
  } else el.innerHTML = `<p class="muted" style="padding:16px">Your running P&amp;L appears here.</p>`;
}

/* ---------------- page: Connect / live settings */
/* 2.52: Kite (Zerodha) as the backup live feed and cross-check for Upstox. Market data only, never orders. */
function kitePanel(kf, s, q) {
  kf = kf || {};
  const r = kf.router || {}, b = r.backup || {}, c = r.cross || {};
  const pill = kf.kite_logged_in ? `<span class="pill p-up">Logged in${kf.kite_user ? " as " + esc(kf.kite_user) : ""}</span>` : kf.kite_keys ? `<span class="pill p-amber">Keys saved, log in needed</span>` : `<span class="pill">optional</span>`;
  const fo = s["live.feeds_failover"] || kf.failover || "shadow";
  const now = kf.running && kf.router ? `<p class="small" style="margin:10px 0 0"><b>Now:</b> ${esc(b.message || b.status || "")}${b.connected ? ` · ${(b.instruments || 0).toLocaleString("en-IN")} instruments streaming` : ""}${c.compared ? ` · cross-check: <b>${c.match_pct}%</b> of ${c.compared} prices agree, Upstox behind on ${c.upstox_behind}, Kite behind on ${c.kite_behind}` : ""}${r.active === "Kite" ? ` · <span class="amber">prices from Kite now</span>` : ""}${(r.would_switch || []).length ? ` · would have switched ${r.would_switch.length} time(s) today` : ""}</p>` : "";
  return `<div class="panel" style="margin-top:18px"><h2 style="margin-top:0">1b. Kite (Zerodha): backup feed ${pill}</h2>
    <p class="muted" style="margin-top:0">A second live feed next to Upstox: the same prices, compared every few seconds (bad or frozen prices get caught), and a backup if Upstox goes quiet. Market data only: no order is ever placed.</p>
    <ol class="steps">
      <li>Open <a href="https://developers.kite.trade" target="_blank" rel="noopener">developers.kite.trade</a>, log in with your Zerodha account and create a <b>Kite Connect</b> app (₹500 / month; live prices and history are included).</li>
      <li>Set its <b>Redirect URL</b> to exactly:<div class="copy"><code>${esc(kf.kite_redirect_uri || "http://127.0.0.1:8765/kite/callback")}</code><button class="link-btn" id="copy-kredir" type="button">Copy</button></div></li>
      <li>Copy the app's <b>API key</b> and <b>API secret</b> into the boxes below and save.</li>
      <li>Click <b>Log in with Kite</b> once a day (Zerodha ends every login at 6:00 AM).</li></ol>
    <form class="form-grid" style="margin-top:14px" onsubmit="return false">
      <label class="field">Kite API key<input type="text" id="s-kkey" value="${q(s["live.kite_api_key"])}" autocomplete="off"></label>
      <label class="field">Kite API secret<input type="password" id="s-ksec" value="${q(s["live.kite_api_secret"])}" autocomplete="off"></label>
      <label class="field">When Upstox goes quiet<select id="s-kfo">
        <option value="shadow" ${fo === "shadow" ? "selected" : ""}>Only record (start here)</option>
        <option value="on" ${fo === "on" ? "selected" : ""}>Use Kite's prices until Upstox is back</option>
        <option value="off" ${fo === "off" ? "selected" : ""}>Do nothing</option></select>
        <small>Start with "Only record": after a few market days, if the cross-check shows the two agree, switch to "Use Kite".</small></label>
    </form>
    <div class="btn-row" style="margin-top:16px"><button class="btn" id="kt-save" type="button">Save</button>
      <a class="btn primary" href="/kite/login">${kf.kite_logged_in ? "Log in again" : "Log in with Kite"}</a>
      ${kf.kite_logged_in ? `<button class="btn" id="kt-logout" type="button">Log out</button>` : ""}</div>
    ${now}
    <p class="note">Your Kite keys and login stay on this Mac only. Upstox stays the main feed; without Kite everything works exactly as before.</p></div>`;
}

async function pageConnect() {
  stopPageTimer();
  const [info, s, kf] = await Promise.all([api("/api/live/info"), api("/api/settings"), api("/api/live/feeds").catch(() => ({}))]);
  const q = (v) => (v == null ? "" : esc(v));
  const perm = "Notification" in window ? Notification.permission : "unsupported";
  main.innerHTML = `<h1 class="page-title">Live setup</h1>
    <p class="lede">Connect Upstox for live data, connect Claude (your Pro plan) or another AI, and choose how you get alerts.</p>
    <div class="panel"><h2 style="margin-top:0">1. Upstox ${info.logged_in ? `<span class="pill p-up">Logged in${info.user ? " as " + esc(info.user) : ""}</span>` : info.has_keys ? `<span class="pill p-amber">Keys saved, log in needed</span>` : ""}</h2>
      <ol class="steps">
        <li>Open <a href="https://account.upstox.com/developer/apps" target="_blank" rel="noopener">account.upstox.com/developer/apps</a> and log in with your Upstox account. (No Upstox account? Open one free, it takes a day.)</li>
        <li>Click <b>New app</b>. Name it <i>Stockway</i>. Set the <b>Redirect URL</b> to exactly:<div class="copy"><code id="redir">${esc(info.redirect_uri)}</code><button class="link-btn" id="copy-redir" type="button">Copy</button></div></li>
        <li>Create the app, then copy its <b>API Key</b> and <b>API Secret</b> into the boxes below and save.</li>
        <li>Click <b>Log in with Upstox</b>. Do this once every morning: Upstox ends every login at 3:30 AM.</li>
      </ol>
      <form id="up-form" class="form-grid" style="margin-top:14px">
        <label class="field">API key<input type="text" id="s-ukey" value="${q(s["live.upstox_api_key"])}" autocomplete="off"></label>
        <label class="field">API secret<input type="password" id="s-usec" value="${q(s["live.upstox_api_secret"])}" autocomplete="off"></label>
      </form>
      <div class="btn-row" style="margin-top:16px"><button class="btn" id="up-save" type="button">Save keys</button>
        <a class="btn primary" href="/upstox/login">${info.logged_in ? "Log in again" : "Log in with Upstox"}</a>
        ${info.logged_in ? `<button class="btn" id="up-logout" type="button">Log out</button>` : ""}</div>
      <p class="note">Your keys and login stay on this Mac only. Live data is free with an Upstox account. Orders are never placed: this app only reads prices.</p></div>
    ${kitePanel(kf, s, q)}

    <div class="panel" style="margin-top:18px"><h2 style="margin-top:0">2. Scanner</h2><div class="form-grid">
      <label class="check"><input type="checkbox" id="s-auto" ${s["live.auto_start"] !== false ? "checked" : ""}><span>Start by itself at 9:00 AM<small>On market days, when you're logged in and this app is open.</small></span></label>
      <label class="field">Data source<select id="s-src"><option value="upstox" ${s["live.source"] !== "sim" ? "selected" : ""}>Upstox (real market)</option><option value="sim" ${s["live.source"] === "sim" ? "selected" : ""}>Simulator (practice)</option></select></label>
      <label class="check"><input type="checkbox" id="s-news" ${s["live.news"] !== false ? "checked" : ""}><span>Market news<small>Headlines from ET, Business Standard, Mint, Moneycontrol and RBI every 5 minutes.</small></span></label>
      <label class="check"><input type="checkbox" id="s-fil" ${s["live.filings"] !== false ? "checked" : ""}><span>Company filings<small>Results, order wins, M&amp;A, pledges, resignations from NSE, checked every minute.</small></span></label>
      <label class="check"><input type="checkbox" id="s-brief" ${s["live.briefs"] !== false ? "checked" : ""}><span>Morning and evening briefs<small>8:45 AM plan and post-market review, also sent to Telegram.</small></span></label>
      <label class="field">Simulator speed<select id="s-speed">${[1, 5, 10, 30, 60].map((v) => `<option value="${v}" ${Number(s["live.sim_speed"] || 10) === v ? "selected" : ""}>${v === 1 ? "Real time" : v + "× faster"}</option>`).join("")}</select></label>
    </div></div>

    <div class="panel" style="margin-top:18px"><h2 style="margin-top:0">3. Alerts</h2><div class="form-grid">
      <label class="field">Pop-up alerts on this Mac<span class="btn-row"><button class="btn" type="button" id="np-btn" ${perm === "granted" || perm === "unsupported" ? "disabled" : ""}>${perm === "granted" ? "Turned on" : perm === "denied" ? "Blocked in browser settings" : perm === "unsupported" ? "Not supported" : "Turn on"}</button></span><small>Shows alerts even when the app is in the background.</small></label>
      <label class="field">Which alerts pop up<select id="s-nsev">${[1, 2, 3].map((v) => `<option value="${v}" ${LS.get("notifySev", 2) === v ? "selected" : ""}>${v === 1 ? "Everything" : v === 2 ? "Important and above" : "Only act-now"}</option>`).join("")}</select></label>
      <label class="check"><input type="checkbox" id="s-sound" ${LS.get("sound", true) ? "checked" : ""}><span>Sound for act-now alerts</span></label>
      <label class="field">Which alerts go to Telegram<select id="s-tsev">${[1, 2, 3].map((v) => `<option value="${v}" ${Number(s["live.telegram_min_severity"] || 3) === v ? "selected" : ""}>${v === 1 ? "Everything" : v === 2 ? "Important and above" : "Only act-now"}</option>`).join("")}</select>
        <small>${info.telegram ? "Telegram is set up." : `Add your bot in <a href="#/data">Data &amp; settings</a> first (free).`}</small></label>
    </div></div>

    <div class="panel" style="margin-top:18px" id="ai-panel"><h2 style="margin-top:0">4. AI: Ask Stockway, "Why?", briefs <span class="muted small">optional</span></h2>
      <p class="muted" style="margin-top:0">Powers the Ask Stockway chat, the "Why?" answer on alerts, the AI chart read and the written notes. Only prices and public headlines are sent.</p>
      <div class="form-grid">
        <label class="field">AI<select id="s-aip">
          <option value="claude_pro" ${s["ai.provider"] === "claude_pro" ? "selected" : ""}>Claude: my Pro / Max plan (via Claude Code on this Mac)</option>
          <option value="gemini" ${!["claude", "claude_pro"].includes(s["ai.provider"]) ? "selected" : ""}>Google Gemini (free tier, needs a key)</option>
          <option value="claude" ${s["ai.provider"] === "claude" ? "selected" : ""}>Claude API (pay per use, needs a key)</option></select></label>
        <label class="field" id="f-aik">API key<input type="password" id="s-aik" value="${q(s["ai.api_key"])}" autocomplete="off"></label>
        <label class="check" id="f-airoute"><input type="checkbox" id="s-airoute" ${s["ai.routing"] !== false ? "checked" : ""}><span>Pick the model per job (recommended)<small>Haiku for quick notes, Sonnet for alerts and answers, Opus for the evening research (rules/ai_models.json). Off = the one model below for everything.</small></span></label>
        <label class="field" id="f-aim">Claude model<select id="s-aim">${[["sonnet", "Sonnet (recommended)"], ["opus", "Opus (deepest, uses your limit faster)"], ["haiku", "Haiku (fastest, lightest)"], ["", "Claude Code's default"]].map(([v, l]) => `<option value="${v}" ${(s["ai.pro_model"] ?? "sonnet") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="field">Explain automatically<select id="s-aisev">${[[2, "Important and act-now alerts"], [3, "Only act-now alerts"], [9, "Never (only when I click Why?)"]].map(([v, l]) => `<option value="${v}" ${Number(s["ai.explain_min_severity"] || 3) === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="field">Market pulse every<select id="s-aipulse">${[5, 10, 15, 30, 60].map((v) => `<option value="${v}" ${Number(s["ai.pulse_every_min"] || 15) === v ? "selected" : ""}>${v} minutes</option>`).join("")}</select></label>
        <label class="field">Answer language<select id="s-ailang">${[["hinglish", "Hinglish"], ["english", "English"]].map(([v, l]) => `<option value="${v}" ${(s["ai.language"] || "hinglish") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="field" id="f-aiauto">Automatic AI notes per day<select id="s-aiauto">${[0, 6, 12, 24].map((v) => `<option value="${v}" ${Number(s["ai.pro_auto_per_day"] ?? 12) === v ? "selected" : ""}>${v === 0 ? "None (only when I ask)" : v}</option>`).join("")}</select><small>Your Pro limit is shared with your Claude chats; questions you ask are not capped by this.</small></label>
      </div>
      <div id="ai-pro-box" class="ai-pro"></div>
      <div class="btn-row" style="margin-top:12px"><button class="btn" id="ai-test" type="button">Save and test AI</button><span class="small muted" id="ai-test-out"></span></div></div>

    <div class="panel" style="margin-top:18px"><h2 style="margin-top:0">5. Paper trading</h2><div class="form-grid">
      <label class="check"><input type="checkbox" id="s-pauto" ${s["live.paper.auto"] !== false ? "checked" : ""}><span>Auto paper-trade strong alerts<small>Buys the suggested option on important breakouts, surges, OI buildups and unusual option buying.</small></span></label>
      <input type="hidden" id="s-plots" value="${q(s["live.paper.lots"] ?? 1)}">
      <label class="field">Target<select id="s-ptgt">${[20, 30, 40, 50, 75, 100].map((v) => `<option value="${v}" ${Number(s["live.paper.target_pct"] || 30) === v ? "selected" : ""}>+${v}% on premium</option>`).join("")}</select></label>
      <label class="field">Capital for sizing (₹)<input type="text" id="s-pcap" value="${q(s["live.paper.capital"] ?? 500000)}" inputmode="numeric"><small>One capital for the whole app: paper trades, the risk check and the Strategy desk.</small></label>
      <label class="field">Risk per trade<select id="s-prisk">${[0.5, 1, 1.5, 2].map((v) => `<option value="${v}" ${Number(s["live.paper.risk_pct"] ?? 1) === v ? "selected" : ""}>${v}% of capital</option>`).join("")}</select></label>
      <label class="field">Stop trading for the day after losing<select id="s-pdl">${[2, 3, 4, 5].map((v) => `<option value="${v}" ${Number(s["live.paper.max_daily_loss_pct"] ?? 3) === v ? "selected" : ""}>${v}% of capital</option>`).join("")}</select></label>
      <label class="field">Max trades per day<select id="s-pmt">${[5, 8, 12, 20].map((v) => `<option ${Number(s["live.paper.max_trades_day"] ?? 12) === v ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <label class="field">Stop loss<select id="s-pstop">${[10, 15, 20, 25, 30, 40].map((v) => `<option value="${v}" ${Number(s["live.paper.stop_pct"] || 20) === v ? "selected" : ""}>−${v}% on premium</option>`).join("")}</select></label>
    </div><p class="small muted" style="margin:8px 0 0">Since 26 Nov automatic paper trades exit on the chart (stop and trail from the stock's or index's 5-minute ATR, rules/paper_exit.json). Target and Stop loss above apply to trades you place yourself, to the "Main · old exit (%)" account and to lot sizing.</p></div>
    <div class="btn-row" style="margin-top:18px"><button class="btn primary" id="all-save" type="button">Save all</button></div>`;
  const collect = () => ({
    "live.upstox_api_key": $("#s-ukey").value.trim(), "live.upstox_api_secret": $("#s-usec").value.trim(),
    "live.kite_api_key": $("#s-kkey").value.trim(), "live.kite_api_secret": $("#s-ksec").value.trim(), "live.feeds_failover": $("#s-kfo").value,
    "live.auto_start": $("#s-auto").checked, "live.source": $("#s-src").value, "live.news": $("#s-news").checked,
    "live.sim_speed": Number($("#s-speed").value), "live.telegram_min_severity": Number($("#s-tsev").value),
    "ai.provider": $("#s-aip").value, "ai.api_key": $("#s-aik").value.trim(), "ai.explain_min_severity": Number($("#s-aisev").value),
    "ai.pro_model": $("#s-aim").value, "ai.pro_auto_per_day": Number($("#s-aiauto").value), "ai.language": $("#s-ailang").value,
    "ai.routing": $("#s-airoute") ? $("#s-airoute").checked : true,
    "ai.pulse_every_min": Number($("#s-aipulse").value), "live.paper.auto": $("#s-pauto").checked, "live.paper.lots": Number($("#s-plots").value),
    "live.paper.target_pct": Number($("#s-ptgt").value), "live.paper.stop_pct": Number($("#s-pstop").value),
    "live.paper.capital": (parseAmount($("#s-pcap").value).value) || (() => { throw new Error(parseAmount($("#s-pcap").value).error); })(), "live.paper.risk_pct": Number($("#s-prisk").value),
    "live.paper.max_daily_loss_pct": Number($("#s-pdl").value), "live.paper.max_trades_day": Number($("#s-pmt").value),
    "live.filings": $("#s-fil").checked, "live.briefs": $("#s-brief").checked,
  });
  const save = async () => {
    LS.set("notifySev", Number($("#s-nsev").value)); LS.set("sound", $("#s-sound").checked);
    try { await post("/api/settings", collect()); toast("Saved"); return true; } catch (e) { toast(e.message); return false; }
  };
  $("#all-save").onclick = save;
  $("#up-save").onclick = async () => { if (await save()) pageConnect(); };
  $("#kt-save").onclick = async () => { if (await save()) pageConnect(); };
  { const b = $("#copy-kredir"); if (b) b.onclick = async () => { try { await navigator.clipboard.writeText(kf.kite_redirect_uri); toast("Copied"); } catch (_) { toast(kf.kite_redirect_uri); } }; }
  if ($("#kt-logout")) $("#kt-logout").onclick = async () => { await post("/api/kite/logout", {}); toast("Logged out of Kite"); pageConnect(); };
  $("#copy-redir").onclick = async () => { try { await navigator.clipboard.writeText(info.redirect_uri); toast("Copied"); } catch (_) { toast(info.redirect_uri); } };
  if ($("#up-logout")) $("#up-logout").onclick = async () => { await post("/api/live/logout", {}); toast("Logged out"); pageConnect(); };
  $("#np-btn").onclick = async () => { const r = await Notification.requestPermission(); toast(r === "granted" ? "Pop-up alerts on" : "Not allowed"); pageConnect(); };
  ["#s-nsev", "#s-sound"].forEach((id) => $(id).addEventListener("change", () => { LS.set("notifySev", Number($("#s-nsev").value)); LS.set("sound", $("#s-sound").checked); }));
  const aiShow = async () => {
    const pro = $("#s-aip").value === "claude_pro";
    $("#f-aik").style.display = pro ? "none" : ""; $("#f-aim").style.display = pro ? "" : "none"; $("#f-aiauto").style.display = pro ? "" : "none";
    const box = $("#ai-pro-box");
    if (!pro) { box.innerHTML = ""; return; }
    let st = {}; try { st = await api("/api/ai/status"); } catch (_) {}
    box.innerHTML = st.claude_cli
      ? `<p class="small" style="margin:12px 0 0"><span class="pill p-up">Claude Code found</span> <span class="muted">${esc(st.claude_cli)}</span> · uses the Claude account Claude Code is logged in with. Runs with every tool switched off: it can't read your files, run commands or browse; it only answers.</p>`
      : `<div class="ai-steps"><p class="small" style="margin:12px 0 6px"><span class="pill p-amber">Claude Code not found on this Mac</span> One-time setup (5 minutes):</p>
         <ol class="steps small"><li>Open <b>Terminal</b> and paste: <code>curl -fsSL https://claude.ai/install.sh | bash</code></li>
         <li>Type <code>claude</code>, press Enter, and log in with your Claude Pro account (the same one you chat with).</li>
         <li>Close Terminal, restart Stockway, come back here and click <b>Save and test AI</b>.</li></ol></div>`;
  };
  $("#s-aip").onchange = aiShow; aiShow();
  $("#ai-test").onclick = async (e) => {
    const out = $("#ai-test-out"); e.target.disabled = true; out.textContent = "Saving and asking…";
    if (!(await save())) { e.target.disabled = false; out.textContent = ""; return; }
    try { const r = await post("/api/ai/test", {}); out.innerHTML = `<span class="up">✓ ${esc(r.by)} answered: “${esc(r.text)}”</span>`; aiStatus(true); }
    catch (err) { out.innerHTML = `<span class="down">${esc(err.message)}</span>`; }
    e.target.disabled = false;
  };
}


/* ---------------- page: Market context */
/* 2.64 news radar: the fast AI's read of each headline vs the keyword tone, graded 30 minutes later (shadow) */
async function drawNewsRadar() {
  const el = $("#ctx-radar"); if (!el) return;
  let r; try { r = await api("/api/live/newsradar"); } catch (_) { return; }
  if (state.page !== "context") return;
  const pct = (s) => s && s.right_pct != null ? `<b>${s.right_pct}%</b> <small class="muted">of ${s.decided}</small>` : `<span class="muted">–</span>`;
  const dir = (d) => d > 0 ? `<span class="up">▲</span>` : d < 0 ? `<span class="down">▼</span>` : `<span class="muted">●</span>`;
  const rows = (r.latest || []).map((c) => `<li>${dir(c.ai_dir)} <b>${esc(c.sym)}</b> · impact ${c.impact} · ${esc(c.title)}<br><span class="muted">AI: ${esc(c.why || "")}${c.tone ? ` · keywords ${c.tone > 0 ? "▲" : "▼"}` : ""}${c.move != null ? ` · 30 min later ${c.move >= 0 ? "+" : ""}${c.move}%` : " · grading in 30 min"}</span></li>`).join("");
  el.innerHTML = `<h3 style="margin-top:0">News radar <span class="pill p-amber">on trial</span> <span class="muted small">the fast AI reads every headline: impact, direction, stocks; graded on the price 30 minutes later</span></h3>
    <div class="kpis kpi6"><div class="kpi"><b>${(r.calls || 0).toLocaleString("en-IN")}</b><span>Headlines read with a call</span></div>
      <div class="kpi">${pct(r.ai)}<span>AI direction right</span></div><div class="kpi">${pct(r.keywords)}<span>Keyword tone right (today's way)</span></div>
      <div class="kpi">${pct(r.ai_big)}<span>AI right on high-impact news</span></div><div class="kpi"><b>${r.extra_syms ?? 0}</b><span>Stocks the AI found that name matching missed</span></div>
      <div class="kpi"><b>${r.graded || 0}</b><span>Graded so far</span></div></div>
    ${rows ? `<ul class="small mv-list">${rows}</ul>` : `<p class="small muted">${esc(r.note || "No headline read yet: it starts with the next headlines while the scanner runs.")}</p>`}
    <p class="note">News alerts still use the keyword tone. The AI takes over only if it is clearly right more often, on your say-so.</p>`;
}

/* 3.06 corporate actions of the F&O stocks (live/corpact.py): splits, bonus, dividends... with their ex-dates */
function corpBox(v) {
  if (!v) return "";
  const K = v.kinds || {};
  const what = (r) => r.kind === "split" || r.kind === "bonus" ? "Option strikes and lot size adjusted; chart jump is not a real move"
    : r.kind === "dividend" ? `Opens about ${r.amount ? "₹" + r.amount : "the dividend"} lower (calls lose, puts gain)` : r.kind === "rights" || r.kind === "demerger" ? "Price can jump on the ex-date" : "";
  const row = (r, up) => `<tr><td class="nw">${esc(dayLabel(r.ex_date))}${up && r.days != null ? `<br><small class="muted">${r.days === 0 ? "today" : r.days === 1 ? "tomorrow" : `in ${r.days} days`}</small>` : ""}</td>
    <td><a href="#/sym?s=${encodeURIComponent(r.sym)}"><b>${esc(r.sym)}</b></a></td>
    <td><span class="pill ${r.kind === "split" || r.kind === "bonus" ? "p-amber" : ""}">${esc(K[r.kind] || r.kind)}</span> ${r.ratio ? esc(r.ratio) : r.amount ? "₹" + esc(String(r.amount)) : ""}<div class="small muted">${esc((r.purpose || "").slice(0, 70))}</div></td>
    <td class="small">${esc(what(r))}</td></tr>`;
  const up = (v.upcoming || []).slice(0, 40), rec = (v.recent || []).slice(0, 15);
  const src = v.source === "nse_mcp" ? "NSE's MCP server (past ex-dates only: NSE's website did not answer)" : v.source === "nse" ? "NSE" : "";
  return `<h2>Corporate actions <span class="muted small">F&amp;O stocks, ex-dates${src ? ` · from ${esc(src)}` : ""}${v.updated ? ` · ${new Date(v.updated * 1000).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}` : ""}</span></h2>
    <p class="small muted" style="margin-top:-6px">On a split or bonus ex-date NSE adjusts the stock's options, and the chart shows a jump that is not a real move. On an ex-dividend date the stock opens lower by about the dividend. Alerts on these stocks show it as event risk; the Day calendar marks trades made that day. Information only: nothing is blocked.</p>
    ${v.error && !up.length && !rec.length ? `<p class="small down">${esc(v.error)}</p>` : ""}
    <div class="table-wrap"><table class="mini"><thead><tr><th>Ex-date</th><th>Stock</th><th>Action</th><th>What it means</th></tr></thead>
      <tbody>${up.map((r) => row(r, true)).join("") || `<tr><td colspan="4" class="muted small">No ex-date in the next 30 days${v.n ? "" : " (the list loads a minute after the scanner starts)"}.</td></tr>`}</tbody></table></div>
    ${rec.length ? `<details style="margin-top:6px"><summary class="small">Last 10 days (${rec.length})</summary><div class="table-wrap"><table class="mini"><tbody>${rec.map((r) => row(r, false)).join("")}</tbody></table></div></details>` : ""}`;
}

async function pageContext(auto = false) {
  stopPageTimer();
  let c;
  try { c = await api("/api/live/context"); } catch (e) { if (!auto) throw e; L.pageTimer = setTimeout(() => state.page === "context" && pageContext(true), 30000); return; }
  if (state.page !== "context") return;
  const P = (c.participants || {}).rows || [];
  const nm = (v) => (v == null ? "–" : `${v > 0 ? "+" : ""}${fk(Math.round(v))}`);
  const cls = (v) => (v > 0 ? "up" : v < 0 ? "down" : "");
  const glob = (c.global || []).map((g) => `<tr><td>${esc(g.name)}</td><td class="r">${fx(g.last)}</td><td class="r">${fpc(g.chg_pct)}</td><td class="muted small">${esc(g.asof)}</td></tr>`).join("");
  const fd = c.fii_dii || {};
  const fil = (c.filings || []).map((f) => `<li><span class="muted small">${esc((f.time || "").slice(-8, -3))}</span> <a href="#/sym?s=${encodeURIComponent(f.sym)}"><b>${esc(f.sym)}</b></a> ${f.label ? `<span class="pill ${f.tone > 0 ? "p-up" : f.tone < 0 ? "p-down" : "p-sig"}">${esc(f.label)}</span>` : ""} ${esc(f.desc)} ${f.link ? `<a href="${esc(f.link)}" target="_blank" rel="noopener">PDF</a>` : ""}<br><small class="muted">${esc(f.text)}</small></li>`).join("");
  const deals = (c.deals_fo.length ? c.deals_fo : c.deals_all).slice(0, 25).map((d) => `<tr><td><b>${esc(d.sym)}</b> <small class="muted">${esc(d.type)}</small></td><td>${esc(d.client)}</td><td class="${d.side === "BUY" ? "up" : "down"}">${esc(d.side)}</td><td class="r">${fx(d.price)}</td><td class="r"><b>₹${fx(d.value_cr)} cr</b></td></tr>`).join("");
  const errs = Object.entries(c.errors || {});
  main.innerHTML = `<div class="toolbar"><div><h1 class="page-title">Market context</h1><p class="lede" style="margin-bottom:0">Who is positioned where, what money moved, and what companies just announced. From NSE and global markets.</p></div>
      <div style="text-align:right"><button class="btn" id="ctx-refresh">Refresh now</button><p class="small muted" style="margin:6px 0 0"><span class="dot-live"></span> Auto-refresh every 30s · ${new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false })}</p></div></div>
    ${errs.length ? `<div class="banner">Some sources didn't answer: ${errs.map(([k, v]) => `${esc(k)} (${esc(v)})`).join("; ")}. They retry every 30 minutes.</div>` : ""}
    <div class="panel tight" id="ctx-radar" style="margin-top:14px"></div>
    <h2>Positioning in index derivatives <span class="muted small">${c.participants ? "NSE, " + esc(dayLabel(c.participants.date)) : ""}</span></h2>
    <div class="table-wrap"><table><thead><tr><th>Who</th><th class="r">Index futures long %</th><th class="r">Futures net</th><th class="r">Change</th><th class="r">Calls net</th><th class="r">Change</th><th class="r">Puts net</th><th class="r">Change</th><th class="r">Stock futures net</th></tr></thead>
      <tbody>${P.map((r) => `<tr><td><b>${esc(r.who)}</b></td><td class="r"><b class="${r.fut_long_pct >= 50 ? "up" : "down"}">${r.fut_long_pct}%</b></td><td class="r ${cls(r.fut_net)}">${nm(r.fut_net)}</td><td class="r ${cls(r.fut_net_chg)}">${nm(r.fut_net_chg)}</td><td class="r ${cls(r.call_net)}">${nm(r.call_net)}</td><td class="r ${cls(r.call_net_chg)}">${nm(r.call_net_chg)}</td><td class="r ${cls(r.put_net)}">${nm(r.put_net)}</td><td class="r ${cls(r.put_net_chg)}">${nm(r.put_net_chg)}</td><td class="r ${cls(r.stock_fut_net)}">${nm(r.stock_fut_net)}</td></tr>`).join("") || `<tr><td colspan="9" class="muted">Not loaded yet.</td></tr>`}</tbody></table></div>
    <p class="note">Contracts, end of day. FIIs are the "smart money" to watch: a low long % means they are betting on a fall. Calls/puts net = bought minus sold, so negative calls means they are selling calls (capping the upside).</p>
    <div class="split" style="margin-top:28px">
      <div><h2 style="margin-top:0">Cash market flows</h2>
        <div class="kpis two">${["FII", "DII"].map((k) => fd[k] ? `<div class="kpi"><b class="${fd[k].net >= 0 ? "up" : "down"}">${fd[k].net >= 0 ? "+" : ""}₹${fk(Math.round(fd[k].net))} cr</b><span>${k === "FII" ? "Foreign investors" : "Domestic funds"} net, ${esc(fd[k].date)}</span></div>` : "").join("") || `<div class="kpi"><span>Not loaded yet</span></div>`}</div>
        <h2>F&amp;O ban <span class="muted small">${c.mwpl_date ? esc(c.mwpl_date) : ""}</span></h2>
        <div class="panel tight">${c.ban.length ? `<p style="margin:0 0 8px"><b class="down">In ban:</b> ${c.ban.map((x) => `<a href="#/sym?s=${encodeURIComponent(x)}">${esc(x)}</a>`).join(", ")}</p>` : `<p style="margin:0 0 8px">No stock in the ban today.</p>`}
          <p class="muted small" style="margin:0 0 6px">Close to the 95% limit (open interest ÷ market-wide limit). Near the ban, only position cuts are allowed, which often causes sharp moves:</p>
          <div class="chips">${c.near_ban.map((x) => `<a class="chip static" href="#/sym?s=${encodeURIComponent(x.sym)}">${esc(x.sym)} ${x.pct}%</a>`).join("") || `<span class="muted small">None above 75%.</span>`}</div></div>
      </div>
      <div><h2 style="margin-top:0">Global markets</h2><div class="table-wrap"><table><thead><tr><th>Market</th><th class="r">Last</th><th class="r">Change</th><th>As of</th></tr></thead><tbody>${glob || `<tr><td colspan="4" class="muted">Loading…</td></tr>`}</tbody></table></div></div>
    </div>
    ${corpBox(c.corp)}
    <h2>Big deals today <span class="muted small">bulk and block deals${c.deals_fo.length ? " in F&amp;O stocks" : ""}</span></h2>
    <div class="table-wrap"><table><thead><tr><th>Stock</th><th>Buyer / seller</th><th>Side</th><th class="r">Price</th><th class="r">Value</th></tr></thead><tbody>${deals || `<tr><td colspan="5" class="muted">None yet. NSE publishes these after market hours.</td></tr>`}</tbody></table></div>
    <h2>Company filings, live <span class="muted small">F&amp;O stocks, from NSE</span></h2>
    <ul class="alerts filings">${fil || `<li class="muted" style="padding:16px">Filings appear here as companies announce them (checked every minute, 7:30 AM to 8 PM).</li>`}</ul>`;
  $("#ctx-refresh").onclick = async (e) => { e.target.disabled = true; e.target.textContent = "Refreshing…"; try { await post("/api/live/context/refresh", {}); } catch (err) { toast(err.message); } pageContext(); };
  drawNewsRadar();
  L.pageTimer = setTimeout(() => state.page === "context" && pageContext(true), 30000);
}

/* ---------------- page: Scorecard */
function scoreBuckets(sc) {
  // 3.64: "worked" (+20% before −20%) counts who came first, not money, so a type is trusted only when the money agrees:
  // the money grade (+20 / −20 / the 60-minute change) and, when it has one, the bench money (1 lot, after costs).
  const nm = (r) => `${esc(KIND[r.kind] || r.kind)} <span class="muted">${r.is_index ? "indices" : "stocks"}</span>`;
  const mny = (r) => r.money != null ? ` · money <b class="${r.money >= 0 ? "up" : "down"}">${r.money >= 0 ? "+" : ""}${r.money}%</b>` : "";
  const chip = (r) => `<li>${nm(r)} <b>${r.hit_rate}%</b> <span class="muted small">of ${r.decided ?? r.n} decided · failed ${r.failed_pct ?? "–"}% of all</span>${mny(r)}${r.honest ? ` <span class="muted small">· bench ${rupees(r.honest.avg)}</span>` : ""}</li>`;
  const rows = (sc.rows || []).filter((r) => r.hit_rate != null);
  const dc = (r) => r.decided ?? r.n;
  const payo = (r) => (r.money == null || r.money > 0) && (!r.honest || r.honest.n < 5 || r.honest.avg > 0);
  const trust = rows.filter((r) => dc(r) >= 30 && r.hit_rate >= 60 && payo(r));
  const prom = rows.filter((r) => dc(r) >= 10 && r.hit_rate >= 60 && payo(r) && !trust.includes(r));
  const fast = rows.filter((r) => dc(r) >= 10 && r.hit_rate >= 60 && !payo(r));
  const mute = rows.filter((r) => dc(r) >= 20 && r.hit_rate < 45);
  const early = rows.filter((r) => dc(r) < 10).length;
  const box = (cls, title, why, list) => `<div class="sb ${cls}"><h4>${title}</h4><p class="small muted">${why}</p>${list.length ? `<ul class="plain small">${list.map(chip).join("")}</ul>` : `<p class="small muted">None yet.</p>`}</div>`;
  return `<div class="panel" style="margin-top:14px"><h3>In plain words</h3>
    <div class="sbuckets">${box("ok", "Trust these", "Worked 60%+ over 30+ decided alerts, and the money agrees (money grade and bench money above 0).", trust)}
      ${box("mid", "Promising, keep watching", "60%+ but under 30 decided: could still be luck.", prom)}
      ${fast.length ? box("mid", "Wins often, loses money", "Worked 60%+ but the money grade or the bench money is below 0: fast options that hit both sides.", fast) : ""}
      ${box("bad", "Ignore these", "Under 45% over 20+ decided alerts. Already demoted: out of Focus, no Telegram, no auto paper trade.", mute)}</div>
    <p class="small muted" style="margin:8px 0 0">${early ? `${early} alert type${early > 1 ? "s have" : " has"} fewer than 10 decided alerts: too early to judge. ` : ""}"Decided" = the option went +20% or −20% within an hour (the rest stayed flat). Money grade = +20 when +20% came first, −20 when −20% came first, else the option's change at 60 minutes. Real-market results count; simulator results don't.</p></div>`;
}

/* 2.50 (#11): is the score / conviction model / Focus credible, and which facts make a trade better? */
async function credBox(src) {
  const el = $("#cred-box"); if (!el) return;
  let r; try { r = await api(`/api/live/credibility${src ? `?source=${src}` : ""}`); } catch (e) { el.innerHTML = `<p class="small muted">${esc(e.message)}</p>`; return; }
  const A = r.alerts || {}, P = r.params || {};
  const show = ["Signal score", "Model chance (conviction model)", "Focus alert", "Strength (1 watch, 2 important, 3 act now)", "Risk check", "Time of day"];
  const nice = { True: "yes", False: "no" };
  const grp = show.map((g) => { const rows = (A.groups || []).filter((x) => x.group === g); if (!rows.length) return "";
    return `<tr><td colspan="4" class="small"><b>${esc(g)}</b></td></tr>` + rows.map((x) => `<tr><td class="small">${esc(nice[x.value] || x.value)}</td><td class="r small">${x.decided}</td>
      <td class="r small"><b class="${x.worked_pct >= 70 ? "up" : x.worked_pct < 55 ? "down" : ""}">${x.worked_pct != null ? x.worked_pct + "%" : "–"}</b>${x.enough ? "" : ` <small class="muted">few</small>`}${x.failed_pct != null ? `<br><small class="muted nw">failed ${x.failed_pct}% of all</small>` : ""}</td><td class="r small">${fpc(x.o60, 1)}${x.money != null ? `<br><small class="nw ${x.money >= 0 ? "up" : "down"}">money ${x.money >= 0 ? "+" : ""}${x.money}%</small>` : ""}</td></tr>`).join(""); }).join("");
  const vcls = (v) => v.startsWith("helps") || v.startsWith("leans helpful") ? "up" : v.startsWith("hurts") || v.startsWith("leans harmful") ? "down" : "muted";
  const facts = (P.rows || []).slice(0, 24).map((x) => `<tr${x.candle ? ` class="hl"` : ""}><td class="small">${esc(x.name)}${x.candle ? ` <span class="pill">candle</span>` : ""}</td>
      <td class="r small">${esc(x.a_label)}<br>${x.a.n.toLocaleString("en-IN")} · ${rupees(x.a.avg_net)}</td><td class="r small">${esc(x.b_label)}<br>${x.b.n.toLocaleString("en-IN")} · ${rupees(x.b.avg_net)}</td>
      <td class="r small"><b class="${x.gap >= 0 ? "up" : "down"}">${rupees(x.gap)}</b></td><td class="small ${vcls(x.verdict)}">${esc(x.verdict)}</td></tr>`).join("");
  el.innerHTML = `<h3 style="margin-top:0">Credibility check <span class="muted small">${A.n ? `${A.decided.toLocaleString("en-IN")} decided alerts, ${esc(dayLabel(A.first))} → ${esc(dayLabel(A.last))}` : ""}</span></h3>
    <ul class="small">${(A.verdicts || []).map((v) => `<li><b>${esc(v.what)}:</b> ${esc(v.verdict)}</li>`).join("")}
      ${P.candles ? `<li><b>Candles as chart reading:</b> ${esc(P.candles)}</li>` : ""}</ul>
    <details><summary class="small">Alerts by what the app said about them</summary>
      <div class="table-wrap"><table class="mini"><thead><tr><th></th><th class="r">Decided</th><th class="r">Worked</th><th class="r">Option 60 min</th></tr></thead><tbody>${grp}</tbody></table></div></details>
    <details><summary class="small">Which facts make a trade better <span class="muted">(test bench, Buy ATM 1 lot after charges: ${(P.n || 0).toLocaleString("en-IN")} trades over ${P.days || 0} days, average ${rupees((P.base || {}).avg_net)})</span></summary>
      <div class="table-wrap"><table class="mini"><thead><tr><th>Fact at the signal</th><th class="r">With / high</th><th class="r">Against / low</th><th class="r">Gap a trade</th><th>Verdict</th></tr></thead><tbody>${facts || `<tr><td colspan="5" class="muted">No test-bench trades yet.</td></tr>`}</tbody></table></div>
      <p class="small muted">"Helps" needs a clear gap that points the same way in the older and the newer half of the days, and 10+ days of data. Before that it can only "lean". Information only: nothing changes by itself.</p></details>`;
}

async function pageScorecard() {
  stopPageTimer();
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  const sc = await api(`/api/live/scorecard${params.get("src") ? `?source=${params.get("src")}` : ""}`);
  const m = sc.model || {};
  const rows = sc.rows.map((r) => `<tr><td><b>${esc(KIND[r.kind] || r.kind)}</b> <span class="muted small">${r.is_index ? "indices" : "stocks"}</span></td><td class="r">${r.n}</td>
    <td class="r"><b class="${r.hit_rate >= 60 ? "up" : r.hit_rate < 45 ? "down" : ""}">${r.hit_rate ?? "–"}%</b> <small class="muted">${r.decided ?? ""} decided</small><div class="meter thin"><i class="${r.hit_rate >= 50 ? "on" : ""}" style="width:${r.hit_rate || 0}%"></i></div>${r.worked_pct != null ? `<small class="muted nw">of all: ${r.worked_pct}% / ${r.failed_pct}% failed</small>` : ""}</td>
    <td class="r">${r.money != null ? `<b class="${r.money >= 0 ? "up" : "down"}">${r.money >= 0 ? "+" : ""}${r.money}%</b><br><small class="muted">× ${r.money_n}</small>` : "–"}</td>
    <td class="r">${r.recent_rate != null ? r.recent_rate + "%" : "–"} <small class="muted">last ${r.recent_n}</small></td>
    <td class="r">${fpc(r.avg_o15, 1)}</td><td class="r">${fpc(r.avg_o60, 1)}</td><td class="r">${fpc(r.avg_r15, 2)}</td>
    <td class="r" title="${esc(sc.yardstick || "")}">${r.honest ? `<b class="${r.honest.avg >= 0 ? "up" : "down"}">${rupees(r.honest.avg)}</b> <small class="muted">× ${r.honest.n}, ${r.honest.win_pct}% won</small>${r.honest.verdict ? `<br><small class="${r.honest.verdict === "pass" ? "up" : "muted"}">strict: ${esc(r.honest.verdict)}</small>` : ""}` : `<span class="muted small">–</span>`}</td>
    <td>${(r.decided ?? 0) >= 20 && r.hit_rate < 45 || (r.n >= 40 && (r.avg_o60 ?? 0) < -2) ? `<span class="pill p-down">Demoted</span>` : (r.decided ?? 0) < 10 ? `<span class="muted small">too few yet</span>` : r.hit_rate >= 60 ? `<span class="pill p-up">Reliable</span>` : ""}${r.money_rule ? `<br><small class="${r.money_rule === "keep" ? "muted" : "amber"} nw">money rule: ${esc(r.money_rule)}</small>` : ""}</td></tr>`).join("");
  const recent = sc.recent.slice(0, 80).map((o) => `<tr><td class="nw">${esc(o.day === todayIso() ? "today" : dayShort(o.day))} ${hm(o.ts)}</td><td>${arrow(o.direction)} ${esc(o.title || o.sym)}</td>
    <td>${o.result ? `<span class="pill ${o.result === "hit" ? "p-up" : o.result === "miss" ? "p-down" : ""}">${o.result === "hit" ? "Worked" : o.result === "miss" ? "Failed" : "Flat"}</span>` : `<span class="muted small">tracking…</span>`}</td>
    <td class="r">${fpc(o.r5, 2)}</td><td class="r">${fpc(o.r15, 2)}</td><td class="r">${fpc(o.r60, 2)}</td><td class="r">${o.o0 ? fpc(o.omax, 0) + " / " + fpc(o.omin, 0) : "–"}</td></tr>`).join("");
  main.innerHTML = `<h1 class="page-title">Signal scorecard</h1>
    <p class="lede">Every alert is followed for 60 minutes and graded. This is how you know which signals deserve real money. ${sc.source === "sim" ? "<b>Showing simulator results (random market, not evidence).</b>" : sc.source === "replay" ? "<b>Showing replay results (a recorded day played again, not new evidence).</b>" : ""}
      <a href="#/scorecard?src=${sc.source === "sim" ? "upstox" : "sim"}">Show ${sc.source === "sim" ? "real market" : "simulator"} results</a></p>
    ${scoreBuckets(sc)}
    <div class="panel tight" id="cred-box" style="margin-top:14px"><p class="small muted">Credibility check: loading…</p></div>
    ${aiReviewBox("scorecard", "Claude's read on your alerts")}
    <div class="kpis"><div class="kpi"><b>${sc.graded}</b><span>Alerts graded of the latest 200${sc.recent_span && sc.recent_span.first ? `, ${esc(sc.recent_span.first === sc.recent_span.last ? dayLabel(sc.recent_span.first) : `${dayShort(sc.recent_span.first)} – ${dayShort(sc.recent_span.last)}`)}` : ""}</span></div>
      <div class="kpi"><b>${sc.overall != null ? sc.overall + "%" : "–"}</b><span>Worked overall</span></div>
      <div class="kpi"><b class="${m.trained ? "up" : ""}">${m.auc != null ? m.auc : "–"}</b><span>Conviction model: holdout AUC (0.5 = coin toss, trusted at 0.60+ with 5+ days)</span></div>
      <div class="kpi"><b>${sc.recordings_mb} MB</b><span>Market data recorded on this Mac</span></div></div>
    <div class="panel tight" style="margin-top:14px"><h3>Conviction model <span class="pill ${m.trained ? "p-up" : ""}">${m.trained ? "trusted: it now picks Focus" : "learning"}</span></h3>
      <p class="small">Learns which alerts are worth an option buy from every graded alert: the stock (move, VWAP, futures buildup, order flow, unusual options, IV), the option itself (price per lot, spread), and everything around it (Nifty, breadth, its sector, global markets, VIX, fresh news). Trained on earlier days, judged on the latest days it never saw.</p>
      <p class="small">${m.n ? `${(m.n || 0).toLocaleString("en-IN")} graded alerts over ${m.days || 0} day${m.days === 1 ? "" : "s"}. ` : ""}${m.hold_n ? `Holdout ${m.hold_n.toLocaleString("en-IN")} alerts: top 10% by conviction worked ${m.top10_hit}% vs ${m.base_rate}% for all (option ${m.top10_o60 >= 0 ? "+" : ""}${m.top10_o60}% vs ${m.all_o60 >= 0 ? "+" : ""}${m.all_o60}% after an hour). ` : ""}<b>${esc(m.why || (m.need ? `needs ${m.need} graded alerts` : ""))}</b></p>
      ${(m.drivers || []).length ? `<p class="small muted">What matters most so far: ${m.drivers.map((d) => esc(d.feature)).join(", ")}.</p>` : ""}
      ${m.money_board ? `<p class="small">Judged by money on the same ${m.money_board.hold_n.toLocaleString("en-IN")} unseen alerts (top 20% each picks, average money grade): champion <b>${m.money_board.champion.money >= 0 ? "+" : ""}${m.money_board.champion.money}%</b> (worked ${m.money_board.champion.worked}%) · money model <b>${m.money_board.money_model.money >= 0 ? "+" : ""}${m.money_board.money_model.money}%</b> (worked ${m.money_board.money_model.worked}%) · all alerts ${m.money_board.all_money >= 0 ? "+" : ""}${m.money_board.all_money}%. The money model learns money, not "+20% first"; recorded on each alert as a shadow, the champion still decides.</p>` : ""}
      ${(m.models || []).length ? `<p class="small">Models compared on the same unseen days: ${m.models.map((x) => `${esc(x.name)} <b>${x.auc}</b>${x.chosen ? " ✓ in use" : ""}${x.champion ? " (champion)" : ""}`).join(" · ")}. A challenger replaces the champion only if it is 0.02 AUC better.</p>` : ""}</div>
    ${exitBoardLive(sc.exits)}
    <div id="grade-box"></div>
    <div id="trials-box"></div>
    <div id="focus-shadow-box"></div>
    <p class="note">${esc(sc.rule)} Alert types under 45% of decided cases (20+) are demoted automatically: out of Focus, no Telegram, no auto paper trade. ${esc(sc.money_rule || "")} The money rule (an average money grade below 0 over 20+ alerts) is shown next to it, recorded only: the hit rule still decides. ${esc(sc.yardstick || "")}</p>
    <h2>By alert type${sc.span && sc.span.first ? ` <span class="muted small">${esc(daySpan(null, sc.span.days))}, ${esc(dayLabel(sc.span.first))} – ${esc(dayLabel(sc.span.last))}</span>` : ""}</h2>
    <div class="table-wrap"><table><thead><tr><th>Alert</th><th class="r">Graded</th><th class="r">Worked</th><th class="r" title="+20 when +20% came first, −20 when −20% came first, else the option's change at 60 minutes">Money grade</th><th class="r">Recently</th><th class="r">Option 15 min</th><th class="r">Option 60 min</th><th class="r" title="Price move in the alert's favour">Price 15 min</th><th class="r">Money ₹ a trade<br><small class="muted">bench, 1 lot, after costs</small></th><th></th></tr></thead>
      <tbody>${rows || `<tr><td colspan="9" class="muted">Nothing graded yet. Run the scanner for a session.</td></tr>`}</tbody></table></div>
    <p class="note">"Worked" is the old grade (option +20% before −20% within an hour, flat hours not counted). <b>Honest ₹ a trade</b> is what a 1-lot paper trade made after the bid-ask spread and every charge, with the paper account's own exits: the number that decides money. Demotion, Focus and the conviction model still use the old grade until you switch.</p>
    <h2>Latest graded alerts</h2>
    <div class="table-wrap"><table><thead><tr><th>When</th><th>Alert</th><th>Result</th><th class="r" title="Price move in the alert's favour">In favour 5m</th><th class="r">15m</th><th class="r">60m</th><th class="r">Option best / worst</th></tr></thead><tbody>${recent || `<tr><td colspan="7" class="muted">None yet.</td></tr>`}</tbody></table></div>`;
  bindAIReview(main);
  gradeLoad(sc.source, 0);
  api(`/api/live/trials${sc.source ? `?source=${sc.source}` : ""}`).then((t) => { const el = $("#trials-box"); if (el) el.innerHTML = trialsBox(t); }).catch(() => {});
  credBox(sc.source);
  api(`/api/live/focus_shadow?days=10${sc.source ? `&source=${sc.source}` : ""}`).then((f) => { const el = $("#focus-shadow-box"); if (el) el.innerHTML = focusShadowBox(f); }).catch(() => {});
}

/* 3.05 honest grade (live/grade.py, on trial): median rupees a trade, win %, capped average, main exit vs trailing */
const GRADE_V = { edge: ["p-up", "Edge"], "no edge": ["p-down", "No edge"], unclear: ["", "Unclear"], "too few": ["", "Too few"] };
function gradeBox(g) {
  if (!g) return "";
  if (!(g.rows || []).length) return `<div class="panel tight" style="margin-top:14px"><h3>Honest grade <span class="pill">on trial</span></h3><p class="small muted">${g.computing ? "Working it out from the test bench (first time after a start: up to a minute)…" : esc(g.error || "No bench trades yet.")}</p></div>`;
  const s = g.summary || {}, st = g.styles || {};
  const one = (x) => x && x.n ? `<b class="${x.median > 0 ? "up" : x.median < 0 ? "down" : ""}">${rupees(x.median)}</b><br><small class="muted">${x.win_pct}% won</small>` : `<span class="muted small">from 25 Nov</span>`;
  const row = (r) => { const b = r.buy || {}, o = r.o60;
    const v = GRADE_V[r.verdict] || ["", r.verdict];
    return `<tr><td><b>${esc(KIND[r.kind] || r.kind)}</b> <span class="muted small">${r.is_index ? "indices" : "stocks"}</span></td>
      <td class="r">${(b.n || 0).toLocaleString("en-IN")}</td><td class="r">${b.n ? b.win_pct + "%" : "–"}</td>
      <td class="r nw">${b.n ? `<b class="${b.median > 0 ? "up" : b.median < 0 ? "down" : ""}">${rupees(b.median)}</b>` : "–"}</td>
      <td class="r nw">${b.n ? rupees(b.avg) : "–"}</td><td class="r">${b.capped_pct != null ? fpc(b.capped_pct, 1) : "–"}</td>
      <td class="r nw">${one(r.buy_trail)}</td>
      <td class="r small nw">${o ? `${fpc(o.median, 1)} / ${fpc(o.avg, 1)}` : "–"}</td>
      <td>${v[0] ? `<span class="pill ${v[0]}">${v[1]}</span>` : `<span class="muted small">${v[1]}</span>`}</td></tr>`; };
  const rows = g.rows || [], top = rows.slice(0, 20), rest = rows.slice(20);
  const head = `<thead><tr><th>Alert</th><th class="r">Trades</th><th class="r">Won</th><th class="r" title="What the middle trade made: half did better, half worse">Median ₹</th><th class="r" title="The plain average: a few big winners or one bad price can pull it far from what a trade usually does">Average ₹</th><th class="r" title="Average % of the premium, each trade counted at most ±${esc(String((g.rules || {}).cap_pct || 100))}%">Capped avg</th><th class="r">${esc(st.buy_trail || "Trailing")}</th><th class="r" title="The option's move an hour after the alert: median / average">1 h option</th><th>Verdict</th></tr></thead>`;
  return `<div class="panel tight" style="margin-top:14px"><h3>Honest grade <span class="pill">on trial</span>${g.computing ? ` <small class="muted">updating…</small>` : ""}</h3>
    <p class="small">Last ${(g.days || []).length} market days (${esc(dayLabel(g.from))} to ${esc(dayLabel(g.to))}), every alert paper-traded 1 lot on the test bench: ask in, bid out, every charge. <b>${s.edge || 0} of ${s.types || 0}</b> alert types have an edge (the median trade made money and ${esc(String(((g.rules || {}).edge || {}).min_win_pct ?? 50))}%+ won): <b>${s.edge_index || 0}</b> on indices, <b>${s.edge_stock || 0}</b> on stocks. "${esc(st.buy || "Main exit")}" is the main account's exit; "${esc(st.buy_trail || "Trailing")}" trails the premium (from 25 Nov). Recorded only: Focus, Pro, the paper accounts and Telegram do not use it yet.</p>
    <div class="table-wrap"><table class="mini">${head}<tbody>${top.map(row).join("")}</tbody></table></div>
    ${rest.length ? `<details style="margin-top:6px"><summary class="small">The other ${rest.length} alert types</summary><div class="table-wrap"><table class="mini">${head}<tbody>${rest.map(row).join("")}</tbody></table></div></details>` : ""}</div>`;
}
async function gradeLoad(src, tries) {
  let g; try { g = await api(`/api/live/grades${src ? `?source=${src}` : ""}`); } catch (_) { return; }
  const el = $("#grade-box"); if (!el || state.page !== "scorecard") return;
  el.innerHTML = gradeBox(g);
  if (g.computing && tries < 30) setTimeout(() => gradeLoad(src, tries + 1), 4000);
}

/* 2.37 shadow Focus: the current Focus vs the challenger versions on the same alerts (live/focuslab.py) */
function focusShadowBox(f) {
  if (!f || !(f.selectors || []).length || !(f.days || []).length) return "";
  const B = (b) => b && b.n ? `<b class="${b.avg >= 0 ? "up" : "down"}">${rupees(b.avg)}</b> <small class="muted">× ${b.n}, ${b.win_pct}% won</small><br><small class="muted">total ${rupees(b.net)}</small>` : `<span class="muted small">collecting</span>`;
  const mix = (s) => (s.top || []).slice(0, 2).map((t) => `${esc(t.label)} ${t.pct}%`).join(" · ");
  const rows = f.selectors.map((s) => `<tr${s.main ? ` class="best"` : ""}><td><b>${esc(s.label)}</b> ${s.champion ? `<span class="pill">in use</span>` : s.baseline ? "" : `<span class="pill">shadow</span>`}
      ${!s.champion && !s.baseline && s.replayed_days ? `<br><small class="muted">${s.live_days} live, ${s.replayed_days} replayed</small>` : ""}</td>
    <td class="r">${s.n.toLocaleString("en-IN")}<br><small class="muted">${s.per_day}/day${s.both != null ? `, ${s.both} in Focus too` : ""}</small></td>
    <td class="small">${s.top_pct != null ? `<b class="${s.top_pct > 40 ? "down" : ""}">${s.top_pct}%</b> top type · ${s.types} types<br><span class="muted">${mix(s)}</span>` : `<span class="muted">–</span>`}</td>
    <td class="r">${B(s.bench)}</td>
    <td class="r">${s.worked_pct != null ? s.worked_pct + "%" : "–"}<br><small class="muted">${fpc(s.o60, 1)} 1 h</small></td></tr>`).join("");
  const ver = (f.verdicts || []).filter((v) => v.verdict !== "new").slice(0, 10)
    .map((v) => `<span class="pill ${v.verdict === "good" ? "p-up" : v.verdict === "bad" ? "p-down" : ""}">${esc(v.label)}${v.is_index ? " (indices)" : ""} ${rupees(v.avg)} × ${v.n}</span>`).join(" ");
  const nNew = (f.verdicts || []).filter((v) => v.verdict === "new").length;
  const ids = f.selectors.map((s) => s.id);
  const short = { focus: "Focus", all: "All" };
  const dayRows = (f.per_day || []).slice().reverse().map((d) => `<tr><td>${esc(dayLabel(d.day))}${d.from ? ` <small class="muted">from ${hm(d.from)}</small>` : ""}</td>
    ${ids.map((k) => { const x = d.sel[k] || {}; return `<td class="r">${x.n ?? 0}${x.top_pct != null ? ` <small class="muted">${x.top_pct}% ${esc(((x.top || [])[0] || {}).label || "")}</small>` : ""}${x.bn ? `<br><small class="${x.net >= 0 ? "up" : "down"}">${rupees(x.net)}</small>` : ""}</td>`; }).join("")}</tr>`).join("");
  return `<div class="panel tight" style="margin-top:14px"><h3>Focus: current vs challengers <span class="pill">shadow</span></h3>
    <p class="small">Is Focus leaning on one or two alert types? Each challenger judges the same alerts at the same moment; only the current Focus reaches you, Telegram and the paper account. ${esc(daySpan(f.days.map((d) => (d && d.day) || d)))}, ${(f.bench_trades || 0).toLocaleString("en-IN")} honest bench trades on these alerts. <a href="#/alerts?view=shadow">See the shadow Focus alerts →</a></p>
    <div class="table-wrap"><table class="mini"><thead><tr><th>Way of choosing</th><th class="r">Picks</th><th>Mix</th><th class="r">Honest ₹/trade<br><small class="muted">bench</small></th><th class="r">Old grade</th></tr></thead><tbody>${rows}</tbody></table></div>
    <ul class="plain small muted" style="margin:6px 0 0">${f.selectors.filter((s) => s.rule).map((s) => `<li><b>${esc(s.label)}:</b> ${esc(s.rule)}.</li>`).join("")}</ul>
    <p class="small" style="margin:8px 0 0"><b>Honest record the challengers use today</b> <span class="muted">(earlier days, ${esc(f.style)} style)</span>: ${ver || `<span class="muted">no alert type has enough bench trades yet, so they use the current Focus bar</span>`}${nNew ? ` <span class="muted">· ${nNew} type${nNew === 1 ? "" : "s"} still collecting</span>` : ""}</p>
    ${dayRows ? `<details><summary class="small muted">By day</summary><div class="table-wrap"><table class="mini"><thead><tr><th>Day</th>${f.selectors.map((s) => `<th class="r">${esc(short[s.id] || s.id)}</th>`).join("")}</tr></thead><tbody>${dayRows}</tbody></table></div></details>` : ""}
    ${(f.errors || []).length ? `<p class="small down">Skipped: ${f.errors.map(esc).join("; ")}</p>` : ""}
    <p class="note">${esc(f.note)}</p></div>`;
}

/* Bullets on trial (live/trials.py): recorded and graded only */
function trialsBox(t) {
  if (!t || !(t.on_trial || []).length) return "";
  const res = (x) => x.result === "hit" ? `<span class="pill p-up">Target</span>` : x.result === "miss" ? `<span class="pill p-down">Stop</span>`
    : x.result === "time" ? `<span class="pill">${fpc(x.r_exit, 2)}R at ${t.hold_min} min</span>` : x.result === "ungraded" ? `<span class="muted small">no stop</span>` : `<span class="muted small">following…</span>`;
  const rows = (t.kinds || []).map((k) => `<tr><td><b>${esc(k.label.replace(/^Candle: /, ""))}</b></td><td class="r">${k.n} <small class="muted">${k.days} day${k.days === 1 ? "" : "s"}</small></td>
    <td class="r">${k.hits} / ${k.misses} / ${k.timed}</td><td class="r"><b class="${k.hit_rate >= 40 ? "up" : k.hit_rate != null && k.hit_rate < 30 ? "down" : ""}">${k.hit_rate != null ? k.hit_rate + "%" : "–"}</b></td>
    <td class="r"><b class="${(k.avg_r ?? 0) > 0 ? "up" : (k.avg_r ?? 0) < 0 ? "down" : ""}">${k.avg_r != null ? (k.avg_r >= 0 ? "+" : "") + k.avg_r + "R" : "–"}</b></td></tr>`).join("");
  const last = (t.recent || []).slice(0, 15).map((x) => `<tr><td class="nw">${esc(x.day === todayIso() ? "today" : dayShort(x.day))} ${hm(x.ts)}</td><td>${arrow(x.direction)} ${esc(x.title || x.sym)}</td><td>${res(x)}</td></tr>`).join("");
  return `<div class="panel tight" style="margin-top:14px"><h3>On trial <span class="pill">shadow</span></h3>
    <p class="small">New ideas being tested live before you ever see them: ${t.on_trial.map((k) => esc(k.label.replace(/^Candle: /, ""))).join(", ")}. ${esc(t.note)}</p>
    <div class="table-wrap"><table class="mini"><thead><tr><th>Idea</th><th class="r">Fired</th><th class="r">Target / stop / time</th><th class="r">Target first</th><th class="r">Average</th></tr></thead>
      <tbody>${rows || `<tr><td colspan="5" class="muted">Nothing recorded yet. They start with the next scanner session.</td></tr>`}</tbody></table></div>
    ${last ? `<details><summary class="small muted">Latest trials</summary><div class="table-wrap"><table class="mini"><tbody>${last}</tbody></table></div></details>` : ""}</div>`;
}

/* ---------------- page: Briefs */
async function pageBriefs() {
  stopPageTimer();
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  const b = await api(`/api/live/briefs${params.get("day") ? `?day=${params.get("day")}` : ""}`);
  const card = (x, title, kind) => `<div class="panel brief"><div class="toolbar" style="margin:0 0 8px"><h2 style="margin:0">${title}</h2>
      <button class="btn" data-mk="${kind}">${x ? "Make again" : "Make now"}</button></div>
    ${x ? `${x.ai ? `<div class="ai-text big">${fmtAI(x.ai)}</div><details><summary class="small muted">Facts used</summary><ul>${x.lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul></details>` : `<ul class="brief-lines">${x.lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>`}
      <p class="muted small">Made ${new Date(x.ts).toLocaleString("en-IN", { hour12: false })}${x.source === "sim" ? " · simulator day" : x.source === "replay" ? " · replay" : ""}</p>` :
      `<p class="muted">${kind === "pre" ? "Made automatically at 8:45 AM on market days (and sent to Telegram)." : "Made automatically when the market closes."}</p>`}</div>`;
  main.innerHTML = `<div class="toolbar"><div><h1 class="page-title">Briefs</h1><p class="lede" style="margin-bottom:0">Your morning plan and evening review, written from the data. Connect Claude (your Pro plan) or another AI in Live setup for a written analysis.</p></div>
      ${b.days.length ? `<label class="field inline">Day <select id="br-day">${b.days.map((d) => `<option ${d === b.day ? "selected" : ""}>${d}</option>`).join("")}</select></label>` : ""}</div>
    <div id="day-report"></div>
    <div class="split" style="margin-top:18px">${card(b.pre, "🌅 Pre-market brief", "pre")}${card(b.post, "🌇 Post-market review", "post")}</div>`;
  const drawRep = (rebuild) => api(`/api/live/report?day=${encodeURIComponent(b.day || "")}${rebuild ? "&rebuild=true" : ""}`)
    .then((r) => { const el = $("#day-report"); if (!el) return; el.innerHTML = dayReportCard(r);
      const rb = $("#rep-rebuild"); if (rb) rb.onclick = () => { rb.disabled = true; rb.textContent = "Building…"; drawRep(true); }; })
    .catch(() => {});
  if (b.day) drawRep(false);
  if ($("#br-day")) $("#br-day").onchange = (e) => { location.hash = `#/briefs?day=${e.target.value}`; };
  main.querySelectorAll("[data-mk]").forEach((btn) => btn.onclick = async () => {
    btn.disabled = true; btn.textContent = "Writing…";
    try { await post(`/api/live/briefs/${btn.dataset.mk}`, {}); pageBriefs(); } catch (e) { toast(e.message); btn.disabled = false; btn.textContent = "Make now"; }
  });
}


/* End-of-day report (live/dayreport.py) */
function dayReportCard(r) {
  if (!r || !r.paper) return "";
  const p = r.paper, a = r.alerts;
  const rs = (v) => v == null ? "–" : `<span class="nw ${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : "−"}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}</span>`;
  const g = p.by_gate || {};
  const kb = (v) => `<b class="${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : "−"}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}</b>`;
  const gate = [["pass", "Risk check PASS"], ["override", "Overrides"], ["blocked", "Taken although BLOCKED"]].filter(([k]) => g[k])
    .map(([k, l]) => `<div class="kpi">${kb(g[k].net)}<span>${l} · ${g[k].n} trade${g[k].n > 1 ? "s" : ""}</span></div>`).join("");
  const tr = (t) => `<tr><td>${esc(t.time)}</td><td>${esc(t.label)}<div class="muted small">${esc(KIND[t.kind] || t.kind)} · ${esc(t.exit)}${t.gate !== "pass" ? ` · <span class="down">${t.gate === "override" ? "override" : "against risk check"}</span>` : ""}</div></td><td class="r">${rs(t.net)}</td></tr>`;
  const kinds = (list) => list.map((k) => `<li>${esc(KIND[k.kind] || k.kind)} <b>${k.win_pct}%</b> <span class="muted small">of ${k.hits + k.misses} decided · option ${fpc(k.avg_o60, 1)} after 1h</span></li>`).join("") || `<li class="muted">Not enough decided alerts yet.</li>`;
  const fg = a.focus_graded || {}, gg = a.graded || {};
  return `<div class="panel" style="margin-top:18px"><div class="toolbar" style="margin:0 0 8px"><h2 style="margin:0">📋 Day report <span class="muted small">${esc(dayLabel(r.day))}${r.source === "sim" ? " · simulator" : r.source === "replay" ? " · replay" : ""}</span></h2>
      <button class="btn" id="rep-rebuild">Rebuild</button></div>
    <div class="kpis kpi6">
      <div class="kpi">${kb(p.net)}<span>Paper net after ₹${Math.round(p.costs || 0).toLocaleString("en-IN")} charges</span></div>
      <div class="kpi"><b>${p.wins} / ${p.losses}</b><span>Won / lost of ${p.n} trades</span></div>
      ${gate}
      <div class="kpi"><b>${a.focus} <small class="muted">/ ${a.total.toLocaleString("en-IN")}</small></b><span>Alerts in Focus / all (${a.symbols} symbols)</span></div>
      <div class="kpi"><b>${fg.win_pct ?? "–"}% <small class="muted">vs ${gg.win_pct ?? "–"}%</small></b><span>Focus vs all alerts worked (decided)</span></div></div>
    ${(r.lessons || []).length ? `<h3>Lessons for tomorrow</h3><ul class="brief-lines">${r.lessons.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>` : ""}
    <div class="split" style="margin-top:10px">
      <div><h3>Best and worst paper trades</h3><div class="table-wrap"><table class="mini"><tbody>${(p.best || []).map(tr).join("")}${(p.worst || []).map(tr).join("")}</tbody></table></div>
        <p class="small muted">Exits: ${(p.by_exit || []).map((x) => `${esc(x.key)} ${x.n} (${rs(x.net)})`).join(" · ")}</p></div>
      <div><h3>Alert types today</h3><p class="small muted">Worked = option +20% before −20% within an hour.</p>
        <h4 class="small">Best</h4><ul class="plain small">${kinds(a.best_kinds || [])}</ul>
        <h4 class="small">Worst</h4><ul class="plain small">${kinds(a.worst_kinds || [])}</ul></div></div>
    <p class="note">From the app's own records. Paper only. One day is not evidence: the Scorecard decides over weeks.</p></div>`;
}

/* ---------------- page: Strategy desk */
const SNAME = { iron_fly: "Iron fly", iron_condor: "Iron condor", expiry_condor: "Expiry-day condor", orb_spread: "Breakout debit spread", trend_spread: "Trend debit spread" };
// 3.51: what "Check key" says (the app's code from the typed TOTP key vs the Authenticator's)
function keyCheckText(r) {
  return `This key makes ${r.code.slice(0, 3)} ${r.code.slice(3)} right now (it changes in ${r.next_in} s; Mac clock ${r.mac_time}). ` +
    `Your Authenticator's Dhan code must be the same. Same: the key is right, so wait for the next code and press Turn on automatic login. ` +
    `Different: this is not the key in your Authenticator; copy it again from Dhan's latest Set-up TOTP (and scan that QR), then check again.`;
}

async function pageDesk() {
  stopPageTimer();
  const [st, settings] = await Promise.all([api("/api/lab/status"), api("/api/settings")]);
  let res = null;
  if (st.results) { try { res = await api("/api/lab/results"); } catch (_) {} }
  const q = (v) => (v == null ? "" : esc(v));
  const dataRows = Object.entries(st.data).map(([k, v]) => `<tr><td>${k === "BANKNIFTY" ? "Bank Nifty" : "Nifty"}</td><td class="r">${v.months}</td><td>${esc(dayLabel(v.first))} → ${esc(dayLabel(v.last))}</td><td class="r">${v.mb} MB</td></tr>`).join("");
  const S = res && res.summary;
  main.innerHTML = `<h1 class="page-title">Strategy desk</h1>
    <p class="lede">Test strategies on real option prices; only what passes on data it never saw gets paper-traded. Since 11 Dec 2026 new tests read only the live recorded days (results from the old history are kept as learnings). Follow the steps below in order. Everything here is paper: no real orders, ever.</p>
    ${st.synthetic ? `<div class="banner">⚠️ You are looking at a <b>demo on synthetic (fake) data</b>. It shows how the desk works, not whether it makes money. Download real history below (Upstox Plus).</div>` : ""}
    <div id="desk-guide"><div class="panel"><p class="muted">Loading your research status…</p></div></div>
    ${aiReviewBox("desk", "Claude research review of the desk")}
    <div id="desk-scenario"></div>
    <div id="desk-live"></div>
    <div id="desk-edge"></div>
    <div id="desk-eod"></div>
    <div id="desk-expiry"></div>
    ${S ? deskResults(res) : `<div class="empty" style="max-width:none"><h2>No backtest yet</h2><p>Log in to Upstox (Plus plan), download history, then run the backtest. Or see a quick demo on synthetic data first.</p>
      <div class="btn-row"><button class="btn" id="lab-demo">See a demo (synthetic data)</button></div></div>`}
    <h2 id="desk-data">Data and settings</h2>
    <div class="split">
      <div class="panel"><h3>1. Historical option data</h3>
        <p><b>Upstox Plus</b> ${st.upstox ? `<span class="pill p-up">logged in</span>` : `<span class="pill p-down">not logged in</span>`}: 1-minute prices and OI of expired Nifty and Bank Nifty options (the recorded days only).</p>
        <ol class="steps"><li>Upstox Plus plan active on your account.</li>
          <li>Log in on <a href="#/connect">Live setup</a> (after upgrading, log out and log in once so the new plan is picked up).</li>
          <li><b>Check access</b>, then <b>Download history</b>. It resumes where it stopped; leave the app open.</li></ol>
        <div class="form-grid" style="margin-top:12px">
          <div class="field" id="l-window" style="display:grid;gap:6px;font-size:14px"><span style="font-weight:600">History to download</span><span>The recorded days only: from <b>${esc(st.window_from ? shortDate(st.window_from) : "the first recorded day")}</b></span><small>Nothing older is downloaded or tested (3.58).</small></div>
        </div>
        <div class="btn-row" style="margin-top:14px"><button class="btn" id="l-uptest" ${st.upstox ? "" : "disabled"}>Check access</button>
          <button class="btn primary" id="l-dl" ${st.upstox ? "" : "disabled"}>Download history</button></div>
        <details style="margin-top:12px" ${st.dhan ? "" : "open"}><summary><b>Dhan keys</b> <span class="muted small">for the 200-level order book, news, movers and the index volume ${st.dhan ? "· saved" : ""}</span></summary>
        <div class="form-grid" style="margin-top:10px">
          <label class="field">Dhan client ID<input type="text" id="l-cid" value="${q(settings["lab.dhan_client_id"])}" autocomplete="off"></label>
          <label class="field">Access token<input type="password" id="l-tok" value="${q(settings["lab.dhan_token"])}" autocomplete="off"><small>Either paste a token from web.dhan.co → Profile → DhanHQ Trading APIs → Access Token (24 h), or use <b>Log in with Dhan</b> below. Only market data is read: no orders, no holdings.</small></label>
          <label class="field">API key <span class="muted">(optional, for Log in with Dhan)</span><input type="text" id="l-akey" value="${q(settings["lab.dhan_api_key"])}" autocomplete="off"><small>web.dhan.co → DhanHQ Trading APIs → switch to <b>API Key</b> → name <code>Stockway</code>, Redirect URL <code>http://127.0.0.1:8765/dhan/callback</code> → Generate. Valid 12 months.</small></label>
          <label class="field">API secret<input type="password" id="l-asec" value="${q(settings["lab.dhan_api_secret"])}" autocomplete="off"><small>Shown once by Dhan with the API key. Stays on your Mac.</small></label>
        </div>
        ${st.dhan_token && st.dhan_token.expires ? `<p class="small" style="margin:10px 0 0;${st.dhan_token.error ? "color:var(--down)" : ""}">Token valid till <b>${st.dhan_token.expires}</b> (${st.dhan_token.hours_left} h left). It renews by itself about 3 hours before it expires, while the app is open${st.dhan_token.renewed ? ` · last renewed ${st.dhan_token.renewed}` : ""}.${st.dhan_token.error ? ` ${q(st.dhan_token.error)}` : ""}</p>` : ""}
        <div style="margin-top:12px;padding:10px 12px;border:1px solid var(--rule);border-radius:8px">
          <b>Automatic login (TOTP)</b> ${st.dhan_token && st.dhan_token.auto && st.dhan_token.auto.on
            ? `<span class="pill p-up">on</span> <span class="small muted">PIN and TOTP key kept in ${esc(st.dhan_token.auto.where || "the macOS Keychain")}${st.dhan_token.auto.last_login ? " · last automatic login " + esc(st.dhan_token.auto.last_login) : ""}</span>${st.dhan_token.auto.blocked ? `<div class="small down">Stopped ${esc(st.dhan_token.auto.blocked)}: ${esc(st.dhan_token.auto.last_error || "Dhan refused the PIN / key")}. Enter them again below.</div>` : ""}`
            : `<span class="small muted">off</span>`}
          <p class="small muted" style="margin:6px 0">The app makes a new Dhan token by itself whenever the old one is gone (Mac was off, token expired). One-time setup on web.dhan.co → Profile → DhanHQ Trading APIs → <b>Set-up TOTP</b> → Add TOTP: scan the QR in Google Authenticator <i>and</i> copy the text key under it; confirm with the first 6-digit code on Dhan. Then enter your Dhan PIN and that key here. They are checked with Dhan, then kept in the macOS Keychain (not in settings, logs or git). A wrong PIN stops it at once, so your Dhan account is never locked by retries.</p>
          <div class="form-grid"><label class="field">Dhan login PIN<input type="password" id="l-pin" inputmode="numeric" autocomplete="off"></label>
            <label class="field">TOTP key (text under the QR)<input type="password" id="l-totp" autocomplete="off"></label></div>
          <div class="btn-row" style="margin-top:8px"><button class="btn primary" id="l-auto-on">Turn on automatic login</button><button class="btn" id="l-tcheck">Check key</button>${st.dhan_token && st.dhan_token.auto && st.dhan_token.auto.on ? `<button class="btn" id="l-auto-off">Turn off</button>` : ""}</div>
          <p id="l-dmsg" class="small" style="margin:6px 0 0"></p>
        </div>
        <div class="btn-row" style="margin-top:10px"><button class="btn" id="l-save">Save</button><button class="btn" id="l-test">Test Dhan</button>
          <button class="btn" id="l-dlogin">Log in with Dhan</button><button class="btn" id="l-renew">Renew now</button></div></details>
        <div class="table-wrap" style="margin-top:14px"><table><thead><tr><th>Index</th><th class="r">Months</th><th>Range</th><th class="r">Size</th></tr></thead><tbody>${dataRows}</tbody></table></div>
        <div class="btn-row" style="margin-top:12px"><button class="btn primary" id="l-bt" ${Object.values(st.data).some((v) => v.months) ? "" : "disabled"}>Run backtest</button>
          ${!st.synthetic && !Object.values(st.data).some((v) => v.months) ? `<button class="btn" id="lab-demo2">Demo on synthetic data</button>` : ""}</div>
        <p class="note">Re-run the backtest once a month (download first): the plan picks strategies on the latest 6 months.</p></div>
      <div class="panel"><h3>2. Money and risk</h3><div class="form-grid">
        <label class="field">Capital (₹)<input type="text" id="l-cap" value="${q(settings["lab.capital"] ?? 500000)}" inputmode="numeric"><small>Same capital as paper trading and the risk check.</small></label>
        <label class="field">Risk per trade<select id="l-risk">${[0.5, 1, 1.5, 2].map((v) => `<option value="${v}" ${Number(settings["lab.risk_pct"] ?? 1.5) === v ? "selected" : ""}>${v}% of capital</option>`).join("")}</select><small>Loss if the stops hit, plus a 50% buffer.</small></label>
        <label class="field">Daily loss limit<select id="l-stop">${[1, 1.5, 2, 3].map((v) => `<option value="${v}" ${Number(settings["lab.daily_stop_pct"] ?? 2) === v ? "selected" : ""}>${v}% of capital</option>`).join("")}</select><small>Everything closes for the day at this loss.</small></label>
        <label class="check"><input type="checkbox" id="l-auto" ${settings["lab.auto_trade"] !== false ? "checked" : ""}><span>Paper-trade the plan automatically<small>On live or simulator prices, every market day.</small></span></label>
      </div><div class="btn-row" style="margin-top:14px"><button class="btn" id="l-save2">Save</button></div>
      <p class="note">Changing capital or risk: run the backtest again to re-size.</p></div>
    </div>`;
  const save = async () => {
    try {
      await post("/api/settings", { "lab.dhan_client_id": $("#l-cid").value.trim(), "lab.dhan_token": $("#l-tok").value.trim(),
        "lab.dhan_api_key": $("#l-akey").value.trim(), "lab.dhan_api_secret": $("#l-asec").value.trim(),
        "lab.capital": (parseAmount($("#l-cap").value).value) || (() => { throw new Error(parseAmount($("#l-cap").value).error); })(),
        "lab.risk_pct": Number($("#l-risk").value), "lab.daily_stop_pct": Number($("#l-stop").value), "lab.auto_trade": $("#l-auto").checked });
      toast("Saved"); return true;
    } catch (e) { toast(e.message); return false; }
  };
  const job = async (path, body = {}) => { try { await post(path, body); state.jobSince = 0; $("#job-log").textContent = ""; watchJob(); } catch (e) { toast(e.message); } };
  // 3.50: the Dhan message stays on the page, a failed check keeps what you typed, and Save with a PIN / TOTP key
  // typed turns on automatic login (Save used to redraw the page and drop them)
  const dmsg = (t, bad) => { const el = $("#l-dmsg"); if (el) { el.textContent = t || ""; el.className = "small" + (bad ? " down" : ""); } };
  const dhanAuto = async (btn) => {
    const pin = $("#l-pin").value.trim(), secret = $("#l-totp").value.trim();
    if (!pin || !secret) { dmsg("Enter both your Dhan PIN and the TOTP key, then press Turn on automatic login.", true); return; }
    btn.disabled = true; btn.textContent = "Checking with Dhan…"; dmsg("Checking the PIN and TOTP key with Dhan…");
    try { const r = await post("/api/lab/dhan/auto", { pin, secret }); $("#l-pin").value = ""; $("#l-totp").value = "";
      toast(`Automatic login on: new token valid till ${(r.token && r.token.expires) || "tomorrow"}`); pageDesk(); }
    catch (err) { dmsg(err.message, true); btn.disabled = false; btn.textContent = "Turn on automatic login"; } };
  $("#l-tcheck").onclick = async () => { try { dmsg(keyCheckText(await post("/api/lab/dhan/totp-check", { secret: $("#l-totp").value.trim() }))); } catch (err) { dmsg(err.message, true); } };
  const pinTyped = () => !!((($("#l-pin") || {}).value || "").trim() || (($("#l-totp") || {}).value || "").trim());
  $("#l-save").onclick = async () => { if (!(await save())) return; if (pinTyped()) { await dhanAuto($("#l-auto-on")); return; } pageDesk(); };
  $("#l-save2").onclick = save;
  $("#l-auto-on").onclick = async (e) => { if (!(await save())) return; await dhanAuto(e.target); };
  if ($("#l-auto-off")) $("#l-auto-off").onclick = async () => { await fetch("/api/lab/dhan/auto", { method: "DELETE" }); toast("Automatic login off: PIN and key removed"); pageDesk(); };
  $("#l-dlogin").onclick = async () => { if (!(await save())) return; window.open("/dhan/login", "_blank"); };
  $("#l-renew").onclick = async () => { if (!(await save())) return; try { const r = await post("/api/lab/dhan/renew", {}); toast(`Token renewed: valid till ${r.token.expires}`); pageDesk(); } catch (e) { toast(e.message); } };
  $("#l-test").onclick = async () => { if (!(await save())) return; try { const r = await post("/api/lab/dhan/test", {}); toast(`Dhan connected (${r.profile.dhanClientId || "ok"}${r.profile.dataPlan ? ", data plan: " + r.profile.dataPlan : ""}${r.token && r.token.expires ? ", token valid till " + r.token.expires + ", auto-renews" : ""})`); pageDesk(); } catch (e) { toast(e.message); } };
  $("#l-dl").onclick = async () => { if (await save()) job("/api/lab/download", { source: "upstox" }); };
  $("#l-uptest").onclick = async () => {
    try { const r = await post("/api/lab/upstox/test", {}); const e = r.expiries;
      toast(`Upstox Plus OK: Nifty ${e.NIFTY.n} expiries (from ${e.NIFTY.first}), Bank Nifty ${e.BANKNIFTY.n} (from ${e.BANKNIFTY.first})`);
    } catch (err) { toast(err.message); } };
  $("#l-bt").onclick = async () => { if (await save()) job("/api/lab/backtest"); };
  ["#lab-demo", "#lab-demo2"].forEach((id) => { if ($(id)) $(id).onclick = () => job("/api/lab/demo"); });
  if (res) drawDeskCharts(res);
  bindAIReview(main);
  Promise.all([api("/api/lab/eod/status").catch(() => ({})), api("/api/lab/eod").catch(() => null), api("/api/lab/expiry").catch(() => null)])
    .then(([es, er, ex]) => { const el = $("#desk-guide"); if (!el) return; el.innerHTML = deskGuide(st, res, es, er, ex);
      el.querySelectorAll("[data-gjob]").forEach((b) => b.onclick = () => job(b.dataset.gjob));
      el.querySelectorAll("[data-gscroll]").forEach((b) => b.onclick = () => document.getElementById(b.dataset.gscroll)?.scrollIntoView({ behavior: "smooth" })); });
  api("/api/lab/edge").then((e) => { const el = $("#desk-edge"); if (el) el.innerHTML = edgeCard(e); }).catch(() => {});
  const drawScen = (x) => { const el = $("#desk-scenario"); if (!el) return; el.innerHTML = likeTodayCard(x);
    const b = $("#scen-run"); if (b) b.onclick = async () => { b.disabled = true; b.textContent = "Checking…";
      try { drawScen(await post("/api/lab/scenario/run", {})); toast("Checked against the latest close"); } catch (e) { toast(e.message); b.disabled = false; b.textContent = "Check again"; } }; };
  api("/api/lab/scenario").then(drawScen).catch(() => {});
  api("/api/lab/expiry").then((x) => { const el = $("#desk-expiry"); if (el) el.innerHTML = expiryCard(x); }).catch(() => {});
  Promise.all([api("/api/lab/eod/status"), api("/api/lab/eod").catch(() => null)]).then(([st2, r]) => {
    const el = $("#desk-eod"); if (!el) return;
    el.innerHTML = eodCard(st2, r);
    $("#eod-dl").onclick = () => job("/api/lab/eod/download");
    if ($("#eod-run")) $("#eod-run").onclick = () => job("/api/lab/eod/run");
  }).catch(() => {});
  const tick = async () => {
    if (state.page !== "desk") return;
    try { const d = await api("/api/lab/desk"); if (state.page !== "desk") return; drawDeskLive(d); } catch (_) {}
    if (state.page !== "desk") return;
    L.pageTimer = setTimeout(tick, 3000);
  };
  tick();
}

function legsText(legs) {
  return legs.map((l) => `${l.q > 0 ? "Buy" : "Sell"} ${fk(l.strike)} ${l.side} @ ${fx(l.entry)}${l.exit != null ? ` → ${fx(l.exit)}` : ""}`).join(" · ");
}

function drawDeskLive(d) {
  const el = $("#desk-live"); if (!el) return;
  const s = d.stats || {};
  const plan = d.plan.map((p) => `<div class="plan-item"><div><b>${esc(SNAME[p.family] || p.family)}</b> <span class="pill p-idx">${esc(p.sym)}</span>
      <span class="pill ${p.selling ? "p-sig" : "p-amber"}">${p.selling ? "Sell premium" : "Directional"}</span>
      <p class="small muted" style="margin:4px 0 0">${esc(p.describe || "")}</p>
      <p class="small" style="margin:2px 0 0">Last 6 months: ${p.train && p.train.n ? `${p.train.n} trades, ${Math.round(p.train.win)}% winners, avg ₹${fk(Math.round(p.train.mean))} per lot, profit factor ${p.train.pf.toFixed(2)}` : "–"}</p></div>
      <div class="pi-status">${esc(p.status)}</div></div>`).join("");
  const open = d.today.map((t) => `<tr><td><b>${esc(SNAME[t.family] || t.family)}</b> ${esc(t.sym)}<br><small class="muted">${t.entry_ts ? `in ${hm(t.entry_ts)}${t.exit_ts ? ` · out ${hm(t.exit_ts)}` : ""} · ` : ""}${t.lots} lot${t.lots > 1 ? "s" : ""}${t.lot ? ` × ${t.lot} = ${(t.lots * t.lot).toLocaleString("en-IN")} qty` : ""} · max loss ₹${fk(Math.round(t.max_loss))} · margin ~₹${fk(Math.round(t.margin))}</small></td>
    <td class="small">${esc(legsText(t.legs))}</td><td>${t.status === "open" ? `<span class="pill p-sig">Open</span>` : esc(t.reason || "")}</td>
    <td class="r"><b class="${((t.status === "open" ? t.mtm : t.net) || 0) >= 0 ? "up" : "down"}">${rupees(t.status === "open" ? t.mtm : t.net)}</b></td></tr>`).join("");
  el.innerHTML = `<div class="kpis"><div class="kpi"><b class="${d.today_pnl >= 0 ? "up" : "down"}">${rupees(d.today_pnl)}</b><span>Today (${esc(srcName(d.source))})</span></div>
      <div class="kpi"><b>${s.avg_day != null ? rupees(s.avg_day) : "–"}</b><span>Average day, ${s.days || 0} paper days</span></div>
      <div class="kpi"><b>${s.green_pct != null ? Math.round(s.green_pct) + "%" : "–"}</b><span>Green days</span></div>
      <div class="kpi"><b>${rupees(s.total || 0)}</b><span>Total paper P&amp;L</span></div></div>
    ${d.halted ? `<div class="banner" style="margin-top:12px">⛔ ${esc(d.halted)}</div>` : `<p class="note">Daily loss limit: ₹${fk(Math.round((d.config.capital || 0) * (d.config.daily_stop_pct || 2) / 100))}. Capital ₹${fk(Math.round(d.config.capital || 0))}.${d.config.enabled === false ? " <b>Auto paper trading is off.</b>" : ""}</p>`}
    <h2>Today's plan ${d.plan_info.generated ? `<span class="muted small">from the backtest of ${new Date(d.plan_info.generated).toLocaleDateString("en-IN")}</span>` : ""}</h2>
    <div class="plan-list">${plan || `<p class="muted" style="padding:14px">No strategy qualifies yet. Run the backtest; only strategies that made money reliably in the last 6 months are traded.</p>`}</div>
    ${(d.inactive || []).length ? `<p class="note">Not traded now (didn't pass the bar in the last 6 months): ${d.inactive.map((p) => `${esc(SNAME[p.family] || p.family)} ${esc(p.sym)}`).join(", ")}.</p>` : ""}
    ${d.today.length ? `<h2>Positions today</h2><div class="table-wrap"><table><thead><tr><th>Strategy</th><th>Legs</th><th>Status</th><th class="r">P&amp;L</th></tr></thead><tbody>${open}</tbody></table></div>` : ""}
    ${d.days.length ? `<h2>Paper P&amp;L by day</h2><div class="chart" id="desk-days" style="height:200px"></div>` : ""}`;
  if (d.days.length && window.Plotly) {
    Plotly.react($("#desk-days"), [{ type: "bar", x: d.days.map((x) => x.day), y: d.days.map((x) => x.pnl), marker: { color: d.days.map((x) => (x.pnl >= 0 ? C.up : C.down)) } }],
      plotLayout({ margin: { l: 60, r: 10, t: 8, b: 30 }, yaxis: { gridcolor: C.grid, tickprefix: "₹" } }), plotCfg);
  }
}

function deskGuide(st, res, es, er, ex) {
  const rs = (v) => v == null ? "–" : `${v >= 0 ? "+" : "−"}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}`;
  const months = Object.entries(st.data || {}).map(([k, v]) => `${k === "BANKNIFTY" ? "Bank Nifty" : "Nifty"} ${v.months || 0} months`).join(", ");
  const haveMin = Object.values(st.data || {}).some((v) => v.months);
  const day = (t) => t ? new Date(t).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "";
  const step = (state, title, detail, btn) => `<li class="gstep ${state}"><span class="gmark" aria-hidden="true">${state === "done" ? "✓" : state === "part" ? "◐" : "○"}</span>
    <div><b>${title}</b><br><span class="small muted">${detail}</span></div><div>${btn || ""}</div></li>`;
  const steps = [
    step(es.days ? "done" : "todo", "End-of-day option prices (NSE, free)", es.days ? `${es.days.toLocaleString("en-IN")} days, ${esc(dayLabel(es.first))} → ${esc(dayLabel(es.last))}` : "Every Nifty and Bank Nifty option's daily close for the recorded days (downloads start at the research window since 11 Dec 2026).",
      `<button class="btn ${es.days ? "" : "primary"}" data-gjob="/api/lab/eod/download">${es.days ? "Update" : "Download"}</button>`),
    step(er ? "done" : "todo", "10-year test (premium selling held to expiry, straddles)", er ? `Run ${day(er.generated)} · walk-forward by year, 2015 → today` : "Needs step 1. Takes a few minutes.",
      es.days ? `<button class="btn ${er ? "" : "primary"}" data-gjob="/api/lab/eod/run">${er ? "Run again" : "Run"}</button>` : ""),
    step(haveMin ? (st.synthetic ? "todo" : "part") : "todo", "1-minute option history (Upstox Plus)", haveMin && !st.synthetic ? `${months}. Keeps adding where it stopped.` : "Needs your Upstox Plus login. About an hour per year.",
      `<button class="btn" data-gscroll="desk-data">${haveMin ? "Continue" : "Set up"}</button>`),
    step(res && !st.synthetic ? "done" : "todo", "Intraday backtest (Nifty / Bank Nifty strategies)", res ? `Run ${day(res.generated)} · ${esc(dayLabel(res.period.test_from))} → ${esc(dayLabel(res.period.to))}` : "Needs step 3. Re-run once a month.",
      haveMin ? `<button class="btn ${res ? "" : "primary"}" data-gjob="/api/lab/backtest">${res ? "Run again" : "Run"}</button>` : ""),
  ];
  // what passed, in plain words
  const out = [];
  const yr = new Date().getFullYear();
  Object.values((er && er.results) || {}).forEach((f) => {
    const o = f.oos || {}, nowPid = (f.years.find((y) => y.year === yr) || {}).pid;
    const nm = `${f.sym === "BANKNIFTY" ? "Bank Nifty" : "Nifty"} ${f.name.split(" (")[0].toLowerCase()}`;
    if (f.family === "long_straddle") { out.push(`<li class="bad">✗ <b>${esc(nm)}</b>: buying straddles lost money over the old 10-year history (kept as a learning). Not traded.</li>`); return; }
    if (!o.n) { out.push(`<li class="wait">… <b>${esc(nm)}</b>: no year passed the bar. Cash.</li>`); return; }
    if (o.avg > 0 && nowPid) out.push(`<li class="ok">✓ <b>${esc(nm)}</b>: made money on years it never saw (old history, kept as a learning): ${o.n} trades, ${rs(o.avg)} a lot per trade, ${o.win_pct}% wins, worst ${rs(o.worst)}. ${o.t >= 2 ? "Strong evidence." : o.t >= 1 ? `Evidence is moderate (t ${o.t}), so it is paper-traded first.` : `Evidence is weak (only ${o.n} trades, t ${o.t}): could be luck, paper only.`} <span class="muted">Now on the Expiry desk (paper).</span></li>`);
    else if (o.avg > 0) out.push(`<li class="wait">… <b>${esc(nm)}</b>: positive overall (${rs(o.total)}) but not chosen for ${yr}. Cash this year.</li>`);
    else out.push(`<li class="bad">✗ <b>${esc(nm)}</b>: lost on unseen years (${rs(o.total)} over ${o.n} trades). Not traded.</li>`);
  });
  ((res && res.plan) || []).forEach((p) => { if (p.active) out.push(`<li class="ok">✓ <b>${esc(p.sym)} ${esc(p.name)}</b>: passed the last 6 months; paper-traded intraday.</li>`); });
  if (res && res.plan && !res.plan.some((p) => p.active)) out.push(`<li class="wait">… <b>Intraday strategies</b>: nothing passed the last 6 months, so the intraday desk stays in cash. No trade beats a bad trade.</li>`);
  const live = ex && ex.plan && ex.plan.length ? `Expiry desk is paper-trading: ${ex.plan.map((p) => `<b>${esc(p.sym === "BANKNIFTY" ? "Bank Nifty" : p.sym)}</b> ${esc(p.name.split(" (")[0].toLowerCase())}`).join(", ")}${ex.n ? ` · ${ex.n} expiries settled, ${rs(ex.total)}` : " · first trade on the next entry day (about 15:20)"}.` : "";
  return `<div class="panel desk-guide"><h3>Your research, step by step</h3><ol class="gsteps">${steps.join("")}</ol>
    <h3 style="margin-top:16px">What passed, in plain words</h3>
    ${out.length ? `<ul class="gpass">${out.join("")}</ul>` : `<p class="muted small">Nothing tested yet. Start with step 1.</p>`}
    ${live ? `<p class="small" style="margin:8px 0 0">${live}</p>` : ""}
    <p class="small muted" style="margin:8px 0 0">"Passed" means profitable on days the test never trained on, after costs (results from the old history are kept; new tests use the recorded days). Even then it is paper-traded for 4–8 weeks before trusting it.</p></div>`;
}

function expiryCard(x) {
  const rs = (v) => v == null ? "–" : `<span class="${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : "−"}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}</span>`;
  const plan = x.plan.map((p) => `<li><b>${esc(p.sym)}</b>: ${esc(p.name)} <span class="muted small">${esc(p.pid)}</span></li>`).join("") || ((x.cash || []).length ? "" : `<li class="muted">No strategy passed for this year: in cash.</li>`);
  const legs = (t) => t.legs.map((l) => `${l.q > 0 ? "Buy" : "Sell"} ${fx(l.strike)} ${l.side} @ ${l.entry}`).join(" · ");
  const open = x.open.map((t) => `<tr><td><b>${esc(t.sym)}</b><br><small class="muted">expiry ${esc(t.expiry)}</small></td><td class="small">${esc(legs(t))}</td><td class="r">${t.lots}</td><td class="r">${t.credit}</td><td class="r">${rupees(t.max_loss)}</td><td class="r">${rs(t.mtm)}</td></tr>`).join("");
  const closed = x.closed.slice(0, 12).map((t) => `<tr><td>${esc(t.sym)} <small class="muted">${esc(t.expiry)}</small></td><td class="r">${t.lots}</td><td class="r">${fx(t.settle)}</td><td class="r">${rs(t.net)}</td><td class="small muted">${esc(t.reason || "")}</td></tr>`).join("");
  return `<div class="panel"><h3>Expiry desk <span class="muted small">paper, held to expiry · the strategy that passed the 10-year test</span></h3>
    <ul class="plain small">${plan}${(x.cash || []).map((c) => `<li class="muted">${esc(c)}</li>`).join("")}</ul>
    <p class="small">Paper result so far: ${x.n ? `${rs(x.total)} over ${x.n} expiries, ${x.won} won` : "no expiry settled yet"}. Entry about 15:20 on the entry day at live bid/ask; settled at the expiry close.</p>
    ${open ? `<div class="table-wrap"><table><thead><tr><th>Open</th><th>Legs</th><th class="r">Lots</th><th class="r">Credit (pts)</th><th class="r">Max loss</th><th class="r">Now</th></tr></thead><tbody>${open}</tbody></table></div>` : ""}
    ${closed ? `<div class="table-wrap"><table><thead><tr><th>Settled</th><th class="r">Lots</th><th class="r">Index at expiry</th><th class="r">Net</th><th></th></tr></thead><tbody>${closed}</tbody></table></div>` : ""}</div>`;
}

/* Days like today: how each end-of-day strategy did when the market looked like now (lab/scenario.py) */
function likeTodayCard(x) {
  if (!x) return "";
  if (x.error) return `<div class="panel"><h3>Days like today</h3><p class="muted small">${esc(x.error)}</p></div>`;
  const rs = (v) => v == null ? "–" : `<span class="nw ${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : "−"}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}</span>`;
  const idx = (s) => s === "BANKNIFTY" ? "Bank Nifty" : s === "NIFTY" ? "Nifty" : esc(s);
  const pill = { good: "p-up", bad: "p-down", weak: "p-down", maybe: "", few: "" };
  const today = Object.entries(x.today || {}).map(([s, t]) => `<div class="scen-today"><b>${idx(s)} ${fk(t.spot)}</b> <span class="muted small">close ${esc(dayLabel(t.date))} · next expiry ${esc(t.next_expiry)}</span>
    <ul class="small">${(t.conditions || []).map((c) => `<li>${esc(c)}</li>`).join("")}</ul><span class="muted small">${t.similar_days} similar past days found</span></div>`).join("");
  const b = x.best;
  const best = b ? `<div class="scen-best"><div class="small muted">Best match for these conditions</div>
      <b>${idx(b.sym)} ${esc(b.name)}, enter ${esc(b.entry_name)}</b> <span class="pill p-up">next: ${esc(b.next_entry)}</span>
      <p class="small">On ${b.near.n} similar past days: won ${Math.round(b.near.win_pct)}%, average ${rs(b.near.avg)} per lot, worst ${rs(b.near.worst)}.
      ${b.strict && b.strict.near && b.strict.near.n ? `The strict 10-year test's own picks on those days: ${b.strict.near.n} trades, won ${Math.round(b.strict.near.win_pct)}%, average ${rs(b.strict.near.avg)}, worst ${rs(b.strict.near.worst)}.` : ""}
      The Expiry desk below paper-trades it automatically on that day.</p></div>`
    : `<div class="scen-best"><b>Nothing clearly worked in days like today.</b> <span class="small">Sitting out is a valid choice; the desks stay on paper.</span></div>`;
  const order = { good: 0, maybe: 1, few: 2, weak: 3, bad: 4 };
  const rows = (x.strategies || []).slice().sort((a, c) => (order[a.verdict] - order[c.verdict]) || ((c.near.avg || 0) - (a.near.avg || 0))).map((r) => `<tr>
      <td><b>${idx(r.sym)}</b> ${esc(r.name)}<div class="muted small">${esc(r.entry_name)} · next ${esc(r.next_entry || "–")}</div><span class="pill sc-m ${pill[r.verdict] || ""}">${esc(r.verdict_text)}</span></td>
      <td class="r">${r.near.n || 0}</td><td class="r">${r.near.n ? Math.round(r.near.win_pct) + "%" : "–"}</td><td class="r">${rs(r.near.avg)}</td><td class="r sc-x">${rs(r.near.worst)}</td>
      <td class="r sc-x">${rs(r.all.avg)}</td><td class="sc-x"><span class="pill ${pill[r.verdict] || ""}">${esc(r.verdict_text)}</span></td></tr>`).join("");
  return `<div class="panel scen"><div class="toolbar" style="margin:0 0 8px"><h3 style="margin:0">Days like today <span class="muted small">which strategy worked when the market looked like now · ${esc((x.generated || "").replace("T", " "))}</span></h3>
      <div class="btn-row" style="margin:0"><button class="btn" id="scen-run">Check again</button></div></div>
    <div class="scen-grid">${today}</div>${best}
    <details style="margin-top:10px"><summary class="small">All strategies in these conditions (${(x.strategies || []).length})</summary>
    <div class="table-wrap"><table><thead><tr><th>Strategy</th><th class="r">Similar <span class="sc-x">days</span></th><th class="r">Won</th><th class="r">Avg / lot</th><th class="r sc-x">Worst</th><th class="r sc-x">Avg, all days</th><th class="sc-x"></th></tr></thead><tbody>${rows}</tbody></table></div></details>
    <p class="note">${(x.notes || []).map(esc).join(" ")}</p></div>`;
}

function eodCard(st, r) {
  const rs = (x) => x == null ? "–" : `<span class="${x >= 0 ? "up" : "down"}">${x >= 0 ? "+" : "−"}₹${Math.abs(Math.round(x)).toLocaleString("en-IN")}</span>`;
  const head = `<div class="toolbar" style="margin:0 0 8px"><h3 style="margin:0">10+ years, end of day <span class="muted small">NSE bhavcopy · ${st.days ? `${st.days.toLocaleString("en-IN")} days, ${esc(dayLabel(st.first))} → ${esc(dayLabel(st.last))}` : "not downloaded"}</span></h3>
    <div class="btn-row" style="margin:0"><button class="btn" id="eod-dl">${st.days ? "Update data" : "Download (free, ~45 min)"}</button>${st.days ? `<button class="btn primary" id="eod-run">Run 10-year test</button>` : ""}</div></div>`;
  if (!r) return `<div class="panel">${head}<p class="muted small">Every Nifty and Bank Nifty option contract's daily close since 2015, free from NSE. Tests hedged premium selling (iron condor / iron fly held to expiry) and buying straddles over 10+ years, walk-forward by year.</p></div>`;
  const fams = Object.values(r.results || {});
  const rows = fams.map((f) => { const o = f.oos || {}; const yrs = f.years.map((y) => `<span class="chip static small" title="${esc(y.pid || y.note || "")}">${y.year}: ${y.pid ? rs(y.pnl) : "cash"}</span>`).join(" ");
    return `<tr><td>${f.sym === "BANKNIFTY" ? "Bank Nifty" : "Nifty"}</td><td>${esc(f.name)}</td><td class="r">${o.n || 0}</td><td class="r">${o.n ? rs(o.avg) : "–"}</td><td class="r">${o.n ? rs(o.total) : "–"}</td><td class="r">${o.win_pct ?? "–"}${o.n ? "%" : ""}</td><td class="r">${o.n ? rs(o.worst) : "–"}</td></tr>
      <tr><td></td><td colspan="6" class="small">${yrs}</td></tr>`; }).join("");
  const vrp = (r.vrp || []).map((v) => `<tr><td>${v.sym === "BANKNIFTY" ? "Bank Nifty" : "Nifty"}</td><td>${v.year}</td><td class="r">${v.implied_pct}%</td><td class="r">${v.realised_pct}%</td><td class="r">${v.implied_over_pct}%</td></tr>`).join("");
  return `<div class="panel">${head}
    <p class="muted small">${(r.notes || []).map(esc).join(" ")}</p>
    <div class="table-wrap"><table><thead><tr><th>Index</th><th>Strategy</th><th class="r">Trades (out of sample)</th><th class="r">Avg / lot</th><th class="r">Total / lot</th><th class="r">Won</th><th class="r">Worst</th></tr></thead><tbody>${rows}</tbody></table></div>
    <details style="margin-top:10px"><summary class="small">Volatility risk premium by year (option-implied move vs the move that happened)</summary>
      <div class="table-wrap"><table class="mini"><thead><tr><th>Index</th><th>Year</th><th class="r">Implied move</th><th class="r">Actual move</th><th class="r">Implied was bigger</th></tr></thead><tbody>${vrp}</tbody></table></div></details></div>`;
}

function edgeCard(e) {
  if (!e) return "";
  const wf = e.walk_forward || {};
  const name = { ema_pullback: "EMA pullback", vwap_reclaim: "VWAP reclaim", cpr_breakout: "CPR breakout", pdh_break: "Prev-day high/low break", wall_fade: "OI wall rejection" };
  const rs = (x) => `<span class="${x >= 0 ? "up" : "down"}">${x >= 0 ? "+" : "−"}₹${Math.abs(Math.round(x)).toLocaleString("en-IN")}</span>`;
  const rows = (e.setups || []).map((r) => {
    const g = r.avg_rs > 0 && r.t >= 2 ? `<span class="pill p-up">edge</span>` : r.avg_rs < 0 && r.t <= -1 ? `<span class="pill p-down">losing</span>` : `<span class="pill">not proven</span>`;
    return `<tr><td>${r.sym === "BANKNIFTY" ? "Bank Nifty" : "Nifty"}</td><td>${esc(name[r.setup] || r.setup)} ${r.dir > 0 ? "long" : "short"}</td><td class="r">${r.n}</td><td class="r">${r.win_pct.toFixed(0)}%</td><td class="r">${rs(r.avg_rs)}</td><td class="r">${r.pf == null || r.pf > 99 ? "–" : r.pf.toFixed(2)}</td><td class="r">${r.t.toFixed(1)}</td><td>${g}</td></tr>`;
  }).join("");
  const t = wf.taken || {}, a = wf.all || {};
  return `<div class="panel"><h3>Chart setups on real history <span class="muted small">${esc((e.period || {}).from || "")} → ${esc((e.period || {}).to || "")} · ${(e.signals || 0).toLocaleString("en-IN")} signals</span></h3>
    <p class="muted small">Every live setup signal, replayed on 1-minute option prices: buy the at-the-money option one minute after the signal, exit at the setup's target/stop or after 90 minutes. Per lot, after all charges and slippage. "t" above 2 means clearly better than luck.</p>
    <div class="table-wrap"><table><thead><tr><th>Index</th><th>Setup</th><th class="r">Signals</th><th class="r">Won</th><th class="r">Avg / lot</th><th class="r">PF</th><th class="r">t</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>
    <h4 style="margin-top:14px">AI signal filter ${wf.ok ? `<span class="pill p-up">on</span>` : `<span class="pill">off (not proven)</span>`}</h4>
    <p class="small">Tested month by month on months it never saw: picked ${t.n || 0} signals, avg ${t.avg_rs != null ? rs(t.avg_rs) : "–"} vs all ${a.n || 0} signals avg ${a.avg_rs != null ? rs(a.avg_rs) : "–"}${wf.auc ? ` (AUC ${wf.auc})` : ""}. ${esc(wf.why || "")}</p></div>`;
}

function deskResults(r) {
  const S = r.summary, cfgc = r.config || {};
  const pct = (v) => (v == null ? "–" : `${v.toFixed(0)}%`);
  const months = r.monthly.map((m) => `<div class="mcell ${m.pnl >= 0 ? "pos" : "neg"}" style="--a:${Math.min(1, Math.abs(m.pnl) / Math.max(1, ...r.monthly.map((x) => Math.abs(x.pnl))))}" title="${m.days} trading days, ${m.green} green"><span>${esc(m.month)}</span><b>${rupees(m.pnl)}</b></div>`).join("");
  const by = r.by_strategy.map((b) => `<tr><td><b>${esc(SNAME[b.family] || b.family)}</b> <span class="muted small">${esc(b.sym)}</span></td><td class="r">${b.n}</td><td class="r">${pct(b.win)}</td>
    <td class="r">${b.pf >= 99 ? "∞" : b.pf.toFixed(2)}</td><td class="r">${rupees(b.mean)}</td><td class="r">${b.avg_lots.toFixed(1)}</td><td class="r muted">${rupees(b.costs)}</td><td class="r"><b class="${b.sum >= 0 ? "up" : "down"}">${rupees(b.sum)}</b></td></tr>`).join("");
  const reg = r.regimes.map((g) => `<tr><td>${esc(g.bucket)}</td><td class="r">${g.trades}</td><td class="r">${pct(g.win)}</td><td class="r">${rupees(g.avg)}</td><td class="r"><b class="${g.pnl >= 0 ? "up" : "down"}">${rupees(g.pnl)}</b></td></tr>`).join("");
  const ins = r.insample.filter((x) => x.hindsight_best || x.walk_forward).map((x) => `<tr><td>${esc(SNAME[x.family] || x.family)} <span class="muted small">${esc(x.sym)}</span></td><td class="r">${rupees(x.hindsight_best)}</td><td class="r"><b class="${x.walk_forward >= 0 ? "up" : "down"}">${rupees(x.walk_forward)}</b></td></tr>`).join("");
  return `<h2>Backtest: out-of-sample results <span class="muted small">${esc(r.period.test_from || "")} to ${esc(dayLabel(r.period.to))} · ${r.variants} strategy variants tested · capital ₹${fk(Math.round(cfgc.capital))}</span></h2>
    <div class="kpis kpi6">
      <div class="kpi"><b class="${S.avg_day >= 0 ? "up" : "down"}">${rupees(S.avg_day)}</b><span>Average per day (all ${S.days} days)</span></div>
      <div class="kpi"><b>${pct(S.green_pct)}</b><span>Green days (of ${S.trade_days} days with trades)</span></div>
      <div class="kpi"><b>${S.pf >= 99 ? "∞" : S.pf.toFixed(2)}</b><span>Profit factor (₹ won ÷ ₹ lost)</span></div>
      <div class="kpi"><b class="down">${rupees(S.max_dd)}</b><span>Worst drawdown (${S.max_dd_pct.toFixed(1)}% of capital)</span></div>
      <div class="kpi"><b class="${S.annual_pct >= 0 ? "up" : "down"}">${S.annual_pct.toFixed(1)}%</b><span>Per year on capital</span></div>
      <div class="kpi"><b>${S.losing_months ?? "–"} / ${S.months ?? "–"}</b><span>Losing months</span></div></div>
    <p class="note">Worst day ${rupees(S.worst_day)}, best day ${rupees(S.best_day)}, Sharpe ${S.sharpe.toFixed(2)}. Each month used only strategies chosen on the 6 months before it.</p>
    <div class="split" style="margin-top:16px"><div class="chart" id="bt-eq" style="height:260px"></div><div class="chart" id="bt-hist" style="height:260px"></div></div>
    <h2>Month by month</h2><div class="months">${months}</div>
    <h2>By strategy</h2><div class="table-wrap"><table><thead><tr><th>Strategy</th><th class="r">Trades</th><th class="r">Winners</th><th class="r">Profit factor</th><th class="r">Avg trade</th><th class="r">Avg lots</th><th class="r">Charges</th><th class="r">Total</th></tr></thead><tbody>${by || `<tr><td colspan="8" class="muted">No strategy passed the selection in any month.</td></tr>`}</tbody></table></div>
    <div class="split" style="margin-top:22px">
      <div><h2 style="margin-top:0">By market condition</h2><div class="table-wrap"><table><thead><tr><th>Condition</th><th class="r">Trades</th><th class="r">Winners</th><th class="r">Avg</th><th class="r">Total</th></tr></thead><tbody>${reg}</tbody></table></div></div>
      <div><h2 style="margin-top:0">Honesty check</h2><div class="table-wrap"><table><thead><tr><th>Strategy</th><th class="r">Best variant in hindsight</th><th class="r">What walk-forward got</th></tr></thead><tbody>${ins}</tbody></table></div>
        <p class="note">Hindsight always looks better. A big gap means a strategy only works if you know the future.</p></div></div>
    <ul class="note" style="padding-left:18px">${(r.caveats || []).map((c) => `<li>${esc(c)}</li>`).join("")}</ul>`;
}

function drawDeskCharts(r) {
  if (!window.Plotly) return;
  const eq = r.equity;
  if ($("#bt-eq") && eq.length) Plotly.react($("#bt-eq"), [{ x: eq.map((e) => e.date), y: eq.map((e) => e.eq), type: "scatter", mode: "lines", line: { color: C.signal, width: 2 }, fill: "tozeroy", fillcolor: alpha(C.signal, .08) }],
    plotLayout({ margin: { l: 64, r: 10, t: 26, b: 30 }, title: { text: "Out-of-sample equity (₹)", font: { size: 12 }, x: 0 }, yaxis: { gridcolor: C.grid, tickprefix: "₹" } }), plotCfg);
  if ($("#bt-hist") && r.hist.length) Plotly.react($("#bt-hist"), [{ type: "bar", x: r.hist.map((h) => (h.from + h.to) / 2), y: r.hist.map((h) => h.n), marker: { color: r.hist.map((h) => ((h.from + h.to) / 2 >= 0 ? C.up : C.down)) } }],
    plotLayout({ margin: { l: 40, r: 10, t: 26, b: 30 }, title: { text: "Daily P&L on days with trades (number of days)", font: { size: 12 }, x: 0 }, xaxis: { tickprefix: "₹", gridcolor: C.grid }, bargap: 0.05 }), plotCfg);
}


/* ---------------- page: Pro chart (TradingView Lightweight Charts) */
const CH = { chart: null, sym: null, tf: "5m", tfMin: 5, series: {}, lines: [], markers: null, sig: "", data: null, bars: [], more: false, loading: false };
const CH_TOGGLES = [["smart", "Smart lines (drawn by the app, with their record)"], ["zones", "Zones: 1st-hour range (no-trade zone) + last hour's box"], ["scen", "Move prediction (scenarios)"], ["em", "Expected move (from options)"], ["vol", "Volume"],
  ["vwap", "VWAP + bands"], ["ema", "EMA 9/21/50"], ["st", "Supertrend"], ["prev", "Yesterday H/L/C"], ["cpr", "CPR + pivots"],
  ["or", "Opening range"], ["oi", "OI walls + max pain"], ["gamma", "Gamma levels"], ["marks", "Alerts + trades"],
  ["rsi", "RSI"], ["macd", "MACD"], ["pat", "Chart patterns"], ["swing", "Swing labels (HH / HL / LH / LL)"],
  // 2.86: Trend Rider's indicators, each in its own sub-chart under the candles (values from the server, live/rider.py)
  ["rd_ag", "Trend Rider: agreement strip"], ["rd_opt", "Trend Rider: option (move vs decay, tradability)"],
  ["rd_trend", "Trend Rider: trend day + VWAP distance"], ["rd_bo", "Trend Rider: breakout quality + chase"],
  ["rd_flow", "Trend Rider: order flow + strength vs Nifty"],
  ["rd_ema", "Trend Rider: EMA videos (5 EMA alert, 10 EMA pullback; on trial)"],
  ["rd_conf", "Trend Rider: confidence (every factor at once, incl. Ghanshyam)"]];
const RD_KEYS = ["rd_trend", "rd_bo", "rd_flow", "rd_opt", "rd_ag", "rd_ema", "rd_conf"];
const PAT_SHORT = { double_top: "DT", double_bottom: "DB", head_shoulders: "H&S", inv_hs: "iH&S", triangle: "Tri", flag: "Flag",
  breakout_retest: "Retest", rsi_divergence: "Div", candle_at_level: "Candle" };
// 2.29: a clean chart by default (candles + the move prediction); every layer is one click away and remembered
function chOn(k) { return LS.get("ch2_" + k, ["scen", "em", "smart", "zones", "rd_ag", "rd_opt", "rd_conf"].includes(k)); }
// 2.69 (Mandeep: "main chart par seconds ki timeline bhi"): 5s / 15s / 30s candles from the app's own prices (today only)
const CH_TFS = ["5s", "15s", "30s", "1m", "3m", "5m", "15m", "30m", "1H", "1D", "1W", "1M"];
const CH_MIN = { "5s": 5 / 60, "15s": 0.25, "30s": 0.5, "1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "1H": 60, "1D": 1440, "1W": 10080, "1M": 43200 };
const CH_VIEW = { "5s": 120, "15s": 120, "30s": 120, "1m": 150, "3m": 125, "5m": 150, "15m": 130, "30m": 130, "1H": 140, "1D": 130, "1W": 156, "1M": 120 };   // bars in view at first
const chSec = () => CH_MIN[CH.tf] < 1;
const chIntraday = () => CH_MIN[CH.tf] < 1440;
function chTf(v) { const old = { 1: "1m", 3: "3m", 5: "5m", 15: "15m", 30: "30m", 60: "1H" }; v = String(v || ""); return CH_TFS.includes(v) ? v : old[Number(v)] || "5m"; }

/* client-side indicators on every loaded bar (so they cover the whole scrolled history) */
const IND = {
  ema(c, n) { const k = 2 / (n + 1); const o = []; c.forEach((x, i) => o.push(i ? x * k + o[i - 1] * (1 - k) : x)); return o; },
  rsi(c, n = 14) { const o = Array(c.length).fill(null); let g = 0, l = 0;
    for (let i = 1; i < c.length; i++) { const d = c[i] - c[i - 1], up = Math.max(d, 0), dn = Math.max(-d, 0);
      if (i <= n) { g += up / n; l += dn / n; if (i === n) o[i] = l ? 100 - 100 / (1 + g / l) : 100; }
      else { g = (g * (n - 1) + up) / n; l = (l * (n - 1) + dn) / n; o[i] = l ? 100 - 100 / (1 + g / l) : 100; } } return o; },
  macd(c) { const a = IND.ema(c, 12), b = IND.ema(c, 26), m = a.map((x, i) => x - b[i]), s = IND.ema(m, 9); return { m, s, h: m.map((x, i) => x - s[i]) }; },
  st(h, l, c, n = 10, k = 3) { const tr = c.map((x, i) => i ? Math.max(h[i] - l[i], Math.abs(h[i] - c[i - 1]), Math.abs(l[i] - c[i - 1])) : h[i] - l[i]);
    const atr = []; tr.forEach((x, i) => atr.push(i < n ? (i ? (atr[i - 1] * i + x) / (i + 1) : x) : (atr[i - 1] * (n - 1) + x) / n));
    const line = [], dir = []; let fu = 0, fd = 0, d = 1;
    for (let i = 0; i < c.length; i++) { const m = (h[i] + l[i]) / 2, up = m - k * atr[i], dn = m + k * atr[i];
      fu = i && c[i - 1] > fu ? Math.max(up, fu) : up; fd = i && c[i - 1] < fd ? Math.min(dn, fd) : dn;
      if (d === 1 && c[i] < fu) d = -1; else if (d === -1 && c[i] > fd) d = 1; dir.push(d); line.push(d === 1 ? fu : fd); } return { line, dir }; },
  vwap(bars, vol) { const out = { v: [], u1: [], d1: [], u2: [], d2: [] }; let day = null, pv = 0, vv = 0, p2 = 0;
    bars.forEach((b, i) => { const dd = Math.floor((b.time) / 86400); if (dd !== day) { day = dd; pv = 0; vv = 0; p2 = 0; }
      const w = vol && vol[i] && vol[i].value > 0 ? vol[i].value : 1, tp = (b.high + b.low + b.close) / 3;
      pv += tp * w; vv += w; p2 += tp * tp * w; const m = pv / vv, sd = Math.sqrt(Math.max(0, p2 / vv - m * m));
      out.v.push(m); out.u1.push(m + sd); out.d1.push(m - sd); out.u2.push(m + 2 * sd); out.d2.push(m - 2 * sd); }); return out; },
};

async function pageChart() {
  stopPageTimer();
  CH.rdAt = 0; CH.evalAt = 0;                 // 2.86: the side cards are rebuilt with the page: fetch them again
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  CH.sym = (params.get("s") || LS.get("lastSym", "NIFTY")).toUpperCase();
  CH.tf = chTf(params.get("tf") || LS.get("ch2_tf", "5m"));
  CH.tfMin = CH_MIN[CH.tf];
  LS.set("lastSym", CH.sym); LS.set("ch2_tf", CH.tf);
  const IDX = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"];
  const stocks = (await symbolList()).stocks.filter((x) => !IDX.includes(x));
  if (!IDX.includes(CH.sym) && !stocks.includes(CH.sym)) stocks.unshift(CH.sym);
  main.classList.add("wide");
  main.innerHTML = `<div class="ch-top">
      <div class="ch-sym"><select id="ch-sym" aria-label="Symbol"><optgroup label="Indices">${IDX.map((x) => `<option value="${x}" ${x === CH.sym ? "selected" : ""}>${x}</option>`).join("")}</optgroup>
        <optgroup label="F&amp;O stocks">${stocks.map((x) => `<option value="${esc(x)}" ${x === CH.sym ? "selected" : ""}>${esc(x)}</option>`).join("")}</optgroup></select>
        <span id="ch-price" class="ch-price"></span><span id="ch-live" class="ch-price ch-live"></span></div>
      <div class="seg ch-tfs" role="group" aria-label="Timeframe">${CH_TFS.map((t) => `<button data-tf="${t}" aria-pressed="${CH.tf === t}">${t}</button>`).join("")}</div>
      <details class="ch-ind"><summary class="btn">Indicators &amp; levels</summary><div class="ch-menu">${CH_TOGGLES.map(([k, l]) => `<label class="check"><input type="checkbox" data-tog="${k}" ${chOn(k) ? "checked" : ""}><span>${l}</span></label>`).join("")}</div></details>
      <a class="btn" href="#/sym?s=${encodeURIComponent(CH.sym)}">Option chain</a>
      <a class="btn" href="#/timemachine?s=${encodeURIComponent(CH.sym)}">Time Machine</a>
      <span class="btn-row" style="margin:0"><button class="btn buy" id="ch-buy" title="Paper: buy the at-the-money call, 1 lot">Paper BUY</button><button class="btn sell" id="ch-sell" title="Paper: buy the at-the-money put, 1 lot">Paper SELL</button></span>
    </div>
    <div class="ch-wrap"><div id="ch-chart" class="ch-chart"></div>
      <aside class="ch-side"><div class="panel tight"><h3>Market read <span class="muted small">every direction read, side by side</span></h3><div id="ch-mread"><p class="muted small">Loading…</p></div></div><div class="panel tight"><h3>Zones <span class="muted small">no-trade zone, box, targets with their odds</span></h3><div id="ch-zones"><p class="muted small">Loading…</p></div></div>
        <div class="panel tight"><h3>Trend Rider reading <span class="pill p-amber">on trial</span> <span class="muted small">from the sub-charts</span></h3><div id="ch-rider"><p class="muted small">Loading…</p></div></div>
        <div class="panel tight"><h3>Buyer / seller scene <span class="pill p-amber">on trial</span> <span class="muted small">MindGame · 1m, 3m, 5m</span></h3><div id="ch-mind"><p class="muted small">Loading…</p></div></div>
        <div class="panel tight" id="ch-eval"></div><div class="panel tight" id="ch-smart-wrap"><h3>Smart lines <span class="pill p-amber">new</span> <span class="muted small">drawn by the app</span></h3><div id="ch-smart"><p class="muted small">Loading…</p></div></div>
        <div class="panel tight"><h3>Trade signals <span class="muted small">BUY / SELL marks on the chart</span></h3><div id="ch-sigs"><p class="muted small">Focus alerts on this symbol show here.</p></div></div>
        <div class="panel tight"><h3>All timeframes read <span class="muted small">5m → weekly</span></h3><div id="ch-mtfread"><p class="muted small">Loading…</p></div></div>
        <div class="panel tight"><h3>Candles on every timeframe <span class="muted small">on trial</span></h3><div id="ch-cdl"><p class="muted small">Loading…</p></div></div>
        <div class="panel tight"><h3>Chart read <span class="muted small">this chart</span></h3><div id="ch-read"><p class="muted">Loading…</p></div>
        <button class="link-btn" id="ch-ai">AI read this chart</button><div id="ch-ai-out"></div></div>
        <div class="panel tight"><h3>Patterns <span class="muted small">on this chart</span></h3><div id="ch-pats"></div></div>
        ${["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"].includes(CH.sym) ? "" : `<div class="panel tight"><h3>Company <span class="muted small">results and insiders</span></h3><div id="ch-company"><p class="muted small">Loading…</p></div></div>`}
        <div class="panel tight" id="ch-scen-wrap"><h3>Scenarios <span class="muted small">next 5 / 15 / 60 min</span></h3><div id="ch-scen"><p class="muted small">Nifty and Bank Nifty.</p></div></div>
        <div class="panel tight"><h3>Setups today</h3><div id="ch-setups"></div></div>
        <div class="panel tight"><h3>Key levels</h3><div id="ch-levels"></div></div></aside></div>
    <section class="fp panel tight" id="fp"><div class="toolbar" style="margin:0 0 6px"><div><h2 style="margin:0">Footprint <span class="pill p-amber">testing</span></h2>
      <div class="small muted" id="fp-sub">Buyers and sellers at each price inside every candle</div></div>
      <div class="btn-row small" style="margin:0;align-items:center"><div class="seg small-seg" id="fp-modes" hidden></div><div class="seg small-seg" id="fp-tfs"></div>
        <label class="small">Row <select id="fp-row" aria-label="Price row size"><option value="">Auto</option></select></label>
        <select id="fp-day" aria-label="Day"><option value="">Latest</option></select>
        <button class="btn" id="fp-older" aria-label="Older candles">◀</button><button class="btn" id="fp-newer" aria-label="Newer candles">▶</button></div></div>
      <div class="fp-wrap" id="fp-wrap"><canvas id="fp-canvas" aria-label="Footprint chart"></canvas></div>
      <p class="small muted" id="fp-note" style="margin:6px 0 0"></p></section>
    <section class="optc panel tight" id="optc" hidden><div class="toolbar" style="margin:0 0 6px"><div><h2 style="margin:0">Open trade · option chart</h2>
      <div class="small muted" id="optc-sub">The option you hold, next to its chart above</div></div>
      <div class="seg small-seg" id="optc-pick" role="group" aria-label="Option"></div></div>
      <div class="optc-grid" id="optc-grid"><div id="optc-chart" class="optc-chart"></div><div id="optc-side" class="small"></div></div>
      <p class="small muted" id="optc-others" style="margin:6px 0 0"></p></section>
    <section class="fortune panel tight" id="fortune"><div class="toolbar" style="margin:0 0 6px"><div><h2 style="margin:0">Fortune chart <span class="pill p-amber">testing</span></h2>
      <div class="small muted" id="fo-sub">Fortune's own market: every candle is what it predicted, <span class="fo-up">blue = up</span>, <span class="fo-dn">orange = down</span></div></div>
      <div class="btn-row small" style="margin:0"><div class="seg small-seg" id="fo-tfs">${FO_TFS.map((t) => `<button data-fotf="${t}" aria-pressed="false">${t}</button>`).join("")}</div>
        <label class="check"><input type="checkbox" id="fo-real"><span>Real close line</span></label></div></div>
      <div class="fo-grid"><div id="fo-chart" class="fo-chart"></div><div id="fo-side" class="small"><p class="muted">Working it out from the history…</p></div></div>
      <div id="fo-report"></div></section>
    <section class="mtf" id="mtf">
      <div class="toolbar" style="margin:14px 0 8px"><div><h2 style="margin:0">All timeframes</h2><div id="mtf-trend" class="mtf-trend small"></div></div>
        <div class="btn-row" style="margin:0;align-items:center">
          <label class="small">Test a strategy on the chart <select id="mtf-ov" aria-label="Strategy to test"><option value="">Choose…</option></select></label>
          <select id="mtf-days" aria-label="Days">${[5, 10, 20].map((d) => `<option value="${d}" ${d === 10 ? "selected" : ""}>${d} days</option>`).join("")}</select>
          <button class="btn primary" id="mtf-apply">Apply</button><button class="btn" id="mtf-remove" disabled>Remove</button>
          <details class="ch-ind"><summary class="btn">Layers</summary><div class="ch-menu">${MTF_LAYERS.map(([k, l]) => `<label class="check"><input type="checkbox" data-mtf="${k}" ${mtfOn(k) ? "checked" : ""}><span>${l}</span></label>`).join("")}</div></details>
        </div></div>
      <div id="mtf-ovres"></div>
      <div class="mtf-rows" id="mtf-grid">${MTF_TFS.map((tf) => `<div class="mtf-row"><div class="mtf-cell"><div class="mtf-head" id="mtf-h-${tf}"><b>${tf}</b></div><div class="mtf-chart" id="mtf-${tf}"></div></div>
        <aside class="mtf-side panel tight" id="mtf-s-${tf}"><h3>${tf} scene</h3><p class="muted small">Loading…</p></aside></div>`).join("")}</div>
      <div class="panel tight" style="margin-top:12px"><h3>Confluence zones <span class="muted small">where levels from 2+ timeframes meet</span></h3><div id="mtf-conf"><p class="muted small">Loading…</p></div></div>
    </section>
    <p class="note">Charts by <a href="https://www.tradingview.com/" target="_blank" rel="noopener">TradingView</a> Lightweight Charts. <span id="ch-volnote"></span>Index VWAP counts each bar equally (an index has no volume of its own; its volume bars, where shown, are its stocks').</p>`;
  $("#ch-sym").onchange = (e) => { location.hash = `#/chart?s=${encodeURIComponent(e.target.value)}&tf=${CH.tf}`; };
  main.querySelectorAll("[data-tf]").forEach((b) => b.onclick = () => { LS.set("ch2_tf", b.dataset.tf); location.hash = `#/chart?s=${encodeURIComponent(CH.sym)}&tf=${b.dataset.tf}`; });
  main.querySelectorAll("[data-tog]").forEach((c) => c.onchange = () => { LS.set("ch2_" + c.dataset.tog, c.checked); const r = CH.chart && CH.chart.timeScale().getVisibleLogicalRange(); buildChart(); drawBars(false); if (CH.data) drawChart(CH.data, false); if (r) CH.chart.timeScale().setVisibleLogicalRange(r); });
  const quick = async (side, btn) => {
    btn.disabled = true;
    try { const r = await post("/api/live/paper/open", { sym: CH.sym, side }); toast(`Paper ${side === "buy" ? "BUY" : "SELL"}: bought ${r.label || "the option"} · see Paper trades`); navPnl(); }
    catch (err) { toast(err.message); }
    btn.disabled = false;
  };
  $("#ch-buy").onclick = (e) => quick("buy", e.target);
  $("#ch-sell").onclick = (e) => quick("sell", e.target);
  $("#ch-ai").onclick = async (e) => {
    e.target.disabled = true; e.target.textContent = "Reading…";
    try { const r = await post(`/api/live/chart/${encodeURIComponent(CH.sym)}/ai`, {}); $("#ch-ai-out").innerHTML = `<div class="ai-text">${fmtAI(r.text)}</div>`; } catch (err) { toast(err.message); }
    e.target.disabled = false; e.target.textContent = "AI read this chart";
  };
  if ($("#ch-company")) api(`/api/company/${encodeURIComponent(CH.sym)}`).then((c) => { const el = $("#ch-company"); if (el) el.innerHTML = companyCard(c); }).catch((e) => { const el = $("#ch-company"); if (el) el.innerHTML = `<p class="muted small">${esc(e.message)}</p>`; });
  CH.bars = []; CH.vol = []; CH.more = false; CH.loading = false; CH.data = null;
  buildChart();
  const loadBars = async () => {
    try {
      const r = await api(`/api/live/candles/${encodeURIComponent(CH.sym)}?tf=${CH.tf}`);
      if (!r.candles.length) throw new Error(r.message || "No candles yet.");
      CH.bars = r.candles; CH.vol = r.volume; CH.more = r.more; CH.src = r.source; CH.hasVol = r.has_volume; CH.volNote = r.volume_note || null;
      const vn = $("#ch-volnote"); if (vn) vn.textContent = CH.volNote ? CH.volNote + ". " : "";
      if (!CH.chart) buildChart();
      drawBars(true);
    } catch (err) {
      $("#ch-chart").innerHTML = chSec() ? `<div class="empty" style="margin:20px"><h2>Seconds chart</h2><p class="small muted">${esc(err.message)} Trying again in a few seconds.</p></div>`
        : `<div class="empty" style="margin:20px"><h2>Loading ${esc(CH.sym)} history…</h2><p class="small muted">${esc(err.message)} Trying again in a few seconds.</p></div>`;
      CH.chart = null; L.pageTimer = setTimeout(loadBars, 6000); return false;
    }
    return true;
  };
  const payloadTf = () => Math.max(1, Math.min(60, CH_MIN[CH.tf]));
  const overlay = async () => {                    // levels, prediction, signals, patterns, side panels
    if (state.page !== "chart") return;
    try { CH.data = await api(`/api/live/chart/${encodeURIComponent(CH.sym)}?tf=${payloadTf()}&days=${chIntraday() ? 3 : 1}`); drawChart(CH.data, false); }
    catch (err) { const el = $("#ch-read"); if (el) el.innerHTML = `<p class="muted small">${esc(err.message)}</p>`; }
  };
  const live = async () => {                       // while the scanner runs: the last bars every 2 s, the rest every 10 s
    if (state.page !== "chart") return;
    const running = L.snap && L.snap.status && L.snap.status.running;
    const streaming = CH.wsAt && Date.now() - CH.wsAt < 4000;              // 2.51: the stream moves the chart; this only checks
    if (running && !CH.ws) chStream();
    if (streaming && (CH.n2 = (CH.n2 || 0) + 1) % 5 !== 0) { L.pageTimer = setTimeout(live, 2000); return; }
    if (running && CH.chart && CH.bars.length) {
      try {
        const r = await api(`/api/live/candles/${encodeURIComponent(CH.sym)}?tf=${CH.tf}&tail=3`);
        r.candles.forEach((c, i) => { if (c.time >= CH.bars[CH.bars.length - 1].time) { CH.series.candle.update(c); const v = r.volume[i];
          if (c.time > CH.bars[CH.bars.length - 1].time) { CH.bars.push(c); CH.vol.push(v); } else { CH.bars[CH.bars.length - 1] = c; CH.vol[CH.vol.length - 1] = v; }
          if (CH.series.vol && v) CH.series.vol.update(v); } });
        CH.n = (CH.n || 0) + 1;
        if (CH.n % 5 === 0 || streaming) { drawBars(false); overlay(); }
      } catch (_) {}
    }
    L.pageTimer = setTimeout(live, running ? 2000 : 30000);
  };
  if (await loadBars()) { overlay(); L.pageTimer = setTimeout(live, 2000); }
  mtfInit();
  fpInit();
  optcInit();
  fortuneInit();
}

/* 3.45 Open trade · option chart (Mandeep, 8 Dec 2026: "when trade is open then the live chart of that option can place
   above fortune chart"): every open paper trade on this symbol, its option's 1-minute candles today, and the lines its
   exit watches (entry, stop, the floor the trailing keeps, the best price). Display only. */
const OC = { chart: null, s: null, lines: [], key: null, timer: null, pick: null, fitted: false };
function optcInit() {
  clearTimeout(OC.timer);
  if (OC.chart) { try { OC.chart.remove(); } catch (_) {} }
  OC.chart = null; OC.s = null; OC.lines = []; OC.key = CH.sym; OC.fitted = false; OC.pick = null;
  const loop = async () => {
    if (state.page !== "chart" || !$("#optc") || OC.key !== CH.sym) return;
    try { optcDraw(await api(`/api/live/trade_chart/${encodeURIComponent(CH.sym)}`)); } catch (_) {}
    const running = L.snap && L.snap.status && L.snap.status.running;
    OC.timer = setTimeout(loop, running ? 5000 : 60000);
  };
  loop();
}
function optcDraw(d) {
  const sec = $("#optc"); if (!sec) return;
  const opts = d.options || [], others = d.others || [];
  sec.hidden = !opts.length && !others.length;
  $("#optc-others").innerHTML = others.length ? `Open trades on other charts: ${others.map((x) => `<a href="#/chart?s=${encodeURIComponent(x)}">${esc(x)}</a>`).join(", ")}` : "";
  $("#optc-grid").hidden = !opts.length;
  $("#optc-pick").innerHTML = ""; $("#optc-pick").hidden = opts.length < 2;
  if (!opts.length) { if (OC.chart) { try { OC.chart.remove(); } catch (_) {} OC.chart = null; } return; }
  if (!opts.some((o) => o.key === OC.pick)) { OC.pick = opts[0].key; OC.fitted = false; }
  if (opts.length > 1) {
    $("#optc-pick").innerHTML = opts.map((o) => `<button data-ockey="${esc(o.key)}" aria-pressed="${o.key === OC.pick}">${esc(o.label || o.key)}</button>`).join("");
    document.querySelectorAll("[data-ockey]").forEach((b) => b.onclick = () => { OC.pick = b.dataset.ockey; OC.fitted = false; optcDraw(d); });
  }
  const o = opts.find((x) => x.key === OC.pick);
  const t0 = o.trades[0] || {};
  $("#optc-sub").innerHTML = `<b>${esc(o.label || "")}</b> · ${o.trades.length} open trade${o.trades.length > 1 ? "s" : ""} · now ₹${fk(t0.last)} (${t0.gain_pct >= 0 ? "+" : ""}${t0.gain_pct}%, best +${t0.best_pct}%)`;
  const LW = window.LightweightCharts;
  const el = $("#optc-chart");
  if (!LW || !el) return;
  if (!(o.candles || []).length) {                       // no quotes of this option seen yet today
    if (OC.chart) { try { OC.chart.remove(); } catch (_) {} OC.chart = null; }
    el.innerHTML = `<p class="muted small" style="padding:12px">No candles yet: they start as soon as the live feed sends this option's price (today's recording fills the earlier minutes).</p>`;
  } else if (!OC.chart) {
    el.innerHTML = "";
    OC.chart = LW.createChart(el, lwOpts({ timeScale: { timeVisible: true, secondsVisible: false, rightOffset: 3 } }));
    OC.s = OC.chart.addSeries(LW.CandlestickSeries, { upColor: C.up, downColor: C.down, borderVisible: false, wickUpColor: C.up, wickDownColor: C.down, priceLineVisible: false });
    OC.mk = LW.createSeriesMarkers ? LW.createSeriesMarkers(OC.s, []) : null;
  }
  if (OC.chart) {
  OC.s.setData(o.candles || []);
  OC.lines.forEach((pl) => { try { OC.s.removePriceLine(pl); } catch (_) {} });
  OC.lines = [];
  const line = (price, color, title, style) => { if (price) OC.lines.push(OC.s.createPriceLine({ price, color, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title })); };
  line(t0.entry, C.muted, "entry", 0);
  line(t0.stop, C.down, "stop", 2);
  line(t0.floor, C.amber, "keeps", 2);
  line(t0.peak, C.up, "best", 1);
  const ho = t0.handoff && t0.handoff.climax_floor;
  if (ho && ho !== t0.floor) line(ho, C.amber, "climax floor", 1);
  if (OC.mk) OC.mk.setMarkers(o.trades.map((t) => ({ time: Math.floor(t.entry_t / 60) * 60, position: "belowBar", color: C.signal, shape: "arrowUp", text: "in" })).sort((a, b) => a.time - b.time));
  if (!OC.fitted && (o.candles || []).length) { OC.chart.timeScale().fitContent(); OC.fitted = true; }
  }
  const stage = (h) => h ? `${h.state === "runner" ? "Option in charge" : "Survival (chart stop in charge)"}${h.keep ? ` · keeps ${Math.round(h.keep * 100)}% of the best gain` : ""}${h.div ? " · chart went on, option did not" : ""}` : "";
  $("#optc-side").innerHTML = o.trades.map((t) => `<div class="panel tight" style="margin:0 0 8px"><b>${esc(t.name)}</b> <span class="muted">· ${t.lots || "?"} lot${t.lots > 1 ? "s" : ""}</span>
    <div>Entry ₹${fk(t.entry)} · now ₹${fk(t.last)} <b class="${t.gain_pct >= 0 ? "up" : "down"}">${t.gain_pct >= 0 ? "+" : ""}${t.gain_pct}%</b> · best +${t.best_pct}%</div>
    <div class="muted">Stop ₹${fk(t.stop)}${t.floor ? ` · keeps ₹${fk(t.floor)}` : ""}${t.chart_stop ? ` · chart stop ${esc(CH.sym)} ${fk(t.chart_stop)} (5-min close)` : ""}</div>
    ${t.handoff ? `<div class="muted">${esc(stage(t.handoff))}</div>` : ""}</div>`).join("")
    + `<p class="muted" style="margin:4px 0 0">Paper only. Lines: entry, stop, the floor the trailing keeps, the best price. Candles before the app watched the trade are one quote a minute.</p>`;
}

/* 3.12 Footprint (live/footprint.py): inside every candle, "sell × buy" at each price row; box = POC (most volume),
   bold = diagonal imbalance, band on the right = value area (70%), under each candle its delta. Display only. */
const FP = { tf: null, row: "", day: "", off: 0, timer: null, last: null, key: null, mode: "market" };
const FP_MODES = { market: "Current market", futures: "Futures" };   // 3.17: an index's stocks by weight, or its futures
const fpNum = (x) => { const a = Math.abs(x); return a < 1000 ? String(Math.round(x)) : a < 1e5 ? (x / 1e3).toFixed(a < 1e4 ? 1 : 0) + "K" : a < 1e7 ? (x / 1e5).toFixed(1) + "L" : (x / 1e7).toFixed(1) + "Cr"; };
function fpInit() {
  clearTimeout(FP.timer);
  FP.tf = +(LS.get("fp_tf", 5)) || 5; FP.off = 0; FP.key = CH.sym; FP.last = null; FP.mode = LS.get("fp_mode", "market") === "futures" ? "futures" : "market";
  const older = $("#fp-older"), newer = $("#fp-newer"), rowSel = $("#fp-row"), daySel = $("#fp-day");
  if (!older) return;
  older.onclick = () => { FP.off += Math.max(1, (FP.vis || 4) - 1); if (FP.last) fpDraw(FP.last); };
  newer.onclick = () => { FP.off = Math.max(0, FP.off - Math.max(1, (FP.vis || 4) - 1)); if (FP.last) fpDraw(FP.last); };
  rowSel.onchange = () => { FP.row = rowSel.value; load(); };
  daySel.onchange = () => { FP.day = daySel.value; FP.off = 0; load(); };
  const load = async () => {
    clearTimeout(FP.timer);
    if (state.page !== "chart" || !$("#fp-canvas") || FP.key !== CH.sym) return;
    let d;
    try { d = await api(`/api/live/footprint/${encodeURIComponent(CH.sym)}?tf=${FP.tf}&mode=${FP.mode}${FP.row ? `&row=${FP.row}` : ""}${FP.day ? `&day=${FP.day}` : ""}`); }
    catch (e) { const n = $("#fp-note"); if (n) n.textContent = e.message; FP.timer = setTimeout(load, 30000); return; }
    if (FP.key !== CH.sym) return;
    FP.last = d;
    const md = $("#fp-modes");
    if (md) { md.hidden = !(d.modes && d.modes.length);
      md.innerHTML = (d.modes || []).map((m) => `<button data-fpmode="${m}" aria-pressed="${m === d.mode}">${FP_MODES[m] || m}</button>`).join("");
      md.querySelectorAll("[data-fpmode]").forEach((b) => b.onclick = () => { FP.mode = b.dataset.fpmode; LS.set("fp_mode", FP.mode); FP.off = 0; FP.row = ""; load(); }); }
    const tfs = $("#fp-tfs");
    if (tfs) { tfs.innerHTML = (d.tfs || [1, 3, 5, 15]).map((t) => `<button data-fptf="${t}" aria-pressed="${t === d.tf}">${t}m</button>`).join("");
      tfs.querySelectorAll("[data-fptf]").forEach((b) => b.onclick = () => { FP.tf = +b.dataset.fptf; LS.set("fp_tf", FP.tf); FP.off = 0; load(); }); }
    if (d.row && d.steps) { const ok = d.steps.filter((x) => x >= d.row / 4 && x <= d.row * 8);
      rowSel.innerHTML = `<option value="">Auto${FP.row ? "" : ` (${d.row})`}</option>` + ok.map((x) => `<option value="${x}" ${String(x) === FP.row ? "selected" : ""}>${x}</option>`).join(""); }
    daySel.innerHTML = `<option value="">Latest</option>` + (d.days || []).slice().reverse().map((x) => `<option value="${x}" ${x === FP.day ? "selected" : ""}>${x}</option>`).join("");
    fpDraw(d);
    const running = L.snap && L.snap.status && L.snap.status.running;
    FP.timer = setTimeout(load, running && !FP.day && d.source === "live" ? 5000 : 60000);
  };
  window.removeEventListener("resize", fpResize); window.addEventListener("resize", fpResize);
  load();
}
function fpResize() { if (state.page === "chart" && FP.last) fpDraw(FP.last); }
function fpDraw(d) {
  const cv = $("#fp-canvas"), wrap = $("#fp-wrap"), note = $("#fp-note"), sub = $("#fp-sub");
  if (!cv || !wrap) return;
  const W = wrap.clientWidth, H = wrap.clientHeight, dpr = window.devicePixelRatio || 1;
  cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); cv.style.width = W + "px"; cv.style.height = H + "px";
  const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
  const cs = d.candles || [];
  if (sub) sub.textContent = d.inst ? `${d.inst}${d.day ? " · " + d.day : ""}${d.source === "saved" ? " (saved)" : ""}` : "Buyers and sellers at each price inside every candle";
  if (note) note.textContent = `${d.about || ""} Left of each candle: sold at that price (red); right: bought (green); darker = more (${d.units === "rupees" ? "rupees traded × weight in the index" : "shares or units"}). Box = most traded price (POC); ▲ / ▼ bold = 3× more than the other side one row away (imbalance); thin band on the right edge = where 70% traded; under each candle: bought − sold.`;
  if (!cs.length) {
    g.fillStyle = C.muted; g.font = "13px " + getComputedStyle(document.body).fontFamily; g.textAlign = "center";
    const msg = d.message || "No trades yet.", words = msg.split(" "), lines = []; let ln = "";
    words.forEach((w) => { if (g.measureText(ln + " " + w).width > W - 40) { lines.push(ln); ln = w; } else ln = ln ? ln + " " + w : w; }); lines.push(ln);
    lines.forEach((t, i) => g.fillText(t, W / 2, H / 2 - (lines.length - 1) * 9 + i * 18)); return;
  }
  const font = getComputedStyle(document.body).fontFamily;
  const axisW = W < 600 ? 54 : 66, footH = 34, topH = 6, colW = W < 600 ? 92 : 134;
  const nVis = Math.max(1, Math.floor((W - axisW) / colW)); FP.vis = nVis;
  FP.off = Math.min(FP.off, Math.max(0, cs.length - nVis));
  const end = cs.length - FP.off, vis = cs.slice(Math.max(0, end - nVis), end);
  const base = Math.round((d.row || 0.05) * 100);
  let lo = Infinity, hi = -Infinity;
  vis.forEach((c) => { lo = Math.min(lo, c.l); hi = Math.max(hi, c.h); c.rows.forEach((r) => { lo = Math.min(lo, r[0]); hi = Math.max(hi, r[0] + base / 100); }); });
  const plotH = H - footH - topH, need = Math.ceil((hi - lo) * 100 / base) + 1, k = Math.max(1, Math.ceil(need / Math.floor(plotH / 13)));
  const rp = base * k, i0 = Math.floor(Math.round(lo * 100) / rp), i1 = Math.floor(Math.round(hi * 100) / rp), nr = i1 - i0 + 1, rh = plotH / nr;
  const yRow = (i) => topH + (i1 - i) * rh, yPx = (p) => topH + (i1 + 1 - Math.round(p * 100) / rp) * rh;
  const merged = vis.map((c) => { const m = new Map(); c.rows.forEach(([p, s, b, f]) => { const i = Math.floor(Math.round(p * 100) / rp), x = m.get(i) || [0, 0, 0];
    x[0] += s; x[1] += b; x[2] |= f; m.set(i, x); }); return m; });
  let mx = 1; merged.forEach((m) => m.forEach((x) => { mx = Math.max(mx, x[0], x[1]); }));
  g.lineWidth = 1; g.textBaseline = "middle";
  const xoff = (nVis - vis.length) * colW;          // the newest candle next to the price axis
  // 3.12.1 (Mandeep: "lux algo wala mein toh dono side tha"): sellers on the left of the candle, buyers on the right
  vis.forEach((c, j) => {
    const x0 = xoff + j * colW, xc = x0 + colW / 2, m = merged[j];
    const lx = x0 + 6, lw = xc - 5 - lx, rx = xc + 5, rw = x0 + colW - 6 - rx;
    m.forEach((x, i) => {
      const y = yRow(i), hh = Math.max(1, rh - 1);
      if (x[0] > 0) { g.fillStyle = alpha(C.down, 0.07 + 0.55 * Math.min(1, x[0] / mx)); g.fillRect(lx, y + 0.5, lw, hh); }
      if (x[1] > 0) { g.fillStyle = alpha(C.up, 0.07 + 0.55 * Math.min(1, x[1] / mx)); g.fillRect(rx, y + 0.5, rw, hh); }
      if (rh >= 11) {
        g.textAlign = "right"; g.fillStyle = x[2] & 2 ? C.down : x[0] ? C.ink : C.muted; g.font = `${x[2] & 2 ? "700 " : ""}10px ${font}`;
        g.fillText((x[2] & 2 ? "▼" : "") + fpNum(x[0]), lx + lw - 3, y + rh / 2);
        g.textAlign = "left"; g.fillStyle = x[2] & 1 ? C.up : x[1] ? C.ink : C.muted; g.font = `${x[2] & 1 ? "700 " : ""}10px ${font}`;
        g.fillText(fpNum(x[1]) + (x[2] & 1 ? "▲" : ""), rx + 3, y + rh / 2);
      }
    });
    if (c.poc != null) { const i = Math.floor(Math.round(c.poc * 100) / rp); g.strokeStyle = C.amber; g.lineWidth = 2; g.strokeRect(lx, yRow(i) + 1, x0 + colW - 6 - lx, Math.max(2, rh - 2)); g.lineWidth = 1; }
    if (c.vah != null) { g.fillStyle = alpha(C.signal, 0.55); g.fillRect(x0 + colW - 3, yPx(c.vah), 2, Math.max(1, yPx(c.val) - yPx(c.vah))); }
    (c.stacked || []).forEach(([a, b, side]) => { g.fillStyle = side === "buy" ? C.up : C.down;
      g.fillRect(side === "buy" ? rx + rw - 2 : lx, yPx(b), 2, Math.max(2, yPx(a) - yPx(b))); });
    const up = c.c >= c.o, col = up ? C.up : C.down;
    g.strokeStyle = col; g.beginPath(); g.moveTo(xc + 0.5, yPx(c.h)); g.lineTo(xc + 0.5, yPx(c.l)); g.stroke();
    g.fillStyle = col; const yo = yPx(c.o), yc = yPx(c.c); g.fillRect(xc - 2, Math.min(yo, yc), 5, Math.max(1, Math.abs(yc - yo)));
    g.textAlign = "center"; g.font = `600 11px ${font}`; g.fillStyle = c.delta >= 0 ? C.up : C.down;
    g.fillText(`Δ ${c.delta >= 0 ? "+" : ""}${fpNum(c.delta)}`, xc, H - footH + 10);
    g.font = `10px ${font}`; g.fillStyle = C.muted;
    g.fillText(`${hm(c.t - 19800)} · ${fpNum(c.vol)}`, xc, H - footH + 25);
    g.strokeStyle = C.rule; g.beginPath(); g.moveTo(x0 + colW - 0.5, topH); g.lineTo(x0 + colW - 0.5, H - footH); g.stroke();
  });
  const ax = nVis * colW, step = Math.max(1, Math.ceil(16 / rh));
  g.fillStyle = C.muted; g.textAlign = "left"; g.font = `10px ${font}`;
  const dec = rp % 100 === 0 ? 0 : rp % 10 === 0 ? 1 : 2;          // 0.05 rows need two decimals on the axis
  const pxs = (v) => v.toLocaleString("en-IN", { minimumFractionDigits: dec, maximumFractionDigits: dec });
  for (let i = i1; i >= i0; i -= step) g.fillText(pxs(i * rp / 100), ax + 4, yRow(i) + rh / 2);
  const last = vis[vis.length - 1];
  if (last && FP.off === 0) { const y = yPx(last.c); g.setLineDash([3, 3]); g.strokeStyle = C.signal; g.beginPath(); g.moveTo(xoff, y); g.lineTo(ax, y); g.stroke(); g.setLineDash([]);
    g.fillStyle = C.signal; g.fillRect(ax, y - 8, axisW, 16); g.fillStyle = "#fff"; g.fillText(pxs(last.c), ax + 4, y); }
  if (k > 1) { g.fillStyle = C.muted; g.textAlign = "right"; g.fillText(`rows of ${rp / 100} (merged to fit)`, ax - 4, topH + 6); }
}

/* 2.36 Fortune chart: ranges for the forming candle and the next few, from the symbol's own history (testing) */
const FO = { chart: null, s: {}, lines: [], key: null, timer: null };
const FO_TFS = ["5m", "15m", "1H", "1D"];              // 2.40.1: Fortune draws its own market on the cascade timeframes
const FO_UP = "#2F6FDE", FO_DN = "#E07B00";           // predicted up = blue, predicted down = orange (never green / red)
function fortuneInit(tf) {
  clearTimeout(FO.timer);
  if (FO.chart) { try { FO.chart.remove(); } catch (_) {} }
  FO.tf = tf || LS.get("fo_tf", FO_TFS.includes(CH.tf) ? CH.tf : "5m");
  if (!FO_TFS.includes(FO.tf)) FO.tf = "5m";
  LS.set("fo_tf", FO.tf);
  FO.chart = null; FO.s = {}; FO.lines = []; FO.fitted = false; FO.key = `${CH.sym}|${FO.tf}`;
  document.querySelectorAll("[data-fotf]").forEach((b) => { b.setAttribute("aria-pressed", String(b.dataset.fotf === FO.tf)); b.onclick = () => fortuneInit(b.dataset.fotf); });
  const el = $("#fo-chart"); if (el) el.innerHTML = "";
  const loop = async () => {
    if (state.page !== "chart" || !$("#fo-chart") || FO.key !== `${CH.sym}|${FO.tf}`) return;
    let building = false;
    const key = FO.key;
    try { const d = await api(`/api/live/fortune/${encodeURIComponent(CH.sym)}?tf=${FO.tf}`); if (key !== FO.key) return; building = !!(d.next && d.next.status === "building"); fortuneDraw(d); }
    catch (e) { const el = $("#fo-side"); if (el) el.innerHTML = `<p class="muted small">${esc(e.message)}</p>`; }
    const running = L.snap && L.snap.status && L.snap.status.running;      // 2.38: redraw often while the candle forms
    FO.timer = setTimeout(loop, building ? 3000 : running ? (FO.refresh || 10) * 1000 : 300000);   // 2.39: soon while it learns
  };
  loop();
}
/* 2.40.1: Fortune's own market (live/nextcandle.py): every candle is what it predicted for that candle, after its first
   small candles closed (3 x 1m for 5m, 2 x 5m for 15m, 3 x 15m for 1H, 3 x 1H for 1D); blue = up, orange = down; the
   lighter one at the right edge is the candle forming now. No real candles on this chart (they are on the chart above). */
function nextCandleSide(d, nx) {
  if (!nx || !nx.cascade) return `<p class="muted">Fortune draws its own 5m, 15m, 1H and 1D market: pick one above.</p>`;
  const sub = esc(dayLabel(nx.from)), tf = esc(d.tf);
  if (nx.status === "building") return `<p style="margin:0"><b>Fortune ${tf}</b>: learning from ${esc(d.sym)}'s past ${tf} candles… (a few seconds)</p>`;
  if (nx.status === "error") return `<p class="muted" style="margin:0">Fortune ${tf}: ${esc(nx.error || "not available")}</p>`;
  const p = nx.now, b = nx.backtest || {};
  const dir = (x) => x.close >= x.open ? `<b class="fo-up">Up</b>` : `<b class="fo-dn">Down</b>`;
  const running = !!(L.snap && L.snap.status && L.snap.status.running);
  const pm_ = { "5m": 5, "15m": 15, "1H": 60 }[d.tf];
  const nowHTML = p ? `<p style="margin:0 0 6px">Candle forming now (${hm(p.time - 19800)}${pm_ ? `, closes <b>${hm(p.time - 19800 + pm_ * 60)}</b>` : ""}): ${dir(p)} · close ~<b>${fx(p.close)}</b> <span class="muted">(likely ${fx(p.close_lo)} – ${fx(p.close_hi)})</span> · ${p.p_green}% chance up</p>
      <p class="muted" style="margin:0 0 6px">Made after ${p.k} of ${p.n_sub} closed ${sub} candles, from the ${p.similar} most similar past moments. It updates with every ${sub} candle.</p>`
    : `<p class="muted" style="margin:0 0 6px">${running ? `The next ${tf} candle appears after ${nx.after} of its ${sub} candles close.` : "Market closed: the next one comes after the open. On the chart: what it predicted before."}</p>`;
  const honest = b.calls ? `<p class="small" style="margin:0 0 6px">How good: on ${b.test_days} days it never saw it called up / down right <b>${b.hit_pct}%</b> of the time; the plain rule "the candle keeps the colour it has so far" was right <b>${b.mom_pct}%</b>. ${b.edge ? "So it adds a real edge." : "So far it adds nothing beyond what the chart already shows."}</p>` : "";
  return `<div class="fo-next"><p style="margin:0 0 6px"><b>Fortune ${tf}</b> <span class="muted">· each candle predicted after ${nx.after} closed ${sub} candles</span></p>${nowHTML}${honest}
    <p class="small muted" style="margin:0"><span class="fo-up">■</span> blue = it expected the candle to close up · <span class="fo-dn">■</span> orange = to close down · the lighter one at the right edge = the candle forming now${LS.get("fo_real", false) ? " · grey line = the real close" : ""}.</p>
    <details class="small muted" style="margin:6px 0 0"><summary>Facts it uses</summary>${(nx.factors || []).map(esc).join(", ")}${nx.market_ref ? ` (market = ${esc(nx.market_ref)})` : ""}. Recorded with every prediction for a later test: ${(nx.recorded || []).map(esc).join(", ")}.</details></div>`;
}
function nextCandleReport(nx) {
  if (!nx || !nx.cascade || nx.status !== "ready") return "";
  const b = nx.backtest || {}, lv = nx.live || {}, td = nx.today || {};
  const col = (x) => !x || !x.n ? `<td class="muted">–</td><td class="muted">–</td><td class="muted">–</td><td class="muted">–</td>`
    : `<td class="r">${x.calls ? `<b>${x.hit_pct}%</b> <small class="muted">of ${x.calls}</small>` : "–"}</td><td class="r">${x.mom_pct != null ? x.mom_pct + "%" : "–"}</td>
       <td class="r">${x.skill_pct != null ? `${x.skill_pct >= 0 ? "+" : ""}${x.skill_pct}%` : "–"}</td><td class="r">${x.in68_pct != null ? x.in68_pct + "%" : "–"}</td>`;
  const rec = (nx.recent || []).slice(0, 10).map((r) => { const a = r.actual || {}, p = r.pred || {};
    return `<tr><td>${new Date((r.time - 19800) * 1000).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false })}</td>
      <td class="r">${r.k}/${p.n_sub}</td><td class="r">${fx(p.close)} <small class="muted">${p.p_green}% green</small></td><td class="r">${fx(a.close)} <small class="${a.close > a.open ? "up" : "down"}">${a.close > a.open ? "green" : "red"}</small></td>
      <td>${r.right == null ? `<span class="muted small">no call</span>` : r.right ? `<span class="pill p-up">Right</span>` : `<span class="pill p-down">Wrong</span>`} ${r.in68 ? `<small class="muted">in box</small>` : `<small class="down">outside box</small>`}</td></tr>`; }).join("");
  return `<div class="fo-report"><h3 style="margin:10px 0 4px">Smart report <span class="muted small">next ${esc(nx.tf)} candle after ${nx.after} × ${esc(dayLabel(nx.from))}</span></h3>
    <ul class="plain small" style="margin:0 0 8px">${(nx.report || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    <div class="table-wrap"><table class="mini"><thead><tr><th></th><th class="r">Colour right</th><th class="r">"Keeps its colour"</th><th class="r">Close vs "stays put"</th><th class="r">Close in 68% box</th></tr></thead><tbody>
      <tr><td>Days it never saw <small class="muted">(${b.test_days || 0})</small></td>${col(b)}</tr><tr><td>Live, all days</td>${col(lv)}</tr><tr><td>Live, today</td>${col(td)}</tr></tbody></table></div>
    ${rec ? `<details><summary class="small muted">Latest graded predictions</summary><div class="table-wrap"><table class="mini"><thead><tr><th>Candle</th><th class="r">At</th><th class="r">Predicted</th><th class="r">Real</th><th></th></tr></thead><tbody>${rec}</tbody></table></div></details>` : ""}
    <p class="small muted" style="margin:4px 0 0">"Keeps its colour" = the plain rule that the candle ends the colour it has so far: the bar the model must beat. Pool: ${(nx.pool || 0).toLocaleString("en-IN")} past moments from ${(nx.history_rows || 0).toLocaleString("en-IN")} ${esc(dayLabel(nx.from))} bars. Information only: never a signal.</p></div>`;
}
/* 2.41 candle forecast (live/candlecast.py): for the candle forming now, its colour with a strength (PAKKA = the strength
   from which calls were 90% right on validation days; the numbers shown are from holdout days it never saw), its shape,
   multi-candle patterns, a 90% close zone and the most similar past charts, next to the plain rule "it keeps its colour". */
const CAST_PAT = { engulfing: "Engulfing", harami: "Harami", inside_bar: "Inside bar", outside_bar: "Outside bar", star: "Morning / evening star",
  tweezer: "Tweezer", pin_bar: "Pin bar", hammer: "Hammer / shooting star" };
function castSide(c, d) {
  if (!c || !c.on) return "";
  const head = `<p style="margin:0 0 4px"><b>Candle forecast</b> <span class="pill p-amber">trial</span></p>`;
  if (c.status === "symbol") return `<div class="fo-cast">${head}<p class="muted small" style="margin:0">${esc(c.message || "")}</p></div>`;
  if (c.status !== "ready") return `<div class="fo-cast">${head}<p class="muted small" style="margin:0">${c.training || c.status === "training"
    ? "Learning from the index's 1-minute history in the background (about 15 minutes, the first time only)…" : c.status === "error" ? esc(c.error || "Not available.") : "Starts learning in a moment…"}</p></div>`;
  const p = c.now, rep = c.report || {};
  const running = !!(L.snap && L.snap.status && L.snap.status.running);
  if (!p) return `<div class="fo-cast">${head}<p class="muted small" style="margin:0">${running ? `Starts when the first ${esc(rep.from || "")} candle of the next ${esc(d.tf)} candle closes.`
    : "Market closed: the forecast starts with the first candle after the open. How good it was: in the table under the chart."}</p></div>`;
  const st = (rep.stages || []).find((s) => s.k === p.k) || {};
  const arrow = p.dir === "up" ? `<b class="fo-up">▲ Up (green)</b>` : `<b class="fo-dn">▼ Down (red)</b>`;
  const badge = p.pakka ? `<span class="pill p-up">PAKKA</span>` : `<span class="pill">Watching</span>`;
  const band = p.band ? `At this strength, unseen days were right <b>${p.band.right}%</b> (${(p.band.n || 0).toLocaleString("en-IN")} candles).` : "";
  const pk = st.bar != null ? `PAKKA from ${Math.round(st.bar * 100)}%: ${st.right}% right on ${st.cover}% of candles.` : "No 90% level at this stage.";
  const simple = p.simple == null ? "" : p.agrees ? `The plain rule (it keeps the colour it has so far) says the same.`
    : `<b class="down">Against the plain rule</b>: such calls were right ${st.flips_right != null ? st.flips_right + "%" : "–"} (${st.flips || 0} on unseen days).`;
  const shape = (p.shape || []).map((x) => `${esc(x.name)} <b>${x.pct}%</b>`).join(" · ");
  const pats = (p.patterns || []).map((x) => `<span class="pill">${esc(x.name)}</span> <small class="muted">${x.hold != null ? `${x.hold}% right when called` : ""}${x.already ? " · already formed" : ""}</small>`).join(" ");
  const when = (t) => new Date((t - 19800) * 1000).toLocaleString("en-IN", { day: "numeric", month: "short", year: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });
  const sim = p.similar ? `${p.similar.n} most similar charts since ${esc((rep.first_day || "").slice(0, 4))}: <b>${p.similar.green_pct}% ended green</b>, close ~${fx(p.similar.close)} (${p.similar.agrees ? "agree" : "disagree"}).`
    + ((p.similar.closest || []).length ? ` Closest: ${p.similar.closest.map((x) => `${x.sym ? esc(x.sym) + " " : ""}${when(x.time)} <span class="${x.green ? "up" : "down"}">${x.green ? "green" : "red"}</span>`).join(", ")}.` : "") : "";
  return `<div class="fo-cast">${head}
    <p style="margin:0 0 4px">${badge} ${arrow} · strength <b>${p.strength}%</b> <span class="muted small">after ${p.k} of ${p.n_sub} ${esc(rep.from || "")} candles</span></p>
    <p class="small" style="margin:0 0 4px">${band} ${pk}</p>
    ${simple ? `<p class="small muted" style="margin:0 0 4px">${simple}</p>` : ""}
    ${shape ? `<p class="small" style="margin:0 0 4px">Shape: ${shape} <span class="muted">(so far: ${esc(p.shape_so_far || "")})</span></p>` : ""}
    ${pats ? `<p class="small" style="margin:0 0 4px">Pattern: ${pats}</p>` : ""}
    ${p.zone ? `<p class="small" style="margin:0 0 4px">90% close zone <b>${fx(p.zone[0])} – ${fx(p.zone[1])}</b></p>` : ""}
    ${sim ? `<p class="small muted" style="margin:0">${sim}</p>` : ""}</div>`;
}
function castReport(c) {
  if (!c || c.status !== "ready" || !c.report) return "";
  const r = c.report, lv = {};
  (c.live || []).forEach((x) => { lv[x.k] = x; });
  const pc = (v) => v == null ? "–" : `${v}%`;
  const rows = (r.stages || []).map((s) => { const l = lv[s.k];
    const pats = Object.entries(s.patterns || {}).filter(([, v]) => v.bar != null && (v.calls || 0) >= 20).map(([k, v]) => `${esc(CAST_PAT[k] || k)} ${pc(v.right)}`).join(", ");
    return `<tr><td>${esc(s.label)}</td><td class="r">${s.bar != null ? `<b>${pc(s.right)}</b> <small class="muted">on ${pc(s.cover)}</small>` : "–"}</td><td class="r">${s.bar != null ? pc(s.simple_same) : "–"}</td>
      <td class="r">${pc(s.all_right)} <small class="muted">vs ${pc(s.simple_all)}</small></td><td class="r">${s.shape ? `${pc(s.shape.all_right)} <small class="muted">vs ${pc(s.shape.plain_all)}</small>` : "–"}</td>
      <td class="r">${pc((s.zone || {}).held)}</td><td class="small">${pats || "–"}</td>
      <td class="r">${l && l.calls ? `<b>${pc(l.right)}</b> <small class="muted">of ${l.calls} · plain ${pc(l.simple_same)}</small>` : l ? `<small class="muted">${l.n} graded</small>` : "–"}</td></tr>`; }).join("");
  return `<div class="fo-report"><h3 style="margin:12px 0 4px">Candle forecast: how good <span class="pill p-amber">trial</span></h3>
    <p class="small muted" style="margin:0 0 6px">Learned from ${esc(r.first_day || "")} → ${esc(r.train_to || "")}; every number here is from the ${r.hold_days || 0} days after ${esc(r.hold_from || "")} that no model or level ever saw. Counted only for calls made before the candle closed.</p>
    <div class="table-wrap"><table class="mini"><thead><tr><th>Stage</th><th class="r">PAKKA right <small>(share of candles)</small></th><th class="r">Plain rule, same candles</th><th class="r">Every candle vs plain</th>
      <th class="r">Shape right vs "so far"</th><th class="r">90% zone held</th><th>Patterns: right when called</th><th class="r">Live PAKKA</th></tr></thead><tbody>${rows}</tbody></table></div>
    <p class="small muted" style="margin:4px 0 0">PAKKA = the strength from which calls were 90% right on validation days (patterns too: shown when they reached 90% there; the number is what they did on the unseen days). Plain rule = the candle ends the colour it has so far: where both columns match, the chart already showed it; the edge is the gap between them. Information only: never a signal.</p></div>`;
}
function fortuneDraw(d) {
  const el = $("#fo-chart"), side = $("#fo-side"), rep = $("#fo-report");
  if (!el || !side) return;
  FO.last = d; FO.refresh = d.refresh_s || 10;
  const nx = d.next || {};
  side.innerHTML = castSide(nx.cast, d) + nextCandleSide(d, nx);
  if (rep) rep.innerHTML = nextCandleReport(nx) + castReport(nx.cast);
  if (!nx.cascade || nx.status !== "ready") { if (!FO.chart) el.innerHTML = `<p class="muted small" style="padding:12px">${nx.status === "building" ? "Fortune is reading the history…" : ""}</p>`; return; }
  const LW = window.LightweightCharts;
  if (!LW) return;
  const showReal = LS.get("fo_real", false);
  const rb = $("#fo-real"); if (rb) { rb.checked = showReal; rb.onchange = () => { LS.set("fo_real", rb.checked); if (FO.last) fortuneDraw(FO.last); }; }
  if (!FO.chart) {
    el.innerHTML = "";
    FO.chart = LW.createChart(el, lwOpts({ timeScale: { timeVisible: FO.tf !== "1D", secondsVisible: false, rightOffset: 3 } }));
    FO.s.r = FO.chart.addSeries(LW.LineSeries, { color: alpha(C.muted, .8), lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
    FO.s.p = FO.chart.addSeries(LW.CandlestickSeries, { upColor: FO_UP, downColor: FO_DN, borderVisible: false, wickUpColor: FO_UP, wickDownColor: FO_DN,
      priceLineVisible: false, lastValueVisible: true });
    FO.mk = LW.createSeriesMarkers ? LW.createSeriesMarkers(FO.s.p, []) : null;
  }
  const all = (nx.past || []).concat(nx.now ? [{ ...nx.now, now: true }] : []).sort((a, b) => a.time - b.time);
  const preds = all.filter((x, i) => i === all.length - 1 || x.time !== all[i + 1].time).slice(-200);
  FO.s.p.setData(preds.map((x) => x.now
    ? { time: x.time, open: x.open, high: x.high, low: x.low, close: x.close, color: x.close >= x.open ? "rgba(47,111,222,.45)" : "rgba(224,123,0,.45)",
        wickColor: x.close >= x.open ? "rgba(47,111,222,.6)" : "rgba(224,123,0,.6)", borderColor: x.close >= x.open ? FO_UP : FO_DN }
    : { time: x.time, open: x.open, high: x.high, low: x.low, close: x.close }));
  FO.s.r.setData(showReal ? preds.filter((x) => x.actual_close != null).map((x) => ({ time: x.time, value: x.actual_close })) : []);
  FO.lines.forEach((pl) => { try { FO.s.p.removePriceLine(pl); } catch (_) {} });
  FO.lines = [];
  if (nx.now) ["close_hi", "close_lo"].forEach((k) => FO.lines.push(FO.s.p.createPriceLine({ price: nx.now[k], color: C.muted, lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "likely close" })));
  const cn = nx.cast && nx.cast.now, onBar = cn && nx.now && cn.time === nx.now.time;       // 2.41: the forecast on the forming candle
  if (onBar && cn.zone) cn.zone.forEach((v) => FO.lines.push(FO.s.p.createPriceLine({ price: v, color: C.dim, lineWidth: 1, lineStyle: 1, axisLabelVisible: false, title: "90%" })));
  // 2.69 (Mandeep: "candle par time bhi batao"): the forming candle shows when it started and the time it closes
  const foMin = { "5m": 5, "15m": 15, "1H": 60 }[FO.tf], foHm = (t) => { const z = new Date(t * 1000); return `${z.getUTCHours()}:${String(z.getUTCMinutes()).padStart(2, "0")}`; };
  const spanTxt = nx.now && foMin ? `${foHm(nx.now.time)}→${foHm(nx.now.time + foMin * 60)}` : "";
  const mks = onBar ? [{ time: cn.time, position: cn.dir === "up" ? "aboveBar" : "belowBar", color: cn.dir === "up" ? FO_UP : FO_DN,
    shape: cn.dir === "up" ? "arrowUp" : "arrowDown", text: `${cn.pakka ? "PAKKA " : ""}${Math.round(cn.strength)}%${spanTxt ? ` · ${spanTxt}` : ""}` }] : [];
  if (!onBar && spanTxt) mks.push({ time: nx.now.time, position: "aboveBar", color: C.muted, shape: "circle", size: 0.6, text: spanTxt });
  FO.span = spanTxt;
  if (FO.mk) FO.mk.setMarkers(mks);
  if (!FO.fitted && preds.length) { FO.chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, preds.length - 40), to: preds.length + 2 }); FO.fitted = true; }
}

/* scroll-back: near the left edge, load the bars before the first one and keep the view where it was */
async function loadOlder() {
  if (CH.loading || !CH.more || !CH.bars.length) return;
  CH.loading = true;
  try {
    const r = await api(`/api/live/candles/${encodeURIComponent(CH.sym)}?tf=${CH.tf}&before=${CH.bars[0].time - 19800}`);
    const old = r.candles.filter((c) => c.time < CH.bars[0].time);
    if (old.length) {
      const range = CH.chart.timeScale().getVisibleLogicalRange();
      CH.bars = old.concat(CH.bars); CH.vol = r.volume.filter((v) => v.time < CH.vol[0].time).concat(CH.vol);
      drawBars(false);
      if (range) CH.chart.timeScale().setVisibleLogicalRange({ from: range.from + old.length, to: range.to + old.length });
    }
    CH.more = r.more && old.length > 0;
  } catch (_) { CH.more = false; }
  CH.loading = false;
}


/* ---------------- all timeframes (live/mtf.py): 1W / 1D / 4H / 1H / 15m / 5m, markings, higher-timeframe levels,
   confluence, trend strip, strategy overlays (apply / remove), and (2.70) each timeframe's MindGame scene beside it */
const MTF_TFS = ["5m", "15m", "1H", "4H", "1D", "1W"];  // small to large (2.70: 4H replaces 75m, 1W added)
const MTF_LAYERS = [["own", "Levels of each timeframe"], ["htf", "Higher-timeframe levels on lower charts"], ["conf", "Confluence zones"],
  ["ind", "Moving averages, VWAP, Supertrend"], ["marks", "Swings and patterns"]];
const mtfOn = (k) => LS.get("mtf_" + k, k !== "htf" ? true : true);
const MTF_COL = { "1W": C.dark ? "#7FA3E0" : "#1B3A6B", "1D": C.signal, "4H": C.amber, "1H": "#B04ACF", "15m": "#0F7C8C", "5m": C.muted };
const MTF_SER = { ema20: C.signal, ema50: C.amber, ema200: C.muted, vwap: "#0F7C8C", u1: "rgba(15,124,140,.35)", d1: "rgba(15,124,140,.35)",
  ema9: C.up, ema21: C.down, st_up: C.up, st_dn: C.down };
const MT = { charts: {}, data: null, ov: null, timer: null };

async function mtfInit() {
  Object.values(MT.charts).forEach((c) => { try { c.chart.remove(); } catch (_) {} });
  MT.charts = {}; MT.ov = null; CH.overlayMarks = null; clearTimeout(MT.timer);
  const sel = $("#mtf-ov");
  try { const r = await api(`/api/live/mtf/${encodeURIComponent(CH.sym)}/overlays`);
    sel.innerHTML = `<option value="">Choose…</option>` + r.overlays.map((o) => `<option value="${esc(o.id)}">${esc(o.name)}</option>`).join("");
    const keep = LS.get("mtf_ov_sel", ""); if (keep && r.overlays.some((o) => o.id === keep)) sel.value = keep; } catch (_) {}
  sel.onchange = () => LS.set("mtf_ov_sel", sel.value);
  const dsel = $("#mtf-days"); if (dsel) { dsel.value = String(LS.get("mtf_days", 10)); dsel.onchange = () => LS.set("mtf_days", Number(dsel.value)); }
  main.querySelectorAll("[data-mtf]").forEach((c) => c.onchange = () => { LS.set("mtf_" + c.dataset.mtf, c.checked); drawMTF(MT.data); });
  $("#mtf-apply").onclick = () => applyOverlay();
  $("#mtf-remove").onclick = () => { MT.ov = null; CH.overlayMarks = null; $("#mtf-ovres").innerHTML = ""; $("#mtf-remove").disabled = true; drawMTF(MT.data); if (CH.data) drawChart(CH.data, false); };
  const loop = async () => {
    if (state.page !== "chart" || !$("#mtf-grid")) return;
    try { MT.data = await api(`/api/live/mtf/${encodeURIComponent(CH.sym)}`); drawMTF(MT.data); }
    catch (e) { const g = $("#mtf-conf"); if (g) g.innerHTML = `<p class="small muted">${esc(e.message)}</p>`; }
    candlesNow(CH.sym);
    MT.timer = setTimeout(loop, 60000);                      // higher timeframes: refresh as candles close
  };
  loop();
  mindLoop();
}

/* ---------------- MindGame (2.70, live/mindgame.py): the buyer / seller scene as activity, on trial.
   Main chart: 1m / 3m / 5m and one short combined message (AI when ready, else the system's); each timeframe chart
   below shows only its own scene. */
const mindSide = (s) => s > 0 ? `<span class="up">▲</span>` : s < 0 ? `<span class="down">▼</span>` : `<span class="muted">●</span>`;
const mindWho = (c) => c === "buyers" ? "Buyers" : c === "sellers" ? "Sellers" : "Balanced";
function mindRec(it) {
  const r = it.record, k = it.check;
  const live = r && r.n ? `live ${r.right_pct}% right of ${r.n}${r.status === "trusted" ? " · trusted" : ""}${r.inverse ? ` · <b class="down">the opposite was right ${r.inverse_pct}%</b> (grading only)` : ""}` : "live record starts";
  const chk = k ? ` · 5-yr check <span class="${k.right_pct >= 52 ? "up" : k.right_pct <= 45 ? "down" : ""}">${k.right_pct}%</span> of ${Number(k.n).toLocaleString("en-IN")}` : "";
  return ` <span class="small muted" title="Right = price went a typical candle its way first. A coin flip scores about 50%.${r && r.n ? ` Live: ${r.right} right, ${r.wrong} wrong, ${r.flat} flat.` : ""}">· ${live}${chk}</span>`;
}
function mindTf(r, max) {
  if (!r || r.empty) return `<p class="small muted" style="margin:2px 0 0">${esc((r && r.empty) || "Loading…")}</p>`;
  const its = (r.items || []).slice(0, max || 4);
  return `<div class="mind-head"><span class="pill ${r.control === "buyers" ? "p-up" : r.control === "sellers" ? "p-down" : ""}">${mindWho(r.control)}</span> <span class="small">${esc(r.phase)}</span>${r.forming ? ` <span class="small muted">(candle still forming)</span>` : ""}</div>
    ${its.length ? `<ul class="plain small mind-items">${its.map((it) => `<li>${mindSide(it.side)} <b>${esc(it.now)}</b><br><span class="muted">→ ${esc(it.next)}</span>${it.side ? mindRec(it) : ""}</li>`).join("")}</ul>`
      : `<p class="small muted" style="margin:4px 0 0">No buyer / seller behaviour stands out right now.</p>`}`;
}
/* 3.23 Market read: every direction read side by side (live/marketread.py); information only */
function mreadHtml(v, compact) {
  const S = { up: ["▲ up", "p-up"], down: ["▼ down", "p-down"], none: ["no view", ""] };
  const pill = (x) => `<span class="pill ${(S[x] || S.none)[1]}">${(S[x] || S.none)[0]}</span>`;
  const cls = v.conflict ? "" : (v.count || {}).up ? "up" : (v.count || {}).down ? "down" : "muted";
  const head = `<p style="margin:0 0 6px"><b class="${cls}"${v.conflict ? ' style="color:var(--amber)"' : ""}>${esc(v.summary)}</b> <span class="small muted">${esc(v.at || "")}</span></p>`;
  if (compact) return head;
  return head + `<ul class="plain small" style="margin:0">${(v.reads || []).map((r) => `<li style="margin:0 0 6px">${pill(r.says)} <b>${esc(r.name)}</b>${r.of && r.of !== v.sym ? ` <span class="muted">(${esc(r.of)})</span>` : ""}
      <span class="muted">· ${esc(r.horizon)}</span>${r.strength != null && r.says !== "none" ? ` <span class="muted">· strength ${r.strength}</span>` : ""}<br>
      ${esc(r.detail || "")}<br><span class="muted">${r.trusted ? "✓ trusted · " : ""}${esc(r.record || "")}</span></li>`).join("")}</ul>
    <p class="note" style="margin:4px 0 0">${esc(v.note || "")}</p>`;
}

async function mindLoop() {
  clearTimeout(CH.mindTimer);
  if (state.page !== "chart" || !$("#ch-mind")) return;
  const sym = CH.sym;
  try { const v = await api(`/api/live/mind/${encodeURIComponent(sym)}`); if ($("#ch-mind") && sym === CH.sym) drawMind(v); }
  catch (e) { const el = $("#ch-mind"); if (el) el.innerHTML = `<p class="small muted">${esc(e.message)}</p>`; }
  try { const v = await api(`/api/live/market_read/${encodeURIComponent(sym)}`); const el = $("#ch-mread"); if (el && sym === CH.sym) el.innerHTML = mreadHtml(v, false); }
  catch (e) { const el = $("#ch-mread"); if (el) el.innerHTML = `<p class="small muted">${esc(e.message)}</p>`; }
  CH.mindTimer = setTimeout(mindLoop, 20000);
}
function drawMind(v) {
  const el = $("#ch-mind"); if (!el) return;
  const c = v.combined || {};
  const col = c.lean === "buyers" ? "up" : c.lean === "sellers" ? "down" : "";
  const big = MTF_TFS.filter((tf) => (v.big || {})[tf]).map((tf) => v.big[tf]);
  el.innerHTML = `<div class="mind-msg"><div class="small muted">${v.by === "ai" ? "AI summary" : "System summary"} · <b class="${col}">${c.lean === "buyers" ? "buyers have the edge" : c.lean === "sellers" ? "sellers have the edge" : "no side has the edge"} (${(c.bias || 0) > 0 ? "+" : ""}${c.bias || 0})</b></div>
      <ul class="plain small">${(v.message || []).map((l) => `<li>${esc(String(l).replace(/^\s*[-•*]\s*/, ""))}</li>`).join("")}</ul></div>
    ${["1m", "3m", "5m"].map((tf) => `<div class="mind-tf"><b>${tf}</b> ${mindTf((v.reads || {})[tf], 3)}</div>`).join("")}
    ${big.length ? `<p class="small" style="margin:6px 0 0"><b>Bigger picture:</b> ${big.map((r) => `${r.tf} <span class="${r.control === "buyers" ? "up" : r.control === "sellers" ? "down" : "muted"}">${esc(mindWho(r.control))}</span>`).join(" · ")}</p>` : ""}
    <p class="small muted" style="margin:4px 0 0">${esc(v.note || "")}</p>`;
}
function mtfSide(tf, p, d) {
  const el = $("#mtf-s-" + tf); if (!el) return;
  const rep = (((d.report || {}).per_tf) || []).find((x) => x.tf === tf);
  const wk = tf === "1W" ? (p.levels || []).filter((l) => ["ath", "52w", "zone_w"].includes(l.group)) : [];
  el.innerHTML = `<h3>${tf} scene <span class="muted small">this timeframe only</span></h3>${mindTf(p.mind, 5)}
    ${rep ? `<p class="small" style="margin:8px 0 0"><b>Trend</b> <span class="${rep.trend === "up" ? "up" : rep.trend === "down" ? "down" : "muted"}">${rep.trend === "up" ? "▲ up" : rep.trend === "down" ? "▼ down" : "▬ sideways"}</span> · RSI ${Math.round(rep.rsi)} <span class="muted">(${esc(rep.momentum)})</span>${rep.structure ? ` · ${esc(rep.structure)}` : ""}
      ${rep.res ? `<br><span class="muted">Resistance</span> ${fx(rep.res.price)} <span class="muted">${esc(rep.res.name)}</span>` : ""}${rep.sup ? `<br><span class="muted">Support</span> ${fx(rep.sup.price)} <span class="muted">${esc(rep.sup.name)}</span>` : ""}</p>` : ""}
    ${wk.length ? `<p class="small" style="margin:8px 0 0"><b>Long-term levels</b>${wk.map((l) => `<br>${esc(l.name)} <b>${fx(l.price)}</b>`).join("")}</p>` : ""}`;
}

/* one read of all five timeframes (live/mtf.py report): verdict, each timeframe small to large, what to watch */
/* 2.31: the latest closed candle's patterns on every timeframe, and how the forming one looks so far (not a signal) */
async function candlesNow(sym) {
  const el = $("#ch-cdl"); if (!el) return;
  let v; try { v = await api(`/api/live/candles_now/${encodeURIComponent(sym)}`); } catch (e) { el.innerHTML = `<p class="small muted">${esc(e.message)}</p>`; return; }
  if (!$("#ch-cdl")) return;
  const pat = (xs) => (xs || []).length ? xs.map((x) => `<span class="${x.d > 0 && !["doji", "inside_bar", "nr7"].includes(x.pattern) ? "up" : x.d < 0 ? "down" : "muted"}">${esc(x.name)}${x.d > 0 && !["doji", "inside_bar", "nr7"].includes(x.pattern) ? " ▲" : x.d < 0 ? " ▼" : ""}</span>`).join(", ") : `<span class="muted">none</span>`;
  el.innerHTML = (v.rows || []).length ? `<table class="mini"><tbody>${v.rows.map((r) => `<tr><td><b>${esc(r.tf)}</b></td><td class="small">Last: ${pat(r.last)}${r.forming ? `<br><span class="muted">Forming (${r.mins_left} min left): </span>${pat(r.forming)}` : ""}</td></tr>`).join("")}</tbody></table>
    <p class="small muted" style="margin:6px 0 0">${esc(v.note || "")} Every pattern is recorded and paper-tested on the test bench; none is an alert until its record earns it.</p>`
    : `<p class="small muted">${esc(v.note || "Starts with the live scanner.")}</p>`;
}

function mtfReport(r) {
  const el = $("#ch-mtfread"); if (!el) return;
  if (!r || !r.verdict) { el.innerHTML = `<p class="muted small">${esc((r && r.error) || "Builds when the timeframes have loaded.")}</p>`; return; }
  const col = r.bias >= 25 ? "up" : r.bias <= -25 ? "down" : "";
  el.innerHTML = `<p style="margin:0 0 6px"><b class="${col}">${esc(r.verdict)}</b> <span class="pill ${col === "up" ? "p-up" : col === "down" ? "p-down" : ""}" title="Weighted by timeframe: daily counts most">bias ${r.bias > 0 ? "+" : ""}${r.bias}</span></p>
    <ul class="plain small">${(r.per_tf || []).map((x, i) => `<li><b>${esc(x.tf)}</b> <span class="${x.trend === "up" ? "up" : x.trend === "down" ? "down" : "muted"}">${x.trend === "up" ? "▲ up" : x.trend === "down" ? "▼ down" : "▬ sideways"}</span> · RSI ${Math.round(x.rsi)} <span class="muted">(${esc(x.momentum)})</span>${x.structure ? ` · ${esc(x.structure)}` : ""}
      ${x.res || x.sup ? `<br><span class="muted">${x.res ? `R ${fx(x.res.price)} ${esc(x.res.name)}` : ""}${x.res && x.sup ? " · " : ""}${x.sup ? `S ${fx(x.sup.price)} ${esc(x.sup.name)}` : ""}</span>` : ""}</li>`).join("")}</ul>
    ${(r.watch || []).length ? `<p class="small" style="margin:6px 0 0"><b>Watch:</b> ${r.watch.map(esc).join(" ")}</p>` : ""}
    <p class="muted small" style="margin:4px 0 0">${esc(r.note || "")}</p>`;
}

function mtfChart(tf) {
  if (MT.charts[tf]) return MT.charts[tf];
  const el = $("#mtf-" + tf); if (!el || !window.LightweightCharts) return null;
  const LW = window.LightweightCharts;
  const chart = LW.createChart(el, lwOpts({ timeScale: { timeVisible: tf !== "1D" && tf !== "1W", secondsVisible: false, rightOffset: 4 } }));
  const candle = chart.addSeries(LW.CandlestickSeries, { upColor: C.up, downColor: C.down, borderVisible: false, wickUpColor: C.up, wickDownColor: C.down });
  MT.charts[tf] = { chart, candle, lines: {}, plines: [], markers: LW.createSeriesMarkers(candle, []), first: true };
  return MT.charts[tf];
}

function drawMTF(d) {
  if (!d || !$("#mtf-grid")) return;
  const LW = window.LightweightCharts;
  mtfReport(d.report);
  $("#mtf-trend").innerHTML = `${(d.trend || []).slice().sort((a, b) => MTF_TFS.indexOf(a.tf) - MTF_TFS.indexOf(b.tf)).map((t) => `<span class="pill ${t.trend === "up" ? "p-up" : t.trend === "down" ? "p-down" : ""}" title="${esc(t.structure || "")}">${t.tf} ${t.trend === "up" ? "▲" : t.trend === "down" ? "▼" : "▬"}</span>`).join(" ")}
    ${d.summary ? `<b style="margin-left:6px">${esc(d.summary)}</b>${d.aligned ? ` <span class="pill p-amber">all aligned</span>` : ""}` : ""}`;
  const conf = mtfOn("conf") ? (d.confluence || []) : [];
  MTF_TFS.forEach((tf) => {
    const p = (d.panels || {})[tf]; const head = $("#mtf-h-" + tf);
    if (!p) return;
    try { mtfSide(tf, p, d); } catch (_) {}
    if (head) head.innerHTML = `<b>${tf}</b> <span class="small muted">${esc(p.label)}</span> ${p.trend ? `<span class="pill ${p.trend === "up" ? "p-up" : p.trend === "down" ? "p-down" : ""}">${p.trend}</span>` : ""}${p.structure ? ` <span class="small muted">${esc(p.structure)}</span>` : ""}${p.empty ? ` <span class="small down">${esc(p.empty)}</span>` : ""}${(p.failed || []).length ? ` <span class="small muted" title="${esc(p.failed.join("; "))}">· ${p.failed.length} layer(s) skipped</span>` : ""}`;
    const C = mtfChart(tf); if (!C || !p.candles.length) return;
    C.candle.setData(p.candles);
    const want = mtfOn("ind") ? p.series || {} : {};
    Object.keys(C.lines).forEach((k) => { if (!want[k]) { C.chart.removeSeries(C.lines[k]); delete C.lines[k]; } });
    Object.entries(want).forEach(([k, pts]) => {
      if (!C.lines[k]) C.lines[k] = C.chart.addSeries(LW.LineSeries, { color: MTF_SER[k] || C.muted, lineWidth: k.startsWith("u") || k.startsWith("d") ? 1 : 2, lineStyle: k === "u1" || k === "d1" ? 2 : 0, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
      C.lines[k].setData(pts);
    });
    C.plines.forEach((pl) => C.candle.removePriceLine(pl)); C.plines = [];
    const add = (price, color, style, width, title) => C.plines.push(C.candle.createPriceLine({ price, color, lineWidth: width, lineStyle: style, axisLabelVisible: true, title }));
    // less clutter: only levels near the price, nearest first; a confluence zone replaces the levels inside it
    const spot = d.spot || p.last, near = { "1W": 0.2, "1D": 0.08, "4H": 0.05, "1H": 0.04, "15m": 0.025, "5m": 0.015 }[tf] * spot;
    const zones = conf.filter((z) => Math.abs(z.mid - spot) <= near).slice(0, 3);
    const inZone = (x) => zones.some((z) => x >= z.lo - spot * 0.0005 && x <= z.hi + spot * 0.0005);
    const pick = (arr, n) => arr.filter((l) => Math.abs(l.price - spot) <= near && !inZone(l.price)).sort((a, b) => Math.abs(a.price - spot) - Math.abs(b.price - spot)).slice(0, n);
    if (mtfOn("own")) pick(p.levels || [], 6).forEach((l) => add(l.price, MTF_COL[tf], l.group === "swing" ? 1 : 0, 1, l.name));
    if (mtfOn("htf")) pick(p.htf_levels || [], 5).forEach((l) => add(l.price, MTF_COL[l.tf] || C.muted, 2, 1, l.name));
    zones.forEach((z) => add(z.mid, "rgba(224,123,0,.6)", 0, 3, `Zone ×${z.strength}`));
    let mk = mtfOn("marks") ? (p.markers || []).slice() : [];
    if (MT.ov && tf === "5m") mk = mk.concat(MT.ov.marks);
    if (MT.ov && tf === "5m" && MT.ov.last) { add(MT.ov.last.stop, C.down, 2, 1, "Test stop"); add(MT.ov.last.target, C.up, 2, 1, "Test target"); }
    mk.sort((a, b) => a.time - b.time);
    C.markers.setMarkers(mk);
    if (C.first) {                          // each timeframe opens at its own zoom: small ones close in, big ones wide
      const n = p.candles.length, want = { "5m": 100, "15m": 90, "1H": 90, "4H": 80, "1D": 120, "1W": 160 }[tf] || 100;
      C.chart.timeScale().setVisibleLogicalRange({ from: Math.max(-2, n - want), to: n + 3 }); C.first = false; }
  });
  $("#mtf-conf").innerHTML = (d.confluence || []).length
    ? `<table class="mini"><thead><tr><th>Zone</th><th class="r">From price</th><th>Timeframes</th><th>Levels</th></tr></thead><tbody>${d.confluence.map((z) => `<tr><td><b>${fk(z.lo)}${z.hi !== z.lo ? "–" + fk(z.hi) : ""}</b></td><td class="r">${z.dist_pct > 0 ? "+" : ""}${z.dist_pct}%</td><td>${z.tfs.join(", ")}</td><td class="small muted">${esc(z.names.join(", "))}</td></tr>`).join("")}</tbody></table>`
    : `<p class="small muted" style="margin:0">No price where 2+ timeframes agree right now.</p>`;
}

async function applyOverlay() {
  const id = $("#mtf-ov").value; if (!id) { toast("Choose a strategy to test"); return; }
  const b = $("#mtf-apply"); b.disabled = true; b.textContent = "Testing…";
  try {
    const r = await api(`/api/live/mtf/${encodeURIComponent(CH.sym)}/overlay?id=${encodeURIComponent(id)}&days=${$("#mtf-days").value}`);
    const sigs = r.signals || [];
    const res = (s) => s.result === "target" ? C.up : s.result === "stop" ? C.down : C.amber;
    const marks = [];
    sigs.forEach((s) => {
      marks.push({ time: s.time, position: s.dir === "up" ? "belowBar" : "aboveBar", color: s.dir === "up" ? C.up : C.down, shape: s.dir === "up" ? "arrowUp" : "arrowDown", text: "TEST" });
      marks.push({ time: s.exit_time, position: "inBar", color: res(s), shape: "circle", text: `${s.r > 0 ? "+" : ""}${s.r}R` });
    });
    MT.ov = { id, marks, last: sigs[sigs.length - 1] || null };
    CH.overlayMarks = marks;                      // placed on the bar they fall in, on any timeframe (drawChart)
    const st = r.stats || {};
    $("#mtf-ovres").innerHTML = `<div class="panel tight" style="margin-bottom:10px"><h3>${esc($("#mtf-ov").selectedOptions[0].textContent)} <span class="muted small">last ${st.days || 0} sessions on ${esc(CH.sym)}</span></h3>
      ${r.error ? `<p class="small down">${esc(r.error)}</p>` : ""}
      <p style="margin:0">${st.n || 0} signals · <span class="up">${st.wins || 0} won</span> · <span class="down">${st.losses || 0} lost</span>${st.avg_r != null ? ` · average <b>${st.avg_r > 0 ? "+" : ""}${st.avg_r}R</b>` : ""}</p>
      ${sigs.length ? `<div class="table-wrap" style="margin-top:6px;max-height:220px;overflow:auto"><table class="mini"><thead><tr><th>When</th><th></th><th class="r">Entry</th><th class="r">Stop</th><th class="r">Target</th><th>Result</th><th class="r">R</th></tr></thead><tbody>
        ${sigs.slice().reverse().map((s) => `<tr><td class="small">${new Date((s.time - 19800) * 1000).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" })}</td><td>${arrow(s.dir)}</td><td class="r">${fk(s.entry)}</td><td class="r">${fk(s.stop)}</td><td class="r">${fk(s.target)}</td><td>${s.result}</td><td class="r ${s.r > 0 ? "up" : s.r < 0 ? "down" : ""}">${s.r}</td></tr>`).join("")}</tbody></table></div>` : ""}
      <p class="small muted" style="margin:6px 0 0">${esc(r.note || "")} Shown on the 5-minute panel and the main chart; <b>Remove</b> clears it.</p></div>`;
    $("#mtf-remove").disabled = false;
    drawMTF(MT.data); if (CH.data) drawChart(CH.data, false);
  } catch (e) { toast(e.message); }
  b.disabled = false; b.textContent = "Apply";
}

function buildChart() {
  const el = $("#ch-chart"); if (!el || !window.LightweightCharts) return;
  if (CH.chart) { CH.chart.remove(); CH.chart = null; }
  el.innerHTML = "";
  const LW = window.LightweightCharts;
  const intra = chIntraday();
  const chart = LW.createChart(el, lwOpts({ layout: { fontSize: 12, panes: { separatorColor: C.rule } },
    timeScale: { timeVisible: intra, secondsVisible: chSec(), rightOffset: 6 } }));
  const S = {};
  S.candle = chart.addSeries(LW.CandlestickSeries, { upColor: C.up, downColor: C.down, borderVisible: false, wickUpColor: C.up, wickDownColor: C.down });
  const ln = (color, width = 1, style = 0, pane = 0, extra = {}) => chart.addSeries(LW.LineSeries, { color, lineWidth: width, lineStyle: style, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, ...extra }, pane);
  if (chOn("vwap") && intra) { S.vwap = ln(C.signal, 2); S.u1 = ln(alpha(C.signal, .45), 1, 2); S.d1 = ln(alpha(C.signal, .45), 1, 2); S.u2 = ln(alpha(C.signal, .3), 1, 1); S.d2 = ln(alpha(C.signal, .3), 1, 1); }
  if (chOn("ema")) { S.ema9 = ln("#E07B00", 1); S.ema21 = ln("#0A84C1", 1); S.ema50 = ln(C.muted, 1, 2); }
  if (chOn("st")) { S.st_up = ln(C.up, 2, 0, 0, { lineType: 1 }); S.st_dn = ln(C.down, 2, 0, 0, { lineType: 1 }); }
  if (chOn("scen") && intra) {
    const sl = (color, style, w = 2) => chart.addSeries(LW.LineSeries, { color, lineWidth: w, lineStyle: style, priceLineVisible: false, lastValueVisible: true, crosshairMarkerVisible: false }, 0);
    S.sc_up = sl(alpha(C.up, .9), 2); S.sc_side = sl(alpha(C.muted, .9), 2); S.sc_down = sl(alpha(C.down, .9), 2);
    S.sc_lo = sl(alpha(C.muted, .45), 1, 1); S.sc_hi = sl(alpha(C.muted, .45), 1, 1);
    S.sc_lo.applyOptions({ lastValueVisible: false }); S.sc_hi.applyOptions({ lastValueVisible: false });
  }
  let pane = 1;
  if (chOn("vol")) { S.vol = chart.addSeries(LW.HistogramSeries, { priceFormat: { type: "volume" }, priceLineVisible: false, lastValueVisible: false }, pane); S.volPane = pane++; }
  if (chOn("rsi")) { S.rsi = ln(C.signal, 1, 0, pane, { lastValueVisible: true }); S.rsi.createPriceLine({ price: 70, color: C.down, lineWidth: 1, lineStyle: 2, axisLabelVisible: false }); S.rsi.createPriceLine({ price: 30, color: C.up, lineWidth: 1, lineStyle: 2, axisLabelVisible: false }); S.rsiPane = pane++; }
  if (chOn("macd")) { S.macd_hist = chart.addSeries(LW.HistogramSeries, { priceLineVisible: false, lastValueVisible: false }, pane); S.macd = ln("#0A84C1", 1, 0, pane); S.macd_sig = ln("#E07B00", 1, 0, pane); S.macdPane = pane++; }
  // 2.86: Trend Rider sub-charts (intraday only); the main pane stays clean
  const hist = (p, extra = {}) => chart.addSeries(LW.HistogramSeries, { priceLineVisible: false, lastValueVisible: false, ...extra }, p);
  S.rdPanes = {};
  if (intra && chOn("rd_trend")) { S.rd_vw = hist(pane, { priceScaleId: "rdvw", title: "" }); S.rd_tds = ln(C.signal, 2, 0, pane, { lastValueVisible: true, title: "Trend day" }); S.rdPanes.trend = pane++; }
  if (intra && chOn("rd_bo")) { S.rd_bq = hist(pane, { title: "" }); S.rd_ch = ln("#E07B00", 2, 0, pane, { lastValueVisible: true, title: "Chase" }); S.rdPanes.bo = pane++; }
  if (intra && chOn("rd_flow")) { S.rd_fl = hist(pane, { lastValueVisible: true, title: "Flow" }); S.rd_rs = ln(C.muted, 1, 0, pane, { priceScaleId: "rdrs" }); S.rdPanes.flow = pane++; }
  if (intra && chOn("rd_opt")) { S.rd_mu = ln(C.up, 2, 0, pane, { lastValueVisible: true, title: "Call MvD" }); S.rd_md = ln(C.down, 2, 0, pane, { lastValueVisible: true, title: "Put MvD" });
    S.rd_tu = ln(alpha(C.up, .5), 1, 2, pane, { priceScaleId: "rdtr" }); S.rd_td = ln(alpha(C.down, .5), 1, 2, pane, { priceScaleId: "rdtr" }); S.rdPanes.opt = pane++; }
  if (intra && chOn("rd_ema")) { S.rd_e5 = ln("#0A84C1", 2, 0, pane, { lastValueVisible: true, title: "vs 5 EMA" }); S.rd_e10 = ln("#E07B00", 2, 0, pane, { lastValueVisible: true, title: "vs 10 EMA" });
    S.rd_emk = LW.createSeriesMarkers(S.rd_e5, []); S.rdPanes.ema = pane++; }
  if (intra && chOn("rd_conf")) { S.rd_cu = ln(C.up, 2, 0, pane, { lastValueVisible: true, title: "Calls conf" }); S.rd_cd = ln(C.down, 2, 0, pane, { lastValueVisible: true, title: "Puts conf" }); S.rdPanes.conf = pane++; }
  if (intra && chOn("rd_ag")) { const whole = { priceFormat: { type: "price", precision: 0, minMove: 1 } };
    S.rd_au = hist(pane, { lastValueVisible: true, title: "Calls agree", ...whole }); S.rd_ad = hist(pane, { lastValueVisible: true, title: "Puts agree", ...whole }); S.rdPanes.ag = pane++;
    S.rd_mk = LW.createSeriesMarkers(S.rd_au, []); }
  chart.panes().forEach((p, i) => p.setStretchFactor(i === 0 ? 4 : i === S.rdPanes.ag ? 0.7 : 1));
  S.markers = LW.createSeriesMarkers(S.candle, []);
  const lg = document.createElement("div"); lg.className = "ch-legend"; el.appendChild(lg);
  chart.subscribeCrosshairMove((p) => {
    const c = p && p.time ? p.seriesData.get(S.candle) : null;
    if (!c) { lg.innerHTML = ""; return; }
    const v = (k) => { const x = S[k] && p.seriesData.get(S[k]); return x && x.value != null ? x.value : null; };
    const bits = [["VWAP", v("vwap")], ["EMA9", v("ema9")], ["EMA21", v("ema21")], ["RSI", v("rsi")], ["Trend day", v("rd_tds")],
      ["VWAP dist", v("rd_vw")], ["Breakout", v("rd_bq")], ["Chase", v("rd_ch")], ["Flow", v("rd_fl")], ["vs Nifty %", v("rd_rs")],
      ["Call MvD", v("rd_mu")], ["Put MvD", v("rd_md")], ["Calls agree", v("rd_au")], ["Puts agree", v("rd_ad") != null ? -v("rd_ad") : null], ["vs 5 EMA", v("rd_e5")], ["vs 10 EMA", v("rd_e10")], ["Calls conf", v("rd_cu")], ["Puts conf", v("rd_cd")]].filter((x) => x[1] != null)
      .map(([n, x]) => `<span>${n} <b>${fx(x)}</b></span>`).join("");
    const dtm = new Date((p.time - 19800) * 1000);
    const t = intra ? dtm.toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" })
      : dtm.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" });
    const ev = ((CH.data && CH.data.markers) || []).filter((m) => m.time === p.time && m.title).map((m) => `<div class="lg-ev" style="color:${m.color}">${esc(m.title)}</div>`).join("");
    lg.innerHTML = `<div><span>${t}</span><span>O <b>${fx(c.open)}</b></span><span>H <b>${fx(c.high)}</b></span><span>L <b>${fx(c.low)}</b></span><span>C <b class="${c.close >= c.open ? "up" : "down"}">${fx(c.close)}</b></span>${bits}</div>${ev}`;
  });
  chart.timeScale().subscribeVisibleLogicalRangeChange((r) => { if (r && r.from < 30) loadOlder(); });
  CH.chart = chart; CH.series = S; CH.lines = []; CH.sig = ""; CH.patSeries = []; CH.psig = null; CH.smartLines = []; CH.smartSeries = []; CH.smartSig = null;
  CH.rdLines = []; CH.rdSig = null;
}

/* candles and the indicators computed from them (all loaded history) */
function drawBars(first) {
  const S = CH.series; if (!CH.chart || !S.candle) return;
  const B = CH.bars; S.candle.setData(B);
  const c = B.map((b) => b.close), h = B.map((b) => b.high), l = B.map((b) => b.low);
  const put = (ser, arr, from = 0) => ser && ser.setData(B.map((b, i) => (arr[i] == null || i < from ? null : { time: b.time, value: arr[i] })).filter(Boolean));
  if (S.ema9) { put(S.ema9, IND.ema(c, 9), 8); put(S.ema21, IND.ema(c, 21), 20); put(S.ema50, IND.ema(c, 50), 49); }
  if (S.st_up) { const st = IND.st(h, l, c); put(S.st_up, st.line.map((x, i) => (st.dir[i] > 0 ? x : null)), 10); put(S.st_dn, st.line.map((x, i) => (st.dir[i] < 0 ? x : null)), 10); }
  if (S.vwap) { const w = IND.vwap(B, CH.volNote ? null : CH.vol); put(S.vwap, w.v); put(S.u1, w.u1); put(S.d1, w.d1); put(S.u2, w.u2); put(S.d2, w.d2); }
  if (S.rsi) put(S.rsi, IND.rsi(c), 14);
  if (S.macd) { const m = IND.macd(c); put(S.macd, m.m, 26); put(S.macd_sig, m.s, 34); S.macd_hist.setData(B.map((b, i) => (i < 34 ? null : { time: b.time, value: m.h[i], color: m.h[i] >= 0 ? alpha(C.up, .5) : alpha(C.down, .5) })).filter(Boolean)); }
  if (S.vol) S.vol.setData(CH.vol || []);
  if (first && B.length) {                       // zoom that suits the timeframe: about one screen of recent bars
    const n = B.length, want = CH_VIEW[CH.tf] || 130;
    const ahead = chIntraday() && chOn("scen") && ["NIFTY", "BANKNIFTY"].includes(CH.sym) ? Math.ceil(60 / CH.tfMin) + 3 : 5;
    CH.chart.timeScale().setVisibleLogicalRange({ from: Math.max(-2, n - want), to: n + ahead });
  }
  const last = B[B.length - 1];
  if (last && !CH.data) $("#ch-price").innerHTML = `<b>${fx(last.close)}</b> <span class="muted small">${esc(CH.src || "")}</span>`;
}

/* the bar a time falls in (alerts and trades happen inside bars of any timeframe) */
function chBarTime(t) {
  const B = CH.bars; if (!B.length || t < B[0].time) return null;
  let lo = 0, hi = B.length - 1;
  while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (B[mid].time <= t) lo = mid; else hi = mid - 1; }
  return B[lo].time;
}

function scenarioCard(sc, sym) {
  if (!["NIFTY", "BANKNIFTY"].includes(sym)) return `<p class="muted small">Available for Nifty and Bank Nifty (they have 1-minute history; research reads the recorded days only).</p>`;
  if (!sc) return `<p class="muted small">Loading…</p>`;
  if (!sc.ready) return `<p class="muted small">${esc(sc.why || "Not ready yet.")}</p>`;
  const pc = (x) => `${Math.round(x * 100)}%`;
  const pts = (x) => `${x > 0 ? "+" : ""}${Math.round(x)}`;
  const rows = ["5", "15", "60"].map((h) => { const x = sc.horizons[h]; if (!x) return "";
    const top = Math.max(x.up, x.side, x.down);
    const c = (v, cls) => `<td class="r ${v === top ? "b " + cls : ""}">${pc(v)}</td>`;
    return `<tr><td class="nw">${h === "60" ? "1 hr" : h + "m"}</td>${c(x.up, "up")}${c(x.side, "")}${c(x.down, "down")}<td class="r small nw">${pts(x.lo_pts)} … ${pts(x.hi_pts)}</td></tr>`; }).join("");
  const ev = sc.eval && sc.eval.horizons ? sc.eval.horizons["15"] : null;
  const evh = sc.eval && sc.eval.horizons ? sc.eval.horizons["60"] : null;
  const skill = ev && ev.skill_pct != null ? ev.skill_pct : null;
  const honest = ev ? `<p class="small" style="margin:8px 0 0"><b>Track record</b> (last ${sc.eval.days} sessions, replayed without peeking): the most likely call came true ${ev.hit_pct}% of the time at 15 min (base rate ${ev.hit_base_pct}%)${evh ? `, ${evh.hit_pct}% at 1 hour (base ${evh.hit_base_pct}%)` : ""}. The range held ${ev.range_inside_pct}% of the time (aim 80%).
      ${skill != null && skill <= 1 ? `<br><b class="amber">Direction has no proven edge yet: trust the range (how far it can go), not the arrow.</b>` : ""}</p>` : `<p class="small muted" style="margin:8px 0 0">Track record appears after the first test run (needs the 1-minute history).</p>`;
  const sims = (sc.similar || []).slice(0, 5).map((x) => `<li><b>${new Date(x.date + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "2-digit" })}</b> <span class="muted small">${x.similarity}% alike</span> · next hour ${fpc(x.next60_pct)} · to close ${fpc(x.close_pct)}</li>`).join("");
  return `<table class="mini"><thead><tr><th></th><th class="r up">▲ Up</th><th class="r">↔ Side</th><th class="r down">▼ Down</th><th class="r">80% range (pts)</th></tr></thead><tbody>${rows}</tbody></table>
    <p class="small muted" style="margin:6px 0 0">From the ${sc.k} past sessions most like today so far, rescaled to today's volatility (${sc.sigma_day_pct}% a day). Sideways = move under ±${Math.round(sc.horizons["15"] ? sc.horizons["15"].side_band_pts : 0)} pts in 15 min.</p>
    ${sims ? `<h4 style="margin:10px 0 4px">Most similar past days</h4><ul class="plain small">${sims}</ul>` : ""}${honest}`;
}

function drawChartSignals(d) {
  const el = $("#ch-sigs"); if (!el) return;
  const sig = (d.markers || []).filter((m) => (m.text === "BUY" || m.text === "SELL") && m.id).slice(-4).reverse();
  const html = sig.length ? `<ul class="plain small">${sig.map((m) => `<li><span class="pill ${m.text === "BUY" ? "p-up" : "p-down"}">${m.text}</span> ${new Date((m.time - 19800) * 1000).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false })} ${esc(m.title || "")}
      <br><button class="link-btn" data-paper="${m.id}">Paper trade this signal</button></li>`).join("")}</ul>` : `<p class="muted small">No Focus signal on ${esc(d.sym || CH.sym)} in this range.<span class="practice-only"> The Paper BUY / SELL buttons above trade the at-the-money option anyway.</span></p>`;
  if (el.dataset.h !== html) { el.dataset.h = html; el.innerHTML = html; bindAlertButtons(el); }
}

function drawChart(d, first) {
  if (!d || !CH.chart || !CH.series.candle) return;
  drawChartSignals(d);
  const S = CH.series;
  const intra = chIntraday();
  const sc = d.scenario;
  if (S.sc_up) {
    const P = (sc && sc.ready && sc.paths) || {};
    [["up", S.sc_up, "▲ Up"], ["side", S.sc_side, "↔ Side"], ["down", S.sc_down, "▼ Down"]].forEach(([k, ser, lab]) => {
      const x = P[k]; ser.setData(x ? x.line : []); ser.applyOptions({ title: x ? `${lab} ${Math.round(x.p * 100)}%` : "", lineWidth: x ? Math.max(1, Math.round(1 + x.p * 4)) : 1 });
    });
    S.sc_lo.setData(sc && sc.ready ? sc.band.lo : []); S.sc_hi.setData(sc && sc.ready ? sc.band.hi : []);
  }
  // price lines for levels (rebuild only when they change)
  const groups = { prev: "prev", cpr: "cpr", or: "or", oi: "oi", gamma: "gamma", em: "em" };
  const want = d.levels.filter((l) => chOn(groups[l.group] || l.group) && (intra || !["or", "em", "gamma", "zones"].includes(l.group)));
  const sig = JSON.stringify(want.map((l) => [l.name, l.price]));
  if (sig !== CH.sig) {
    CH.lines.forEach((pl) => S.candle.removePriceLine(pl));
    CH.lines = want.map((l) => S.candle.createPriceLine({ price: l.price, color: l.color, lineWidth: 1, lineStyle: l.style, axisLabelVisible: true, title: l.name }));
    CH.sig = sig;
  }
  drawSmartLines(d, S, intra);
  drawZonesCard(d);
  const mk = [];
  const at = (m) => { const t = chBarTime(m.time); if (t != null) mk.push({ ...m, time: t }); };
  if (chOn("marks") && intra) d.markers.forEach(({ time, position, color, shape, text }) => at({ time, position, color, shape, text }));
  if (chOn("pat") && intra) (d.patterns || []).forEach((p) => at({ time: p.time, position: p.direction === "up" ? "belowBar" : "aboveBar",
    color: p.grade === "edge" ? C.up : p.grade === "losing" ? C.dim : C.signal, shape: p.direction === "up" ? "arrowUp" : "arrowDown", text: PAT_SHORT[p.pattern] || "" }));
  if (chOn("swing") && intra) (d.swings || []).forEach((w) => at({ time: w.time, position: w.type === "H" ? "aboveBar" : "belowBar", color: C.dim, shape: "circle", size: 0.3, text: w.label }));
  if (CH.overlayMarks) CH.overlayMarks.forEach(at);
  const seen = new Set(); const mk2 = mk.filter((m) => { const k = m.time + "|" + m.text + "|" + m.position; if (seen.has(k)) return false; seen.add(k); return true; });
  mk2.sort((a, b) => a.time - b.time);
  mk.length = 0; mk.push(...mk2);
  S.markers.setMarkers(mk);
  // pattern lines (rebuilt only when the patterns change)
  const psig = chOn("pat") ? JSON.stringify((d.patterns || []).map((p) => [p.pattern, p.time])) : "";
  if (psig !== CH.psig) {
    (CH.patSeries || []).forEach((x) => { try { CH.chart.removeSeries(x); } catch (_) {} });
    CH.patSeries = [];
    if (chOn("pat") && intra) (d.patterns || []).forEach((p) => p.lines.forEach((ln) => {
      const pts = []; ln.forEach((q) => { if (!pts.length || q.time > pts[pts.length - 1].time) pts.push(q); });
      if (pts.length < 2) return;
      const ser = CH.chart.addSeries(window.LightweightCharts.LineSeries, { color: p.direction === "up" ? alpha(C.up, .85) : alpha(C.down, .85), lineWidth: 2, lineStyle: 0, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }, 0);
      ser.setData(pts); CH.patSeries.push(ser);
    }));
    CH.psig = psig;
  }
  $("#ch-price").innerHTML = `<b>${fx(d.spot)}</b> ${fpc(d.chg_pct)} ${d.regime && d.regime.code !== "opening" ? `<span class="pill p-sig">${esc(d.regime.label)}</span>` : ""}${d.offline ? ` <span class="pill p-amber" title="${esc(d.offline.source)}">Last session · ${esc(d.offline.as_of)}</span>` : ""}`;
  const pats = (d.patterns || []).slice().reverse();
  $("#ch-pats").innerHTML = (d.structure ? `<p class="small" style="margin:0 0 6px">Structure: <b class="${d.structure === "uptrend" ? "up" : d.structure === "downtrend" ? "down" : ""}">${esc(d.structure)}</b> <span class="muted">(${(d.swings || []).slice(-4).map((w) => w.label).join(" → ")})</span></p>` : "")
    + (pats.length ? `<ul class="plain">${pats.slice(0, 6).map((p) => `<li>${hm(p.time - 19800)} ${arrow(p.direction)} <b>${esc(p.name)}</b> @ ${fx(p.entry)}<br><small>${esc(p.why)}. Stop ${fx(p.stop)} · target ${fx(p.target)} · R:R ${p.rr}</small>
      ${p.history ? `<br><small class="${p.grade === "edge" ? "up" : p.grade === "losing" ? "down" : "muted"}">${esc(p.history)}</small>` : ""}</li>`).join("")}</ul>` : `<p class="muted small">No completed pattern on these bars yet.</p>`);
  CH.psig = CH.psig || "";
  $("#ch-read").innerHTML = d.read.length ? `<ul class="plain">${d.read.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<p class="muted">Builds after the first 15 minutes.</p>`;
  $("#ch-setups").innerHTML = d.setups.length ? `<ul class="plain">${d.setups.slice().reverse().map((x) => `<li>${hm(x.ts)} ${arrow(x.direction)} <b>${esc(x.name)}</b> @ ${fx(x.entry)}<br><small>stop ${fx(x.stop)} · target ${fx(x.target)} · R:R ${x.rr}</small>
      <span class="pill ${x.state === "target hit" ? "p-up" : x.state === "stopped" ? "p-down" : "p-sig"}">${esc(x.state)}${x.state === "active" ? ` ${x.r_now > 0 ? "+" : ""}${x.r_now}R` : ""}</span></li>`).join("")}</ul>` : `<p class="muted small">No setup yet today. The scanner checks every closed 5-minute bar.</p>`;
  $("#ch-scen").innerHTML = scenarioCard(d.scenario, d.sym);
  const spot = d.spot;
  $("#ch-levels").innerHTML = `<ul class="plain lv">${d.levels.slice().sort((a, b) => b.price - a.price).map((l) => `<li class="${l.price > spot ? "abv" : "blw"}"><span><i style="background:${l.color}"></i>${esc(l.name)}</span><b>${fx(l.price)}</b><small>${((l.price / spot - 1) * 100).toFixed(2)}%</small></li>`).join("")}</ul>`;
  const sm = $("#ch-smart"); if (sm) sm.innerHTML = smartPanel(d.smart, spot);
  if (!CH.evalAt || Date.now() - CH.evalAt > 20000 || CH.evalSym !== d.sym) { CH.evalAt = Date.now(); CH.evalSym = d.sym; drawEval(d.sym); }
  if (!CH.rdAt || Date.now() - CH.rdAt > 20000 || (CH.rd && CH.rd.sym !== d.sym)) { CH.rdAt = Date.now(); loadRider(d.sym); }
  else drawRiderPanes();
}

/* 2.86: Trend Rider (live/rider.py, on trial). The sub-charts under the candles and the side card read the same
   server values: one row per closed 5-minute bar. Information only. */
async function loadRider(sym) {
  let r; try { r = await api(`/api/live/rider/${encodeURIComponent(sym)}`); } catch (_) { return; }
  if (state.page !== "chart" || CH.sym !== sym) return;
  CH.rd = r; drawRiderPanes(); riderCard(r);
}

function drawRiderPanes() {
  const S = CH.series, r = CH.rd; if (!CH.chart || !S || !S.rdPanes || !r || r.sym !== CH.sym) return;
  const rows = r.series || [];
  const sig = JSON.stringify([rows.length, rows.length ? rows[rows.length - 1] : null, CH.tf, Object.keys(S.rdPanes), (CH.bars || []).length]);
  if (sig === CH.rdSig) return;
  CH.rdSig = sig;
  const at = new Map();                      // each 5-minute reading goes on the bar it falls in (any timeframe)
  rows.forEach((x) => { const t = chBarTime(x.time); if (t != null) at.set(t, x); });
  const pts = [...at.entries()].sort((a, b) => a[0] - b[0]);
  const put = (ser, f, color) => { if (!ser) return; ser.setData(pts.map(([t, x]) => { const v = f(x); return v == null || !isFinite(v) ? null : color ? { time: t, value: v, color: color(x, v) } : { time: t, value: v }; }).filter(Boolean)); };
  const sideOf = (x) => x.bo_dir || 0;
  put(S.rd_tds, (x) => x.tds);
  put(S.rd_vw, (x) => x.vwap_dist, (x, v) => alpha(v >= 0 ? C.up : C.down, .35));
  put(S.rd_bq, (x) => (x.bo_dir ? x.bq : null), (x) => alpha(x.bo_dir > 0 ? C.up : C.down, .55));
  put(S.rd_ch, (x) => (sideOf(x) > 0 ? x.chase_up : sideOf(x) < 0 ? x.chase_dn : Math.max(x.chase_up ?? -1, x.chase_dn ?? -1)));
  put(S.rd_fl, (x) => x.flow, (x, v) => alpha(v >= 0 ? C.up : C.down, .6));
  put(S.rd_rs, (x) => x.rs);
  put(S.rd_mu, (x) => x.mvd_up); put(S.rd_md, (x) => x.mvd_dn);
  put(S.rd_tu, (x) => x.trad_up); put(S.rd_td, (x) => x.trad_dn);
  put(S.rd_au, (x) => x.ag_up, () => alpha(C.up, .6)); put(S.rd_ad, (x) => (x.ag_dn != null ? -x.ag_dn : null), () => alpha(C.down, .6));
  put(S.rd_e5, (x) => x.e5_dist); put(S.rd_e10, (x) => x.e10_dist);
  put(S.rd_cu, (x) => x.conf_up); put(S.rd_cd, (x) => x.conf_dn);
  if (S.rd_emk) S.rd_emk.setMarkers(pts.flatMap(([t, x]) => (x.ema_fired || []).map(([dd, nm]) => ({ time: t, position: dd > 0 ? "belowBar" : "aboveBar", color: dd > 0 ? C.up : C.down, shape: dd > 0 ? "arrowUp" : "arrowDown", text: (/^5 /.test(nm) ? "5E" : "10E") + (dd > 0 ? "▲" : "▼") }))));
  if (S.rd_mk) S.rd_mk.setMarkers(pts.filter(([, x]) => x.go).map(([t, x]) => ({ time: t, position: x.go > 0 ? "aboveBar" : "belowBar", color: x.go > 0 ? C.up : C.down, shape: x.go > 0 ? "arrowUp" : "arrowDown", text: x.go > 0 ? "CALL" : "PUT" })));
  (CH.rdLines || []).forEach(([ser, pl]) => { try { ser.removePriceLine(pl); } catch (_) {} });
  CH.rdLines = [];
  const L = r.limits || {}, line = (ser, price, color, title) => { if (ser && price != null) CH.rdLines.push([ser, ser.createPriceLine({ price, color, lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title })]); };
  line(S.rd_tds, L.trend_day, C.muted, "min"); line(S.rd_bq, L.breakout, C.muted, "min"); line(S.rd_ch, L.chase, C.down, "late");
  line(S.rd_e5, 0, C.muted, "EMA"); line(S.rd_mu, L.mvd, C.muted, "worth it"); line(S.rd_cu, L.conf_min, C.muted, "min"); line(S.rd_cu, 50, C.muted, "even"); line(S.rd_au, L.families, C.up, ""); line(S.rd_ad, L.families != null ? -L.families : null, C.down, "");
}

function confLine(cf, L, W) {
  const u = cf["1"] || cf[1] || {}, d = cf["-1"] || cf[-1] || {};
  const best = (d.score ?? -1) > (u.score ?? -1) ? [d, "puts"] : [u, "calls"];
  const sc = (x) => x.score == null ? "–" : `${Math.round(x.score)}${x.label ? ` (${x.label})` : ""}`;
  const nm = (ks) => (ks || []).map((k) => W[k] || k).join(", ") || "–";
  const why = Object.entries(best[0].why || {}).map(([k, t]) => `${W[k] || k}: ${t}`).join("; ");
  return `calls ${sc(u)} · puts ${sc(d)} <span class="muted">(min ${L.conf_min ?? "–"}${L.conf_used ? ", used in the decision" : ", on trial: not used yet"})</span><br>
    <span class="small">For ${best[1]}: <span class="up">with</span> ${esc(nm(best[0].with))} · <span class="down">against</span> ${esc(nm(best[0].against))}${(best[0].no_view || []).length ? ` · <span class="muted">no view: ${esc(nm(best[0].no_view))}</span>` : ""}${why ? `<br><span class="muted">${esc(why)}</span>` : ""}</span>`;
}

function emaLine(e) {
  const f = (d) => ((e.fired || {})[d] || []).map((x) => x.alert);
  const now = [...f(1).map((x) => `${x} ▲ call`), ...f(-1).map((x) => `${x} ▼ put`)];
  const vote = [(e.vote || {})[1] ? "calls" : "", (e.vote || {})[-1] ? "puts" : ""].filter(Boolean);
  return `${now.length ? "fired now: " + esc(now.join(", ")) : "nothing fired on this bar"} · family agrees for ${vote.length ? vote.join(" and ") : "neither side"} · 5 EMA ${fx(e.ema_fast)}, 10 EMA ${fx(e.ema_slow)}`;
}

function riderCard(r) {
  const el = $("#ch-rider"); if (!el) return;
  if (!r || !r.read) { el.innerHTML = `<p class="muted small">${esc((r && r.message) || "No reading yet.")}</p>`; return; }
  const x = r.read, R = x.readings || {}, dcs = x.decision || {}, L = r.limits || {};
  const n = (v, k = 0) => (v == null || !isFinite(v) ? "–" : Number(v).toFixed(k));
  const sg = (v, k = 2) => (v == null || !isFinite(v) ? "–" : `${v > 0 ? "+" : ""}${Number(v).toFixed(k)}`);
  const when = hm(x.t);
  const td = R.trend_day || {}, vw = R.vwap || {}, bo = R.breakout, up = R.up || {}, dn = R.down || {};
  const head = dcs.go ? `<p style="margin:0 0 6px"><b class="${dcs.dir > 0 ? "up" : "down"}">Setup passes: buy the ${dcs.dir > 0 ? "call" : "put"}</b> <span class="muted small">(${esc(dcs.trigger || "")}; stop ${fx(dcs.stop)})</span></p>`
    : `<p style="margin:0 0 6px"><b>No trade</b><span class="muted small">${(dcs.fails || []).length ? ": " + esc(dcs.fails.slice(0, 3).join("; ")) : ""}</span></p>`;
  const fam = (s) => (s.agree && s.agree.agree && s.agree.agree.length ? s.agree.agree.join(", ") : "none");
  el.innerHTML = `${head}<ul class="plain small rd-list">
      <li><b>Trend day</b> ${n(td.score)} <span class="muted">(needs ${n(L.trend_day)})</span> · VWAP: ${vw.side > 0 ? "above" : vw.side < 0 ? "below" : "on it"} by ${n(Math.abs(vw.dist_atr ?? NaN), 2)} ATR, lean ${sg(vw.slope_atr)}</li>
      <li><b>Breakout</b> ${bo ? `${esc(bo.level_name)} ${bo.dir > 0 ? "▲" : "▼"} quality ${n(bo.quality)} <span class="muted">(needs ${n(L.breakout)})</span>, room ${n(bo.room_atr, 1)} ATR${bo.retest ? ", retest" : ""}` : `<span class="muted">none on this bar</span>`} · Chase ▲ ${n(up.chase)} ▼ ${n(dn.chase)} <span class="muted">(late above ${n(L.chase)})</span></li>
      <li><b>Flow</b> ${sg(R.flow)} <span class="muted">(+ = buyers)</span> · vs Nifty ${R.rs == null ? "–" : sg(R.rs) + "%"}</li>
      <li><b>Option</b> move vs decay: call ${n(up.mvd, 2)} · put ${n(dn.mvd, 2)} <span class="muted">(worth it from ${n(L.mvd, 1)})</span> · tradability: call ${n((up.trad || {}).score)} · put ${n((dn.trad || {}).score)}</li>
      <li><b>Agreement</b> calls ${(up.agree || {}).families ?? "–"} (${esc(fam(up))}) · puts ${(dn.agree || {}).families ?? "–"} (${esc(fam(dn))}) <span class="muted">(needs ${n(L.families)})</span></li>
      ${R.conf ? `<li><b>Confidence</b> ${confLine(R.conf, L, r.words || {})}</li>` : ""}
      ${R.ema ? `<li><b>EMA videos</b> ${emaLine(R.ema)} <span class="muted">(on trial: ${L.ema_counted ? "counted in agreement" : "not counted yet"}${L.ema_trigger ? ", can trigger" : ""})</span></li>` : ""}</ul>
    <p class="note" style="margin-top:6px">The ${when} bar. The same numbers as the Trend Rider sub-charts under the candles (Indicators &amp; levels to show more). On trial: its own paper account only.</p>`;
}

/* 2.61 engine evaluation (chess-engine style): this symbol's alerts of the last 45 minutes, each with what the multiverse
   says about signals like it, and the side that is proven right now. Information only. */
async function drawEval(sym) {
  const el = $("#ch-eval"); if (!el) return;
  let v; try { v = await api(`/api/live/eval/${encodeURIComponent(sym)}`); } catch (_) { return; }
  if (state.page !== "chart" || CH.sym !== sym) return;
  const pc = (x) => x == null ? "–" : `<span class="${x >= 0 ? "up" : "down"}">${x >= 0 ? "+" : ""}${Number(x).toFixed(1)}%</span>`;
  const up = (v.side || {}).up, dn = (v.side || {}).down;
  const score = (b) => b && b.lcb != null ? Math.max(-1, Math.min(1, b.lcb / 10)) : 0;
  const lean = Math.max(-1, Math.min(1, score(up) - score(dn)));
  const bar = `<div class="ev-bar" title="Left: puts proven · right: calls proven · middle: nothing proven"><span style="left:${50 + lean * 50}%"></span></div>`;
  const verdict = v.lean === "up" ? `<b class="up">Calls have the proven edge now</b>` : v.lean === "down" ? `<b class="down">Puts have the proven edge now</b>`
    : `<b>No proven edge right now</b> <span class="muted small">wait for a proven signal</span>`;
  const line = (b, d) => !b ? "" : `<li>${d === "up" ? "▲ Calls" : "▼ Puts"}: signals like the latest ${pc(b.avg)} a trade × ${b.n}, lower bound ${pc(b.lcb)}<br><span class="muted">${esc(b.like)} · best way: ${esc(b.how)}</span></li>`;
  const items = (v.items || []).slice(0, 5).map((x) => `<li>${hms(x.ts)} ${arrow(x.direction)} ${esc(x.title)}${x.mv && x.mv.best ? ` <span class="muted">· ${pc(x.mv.best.avg)} × ${x.mv.best.n}</span>` : ""}${x.mv && x.mv.brain ? ` <span class="muted">· 🧠 ${pc(x.mv.brain.expect)}</span>` : ""}</li>`).join("");
  el.innerHTML = `<h3>Engine eval <span class="pill p-amber">new</span> <span class="muted small">the multiverse on ${esc(sym)}'s last ${v.minutes} min of signals</span></h3>
    ${bar}<p class="small" style="margin:6px 0">${verdict}</p>
    ${up || dn ? `<ul class="small mv-list">${line(up, "up")}${line(dn, "down")}</ul>` : `<p class="small muted">No directional signal on ${esc(sym)} in the last ${v.minutes} minutes.</p>`}
    ${items ? `<details class="lab-adv"><summary class="small">Signals behind it</summary><ul class="small plain">${items}</ul></details>` : ""}
    <p class="note" style="margin-top:6px">From the recorded days the multiverse has replayed; a lower bound above zero is the proof, the average alone is not. Information only.</p>`;
}

/* 3.29 Zones (live/zones.py): the first-hour range (inside it after 10:15 = no-trade zone), the last hour's box and the
   targets beyond them, each with what it did on 5 years of Nifty / Bank Nifty and on our own paper trades. Display only. */
function drawZonesCard(d) {
  const el = $("#ch-zones"); if (!el) return;
  const z = d.zones; if (!z) { el.innerHTML = `<p class="small muted">Zones come with today's minute bars.</p>`; return; }
  const ib = z.ib || {}, bx = z.box || {}, r = z.ib_record, br = z.box_record, lv = z.live || {};
  const f = (x) => x == null ? "–" : Number(x).toLocaleString("en-IN");
  const rows = [];
  if (ib.h) {
    rows.push(`<p class="small" style="margin:2px 0"><b>1st-hour range</b> ${f(ib.l)}–${f(ib.h)} <span class="muted">(${ib.pct}%)</span>${!ib.done ? ` <span class="muted">· still forming until 10:15</span>` : z.inside_ib ? ` · <b class="down">price inside: no-trade zone</b>` : ` · <b class="up">price outside</b>`}</p>`);
    if (ib.done && ib.up_half) rows.push(`<p class="small muted" style="margin:2px 0">Targets after a break: +0.5x ${f(ib.up_half)} / ${f(ib.dn_half)}, +1x ${f(ib.up_1x)} / ${f(ib.dn_1x)}</p>`);
    if (r) rows.push(`<p class="small" style="margin:2px 0">Old history (5 years, kept as a learning): broken later ${r.broke}% of days (both sides ${r.broke_both}%); after the first break 0.5x further ${r.ext_half}%, 1x ${r.ext_1x}%; closed back inside ${r.closed_inside}%.</p>`);
    if (lv.inside_ib_n) rows.push(`<p class="small muted" style="margin:2px 0">Our trades after 10:15: inside the range ${rupees(lv.inside_ib_avg)} a trade (${lv.inside_ib_n}) vs outside ${rupees(lv.outside_ib_avg)} (${lv.outside_ib_n}).</p>`);
  }
  if (bx.h) {
    rows.push(`<p class="small" style="margin:6px 0 2px"><b>Last hour's box</b> ${f(bx.l)}–${f(bx.h)} <span class="muted">(${bx.pct}%${bx.kind ? `, ${bx.kind}` : ""})</span>${z.calm ? ` · calm` : ` · <b class="down">wild hour</b>`}</p>`);
    rows.push(`<p class="small muted" style="margin:2px 0">1x the box beyond it: ${f(bx.up_1x)} / ${f(bx.dn_1x)}</p>`);
    if (br) rows.push(`<p class="small" style="margin:2px 0">Old history (5 years, kept), a ${esc(bx.kind)} box: broke within the hour ${br.break_in_60m}%; after the break reached 1x first ${br.after_break_reached_1x}%, came back to its middle first ${br.after_break_back_to_middle_first}%${bx.kind === "tight" ? " (most tight-box breaks are traps)" : ""}.</p>`);
  }
  rows.push(`<p class="note" style="margin-top:4px">Markings with their record, not signals: on the old 5-year history of real option prices (kept as a learning), box and squeeze breakouts alone lose for option buyers.</p>`);
  el.innerHTML = rows.join("");
}

/* 2.54: smart lines (live/linesmith.py): the lines that matter, each with what it usually does in the situation now,
   measured on 4.8 years of Nifty / Bank Nifty 1-minute bars against random lines. Display only. */
function drawSmartLines(d, S, intra) {
  const sm = (chOn("smart") && d.smart && !d.smart.error) ? d.smart : null;
  const lines = sm ? sm.lines || [] : [], tls = sm && intra ? sm.trendlines || [] : [];
  const sig = JSON.stringify([lines.map((l) => [l.label, l.price, l.color]), tls.map((t) => [t.t1, t.p1, t.t2, t.p2])]);
  if (sig === CH.smartSig) return;
  (CH.smartLines || []).forEach((pl) => { try { S.candle.removePriceLine(pl); } catch (_) {} });
  (CH.smartSeries || []).forEach((x) => { try { CH.chart.removeSeries(x); } catch (_) {} });
  CH.smartLines = lines.map((l) => S.candle.createPriceLine({ price: l.price, color: l.color, lineWidth: l.width || 1, lineStyle: l.style, axisLabelVisible: true, title: l.label }));
  CH.smartSeries = [];
  tls.forEach((t) => {
    const a = chBarTime(t.t1), b = chBarTime(t.t2); if (a == null || b == null || b <= a) return;
    const pts = [{ time: a, value: t.p1 }, { time: b, value: t.p2 }];
    const B = CH.bars, ib = B.findIndex((x) => x.time === b), last = B.length - 1;
    if (ib >= 0 && last > ib) {                     // the chart has newer bars: carry the line on at the same slope
      const n5 = (last - ib) * (CH.tfMin || 5) / 5;
      pts.push({ time: B[last].time, value: Math.round((t.p2 + n5 * (t.slope_per_hour || 0) / 12) * 100) / 100 });
    }
    const ser = CH.chart.addSeries(window.LightweightCharts.LineSeries, { color: t.color, lineWidth: 2, lineStyle: 0, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, title: t.label }, 0);
    ser.setData(pts); CH.smartSeries.push(ser);
  });
  CH.smartSig = sig;
}

function liveRecord(lv) {
  if (!lv || !lv.decided) return `<p class="small muted" style="margin:6px 0 0"><b>Live record:</b> every touch of these lines is graded from the next market session (hold / break in 60 min).</p>`;
  const v = lv.by_verdict || {}, b = v["likely breaks"], h = v["likely holds"], f = v["coin flip"];
  return `<p class="small" style="margin:6px 0 0"><b>Live record</b> since ${esc(lv.since || "")}: ${lv.decided} touches graded${b ? ` · "breaks" lines broke <b>${b.right_pct}%</b> (${b.n})` : ""}${h ? ` · "holds" lines held <b>${h.right_pct}%</b> (${h.n})` : ""}${f ? ` · 50/50 lines held ${f.held_pct}% (${f.n})` : ""}.</p>`;
}

function smartPanel(sm, spot) {
  if (!chOn("smart")) return `<p class="muted small">Switched off in Indicators &amp; levels.</p>`;
  if (!sm) return `<p class="muted small">Draws after the first 15 minutes of the session.</p>`;
  if (sm.error) return `<p class="small muted">Could not draw them right now: ${esc(sm.error)}</p>`;
  const st = sm.situation || {}, bk = sm.book || {};
  const line = (l) => { const ev = l.ev || {};
    return `<li class="smart-li"><span class="smart-dot" style="background:${l.color}"></span><div><b>${fx(l.price)}</b> <small class="muted">${l.dist_pct > 0 ? "+" : ""}${l.dist_pct}%</small> · <b>${esc(l.label)}</b>
      <br><small>${esc(ev.words || "")}</small><br><small class="smart-act">${esc(l.action || "")}</small></div></li>`; };
  const ls = sm.lines || [];
  const above = ls.filter((l) => l.price > spot), below = ls.filter((l) => l.price <= spot);
  return `<p class="small" style="margin:0 0 6px">Price is ${st.day_move_pct >= 0 ? "up" : "down"} ${Math.abs(st.day_move_pct || 0)}% on the day and moving ${esc(st.speed_words || "")} now.
      <span class="muted">Colour: <span style="color:#2F6FDE">holds</span> · <span style="color:#E07B00">breaks</span> · <span style="color:#8A95A1">50/50</span> · ★ = the line itself beats random lines here.</span></p>
    ${above.length ? `<h4 class="smart-h">Above (resistance)</h4><ul class="plain smart-ul">${above.map(line).join("")}</ul>` : ""}
    ${below.length ? `<h4 class="smart-h">Below (support)</h4><ul class="plain smart-ul">${below.map(line).join("")}</ul>` : ""}
    ${(sm.trendlines || []).length ? `<h4 class="smart-h">Trendlines</h4><ul class="plain smart-ul">${sm.trendlines.map((t) => `<li class="smart-li"><span class="smart-dot" style="background:${t.color}"></span><div><b>${fx(t.price_now)}</b> now · ${esc(t.label)}<br><small class="muted">${t.slope_per_hour > 0 ? "rising" : "falling"} ${Math.abs(t.slope_per_hour)} points an hour; not in the line book yet, graded live from today</small></div></li>`).join("")}</ul>` : ""}
    ${liveRecord(sm.live)}
    <p class="note" style="margin-top:6px">Tested on ${(bk.touches || 0).toLocaleString("en-IN")} line touches (${esc(Object.keys(bk.syms || {}).join(" + ") || "Nifty + Bank Nifty")}, ${bk.syms && bk.syms.NIFTY ? esc(dayLabel(bk.syms.NIFTY.from)) + " → " + esc(dayLabel(bk.syms.NIFTY.to)) : ""}; ${bk._file === "yours" ? "rebuilt from your Mac's history" : "book shipped with the app"}). Plain lines held about as often as random lines; how price comes to a line decides more. Words only: nothing is traded from these lines.</p>`;
}


/* ---------------- page: World */
async function pageWorld() {
  stopPageTimer();
  const tick = async (first) => {
    if (state.page !== "world") return;
    try { const w = await api("/api/world"); if (state.page !== "world") return; drawWorld(w, first); }
    catch (e) { if (first && state.page === "world") main.innerHTML = `<div class="empty"><h2>World</h2><p>${esc(e.message)}</p></div>`; }
    if (state.page !== "world") return;
    L.pageTimer = setTimeout(() => tick(false), 10000);
  };
  tick(true);
}

function brainCard(note, opts = {}) {
  if (!note) return `<div class="panel brain"><h3>AI market brain</h3><p class="muted small">The first note appears a few minutes after the market opens (or click Run now).</p>${opts.button ? `<button class="link-btn" data-brain-run>Run now</button>` : ""}</div>`;
  const bias = note.bias || "neutral";
  return `<div class="panel brain b-${esc(bias)}"><div class="toolbar" style="margin:0 0 6px"><h3 style="margin:0">AI market brain <span class="muted small">${esc(note.time || "")} · ${note.by === "AI" ? "AI" : "rules"}</span></h3>
      ${opts.button ? `<button class="link-btn" data-brain-run>Run now</button>` : ""}</div>
    <p class="brain-head"><span class="pill ${bias === "bullish" ? "p-up" : bias === "bearish" ? "p-down" : ""}">${esc(bias)} ${note.confidence != null ? note.confidence + "%" : ""}</span> <b>${esc(note.headline || "")}</b></p>
    <ul class="plain">${(note.summary || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    ${note.plan ? `<p class="small"><b>Plan:</b> ${esc(note.plan)}</p>` : ""}
    ${(note.changed || []).length ? `<p class="small muted"><b>Changed:</b> ${note.changed.map(esc).join(" · ")}</p>` : ""}
    ${(note.risks || []).length ? `<p class="small"><b class="down">Risks:</b> ${note.risks.map(esc).join(" · ")}</p>` : ""}
    ${(note.watchlist || []).length ? `<div class="chips">${note.watchlist.map((w) => `<a class="chip static" href="#/chart?s=${encodeURIComponent(w.sym)}" title="${esc(w.why || "")}">${esc(w.sym)}${w.level ? " " + fx(Number(w.level)) : ""}</a>`).join("")}</div>` : ""}
  </div>`;
}

function drawWorld(w, first) {
  const p = w.pressure || {};
  const imp = (v) => (v == null ? "–" : `<span class="${v > 0.02 ? "up" : v < -0.02 ? "down" : "muted"}">${v > 0 ? "+" : ""}${v.toFixed(2)}%</span>`);
  const spark = (xs, pc) => {
    // today's line against the previous close (dashed): colour = above / below yesterday's close, like the % change
    if (!xs || xs.length < 2) return "";
    const all = pc ? [...xs, pc] : xs;
    const lo = Math.min(...all), hi = Math.max(...all), W = 84, H = 22, y = (v) => (H - 1 - ((v - lo) / ((hi - lo) || 1)) * (H - 2)).toFixed(1);
    const pts = xs.map((x, i) => `${((i / (xs.length - 1)) * W).toFixed(1)},${y(x)}`).join(" ");
    const up = pc ? xs[xs.length - 1] >= pc : xs[xs.length - 1] >= xs[0];
    return `<svg width="${W}" height="${H}" class="spark" aria-hidden="true">${pc ? `<line x1="0" x2="${W}" y1="${y(pc)}" y2="${y(pc)}" stroke=C.dim stroke-dasharray="2 2" stroke-width="1"/>` : ""}<polyline points="${pts}" fill="none" stroke="${up ? C.up : C.down}" stroke-width="1.5"/></svg>`;
  };
  const prevLast = L.worldLast || {};
  const nowS = w.server_ts || Date.now() / 1000;
  const age = (ts) => { if (!ts) return ""; const m = Math.round((nowS - ts) / 60); return m < 1 ? "now" : m < 60 ? m + "m" : m < 1440 ? Math.round(m / 60) + "h" : "closed"; };
  const flash = (r) => { const o = prevLast[r.ticker]; return o == null || o === r.last ? "" : r.last > o ? "flash-up" : "flash-down"; };
  L.worldLast = Object.fromEntries(w.groups.flatMap((g) => g.rows.map((r) => [r.ticker, r.last])));
  const liveAge = w.updated && w.updated.live ? Math.round(nowS - w.updated.live) : null;
  const groups = w.groups.map((g) => `<div class="panel tight"><h3>${esc(g.group)}</h3><table class="mini"><thead><tr><th>Market</th><th class="r">Last</th><th class="r">Day</th><th></th><th class="r" title="Past correlation with Nifty (next day for US/Europe, same day for Asia)">Corr</th><th class="r" title="What this move has meant for Nifty in the past">Nifty impact</th></tr></thead>
    <tbody>${g.rows.map((r) => `<tr><td>${esc(r.name)}${r.live_ts ? ` <small class="muted" title="Time since the last price">${age(r.live_ts)}</small>` : ""}</td><td class="r ${flash(r)}">${fx(r.last)}</td><td class="r">${fpc(r.chg_pct)}</td><td title="Today vs previous close (dashed)">${r.spark_day && r.spark_day.length > 2 ? spark(r.spark_day, r.spark_pc || r.prev) : spark(r.spark)}</td><td class="r muted">${r.corr != null ? r.corr.toFixed(2) : "–"}</td><td class="r">${imp(r.nifty_impact)}</td></tr>`).join("")}</tbody></table></div>`).join("");
  const now = Date.now();
  const cal = w.calendar.map((e) => { const t = new Date(e.time); const past = t.getTime() < now - 30 * 60000;
    return `<tr class="${past ? "past" : ""}"><td>${t.toLocaleString("en-IN", { weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" })}</td><td><b>${esc(e.country)}</b></td><td>${esc(e.title)}</td>
      <td><span class="pill ${e.impact === "High" ? "p-down" : "p-amber"}">${esc(e.impact)}</span></td><td class="r muted">${esc(e.forecast || "")}</td><td class="r muted">${esc(e.previous || "")}</td></tr>`; }).join("");
  const res = {};
  w.results.forEach((r) => { (res[r.date] = res[r.date] || []).push(r.sym); });
  const news = w.news.filter((n) => LS.get("w_imp", "all") === "all" || n.impact === "high" || (LS.get("w_imp", "all") === "medium" && n.impact === "medium")).slice(0, 50);
  main.innerHTML = `<div class="toolbar"><div><h1 class="page-title">World</h1><p class="lede" style="margin-bottom:0">Global markets, currencies, commodities, rates, crypto, Indian ADRs, economic events, results and global news: what it means for Nifty.</p></div>
      <div style="text-align:right"><button class="btn" id="w-refresh">Refresh now</button>
        <p class="small muted" style="margin:6px 0 0">${liveAge != null ? `<span class="dot-live"></span> Prices ${liveAge < 90 ? "updated " + liveAge + "s ago" : "updated " + Math.round(liveAge / 60) + " min ago"} · auto every 30 s` : "Loading prices…"}</p></div></div>
    <div class="kpis" style="margin-top:16px"><div class="kpi"><b class="${(p.implied_pct || 0) >= 0 ? "up" : "down"}">${p.implied_pct != null ? (p.implied_pct > 0 ? "+" : "") + p.implied_pct.toFixed(2) + "%" : "–"}</b><span>Global pressure on Nifty: ${esc(p.label || "not ready")}</span></div>
      <div class="kpi"><b>${w.nifty ? fx(w.nifty.last) : "–"}</b><span>${w.nifty && w.nifty.live ? "Nifty live" : "Nifty"} ${w.nifty ? fpc(w.nifty.chg_pct) : ""}</span></div>
      <div class="kpi"><b>${w.upcoming.filter((e) => e.impact === "High" && e.mins >= 0).length}</b><span>High-impact events in the next 2 hours</span></div>
      <div class="kpi"><b>${(res[new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" })] || []).length}</b><span>F&amp;O results today</span></div></div>
    ${p.drivers ? `<p class="note">Biggest drivers: ${p.drivers.map((d) => `${esc(d.name)} ${d.move > 0 ? "+" : ""}${d.move.toFixed(2)}% → ${d.impact > 0 ? "+" : ""}${d.impact.toFixed(2)}%`).join(" · ")}. Indicative: based on the last 9 months' relation, not a forecast.</p>` : ""}
    <div class="world-grid">${groups}</div>
    ${w.adr.length ? `<h2>Indian ADRs vs NSE price <small class="muted">ADR at its last US session (the overnight US session from 7 Dec 2026 is not in the data)</small></h2><div class="table-wrap"><table><thead><tr><th>ADR</th><th class="r">ADR ($)</th><th class="r">ADR day</th><th class="r">Implied ₹</th><th class="r">NSE ₹</th><th class="r">Premium</th></tr></thead><tbody>
      ${w.adr.map((a) => `<tr><td><b>${esc(a.nse)}</b> <span class="muted small">${esc(a.adr)}</span></td><td class="r">${fx(a.adr_usd)}</td><td class="r">${fpc(a.adr_chg)}</td><td class="r">${fx(a.implied_inr)}</td><td class="r">${fx(a.nse_inr)}</td><td class="r">${fpc(a.premium_pct)}</td></tr>`).join("")}</tbody></table></div>
      <p class="note">A big change in the ADR overnight often shows up in the stock at the next open.</p>` : ""}
    <div class="split" style="margin-top:22px">
      <div><h2 style="margin-top:0">Economic calendar <span class="muted small">this week, IST</span></h2><div class="table-wrap cal"><table><thead><tr><th>When</th><th></th><th>Event</th><th>Impact</th><th class="r">Forecast</th><th class="r">Previous</th></tr></thead><tbody>${cal || `<tr><td colspan="6" class="muted">Loading…</td></tr>`}</tbody></table></div></div>
      <div><h2 style="margin-top:0">Results calendar <span class="muted small">F&amp;O stocks, next 10 days</span></h2><div class="panel tight">${Object.entries(res).map(([d, xs]) => `<p class="small" style="margin:0 0 8px"><b>${new Date(d + "T00:00:00").toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })}</b>: ${xs.slice(0, 40).map((x) => `<a href="#/chart?s=${encodeURIComponent(x)}">${esc(x)}</a>`).join(", ")}${xs.length > 40 ? ` +${xs.length - 40}` : ""}</p>`).join("") || `<p class="muted">Loading…</p>`}</div></div></div>
    <div class="toolbar" style="margin-top:22px"><h2 style="margin:0">Global news</h2><div class="seg">${[["all", "All"], ["medium", "Matters for India"], ["high", "High impact"]].map(([k, l]) => `<button data-wimp="${k}" aria-pressed="${LS.get("w_imp", "all") === k}">${l}</button>`).join("")}</div></div>
    <ul class="alerts filings">${news.map((n) => `<li>${n.impact ? `<span class="pill ${n.impact === "high" ? "p-down" : n.impact === "medium" ? "p-amber" : ""}">${esc(n.impact)}</span>` : ""} ${n.direction > 0 ? '<span class="up">▲</span>' : n.direction < 0 ? '<span class="down">▼</span>' : ""}
      <a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.title)}</a><br><small class="muted">${esc(n.source)} · ${hm(n.ts)}${n.why ? " · " + esc(n.why) : ""}${n.by === "AI" ? " · AI" : ""}</small></li>`).join("") || `<li class="muted" style="padding:14px">Loading…</li>`}</ul>`;
  $("#w-refresh").onclick = async (e) => { e.target.disabled = true; e.target.textContent = "Refreshing…"; try { drawWorld(await post("/api/world/refresh", {})); } catch (err) { toast(err.message); } };
  main.querySelectorAll("[data-wimp]").forEach((b) => b.onclick = () => { LS.set("w_imp", b.dataset.wimp); drawWorld(w); });
}

/* ---------------- page: Insider trades */
const cr = (v) => (v == null ? "–" : `₹${(v / 1e7).toLocaleString("en-IN", { maximumFractionDigits: 1 })} cr`);
async function pageInsiders() {
  stopPageTimer();
  const days = Number(LS.get("ins_days", 60));
  const all = LS.get("ins_all", false);
  const v = await api(`/api/insiders?days=${days}&all=${all ? 1 : 0}`);
  const net = v.net.map((b) => `<tr class="click" data-sym="${esc(b.sym)}"><td><b>${esc(b.sym)}</b> <span class="muted small">${esc(b.company || "")}</span></td><td class="r up">${b.buy ? cr(b.buy) : "–"}</td><td class="r down">${b.sell ? cr(b.sell) : "–"}</td><td class="r"><b class="${b.net >= 0 ? "up" : "down"}">${b.net >= 0 ? "+" : "−"}${cr(Math.abs(b.net))}</b></td><td class="r">${b.n}</td><td class="r">${b.people}</td></tr>`).join("");
  const rows = v.rows.map((x) => `<tr><td class="nw">${esc(dayLabel((x.filed || "").slice(0, 10)))}</td><td><a href="#/chart?s=${encodeURIComponent(x.sym)}"><b>${esc(x.sym)}</b></a></td><td>${esc(x.person)}<br><small class="muted">${esc(x.category)}</small></td>
    <td class="${x.side === "Buy" ? "up" : "down"}"><b>${esc(x.side)}</b><br><small class="muted">${esc(x.mode)}</small></td><td class="r">${cr(x.value)}</td><td class="r small">${x.before_pct?.toFixed(2)}% → ${x.after_pct?.toFixed(2)}%</td><td class="r small">${esc(x.traded || "")}${x.days_to_file != null ? `<br><span class="muted">+${x.days_to_file}d to file</span>` : ""}</td></tr>`).join("");
  main.innerHTML = `<div class="toolbar"><div><h1 class="page-title">Insider trades</h1><p class="lede" style="margin-bottom:0">Promoters, directors and key managers buying or selling their own company's shares in the market (F&amp;O stocks, ₹50 lakh+). ${esc(v.note)}</p></div>
      <div style="text-align:right"><button class="btn" id="ins-refresh">Refresh now</button><p class="small muted" style="margin:6px 0 0">${v.running ? esc(v.progress || "Reading NSE disclosures") + "…" : v.updated ? "Updated " + hm(v.updated) + " · every 3 hours" : "First read: about 10 minutes (one year of filings)"}</p></div></div>
    <div class="toolbar" style="margin-top:12px"><div class="seg">${[30, 60, 180, 365].map((d) => `<button data-days="${d}" aria-pressed="${d === days}">${d} days</button>`).join("")}</div>
      <label class="check"><input type="checkbox" id="ins-all" ${all ? "checked" : ""}><span>Show all disclosures (off-market, ESOPs, small)</span></label></div>
    <h2>Net by stock</h2><div class="table-wrap"><table><thead><tr><th>Stock</th><th class="r">Bought</th><th class="r">Sold</th><th class="r">Net</th><th class="r">Trades</th><th class="r">People</th></tr></thead><tbody>${net || `<tr><td colspan="6" class="muted">Nothing yet.</td></tr>`}</tbody></table></div>
    <h2>Every disclosure</h2><div class="table-wrap"><table><thead><tr><th>Filed</th><th>Stock</th><th>Who</th><th>Side</th><th class="r">Value</th><th class="r">Holding</th><th class="r">Traded</th></tr></thead><tbody>${rows || `<tr><td colspan="7" class="muted">Nothing yet.</td></tr>`}</tbody></table></div>
    <p class="note">Insiders sell for many reasons (taxes, diversification, pledges); buying with their own money in the market is the stronger signal. Disclosures arrive days after the trade.</p>`;
  main.querySelectorAll("[data-days]").forEach((b) => b.onclick = () => { LS.set("ins_days", Number(b.dataset.days)); pageInsiders(); });
  $("#ins-all").onchange = (e) => { LS.set("ins_all", e.target.checked); pageInsiders(); };
  main.querySelectorAll("tr[data-sym]").forEach((r) => r.onclick = () => { location.hash = `#/chart?s=${encodeURIComponent(r.dataset.sym)}`; });
  $("#ins-refresh").onclick = async (e) => { e.target.disabled = true; try { await post("/api/insiders/refresh", {}); toast("Reading NSE disclosures in the background"); setTimeout(pageInsiders, 3000); } catch (err) { toast(err.message); } };
  if (!v.updated && !v.running && !L.insAuto) {        // first visit: start the first read by itself
    L.insAuto = true;
    post("/api/insiders/refresh", {}).then(() => setTimeout(() => state.page === "insiders" && pageInsiders(), 2500)).catch(() => {});
  }
  L.pageTimer = setTimeout(() => state.page === "insiders" && pageInsiders(), v.running ? 10000 : 120000);
}

/* 3.32 Option buyer's map for one symbol (live/optmap.py): levels with odds, fast / no-trade / trap zones, day's high / low */
async function loadMap(sym) {
  const el = $("#map-body"); if (!el) return;
  let m; try { m = await api(`/api/moves/map/${encodeURIComponent(sym)}`); } catch (e) { el.innerHTML = `<p class="muted">${esc(e.message)}</p>`; return; }
  if (!m.spot) { el.innerHTML = `<p class="muted">${esc(m.why || "No live price right now.")}</p>`; return; }
  const ease = (z) => z.reach_1h == null ? "" : ` · <b class="${z.ease === "easy" ? "up" : z.ease === "hard" ? "down" : ""}">${z.reach_1h}% within 1h</b> (${esc(z.ease)})`;
  const lvl = (z, up) => `<li><b>${fk(z.price)}</b> <span class="${up ? "up" : "down"}">${up ? "+" : "−"}${z.dist_pct}%</span>${ease(z)} <small class="muted">${esc((z.names || []).join(", "))}</small></li>`;
  const d = m.day || {}, bm = m.bigmove, ed = m.expected_day;
  el.innerHTML = `<p class="small" style="margin:0 0 6px"><b>${esc(m.sym)}</b> ${fk(m.spot)} at ${esc(m.at)}${m.typical_day_pct ? ` · a typical day ${m.typical_day_pct}%` : ""}${m.heat_here != null ? ` · last 30 min ${m.heat_here}x a typical day's pace` : ""}${bm ? ` · big-move chance ${bm.p}% (${esc(bm.band)})` : ""}</p>
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px">
      <div><h3 style="margin:4px 0">Up: levels to cross</h3><ul class="plain small">${(m.up || []).map((z) => lvl(z, true)).join("") || `<li class="muted">none near</li>`}</ul></div>
      <div><h3 style="margin:4px 0">Down: levels to cross</h3><ul class="plain small">${(m.down || []).map((z) => lvl(z, false)).join("") || `<li class="muted">none near</li>`}</ul></div></div>
    ${d.says ? `<p class="small"><b>Day's high / low:</b> high already in ${d.high_in}%, low already in ${d.low_in}% (same time of day, same move since the open) → ${esc(d.says)}.</p>` : ""}
    ${(m.fast || []).length ? `<p class="small"><b>Where moves speed up:</b> ${m.fast.map((f) => `${esc(f.says)} <span class="muted">(now: ${esc(f.now)})</span>`).join("; ")}.</p>` : ""}
    ${(m.no_trade || []).length ? `<p class="small"><b class="down">No-trade:</b> ${esc(m.no_trade.join("; "))}.</p>` : `<p class="small muted">No no-trade zone right now.</p>`}
    ${(m.traps || []).length ? `<p class="small"><b class="down">Trap:</b> ${esc(m.traps.join("; "))}.</p>` : ""}
    ${ed ? `<p class="small"><b>Today's expected size:</b> ~${ed.pct}% (${fk(ed.pts)} pts), ${esc(ed.word)}.</p>` : ""}
    <p class="note">Odds of reaching a level within the hour come from 4.1 million moments of our own history (same time of day, same activity); older and newest days agreed within 2 points. Information only.</p>`;
}

/* 3.31 Moves & news: how big today's index day should be, the big-move model, how company news moved stocks, and
   which stocks move together (lab/expmove.py, lab/bigmove.py, lab/newsreact.py, lab/peers.py). Information only. */
async function pageMoves() {
  stopPageTimer();
  const v = await api("/api/moves");
  const em = v.expmove || {}, bm = v.bigmove || {}, nw = v.news || {}, pr = v.peers || {};
  const p100 = (x) => x == null ? "–" : `${Math.round(x * 100)}%`;
  const nameOf = (s) => s === "NIFTY" ? "Nifty" : s === "BANKNIFTY" ? "Bank Nifty" : s;
  const now = em.now || {};
  const emCards = Object.keys(now).length ? Object.entries(now).map(([s, r]) => `<div class="card" style="padding:12px 14px">
      <p class="small muted" style="margin:0">${nameOf(s)} · today's size (high − low)</p>
      <p style="margin:4px 0;font-size:1.5em"><b>~${r.pct}%</b> <small class="muted">${fk(r.pts)} pts</small></p>
      <p class="small" style="margin:0"><b>${esc(r.word)}</b> · usually ${r.lo_pct}–${r.hi_pct}% · normal ${r.normal_pct}%${r.gap_known ? "" : " · <span class=\"muted\">gap not known yet</span>"}</p>
      ${(r.why || []).length ? `<p class="small muted" style="margin:6px 0 0">${esc(r.why.join("; "))}</p>` : ""}</div>`).join("")
    : `<p class="muted">${esc((em.model || {}).why || "Shows from 08:30 once the model has learnt (it learns by itself the first time the app starts).")}</p>`;
  const mt = (em.model || {}).test || {};
  const live = em.live || {};
  const liveRows = (live.rows || []).slice(0, 12).map((r) => `<tr><td>${esc(dayLabel(r.day))}</td><td>${nameOf(r.sym)}</td><td class="r">${r.pct}%</td><td class="r small">${r.lo_pct}–${r.hi_pct}%</td><td class="r">${r.actual_pct != null ? `<b>${r.actual_pct}%</b>` : "–"}</td><td class="r">${r.actual_pct == null ? "–" : (r.actual_pct >= r.lo_pct && r.actual_pct <= r.hi_pct ? "inside" : `<span class="down">outside</span>`)}</td></tr>`).join("");
  const bt = bm.test || {}, fifths = ((bt.y_any || {}).fifths) || [];
  const bmTable = fifths.length ? `<div class="table-wrap"><table><thead><tr><th>Score group (of every 5-minute moment)</th><th class="r">Score</th><th class="r">Option moved 20% within the hour</th><th class="r">Stayed flat</th></tr></thead><tbody>
      ${fifths.map((f, i) => `<tr><td>${["Lowest fifth", "Second", "Middle", "Fourth", "Highest fifth"][i] || i + 1}</td><td class="r">${p100(f.p)}</td><td class="r"><b>${p100(f.move)}</b></td><td class="r">${p100(f.flat)}</td></tr>`).join("")}</tbody></table></div>` : "";
  const nrows = (nw.rows || []).filter((r) => r.enough);
  const label = (k) => k.replace(/_/g, " ");
  const newsRow = (r) => `<tr><td><b>${esc(label(r.kind))}</b></td><td>${r.when === "market" ? "Market hours" : "Market shut"}</td><td class="r">${fk(r.n)}</td>
      <td class="r">${r.when === "market" ? (r.moves_x != null ? `${r.moves_x}x` : "–") : (r.gap_x != null ? `${r.gap_x}x gap` : "–")}</td>
      <td class="r">${r.up_share != null ? `${Math.round(r.up_share * 100)}%` : "–"} <small class="muted">vs ${r.base_up != null ? Math.round(r.base_up * 100) : "–"}%</small></td>
      <td class="r small">${p100(r.win_CE)} / ${p100(r.win_PE)}</td><td class="r small">${p100(r.flat)}</td><td class="small">${esc(r.word)}</td></tr>`;
  const br = pr.breaks || {};
  const pairs = (pr.top_pairs || []).slice(0, 12).map((x) => `<span class="nw" style="display:inline-block;margin:2px 12px 2px 0"><b>${esc(x[0])}</b> ↔ <b>${esc(x[1])}</b> <small class="muted">${x[2]}</small></span>`).join("");
  const today = (pr.today || []).map((x) => `<tr class="click" data-sym="${esc(x.sym)}"><td><b>${esc(x.sym)}</b></td><td class="r ${x.move >= 0 ? "up" : "down"}">${x.move >= 0 ? "+" : ""}${x.move}%</td><td class="r">${x.peers_move >= 0 ? "+" : ""}${x.peers_move}%</td><td class="r"><b>${x.gap >= 0 ? "+" : ""}${x.gap}%</b></td><td class="small muted">${esc((x.peers || []).join(", "))}</td></tr>`).join("");
  const tp = (v.temperature || {}).now, no = v.nextopen || {};
  const tToday = ((v.temperature || {}).today || []);
  const tLine = tToday.length > 1 ? `<p class="small muted" style="margin:2px 0">Today: ${tToday.filter((_, i) => i % Math.max(1, Math.floor(tToday.length / 8)) === 0).map((x) => `${esc(x[0])} <span class="${x[1] > 0 ? "up" : x[1] < 0 ? "down" : ""}">${x[1] > 0 ? "+" : ""}${x[1]}</span>/${x[2] ?? "–"}`).join(" · ")} <small>(temp / heat)</small></p>` : "";
  const sectorRow = (x) => `<span class="nw" style="display:inline-block;margin:2px 12px 2px 0"><span class="${x.temp > 20 ? "up" : x.temp < -20 ? "down" : "muted"}">${x.temp > 0 ? "+" : ""}${x.temp}</span> ${esc(x.sector)} <small class="muted">${x.chg >= 0 ? "+" : ""}${x.chg}%</small></span>`;
  const gapRow = (r) => `<tr class="click" data-sym="${esc(r.sym)}"><td><b>${esc(r.sym)}</b>${r.sector ? ` <small class="muted">${esc(r.sector)}</small>` : ""}</td><td class="r ${r.gap_pct >= 0 ? "up" : "down"}">${r.gap_pct >= 0 ? "+" : ""}${r.gap_pct}%</td><td class="r small">${r.normal_pct}%</td><td class="small">${esc(r.news || "")}</td></tr>`;
  const noHtml = no.ok ? `<p class="small">Nifty's gap ${no.nifty_gap_pct != null ? `<b>${no.nifty_gap_pct >= 0 ? "+" : ""}${no.nifty_gap_pct}%</b> (${esc(no.src || "")}${no.at ? " at " + esc(no.at) : ""})` : "not known yet (GIFT Nifty / pre-open)"}; each stock = Nifty's gap × its own beta (last 120 days). ${(no.test || {}).dir_right_nifty_x_beta ? `On unseen days this got the stock's opening direction right ${Math.round(no.test.dir_right_nifty_x_beta * 100)}% of the time when Nifty gapped 0.2%+; world markets on their own added nothing (already in GIFT Nifty).` : ""}</p>
      ${(no.news || []).length ? `<h3>Company news since yesterday's close <span class="muted small">opens further than usual, direction rarely known</span></h3><div class="table-wrap"><table><thead><tr><th>Stock</th><th class="r">From Nifty</th><th class="r">Normal gap</th><th>News</th></tr></thead><tbody>${no.news.map(gapRow).join("")}</tbody></table></div>` : ""}
      ${no.nifty_gap_pct != null ? `<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px"><div><h3>Expected to open highest</h3><div class="table-wrap"><table><thead><tr><th>Stock</th><th class="r">Open</th><th class="r">Normal</th><th></th></tr></thead><tbody>${(no.up || []).slice(0, 8).map(gapRow).join("")}</tbody></table></div></div>
        <div><h3>Expected to open lowest</h3><div class="table-wrap"><table><thead><tr><th>Stock</th><th class="r">Open</th><th class="r">Normal</th><th></th></tr></thead><tbody>${(no.down || []).slice(0, 8).map(gapRow).join("")}</tbody></table></div></div></div>
        ${(no.sectors || []).length ? `<p class="small">Sectors: ${no.sectors.map((x) => `<span class="nw" style="display:inline-block;margin-right:10px">${esc(x.sector)} <span class="${x.gap_pct >= 0 ? "up" : "down"}">${x.gap_pct >= 0 ? "+" : ""}${x.gap_pct}%</span></span>`).join("")}</p>` : ""}` : ""}`
    : `<p class="muted">${esc(no.why || "Builds itself after the big-move model.")}</p>`;
  const mapSym = (LS.get("map_sym", "NIFTY") || "NIFTY").toUpperCase();
  main.innerHTML = `<div class="toolbar"><div><h1 class="page-title">Moves &amp; news</h1><p class="lede" style="margin-bottom:0">How big a move is coming, not which way: today's expected index range, the chance of a 20% option move in the next hour, how each kind of company news moved stocks, and which stocks move together. Built from the 1-minute option history and NSE's announcements; information only.</p></div></div>
    <h2>Market temperature</h2>
    ${tp && tp.temp != null ? `${tempHtml(tp)}${tLine}${(tp.sectors || []).length ? `<p class="small">${tp.sectors.map(sectorRow).join("")}</p>` : ""}<p class="note">Red / green says who is in charge now; it does not tell the next hour's direction (checked on 515 days: right 50.6-53%). Heat does tell the next hour's size: Nifty moved 0.30 of a typical day in the coolest fifth of moments, 0.54 in the hottest.</p>` : `<p class="muted">Shows while the scanner runs (market hours).</p>`}
    <h2>Option buyer's map</h2>
    <div class="toolbar" style="margin:0 0 8px"><div class="seg">${["NIFTY", "BANKNIFTY"].map((x) => `<button data-map="${x}" aria-pressed="${x === mapSym}">${x === "NIFTY" ? "Nifty" : "Bank Nifty"}</button>`).join("")}</div>
      <form id="map-form" style="display:flex;gap:6px"><input id="map-sym" placeholder="Any F&amp;O stock" value="${["NIFTY", "BANKNIFTY"].includes(mapSym) ? "" : esc(mapSym)}" style="width:150px" aria-label="Symbol"><button class="btn">Show</button></form></div>
    <div id="map-body"><p class="muted">Loading…</p></div>
    <h2>Next opening map</h2>${noHtml}
    ${(v.gapfill || []).length ? `<h3>Gap fill by gap size <span class="muted small">every F&amp;O stock and index, ${esc(daySpan(v.gapfill_dates) || "recorded days")}, against the official close</span></h3>${gapFillTable(v.gapfill, v.fill_within)}` : ""}
    <h2>Today's expected move</h2>
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px">${emCards}</div>
    ${vix16Line(v.vix16)}${vix16Table(v.vix16)}
    ${mt.years ? `<p class="small muted">Tested year by year on years the model never saw (old history, kept as a learning; the model waits for enough recorded days to retrain) (${mt.years.map((y) => y.year).join(", ")}): days it called biggest moved <b>${mt.top_fifth_x}x</b> a normal day, days it called quietest <b>${mt.bottom_fifth_x}x</b>; average miss ${mt.mae} vs ${mt.mae_naive} for "a normal day" (a small improvement). Scheduled days use their own history${(mt.events || {}).ev_budget ? `: Budget days moved ${mt.events.ev_budget.x}x normal (${mt.events.ev_budget.n} days), RBI policy days ${((mt.events || {}).ev_rbi || {}).x}x` : ""}.</p>` : ""}
    ${liveRows ? `<div class="table-wrap"><table><thead><tr><th>Day</th><th>Index</th><th class="r">Forecast</th><th class="r">Usual band</th><th class="r">Real day</th><th class="r">Band</th></tr></thead><tbody>${liveRows}</tbody></table></div><p class="small muted">${live.inside} of ${live.graded} graded days inside the band.</p>` : ""}
    <h2>Big move ahead <span class="muted small">kept on every alert, no account trades on it</span></h2>
    ${bm.ok ? `<p class="small">Unseen days from ${esc(bm.test_from || "")} (${fk(bm.rows)} moments, ${bm.symbols} symbols): the score sorts how far the at-the-money option goes in the next hour (AUC ${((bt.y_any || {}).auc) ?? "–"}). It does not say which way: calls ${((bt.win_CE || {}).auc) ?? "–"}, puts ${((bt.win_PE || {}).auc) ?? "–"}, and a high score means big losses as often as big wins.</p>${bmTable}
      <p class="note">Checked before release: buying at the highest scores looked good on traded prices but lost on the recorded bid / ask (56 straddles on 23 Nov: −7.6% on average; most high scores come on expiry days, where the spread is 5%+ a side). Among the conviction model's 50+ alerts it did not separate wins from losses. Recorded for the live record only.</p>`
      : `<p class="muted">${esc(bm.why || "Learns by itself from the option history (about 25 minutes the first time).")}</p>`}
    <h2>How company news moved stocks</h2>
    ${nw.ok ? `<p class="small">${fk(nw.matched)} NSE announcements of F&amp;O stocks (${esc(nw.first || "")} to ${esc(nw.last || "")}) next to the stock's own price and options. Size: market hours = the next hour's move vs a normal hour; market shut = the next open's gap vs a normal gap. Up share compared with the same stocks' other days. Options: at-the-money call / put reaching +20% before −20% within the hour (market shut: from 09:30).</p>
      <div class="table-wrap"><table><thead><tr><th>Kind</th><th>When</th><th class="r">Items</th><th class="r">Size</th><th class="r">Went up</th><th class="r">Call / put +20%</th><th class="r">Flat</th><th>What it says</th></tr></thead><tbody>${nrows.map(newsRow).join("") || `<tr><td colspan="8" class="muted">Nothing yet.</td></tr>`}</tbody></table></div>
      <p class="note">Normal moments: options flat ${p100((nw.base_market || {}).flat)} of the time, call / put +20% ${p100((nw.base_market || {}).win_CE)} / ${p100((nw.base_market || {}).win_PE)}. News mostly tells you a move is coming (results in market hours: the stock moves about 3.5x a normal hour), rarely which way.</p>`
      : `<p class="muted">${esc(nw.why || "Builds itself after the big-move model (reads NSE's announcements once, then only new days).")}</p>`}
    <h2>Stocks that move together</h2>
    ${pr.ok ? `<p class="small">Correlation of 5-minute moves over the last ${pr.days || 60} days, ${pr.stocks} stocks; the median stock's closest peer: ${pr.median_peer_corr}. Each alert keeps how many of its stock's 5 closest peers and Nifty moved its way in the last 10 minutes.</p>
      <p class="small">${pairs}</p>
      ${br.break_days ? `<p class="small">What breaks the link: on the ${fk(br.break_days)} days a stock moved far from its peers, it had company news that day or the evening before <b>${p100(br.news_on_break)}</b> of the time, against ${p100(br.news_on_other)} on other days${Object.keys(br.kinds_on_break || {}).length ? ` (most often: ${esc(Object.keys(br.kinds_on_break).slice(0, 4).map(label).join(", "))})` : ""}.</p>` : ""}
      ${today ? `<h3>Away from their group today</h3><div class="table-wrap"><table><thead><tr><th>Stock</th><th class="r">Its move</th><th class="r">Peers</th><th class="r">Gap</th><th>Closest peers</th></tr></thead><tbody>${today}</tbody></table></div>` : ""}
      <p class="note">${esc(pr.note || "")}</p>`
      : `<p class="muted">${esc(pr.why || "Builds itself after the big-move model.")}</p>`}`;
  main.querySelectorAll("tr[data-sym]").forEach((r) => r.onclick = () => { location.hash = `#/chart?s=${encodeURIComponent(r.dataset.sym)}`; });
  main.querySelectorAll("[data-map]").forEach((b) => b.onclick = () => { LS.set("map_sym", b.dataset.map); pageMoves(); });
  $("#map-form").onsubmit = (ev) => { ev.preventDefault(); const x = ($("#map-sym").value || "").trim().toUpperCase(); if (x) { LS.set("map_sym", x); pageMoves(); } };
  loadMap(mapSym);
  L.pageTimer = setTimeout(() => state.page === "moves" && pageMoves(), 120000);
}

/* 4.00 Proof: the few written setups, judged only on the days after they were written (lab/proof.py) */
async function pageProof() {
  stopPageTimer();
  const v = await api("/api/proof"), bar = v.bar || {}, looks = bar.looks || [];
  const pc = (x) => x == null ? "–" : `<span class="${x > 0 ? "up" : x < 0 ? "down" : ""}">${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x).toFixed(1)}%</span>`;
  const PILL = { proven: `<span class="pill p-up">proven</span>`, trial: `<span class="pill p-amber">on trial</span>`, dropped: `<span class="pill p-down">dropped</span>` };
  const order = { proven: 0, trial: 1, dropped: 2 };
  const rows = (v.cards || []).map((x) => ({ ...x, j: x.verdict || { state: "trial", now: {}, before: {}, market_days: 0, missing: [], next_look: looks[0] } }))
    .sort((a, b) => order[a.j.state] - order[b.j.state]);
  const count = (s) => rows.filter((x) => x.j.state === s).length;
  const result = (s) => !s || !s.trades ? `<span class="muted">no trade yet</span>`
    : `<b>${pc(s.avg)}</b><br><small class="muted">${s.trades} trades, ${s.days} days, ${s.won}% won<br><span class="nw">${s.rupees < 0 ? "−" : "+"}₹${Math.abs(s.rupees).toLocaleString("en-IN")}</span> with 1 lot each</small>`;
  const status = (x) => x.j.state === "proven" ? `Proven on ${esc(dayLabel(x.j.on))}`
    : x.j.state === "dropped" ? `Dropped on ${esc(dayLabel(x.j.on))}: ${esc(x.j.missing.join("; "))}`
    : `Day ${x.j.market_days}; next look after day ${x.j.next_look || "–"}${x.j.luck_all != null || x.j.market_days >= looks[0] ? `<br>last look: ${esc(x.j.missing.join("; "))}` : ""}`;
  const row = (x) => `<li class="proof-card"><div class="proof-what"><h3>${esc(x.name)} ${PILL[x.j.state]}</h3>
      <p>${esc(x.words)}.</p><p class="muted">${esc(x.why || "")}</p>
      <p class="muted">Written by ${esc(x.by || "")}, counted from ${esc(dayLabel(x.from))}. ${status(x)}${x.source ? `<br>Source: ${esc(x.source)}` : ""}</p></div>
      <dl class="proof-nums"><div><dt>Since it was written</dt><dd>${result(x.j.now)}</dd></div>${x.j.without ? `<div><dt>Condition not met</dt><dd>${result(x.j.without)}</dd></div>` : ""}<div><dt>Earlier, not counted</dt><dd>${result(x.j.before)}</dd></div></dl></li>`;
  const g = (v.groups || {})[v.shown] || {};
  const NAMES = { index: "Nifty", market: "Whole market", sector: "Sector", news: "News", time: "Time of the buy", weekday: "Weekday", stock: "Stock" };
  const by = L.proofBy && g[L.proofBy] ? L.proofBy : "index";
  const grp = (g[by] || []).map((r) => `<tr><td>${esc(r.name)}${r.few ? ` <span class="pill">too few</span>` : ""}</td><td class="r">${pc(r.avg)}</td><td class="r">${r.trades}</td><td class="r">${r.days}</td><td class="r">${r.won}%</td></tr>`).join("");
  const last = (v.ai || {}).last;
  const aiTxt = !last ? "Not asked yet: the first search runs in the evening, after the first results."
    : `Last asked ${esc(dayLabel(last.day))}${last.web ? ", with web search" : ""}: ${last.new} new${(last.refused || []).length ? `, ${last.refused.length} refused (${last.refused.map((r) => `${esc(r.name)}: ${esc(r.why)}`).join("; ")})` : ""}${last.why ? `. ${esc(last.why)}` : ""}.`;
  const firstName = rows.length ? esc(((v.cards || [])[0] || {}).name || "") : "";
  main.innerHTML = `<div class="toolbar"><div><h1 class="page-title">Proof</h1><p class="lede" style="margin-bottom:0">Few setups. Each is written down first and judged only on the market days after, on real bid and ask with every charge. Nothing trades from here.</p></div></div>
    <div class="kpis kpi4" style="margin:12px 0"><div class="kpi"><b class="${count("proven") ? "up" : ""}">${count("proven")}</b><span>proven</span></div>
      <div class="kpi"><b>${count("trial")}</b><span>on trial</span></div><div class="kpi"><b>${count("dropped")}</b><span>dropped</span></div>
      <div class="kpi"><b>${(v.days || []).length}</b><span>recorded days read</span></div></div>
    ${v.ok ? "" : `<div class="empty"><h2>Not run yet</h2><p>${esc(v.why || "")}</p></div>`}
    <ul class="proof-list">${rows.map(row).join("")}</ul>
    <details class="fold"><summary>What "proven" needs</summary><ul class="plain small"><li>Looked at only after ${looks.join(", ")} market days, so a lucky evening in between does not count.</li><li>At least ${bar.trades} trades, and money made after every charge.</li><li>Still money made without its three best trades.</li><li>Better than the same setup when its condition is not met.</li><li>Luck under ${Math.round(100 * (bar.p || 0))}%, after counting every look and every setup written so far.</li><li>Dropped when it clearly loses, or is not proven after ${looks[looks.length - 1] || "–"} days.</li></ul></details>
    ${Object.keys(g).length ? `<h2>Where "${firstName}" worked <small class="muted">all recorded days, 1 lot</small></h2>
    <p class="small muted" style="margin-top:-4px">To look at, not a verdict. A part that looks good here becomes a setup of its own and is judged on new days.</p>
    <div class="seg wrap" role="group" aria-label="Group by">${Object.keys(NAMES).filter((k) => (g[k] || []).length).map((k) => `<button type="button" data-pb="${k}" class="${k === by ? "on" : ""}" aria-pressed="${k === by}">${NAMES[k]}</button>`).join("")}</div>
    <div class="table-wrap" style="margin-top:8px"><table><thead><tr><th>${NAMES[by]}</th><th class="r">Average a trade</th><th class="r">Trades</th><th class="r">Days</th><th class="r">Won</th></tr></thead><tbody>${grp}</tbody></table></div>` : ""}
    <h2>New setups from Claude</h2><p class="small">Once a week Claude looks for new entries with published evidence, at most three. ${aiTxt}</p>
    ${Object.keys(v.left_out || {}).length ? `<p class="note">Days left out: ${Object.entries(v.left_out).map(([d, w]) => `${esc(dayLabel(d))} (${esc(w)})`).join(", ")}.</p>` : ""}`;
  main.querySelectorAll("[data-pb]").forEach((b) => b.onclick = () => { L.proofBy = b.dataset.pb; pageProof(); });
}

/* 3.35 Fusion Lab: every combination of what the app knows, tested on every recorded day (lab/fusionlab.py) */
async function pageFusion() {
  stopPageTimer();
  const v = await api("/api/fusion");                          // 3.47: recorded days only (the 5-year Fusion is cut)
  const r = v.run || {};
  const pc = (x) => x == null ? "–" : `<span class="${x >= 0 ? "up" : "down"}">${x >= 0 ? "+" : ""}${Number(x).toFixed(1)}%</span>`;
  // 3.36: hand-written combos (rules/fusion.json "seeds"): written before any result, one exit each, judged once
  const SEED_PILL = { passed: `<span class="pill p-up">passed</span>`, "not proven": `<span class="pill">not proven</span>`, failed: `<span class="pill p-down">failed</span>`, waiting: `<span class="pill p-amber">waiting for data</span>` };
  const seedRows = r.ok && r.seeds ? r.seeds : ((v.rules || {}).seeds || []).map((x) => ({ ...x, status: "waiting", note: "first run tonight" }));
  const seedRow = (x, i) => `<tr class="click" data-si="${i}"><td>${SEED_PILL[x.status] || SEED_PILL.waiting}</td>
      <td><b>${esc(x.name || x.id)}</b><br><small>${esc((x.atoms || []).join(" + "))}</small><br><small class="muted">${esc(x.why || "")}</small><br><small class="muted">${esc(x.how || "")}${x.note ? ` · ${esc(x.note)}` : ""}</small></td>
      <td class="r">${x.train && x.train.days ? `${pc(x.train.avg)}<br><small class="muted">${x.train.trades} trades · ${x.train.green_days}/${x.train.days} days green</small>` : "–"}</td>
      <td class="r">${x.test ? `${pc(x.test.avg)}<br><small class="muted">${x.test.trades} trades · ${x.test.green_days}/${x.test.days} green · ${x.test.p < 0.001 ? "p < 0.001" : "p " + x.test.p}</small>` : "–"}</td></tr>`;
  const seedsHtml = seedRows.length ? `<h2>Combos written before the test <small class="muted">${seedRows.length}</small></h2>
    <p class="small muted" style="margin-top:-4px">Each one names its facts and its one exit before any result; judged once on the unseen days, the p multiplied by how many were judged.</p>
    <div class="table-wrap"><table><thead><tr><th></th><th>Combo</th><th class="r">Training days</th><th class="r">Unseen days</th></tr></thead><tbody>${seedRows.map(seedRow).join("")}</tbody></table></div><div id="fu-sdetail"></div>` : "";
  if (!r.ok) {
    main.innerHTML = `<div class="toolbar"><h1 class="page-title">Fusion Lab</h1></div><p class="lede">Every alert type and every fact the app keeps (the signal's own, the market and the stock at that minute, the alert's reads and the transcripts' votes, news, the moment record), alone, in pairs and in the AI's 2-3 fact ideas, under each entry and exit, on the recorded days' real bid / ask.</p>
      <div class="empty"><h2>Not run yet</h2><p>${esc(r.why || "It runs every night after the close; the first run after this update builds it.")}</p></div>${seedsHtml}`;
    return;
  }
  const fam = Object.entries(r.families || {}).filter(([, n]) => n).map(([k, n]) => `${esc(k)} <b>${n}</b>`).join(" · ");
  const ai = r.ai_record || {};
  const row = (x, i) => `<tr class="click" data-fi="${i}"><td>${x.pass ? `<span class="pill p-up">passed</span>` : x.test && x.test.avg != null && x.test.avg > 0 ? `<span class="pill">not proven</span>` : `<span class="pill p-down">failed</span>`}${x.ai ? ` <span class="pill p-amber">AI</span>` : ""}</td>
      <td><b>${esc(x.words)}</b><br><small class="muted">${esc(x.how)}</small></td>
      <td class="r">${pc(x.train.avg)}<br><small class="muted">${x.train.trades} trades · ${x.train.green_days}/${x.train.days} days green</small></td>
      <td class="r">${x.test ? `${pc(x.test.avg)}<br><small class="muted">${x.test.trades} trades · ${x.test.green_days}/${x.test.days} green · ${x.test.p < 0.001 ? "p < 0.001" : "p " + x.test.p}</small>` : "–"}</td></tr>`;
  const ideas = (v.ideas || []).map((x) => `<li>${x.scenario ? `<span class="pill p-amber">scenario</span> ` : ""}<b>${esc([(x.atoms || []).join(" + "), x.entry_words ? "entry: " + x.entry_words : "", x.exit_words ? "exit: " + x.exit_words : ""].filter(Boolean).join(" · "))}</b> <small class="muted">${esc(x.why || "")}</small></li>`).join("");
  const runs = (v.runs || []).slice(0, 12).map((x) => `<tr><td class="nw">${esc(madeAt(x.as_of))}</td><td class="r">${x.days}</td><td class="r">${fk(x.signals)}</td><td class="r">${fk(x.setups)}</td><td class="r">${x.passes}</td><td class="small">${esc(x.best || "")}</td></tr>`).join("");
  main.innerHTML = `<div class="toolbar"><div><h1 class="page-title">Fusion Lab</h1><p class="lede" style="margin-bottom:0">Every combination of what the app knows, tested on every recorded day's real bid / ask. Picked on the first ${r.train_days.length} days only, judged on the ${r.test_days.length} later days it never saw. Paper only.</p></div></div>
    <div class="kpis kpi4" style="margin:12px 0"><div class="kpi"><b>${r.days.length}</b><span>recorded days · ${fk(r.signals)} signals</span></div>
      <div class="kpi"><b>${fk(r.setups)}</b><span>setups tried (${fk(r.combos)} combos × ${r.ways} entries / exits)</span></div>
      <div class="kpi"><b class="${r.passes ? "up" : ""}">${r.passes}</b><span>passed on the unseen days · ${(r.live_picks || []).length} in the paper account</span></div>
      <div class="kpi"><b>${r.ai_combos}</b><span>AI combos this run · ${ai.passed || 0} passed vs ${ai.grid_passed || 0} from the grid</span></div></div>
    <p class="small">Facts used: ${fam}. Moment record kept for ${v.moments_days} day${v.moments_days === 1 ? "" : "s"}${v.moments_first ? ` since ${esc(dayLabel(v.moments_first))}` : ""}. Last run ${dateTime(new Date(r.as_of * 1000).toISOString())} (${r.secs} s).${(r.bad_days || []).length ? ` Left out: ${r.bad_days.map((b) => `${esc(dayLabel(b.day))} (option quotes look broken: median spread ${(b.spread * 100).toFixed(1)}%)`).join(", ")}.` : ""}</p>
    ${seedsHtml}
    ${waysHtml(r, pc)}
    <h2>Best setups on the training days, judged on the unseen days</h2>
    <div class="table-wrap"><table><thead><tr><th></th><th>Setup</th><th class="r">Training days</th><th class="r">Unseen days</th></tr></thead><tbody>${(r.top || []).map(row).join("") || `<tr><td colspan="4" class="muted">Nothing had enough trades.</td></tr>`}</tbody></table></div>
    <div id="fu-detail"></div>
    ${ideas ? `<details class="fold"><summary>The AI's ideas (${v.ideas.length})</summary><ul class="plain small">${ideas}</ul><p class="small muted">The AI sees the training days only, never the unseen ones; its combos face the same test.</p></details>` : ""}
    ${runs ? `<details class="fold"><summary>Every run (${v.runs.length})</summary><div class="table-wrap"><table><thead><tr><th>Night</th><th class="r">Days</th><th class="r">Signals</th><th class="r">Setups</th><th class="r">Passed</th><th>Best on training</th></tr></thead><tbody>${runs}</tbody></table></div></details>` : ""}
    <p class="note">${esc(r.note || "")} With few recorded days most setups fail; each new day is added every night, so the test gets stronger month by month.</p>`;
  main.querySelectorAll("tr[data-fi]").forEach((t) => t.onclick = () => {
    const x = r.top[Number(t.dataset.fi)];
    const days = Object.entries(x.by_day || {}).map(([d, [a, n]]) => `<span class="nw" style="display:inline-block;margin:2px 12px 2px 0">${esc(dayShort(d))} ${pc(a)} <small class="muted">×${n}${r.test_days.includes(d) ? " · unseen" : ""}</small></span>`).join(" ");
    $("#fu-detail").innerHTML = `<div class="panel tight" style="margin:10px 0"><b>${esc(x.words)}</b><br><small class="muted">${esc(x.how)}${x.live_ready ? "" : " · uses facts the live account cannot see yet (news)"}</small><p class="small" style="margin:6px 0 0">Average net a trade, day by day: ${days}</p></div>`;
  });
  main.querySelectorAll("tr[data-si]").forEach((t) => t.onclick = () => {
    const x = seedRows[Number(t.dataset.si)];
    const days = Object.entries(x.by_day || {}).map(([d, [a, n]]) => `<span class="nw" style="display:inline-block;margin:2px 12px 2px 0">${esc(dayShort(d))} ${pc(a)} <small class="muted">×${n}${(r.test_days || []).includes(d) ? " · unseen" : ""}</small></span>`).join(" ");
    $("#fu-sdetail").innerHTML = `<div class="panel tight" style="margin:10px 0"><b>${esc(x.name || x.id)}</b><br><small class="muted">${esc(x.words || (x.atoms || []).join(" + "))} · ${esc(x.how || "")}</small><p class="small" style="margin:6px 0 0">${days ? `Average net a trade, day by day: ${days}` : esc(x.note || "No trades yet.")}</p></div>`;
  });
}

/* 3.37 / 3.38 Level play: every entry x exit on every signal, ranked by the training days (judged on the unseen days),
   and where the money goes */
function waysHtml(r, pc) {
  const wt = r.ways_table;
  if (!wt || !wt.ways) return "";
  const cells = wt["every signal"] || [];
  const rows = wt.ways.map((w, i) => ({ w, c: cells[i] || {} })).filter((x) => x.c.train != null)
    .sort((a, b) => b.c.train - a.c.train);
  const pills = (w) => `${w.ai ? `<span class="pill p-amber">AI</span> ` : ""}${w.entry[0] === "level" || ["confirm5", "retest", "trail"].includes(w.entry[0]) ? `<span class="pill">waits</span> ` : ""}${w.exit_kind === "level" ? `<span class="pill">chart exit</span> ` : ""}${w.exit_kind === "ladder" ? `<span class="pill">exit ladder</span> ` : ""}`;
  const tr = (x) => `<tr><td>${pills(x.w)}<small><b>Entry:</b> ${esc(x.w.entry_words)}<br><b>Exit:</b> ${esc(x.w.exit_words)}</small></td>
      <td class="r">${pc(x.c.train)}<br><small class="muted">${fk(x.c.train_trades)}</small></td>
      <td class="r">${x.c.test == null ? "–" : pc(x.c.test)}<br><small class="muted">${fk(x.c.test_trades)}</small></td></tr>`;
  const head = `<thead><tr><th>Entry and exit</th><th class="r">Training days</th><th class="r">Unseen days</th></tr></thead>`;
  const nAi = rows.filter((x) => x.w.ai).length;
  const dg = r.drag;
  const dragTxt = dg ? `<p class="small">Where an average signal's money goes (bought at once, held 60 min, ${dg.days} days): the option's own move ${pc(dg.mid)}, the spread ${pc(dg.spread)}, the fees ${pc(dg.fees)} = ${pc(dg.net)} a trade. A setup has to move the option more than ${Math.abs(dg.spread + dg.fees).toFixed(1)}% before it earns anything.</p>` : "";
  return `<h2>Entries and exits compared <small class="muted">${rows.length} ways · every signal</small></h2>
    <p class="small muted" style="margin-top:-4px">Average net a signal, best on the training days first, then what it made on the unseen days. "Waits" entries buy only when the market does something (a bounce off or a break of a level, a 5-minute close, a retest, a trailing buy-stop); "chart exit" sells when the stock's chart says so, at the option's bid that minute; an "exit ladder" gives back less of the gain the bigger it gets (3.44).${nAi ? ` ${nAi} ways come from the AI's scenarios.` : ""}${r.level_signals ? ` ${fk(r.level_signals)} signals had the stock's recorded bars for chart levels.` : ""}</p>
    ${dragTxt}
    <div class="table-wrap"><table>${head}<tbody>${rows.slice(0, 10).map(tr).join("")}</tbody></table></div>
    ${rows.length > 10 ? `<details class="fold"><summary>All ${rows.length} ways</summary><div class="table-wrap"><table>${head}<tbody>${rows.slice(10).map(tr).join("")}</tbody></table></div></details>` : ""}`;
}

/* 3.34 Activity: every process on the page it belongs to (live/activity.py): live, shadow, background, nightly; state,
   progress and numbers. One row component for the Activity page and the "behind this page" box. */
const ACT_KIND = { live: "live", shadow: "shadow", background: "background", nightly: "nightly Lab" };
const ACT_STATE = { running: "Running", ok: "Done", waiting: "Waiting", idle: "Idle", never: "Not run yet", off: "Off", failed: "Failed", unknown: "Unknown" };
function actRow(r) {
  const p = r.progress != null ? Math.round(r.progress * 100) : null;
  return `<li class="act st-${esc(r.state || "unknown")}">
    <span class="act-dot" title="${esc(ACT_STATE[r.state] || r.state || "")}"></span>
    <span class="act-name"><b>${esc(r.name)}</b> <span class="act-kind k-${esc(r.kind)}">${esc(ACT_KIND[r.kind] || r.kind)}</span><br><small class="muted">${esc(r.what || "")}</small></span>
    <span class="act-text">${esc(ACT_STATE[r.state] || r.state || "")}${r.text ? ` · ${esc(r.text)}` : ""}${p != null ? `<span class="act-bar" role="progressbar" aria-valuenow="${p}" aria-valuemin="0" aria-valuemax="100"><i style="width:${p}%"></i></span>` : ""}</span>
    <span class="act-num">${r.num ? esc(r.num) : ""}${r.at ? `<br><small class="muted">${esc(r.at)}</small>` : ""}${r.next ? `<br><small class="muted">next: ${esc(r.next)}</small>` : ""}</span></li>`;
}
function actSummary(v) {
  const bits = [];
  if (v.running) bits.push(`<b>${v.running}</b> running`);
  if (v.problems) bits.push(`<b class="down">${v.problems}</b> need a look`);
  const sh = v.groups.reduce((n, g) => n + g.items.filter((r) => r.kind === "shadow").length, 0);
  if (sh) bits.push(`${sh} in shadow`);
  return bits.join(" · ") || "all quiet";
}
async function pageActivity() {
  stopPageTimer();
  const v = await api("/api/activity");
  const f = LS.get("act_f", "all");
  const keep = (r) => f === "all" ? true : f === "running" ? r.state === "running" || r.state === "waiting"
    : f === "problems" ? ["failed", "unknown"].includes(r.state) : r.kind === f;
  const groups = v.groups.map((g) => ({ ...g, items: g.items.filter(keep) })).filter((g) => g.items.length);
  main.innerHTML = `<div class="toolbar"><div><h1 class="page-title">Activity</h1><p class="lede" style="margin-bottom:0">Everything the app runs, on the page it belongs to: live parts, shadow models (they record, nothing trades on them), background jobs and the Lab's nightly work. ${actSummary(v)}.</p></div></div>
    <div class="seg" style="margin:8px 0 14px;flex-wrap:wrap">${[["all", "All"], ["running", "Running"], ["shadow", "Shadow"], ["background", "Background"], ["nightly", "Nightly Lab"], ["problems", "Need a look"]].map(([k, l]) => `<button data-af="${k}" aria-pressed="${f === k}">${l}</button>`).join("")}</div>
    ${groups.map((g) => `<h2><a href="${g.href}">${esc(g.label)}</a> <small class="muted">${g.items.length}</small></h2><ul class="acts">${g.items.map(actRow).join("")}</ul>`).join("") || `<p class="muted">Nothing here right now.</p>`}
    <p class="note">Updates every 10 seconds. A Lab job's progress bar appears while it runs; automatic Lab work waits for the market to close.</p>`;
  main.querySelectorAll("[data-af]").forEach((b) => b.onclick = () => { LS.set("act_f", b.dataset.af); pageActivity(); });
  L.pageTimer = setTimeout(() => state.page === "activity" && pageActivity(), 10000);
}
async function loadBehind(page) {
  const el = document.getElementById("behind");
  if (!el) return;
  clearTimeout(L.behindTimer);
  if (page === "activity") { el.innerHTML = ""; return; }
  let v; try { v = await api(`/api/activity?page=${encodeURIComponent(page)}`); } catch (_) { el.innerHTML = ""; return; }
  if (state.page !== page) return;
  const rows = v.groups.flatMap((g) => g.items);
  if (!rows.length) { el.innerHTML = ""; return; }
  const open = LS.get("behind_open", false);
  el.innerHTML = `<details class="fold behind-box" ${open ? "open" : ""}><summary>Behind this page: ${actSummary(v)} <small class="muted">(${rows.length} processes)</small></summary>
    <ul class="acts">${rows.map(actRow).join("")}</ul><p class="small muted" style="margin:6px 0 0"><a href="#/activity">Everything the app runs →</a></p></details>`;
  const d = el.querySelector("details"); if (d) d.ontoggle = () => LS.set("behind_open", d.open);
  L.behindTimer = setTimeout(() => state.page === page && loadBehind(page), 20000);
}
async function loadActBadge() {
  const a = document.getElementById("rail-act"); if (!a) return;
  let v; try { v = await api("/api/activity"); } catch (_) { return; }
  a.hidden = !(v.running || v.problems);
  a.innerHTML = `${v.running ? `<span class="act-dot st-running-dot"></span> ${v.running} running` : ""}${v.problems ? ` <span class="down">· ${v.problems} need a look</span>` : ""}`;
}
document.addEventListener("DOMContentLoaded", () => { loadActBadge(); setInterval(loadActBadge, 30000); });

function companyCard(c) {
  const r = c.results || {};
  if (r.error) return `<p class="muted small">${esc(r.error)}</p>`;
  const q = (r.quarters || []).slice(0, 5);
  const qt = q.length ? `<table class="mini"><thead><tr><th>Quarter</th><th class="r">Revenue</th><th class="r">Profit</th><th class="r">Margin</th><th class="r">EPS</th></tr></thead><tbody>${q.map((x) => `<tr><td>${new Date(x.quarter_end + "T00:00:00").toLocaleDateString("en-IN", { month: "short", year: "2-digit" })}</td><td class="r">${x.revenue_cr != null ? fk(Math.round(x.revenue_cr)) : "–"}</td><td class="r">${x.profit_cr != null ? fk(Math.round(x.profit_cr)) : "–"}</td><td class="r">${x.margin_pct ?? "–"}%</td><td class="r">${x.eps ?? "–"}</td></tr>`).join("")}</tbody></table>
    <p class="small muted" style="margin:4px 0">₹ crore, ${esc(q[0].basis)}${r.yoy ? ` · latest vs a year ago: revenue ${fpc(r.yoy.revenue_pct)}, profit ${r.yoy.profit_pct != null ? fpc(r.yoy.profit_pct) : "–"}` : ""}</p>` : `<p class="muted small">No results found.</p>`;
  const ins = (c.insiders || []).filter((x) => x.market).slice(0, 4);
  const it = ins.length ? `<h4 style="margin:10px 0 4px">Insider trades</h4><ul class="plain small">${ins.map((x) => `<li>${esc(dayLabel((x.filed || "").slice(0, 10)))} <b class="${x.side === "Buy" ? "up" : "down"}">${esc(x.side)}</b> ${cr(x.value)} · ${esc(x.person)} <span class="muted">(${esc(x.category)})</span></li>`).join("")}</ul>` : "";
  return qt + it;
}

/* ---------------- Claude reviews (Test & research) and the "Powered by Claude" line */
L.ai = null;
async function aiStatus(force = false) {
  if (!force && L.ai && Date.now() - L.ai._at < 60000) return L.ai;
  try { L.ai = { ...(await api("/api/ai/status")), _at: Date.now() }; } catch (_) { L.ai = L.ai || { enabled: false, _at: Date.now() }; }
  railAI();
  return L.ai;
}
const isClaude = (a) => a && String(a.provider || "").startsWith("claude");
function railAI() {
  const el = $("#rail-ai"); if (!el || !L.ai) return;
  const a = L.ai, mdl = { opus: "Opus", sonnet: "Sonnet", haiku: "Haiku" }[a.model] || "";
  el.innerHTML = !a.enabled ? `<a href="#/connect" class="muted">AI: not connected</a>`
    : isClaude(a) ? `<span class="ai-by">✦ Powered by Claude${mdl ? " " + mdl : ""}</span><small>${a.provider === "claude_pro" ? "your Pro plan" : "Claude API"}</small>`
    : `<span class="ai-by">AI: ${esc(a.label)}</span>`;
}
function aiReviewBox(topic, title) {
  return `<div class="panel ai-review" data-topic="${topic}"><div class="toolbar" style="margin:0"><div><h3 style="margin:0">${esc(title)}</h3>
      <p class="small muted" style="margin:2px 0 0">A sceptical research read of these numbers: what they say, how far to trust them, what to test next. Uses your connected AI.</p></div>
      <button class="btn" type="button" data-ai-review="${topic}">✦ Ask Claude</button></div><div class="ai-review-out"></div></div>`;
}
function bindAIReview(root, getData) {
  aiStatus().then((a) => root.querySelectorAll("[data-ai-review]").forEach((b) => { b.textContent = isClaude(a) ? "✦ Ask Claude" : a.enabled ? "AI review" : "Connect AI first"; }));
  root.querySelectorAll("[data-ai-review]").forEach((b) => b.onclick = async () => {
    const box = b.closest(".ai-review"), out = box.querySelector(".ai-review-out");
    const a = await aiStatus();
    if (!a.enabled) { location.hash = "#/connect"; return; }
    b.disabled = true; const t = b.textContent; b.textContent = "Thinking…";
    out.innerHTML = `<p class="muted small">Claude is reading the numbers… (Opus can take up to a minute)</p>`;
    try {
      const r = await post("/api/ai/review", { topic: b.dataset.aiReview, data: getData ? getData() : null });
      out.innerHTML = `<div class="ai-text">${fmtAI(r.text)}</div><p class="small muted" style="margin:6px 0 0">${esc(r.by)} · ${r.secs}s · a review, not advice. Test before trusting.</p>`;
    } catch (e) { out.innerHTML = `<p class="down small">${esc(e.message)}</p>`; }
    b.disabled = false; b.textContent = t;
  });
}

/* ---------------- Time Machine: test a trade plan before taking it */
const TM = { setup: null, last: null };
const tmTime = (bar) => { const m = 555 + 5 * bar; return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`; };

async function pageTimeMachine() {
  stopPageTimer();
  const qp = new URLSearchParams(location.hash.split("?")[1] || "");
  let setup;
  try { setup = await api("/api/timemachine/setup"); } catch (e) { setup = { symbols: [{ sym: "NIFTY" }, { sym: "BANKNIFTY" }], alerts: [] }; }
  TM.setup = setup;
  const keep = LS.get("tm_form", {}) || {};
  const sym = (qp.get("s") || keep.sym || "NIFTY").toUpperCase();
  const opts = setup.symbols.map((x) => `<option value="${esc(x.sym)}" ${x.sym === sym ? "selected" : ""}>${esc(x.sym)}${x.ltp ? " · " + fx(x.ltp) : ""}</option>`).join("");
  const r5 = (t) => { const [h, m] = t.split(":").map(Number); const x = Math.ceil((h * 60 + m) / 5) * 5; return `${String(Math.floor(x / 60)).padStart(2, "0")}:${String(x % 60).padStart(2, "0")}`; };
  const nowHM = setup.now && setup.now >= "09:20" && setup.now < "15:10" ? r5(setup.now) : "";
  main.innerHTML = `<div class="toolbar"><div><h1 class="page-title">Time Machine</h1>
      <p class="lede" style="margin-bottom:0">Test a trade before you take it. The rest of the day is replayed 10,000 times from this stock's own last 60 sessions (same time of day), and the same plan is checked on each real past session.</p></div></div>
    <div class="tm-grid">
      <form class="panel tm-form" id="tm-form" autocomplete="off" novalidate>
        <label class="field">Stock or index<select id="tm-sym">${opts}</select></label>
        <div class="field-group"><span class="field-label">Direction</span>
          <div class="seg" role="group" aria-label="Direction"><button type="button" data-dir="up" aria-pressed="true">▲ Long (price up)</button><button type="button" data-dir="down" aria-pressed="false">▼ Short (price down)</button></div></div>
        <div class="tm-three">
          <label class="field">Entry<input type="text" id="tm-entry" inputmode="decimal"></label>
          <label class="field">Stop<input type="text" id="tm-stop" inputmode="decimal"></label>
          <label class="field">Target<input type="text" id="tm-target" inputmode="decimal"></label>
        </div>
        <p class="small muted tm-quick">Quick fill: stop <select id="tm-qs" aria-label="Stop distance">${[0.3, 0.5, 0.75, 1, 1.5].map((v) => `<option value="${v}" ${v === 0.5 ? "selected" : ""}>${v}%</option>`).join("")}</select> away, target <select id="tm-qr" aria-label="Target in R">${[1, 1.5, 2, 3].map((v) => `<option value="${v}" ${v === 2 ? "selected" : ""}>${v}R</option>`).join("")}</select> <button type="button" class="link-btn" id="tm-fill">Fill</button></p>
        <label class="field">Entry time<input type="time" id="tm-start" min="09:20" max="15:10" step="300" value="${esc(qp.get("t") || nowHM || keep.start || "09:30")}"><small>Bars after this time are replayed up to the 15:15 square-off.</small></label>
        <button class="btn primary" type="submit" id="tm-run">Run 10,000 replays</button>
        <button class="btn" type="button" id="tm-scan">Find a better stop &amp; target</button>
        <p class="small muted" id="tm-plan-note" style="margin:0"></p>
      </form>
      <section id="tm-result" class="tm-result" aria-live="polite">${tmEmpty()}</section>
    </div>
    <h2>Test today's alerts <span class="muted small">alerts with a stop and a target</span></h2>
    <div class="table-wrap"><table><thead><tr><th>Time</th><th>Stock</th><th>Alert</th><th class="r">Entry</th><th class="r">Stop</th><th class="r">Target</th><th class="r">R:R</th><th></th></tr></thead>
      <tbody>${setup.alerts.map((a) => `<tr><td>${hm(a.ts)}</td><td><b>${esc(a.sym)}</b></td><td>${arrow(a.direction)} ${esc(a.title)}</td><td class="r">${fx(a.entry)}</td><td class="r">${fx(a.stop)}</td><td class="r">${fx(a.target)}</td><td class="r">${a.rr ?? "–"}</td><td class="r"><button class="link-btn" data-tma="${a.id}">Test</button></td></tr>`).join("") || `<tr><td colspan="8" class="muted">No alert with a stop and target yet today. Start the scanner (Live), or type a plan above.</td></tr>`}</tbody></table></div>
    <h2>Your recent tests</h2><div id="tm-hist"></div>
    <p class="note">How to read it: a plan with a 2R target only has to reach the target first 33% of the time to break even, so a low win rate is not bad on its own. The replays assume the next hours behave like the last 60 sessions: results days, news and events can do things those sessions never did. A test, not a prediction.</p>`;

  let dir = keep.dir === "down" ? "down" : "up";
  const segBtns = main.querySelectorAll("[data-dir]");
  const setDir = (d) => { dir = d; segBtns.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.dir === d))); planNote(); };
  segBtns.forEach((b) => b.onclick = () => setDir(b.dataset.dir));
  const ltpOf = (s2) => (TM.setup.symbols.find((x) => x.sym === s2) || {}).ltp;
  const priceOf = async (s2) => {          // live price, else the last close (scanner off / market closed)
    const l = ltpOf(s2); if (l) return l;
    try { const r = await api(`/api/price/${encodeURIComponent(s2)}`); const x = TM.setup.symbols.find((y) => y.sym === s2); if (x) x.ltp = r.price; return r.price; } catch (_) { return null; }
  };
  const num = (id) => Number(String($(id).value).replace(/[^0-9.]/g, ""));
  const fill = () => {
    const e = num("#tm-entry") || ltpOf($("#tm-sym").value);
    if (!e) { toast("Type an entry price first"); return; }
    const sp = Number($("#tm-qs").value) / 100, r = Number($("#tm-qr").value), dd = dir === "up" ? 1 : -1;
    const dec = e >= 1000 ? 1 : 2;
    $("#tm-entry").value = e.toFixed(dec); $("#tm-stop").value = (e * (1 - dd * sp)).toFixed(dec); $("#tm-target").value = (e * (1 + dd * sp * r)).toFixed(dec);
    planNote();
  };
  function planNote() {
    const e = num("#tm-entry"), st = num("#tm-stop"), tg = num("#tm-target"), el = $("#tm-plan-note");
    if (!el) return;
    if (!e || !st || !tg) { el.textContent = ""; return; }
    const ok = dir === "up" ? st < e && e < tg : tg < e && e < st;
    if (!ok) { el.innerHTML = `<span class="down">For a ${dir === "up" ? "long" : "short"}, the stop must be ${dir === "up" ? "below" : "above"} the entry and the target ${dir === "up" ? "above" : "below"} it.</span>`; return; }
    const rr = Math.abs(tg - e) / Math.abs(e - st);
    el.innerHTML = `Risk ${(Math.abs(e - st) / e * 100).toFixed(2)}% · reward ${(Math.abs(tg - e) / e * 100).toFixed(2)}% · reward:risk <b>${rr.toFixed(2)}</b> · break-even needs the target first ${(100 / (1 + rr)).toFixed(0)}% of the time`;
  }
  ["#tm-entry", "#tm-stop", "#tm-target"].forEach((id) => $(id).addEventListener("input", planNote));
  $("#tm-fill").onclick = fill;
  $("#tm-sym").onchange = async () => { $("#tm-entry").value = ""; $("#tm-stop").value = ""; $("#tm-target").value = "";
    const l = await priceOf($("#tm-sym").value); if (l) { $("#tm-entry").value = l; fill(); } };
  const run = async () => {
    const body = { sym: $("#tm-sym").value, direction: dir, entry: num("#tm-entry"), stop: num("#tm-stop"), target: num("#tm-target"), start: $("#tm-start").value };
    if (!body.entry || !body.stop || !body.target) { toast("Fill entry, stop and target (or use Fill)"); return; }
    LS.set("tm_form", { sym: body.sym, dir, start: body.start });
    const btn = $("#tm-run"); btn.disabled = true; btn.textContent = "Replaying…";
    $("#tm-result").innerHTML = `<div class="panel"><p class="muted">Loading ${esc(body.sym)}'s last 60 sessions and replaying 10,000 times… (the first test of a stock each day takes a few seconds)</p></div>`;
    try {
      const r = await post("/api/timemachine", body);
      TM.last = r;
      $("#tm-result").innerHTML = tmResult(r) + aiReviewBox("timemachine", "Claude's read on this test");
      tmFan(r);
      bindAIReview($("#tm-result"), () => TM.last);
      const h = (LS.get("tm_hist", []) || []).filter((x) => !(x.sym === r.sym && x.entry === body.entry && x.stop === body.stop && x.target === body.target && x.start === r.start));
      h.unshift({ sym: r.sym, direction: dir, entry: body.entry, stop: body.stop, target: body.target, start: r.start, tf: r.mc.target_first, sf: r.mc.stop_first, avg: r.mc.avg_r, grade: r.verdict.grade, at: Date.now() });
      LS.set("tm_hist", h.slice(0, 10)); renderHist();
    } catch (e) { $("#tm-result").innerHTML = `<div class="panel"><p class="down"><b>Couldn't run this test.</b> ${esc(e.message)}</p></div>`; }
    btn.disabled = false; btn.textContent = "Run 10,000 replays";
  };
  $("#tm-form").onsubmit = (e) => { e.preventDefault(); run(); };
  $("#tm-scan").onclick = async () => {
    const body = { sym: $("#tm-sym").value, direction: dir, entry: num("#tm-entry") || (await priceOf($("#tm-sym").value)), start: $("#tm-start").value };
    if (!body.entry) { toast("Type an entry price first"); return; }
    const btn = $("#tm-scan"); btn.disabled = true; btn.textContent = "Testing 24 plans…";
    $("#tm-result").innerHTML = `<div class="panel"><p class="muted">Testing 24 stop/target combinations for ${esc(body.sym)} (${dir === "up" ? "long" : "short"} at ${esc(body.start)}), each 4,000 replays plus the real past…</p></div>`;
    try {
      const r = await post("/api/timemachine/scan", body);
      $("#tm-result").innerHTML = tmScan(r);
      $("#tm-result").querySelectorAll("[data-use]").forEach((b) => b.onclick = () => { const x = r.rows[Number(b.dataset.use)];
        load({ sym: r.sym, direction: r.direction, entry: r.entry, stop: x.stop, target: x.target, start: r.start }, true); });
    } catch (e) { $("#tm-result").innerHTML = `<div class="panel"><p class="down"><b>Couldn't test.</b> ${esc(e.message)}</p></div>`; }
    btn.disabled = false; btn.innerHTML = "Find a better stop &amp; target";
  };
  const load = (p, go) => {
    if ([...$("#tm-sym").options].some((o) => o.value === p.sym)) $("#tm-sym").value = p.sym;
    else { $("#tm-sym").insertAdjacentHTML("afterbegin", `<option value="${esc(p.sym)}">${esc(p.sym)}</option>`); $("#tm-sym").value = p.sym; }
    setDir(p.direction); $("#tm-entry").value = p.entry; $("#tm-stop").value = p.stop; $("#tm-target").value = p.target;
    if (p.start) $("#tm-start").value = p.start;
    planNote(); window.scrollTo({ top: 0, behavior: "smooth" }); if (go) run();
  };
  const alertPlan = (id) => { const a = TM.setup.alerts.find((x) => String(x.id) === String(id)); if (!a) return null;
    const t = hm(a.ts); return { ...a, start: t >= "09:20" && t < "15:10" ? t : "09:30" }; };
  main.querySelectorAll("[data-tma]").forEach((b) => b.onclick = () => { const p = alertPlan(b.dataset.tma); if (p) load(p, true); });
  function renderHist() {
    const h = LS.get("tm_hist", []) || [];
    const el = $("#tm-hist"); if (!el) return;
    el.innerHTML = h.length ? `<div class="table-wrap"><table><thead><tr><th>Stock</th><th>Plan</th><th>From</th><th class="r">Target first</th><th class="r">Stop first</th><th class="r">Avg</th><th></th></tr></thead><tbody>${h.map((x, i) => `<tr><td><b>${esc(x.sym)}</b></td><td>${arrow(x.direction)} ${fx(x.entry)} · stop ${fx(x.stop)} · target ${fx(x.target)}</td><td>${esc(x.start || "")}</td><td class="r up">${x.tf}%</td><td class="r down">${x.sf}%</td><td class="r"><b class="${x.avg > 0 ? "up" : x.avg < 0 ? "down" : ""}">${x.avg > 0 ? "+" : ""}${x.avg}R</b></td><td class="r"><button class="link-btn" data-tmh="${i}">Run again</button></td></tr>`).join("")}</tbody></table></div>`
      : `<p class="muted small">Your tests appear here (kept in this browser).</p>`;
    el.querySelectorAll("[data-tmh]").forEach((b) => b.onclick = () => load(h[Number(b.dataset.tmh)], true));
  }
  renderHist();
  // start state: an alert from the Alerts page, a symbol from the chart, or the last form
  const aid = qp.get("alert");
  const ap = aid ? alertPlan(aid) : null;
  if (ap) load(ap, true);
  else {
    if (keep.dir) setDir(keep.dir);
    priceOf($("#tm-sym").value).then((l) => { if (l && !$("#tm-entry").value) { $("#tm-entry").value = l; fill(); } });
    if (aid) toast("That alert is no longer in today's list: type its plan here.");
  }
}

function tmEmpty() {
  return `<div class="panel tm-empty"><h3>What you get</h3><ul class="plain small">
    <li><b>Target first / stop first / neither</b> by 15:15, out of 10,000 replays.</li>
    <li><b>Break-even check</b>: how often the target must come first for this reward:risk, against how often it did.</li>
    <li><b>Price fan</b>: where the price went in 90% of replays, bar by bar until the square-off.</li>
    <li><b>The real past</b>: the same plan on each of the last 60 sessions, at the same time of day.</li></ul>
    <p class="small muted" style="margin:8px 0 0">History: Upstox 5-minute bars when you're logged in, otherwise Yahoo Finance (free). Works for indices and every F&amp;O stock, market open or closed.</p></div>`;
}

function tmResult(r) {
  const m = r.mc, h = r.history, v = r.verdict, pl = r.plan;
  const cls = v.grade === "edge" ? "up" : v.grade === "against" ? "down" : "amber";
  const word = v.grade === "edge" ? "Leans to the target" : v.grade === "against" ? "Leans to the stop" : "No clear edge";
  return `<div class="panel tm-panel">
    <div class="tm-head"><div><b>${esc(r.sym)}</b> ${arrow(pl.direction)} ${pl.direction === "up" ? "long" : "short"} from ${fx(pl.entry)} · stop ${fx(pl.stop)} · target ${fx(pl.target)} · <b>${pl.r}R</b>
      <div class="small muted">Entry at ${esc(r.start || tmTime(pl.start_bar))} · ${m.replays.toLocaleString("en-IN")} replays to 15:15 from ${h.sessions} sessions (${esc(h.from || "")} → ${esc(h.to || "")}) · seed ${m.seed}</div></div>
      <span class="pill ${v.grade === "edge" ? "p-up" : v.grade === "against" ? "p-down" : "p-amber"}">${word}</span></div>
    <div class="tm-stack" role="img" aria-label="Target first ${m.target_first}%, neither ${m.neither}%, stop first ${m.stop_first}%">
      <i class="t" style="width:${m.target_first}%"></i><i class="n" style="width:${m.neither}%"></i><i class="s" style="width:${m.stop_first}%"></i></div>
    <div class="kpis tm-kpis"><div class="kpi"><b class="up">${m.target_first}%</b><span>Target first</span></div><div class="kpi"><b class="down">${m.stop_first}%</b><span>Stop first</span></div>
      <div class="kpi"><b>${m.neither}%</b><span>Neither by 15:15</span></div><div class="kpi"><b class="${m.avg_r > 0 ? "up" : m.avg_r < 0 ? "down" : ""}">${m.avg_r > 0 ? "+" : ""}${m.avg_r}R</b><span>Average result</span></div></div>
    <p class="tm-do ${cls}"><b>What to do:</b> ${v.grade === "edge" ? (h.avg_r > 0 ? "worth a paper trade: the replays and the real past agree." : "mixed: the replays like it but the real past doesn't. Paper-trade small, or skip.")
      : v.grade === "against" ? "skip it as planned, or tap <b>Find a better stop &amp; target</b>." : "no clear edge. Skip unless you have another reason."}</p>
    <p class="${cls}" style="margin:8px 0 4px">${esc(v.line)}</p>
    ${(v.notes || []).map((n) => `<p class="small" style="margin:2px 0">${esc(n)}</p>`).join("")}
    <p class="small" style="margin:6px 0">Break-even for ${pl.r}R: the target must come first in <b>${v.needed_pct}%</b> of decided replays; it did in <b>${v.got_pct}%</b>.</p>
    ${tmTypical(r.typical, pl.entry)}
    <div id="tm-fan" class="tm-fan"></div>
    <p class="small" style="margin:6px 0">15:15 price: median ${fx(m.close_pct[2])}, 90% of replays between ${fx(m.close_pct[0])} and ${fx(m.close_pct[4])}.</p>
    <p class="small" style="margin:6px 0"><b>Real past</b> (same time of day, same distances, ${h.sessions} sessions): ${h.target} target, ${h.stop} stop, ${h.neither} neither · average ${h.avg_r > 0 ? "+" : ""}${h.avg_r}R.</p></div>`;
}

function tmTypical(t, entry) {
  if (!t) return "";
  const pts = (p) => entry ? ` (${fx(entry * p / 100, 0)} pts)` : "";
  return `<div class="tm-typ"><b>How far it usually moves after this time</b> <span class="muted small">(median of the last 60 sessions)</span>
    <div class="tm-typ-row">${Object.entries(t).map(([k, x]) => `<span><small>${esc(k)}</small> <span class="up">+${x.up_med}%</span>${pts(x.up_med)} / <span class="down">−${x.down_med}%</span></span>`).join("")}</div>
    <p class="small muted" style="margin:4px 0 0">A target much further than the "to 15:15" figure rarely gets hit; a stop inside the 30-minute figure gets hit by noise.</p></div>`;
}

function tmScan(r) {
  const b = r.best, dir = r.direction === "up" ? "long" : "short";
  const head = r.edge
    ? `<p class="tm-do up"><b>Best plan found:</b> stop ${b.stop_pct}% away (${fx(b.stop)}), target ${b.r}R (${fx(b.target)}). Replays ${b.avg_r > 0 ? "+" : ""}${b.avg_r}R, real past ${b.past_avg_r > 0 ? "+" : ""}${b.past_avg_r}R per trade.</p>`
    : `<p class="tm-do down"><b>No stop/target combination had an edge</b> for a ${dir} on ${esc(r.sym)} at ${esc(r.start)} in the last ${r.sessions} sessions. Skip it, or try the other direction or a different time.</p>`;
  const rows = r.rows.slice(0, 10).map((x, i) => `<tr class="${i === 0 && r.edge ? "best" : ""}"><td>${x.stop_pct}% <span class="muted small">${fx(x.stop)}</span></td><td>${x.r}R <span class="muted small">${fx(x.target)}</span></td>
    <td class="r up">${x.target_first}%</td><td class="r down">${x.stop_first}%</td><td class="r"><b class="${x.avg_r > 0 ? "up" : "down"}">${x.avg_r > 0 ? "+" : ""}${x.avg_r}R</b></td>
    <td class="r ${x.past_avg_r > 0 ? "up" : "down"}">${x.past_avg_r > 0 ? "+" : ""}${x.past_avg_r}R</td><td class="r"><button class="link-btn" data-use="${r.rows.indexOf(x)}">Use</button></td></tr>`).join("");
  return `<div class="panel tm-panel"><div class="tm-head"><div><b>${esc(r.sym)}</b> ${arrow(r.direction)} ${dir} from ${fx(r.entry)} at ${esc(r.start)} · 24 plans tested</div></div>
    ${head}${tmTypical(r.typical, r.entry)}
    <div class="table-wrap" style="margin-top:10px"><table><thead><tr><th>Stop</th><th>Target</th><th class="r">Target first</th><th class="r">Stop first</th><th class="r">Replays avg</th><th class="r">Real past avg</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>
    <p class="small muted" style="margin:8px 0 0">${esc(r.note)} Ranked by the weaker of the two averages. "Use" runs the full 10,000-replay test on that plan.</p></div>`;
}

function tmFan(r) {
  const el = document.getElementById("tm-fan");
  if (!el || !window.Plotly || !r.mc.fan) return;
  const f = r.mc.fan, pl = r.plan, n = f.p50.length;
  const x = Array.from({ length: n }, (_, i) => tmTime(pl.start_bar + i + 1));
  const line = (y, color, name, dash) => ({ x: [x[0], x[n - 1]], y: [y, y], mode: "lines", line: { color, width: 1.2, dash }, name, hoverinfo: "name+y" });
  Plotly.newPlot(el, [
    { x, y: f.p95, mode: "lines", line: { width: 0 }, hoverinfo: "skip", name: "95%" },
    { x, y: f.p5, mode: "lines", line: { width: 0 }, fill: "tonexty", fillcolor: alpha(C.signal, .12), name: "90% of replays", hovertemplate: "%{y:.2f}" },
    { x, y: f.p50, mode: "lines", line: { color: C.signal, width: 2 }, name: "Median" },
    line(pl.target, C.up, "Target", "dash"), line(pl.stop, C.down, "Stop", "dash"), line(pl.entry, C.muted, "Entry", "dot"),
  ], plotLayout({ height: 260, margin: { l: 70, r: 16, t: 8, b: 36 }, hovermode: "x unified", xaxis: { gridcolor: C.grid, nticks: 8 },
    yaxis: { gridcolor: C.grid, tickformat: pl.entry >= 1000 ? ",.0f" : ",.2f" } }), plotCfg);
  plotFit(el);
}

/* ---------------- Ask Stockway: questions answered from the app's live data */
const ASK_SAMPLES = ["Bank Nifty aaj kis taraf lag raha hai, aur key levels kya hain?", "Abhi sabse strong setup kaunsa hai? Entry, stop, target ke saath.",
  "FII positioning kya bol rahi hai?", "RELIANCE mein aaj kya ho raha hai?", "Meri paper trading aaj kaisi chal rahi hai?", "Kal ke liye kya dhyan rakhna hai?"];

async function pageAsk() {
  stopPageTimer();
  let st = {};
  try { st = await api("/api/ai/status"); } catch (_) {}
  const hist = () => LS.get("ask_hist", []) || [];
  const fmt = (t) => fmtAI(t);
  const bubble = (h) => `<div class="ask-q">${esc(h.q)}</div><div class="ask-a">${h.a ? fmt(h.a) : `<p class="${h.err ? "down" : "muted"}">${esc(h.err || "Thinking…")}</p>`}${h.by ? `<p class="small muted ask-by">${esc(h.by)}${h.secs ? ` · ${h.secs}s` : ""}</p>` : ""}</div>`;
  main.innerHTML = `<div class="toolbar"><div><h1 class="page-title">Ask Stockway</h1>
      <p class="lede" style="margin-bottom:0">Ask anything about the market right now, in English or Hinglish. The answer comes from the app's own live data: indices, option chains, FII positioning, alerts, your paper trades, insider trades and world cues.</p></div>
      <div style="text-align:right"><span class="pill ${st.enabled ? "p-up" : "p-amber"}">${st.enabled ? esc(st.label) : "No AI connected"}</span>${st.enabled ? `<p class="small muted" style="margin:6px 0 0">${st.used || 0} used today</p>` : ""}</div></div>
    ${st.enabled ? "" : `<div class="banner" style="margin-top:12px">Connect an AI first: <a href="#/connect">Live setup → 4. AI</a>. Your Claude Pro plan works there (through Claude Code on this Mac), no extra payment.</div>`}
    <div class="ask-wrap">
      <div class="ask-log" id="ask-log">${hist().map(bubble).join("") || `<p class="muted">Try one of these:</p>`}</div>
      <div class="chips ask-chips" id="ask-chips">${ASK_SAMPLES.map((q) => `<button class="chip" type="button" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div>
      <form class="ask-form" id="ask-form" autocomplete="off"><input type="text" id="ask-q" placeholder="e.g. Nifty 25,300 todega kya aaj?" maxlength="800" aria-label="Your question">
        <button class="btn primary" id="ask-send">Ask</button></form>
      <p class="small muted" style="margin:6px 0 0">${hist().length ? `<button class="link-btn small" id="ask-clear" type="button">Clear chat</button> · ` : ""}Answers use the data in the app at this moment. Stockway never places orders: ideas come as alerts, paper trades or Time Machine tests.</p>
    </div>`;
  const log = $("#ask-log");
  log.scrollTop = log.scrollHeight;
  const send = async (q) => {
    q = (q || "").trim(); if (!q) return;
    const h = hist(); const item = { q }; h.push(item);
    log.innerHTML = h.map(bubble).join(""); log.scrollTop = log.scrollHeight;
    $("#ask-q").value = ""; $("#ask-send").disabled = true;
    try {
      const r = await post("/api/ask", { q, history: h.slice(-4, -1).filter((x) => x.a).map((x) => ({ q: x.q, a: x.a })) });
      Object.assign(item, { a: r.answer, by: r.by, secs: r.secs });
    } catch (e) { item.err = e.message; }
    LS.set("ask_hist", h.slice(-20));
    if (state.page !== "ask") return;
    log.innerHTML = h.map(bubble).join(""); log.scrollTop = log.scrollHeight; $("#ask-send").disabled = false; $("#ask-q").focus();
  };
  $("#ask-form").onsubmit = (e) => { e.preventDefault(); send($("#ask-q").value); };
  main.querySelectorAll("[data-q]").forEach((b) => b.onclick = () => send(b.dataset.q));
  if ($("#ask-clear")) $("#ask-clear").onclick = () => { LS.set("ask_hist", []); pageAsk(); };
  const pre = new URLSearchParams(location.hash.split("?")[1] || "").get("q");
  if (pre) send(pre);
}

/* ---------------- page: Watchlist (yours + smart picks) */
async function pageWatchlist() {
  stopPageTimer();
  const syms = await symbolList().catch(() => ({ indices: [], stocks: [] }));
  main.innerHTML = `<div class="toolbar"><div><h1 class="page-title">Watchlist</h1><p class="lede" style="margin-bottom:0">Your symbols and the system's smart picks, live on one screen. Click a name for the chart<span class="practice-only">; B / S = paper buy of the at-the-money call / put</span>.</p></div>
      <form id="wl-add" class="btn-row" style="margin:0"><input id="wl-sym" list="wl-syms" placeholder="Add symbol, e.g. RELIANCE" autocomplete="off" style="min-width:220px">
        <datalist id="wl-syms">${[...(syms.indices || []), ...(syms.stocks || [])].map((x) => `<option value="${esc(x)}">`).join("")}</datalist>
        <button class="btn primary">Add</button></form></div>
    <div id="nz-body"></div>
    <div id="wl-body"><p class="muted">Loading…</p></div>`;
  $("#wl-add").onsubmit = async (e) => { e.preventDefault(); const v = $("#wl-sym").value.trim().toUpperCase(); if (!v) return;
    try { await post("/api/watchlist", { add: v }); $("#wl-sym").value = ""; toast(`${v} added`); tick(); } catch (err) { toast(err.message); } };
  $("#wl-body").addEventListener("click", async (ev) => {
    const t = ev.target.closest("[data-wl]"); if (!t) return;
    ev.preventDefault(); const sym = t.dataset.sym, act = t.dataset.wl; t.disabled = true;
    try {
      if (act === "add" || act === "remove") { await post("/api/watchlist", { [act]: sym }); toast(act === "add" ? `${sym} added` : `${sym} removed`); }
      else { const r = await post("/api/live/paper/open", { sym, side: act }); toast(`Paper ${act === "buy" ? "BUY" : "SELL"}: ${r.label || sym} · see Paper trades`); navPnl(); }
    } catch (err) { toast(err.message); }
    t.disabled = false; tick();
  });
  const tick = async () => {
    if (state.page !== "watchlist") return;
    try { const nz = await api("/api/nazar"); if (state.page === "watchlist") drawNazar(nz); } catch (e) { /* the list is optional */ }
    try { const w = await api("/api/watchlist"); if (state.page !== "watchlist") return; drawWatchlist(w); }
    catch (e) { const el = $("#wl-body"); if (el) el.innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
    if (state.page !== "watchlist") return;
    clearTimeout(L.pageTimer); L.pageTimer = setTimeout(tick, 3000);
  };
  tick();
}

/* 3.43 Nazar list: indices, sectors and stocks under watch, why each is there, and today's movements */
function drawNazar(n) {
  const el = $("#nz-body"); if (!el || !n || !n.items) return;
  if (el.contains(document.activeElement) && document.activeElement.tagName === "SUMMARY") return;
  const pc = (v) => v == null ? "" : ` <span class="${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : ""}${v.toFixed(2)}%</span>`;
  const KIND = { index: "Index", sector: "Sector", stock: "Stock" };
  const item = (v) => `<li class="nz-item"><div><span class="pill">${KIND[v.kind] || v.kind}</span> ${v.kind === "sector" ? `<b>${esc(v.sym)}</b>` : `<a href="#/chart?s=${encodeURIComponent(v.sym)}"><b>${esc(v.sym)}</b></a>`}${pc(v.chg_pct)}${v.last ? ` <span class="pill ${v.last.side === "up" ? "p-up" : v.last.side === "down" ? "p-down" : "p-amber"}" title="${esc(v.last.words)}">moved ${hm(v.last.ts)}</span>` : ""}</div>
      <small class="muted">${esc((v.reasons || []).map((r) => r.words).join(" · "))}</small>${v.levels ? `<small class="nz-lv">Watch above <b>${fx(v.levels.h)}</b> or below <b>${fx(v.levels.l)}</b> <span class="muted">(${esc(dayLabel(v.levels.day))} high and low)</span></small>` : ""}</li>`;
  const feed = (n.feed || []).slice(0, 30).map((f) => `<tr><td class="nw">${hm(f.ts)}</td><td><span class="pill ${f.side === "up" ? "p-up" : f.side === "down" ? "p-down" : "p-amber"}">${f.side === "up" ? "▲" : f.side === "down" ? "▼" : "●"}</span> <b>${esc(f.sym)}</b> ${esc(f.words)}${f.chg_pct != null ? pc(f.chg_pct) : ""}<br><small class="muted">on the list: ${esc((f.why_listed || []).join(" · "))}</small></td></tr>`).join("");
  const restore = keepFolds(el);
  const nStocks = n.items.filter((v) => v.kind === "stock").length;
  const x = n.next || {}, rec = x.record, cd = x.candles || {}, bad = Object.keys(x.feed_errors || {});
  const nxt = `<p class="small" style="margin:6px 0 0">${rec ? `Last ${rec.days} list${rec.days > 1 ? "s" : ""}: <b>${rec.hit}</b> of ${rec.names} names were among the day's 20 biggest moves; ${rec.chance} by chance alone. ${esc(dayLabel(rec.last.day))}: ${rec.last.hit} of ${rec.last.names}${rec.last.missed && rec.last.missed.length ? `, missed ${rec.last.missed.slice(0, 6).map(esc).join(", ")}` : ""}.` : `No list graded yet: today's is kept before the open and graded after the close.`}</p>
    ${n.phase !== "live" ? `<p class="small muted" style="margin:4px 0 0">Read so far: ${cd.day ? `candles of ${esc(dayLabel(cd.day))} (${cd.src === "NSE" ? "official, from NSE" : "own recording"})` : "no daily candles yet"}, ${x.filings || 0} filings, ${x.headlines || 0} headlines.</p>` : ""}
    ${cd.error || bad.length ? `<p class="amber small">Not read: ${[cd.error ? `NSE candles (${esc(cd.error)})` : "", ...bad.map(esc)].filter(Boolean).join(", ")}.</p>` : ""}`;
  el.innerHTML = `<section class="panel" style="margin:12px 0">
    <div class="toolbar" style="margin:0"><h2 style="margin:0">👀 Nazar list <small class="muted">${n.for_day ? "for " + esc(n.for_day) : ""}</small></h2>
      <small class="muted">${esc(n.phase_words || "")}${n.telegram ? " · movements also on Telegram (at most a few an hour)" : ""}</small></div>
    ${n.audit_error ? '<p class="amber small">Opening range verification unavailable.</p>' : rangeReview(n.audit)}
    <ul class="plain nz-list">${n.items.map(item).join("") || `<li class="muted">Building…</li>`}</ul>
    <p class="small muted" style="margin:6px 0 0">${nStocks} stocks. Before the open: the last session's chart (volume, range, 20-day break), news and filings since the close, results and your watchlist. In the session also: in play at 09:20, movers and Focus alerts. It says where a move may come, not which way. Information only.</p>
    ${nxt}
    ${feed ? `<h3 style="margin:12px 0 4px">Movements ${esc(n.feed_day || "")}</h3><div class="table-wrap"><table><tbody>${feed}</tbody></table></div>` : n.phase === "live" ? `<p class="small muted">No movement in a listed name yet today.</p>` : ""}
  </section>`;
  restore();
}

function drawWatchlist(w) {
  const el = $("#wl-body"); if (!el) return;
  if (el.contains(document.activeElement) && document.activeElement.tagName === "BUTTON") return;
  const pc = (v, d = 2) => v == null ? "–" : `<span class="${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : ""}${v.toFixed(d)}%</span>`;
  const row = (r, pick) => {
    const a = r.last_alert;
    const alert = a ? `<span class="pill ${a.direction === "up" ? "p-up" : a.direction === "down" ? "p-down" : ""}">${a.direction === "up" ? "BUY" : a.direction === "down" ? "SELL" : "INFO"}</span> <small>${hm(a.ts)} ${esc(a.title)}${a.risk ? ` · risk ${esc(a.risk)}` : ""}</small>` : `<small class="muted">no alert today</small>`;
    const act = pick ? `<button class="link-btn" data-wl="add" data-sym="${esc(r.sym)}">+ Watch</button>` : `<button class="link-btn muted" data-wl="remove" data-sym="${esc(r.sym)}" title="Remove">✕</button>`;
    if (!r.live) return `<tr><td><a href="#/chart?s=${encodeURIComponent(r.sym)}"><b>${esc(r.sym)}</b></a>${pick ? `<br><small class="muted">${esc(r.why || "")}</small>` : ""}</td><td colspan="8" class="muted small">No live data (scanner off, or not in today's scan).</td><td>${act}</td></tr>`;
    return `<tr><td><a href="#/chart?s=${encodeURIComponent(r.sym)}"><b>${esc(r.sym)}</b></a> ${r.paper_open ? `<span class="pill p-amber" title="Open paper position">paper</span>` : ""}<br><small class="muted">${pick ? esc(r.why || "") : esc((r.reasons || []).join(" · "))}</small></td>
      <td class="r"><b data-lp="${esc(r.sym)}">${fx(r.spot)}</b><br><span data-lpc="${esc(r.sym)}">${pc(r.chg_pct)}</span></td>
      <td class="r">${pc(r.ret_5m)}<br><small class="muted">15m ${pc(r.ret_15m)}</small></td>
      <td class="r">${pc(r.vs_vwap_pct)}<br><small class="muted">vs VWAP</small></td>
      <td class="r">${r.rel_vol ? r.rel_vol.toFixed(1) + "×" : "–"}<br><small class="muted">volume</small></td>
      <td>${r.buildup ? `<span class="pill ${r.buildup_sign > 0 ? "p-up" : "p-down"}">${esc(r.buildup)}</span>` : "<small class='muted'>–</small>"}<br><small class="muted">IV ${r.atm_iv ? r.atm_iv.toFixed(1) : "–"} · PCR ${r.pcr != null ? r.pcr.toFixed(2) : "–"}</small></td>
      <td class="r small">${fx(r.day_l)} – ${fx(r.day_h)}<br><span class="up">${r.support ? fk(r.support) : "–"}</span> / <span class="down">${r.resistance ? fk(r.resistance) : "–"}</span></td>
      <td>${biasMeter(r.score)}</td>
      <td>${alert}</td>
      <td class="nw"><span class="bs"><button class="b" data-wl="buy" data-sym="${esc(r.sym)}" title="Paper: buy ATM call">B</button><button class="s" data-wl="sell" data-sym="${esc(r.sym)}" title="Paper: buy ATM put">S</button></span> <a class="small" href="#/sym?s=${encodeURIComponent(r.sym)}">Chain</a> ${act}</td></tr>`;
  };
  const head = `<thead><tr><th>Symbol</th><th class="r">Price</th><th class="r">5 min</th><th class="r">VWAP</th><th class="r">Vol</th><th>Futures · options</th><th class="r">Range · S / R</th><th>Bias</th><th>Last alert</th><th></th></tr></thead>`;
  el.innerHTML = `${w.running ? "" : `<div class="banner">Live scanner is off: prices fill in when it runs (it starts by itself before every NSE session).</div>`}
    <h2>Your watchlist <span class="muted small">${w.manual.length}</span></h2>
    <div class="table-wrap"><table class="wl">${head}<tbody>${w.manual.map((r) => row(r, false)).join("") || `<tr><td colspan="10" class="muted">Add symbols above. They stay saved.</td></tr>`}</tbody></table></div>
    <h2>Smart picks <span class="muted small">Focus alerts in the last 90 min, then the most active F&amp;O stocks</span></h2>
    <div class="table-wrap"><table class="wl">${head}<tbody>${w.picks.map((r) => row(r, true)).join("") || `<tr><td colspan="10" class="muted">Picks appear while the scanner runs.</td></tr>`}</tbody></table></div>
    <p class="note">Bias = the scanner's combined read (trend, VWAP, flow, options). Support / resistance = biggest put / call open interest. Paper only.</p>`;
}

/* ---------------- page: Strategy Lab (lab/factory.py) */
/* 2.73 (Mandeep: "system understand the market movement and choose what is the best ... as per the market situation"):
   the market situation picker on the Strategy Lab page: today's situation, which live rule fits it, the holdout proof. */
async function labSituation() {
  const el = $("#lab-sit"); if (!el) return;
  let v; try { v = await api("/api/lab/situation"); } catch (e) { el.innerHTML = `<p class="small muted">${esc(e.message)}</p>`; return; }
  const rs = (x) => x == null ? "–" : `<span class="nw ${x >= 0 ? "up" : "down"}">${x >= 0 ? "+" : "−"}₹${Math.abs(Math.round(x)).toLocaleString("en-IN")}</span>`;
  const head = `<h3 style="margin-top:0">Auto pick: the right rule for today's market <span class="pill p-amber">on trial</span></h3>
    <p class="small" style="margin:0 0 8px">You don't pick rules. Every live rule's Lab trades are split by the market situation at entry (day so far quiet / range / trend, with or against the day's move, VIX, expiry, gap, daily trend). A signal is taken only when that rule makes money <b>in today's situation</b>. Learned on train + validation days, checked on holdout days it never saw. The <b>Auto pick</b> paper account trades it (Paper trades → Accounts); your main account is unchanged.</p>`;
  if (!v.ready) { el.innerHTML = head + `<p class="small muted">${esc(v.note || "")}</p><button class="btn" id="sit-learn" ${v.busy ? "disabled" : ""}>${v.busy ? "Learning…" : "Learn now"}</button>`; sitBtn(); return; }
  const o = v.overall || {}, a = o.all || {}, p = o.picked || {};
  const proof = `<div class="kpis kpi4" style="margin:8px 0">
      <div class="kpi"><b>${a.n || 0} → ${p.n || 0}</b><span>Holdout trades: every signal → picked</span></div>
      <div class="kpi"><b>${rs(a.total)} → ${rs(p.total)}</b><span>Holdout total ₹</span></div>
      <div class="kpi"><b>${rs(a.avg)} → ${rs(p.avg)}</b><span>Per trade</span></div>
      <div class="kpi"><b>${a.green_pct ?? "–"}% → ${p.green_pct ?? "–"}%</b><span>Green days</span></div></div>
    <p class="small" style="margin:0 0 8px">${v.beats_holdout ? `<b class="up">Picking by situation beat taking every signal on the holdout days</b> (${esc(dayLabel(v.hold_from))} → ${esc(dayLabel(v.hold_to))})${oldStudy(v.first) ? ` <span class="pill p-amber" title="${esc(oldStudy(v.first, v.last))}">older study</span>` : ""}. Next: ${v.trust.min_live_days} live days on the Auto pick account.` : `<b class="down">On the holdout days picking did not beat taking every signal</b> (${esc(dayLabel(v.hold_from))} → ${esc(dayLabel(v.hold_to))})${oldStudy(v.first) ? ` <span class="pill p-amber" title="${esc(oldStudy(v.first, v.last))}">older study</span>` : ""}: it stays on trial and the account shows if live days say otherwise.`}</p>`;
  const now = Object.entries(v.words || {}).map(([s, w]) => `<b>${esc(s)}</b>: ${esc(w || "not read yet")}`).join("<br>");
  const rows = (v.rules || []).slice(0, 40).map((r) => {
    if (r.error) return `<tr><td>${esc(r.id)}</td><td colspan="4" class="small down">${esc(r.error)}</td></tr>`;
    const h = r.hold || {}, nowv = Object.entries(r.now || {}).map(([s, x]) => x.take == null ? "" : `${esc(s)} <span class="pill ${x.take ? "p-up" : "p-down"}" title="${esc(x.why || "")}">${x.take ? "take" : "skip"} ${rs(x.exp)}</span>`).join(" ");
    return `<tr><td class="small"><b>${esc(r.id)}</b><br><span class="muted">${esc((r.rule || "").slice(0, 110))}${(r.rule || "").length > 110 ? "…" : ""}</span></td>
      <td class="small">${(r.best || []).map((b) => `${esc(b[0])} ${rs(b[2])} <span class="muted">(${b[1]})</span>`).join("<br>") || "–"}</td>
      <td class="small">${(r.worst || []).map((b) => `${esc(b[0])} ${rs(b[2])} <span class="muted">(${b[1]})</span>`).join("<br>") || "–"}</td>
      <td class="small">${(h.all || {}).n || 0} · ${rs((h.all || {}).total)} → <b>${(h.picked || {}).n || 0} · ${rs((h.picked || {}).total)}</b></td>
      <td class="small">${nowv || `<span class="muted">at its signal</span>`}</td></tr>`; }).join("");
  el.innerHTML = head + proof + (now ? `<p class="small" style="margin:0 0 8px"><b>Today's situation now</b><br>${now}</p>` : "")
    + `<div class="table-wrap"><table class="small"><thead><tr><th>Live rule</th><th>Best situations (₹ a trade, trades)</th><th>Worst situations</th><th>Holdout: every signal → picked</th><th>Now</th></tr></thead><tbody>${rows}</tbody></table></div>
    <p class="small muted" style="margin:6px 0 0">Learned ${v.made ? esc(madeAt(v.made)) : "–"} · again every night after the Lab. <button class="btn" id="sit-learn" ${v.busy ? "disabled" : ""}>${v.busy ? "Learning…" : "Learn now"}</button></p>`;
  sitBtn();
}
function confBlock(c) {
  if (!c || c.error || !c.buckets) return `<p class="small muted">${esc((c && c.error) || "No live record yet.")}</p>`;
  const B = c.buckets, rows = [["strong", `${c.strong}+`], ["ok", `${c.min}–${c.strong}`], ["weak", `under ${c.min}`]];
  if (!rows.some(([k]) => B[k] && B[k].n)) return `<p class="small muted">No graded Trend Rider signal with a confidence yet: it fills from the live market (2.90 on).</p>`;
  return `<div class="table-wrap"><table class="small"><thead><tr><th>Confidence</th><th class="r">Signals</th><th class="r">Reached target</th><th class="r">Avg R at exit</th></tr></thead><tbody>
    ${rows.map(([k, t]) => `<tr><td>${t} (${k})</td><td class="r">${B[k].n}</td><td class="r">${B[k].hit_share == null ? "–" : Math.round(B[k].hit_share * 100) + "%"}</td><td class="r">${B[k].avg_r == null ? "–" : (B[k].avg_r >= 0 ? "+" : "") + B[k].avg_r.toFixed(2)}</td></tr>`).join("")}</tbody></table></div>
    <p class="small muted" style="margin:4px 0 0">Last ${c.days} days of graded trial alerts. Confidence starts deciding entries only if strong beats weak here and you say so.</p>`;
}

/* 2.87: Trend Rider on every Lab day (lab/rider_lab.py), graded by days; reports only */
async function labRider() {
  const el = $("#lab-rider"); if (!el) return;
  let v; try { v = await api("/api/lab/rider"); } catch (e) { el.innerHTML = `<p class="small muted">${esc(e.message)}</p>`; return; }
  const rs = (x) => x == null ? "–" : `<span class="nw ${x >= 0 ? "up" : "down"}">${x >= 0 ? "+" : "−"}₹${Math.abs(Math.round(x)).toLocaleString("en-IN")}</span>`;
  const day = (x) => !x || !x.days ? `<span class="muted">–</span>` : `${rs(x.per_day)} a day · lower bound ${rs(x.lcb)} · ${x.days} days · ${Math.round((x.green || 0) * 100)}% green`;
  const NAME = (k) => {
    if (k === "fixed") return "Bench exit (+30% / −20% / 60 min)";
    if (k === "w15_nm3_em35") return "As live (first look 09:30, no move 3 bars, −35%)";
    const m = /^(?:(ema|trig):)?w(\d+)_nm(\d+)_em(\d+)(_t10)?$/.exec(k); if (!m) return k;
    const [, ent, w, n, e, t10] = m, bits = [];
    if (ent === "ema") bits.push("EMA videos counted in agreement"); if (ent === "trig") bits.push("EMA video trigger allowed");
    if (t10) bits.push("10 EMA trail after 1:2");
    if (!ent && !t10) bits.push(`first look ${["09:30", "09:45", "10:00"][[15, 30, 45].indexOf(+w)] || w}`, n === "99" ? "no no-move exit" : `no move ${n} bars`, `−${e}%`);
    const t = bits.join(", "); return t.charAt(0).toUpperCase() + t.slice(1);
  };
  const block = (lab, r) => {
    if (!r) return `<p class="small muted">Not run yet: it runs every night after the Lab (market hours never), or Run now.</p>`;
    if (r.error) return `<p class="small down">${esc(r.error)}</p>`;
    const vs = r.variants || {}, w = r.walk || {}, best = r.best_on_train;
    const keys = ["w15_nm3_em35", "fixed", best, "ema:w15_nm3_em35", "trig:w15_nm3_em35", "w15_nm3_em35_t10"].filter((k, i, a) => k && vs[k] && a.indexOf(k) === i);
    return `<p class="small" style="margin:0 0 6px"><b>${esc(r.verdict || "")}</b></p>
      <div class="table-wrap"><table class="small"><thead><tr><th>Way</th><th class="r">Trades</th><th class="r">Won</th><th>All days</th><th>Holdout (from ${esc(dayLabel(r.holdout_from))})</th></tr></thead><tbody>
      ${keys.map((k) => `<tr><td>${esc(NAME(k))}${k === best && k !== "w15_nm3_em35" ? ` <span class="pill p-amber">best on train</span>` : ""}</td><td class="r">${vs[k].trades}</td><td class="r">${vs[k].won == null ? "–" : Math.round(vs[k].won * 100) + "%"}</td><td>${day(vs[k])}</td><td><b>${day(vs[k].holdout)}</b></td></tr>`).join("")}</tbody></table></div>
      <p class="small" style="margin:6px 0 0">Walk-forward (each month by the way that was best before it): ${day(w.walk)}; as live on the same months ${day(w.as_live)}; bench exit ${day(w.bench_exit)}.</p>
      <p class="small muted" style="margin:4px 0 0">${r.sym_days} symbol-days · ${r.syms} symbols · ran ${esc(madeAt(r.ran_at))} in ${r.secs}s. ${esc(r.note || "")}</p>`;
  };
  el.innerHTML = `<h3 style="margin-top:0">Trend Rider on the Lab's history <span class="pill p-amber">on trial</span></h3>
    <p class="small" style="margin:0 0 8px">The option-buying setup and its exit replayed on every day of option history, 1 lot of each signal, real charges, judged by days (a day's trades are not independent). Reports only: no rule changes until you say so.</p>
    <h4 style="margin:8px 0 4px">Stocks and indices, recorded days${v["1y"] && v["1y"].first ? ` <span class="muted small">${esc(dayRange(v["1y"].first, v["1y"].last))}</span>` : ""}</h4>${block("1y", v["1y"])}
    <h4 style="margin:12px 0 4px">Live record by confidence (every factor at once, incl. Ghanshyam)</h4>${confBlock(v.live_by_conf)}
    <p style="margin:8px 0 0"><button class="btn" id="rider-run" ${v.busy ? "disabled" : ""}>${v.busy ? "Running…" : "Run now"}</button>${v.error ? ` <span class="small down">${esc(v.error)}</span>` : ""}</p>`;
  const b = $("#rider-run"); if (!b) return;
  b.onclick = async () => { b.disabled = true; b.textContent = "Running…"; try { await api("/api/lab/rider/run", { method: "POST" }); } catch (e) { toast(e.message); }
    const poll = async () => { if (state.page !== "lab") return; let x; try { x = await api("/api/lab/rider"); } catch (_) { return; } if (x.busy) setTimeout(poll, 5000); else labRider(); };
    setTimeout(poll, 4000); };
}
async function labIxflow() {
  // 3.11: the index's volume from its stocks (lab/idxflow.py); 3.47: recent member data only (the 5-year study is cut)
  const el = $("#lab-ixf"); if (!el) return;
  let v; try { v = await api("/api/lab/idxflow"); } catch (e) { el.innerHTML = `<p class="small muted">${esc(e.message)}</p>`; return; }
  const mb = v.members || {}, rf = v.refresh || {};
  const when = rf.running ? "refreshing now" : rf.result_day ? `last complete day ${esc(rf.result_day)}` : "once a day outside market hours, after the Dhan login";
  el.innerHTML = `<h3 style="margin-top:0">Index volume from its stocks <span class="pill p-amber">on trial</span></h3>
    <p class="small" style="margin:0 0 8px">An index has no volume of its own; its stocks do. Nifty's ${(v.indexes || {}).NIFTY ? v.indexes.NIFTY.members : 50} and Bank Nifty's ${(v.indexes || {}).BANKNIFTY ? v.indexes.BANKNIFTY.members : 14} stocks give its volume, breadth and up / down volume (live: also buyers vs sellers). Shown on the Live page and the chart. Nothing trades on it.</p>
    <p class="small" style="margin:0">Member stocks on your Mac: <b>${mb.on_disk || 0} of ${mb.stocks || 0}</b>${mb.first ? `, ${esc(dayLabel(mb.first))} to ${esc(dayLabel(mb.last))}` : ""}${(mb.missing || []).length ? ` · still to fetch: ${esc(mb.missing.join(", "))}` : ""}. Their recent 5-minute bars give the usual volume; refresh: ${when}.</p>`;
}
async function labPatterns() {
  // 2.93: pattern learning (lab/pattern_learn.py): which candle patterns pay, in which situation; shadow only
  const el = $("#lab-pat"); if (!el) return;
  let v; try { v = await api("/api/lab/patlearn"); } catch (e) { el.innerHTML = `<p class="small muted">${esc(e.message)}</p>`; return; }
  const sg = (x, f) => x == null ? "–" : `<span class="nw ${x >= 0 ? "up" : "down"}">${x >= 0 ? "+" : "−"}${f(Math.abs(x))}</span>`;
  const R = (x) => sg(x, (a) => a.toFixed(2) + "R"), P = (x) => sg(x, (a) => (a * 100).toFixed(1) + "%");
  const PILL = { pays: ["p-up", "pays after costs"], learns: ["p-amber", "loses less"], no: ["", "no better"], wait: ["", "waiting"], catches: ["p-up", "catches the move"] };
  const pill = (vd) => { const p = PILL[(vd || {}).code] || ["", (vd || {}).code || "–"]; return `<span class="pill ${p[0]}" title="${esc((vd || {}).text || "")}">${p[1]}</span>`; };
  const st = (x, f) => !x || !x.n ? `<span class="muted">–</span>` : `${f(x.avg)} <small class="muted">${x.n.toLocaleString("en-IN")} · ${Math.round(x.win_pct)}% won${x.caught_pct != null ? ` · ${Math.round(x.caught_pct)}% moved its way` : ""}</small>`;
  const ctx = (a) => (a || []).slice(0, 2).map((b) => esc(b.what)).join("; ") || `<span class="muted">–</span>`;
  const quint = (r, f) => `<div class="table-wrap"><table class="mini"><thead><tr><th>Quality (holdout)</th>${(r.quintiles || []).map((q) => `<th class="r">${esc(q.q)}</th>`).join("")}</tr></thead>
    <tbody><tr><td>Average</td>${(r.quintiles || []).map((q) => `<td class="r">${q.n ? f(q.avg) : "–"}</td>`).join("")}</tr>
    ${(r.quintiles || []).some((q) => q.caught_pct != null) ? `<tr><td>Moved its way</td>${(r.quintiles || []).map((q) => `<td class="r">${q.caught_pct == null ? "–" : Math.round(q.caught_pct) + "%"}</td>`).join("")}</tr>` : ""}
    <tr><td class="muted">Times</td>${(r.quintiles || []).map((q) => `<td class="r muted">${(q.n || 0).toLocaleString("en-IN")}</td>`).join("")}</tr></tbody></table></div>`;
  const block = (r, f, what) => {
    if (!r) return `<p class="small muted">Not run yet: it runs every night after the Lab (market hours never), or Run now.</p>`;
    if (r.error) return `<p class="small muted">${esc(r.error)}</p>`;
    const mv = r.move;
    return `<p class="small" style="margin:0 0 6px">${pill(r.verdict)} <b>All patterns ${f(r.hold_all.avg)} → the top ${r.pick_top_pct}% by quality ${f(r.hold_pick.avg)}</b>
        <span class="muted">a trade, on ${esc(r.valid_to || "")} → ${esc(r.last || "")} (holdout: never used to learn). ${esc(what)} · ${r.days} days · learned from ${(r.train_n || 0).toLocaleString("en-IN")} earlier ones.</span></p>
      ${mv ? `<p class="small" style="margin:0 0 6px">${pill(mv.verdict)} Did the price itself move the pattern's way in the next 30 minutes? ${esc((mv.verdict || {}).text || "")}</p>` : ""}
      ${quint(r, f)}
      <div class="table-wrap" style="margin-top:6px"><table class="small"><thead><tr><th>Pattern</th><th>All (holdout)</th><th>Top quality</th><th></th><th>Works better</th><th>Works worse</th></tr></thead><tbody>
      ${(r.patterns || []).map((p) => `<tr><td>${esc(p.name)}${p.own_model ? "" : ` <small class="muted">(few: learns with all patterns)</small>`}</td><td>${st(p.all, f)}</td><td>${st(p.picked, f)}</td><td>${pill(p.verdict)}</td><td class="small">${ctx(p.best)}</td><td class="small">${ctx(p.worst)}</td></tr>`).join("")}</tbody></table></div>`;
  };
  const fw = v.forward || {};
  const fwd = !fw.n ? `<p class="small muted" style="margin:0">${esc(fw.note || fw.error || "Fills from the next market day: every candle pattern the test bench takes is scored by the model first.")}</p>`
    : `<p class="small" style="margin:0">${fw.n.toLocaleString("en-IN")} scored patterns on ${fw.days} day(s) after ${esc(dayLabel(fw.since))}: all ${R(fw.all.avg)}, quality ${Math.round(fw.pick_q)}+ ${R(fw.picked.avg)} (${fw.picked.n}) ${fw.lift != null ? `· difference ${R(fw.lift)}` : ""}</p>
       <p class="small muted" style="margin:2px 0 0">${(fw.buckets || []).map((b) => `quality ${esc(b.q)}: ${b.n ? R(b.avg) + ` (${b.n})` : "–"}`).join(" · ")}</p>`;
  const runs = (v.runs || []).slice(-12).reverse().map((r) => `<tr><td class="nw">${esc(madeAt(r.at))}</td><td>${r.src === "bench" ? "Test bench" : "History"}</td><td class="r">${r.days}</td><td class="r">${r.src === "bench" ? R(r.hold_all) : P(r.hold_all)}</td><td class="r">${r.src === "bench" ? R(r.hold_pick) : P(r.hold_pick)}</td><td>${pill({ code: r.verdict })}</td></tr>`).join("");
  el.innerHTML = `<h3 style="margin-top:0">Pattern learning: which candle patterns pay, and where <span class="pill p-amber">on trial</span></h3>
    <p class="small" style="margin:0 0 8px">Every candle pattern is tagged with its situation (daily trend with or against it, time of day, key levels, volume, VWAP, Nifty, other timeframes' candles, expiry ...). The system learns, pattern by pattern, which situations make it pay after every cost, then is judged on later days it never learned from. Live, each pattern the test bench takes gets a quality 0-100; nothing alerts or trades on it until it beats taking every pattern.</p>
    <h4 style="margin:8px 0 4px">Live test bench (15-min to weekly candles, honest 1-lot fills, R after costs)</h4>${block(v.bench, R, "Bought its way, 1 lot")}
    <h4 style="margin:12px 0 4px">The Lab's history (5-minute candles, the at-the-money option, real prices and charges; recorded days only since 11 Dec 2026)</h4>${block(v.lab, P, `${(v.lab || {}).syms || "–"} symbols, % of the premium paid`)}
    <h4 style="margin:12px 0 4px">Forward check (the only test the model could not have seen)</h4>${fwd}
    ${runs ? `<details style="margin-top:10px"><summary class="small"><b>Learning curve</b> <span class="muted">every run: is the picking getting better as days pile up?</span></summary>
      <div class="table-wrap"><table class="mini"><thead><tr><th>Run</th><th>Source</th><th class="r">Days</th><th class="r">All</th><th class="r">Top quality</th><th></th></tr></thead><tbody>${runs}</tbody></table></div></details>` : ""}
    <p style="margin:8px 0 0"><button class="btn" id="pat-run" ${v.busy ? "disabled" : ""}>${v.busy ? "Learning…" : "Run now"}</button>${v.error ? ` <span class="small down">${esc(v.error)}</span>` : ""}
      ${v.built ? `<span class="small muted"> · learned ${esc(v.built.replace("T", " "))}</span>` : ""}</p>`;
  const b = $("#pat-run"); if (!b) return;
  b.onclick = async () => { b.disabled = true; b.textContent = "Learning…"; try { await api("/api/lab/patlearn/run", { method: "POST" }); } catch (e) { toast(e.message); }
    const poll = async () => { if (state.page !== "lab") return; let x; try { x = await api("/api/lab/patlearn"); } catch (_) { return; } if (x.busy) setTimeout(poll, 5000); else labPatterns(); };
    setTimeout(poll, 4000); };
}
function sitBtn() {
  const b = $("#sit-learn"); if (!b) return;
  b.onclick = async () => { b.disabled = true; b.textContent = "Learning…"; try { await api("/api/lab/situation/learn", { method: "POST" }); } catch (e) { toast(e.message); }
    const poll = async () => { if (state.page !== "lab") return; let v; try { v = await api("/api/lab/situation"); } catch (_) { return; } if (v.busy) setTimeout(poll, 4000); else labSituation(); };
    setTimeout(poll, 3000); };
}

/* 3.74 (Mandeep, 15 Dec: "there should not be confusion about the dates of things showing"): the Lab's results are
   from its last run; say which run and which days, and when they are from before the 11 Dec 2026 fresh start */
function labAgeBanner(f) {
  const P = f.period || {}, rng = (x) => x && x.length === 2 ? dayRange(x[0], x[1]) : "–";
  if (!f.updated || !P.hold) return "";
  const old = String(P.hold[1] || "") < "2026-12-11";
  return `<div class="${old ? "banner" : "note"}"><b>Results from the Lab run of ${esc(madeAt(f.updated))}</b>: train ${esc(rng(P.train))}, validation ${esc(rng(P.valid))}, holdout ${esc(rng(P.hold))}${f.n_days ? ` (${f.n_days} days)` : ""}.
    ${old ? ` That run used the old history, before the fresh start of 11 Dec 2026. Its results stay for reference and the rules it promoted still raise their alerts, until a run on ${esc(String((f.window || {}).min_days || 60))} recorded days (from ${esc(dayShort((f.window || {}).from))}) replaces them.` : ""}</div>`;
}
async function pageLab() {
  stopPageTimer();
  const draw = async () => {
    let f;
    try { f = await api("/api/factory"); } catch (e) { main.innerHTML = `<div class="empty"><h2>Strategy Lab</h2><p>${esc(e.message)}</p></div>`; return; }
    const by = f.by_stage || {}, prom = by.promoted || 0;
    const rs = (v) => v == null ? "–" : `<span class="nw ${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : "−"}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}</span>`;
    const st = (x) => x && x.n ? `${x.n} · ${rs(x.avg)} · t ${x.t} · ${x.green_pct}% green` : `<span class="muted">–</span>`;
    const stage = { promoted: ["p-up", "Promoted: passed all 3"], duplicate: ["", "Same trades as another rule"], "failed holdout": ["p-down", "Failed holdout"], "failed validation": ["", "Failed validation"], "failed train": ["", "Failed train"] };
    const src = (s) => s === "generated" || s === "mutation" ? "search" : s.startsWith("pack:") ? "🗂 " + esc(s.slice(5)) : s.startsWith("fusion:") ? "🔗 " + esc(s.slice(7)) : s.startsWith("ebook:") ? "📕 " + esc(s.slice(6)) : s.startsWith("library:") ? "📚 " + esc(s.slice(8)) : s.startsWith("book:") ? "📗 " + esc(s.slice(5)) : s === "claude" ? "Claude" : esc(s);
    const fits = (r) => r.dir !== 0 || String(r.exit || "").startsWith("fly");
    const only40 = LS.get("lab40", false);
    const rows = (f.rules || []).filter((r) => r.stage !== "failed train" && r.stage !== "duplicate" && (!only40 || fits(r))).slice(0, 60).map((r) => `<tr class="click" data-rexp="${esc(r.id)}" title="Show every stock / index this rule traded">
        <td><span class="pill ${stage[r.stage] ? stage[r.stage][0] : ""}">${stage[r.stage] ? stage[r.stage][1] : esc(r.stage)}</span>${r.stage === "promoted" ? ` <span class="pill ${r.evidence === "strong" ? "p-up" : r.evidence === "moderate" ? "p-amber" : ""}" title="Holdout t-stat: strong ≥ 2, moderate ≥ 1">evidence: ${esc(r.evidence || "weak")}</span>` : ""}<br><small class="muted">${r.id} · ${src(r.source || "")}</small></td>
        <td class="small">${esc(r.rule)}${r.note ? `<br><span class="muted">${esc(r.note)}</span>` : ""}${r.live_record ? `<br><b>Live paper:</b> ${r.live_record.n} trades, ${rs(r.live_record.net)}` : ""}</td>
        <td class="small">${st(r.train)}</td><td class="small">${st(r.valid)}</td><td class="small"><b>${st(r.hold)}</b>${r.hold && r.hold.n ? `<br>worst day ${rs(r.hold.worst_day)}` : ""}</td>
        <td>${r.stage === "promoted" ? `<label class="check small"><input type="checkbox" data-rlive="${r.id}" ${r.is_live ? "checked" : ""}><span>Live paper</span></label>` : ""}<small class="muted">stocks ▸</small></td></tr>
        <tr class="exp" data-rrow="${esc(r.id)}" hidden><td colspan="6"></td></tr>`).join("");
    const books = (f.books || []).map((b) => `<tr><td>📕 ${esc(b.name)} <small class="muted">${b.mb} MB</small></td>
        <td class="small">${b.error ? `<span class="down">${esc(b.error)}</span>` : b.done ? `${b.rules} rules found (${esc(b.at)})${b.cannot.length ? `<br><span class="muted">Can't test yet: ${b.cannot.slice(0, 4).map((c) => esc(c.idea || "") + (c.needs ? ` (needs ${esc(c.needs)})` : "")).join("; ")}</span>` : ""}` : `<span class="muted">not read yet</span>`}</td>
        <td><button class="btn" data-read="${esc(b.name)}" ${f.ai ? "" : "disabled title='Connect Claude in Live setup first'"}>${b.done ? "Read again" : "Read with Claude"}</button></td></tr>`).join("");
    const runs = (f.runs || []).slice().reverse().map((r) => `<tr><td class="nw">${esc(madeAt(r.at))}</td><td class="r">${r.tried.toLocaleString("en-IN")}</td><td class="r">${r.train_pass}</td><td class="r"><b>${r.promoted}</b></td><td class="r">${r.luck_expected}</td><td class="r">${r.secs}s</td></tr>`).join("");
    main.innerHTML = `<div class="toolbar"><div><h1 class="page-title">Strategy Lab</h1><p class="lede" style="margin-bottom:0">Thousands of intraday option rules tested at once on the recorded days' real 1-minute option prices${f.window ? ` (from ${esc(shortDate(f.window.from))}; a run needs ${f.window.min_days} recorded days, until then the earlier results stay as they are)` : ""}, from a search, your ebooks and Claude. A rule must win on three separate periods before it trades live (on paper). Every evening it runs again by itself.</p></div>
        <div class="btn-row" style="margin:0"><button class="btn primary" id="lab-run" ${f.has_history ? "" : "disabled"}>Run research now</button><button class="btn" id="lab-lib">Test the strategy library</button><button class="btn" id="lab-ideas" ${f.ai ? "" : "disabled title='Connect Claude in Live setup first'"}>Ask Claude for new ideas</button></div></div>
      ${f.has_history ? "" : `<div class="banner">Download the 1-minute option history first: Strategy desk → Download history (Upstox Plus).</div>`}
      ${labAgeBanner(f)}
      <div class="panel tight lab-guide" style="margin-top:14px"><h3 style="margin-top:0">Start here</h3>
        <ol class="small">
          <li><b>What it does:</b> tests trading rules on real 1-minute option prices, with real charges: since 11 Dec 2026 on the live recorded days only (a job waits for enough of them; earlier results stay). Nothing here trades real money.</li>
          <li><b>Three exams:</b> <b>Train</b> is where a rule is found, <b>Validation</b> checks it on later days, <b>Holdout</b> is days never used to choose anything: the honest test.</li>
          <li><b>Green "Passed all 3"</b> = good enough to paper-trade live. Most rules fail; that is normal and saves money.</li>
          <li><b>Click any strategy or rule</b> to see every stock and index it was tested on, with its result in each exam.</li>
          <li><b>The numbers:</b> trades · average ₹ per trade after charges · <b>t</b> = how sure (2+ strong, 1–2 some, below 1 could be luck) · green = % of days that ended in profit.</li></ol></div>
      <div class="panel tight" id="lab-rider" style="margin-top:14px"></div>
      <div class="panel tight" id="lab-pat" style="margin-top:14px"></div>
      <div class="panel tight" id="lab-ixf" style="margin-top:14px"></div>
      <div class="panel tight" id="lab-sit" style="margin-top:14px"></div>
      <div class="panel tight" id="lab-mass" style="margin-top:14px"></div>
      <div class="panel tight" id="lab-packs" style="margin-top:14px"></div>
      <div class="kpis kpi6" style="margin-top:16px">
        <div class="kpi"><b>${(f.tried_total || 0).toLocaleString("en-IN")}</b><span>Rules tried so far</span></div>
        <div class="kpi"><b class="${prom ? "up" : ""}">${prom}</b><span>Passed all 3 periods (promoted)</span></div>
        <div class="kpi"><b>≤ ${f.luck_expected}</b><span>Would pass by pure luck (upper estimate)</span></div>
        <div class="kpi"><b>${(by["failed validation"] || 0) + (by["failed holdout"] || 0)}</b><span>Looked good in train, then failed</span></div>
        <div class="kpi"><b>${(f.live_rules || []).length}</b><span>Rules live on paper now</span></div>
        <div class="kpi"><b>${f.n_days || "–"}</b><span>Days of history</span></div></div>
      <div class="panel tight" style="margin-top:14px"><h3>How to read this</h3><ul class="small">
        <li><b>Train</b> ${f.period ? `(${esc(f.period.train[0])} → ${esc(f.period.train[1])})` : ""} finds a rule; <b>Validation</b> ${f.period ? `(→ ${esc(f.period.valid[1])})` : ""} confirms it; <b>Holdout</b> ${f.period ? `(${esc(f.period.hold[0])} → ${esc(f.period.hold[1])})` : ""} was never used to choose anything: it is the honest test.</li>
        <li>Each trade buys 1 lot of the at-the-money call or put, after real charges and slippage. A day stops after a losing trade (one loss ends the day), so "green" = % of trading days that ended in profit.</li>
        <li>If promoted ≈ the luck number, nothing real was found yet. ${prom > f.luck_expected ? "" : `<b>That is the case right now</b>: ${prom} promoted vs up to ${f.luck_expected} by luck, so even the promoted rules may be luck. They trade on paper only to build a live record, and switch off by themselves if they lose over 15 trades. The search keeps going every evening, with your ebooks and Claude's ideas.`}</li></ul></div>
      <div class="toolbar" style="margin-top:28px"><h2 style="margin:0">Rules <span class="muted small">promoted first, then the closest misses</span></h2>
        <label class="check small"><input type="checkbox" id="lab-40" ${only40 ? "checked" : ""}><span>Only option buying and iron fly (needs the least money)</span></label></div>
      <div class="table-wrap"><table class="lab"><thead><tr><th>Result</th><th>Rule</th><th>Train<br><small class="muted">trades · avg · t · green</small></th><th>Validation</th><th>Holdout</th><th></th></tr></thead>
        <tbody>${rows || `<tr><td colspan="6" class="muted">Run research to fill this.</td></tr>`}</tbody></table></div>
      <details class="lab-adv" id="lab-data" style="margin-top:20px"><summary><b>Data on your Mac</b> <span class="muted small">stock options from the first recorded day: download status</span></summary>
        <div class="panel tight" id="lab-stocks" style="margin-top:10px"></div></details>
      <details class="lab-adv" style="margin-top:10px"><summary><b>Advanced</b> <span class="muted small">exit styles, ML models, strategy library, ebooks, research runs</span></summary>
      ${labExits(f)}${labML(f)}
      ${(f.library || []).length ? `<h2>Strategy library <span class="muted small">famous setups from top traders and books (incl. your basics books, marked "book"), every exit and indicator setting tested</span></h2>
      <div class="table-wrap"><table class="lab"><thead><tr><th>Setup</th><th>Best version</th><th>Train</th><th>Validation</th><th>Holdout</th></tr></thead><tbody>
        ${f.library.map((x) => { const r = x.best; return `<tr><td><b>${esc(x.name)}</b><br><span class="pill ${stage[r.stage] ? stage[r.stage][0] : ""}">${stage[r.stage] ? stage[r.stage][1] : esc(r.stage)}</span> <small class="muted">${x.n_rules} versions</small></td>
          <td class="small">${esc(r.rule)}<br><span class="muted">${esc((r.note || "").split(". ").slice(1).join(". "))}</span></td><td class="small">${st(r.train)}</td><td class="small">${st(r.valid)}</td><td class="small"><b>${st(r.hold)}</b></td></tr>`; }).join("")}</tbody></table></div>` : ""}

      <div class="split" style="margin-top:24px">
        <div><h2 style="margin-top:0">Your ebooks</h2>
          <p class="small muted">Upload trading-strategy books (PDF, EPUB, TXT). Claude reads the rule-heavy passages, turns each concrete rule into a testable one, and lists what it can't test yet. They face the same 3-period test. The book stays on your Mac.</p>
          <div class="btn-row"><input type="file" id="lab-file" accept=".pdf,.epub,.txt,.md" multiple><button class="btn" id="lab-up">Upload</button></div>
          <div class="table-wrap" style="margin-top:10px"><table><tbody>${books || `<tr><td class="muted">No books yet.</td></tr>`}</tbody></table></div>
          ${f.pending_ideas ? `<p class="note">${f.pending_ideas} rules from books / Claude are waiting: they are tested on the next run.</p>` : ""}</div>
        <div><h2 style="margin-top:0">Research runs</h2><div class="table-wrap"><table class="mini"><thead><tr><th>When</th><th class="r">Tried</th><th class="r">Train pass</th><th class="r">Promoted</th><th class="r">Luck</th><th class="r">Time</th></tr></thead><tbody>${runs || `<tr><td colspan="6" class="muted">None yet.</td></tr>`}</tbody></table></div></div></div></details>
      <p class="note">Paper only. Promoted rules with moderate or strong holdout evidence (or ones you tick) fire as "Strategy Lab" alerts and are paper-traded with their own exit; a rule that loses money over 15 live paper trades is switched off automatically. Straddle-selling rules (2.55): one range-day sell signal per index per day, recorded below Focus, no paper trade: naked selling is off while hedged versions are tested.</p>`;
    const job = async (path, body = {}) => { try { await post(path, body); state.jobSince = 0; $("#job-log").textContent = ""; watchJob(); } catch (e) { toast(e.message); } };
    $("#lab-run").onclick = () => job("/api/factory/run", { n: 8000 });
    $("#lab-40").onchange = (e) => { LS.set("lab40", e.target.checked); draw(); };
    $("#lab-lib").onclick = async () => { try { const r = await post("/api/factory/library", {}); toast(`${r.queued} library rules queued: running the test now`); job("/api/factory/run", { n: 4000 }); } catch (e) { toast(e.message); } };
    $("#lab-ideas").onclick = async (e) => { e.target.disabled = true; e.target.textContent = "Claude is thinking…";
      try { const r = await post("/api/factory/ideas", {}); toast(`Claude proposed ${r.queued} testable rules${r.rejected ? ` (${r.rejected} not usable)` : ""}: tested on the next run`); draw(); } catch (err) { toast(err.message); e.target.disabled = false; e.target.textContent = "Ask Claude for new ideas"; } };
    $("#lab-up").onclick = async () => {
      const files = [...($("#lab-file").files || [])]; if (!files.length) { toast("Choose a file first"); return; }
      for (const fl of files) { try { const r = await fetch(`/api/factory/ebook?name=${encodeURIComponent(fl.name)}`, { method: "POST", body: fl }); if (!r.ok) throw new Error((await r.json()).detail); toast(`${fl.name} uploaded`); } catch (e) { toast(e.message); } }
      draw(); };
    main.querySelectorAll("[data-read]").forEach((b) => b.onclick = () => job("/api/factory/ebook/read", { name: b.dataset.read }));
    drawStocks();
    drawMass();
    drawPacks();
    labSituation();
    labRider();
    labPatterns();
    labIxflow();
    main.querySelectorAll("[data-rexp]").forEach((tr) => tr.onclick = (ev) => { if (ev.target.closest("input,label,a,button")) return;
      const row = main.querySelector(`[data-rrow="${CSS.escape(tr.dataset.rexp)}"]`); if (!row) return;
      row.hidden = !row.hidden; if (!row.hidden && !row.dataset.done) { row.dataset.done = "1"; labRuleDetail(row.firstElementChild, [tr.dataset.rexp], ["1y"]); } });
    main.querySelectorAll("[data-rlive]").forEach((c) => c.onchange = async () => { try { await post(`/api/factory/rule/${c.dataset.rlive}`, { on: c.checked }); toast(c.checked ? "Rule live on paper" : "Rule switched off"); } catch (e) { toast(e.message); } });
  };
  const drawMass = async () => {                 // 2.60: mass search (lab/mass.py)
    const el = $("#lab-mass"); if (!el) return;
    let m; try { m = await api("/api/lab/mass"); } catch (e) { el.innerHTML = `<span class="muted small">${esc(e.message)}</span>`; return; }
    if (state.page !== "lab") return;
    const rs = (v) => v == null ? "–" : `<span class="nw ${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : "−"}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}</span>`;
    const nf = (v) => v == null ? "–" : Number(v).toLocaleString("en-IN");
    const head = `<div class="toolbar" style="margin:0"><h3 style="margin:0">Mass search <span class="muted small">every fact, alone and paired, × time window × direction × exit, all at once</span></h3>
      <div class="btn-row" style="margin:0"><button class="btn" id="mass-run">Run now</button></div></div>`;
    if (!m.best) { el.innerHTML = head + `<p class="small muted">${esc(m.note || "Not run yet.")}</p>`; }
    else {
      const wt = m.walk_total || {};
      const best = m.best.slice(0, 8).map((b) => `<li>train ${rs(b.train_avg)} × ${b.train_n} (lower bound ${rs(b.train_lcb)}) · later months ${b.later_n ? `${rs(b.later_avg)} × ${b.later_n}` : "no trades"}<br><span class="muted">${esc(b.rule)}</span></li>`).join("");
      const walk = (m.walk || []).map((w) => `<li><b>${esc(w.month)}</b>: pick ${w.n ? `${rs(w.avg)} × ${w.n}` : "no trade"} · buy-every-day ${rs(w.base_avg)} × ${w.base_n}<br><span class="muted">${esc(w.rule)}</span></li>`).join("");
      el.innerHTML = head + `
        <p class="small">${nf(m.conditions)} conditions + ${nf(m.pairs)} pairs × ${m.windows} windows × ${m.scopes} direction / index choices × ${m.exits.length} exits =
          <b>${nf(m.tested)} rules</b> screened in ${m.secs}s on ${nf(m.days)} days (search on days to ${esc(m.train_to)}, then month by month).</p>
        <div class="kpis kpi6"><div class="kpi"><b>${rs((m.best[0] || {}).train_lcb)}</b><span>Best rule's lower bound (train)</span></div>
          <div class="kpi"><b>${rs(m.luck_lcb)}</b><span>Luck line: best of the same search on swapped days</span></div>
          <div class="kpi"><b>${rs(wt.avg)}</b><span>Walk-forward: a trade, on months it never saw (${nf(wt.n)} trades)</span></div>
          <div class="kpi"><b>${rs(wt.total)}</b><span>Walk-forward total, ${wt.months} months</span></div>
          <div class="kpi"><b>${rs(wt.base_total)}</b><span>Buying every day instead (same months, ${nf(wt.base_n)} trades)</span></div>
          <div class="kpi"><b>${nf(m.to_lab)}</b><span>Sent to the Lab's three exams</span></div></div>
        ${walk ? `<details class="lab-adv" style="margin-top:8px"><summary><b>Month by month</b> <span class="muted small">each month's pick from the months before it</span></summary><ul class="small mv-list">${walk}</ul></details>` : ""}
        <details class="lab-adv" style="margin-top:8px"><summary><b>Best rules found</b> <span class="muted small">ranked on train; "later months" is what came after</span></summary><ol class="small mv-list">${best}</ol></details>
        <p class="note">A rule beating the luck line on train is a lead; the walk-forward months and the Lab's holdout exam are the proof. The best go to the Lab as ideas (source "mass search") and must pass all three exams like every rule.</p>`;
    }
    const rb = $("#mass-run"); if (rb) rb.onclick = async () => { try { await post("/api/lab/mass/run", {}); state.jobSince = 0; $("#job-log").textContent = ""; watchJob(); } catch (e) { toast(e.message); } };
  };
  const drawPacks = async () => {                // 2.43: strategy files (lab/packs.py)
    const el = $("#lab-packs"); if (!el) return;
    let x; try { x = await api("/api/packs"); } catch (e) { el.innerHTML = `<span class="muted small">${esc(e.message)}</span>`; return; }
    const rs = (v) => v == null ? "–" : `<span class="nw ${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : "−"}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}</span>`;
    const res = (L) => !L || !L.tested ? `<span class="muted">not tested yet</span>`
      : `<span class="pill ${L.stage === "promoted" ? "p-up" : L.stage === "failed holdout" ? "p-down" : ""}">${L.stage === "promoted" ? "passed all 3" : esc(L.stage || "")}</span>
         <br><small>${L.passed}/${L.of} versions passed · ${L.stage === "promoted" ? "best" : "best on train"}: train ${L.train && L.train.n ? `${L.train.n} trades, avg ${rs(L.train.avg)}` : "no trades"} · holdout ${L.hold && L.hold.n ? `${L.hold.n} trades, avg ${rs(L.hold.avg)}, t ${L.hold.t}` : "no trades"}</small>`;
    const openPk = LS.get("packOpen", {});            // 2.53: each file opens / closes; remembered on this browser
    const labSum = (p, lab) => {                       // one line per Lab for a closed card
      const ok = (p.strategies || []).filter((s) => s.status === "ok"), t = ok.filter((s) => ((s.labs || {})[lab] || {}).tested);
      if (!t.length) return `not tested yet`;
      const pass = t.filter((s) => s.labs[lab].stage === "promoted").length;
      return `<b class="${pass ? "up" : ""}">${pass}</b> of ${t.length} passed all 3`;
    };
    const packs = (x.packs || []).map((p) => { const op = !!openPk[p.id], ss = p.strategies || [];
      const nOk = ss.filter((s) => s.status === "ok").length, nNo = ss.length - nOk;
      return `<div class="pack-card${p.on ? "" : " off"}${op ? " open" : ""}" data-pk="${esc(p.id)}">
        <div class="toolbar pack-head" style="margin:0"><div class="pack-tg" role="button" tabindex="0" aria-expanded="${op}" title="${op ? "Close" : "Open"} this file">
          <span class="pack-car" aria-hidden="true">▸</span> <b>${esc(p.name || p.id)}</b> <small class="muted">v${esc(String(p.version || 1))} · ${esc(p.id)} · ${p.n_rules} Lab rules${p.made ? " · made " + esc(p.made) : ""}</small>
          ${p.source ? `<br><small class="muted">${esc(p.source)}</small>` : ""}
          <div class="small pack-sum">${ss.length} strateg${ss.length === 1 ? "y" : "ies"}${nNo ? ` (${nNo} can't be tested yet)` : ""} · Lab: ${labSum(p, "1y")}${p.fatal ? ` · <span class="down">problem: open to see</span>` : ""}</div></div>
          <label class="check small"><input type="checkbox" data-pack="${esc(p.id)}" ${p.on ? "checked" : ""}><span>On (Lab + test bench)</span></label></div>
        <div class="pack-body"${op ? "" : " hidden"}>
        ${p.fatal ? `<p class="small down">${esc(p.fatal)}</p>` : ""}
        <div class="table-wrap" style="margin-top:6px"><table class="mini"><thead><tr><th>Strategy</th><th>Lab</th></tr></thead><tbody>
          ${(p.strategies || []).map((s) => `<tr${s.status === "ok" && (s.ids || []).length ? ` class="click" data-sexp="${esc((s.ids || []).join(","))}" title="Show every version and every stock / index it was tested on"` : ""}><td class="small"><b>${esc(s.name)}</b>${s.status === "ok" ? ` <small class="muted">▸</small>` : ""}${s.status !== "ok" ? `<br><span class="${s.status === "cannot" ? "muted" : "down"}">${s.status === "cannot" ? "Can't test yet: " : ""}${esc(s.why)}</span>` : `<br><small class="muted">${s.rules} version(s)</small>`}</td>
            <td class="small">${s.status === "ok" ? res((s.labs || {})["1y"]) : "–"}</td></tr>${s.status === "ok" ? `<tr class="exp" hidden><td colspan="2"></td></tr>` : ""}`).join("")}
        </tbody></table></div>
        ${(p.cannot_test || []).length ? `<p class="small muted" style="margin:6px 0 0">Can't test yet: ${p.cannot_test.slice(0, 6).map((c) => esc(c.idea) + (c.needs ? ` (needs ${esc(c.needs)})` : "")).join("; ")}</p>` : ""}
        ${(p.problems || []).length ? `<details class="small" style="margin-top:4px"><summary>${p.problems.length} note(s) from the check</summary><ul>${p.problems.map((q) => `<li>${esc(q)}</li>`).join("")}</ul></details>` : ""}
      </div></div>`; }).join("");
    const nPk = (x.packs || []).length, allOpen = nPk && (x.packs || []).every((p) => openPk[p.id]);
    el.innerHTML = `<div class="toolbar" style="margin:0"><div><h3 style="margin:0">Strategy files <span class="pill">no app update needed</span></h3>
        <p class="small muted" style="margin:4px 0 0">Upload a strategy file (.json) made from a book, video, transcript or script. The app checks it against the facts and exits it knows, keeps every upload, tests each strategy in the Lab on the next run (train / validation / holdout) and paper-tests it live on the test bench. It never goes on live paper or in your alerts by itself. Data only: nothing in a file is ever run as code, and there is no field for orders.</p></div>
        <div class="btn-row" style="margin:0"><input type="file" id="pack-file" accept=".json,application/json"><button class="btn primary" id="pack-up">Upload</button></div></div>
      ${nPk > 1 ? `<div class="toolbar" style="margin:10px 0 0"><span class="small muted">${nPk} files · click a file to open or close it</span>
        <button class="link-btn" id="pack-all" type="button">${allOpen ? "Close all" : "Open all"}</button></div>` : ""}
      <div style="margin-top:8px">${packs || `<p class="small muted">No strategy files yet.</p>`}</div>`;
    const setOpen = (card, op) => { const id = card.dataset.pk, st = LS.get("packOpen", {});
      if (op) st[id] = 1; else delete st[id]; LS.set("packOpen", st);
      card.classList.toggle("open", op); card.querySelector(".pack-body").hidden = !op;
      const tg = card.querySelector(".pack-tg"); tg.setAttribute("aria-expanded", String(op)); tg.title = `${op ? "Close" : "Open"} this file`;
      const all = $("#pack-all"); if (all) all.textContent = [...el.querySelectorAll(".pack-card")].every((c) => c.classList.contains("open")) ? "Close all" : "Open all"; };
    el.querySelectorAll(".pack-card").forEach((card) => { const tg = card.querySelector(".pack-tg");
      tg.onclick = (ev) => { if (ev.target.closest("a")) return; setOpen(card, !card.classList.contains("open")); };
      tg.onkeydown = (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); setOpen(card, !card.classList.contains("open")); } }; });
    const all = $("#pack-all");
    if (all) all.onclick = () => { const op = all.textContent === "Open all"; el.querySelectorAll(".pack-card").forEach((c) => setOpen(c, op)); };
    $("#pack-up").onclick = async () => {
      const fl = ($("#pack-file").files || [])[0]; if (!fl) { toast("Choose a .json strategy file first"); return; }
      try { const r = await fetch(`/api/packs/upload?name=${encodeURIComponent(fl.name)}`, { method: "POST", body: fl });
        const j = await r.json(); if (!r.ok) throw new Error(j.detail || "Upload failed");
        if (j.id) { const st = LS.get("packOpen", {}); st[j.id] = 1; LS.set("packOpen", st); }   // the file you just added opens
        toast(j.already ? `${j.name}: this exact file is already here` : `${j.name} v${j.version}: ${j.rules} Lab rules queued for the next run${(j.cannot_test || []).length ? `, ${j.cannot_test.length} can't be tested yet` : ""}`);
      } catch (e) { toast(e.message); }
      drawPacks(); };
    el.querySelectorAll("[data-sexp]").forEach((tr) => tr.onclick = () => { const row = tr.nextElementSibling; if (!row || !row.classList.contains("exp")) return;
      row.hidden = !row.hidden; if (!row.hidden && !row.dataset.done) { row.dataset.done = "1"; labRuleDetail(row.firstElementChild, tr.dataset.sexp.split(","), ["1y"]); } });
    el.querySelectorAll("[data-pack]").forEach((c) => c.onchange = async () => { try { await post(`/api/packs/${c.dataset.pack}/on`, { on: c.checked }); toast(c.checked ? "Strategy file on" : "Strategy file off (results kept)"); drawPacks(); } catch (e) { toast(e.message); } });
  };
  let stTimer = null;
  const drawStocks = async () => {
    const el = $("#lab-stocks"); if (!el) return;
    let x; try { x = await api("/api/factory/stocks"); } catch (e) { el.innerHTML = `<span class="muted small">${esc(e.message)}</span>`; return; }
    const pct = x.total ? Math.round(x.done / x.total * 100) : 0;
    const have = (x.stocks_on_disk || []).length;
    el.innerHTML = `<div class="toolbar" style="margin:0"><div><h3 style="margin:0">Stock options data <span class="muted small">${have ? `${have} stocks · ${x.expiries_on_disk} monthly expiries on your Mac` : "not downloaded yet"}</span></h3>
        <p class="small muted" style="margin:4px 0 0">1-minute option prices of ${(x.default || []).length} liquid F&O stocks (Reliance, HDFC Bank, ICICI, SBI, Infosys…) from Upstox Plus, newest month first. With it the Lab tests rules on stock options too ("any F&O stock", one trade at a time) and the conviction model learns faster. About 6–8 hours for 12 months (Upstox's speed limit), runs in the background, resumes if stopped, adds each new month by itself after the close. Market data only, no orders.</p></div>
        <div class="btn-row" style="margin:0">${x.running ? `<button class="btn" id="st-stop">Stop</button>` : `<button class="btn primary" id="st-go">${have ? "Update / continue" : "Download 12 months"}</button>`}</div></div>
      ${x.running || x.status === "failed" ? `<div style="margin-top:8px"><div class="bar"><i style="width:${pct}%"></i></div><small class="muted">${x.running ? `${pct}% · ` : ""}${x.error ? `<span class="down">${esc(x.error)}</span> · ` : ""}${esc((x.log || []).slice(-1)[0] || "starting…")}</small></div>` : ""}
      ${have ? `<p class="small" style="margin:6px 0 0">${have && !x.running ? `Done downloading? Click <b>Run research now</b>: the bar table is rebuilt with stocks (takes a few minutes the first time).` : ""}</p>` : ""}`;
    const go = $("#st-go"), stop = $("#st-stop");
    if (go) go.onclick = async () => { try { await post("/api/factory/stocks/download", { months: 12 }); toast("Stock option history download started"); drawStocks(); } catch (e) { toast(e.message); } };
    if (stop) stop.onclick = async () => { await post("/api/factory/stocks/stop", {}); toast("Stopping: finished months are kept"); drawStocks(); };
    clearTimeout(stTimer);
    if (x.running) stTimer = setTimeout(() => { if (document.getElementById("lab-stocks")) drawStocks(); }, 5000);
  };
  draw();
}

/* 2.49 (Mandeep, 10 Nov #12): a strategy / rule opened: every version, and every stock / index it was tested on, in
   each exam (train, validation, holdout). Read from the Lab's saved results (no re-run). */
async function labRuleDetail(el, ids, labs) {
  el.innerHTML = `<p class="small muted">Loading…</p>`;
  const got = await Promise.all(labs.map((l) => api(`/api/factory/rules_detail?lab=${l}&ids=${encodeURIComponent(ids.slice(0, 60).join(","))}`).catch(() => null)));
  const rs = (v) => v == null ? "–" : `<span class="nw ${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : "−"}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}</span>`;
  const ex = (x) => x && x.n ? `${x.n} · ${rs(x.avg)}${x.t != null ? ` · t ${x.t}` : ""}` : `<span class="muted">no trades</span>`;
  const cell = (c) => c && c[0] ? `${c[0]} · ${rs(c[1])}` : `<span class="muted">–</span>`;
  const stg = { promoted: ["p-up", "Passed all 3"], "failed holdout": ["p-down", "Failed holdout"], "failed validation": ["", "Failed validation"], "failed train": ["", "Failed train"], duplicate: ["", "Same as another rule"] };
  const parts = [];
  labs.forEach((lab, i) => {
    const d = got[i]; if (!d) return;
    const rules = Object.values(d.rules || {}).filter((r) => !r.missing);
    if (!rules.length) { parts.push(`<p class="small muted">Lab: not tested yet (on the next run).</p>`); return; }
    const per = d.period ? ` <span class="muted small">train ${esc(d.period.train[0])} → ${esc(d.period.train[1])} · holdout ${esc(d.period.hold[0])} → ${esc(d.period.hold[1])}</span>` : "";
    parts.push(`<h4 style="margin:10px 0 4px">Lab${per}</h4>` + rules.map((r) => {
      const bs = Object.entries(r.by_sym || {}).sort((a, b) => (b[1][2][1] || 0) - (a[1][2][1] || 0));
      const pos = bs.filter(([, v]) => v[0][1] > 0 && v[1][1] > 0 && v[2][1] > 0).length;
      const symT = bs.length ? `<details style="margin:4px 0 8px"><summary class="small">${bs.length} stock${bs.length === 1 ? "" : "s"} / indices · positive in all three exams: <b>${pos}</b></summary>
        <div class="table-wrap"><table class="mini"><thead><tr><th>Stock / index</th><th class="r">Train<br><small class="muted">trades · ₹ total</small></th><th class="r">Validation</th><th class="r">Holdout</th><th>All 3 positive</th></tr></thead><tbody>
        ${bs.map(([sym, v]) => `<tr><td><b>${esc(sym)}</b></td><td class="r">${cell(v[0])}</td><td class="r">${cell(v[1])}</td><td class="r"><b>${cell(v[2])}</b></td><td>${v[0][1] > 0 && v[1][1] > 0 && v[2][1] > 0 ? `<span class="up">yes</span>` : `<span class="muted">no</span>`}</td></tr>`).join("")}</tbody></table></div></details>`
        : `<p class="small muted" style="margin:2px 0 8px">Stock-by-stock results appear after the next Lab run.</p>`;
      return `<div class="lab-ver"><span class="pill ${(stg[r.stage] || [""])[0]}">${(stg[r.stage] || ["", esc(r.stage || "")])[1]}</span> <small>${esc(r.rule || r.id)}</small>
        <div class="small" style="margin-top:2px">Train ${ex(r.train)} · Validation ${ex(r.valid)} · <b>Holdout ${ex(r.hold)}</b></div>${symT}</div>`;
    }).join(""));
  });
  el.innerHTML = parts.join("") || `<p class="small muted">No Lab results yet.</p>`;
}

const rsL = (v) => v == null ? "–" : `<span class="nw ${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : "−"}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}</span>`;
const stL = (x) => x && x.n ? `${x.n} · ${rsL(x.avg)} · t ${x.t} · ${x.green_pct}% green` : `<span class="muted">–</span>`;

function labExits(f) {
  const e = f.exit_board;
  if (!e) return "";
  const rows = e.board.map((b) => `<tr><td><b>${esc(b.exit)}</b> <span class="pill ${b.kind === "chart level" ? "p-amber" : ""}">${esc(b.kind)}</span><br><small class="muted">${esc(b.who)}: ${esc(b.words)}</small></td>
    <td class="r">${b.random_hold && b.random_hold.avg != null ? rsL(b.random_hold.avg) : "–"}</td><td class="r">${rsL(b.rules_valid_avg)}</td><td class="r"><b>${rsL(b.rules_hold_avg)}</b></td><td class="r">${b.best_on_valid}</td></tr>`).join("");
  return `<div class="panel tight" style="margin-top:14px"><h3>Stop-loss &amp; target: which way works <span class="muted small">current % exits vs pro chart-level styles</span></h3>
    <p class="small">${e.style_beats_current ? `<b class="up">The chart-level style "${esc(e.best_style)}" beats the current exits on validation and holdout.</b> It still runs in shadow on live alerts before it replaces anything.` : `<b>The current % exits are still the champion.</b> Best chart-level style: "${esc(e.best_style)}" (shown as the Pro plan on alerts, testing).`} Compared on the ${e.rules_compared} best rules, each re-run with every exit.</p>
    <div class="table-wrap"><table class="mini"><thead><tr><th>Exit</th><th class="r" title="Average over every possible entry in the holdout">Any entry (holdout)</th><th class="r">Best rules: validation</th><th class="r">Best rules: holdout</th><th class="r" title="How many rules did best with this exit on validation">Best for</th></tr></thead><tbody>${rows}</tbody></table></div></div>`;
}

function labML(f) {
  const m = f.ml;
  if (!m || !m.best) return "";
  const rows = m.best.slice(0, 8).map((r) => `<tr><td><b>${esc(r.model)}</b> · ${r.dir > 0 ? "calls" : "puts"} · exit ${esc(r.exit)} · top ${Math.round((1 - r.q) * 100)}%<br><span class="pill ${r.stage === "promoted" ? "p-up" : ""}">${esc(r.stage)}</span> <small class="muted">${esc(r.evidence || "")}</small></td>
    <td class="small">${stL(r.valid)}</td><td class="small"><b>${stL(r.hold)}</b></td></tr>`).join("");
  return `<div class="panel tight" style="margin-top:14px"><h3>Model strategies <span class="muted small">3 machine-learning models read all bar facts at once</span></h3>
    <p class="small">${esc(m.note)} ${m.promoted && m.promoted.length ? `<b>${m.promoted.length} passed</b>; those with moderate/strong evidence fire live on paper.` : "<b>None passed yet.</b>"}</p>
    <div class="table-wrap"><table class="lab"><thead><tr><th>Model</th><th>Validation</th><th>Holdout</th></tr></thead><tbody>${rows}</tbody></table></div></div>`;
}

/* ---------------- page: Ghanshyam (2.69, Mandeep: "ghanshyam ke naam se ek different section... nifty or banknifty
   mein bas... strategy accountability ka monitor... alerts ki list expand karne wale button ke saath") */
/* 2.77 Strict track: Tanu's pass test on the live test bench, and Explore vs Strict vs coin flips */
async function pageStrict() {
  main.innerHTML = `<h1 class="page-title">Strict track</h1><p class="muted">Loading…</p>`;
  let d;
  try { d = await api("/api/strict"); } catch (e) { main.innerHTML = `<h1 class="page-title">Strict track</h1><p class="down">${esc(e.message)}</p>`; return; }
  const r3 = (x) => x == null ? "–" : `<span class="${x >= 0 ? "up" : "down"}">${x >= 0 ? "+" : ""}${Number(x).toFixed(2)}R</span>`;
  const part = (x) => x && x.n ? `${x.n} · ${r3(x.avg_r)}${x.t != null ? ` · t ${x.t}` : ""}` : "–";
  const yard = Object.entries(d.yardstick || {}).map(([st, y]) => `<li><b>${esc(st)}</b>: ${esc(y.what)}, learn ${r3((y.learn || {}).avg_r)}, holdout ${r3((y.hold || {}).avg_r)}${y.coin_n != null ? ` <small class="muted">(${y.coin_n} coin flips so far)</small>` : ""}</li>`).join("");
  const acc = (d.accounts || []).map((a) => `<tr><td><b>${esc(a.name)}</b>${a.open ? ` <small class="muted">${a.open} open</small>` : ""}</td><td class="r">${a.trades}</td><td class="r">${a.won_pct != null ? a.won_pct + "%" : "–"}</td>
      <td class="r ${(a.net || 0) >= 0 ? "up" : "down"}"><b>${rupees(a.net)}</b></td><td class="r">${a.avg != null ? rupees(a.avg) : "–"}</td><td class="r down">${a.max_drop ? rupees(a.max_drop) : "–"}</td>
      <td class="r">${a.days ? `${a.green_days} of ${a.days}` : "–"}</td></tr>`).join("");
  const c = d.coin || {};
  const coinRow = `<tr><td><b>Coin flips</b> <small class="muted">test bench only, Buy ATM</small></td><td class="r">${c.n || 0}</td><td class="r">${c.won_pct != null ? c.won_pct + "%" : "–"}</td>
      <td class="r ${(c.net || 0) >= 0 ? "up" : "down"}"><b>${rupees(c.net || 0)}</b></td><td class="r">${c.avg != null ? rupees(c.avg) : "–"}</td><td class="r">–</td><td class="r">–</td></tr>`;
  const rows = (d.setups || []).map((x) => `<tr class="${x.passes ? "hl" : ""}"><td><b>${esc(KIND[x.kind] || x.kind)}</b>${x.variant ? ` <small class="muted">${esc(x.variant)}</small>` : ""}</td><td>${esc(x.style)}</td>
      <td class="r nw">${part(x.learn)}</td><td class="r nw">${part(x.hold)}</td><td class="r">${x.rs_per_trade != null ? rupees(x.rs_per_trade) : "–"}</td>
      <td>${x.passes ? `<span class="pill p-up">PASS</span>` : `<small class="muted">${esc((x.why_not || []).join("; "))}</small>`}</td></tr>`).join("");
  const b = d.bar || d.rules || {};
  main.innerHTML = `<h1 class="page-title">Strict track</h1>
    <p class="lede">Explore takes every alert the risk check passes. Strict takes an alert only when its type has proved itself: profit after every real cost on days it was never tuned on, beyond luck. Same market, same days, two accounts: the comparison shows which is better.</p>
    <div class="kpis kpi3"><div class="kpi"><b>${(d.passing || []).length}</b><span>pass, of ${d.k || 0} alert type + style pairs with enough trades to test</span></div>
      <div class="kpi"><b>${d.strict_today || 0}</b><span>Strict alerts today</span></div>
      <div class="kpi"><b>${d.days || 0}</b><span>days of test-bench trades${d.first ? ` (${esc(dayLabel(d.first))} to ${esc(dayLabel(d.last))})` : ""}</span></div></div>
    <h2>Explore vs Strict, since ${esc(dayLabel(d.since))}</h2>
    <div class="table-wrap"><table><thead><tr><th>Account</th><th class="r">Trades</th><th class="r">Won</th><th class="r">Net</th><th class="r">Avg / trade</th><th class="r">Worst drop</th><th class="r">Green days</th></tr></thead>
      <tbody>${acc}${coinRow}</tbody></table></div>
    <p class="note">Paper only. The Strict account stays in cash until an alert type passes: no trade is better than a trade that has not proved itself. Coin flips are the yardstick: a random symbol and direction every ${esc(String((d.rules || {}).coin_every_min || 5))} minutes, traded on the test bench only (never an alert, never an account).</p>
    <h2>The strict test</h2>
    <p class="small">Evidence: the live test bench, where every signal is paper-traded in every style at the real ask / bid with every charge, so the costs are the real ones. Each alert type + style is split by day: <b>learn</b> (first ${Math.round((1 - (b.hold_frac || 0.2)) * 100)}%) and <b>holdout</b> (last ${Math.round((b.hold_frac || 0.2) * 100)}%${d.holdout_from ? `, from ${esc(dayLabel(d.holdout_from))}` : ""}, never used to choose anything). It passes only with ${b.min_trades || 30}+ learn trades averaging above 0R with t ≥ <b>${d.t_bar != null ? d.t_bar : "–"}</b> (the bar for ${d.k || 0} ideas tested at once, so luck is ruled out), ${b.min_hold || 10}+ holdout trades still above 0R, and beating the yardstick in both parts.
      R = net after costs ÷ money at risk.</p>
    <ul class="small">${yard || "<li class='muted'>No test-bench trades yet.</li>"}</ul>
    <div class="btn-row" style="margin:8px 0 14px"><button class="btn" id="st-run">Run the strict test now</button><span class="muted small">${d.made ? `Last run ${esc(madeAt(d.made))}. It runs by itself every evening after the close.` : "Not run yet: it runs by itself every evening after the close."}</span></div>
    <div class="table-wrap"><table><thead><tr><th>Alert type</th><th>Style</th><th class="r">Learn: trades · avg · t</th><th class="r">Holdout: trades · avg</th><th class="r">₹ / trade</th><th>Verdict</th></tr></thead>
      <tbody>${rows || `<tr><td colspan="6" class="muted">No result yet.</td></tr>`}</tbody></table></div>
    <p class="note">Showing the ${(d.setups || []).length} closest of ${d.n_setups || 0} alert type + style pairs. Failed ones are kept, not deleted. Some types are test-bench signals only (candle patterns on a timeframe, Lab library rules): if one passes, it shows here first.</p>`;
  const rb = $("#st-run");
  if (rb) rb.onclick = async () => { rb.disabled = true; rb.textContent = "Running…";
    try { const r = await post("/api/strict/run", {}); toast(`Strict test: ${(r.passing || []).length} passing of ${r.k}`); pageStrict(); }
    catch (e) { toast(e.message); rb.disabled = false; rb.textContent = "Run the strict test now"; } };
}

/* 3.21 Trials scoreboard: everything on trial in one place, its yardstick and where it stands; plus the base */
async function pageScoreboard() {
  main.innerHTML = `<h1 class="page-title">Trials scoreboard</h1><p class="muted">Loading…</p>`;
  let d;
  try { d = await api("/api/scoreboard"); } catch (e) { main.innerHTML = `<h1 class="page-title">Trials scoreboard</h1><p class="down">${esc(e.message)}</p>`; return; }
  const ST = { win: ["Winning", "p-up"], lose: ["Losing", "p-down"], mixed: ["Mixed", "p-amber"], learning: ["Learning", "p-sig"],
    waiting: ["Waiting", ""], idle: ["Idle", "p-amber"], off: ["Off", ""] };
  const pill = (s) => `<span class="pill ${(ST[s] || ["", ""])[1]}">${(ST[s] || [s])[0]}</span>`;
  const order = ["win", "mixed", "learning", "lose", "idle", "waiting", "off"];
  const cnt = d.counts || {};
  const chips = order.filter((k) => cnt[k]).map((k) => `${pill(k)} <b>${cnt[k]}</b>`).join(" &nbsp; ");
  const groups = ["Paper accounts", "Judges and models", "Shadow signals"];
  const rank = (s) => order.indexOf(s);
  const sect = (g) => {
    const it = (d.items || []).filter((x) => x.group === g).sort((a, b) => rank(a.status) - rank(b.status));
    if (!it.length) return "";
    return `<h2>${esc(g)} <small class="muted">${it.length}</small></h2><div class="table-wrap"><table><thead><tr><th>What</th><th>Status</th><th>Result</th><th>Decided</th></tr></thead><tbody>
      ${it.map((x) => `<tr><td><b>${esc(x.name)}</b>${x.since ? `<br><small class="muted">since ${esc(dayLabel(x.since))}</small>` : ""}</td><td class="nw">${pill(x.status)}</td>
        <td>${esc(x.result || "")}${x.skipped_money_today ? `<br><small class="muted">${x.skipped_money_today} trades skipped today: not enough free money</small>` : ""}</td>
        <td class="small">${x.due ? `<b>~${esc(x.due)}</b><br>` : ""}<span class="muted">${esc(x.decided || "")}</span></td></tr>`).join("")}</tbody></table></div>
      ${g === "Paper accounts" ? `<p class="note">Every account against the main account on the same days. After 20 market days: behind it AND losing money = switched off automatically (3.05), its record kept; you can turn it back on from the Paper page.</p>` : ""}`;
  };
  const b = d.base || {}, ai = b.ai || {};
  const brow = (b.days || []).map((r) => `<tr><td class="nw">${esc(dayLabel(r.day))}</td><td class="r ${r.no_price_mins >= 15 ? "down" : ""}">${r.no_price_mins} min${r.no_price_times ? ` <small class="muted">(${r.no_price_times}×)</small>` : ""}</td><td class="r ${r.app_down_mins >= 15 ? "down" : ""}">${r.app_down_mins} min</td></tr>`).join("");
  main.innerHTML = `<h1 class="page-title">Trials scoreboard</h1>
    <p class="lede">Everything on trial, what it is measured against, and where it stands. ${esc(d.note || "")}</p>
    <p>${chips}</p>
    <h2>The base the results stand on</h2>
    <div><div class="table-wrap"><table><thead><tr><th>Day</th><th class="r">Market time without prices</th><th class="r">App not running</th></tr></thead><tbody>${brow}</tbody></table></div>
      <div class="panel" style="margin-top:12px"><p><b>Live prices now:</b> ${esc(b.feed_now || "–")}${b.power ? ` · <b>Power:</b> ${esc(b.power)}` : ""}</p>
        <p><b>Stockway's AI today:</b> ${ai.on ? `${ai.used || 0} of ${ai.limit} calls${ai.auto_limit ? `, automatic notes ${ai.auto_used || 0} of ${ai.auto_limit}` : ""}` : "off"}${ai.paused_until ? ` · <span class="down">paused until ${esc(ai.paused_until)} (plan limit)</span>` : ""}</p>
        ${ai.last_error ? `<p class="small muted">Last AI problem: ${esc(ai.last_error)}</p>` : ""}
        <p class="note">Days with 15+ minutes without prices make every trial's result for that day less reliable (stops and targets were not checked on real prices).</p></div></div>
    ${groups.map(sect).join("")}
    ${capSect(d.capture)}`;
}

/* 3.26 Peak capture (live/excursion.py): each account's share of its trades' best sellable price; the system, one trade per option */
function capSect(x) {
  if (!x || !(x.accounts || []).length) return `<h2>Peak capture</h2><p class="muted">Made once a day after the close (15:35) from the recorded minute prices; the first table comes after today's session.</p>`;
  const rs = (v) => v == null ? "–" : `<span class="${v >= 0 ? "up" : "down"}">${rupees(v)}</span>`;
  const acc = x.accounts.map((a) => `<tr><td><b>${esc(a.name || a.acct)}</b></td><td class="r">${a.n}</td><td class="r">${rs(a.net)}</td><td class="r">${rs(a.peak)}</td>
      <td class="r"><b>${a.capture_pct == null ? "–" : a.capture_pct + "%"}</b></td><td class="r">${a.gave_n ? `${a.gave_n} · ${rs(-a.gave)}` : "–"}</td></tr>`).join("");
  const sy = x.system || {}, st = sy.total || {};
  const days = (sy.days || []).slice(-12).reverse().map((r) => `<tr><td class="nw">${esc(dayLabel(r.day))}</td><td class="r">${r.n} <small class="muted">of ${r.all_n}</small></td><td class="r">${rs(r.net)}</td><td class="r">${rs(r.peak)}</td></tr>`).join("");
  const xd = [...new Set((sy.days || []).map((r) => r.day))];    // 3.74: which days and when it was made
  return `<h2>Peak capture <span class="muted small">${esc(daySpan(xd))}${x.made ? ` · made ${esc(madeAt(x.made))}` : ""}</span></h2>
    <p>Every closed paper trade's best price it could have been sold at (the best bid between entry and exit, after costs) against what it closed at. Hindsight: no exit sells every top; it shows how much was there and how much was kept.</p>
    <div class="table-wrap"><table><thead><tr><th>Account</th><th class="r">Trades</th><th class="r">Net</th><th class="r">Best prices added up</th><th class="r">Kept</th><th class="r">Losers that had been up ₹${Number(x.give_min || 1000).toLocaleString("en-IN")}+</th></tr></thead><tbody>${acc}</tbody></table></div>
    <h3>The system, one trade per option per day</h3>
    <p class="small">Many accounts take the same option at the same time, so the Paper page counts one idea several times. Here each option counts once a day (the first account that took it, 1 lot): ${st.days || 0} days, ${st.n || 0} trades (of ${st.all_n || 0} in all accounts), net ${rs(st.net)}, green ${st.green || 0} of ${st.days || 0} days.</p>
    <div class="table-wrap"><table><thead><tr><th>Day</th><th class="r">Trades</th><th class="r">Net (1 lot each)</th><th class="r">Best prices added up</th></tr></thead><tbody>${days}</tbody></table></div>`;
}

/* 3.19 Alert quality: a score from each alert type's own record; Telegram's list vs the quality list, in shadow */
async function pageQuality() {
  main.innerHTML = `<h1 class="page-title">Alert quality</h1><p class="muted">Loading…</p>`;
  let d;
  try { d = await api("/api/quality"); } catch (e) { main.innerHTML = `<h1 class="page-title">Alert quality</h1><p class="down">${esc(e.message)}</p>`; return; }
  const pc = (x) => x == null ? "–" : `<span class="${x >= 0 ? "up" : "down"}">${x >= 0 ? "+" : ""}${Number(x).toFixed(2)}%</span>`;
  const g = (x) => x && x.graded ? `${pc(x.avg)} <small class="muted">${x.up_pct}% up · ${x.graded}</small>` : `<small class="muted">${x && x.n ? x.n + " waiting" : "–"}</small>`;
  const r = d.rules || {}, t = d.today || {}, cm = d.compare || {}, tot = cm.total || {};
  const days = (cm.days || []).slice().reverse().map((x) => `<tr><td class="nw">${esc(dayLabel(x.day))}</td><td class="r">${(x.old || {}).n || 0}</td><td class="r nw">${g(x.old)}</td>
      <td class="r">${(x.new || {}).n || 0}</td><td class="r nw">${g(x.new)}</td><td class="r">${(x.vwap || {}).n || 0}</td><td class="r nw">${g(x.vwap)}</td><td class="r">${(x.gate || {}).n || 0}</td><td class="r nw">${g(x.gate)}</td><td class="r">${(x.model || {}).n || 0}</td><td class="r nw">${g(x.model)}</td></tr>`).join("");
  const acc = (d.accounts || []).map((a) => `<tr><td><b>${esc(a.name)}</b>${a.open ? ` <small class="muted">${a.open} open</small>` : ""}</td><td class="r">${a.trades}</td><td class="r">${a.won_pct != null ? a.won_pct + "%" : "–"}</td>
      <td class="r ${(a.net || 0) >= 0 ? "up" : "down"}"><b>${rupees(a.net)}</b></td><td class="r">${a.days ? `${a.green_days} of ${a.days}` : "–"}</td></tr>`).join("");
  const bk = ["9:15–10", "10–12", "12–2", "2–3:30"];
  const types = (d.types || []).map((x) => `<tr class="${x.bar ? "hl" : ""}"><td><b>${esc(KIND[x.kind] || x.kind)}</b> <small class="muted">${x.cls === "ix" ? "index" : "stocks"}</small></td>
      <td class="r">${pc(x.q)}</td><td class="r">${x.up_pct != null ? x.up_pct + "%" : "–"}</td><td class="r">${x.n}</td>
      <td class="r">${ysCell(((d.yardstick || {}).by || {})[`${x.kind}|${x.cls === "ix" ? 1 : 0}`])}</td>
      <td class="nw small">${(x.by_time || []).map((v, i) => v == null ? "" : `${bk[i]} ${pc(v)}`).filter(Boolean).join(" · ")}</td></tr>`).join("");
  main.innerHTML = `<h1 class="page-title">Alert quality</h1>
    <p class="lede">Each alert gets a score from its own past: how alerts of the same type, on an index or a stock, at the same time of day, did before (their option 60 minutes later). Shadow: Telegram still sends strength 3+; this page shows whether the quality list would have been better. The Quality pick paper account trades the quality list.</p>
    <div class="kpis kpi3"><div class="kpi"><b>${t.old || 0}</b><span>alerts today that Telegram sent (strength 3+)</span></div>
      <div class="kpi"><b>${t.new || 0}</b><span>alerts today the quality rule would send (score ≥ ${esc(String(r.min_q))}%)${t.vwap != null ? `; ${t.vwap} of them on the right side of VWAP` : ""}</span></div>
      <div class="kpi"><b>${(d.model || {}).rows || 0}</b><span>graded alerts behind today's score${(d.model || {}).day ? ` (days before ${esc(dayLabel(d.model.day))})` : ""}</span></div></div>
    <h2>Telegram's list vs the quality list, since ${esc(dayLabel(d.since))}</h2>
    <div class="table-wrap"><table><thead><tr><th>Day</th><th class="r">Telegram</th><th class="r">Option 60 min later</th><th class="r">Quality</th><th class="r">Option 60 min later</th><th class="r">Quality + VWAP side</th><th class="r">Option 60 min later</th><th class="r">+ with the Nifty</th><th class="r">Option 60 min later</th><th class="r">Model ≥ ${esc(String(r.model_min_p ?? 35))}%</th><th class="r">Option 60 min later</th></tr></thead>
      <tbody>${days || `<tr><td colspan="11" class="muted">No graded alerts with a score yet: the first ones come with tomorrow's market.</td></tr>`}
      <tr class="hl"><td><b>All days</b></td><td class="r">${(tot.old || {}).n || 0}</td><td class="r nw">${g(tot.old)}</td><td class="r">${(tot.new || {}).n || 0}</td><td class="r nw">${g(tot.new)}</td><td class="r">${(tot.vwap || {}).n || 0}</td><td class="r nw">${g(tot.vwap)}</td><td class="r">${(tot.gate || {}).n || 0}</td><td class="r nw">${g(tot.gate)}</td><td class="r">${(tot.model || {}).n || 0}</td><td class="r nw">${g(tot.model)}</td></tr></tbody></table></div>
    <p class="note">Quality + VWAP side (3.24): the quality list without alerts on the wrong side of VWAP (an up alert more than ${esc(String(((r.vwap_wrong_side || {}).st) ?? -0.15))}% below VWAP on a stock, ${esc(String(((r.vwap_wrong_side || {}).ix) ?? -0.1))}% on an index; a down alert as far above it). On 14 past days those alerts averaged −1.72% (39% up) against +1.55% for the rest of the list; the rule was found on those days, so these weeks are its test.
    "+ with the Nifty" (3.25) also leaves out stock alerts against the Nifty (the Nifty on the other side of its VWAP and moving the other way on the day): on 13 past days +1.70% against +1.58% for the VWAP-side list, but better on only 6 of 13 days, so a weak candidate.</p>
    <p class="note">Model ≥ ${esc(String(r.model_min_p ?? 35))}% (3.26, meta-labeling): alerts the conviction model (gradient-boosted trees on every graded alert, retrained each evening on the days before) gives at least that chance of the option rising 20% before falling 20% within an hour. On 15 past days its live readings ranked alerts well (AUC 0.77, 0.60-0.85 every day; 50%+ readings: 62% reached +20% first vs 15% for the rest). The Model pick paper account trades this list.</p>
    <p class="note">Average change of each alert's option 60 minutes later (clipped at ±${esc(String(r.clip))}%), before spread and charges. Checked before release on 12 past days, each scored only from the days before it: strength 3+ averaged −0.50% (43% up), score ≥ 2% averaged +1.46% (50% up, about 330 a day) and beat it on all 12 days. The bar was chosen after seeing those days, so this page is the real test.</p>
    <h2>Paper accounts, since ${esc(dayLabel(d.since))}</h2>
    <div class="table-wrap"><table><thead><tr><th>Account</th><th class="r">Trades</th><th class="r">Won</th><th class="r">Net</th><th class="r">Green days</th></tr></thead><tbody>${acc}</tbody></table></div>
    ${(() => { const dc = d.decision; if (!dc) return ""; const tq = (dc.total || {}).q || {}, ts = (dc.total || {}).s || {};
      const J = { risk: "Risk check", regime: "Market at that moment", daytype: "Day type so far", disha: "Disha direction read" };
      const w = Object.entries(dc.worth || {}).map(([f, xs]) => `<tr><td><b>${esc(J[f] || f)}</b></td><td>${xs.map((x) => `${esc(x.said)} ${pc(x.worth)} <small class="muted">(${x.days} days)</small>`).join(" · ")}</td></tr>`).join("");
      return `<h2>Does adding the other judges help?</h2>
      <p>Decision score (quality + the judges below), checked every day on days it never saw: its top alerts <b>${pc(ts.avg)}</b> vs the quality score's <b>${pc(tq.avg)}</b> on the same ${ts.n || 0} alerts, better on ${dc.won_days} of ${dc.days} days: <span class="pill ${dc.verdict === "wins" ? "p-up" : "p-down"}">${dc.verdict === "wins" ? "helps" : "doesn't help yet"}</span></p>
      <div class="table-wrap"><table><thead><tr><th>Judge</th><th>What it said, and what that was worth on top of the quality score</th></tr></thead><tbody>${w}</tbody></table></div>
      <p class="note">Worth = average over days of the option's change 60 minutes later minus the quality score, shrunk toward zero when a judge has few days. Rules: rules/decision.json.</p>`; })()}
    <h2>Scores by alert type</h2>
    <div class="table-wrap"><table><thead><tr><th>Alert type</th><th class="r">Score</th><th class="r">Option up</th><th class="r">Graded</th><th class="r">Money ₹ a trade<br><small class="muted">bench, 1 lot, after costs</small></th><th>By time of day</th></tr></thead>
      <tbody>${types || `<tr><td colspan="6" class="muted">No score yet.</td></tr>`}</tbody></table></div>
    <p class="note">${esc((d.yardstick || {}).note || "")}</p>
    ${greekSection(d.greek)}
    <p class="note">Highlighted: types that reach the bar in at least one time of day (with ${esc(String(r.min_type_n))}+ graded alerts of the type). Small groups lean on their bigger group, so a lucky handful can't top the list. Rules: rules/alert_quality.json.</p>`;
}

/* 3.64: the one yardstick cell (live/yardstick.py): bench money a trade, trades, won %, Strict verdict */
function ysCell(y) {
  if (!y) return `<span class="muted small">–</span>`;
  return `<b class="nw ${y.net_avg >= 0 ? "up" : "down"}">${rupees(y.net_avg)}</b> <small class="muted nw">× ${y.n}, ${Math.round(y.win_pct)}% won</small>${y.verdict ? `<br><small class="${y.verdict === "pass" ? "up" : "muted"}">strict: ${esc(y.verdict)}</small>` : ""}`;
}

async function pageGhanshyam() {
  stopPageTimer();
  main.innerHTML = `<div id="gh-main"><p class="muted">Loading…</p></div>`;
  const tick = async (first) => {
    if (state.page !== "ghanshyam") return;
    try { const d = await api(`/api/live/ghanshyam?days=${L.ghDays || 30}`); if (state.page !== "ghanshyam") return; drawGhanshyam(d, first); }
    catch (e) { if (first) $("#gh-main").innerHTML = `<div class="empty"><h2>Ghanshyam</h2><p>${esc(e.message)}</p></div>`; }
    if (state.page === "ghanshyam") L.pageTimer = setTimeout(() => tick(false), 6000);
  };
  L.pageKick = () => { if (state.page === "ghanshyam") { clearTimeout(L.pageTimer); L.pageTimer = setTimeout(() => tick(false), 150); } };   // 2.72
  tick(true);
}

function ghRec(r, money = true) {
  if (!r || !r.n) return `<span class="muted">–</span>`;
  return `${r.n} · ${r.won_pct}% won${money ? ` · <b class="${r.net >= 0 ? "up" : "down"}">${rupees(r.net)}</b>` : ""}`;
}

function ghLab(lab) {
  const one = (k) => { const x = (lab || {})[k] || {}; if (!x.tested) return `<span class="muted">not tested</span>`;
    const h = x.hold || {}; return `<span class="pill ${x.stage === "promoted" ? "p-up" : ""}">${esc(x.stage || "tested")}</span>${h.n ? ` <small class="muted">holdout ${h.n} · ${h.avg != null ? rupees(h.avg) : "–"}/trade</small>` : ""}`; };
  return one("1y");                                       // 3.47: one Lab (the 5-year Lab is cut)
}

function drawGhanshyam(d, first) {
  const el = $("#gh-main"); if (!el) return;
  const openKeys = new Set([...el.querySelectorAll("details[open]")].map((x) => x.dataset.k));
  const a = d.account || {}, A = a.account || {}, T = d.totals || {};
  const cls = (v) => (v || 0) >= 0 ? "up" : "down";
  const open = (a.open || []).map((t) => `<tr data-qk="${esc(t.opt_key || "")}" data-entry="${t.entry}" data-qty="${(t.lot || 0) * (t.lots || 0)}" data-dir="${t.dir || 1}"><td><span class="pill ${(t.dir || 1) > 0 ? "p-up" : "p-down"}">BUY</span> <b>${esc(t.label)}</b> × ${t.lots}<br><small class="muted">${esc(t.strategy || "")}</small></td>
      <td>${esc(t.sym)}</td><td>${hm(t.entry_ts)}</td><td class="r">${fx(t.entry)}</td><td class="r" data-q="now">${fx(t.last)}</td><td class="r">${exitCell(t)}</td>
      <td class="r ${t.unreal >= 0 ? "up" : "down"}" data-q="pnl"><b>${rupees(t.unreal)}</b></td><td><button class="link-btn" data-gh-close="${t.id}">Exit</button></td></tr>`).join("");
  const closed = (a.closed || []).slice(0, 15).map((t) => `<tr><td><b>${esc(t.label)}</b>${t.strategy ? `<br><small class="muted">${esc(t.strategy)}</small>` : ""}</td><td>${esc(t.sym)}</td><td class="nw">${esc((t.day || "").slice(5))} ${hm(t.entry_ts)}–${hm(t.exit_ts)}</td>
      <td class="r nw">${fx(t.entry)} → ${fx(t.exit)}</td><td class="nw">${esc(t.reason || "")}</td><td class="r ${t.net >= 0 ? "up" : "down"}"><b>${rupees(t.net)}</b></td></tr>`).join("");
  const strat = (d.strategies || []).map((s, i) => `<tr><td><details data-k="s${i}" ${openKeys.has("s" + i) ? "open" : ""}><summary><b>${esc(s.name)}</b></summary>
        <p class="small" style="margin:6px 0">${esc(s.words || "")}</p>${s.note ? `<p class="small muted" style="margin:0 0 6px">${esc(s.note)}</p>` : ""}</details>
        <small class="muted">${s.dir > 0 ? "calls" : "puts"} · ${esc((s.syms || []).join(", "))}${s.last ? ` · last signal ${esc(new Date(s.last * 1000).toLocaleDateString("en-IN", { day: "numeric", month: "short" }))} ${hm(s.last)}` : ""}</small></td>
      <td class="small">${ghLab(s.lab)}</td><td class="small">${ghRec(s.bench)}</td><td class="small">${ghRec(s.account)}</td><td class="small">${esc(s.verdict || "")}</td></tr>`).join("");
  const sigs = (d.signals || []).slice(0, L.ghAll ? 300 : 40).map((g, i) => { const k = `g${g.ts}${g.sym}`;
    return `<li class="gh-sig"><details data-k="${esc(k)}" ${openKeys.has(k) ? "open" : ""}><summary>
        <span class="nw">${esc(new Date(g.ts * 1000).toLocaleDateString("en-IN", { day: "numeric", month: "short" }))} ${hm(g.ts)}</span>
        <b>${esc(g.sym)}</b> <span class="pill ${g.direction === "up" ? "p-up" : "p-down"}">${g.direction === "up" ? "CALL" : "PUT"}</span> ${esc(g.strategy || "")}
        ${g.net != null ? `<b class="${g.net >= 0 ? "up" : "down"}">${rupees(g.net)}</b>` : `<span class="muted">open</span>`}${g.account ? ` <span class="pill">account took it</span>` : ""}</summary>
      <div class="small" style="margin:6px 0 0 4px">
        <p style="margin:0 0 4px">${esc(g.words || "")}</p>
        <p style="margin:0 0 4px">Test bench (1 lot): option ${fx(g.entry)} → ${g.exit != null ? fx(g.exit) : "…"}${g.exit_ts ? ` at ${hm(g.exit_ts)}` : ""} · ${esc(g.reason || "open")} · ${g.net != null ? rupees(g.net) : "–"}</p>
        <p style="margin:0">${g.account ? `Ghanshyam account: ${esc(g.account.label)} · ${esc(g.account.status)}${g.account.net != null ? ` · ${rupees(g.account.net)}` : ""}${g.account.reason ? ` (${esc(g.account.reason)})` : ""}` : "Ghanshyam account: not taken (another trade open, the day's limit, or the same strategy already traded this symbol today)."}</p>
      </div></details></li>`; }).join("");
  el.innerHTML = `<div class="toolbar"><h1 class="page-title" style="margin:0">Ghanshyam</h1>
      <div class="btn-row" style="margin:0">${(a.open || []).length ? `<button class="btn danger" id="gh-closeall">Exit all (${a.open.length})</button>` : ""}
      <div class="seg" role="group" aria-label="Period">${[7, 30, 90].map((n) => `<button data-gh-days="${n}" aria-pressed="${(L.ghDays || 30) === n}">${n} days</button>`).join("")}</div></div></div>
    <p class="lede" style="margin:0 0 12px">Only Ghanshyam's strategies (course + 9:20 interview), only Nifty and Bank Nifty. Paper only; every strategy is on trial until it passes the Lab on data it never saw and you switch it on.</p>
    ${!d.have_file ? `<div class="banner">His strategy file is not loaded in the Strategy Lab yet. <button class="btn primary" id="gh-install">Load Ghanshyam's strategies</button></div>` : ""}
    ${a.error ? `<div class="banner">The Ghanshyam account had an error: ${esc(a.error)}</div>` : ""}
    <div class="kpis kpi4">
      <div class="kpi"><b>${rupees(A.equity)}</b><span>Ghanshyam account value</span></div>
      <div class="kpi"><b class="${cls(A.today)}">${rupees(A.today)}</b><span>Today: booked ${rupees(A.today_booked)} + open ${rupees(A.unrealised)}</span></div>
      <div class="kpi"><b class="${cls(A.realised)}">${rupees(A.realised)}</b><span>All booked (${a.n || 0} trades${a.win_rate != null ? `, ${a.win_rate}% won` : ""})</span></div>
      <div class="kpi"><b class="${cls((T.bench || {}).net)}">${rupees((T.bench || {}).net)}</b><span>Test bench, every signal at 1 lot (${(T.bench || {}).n || 0} closed, last ${d.days} days)</span></div></div>
    <h2>Open positions</h2>
    <div class="table-wrap"><table><thead><tr><th>Option</th><th>Index</th><th>In at</th><th class="r">Entry</th><th class="r">Now</th><th class="r">Target / stop</th><th class="r">P&amp;L</th><th></th></tr></thead>
      <tbody>${open || `<tr><td colspan="8" class="muted">No open Ghanshyam trades.</td></tr>`}</tbody></table></div>
    <h2>Strategy accountability <span class="muted small">${(d.strategies || []).length} strategies</span></h2>
    <p class="muted small" style="margin-top:-6px">Three records side by side: the Lab on past days it never saw (real option prices, all charges), the test bench live (every signal, 1 lot), and the Ghanshyam account. Tap a name for its rules.</p>
    <div class="table-wrap"><table class="gh-acc"><thead><tr><th>Strategy</th><th>Lab</th><th>Test bench live</th><th>Ghanshyam account</th><th>So far</th></tr></thead>
      <tbody>${strat || `<tr><td colspan="5" class="muted">Load his strategy file to start.</td></tr>`}</tbody></table></div>
    <h2>Alerts <span class="muted small">${(d.signals || []).length} signals on Nifty and Bank Nifty, last ${d.days} days</span></h2>
    <ul class="gh-sigs">${sigs || `<li class="muted">No signal yet. They appear here as his setups fire live.</li>`}</ul>
    ${(d.signals || []).length > 40 ? `<p><button class="btn" id="gh-all">${L.ghAll ? "Show the latest 40" : `Show all ${d.signals.length}`}</button></p>` : ""}
    <h2>Closed trades</h2>
    <div class="table-wrap"><table><thead><tr><th>Option</th><th>Index</th><th>When</th><th class="r">Price</th><th>Exit</th><th class="r">Net</th></tr></thead>
      <tbody>${closed || `<tr><td colspan="6" class="muted">None yet.</td></tr>`}</tbody></table></div>`;
  el.querySelectorAll("[data-gh-close]").forEach((b) => b.onclick = async () => { b.disabled = true;
    try { const r = await post(`/api/live/paper/books/ghanshyam/${b.dataset.ghClose}/close`, {}); toast(`Closed · ${rupees(r.net)}`); pageGhanshyam(); } catch (e) { toast(e.message); b.disabled = false; } });
  const ca = $("#gh-closeall"); if (ca) ca.onclick = async () => { if (!window.confirm(`Exit all ${a.open.length} Ghanshyam paper trades at the live price?`)) return;
    ca.disabled = true; try { const r = await post("/api/live/paper/books/ghanshyam/close_all", {}); toast(`Closed ${r.closed} · ${rupees(r.net)}`); pageGhanshyam(); } catch (e) { toast(e.message); ca.disabled = false; } };
  const ins = $("#gh-install"); if (ins) ins.onclick = async () => { ins.disabled = true;
    try { const r = await post("/api/live/ghanshyam/install", {}); toast(`${r.name}: ${r.rules} Lab rules loaded`); pageGhanshyam(); } catch (e) { toast(e.message); ins.disabled = false; } };
  el.querySelectorAll("[data-gh-days]").forEach((b) => b.onclick = () => { L.ghDays = Number(b.dataset.ghDays); pageGhanshyam(); });
  const ga = $("#gh-all"); if (ga) ga.onclick = () => { L.ghAll = !L.ghAll; pageGhanshyam(); };
}

/* ---------------- register */
Object.assign(PAGES, { live: pageLive, scanner: pageScanner, sym: pageSym, alerts: pageAlerts, paper: pagePaper, connect: pageConnect,
  context: pageContext, moves: pageMoves, activity: pageActivity, fusion: pageFusion, proof: pageProof, scorecard: pageScorecard, briefs: pageBriefs, desk: pageDesk, chart: pageChart, world: pageWorld, insiders: pageInsiders,
  timemachine: pageTimeMachine, ask: pageAsk, watchlist: pageWatchlist, lab: pageLab, ghanshyam: pageGhanshyam, strict: pageStrict, quality: pageQuality, scoreboard: pageScoreboard });
window.addEventListener("hashchange", () => { stopPageTimer(); if (!location.hash.startsWith("#/chart") && CH.chart) { CH.chart.remove(); CH.chart = null; } main.classList.toggle("wide", location.hash.startsWith("#/chart")); });
pollSnapshot(); evStream();
aiStatus(true); setInterval(() => aiStatus(true), 5 * 60000);

/* side bar: today's paper P&L (booked + open), every 5 s */
async function navPnl() {
  const el = $("#nav-pnl"); if (!el) return;
  try {
    const m = await api("/api/live/paper/mini");
    if (!m.running) { el.textContent = ""; el.className = "nav-pnl"; return; }
    const v = Math.round(m.today || 0);
    el.textContent = `${v >= 0 ? "+" : "−"}₹${Math.abs(v).toLocaleString("en-IN")}`;
    el.className = `nav-pnl ${v > 0 ? "pos" : v < 0 ? "neg" : ""}`;
    el.title = `${m.book?.endsWith("#five_conviction") ? "Paper A · " : ""}Today: ${el.textContent} (booked + ${m.open} open) · account ${rupees(m.equity)} · free ${rupees(m.free)}`;
  } catch (_) {}
}
navPnl(); setInterval(navPnl, 5000);

/* ---------------- System & logins: every connection, its job, its health, all logins, and the no-clash checks */
async function pageSystem() {
  stopPageTimer();
  const pill = (s) => s === "ok" ? `<span class="pill p-up">OK</span>` : s === "warn" ? `<span class="pill p-amber">Check</span>`
    : s === "bad" ? `<span class="pill p-down">Fix</span>` : `<span class="pill">Off</span>`;
  const mark = (ok) => ok === true ? `<span class="up">✓</span>` : ok === false ? `<span class="down">✗</span>` : `<span class="muted">–</span>`;
  let live = {};
  const draw = async () => {
    let x;
    try { x = await api("/api/system"); } catch (e) { if (state.page === "system") main.innerHTML = `<div class="empty"><h2>System status unavailable</h2><p>${esc(e.message)}</p></div>`; return; }
    if (state.page !== "system") return;
    const S = Object.fromEntries(x.services.map((s) => [s.id, s]));
    const up = S.upstox, dh = S.dhan, cl = S.claude, tg = S.telegram, tk = dh.token || {}, au = dh.auto || {};
    const clash = x.checks.filter((c) => c.ok === false);
    const ready = [
      ["Upstox logged in (live prices)", up.logged_in ? true : false],
      ["Dhan token valid (history, order book, news)", tk.dead ? (au.on && !au.blocked ? null : false) : dh.status === "ok" ? true : false],
      ["Dhan automatic login (TOTP)", au.on ? !au.blocked : null],
      ["Claude ready (notes, Ask, Lab ideas)", cl.status === "ok" ? true : cl.status === "off" ? null : false],
      ["Telegram set (alerts on your phone)", tg.status === "ok" ? true : null],
      [`Disk free ${x.free_gb} GB (10 GB+)`, x.free_gb >= 10],
      [`No clashes (${x.checks.filter((c) => c.ok === true).length} checks pass)`, clash.length ? false : true],
    ];
    const lv = (id) => live[id] ? `<div class="small" style="margin-top:6px">Live check: ${mark(live[id].ok)} ${esc(live[id].detail || "")}</div>` : "";
    const roles = (s) => `<ul class="small" style="margin:6px 0 0;padding-left:18px">${s.roles.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>`;
    const card = (s, body = "", actions = "") => `<div class="panel tight"><h3 style="display:flex;gap:8px;align-items:center;justify-content:space-between">${esc(s.name)} ${pill(s.status)}</h3>
      <div class="small">${esc(s.detail || "")}</div>${body}${lv(s.id)}<div class="small muted" style="margin-top:8px"><b>Used for</b></div>${roles(s)}
      ${actions ? `<div class="btn-row" style="margin-top:10px">${actions}</div>` : ""}</div>`;
    const depth = Object.entries(dh.depth || {}).map(([k, v]) => `${esc(k)}: ${esc(v)}`).join(" · ") || "off";
    main.innerHTML = `<div class="toolbar"><div><h1 class="page-title" style="margin:0">System &amp; logins ${pill(x.overall)}</h1>
        <p class="lede" style="margin:4px 0 0">Every connection, what it is for and whether it works, all logins in one place, and the checks that nothing collides. Version ${esc((x.version || {}).name || "")} · running ${esc(x.up_since || "")}.</p></div>
        <div class="btn-row" style="margin:0"><button class="btn primary" id="sy-check">Run live check</button><button class="btn" id="sy-refresh">Refresh</button></div></div>

      <div class="panel tight" style="margin-top:12px"><h3>Before the market opens</h3>
        <table class="mini"><tbody>${ready.map(([t, ok]) => `<tr><td style="width:28px">${mark(ok)}</td><td>${t}</td></tr>`).join("")}</tbody></table>
        ${clash.length ? `<p class="small down" style="margin:8px 0 0">Clash: ${clash.map((c) => esc(c.name + " — " + c.detail)).join("; ")}</p>` : ""}</div>

      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px;margin-top:12px">
        ${card(up, `<div class="small muted" style="margin-top:6px">Scanner: ${esc(up.scanner || "")}${up.last_tick ? " · last price " + esc(up.last_tick) : ""}${up.streaming ? " · " + up.streaming + " options streaming" : ""}</div>`,
          `<a class="btn primary" href="/upstox/login">Log in with Upstox</a><button class="btn" id="sy-uplogout">Log out</button><a class="btn" href="#/connect">API key &amp; secret</a>`)}
        ${card(dh, `<div class="small muted" style="margin-top:6px">Automatic login: ${au.on ? (au.blocked ? `<span class="down">stopped</span> (${esc(au.last_error || "")})` : `on${au.last_login ? " · last " + esc(au.last_login) : ""}`) : "off"} · calls today ${(dh.calls_today || 0).toLocaleString("en-IN")} / ${(dh.cap || 0).toLocaleString("en-IN")}<br>Order book: ${depth} · news &amp; movers: ${esc(dh.news_movers || "off")}${dh.movers_at ? " (movers " + esc(dh.movers_at) + ")" : ""}${bookLine(dh.book)}${chainLine(dh.chains)}${extraLine(dh.records, dh.cas)}${nextExpLine(dh.next_expiry)}${mainFeedLine(dh.main_feed)}${optFeedLine(dh.options_feed)}${errorsTodayLine(dh.errors_today)}</div>
          <div class="form-grid" style="margin-top:10px"><label class="field">Client ID<input id="sy-cid" value="${esc(dh.client_id || "")}" autocomplete="off"></label>
            <label class="field">Paste a token (optional)<input id="sy-tok" type="password" placeholder="only if not using TOTP" autocomplete="off"></label>
            <label class="field">Dhan login PIN<input id="sy-pin" type="password" inputmode="numeric" autocomplete="off"></label>
            <label class="field">TOTP key (text under Dhan's QR)<input id="sy-totp" type="password" autocomplete="off"></label></div>`,
          `<button class="btn" id="sy-dsave">Save</button><button class="btn primary" id="sy-auto">${au.on ? "Save new PIN / key" : "Turn on automatic login"}</button>${au.on ? `<button class="btn" id="sy-auto-off">Turn off TOTP</button>` : ""}<button class="btn" id="sy-tcheck">Check key</button><button class="btn" id="sy-dtest">Test Dhan</button><button class="btn" id="sy-renew">Renew now</button><div id="sy-dmsg" class="small" style="flex-basis:100%"></div>`)}
        ${card(cl, `<div class="small muted" style="margin-top:6px">Used today: ${cl.used || 0}. If it says "not logged in": open Terminal, type <code>claude</code>, log in.</div>
          ${cl.routing ? `<div class="small" style="margin-top:4px">Model per job: ${Object.entries(cl.tasks || {}).length ? Object.entries(cl.tasks).map(([k, v]) => `${esc(k)} → ${esc(v.model || "?")} (${v.n}×, ${v.avg_s}s${v.error ? ", error" : ""})`).join(" · ") : "Haiku for quick notes, Sonnet for alerts and answers, Opus for the evening research"}</div>` : ""}`,
          `<button class="btn" id="sy-ai">Test Claude (uses 1 message)</button><a class="btn" href="#/data">AI settings</a>`)}
        ${card(tg, "", `<button class="btn" id="sy-tg">Send test message</button><a class="btn" href="#/data">Telegram settings</a>`)}
        ${card(S.yahoo)}
        ${card(S.nse)}
        ${S.official ? card(S.official, (S.official.sources || []).length ? `<table class="mini" style="margin-top:6px"><tbody>${S.official.sources.map((x) => `<tr><td>${mark(x.ok)}</td><td class="small">${esc(x.name)}</td><td class="small muted r">${x.ok ? `${x.n} items` : esc(x.error || "")}</td></tr>`).join("")}</tbody></table>` : "") : ""}
      </div>

      ${healthPanel(x.health)}
      ${speedBudgets(x.perf && x.perf.guard)}
      ${speedPanel(x.perf)}
      ${qualityPanel(x.vault && x.vault.quality)}
      ${vaultPanel(x.vault)}${cloudPanel((x.vault || {}).cloud)}

      <div class="panel tight" style="margin-top:12px"><h3>Which source does what (and its limits)</h3>
        <div class="table-wrap"><table class="mini"><thead><tr><th>Source</th><th>Used for</th><th>Limits</th><th>Login</th></tr></thead><tbody>
          <tr><td>Upstox</td><td>Live prices of indices, stocks and options; option chains (and the data vault's stock chains every 30 min, spare calls only); instrument list</td><td>2,000 live options (app uses ≤1,900); REST calls paced under its 30-minute limit</td><td>Daily (Upstox ends it at 3:30 AM)</td></tr>
          <tr><td>Dhan Pro</td><td>200-level order book, news, market movers, the index members' recent bars</td><td>5 calls/s and 100,000/day shared by all parts (background ≤92,000)</td><td>Automatic (TOTP), token 24 h</td></tr>
          <tr><td>Claude</td><td>Notes, Ask Stockway, Lab ideas, ebook / transcript reading</td><td>Your Claude plan's usage</td><td>Claude Code on this Mac</td></tr>
          <tr><td>Telegram</td><td>Alerts and notices on your phone</td><td>–</td><td>Bot token (once)</td></tr>
          <tr><td>Yahoo Finance</td><td>World markets, VIX history</td><td>Free, unofficial</td><td>None</td></tr>
          <tr><td>NSE</td><td>Filings, insider trades, ban list, end-of-day files, corporate actions (splits, bonus, dividends)</td><td>Free</td><td>None</td></tr>
          <tr><td>NSE MCP (official)</td><td>End-of-day candles of the F&amp;O stocks for the next session's Nazar List; backup for corporate actions when NSE's website does not answer</td><td>Free, public, read-only; one request every 0.3 to 1.5 s; NSE: for educational and research use</td><td>None</td></tr>
          <tr><td>News feeds (ET, Mint, Business Standard, CNBC-TV18, Moneycontrol, Google News)</td><td>Headlines on the news page; between sessions also for the Nazar List, with the media's own "stocks to watch" lists</td><td>Free RSS; for the list every 30 min after the close, every 10 min before the open</td><td>None</td></tr>
          <tr><td>RBI, SEBI, PIB, NSE / BSE circulars</td><td>Official news and orders: event risk on alerts, Telegram for high-impact ones</td><td>Free RSS, read every 2 min in market hours</td><td>None</td></tr>
        </tbody></table></div>
        <p class="small muted" style="margin:6px 0 0">Live prices come only from Upstox; Dhan is never a second price feed, so the two can't disagree in the scanner. Market data only: no orders anywhere.</p></div>

      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px;margin-top:12px">
        <div class="panel tight"><h3>Background jobs</h3><table class="mini"><tbody>${x.jobs.map((j) => `<tr><td>${esc(j.name)}</td><td>${esc(j.state || "")}</td><td class="small muted">${esc(j.detail || "")}</td></tr>`).join("")}</tbody></table></div>
        <div class="panel tight"><h3>No-clash checks</h3><table class="mini"><tbody>${x.checks.map((c) => `<tr><td style="width:24px">${mark(c.ok)}</td><td>${esc(c.name)}<div class="small muted">${esc(c.detail || "")}</div></td></tr>`).join("")}</tbody></table></div>
      </div>
      <details class="panel tight" style="margin-top:12px"><summary><b>Bullets: every alert, setup, pattern and strategy kind</b> <span class="small muted">(${(x.bullets || []).length}, from live/registry.py)</span></summary>
        <div class="table-wrap" style="margin-top:8px"><table class="mini"><thead><tr><th>Kind</th><th>Family</th><th>Label</th><th class="r">Quiet for</th><th>Auto paper</th></tr></thead><tbody>
        ${(x.bullets || []).map((b) => `<tr><td><code>${esc(b.kind)}</code></td><td>${esc(b.family)}</td><td>${esc(b.label)}</td><td class="r">${b.cooldown != null ? (b.cooldown >= 999 ? "once a day" : b.cooldown + " min") : "default"}</td><td>${b.paper ? "yes" : ""}</td></tr>`).join("")}</tbody></table></div>
        <p class="small muted" style="margin:6px 0 0">Rules files (dated facts): ${(x.rules || []).map((r) => `${r.ok ? "✓" : "✗"} ${esc(r.name)}`).join(" · ")}</p></details>
      <div class="panel tight" style="margin-top:12px"><h3>Problems today</h3>${x.problems.length ? `<table class="mini"><tbody>${x.problems.map((p) => `<tr><td class="small">${esc(dayLabel(p.last))}</td><td class="r small">${p.n}×</td><td class="small">${esc(p.text)}</td></tr>`).join("")}</tbody></table>` : `<p class="small muted" style="margin:0">None.</p>`}</div>`;
    const act = (id, fn) => { const b = $(id); if (b) b.onclick = async () => { try { await fn(b); } catch (e) { toast(e.message); } }; };
    act("#sy-refresh", () => draw());
    act("#sy-where", async (b) => {                       // 2.97: 20 s look at every thread of the running app
      b.disabled = true; b.textContent = "Looking for 20 s…";
      try { window.SYS_WHERE = await api("/api/debug/where?secs=20"); } finally { b.disabled = false; }
      const el = $("#sy-where-out"); if (el) el.innerHTML = wherePanel(window.SYS_WHERE); b.textContent = "Look again (20 s)";
    });
    act("#sy-check", async (b) => { b.disabled = true; b.textContent = "Checking…"; const r = await post("/api/system/check", {}); live = Object.fromEntries(r.checks.map((c) => [c.id, c])); toast(`Live check done at ${r.at}`); draw(); });
    act("#sy-uplogout", async () => { await post("/api/live/logout", {}); toast("Logged out of Upstox"); draw(); });
    act("#sy-dhan-off", async () => { await post("/api/live/feeds/dhan_main", { on: false }); toast("Upstox only: Dhan's prices are set aside within a second"); setTimeout(draw, 1500); });   // 3.88.2
    act("#sy-dhan-on", async () => { await post("/api/live/feeds/dhan_main", { on: true }); toast("Dhan is the main feed again"); setTimeout(draw, 1500); });
    const saveDhan = async () => { const body = { "lab.dhan_client_id": $("#sy-cid").value.trim() }; const t = $("#sy-tok").value.trim(); if (t) body["lab.dhan_token"] = t; await post("/api/settings", body); };
    // 3.51: "Check key" shows the code the app makes from the typed key, to compare with the Authenticator (local only)
    act("#sy-tcheck", async () => { try { dmsg(keyCheckText(await post("/api/lab/dhan/totp-check", { secret: $("#sy-totp").value.trim() }))); } catch (e) { dmsg(e.message, true); } });
    // 3.50: Dhan messages stay in the card (a toast vanished before it could be read), and a failed check keeps what you typed
    const dmsg = (t, bad) => { const el = $("#sy-dmsg"); if (el) { el.textContent = t || ""; el.className = "small" + (bad ? " down" : ""); } };
    const dhanAuto = async (b) => {
      const pin = $("#sy-pin").value.trim(), secret = $("#sy-totp").value.trim();
      if (!pin || !secret) { dmsg("Enter both the Dhan PIN and the TOTP key, then press Turn on automatic login.", true); return; }
      const label = b.textContent; b.disabled = true; b.textContent = "Checking with Dhan…"; dmsg("Checking the PIN and TOTP key with Dhan…");
      try { const r = await post("/api/lab/dhan/auto", { pin, secret }); $("#sy-pin").value = ""; $("#sy-totp").value = "";
        toast(`Automatic login on: token valid till ${(r.token && r.token.expires) || "tomorrow"}`); draw(); }
      catch (e) { dmsg(e.message, true); b.disabled = false; b.textContent = label; }
    };
    act("#sy-dsave", async () => { await saveDhan();          // 3.50: Save with a PIN / TOTP key typed turns on automatic login (they were dropped before)
      if ($("#sy-pin").value.trim() || $("#sy-totp").value.trim()) { await dhanAuto($("#sy-auto")); return; }
      toast("Saved"); draw(); });
    act("#sy-auto", async (b) => { await saveDhan(); await dhanAuto(b); });
    act("#sy-auto-off", async () => { await fetch("/api/lab/dhan/auto", { method: "DELETE" }); toast("Automatic login off: PIN and key removed"); draw(); });
    act("#sy-dtest", async () => { await saveDhan(); try { const r = await post("/api/lab/dhan/test", {}); toast(`Dhan connected (${r.profile.dhanClientId || "ok"}${r.profile.dataPlan ? ", plan " + r.profile.dataPlan : ""})`); draw(); } catch (e) { dmsg(e.message, true); } });
    act("#sy-renew", async () => { try { const r = await post("/api/lab/dhan/renew", {}); toast(`Token renewed: valid till ${r.token.expires}`); draw(); } catch (e) { dmsg(e.message, true); } });
    act("#sy-ai", async () => { const r = await post("/api/ai/test", {}); toast(`${r.by} answered: ${r.text}`); draw(); });
    act("#sy-tg", async () => { await post("/api/telegram/test", {}); toast("Test message sent"); });
    stopPageTimer();
    const tick = () => {                   // refresh every 15 s, but never while you are typing a PIN / key / token
      if (state.page !== "system") return;
      const typing = ["#sy-pin", "#sy-totp", "#sy-tok", "#sy-cid"].some((id) => { const el = $(id); return el && (el.value && id !== "#sy-cid" || document.activeElement === el); });
      if (typing) { L.pageTimer = setTimeout(tick, 15000); return; }
      draw();
    };
    L.pageTimer = setTimeout(tick, 15000);
  };
  main.innerHTML = `<p class="muted">Checking every connection…</p>`;
  await draw();
}
/* 2.38: how quickly the app answers (every /api call timed), the Lab's own process, the Dhan download giving way */
function wherePanel(w) {
  // 2.97: which threads were running app code, and which code (webapp/sampler.py)
  if (!w) return "";
  if (w.busy) return `<p class="small muted">${esc(w.note)}</p>`;
  const share = Object.entries(w.busy_threads || {}).map(([k, v]) => `${k} busy: ${v}%`).join(" · ");
  return `<p class="small" style="margin:8px 0 4px"><b>Where the time went</b> <span class="muted">(${w.secs} s, ${w.samples} looks, ${w.threads} threads; on average ${w.busy_threads_avg} threads wanted the one Python core at once: ${esc(share)})</span></p>
    <div class="table-wrap"><table class="mini"><thead><tr><th>Thread</th><th class="r">Busy</th><th>App code it was in (share of the 20 s)</th></tr></thead><tbody>
    ${(w.rows || []).slice(0, 14).map((r) => `<tr><td class="small">${esc(r.thread)}${r.threads > 1 ? ` <span class="muted">×${r.threads}</span>` : ""}</td><td class="r small">${r.busy_pct}%</td>
      <td class="small">${r.top.slice(0, 3).map((t) => `<code>${esc(t.code)}</code> ${t.pct}%`).join("<br>")}</td></tr>`).join("")}</tbody></table></div>
    <p class="small muted" style="margin:4px 0 0">${esc(w.note)}</p>`;
}
/* 3.13 speed guard: every live part against its budget (live/speedguard.py, rules/speed.json) */
function speedBudgets(g) {
  if (!g || g.error || !(g.rows || []).length) return "";
  const f = (ms) => ms == null ? "–" : ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
  const any = g.rows.some((r) => r.checks);
  const rows = g.rows.map((r) => {
    const over = r.now != null && r.now > r.budget_ms, worst = r.max != null && r.max > r.budget_ms;
    return `<tr><td class="small" title="${esc(r.what)}">${esc(r.name)}${r.slow ? ` <span class="pill p-down">slow</span>` : ""}${r.detail && (r.slow || over) ? `<br><span class="muted">${esc(r.detail)}</span>` : ""}</td>
      <td class="r small ${over ? "down" : ""}">${f(r.now)}</td><td class="r small">${f(r.p95)}</td><td class="r small ${worst ? "down" : ""}">${f(r.max)}</td>
      <td class="r small muted">${f(r.budget_ms)}</td><td class="r small ${r.slow_checks ? "down" : "muted"}">${r.checks ? `${r.slow_checks} of ${r.checks}` : "–"}</td></tr>`; }).join("");
  const dr = g.alert_drain, sp = g.scan_parts;
  const parts = [sp && sp.parts ? `Last 5-minute scan: ${sp.parts.map((x) => `${esc(x[0])} ${f(x[1])}`).join(", ")}` : "",
    dr && dr.parts ? `Last alerts raised (${dr.n}): ${dr.parts.slice(0, 5).map((x) => `${esc(x[0])} ${f(x[1])}`).join(", ")}` : ""].filter(Boolean).join("<br>");
  return `<div class="panel tight" style="margin-top:12px"><h3>Speed budgets <span class="pill ${(g.slow_now || []).length ? "p-down" : any ? "p-up" : "p-amber"}">${(g.slow_now || []).length ? `${g.slow_now.length} slow now` : any ? "all quick" : "checks while the market is open"}</span></h3>
    <p class="small muted" style="margin:0 0 6px">Every part of the live path against its time budget, checked every ${g.every_s || 30} s while the market is open; ${g.sustain || 3} slow checks in a row = a warning here and on Telegram${g.saved_day ? ` (shown: the last saved day, ${esc(g.day || "")})` : ""}. The guard only measures: nothing trades on it.</p>
    <div class="table-wrap"><table class="mini"><thead><tr><th>Part</th><th class="r">Now</th><th class="r">95% today</th><th class="r">Worst</th><th class="r">Budget</th><th class="r">Over budget</th></tr></thead><tbody>${rows}</tbody></table></div>
    ${parts ? `<p class="small muted" style="margin:6px 0 0">${parts}</p>` : ""}</div>`;
}

function extraLine(r, c) {                        // 3.89: closing auction, technical / company records, first quotes
  if (!r && !c) return "";
  const n = (x) => (x || 0).toLocaleString("en-IN");
  return `<br>Closing auction (record): ${c ? `${esc(c.state || "–")}${c.quoted ? ` · ${n(c.quoted)} quoted` : ""}${c.error ? ` <span class="down">${esc(c.error)}</span>` : ""}` : "off"}`
    + (r ? ` · first quotes for Dhan-only options: ${n(r.seeded)}${r.waiting ? ` (${n(r.waiting)} waiting)` : ""} · technical rows ${n(r.technical)} · company files ${n(r.company)}${r.error ? ` <span class="down">${r.error_at ? `${esc(r.error_at)}: ` : ""}${esc(r.error)}</span>` : ""}` : "");
}

function nextExpLine(x) {                         // 4.04: the next expiry recorded next to the nearest one
  if (!x || !x.on) return "";
  const l = x.last, one = (s) => s && s.quotes ? `${s.spread_pct}% (${s.stocks_under} stocks tradable)` : "no quotes";
  return `<br>Next expiry (record): ${x.recording ? "every minute" : `one test call a day until ${esc(x.first ? dayLabel(x.first) : "–")}, then every minute`}${x.calls ? ` · today ${x.calls.toLocaleString("en-IN")} call${x.calls > 1 ? "s" : ""}, ${x.quoted} of ${x.options} options with bid and ask` : ""}${l ? ` · ${esc(dayLabel(l.day))}, ${l.days_left} days left: spread nearest ${one(l.near)}, next ${one(l.next)}` : ""}${x.error ? ` <span class="down">${x.error_at ? `${esc(x.error_at)}: ` : ""}${esc(x.error)}</span>` : ""}`;
}

function errorsTodayLine(rows) {                   // 3.92: every Dhan error of the day stays on the card (never hidden)
  if (!rows || !rows.length) return `<br>Errors today: <span class="up">none</span>`;
  const n = rows.reduce((s, r) => s + (r.n || 0), 0);
  return `<br><span class="down">Errors today: ${n}</span><ul class="small" style="margin:2px 0 0 16px;padding:0">${rows.slice(0, 8).map((r) => `<li><span class="down">${esc(r.source)}</span> · ${r.n}× · first ${esc(String(r.first).slice(0, 5))}, last ${esc(String(r.last).slice(0, 5))}: ${esc(r.text)}</li>`).join("")}${rows.length > 8 ? `<li>${rows.length - 8} more kinds: System → Problems today</li>` : ""}</ul>`;
}

function chainLine(c) {                           // 3.87: greeks for the options only Dhan streams
  if (!c) return "";
  return `<br>Option chains (greeks for Dhan-only options): ${(c.chains || 0).toLocaleString("en-IN")} chains, ${(c.greeks || 0).toLocaleString("en-IN")} greeks set · ${c.wanted || 0} underlyings${c.overdue ? `, ${c.overdue} overdue` : ""}${c.last_age_s != null ? ` · last ${c.last_age_s} s ago` : ""}${c.last_2min != null ? ` · ${c.last_2min} in the last 2 min (Dhan refuses the 11th)` : ""}${c.rate_limited ? ` · Dhan said "too many" ${c.rate_limited}×` : ""}${c.resting_s ? ` · resting ${c.resting_s} s` : ""}${c.error ? ` <span class="down">${c.errors_today ? `${c.errors_today} error${c.errors_today > 1 ? "s" : ""} today, last` : "error"}${c.error_at ? ` at ${esc(c.error_at)}` : ""}: ${esc(c.error)}</span>` : ""}`;
}

function bookLine(b) {                            // 3.86: the rest of Dhan's depth, record only
  if (!b) return "";
  const sl = (b.slots || []).map((x) => x.sym ? `${esc(x.sym)}${x.held_min != null ? ` (${x.held_min} min)` : ""}` : "free").join(", ");
  return `<br>Order book (record only): 200 levels on ${sl || "–"} · 20 levels: ${(b.d20 || {}).n || 0} stocks (${esc((b.d20 || {}).state || "–")}) · ${b.books || 0} books${b.error ? (b.back ? ` · last drop ${esc(b.error_at)}, live again` : ` <span class="down">${b.error_at ? `${esc(b.error_at)}: ` : ""}${esc(b.error)}</span>`) : ""}`;
}

function mainFeedLine(m) {                        // 3.85: Dhan as the main live feed, Upstox the backup
  if (!m || m.off) return m && m.rule_on ? "<br>Main live feed: <b>Dhan</b> (starts with the live scanner; Upstox the backup)" : "<br>Main live feed: Upstox only (rules/feeds.json dhan main off)";
  const f = m.feed || {}, t = m.ticks || {}, c = m.cross || {};
  const n = (x) => (x || 0).toLocaleString("en-IN");
  const sw = m.switch === false
    ? ` <button class="btn" id="sy-dhan-on" type="button">Use Dhan as main again</button>`
    : ` <button class="btn" id="sy-dhan-off" type="button">Switch to Upstox only</button>`;
  if (m.switch === false) return `<br><b>Main live feed: Upstox only</b> (your switch; Dhan still compared)${sw}`;
  return `<br><b>Main live feed: Dhan</b>${sw} ${m.healthy ? `<span class="pill p-up">live</span>` : `<span class="pill p-amber">quiet: Upstox carries the prices</span>`}${c.set_aside ? ` <span class="down">set aside: ${esc(c.set_aside)}</span>` : ""} · ${n(f.instruments)} instruments on ${f.up || 0} of ${f.connections || 0} connections (${n(m.extra_options)} options only on Dhan)${f.last_msg_age != null ? ` · last ${f.last_msg_age} s ago` : ""}${f.error ? ` <span class="down">${esc(f.error)}</span>` : ""}`
    + `<br>Ticks: Dhan ${n(t.dhan)} · Upstox newer ${n(t.upstox_newer)} · Upstox only ${n(t.upstox_only)} · Upstox held back ${n(t.upstox_dropped)}${c.compared ? ` · Dhan vs Upstox: <b>${c.match_pct}%</b> of ${n(c.compared)} same-second prices agree` : ""}`;
}

function optFeedLine(f) {                         // 3.83: Dhan options feed (shadow, record only)
  if (!f) return "<br>Options feed (shadow): off";
  const td = f.today || {};
  const cov = td.coverage_pct != null ? ` · ${td.coverage_pct}% of wanted options quoted today, ${td.only_dhan_avg ?? "–"} a minute that Upstox doesn't stream` : "";
  const agr = td.agree_pct ? ` · agrees with Upstox within 0.5% on ${td.agree_pct.agree_05}%` : "";
  return `<br>Options feed (shadow, record only): ${esc(f.state || "–")}${f.error ? ` <span class="down">${esc(f.error)}</span>` : ""} · ${(f.fresh || 0).toLocaleString("en-IN")} of ${(f.wanted || 0).toLocaleString("en-IN")} options fresh${f.per_sec != null ? ` · ${f.per_sec}/s` : ""}${cov}${agr}`;
}

function speedPanel(p) {
  if (!p || p.error) return "";
  const t = (ts) => ts ? new Date(ts * 1000).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }) : "–";
  const busyAt = (x) => {                        // 3.82: what every thread was doing while this call ran (its first look)
    const lk = (x.looks || [])[0];
    if (!lk) return "";
    const th = (lk.threads || []).slice(0, 3).map((c) => esc(c.length > 90 ? c.slice(0, 90) + "…" : c)).join("<br>");
    return `<br><span class="muted">at ${(lk.at_ms / 1000).toFixed(1)} s: ${lk.busy} thread${lk.busy === 1 ? "" : "s"} busy, ${lk.calls} call${lk.calls === 1 ? "" : "s"} running${th ? `<br>${th}` : ""}</span>`;
  };
  const slow = (p.slow || []).slice(0, 8).map((x) => `<tr><td class="small">${t(x.at)}${x.startup ? ` <span class="muted">just after start</span>` : ""}</td><td class="small"><code>${esc(x.path.length > 60 ? x.path.slice(0, 60) + "…" : x.path)}</code>${busyAt(x)}</td><td class="r small"><b class="down">${(x.ms / 1000).toFixed(1)} s</b></td></tr>`).join("");
  const top = (p.slowest || []).slice(0, 6).map((x) => `<tr><td class="small"><code>${esc(x.call)}</code></td><td class="r small">${x.avg_ms} ms</td><td class="r small muted">max ${x.max_ms} ms · ${x.n}×</td></tr>`).join("");
  const lab = p.lab_last;
  return `<div class="panel tight" style="margin-top:12px"><h3>Speed <span class="pill ${p.slow_last_hour_running ? "p-down" : p.slow_last_hour ? "p-amber" : "p-up"}">${p.slow_last_hour ? `${p.slow_last_hour} slow in the last hour${p.slow_last_hour_running == 0 ? " (all just after start)" : ""}` : "quick"}</span></h3>
    <p class="small muted" style="margin:0 0 6px">Every screen's data call is timed; over ${(p.slow_ms / 1000).toFixed(1)} s counts as slow. ${(p.calls || 0).toLocaleString("en-IN")} calls since ${t(p.since)}.
      The Strategy Lab runs in its own low-priority process${lab ? ` (last: ${esc(lab.job)}, ${esc(lab.how)}, ${Math.round(lab.secs / 60)} min, ended ${t(lab.at)})` : ""}; background Dhan downloads give way to screens, news and movers${p.dhan_gave_way ? ` (${p.dhan_gave_way.toLocaleString("en-IN")} times so far)` : ""}.</p>
    ${slow ? `<div class="table-wrap"><table class="mini"><thead><tr><th>When</th><th>Slow call</th><th class="r">Took</th></tr></thead><tbody>${slow}</tbody></table></div>` : ""}
    ${top ? `<details><summary class="small muted">Slowest kinds of call (average)</summary><div class="table-wrap"><table class="mini"><tbody>${top}</tbody></table></div>
      ${(p.parts || []).length ? `<p class="small muted" style="margin:6px 0 2px">Inside them (2.94):</p><div class="table-wrap"><table class="mini"><tbody>${p.parts.slice(0, 8).map((x) => `<tr><td class="small">${esc(x.part)}</td><td class="r small">${x.avg_ms} ms</td><td class="r small muted">max ${x.max_ms} ms · ${x.n}×</td></tr>`).join("")}</tbody></table></div>` : ""}</details>` : ""}
    <p style="margin:8px 0 0"><button class="btn" id="sy-where">${window.SYS_WHERE ? "Look again (20 s)" : "Where the time goes (20 s)"}</button>
      <span class="small muted">a 20-second look at every part of the running app; changes nothing</span></p>
    <div id="sy-where-out">${wherePanel(window.SYS_WHERE)}</div></div>`;
}

/* 2.33 health monitor: is the app really collecting data right now? */
function healthPanel(h) {
  if (!h) return "";
  const st = h.state || {};
  const row = (k, v) => v == null || v === "" ? "" : `<tr><td>${k}</td><td class="r">${esc(String(v))}</td></tr>`;
  const gaps = (h.gaps_today || []).filter((g) => g.market_mins >= 1);
  return `<div class="panel tight" style="margin-top:12px"><h3>Health monitor <span class="muted small">${h.last_check_s != null ? `checked ${h.last_check_s} s ago` : "starting"}</span></h3>
    <div class="vault-grid">
      <div><table class="mini"><tbody>
        ${row("Trading day", st.trading_day === false ? "no (weekend / holiday)" : st.trading_day ? "yes" : null)}
        ${row("Market", st.market_open ? "open" : "closed")}
        ${row("Live scanner", st.scanner)}
        ${row("Today's recording", st.recording)}
        ${row("Keep the Mac awake (market hours)", st.keep_awake || (h.keep_awake ? `on ${h.window}` : "off"))}
        ${row("Power", st.power)}
        ${row("Disk free", st.disk_free_gb != null ? st.disk_free_gb + " GB" : null)}
        ${row("Problems in the last 10 min", st.errors_10min)}</tbody></table>
        <p class="small muted" style="margin:6px 0 0">Telegram tells you if the Mac sleeps, the scanner or the recording stops, the disk fills up or the Mac runs on battery during the market, plus one summary after the close. Closing a MacBook's lid still puts it to sleep: keep it open and charging.</p></div>
      <div><b class="small">Gaps today</b>${gaps.length ? `<table class="mini"><tbody>${gaps.map((g) => `<tr><td>${esc(g.from_hm)}–${esc(g.to_hm)}</td><td class="r down">${g.market_mins} market min</td></tr>`).join("")}</tbody></table>` : `<p class="small muted" style="margin:4px 0">None: every market minute so far was recorded.</p>`}
        <b class="small" style="display:block;margin-top:8px">Latest notices</b>${(h.notices || []).length ? `<table class="mini"><tbody>${h.notices.slice(0, 6).map((n) => `<tr><td class="small">${esc(n.at)}</td><td class="small">${esc(n.text)}</td></tr>`).join("")}</tbody></table>` : `<p class="small muted" style="margin:4px 0">None.</p>`}</div>
    </div></div>`;
}

/* 2.33 data quality guard: suspect / stale prices, bad prints, alerts held */
function qualityPanel(q) {
  if (!q) return "";
  const st = q.state || {}, c = q.counts || {}, n = (x) => (x || 0).toLocaleString("en-IN");
  const tm = (ts) => ts ? hm(ts) : "";
  const list = (xs, f) => xs.length ? `<div class="table-wrap"><table class="mini"><tbody>${xs.map(f).join("")}</tbody></table></div>` : `<p class="small muted" style="margin:4px 0">None.</p>`;
  return `<div class="panel tight" style="margin-top:12px"><h3>Data quality guard <span class="muted small">mode: ${esc(q.mode || "")} · ${n(st.checked)} prices checked every few seconds</span></h3>
    <div class="vault-grid">
      <div><table class="mini"><tbody>
        <tr><td>Suspect right now</td><td class="r">${n(st.suspect)}</td></tr>
        <tr><td>Indices / stocks / futures with no update for minutes</td><td class="r">${n(st.stale)} of ${n(st.liquid)}</td></tr>
        <tr><td>Bad prints caught today</td><td class="r">${n(c.bad_prints)}</td></tr>
        <tr><td>Big moves checked and confirmed</td><td class="r">${n(c.real_moves)}</td></tr>
        <tr><td>Alerts held on suspect data</td><td class="r">${n(c.alerts_held)}</td></tr></tbody></table>
        <p class="small muted" style="margin:6px 0 0">A sudden jump is held for a few seconds: if it snaps back it was a bad print and is never used; if it stays it was a real move. Test trades never fill on an old or suspect quote. Everything is saved with the day's data.</p></div>
      <div><b class="small">Latest findings</b>${list((q.events || []).slice(0, 8), (e) => `<tr><td class="small">${tm(e.ts)}</td><td class="small" style="word-break:break-all">${esc(e.sym || e.key)} <span class="muted">${esc(e.kind)}</span></td><td class="small">${esc(e.what)}${e.a != null && e.b != null ? ` (${fx(e.a)} → ${fx(e.b)})` : ""}</td></tr>`)}
        <b class="small" style="display:block;margin-top:8px">Alerts held</b>${list((q.held || []).slice(0, 6), (h) => `<tr><td class="small">${tm(h.ts)}</td><td class="small">${esc(h.title || h.sym)}</td><td class="small muted">${esc(h.why)}</td></tr>`)}</div>
    </div></div>`;
}

/* 2.31 data vault: what is recorded for backtests, the bench styles and the mover sweep */
/* 3.96: the packed tick recording and its locked copy in Mandeep's own private bucket (lab/cloudcopy.py) */
function cloudPanel(c) {
  if (!c) return "";
  if (c.error) return `<div class="panel tight" style="margin-top:12px"><h3>Cloud copy</h3><p class="small down">Could not be read: ${esc(c.error)}</p></div>`;
  const L = c.last || {}, state = L.error ? `<span class="chip down">problem</span>` : c.ready ? `<span class="chip up">on</span>` : `<span class="chip static">not set up</span>`;
  const rows = (c.days || []).slice(0, 10).map((d) => `<tr><td>${esc(dayLabel(d.day))}</td><td class="r">${d.gb} GB</td><td class="small ${d.done ? "up" : "amber"}">${d.done ? (d.checked ? "complete, checked in the bucket" : "complete") : "partly up, goes on tonight"}</td></tr>`).join("");
  return `<div class="panel tight" style="margin-top:12px"><h3>Cloud copy of the ticks ${state}</h3>
    <p class="small muted" style="margin:0 0 8px">After the evening's replay the day is packed (every line checked), locked on this Mac, then copied to your private Backblaze bucket${L.bucket ? ` <b>${esc(L.bucket)}</b>` : ""}. The app never deletes anything there and stops at ${esc(String(c.max_gb))} GB. This Mac keeps the last ${esc(String(c.keep_local_days))} recorded days.</p>
    ${L.error ? `<p class="small down">Last run: ${esc(L.error)}. The recording on this Mac is untouched; it tries again tonight.</p>` : ""}
    ${c.ready ? "" : `<p class="small">To start it: make a private bucket and a key for that bucket in Backblaze, then run <code>.venv/bin/python tools/cloud_setup.py</code> in Terminal from the app's folder.</p>`}
    ${L.used_gb ? `<p class="small">In the bucket: ${L.used_gb} GB.</p>` : ""}
    ${rows ? `<table class="mini"><tbody>${rows}</tbody></table>` : ""}</div>`;
}
function vaultPanel(v) {
  if (!v || v.error) return v && v.error ? `<div class="panel tight" style="margin-top:12px"><h3>Data vault</h3><p class="small down">${esc(v.error)}</p></div>` : "";
  const t = v.today, n = (x) => (x || 0).toLocaleString("en-IN");
  const sw = v.chain_sweep, mv = v.movers, bn = v.bench || {};
  const famL = { buy: "Only buying", mixed: "Buying + selling", sell: "Only selling" };
  const styles = Object.entries(bn.styles || {}).map(([k, s]) => `<tr><td>${esc(s.label)}</td><td class="small muted">${famL[s.family] || s.family}</td><td class="r">${n(s.opened)}</td><td class="r small muted">${n(s.skipped)}</td></tr>`).join("");
  const days = (v.days || []).slice(0, 8).map((d) => `<tr><td>${esc(dayLabel(d.day))}</td><td class="r">${d.mb} MB</td><td class="small muted">${Object.keys(d.parts).join(", ")}</td></tr>`).join("");
  return `<div class="panel tight" style="margin-top:12px"><h3>Data vault <span class="muted small">recorded on this Mac for backtests: ${n(v.n_days)} day${v.n_days === 1 ? "" : "s"}, ${v.total_mb} MB</span></h3>
    <p class="small muted" style="margin:0 0 8px">${esc(v.note)}</p>
    <div class="vault-grid">
      <div><b class="small">Today</b>${t ? `<table class="mini"><tbody>
        <tr><td>Minutes recorded</td><td class="r">${n(t.minutes)}</td></tr>
        <tr><td>Instruments (prices each minute)</td><td class="r">${n(t.instruments)}</td></tr>
        <tr><td>Full option chains</td><td class="r">${n(t.chain_snaps)} <small class="muted">(${n(t.chain_syms)} symbols)</small></td></tr>
        <tr><td>Headlines</td><td class="r">${n(t.news)}</td></tr>
        <tr><td>Market context snapshots</td><td class="r">${n(t.context)}</td></tr>
        <tr><td>Candle patterns (every timeframe)</td><td class="r">${n(t.candles)} <small class="muted">(${n(t.candle_tfs)} timeframes)</small></td></tr></tbody></table>` : `<p class="small muted">Starts with the scanner.</p>`}
        ${v.candles && v.candles.last && Object.keys(v.candles.last).length ? `<p class="small muted" style="margin:6px 0 0">Candle scanner: ${Object.entries(v.candles.last).map(([tf, x]) => `${esc(tf)} ${esc(x.at)} · ${x.patterns} patterns, ${x.bench} tested`).join(" · ")}</p>` : ""}
        <p class="small muted" style="margin:6px 0 0">Stock chains: every ${v.cfg.stock_chains_every_min} min with spare Upstox calls${sw ? ` · last sweep ${esc(sw.at)}: ${sw.stocks} of ${sw.of} stocks in ${sw.secs} s${sw.waits ? `, waited ${sw.waits}× for spare calls` : ""}` : ""}.</p></div>
      <div><b class="small">Test bench styles (this session)</b>${styles ? `<table class="mini"><thead><tr><th>Style</th><th></th><th class="r">Trades</th><th class="r" title="Signals where a leg had no live price">No price</th></tr></thead><tbody>${styles}</tbody></table>` : `<p class="small muted">Starts with the scanner.</p>`}
        ${(bn.errors || []).length ? `<p class="small down">Skipped: ${bn.errors.map(esc).join("; ")}</p>` : ""}</div>
      <div><b class="small">Mover sweep</b>${mv ? `<p class="small" style="margin:4px 0">${esc(mv.at)}: ${(mv.picks || []).slice(0, 10).map((p) => `${esc(p.sym)} ${p.direction === "up" ? "▲" : "▼"}`).join(" · ") || "nothing moving enough"} · ${n(mv.opened)} test trades</p>
        <p class="small muted" style="margin:0">In play today (library rules run on them too): ${(mv.in_play || []).map(esc).join(", ") || "none yet"}</p>` : `<p class="small muted">Every 15 minutes from 9:30 while the scanner runs.</p>`}
        ${days ? `<b class="small" style="display:block;margin-top:8px">Past days</b><table class="mini"><tbody>${days}</tbody></table>` : ""}</div>
    </div></div>`;
}
Object.assign(PAGES, { system: pageSystem });
Object.assign(PAGES, { dayread: pageDayRead });                 // 3.67
Object.assign(PAGES, { replaylab: pageReplayLab });             // 3.69

/* ---------------- Options lens (live/lens.py): straddle, premium decay, IV, PCR, OI flow, OI by strike, market breadth,
   buildup heatmap, IV grid, sectors, contributors, FII / DII. All from the app's own minute recording. */
const LZ = { charts: {}, sym: null };
async function pageLens() {
  stopPageTimer();
  Object.values(LZ.charts).forEach((c) => { try { c.remove(); } catch (_) {} }); LZ.charts = {};
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  LZ.sym = (params.get("s") || LS.get("lensSym", "NIFTY")).toUpperCase(); LS.set("lensSym", LZ.sym);
  const IDX = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"];
  let stocks = []; try { stocks = (await symbolList()).stocks.filter((x) => !IDX.includes(x)); } catch (_) {}
  main.innerHTML = `<div class="toolbar"><div><h1 class="page-title" style="margin:0">Options lens</h1>
      <p class="lede" style="margin:4px 0 0">Straddle, premium decay, IV, PCR and who is adding positions, through the day, plus the whole market's breadth. Built from the app's own minute-by-minute recording; every value here is recorded, so the Lab can test it later.</p></div>
      <select id="lz-sym" aria-label="Symbol"><optgroup label="Indices">${IDX.map((x) => `<option ${x === LZ.sym ? "selected" : ""}>${x}</option>`).join("")}</optgroup><optgroup label="F&amp;O stocks">${stocks.map((x) => `<option ${x === LZ.sym ? "selected" : ""}>${esc(x)}</option>`).join("")}</optgroup></select></div>
    <div id="lz-kpis" class="kpis kpi6" style="margin-top:10px"></div>
    <div class="mtf-grid" style="margin-top:12px">
      <div class="mtf-cell"><div class="mtf-head"><b>ATM straddle</b> <span class="small muted">call + put at the strike nearest the price, and its average</span></div><div class="mtf-chart" id="lz-strad"></div></div>
      <div class="mtf-cell"><div class="mtf-head"><b>Call vs put premium</b> <span class="small muted">ATM; which side is decaying</span></div><div class="mtf-chart" id="lz-cepe"></div></div>
      <div class="mtf-cell"><div class="mtf-head"><b>Put OI − call OI</b> <span class="small muted">change since the open, lakh; above 0 = puts being written (support)</span></div><div class="mtf-chart" id="lz-oi"></div></div>
      <div class="mtf-cell"><div class="mtf-head"><b>ATM IV and PCR</b> <span class="small muted">IV (left), put-call ratio (right)</span></div><div class="mtf-chart" id="lz-iv"></div></div>
    </div>
    <div class="panel tight" style="margin-top:12px"><h3>OI by strike <span class="muted small">now, and change since the open (lakh), near the price</span></h3><div id="lz-strikes"></div></div>
    <h2 style="margin:20px 0 8px">Whole market <span id="lz-mses" class="muted small"></span></h2>
    <div class="mtf-grid"><div class="mtf-cell"><div class="mtf-head"><b>Breadth through the day</b> <span class="small muted">F&amp;O stocks up / down, % above VWAP</span></div><div class="mtf-chart" id="lz-breadth"></div></div>
      <div class="panel tight"><h3>Futures buildup</h3><div id="lz-build"></div></div></div>
    <div class="mtf-grid" style="margin-top:12px"><div class="panel tight"><h3>Sectors</h3><div id="lz-sec"></div></div>
      <div class="panel tight"><h3>Who is moving the index</h3><div id="lz-contrib"></div></div>
      <div class="panel tight"><h3>FII / DII and participants</h3><div id="lz-flows"></div></div></div>
    <div class="panel tight" style="margin-top:12px"><h3>IV grid <span class="muted small">every F&amp;O stock, highest IV first</span></h3><div id="lz-iv-grid"></div></div>`;
  $("#lz-sym").onchange = (e) => { location.hash = `#/lens?s=${encodeURIComponent(e.target.value)}`; };
  const LW = window.LightweightCharts;
  const mk = (id, opts = {}) => {
    if (LZ.charts[id]) return LZ.charts[id];
    const el = $("#" + id); if (!el || !LW) return null;
    const c = LW.createChart(el, lwOpts({ leftPriceScale: { visible: !!opts.left }, timeScale: { timeVisible: true, secondsVisible: false } }));
    c._s = {}; LZ.charts[id] = c; return c;
  };
  const put = (c, name, type, data, o = {}) => { if (!c) return; if (!c._s[name]) c._s[name] = c.addSeries(LW[type], { priceLineVisible: false, lastValueVisible: true, ...o }); c._s[name].setData(data || []); };
  const n2 = (v) => (v == null ? "–" : fk(v));
  const draw = async () => {
    if (state.page !== "lens") return;
    let x, m;
    try { [x, m] = await Promise.all([api(`/api/live/lens/${encodeURIComponent(LZ.sym)}`), api("/api/live/lens_market")]); }
    catch (e) { $("#lz-kpis").innerHTML = `<p class="muted">${esc(e.message)}</p>`; LZ.timer = setTimeout(draw, 30000); return; }
    const nw = x.now || {}, S = x.series || {};
    $("#lz-kpis").innerHTML = x.empty ? `<div class="kpi" style="grid-column:1/-1"><span>${esc(x.empty)}</span></div>` : [
      ["Straddle", n2(nw.straddle), nw.straddle_decay_pct != null ? `${nw.straddle_decay_pct > 0 ? "+" : ""}${nw.straddle_decay_pct}% since the first minute` : "ATM call + put"],
      ["ATM IV", n2(nw.atm_iv), nw.iv_chg_15m != null ? `${nw.iv_chg_15m > 0 ? "+" : ""}${nw.iv_chg_15m} in 15 min` : ""],
      ["PCR", n2(nw.pcr), "puts ÷ calls (OI)"], ["Max pain", n2(nw.max_pain), x.expiry ? "expiry " + esc(dayLabel(x.expiry)) : ""],
      ["Call wall", n2(nw.resistance), "biggest call OI"], ["Put wall", n2(nw.support), "biggest put OI"],
    ].map(([a, b, c]) => `<div class="kpi"><b>${b}</b><span>${a}${c ? ` · <small>${c}</small>` : ""}</span></div>`).join("") + (x.session && x.session !== "today" ? `<p class="small muted" style="grid-column:1/-1;margin:6px 12px">Showing the last recorded session: ${esc(dayLabel(x.session))}.</p>` : "");
    const a = mk("lz-strad"); put(a, "s", "LineSeries", S.straddle, { color: C.signal, lineWidth: 2, title: "Straddle" }); put(a, "v", "LineSeries", S.straddle_vwap, { color: C.amber, lineWidth: 1, lineStyle: 2, title: "Average" });
    const b = mk("lz-cepe"); put(b, "c", "LineSeries", S.ce, { color: C.down, lineWidth: 2, title: "Call" }); put(b, "p", "LineSeries", S.pe, { color: C.up, lineWidth: 2, title: "Put" });
    const c = mk("lz-oi"); put(c, "d", "HistogramSeries", (S.pe_minus_ce_oi_lakh || []).map((p) => ({ time: p.time, value: p.value, color: p.value >= 0 ? alpha(C.up, .6) : alpha(C.down, .6) })), { title: "PE − CE" });
    const d = mk("lz-iv", { left: true }); put(d, "iv", "LineSeries", S.atm_iv, { color: "#B04ACF", lineWidth: 2, priceScaleId: "left", title: "IV" }); put(d, "pcr", "LineSeries", S.pcr, { color: "#0F7C8C", lineWidth: 2, title: "PCR" });
    const st = x.strikes || [], mx = Math.max(1, ...st.map((r) => Math.max(r.ce_oi || 0, r.pe_oi || 0)));
    const bar = (v, col) => `<span style="display:inline-block;height:9px;width:${Math.round((v || 0) / mx * 100)}%;max-width:100%;background:${col};border-radius:2px"></span>`;
    $("#lz-strikes").innerHTML = st.length ? `<div class="table-wrap"><table class="mini"><thead><tr><th class="r">Call OI chg</th><th>Call OI</th><th class="r">Strike</th><th>Put OI</th><th>Put OI chg</th></tr></thead><tbody>
      ${st.map((r) => `<tr${nw.spot && Math.abs(r.strike - nw.spot) === Math.min(...st.map((q) => Math.abs(q.strike - nw.spot))) ? ` style="background:var(--itm)"` : ""}><td class="r ${(r.ce_chg || 0) > 0 ? "down" : "up"}">${n2(r.ce_chg)}</td><td style="width:30%;text-align:right">${bar(r.ce_oi, alpha(C.down, .55))} <small>${n2(r.ce_oi)}</small></td><td class="r"><b>${fk(r.strike)}</b></td><td style="width:30%"><small>${n2(r.pe_oi)}</small> ${bar(r.pe_oi, alpha(C.up, .55))}</td><td class="${(r.pe_chg || 0) > 0 ? "up" : "down"}">${n2(r.pe_chg)}</td></tr>`).join("")}</tbody></table></div>` : `<p class="small muted" style="margin:0">Strike OI shows while the scanner runs (options streaming).</p>`;
    const ms = $("#lz-mses"); if (ms) ms.textContent = m.session ? (m.session === "today" ? "today" : `last recorded session: ${dayLabel(m.session)}`) : "";   // 3.74
    const br = mk("lz-breadth", { left: true });
    put(br, "a", "LineSeries", (m.breadth || []).map((p) => ({ time: p.time, value: p.adv })), { color: C.up, lineWidth: 2, title: "Up" });
    put(br, "d", "LineSeries", (m.breadth || []).map((p) => ({ time: p.time, value: p.dec })), { color: C.down, lineWidth: 2, title: "Down" });
    put(br, "v", "LineSeries", (m.breadth || []).filter((p) => p.above_vwap_pct != null).map((p) => ({ time: p.time, value: p.above_vwap_pct })), { color: C.muted, lineWidth: 1, lineStyle: 2, priceScaleId: "left", title: "% > VWAP" });
    const BL = { long_buildup: ["Long buildup", "price ↑ OI ↑", "up"], short_covering: ["Short covering", "price ↑ OI ↓", "up"], short_buildup: ["Short buildup", "price ↓ OI ↑", "down"], long_unwinding: ["Long unwinding", "price ↓ OI ↓", "down"] };
    const bkey = (k) => Object.keys(BL).find((b) => (k || "").toLowerCase().replace(/ /g, "_").includes(b)) || k;
    const bu = {}; Object.entries(m.buildup || {}).forEach(([k, v]) => { const kk = bkey(k); (bu[kk] = bu[kk] || []).push(...v); });
    $("#lz-build").innerHTML = `<div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px">${Object.entries(BL).map(([k, [t, h, cls]]) => `<div><b class="${cls}">${t}</b> <span class="small muted">${h} · ${(bu[k] || []).length}</span><div class="small" style="margin-top:4px;line-height:1.7">${(bu[k] || []).slice(0, 8).map((r) => `<a href="#/lens?s=${encodeURIComponent(r.sym)}">${esc(r.sym)}</a> <span class="${(r.chg_pct || 0) >= 0 ? "up" : "down"}">${r.chg_pct ?? "–"}%</span>`).join(" · ") || "–"}</div></div>`).join("")}</div>`;
    $("#lz-sec").innerHTML = (m.sectors || []).length ? `<table class="mini"><tbody>${m.sectors.slice(0, 12).map((s) => `<tr><td>${esc(s.sector)}</td><td class="r ${s.chg >= 0 ? "up" : "down"}">${s.chg > 0 ? "+" : ""}${s.chg}%</td><td class="small muted">${s.up}/${s.n} up</td></tr>`).join("")}</tbody></table>` : `<p class="small muted" style="margin:0">While the scanner runs.</p>`;
    const cb = m.contributors || {};
    $("#lz-contrib").innerHTML = Object.keys(cb).length ? Object.entries(cb).slice(0, 2).map(([idx, v]) => `<div class="small"><b>${esc(idx)}</b> ${v.actual > 0 ? "+" : ""}${v.actual} pts (explained ${v.explained})</div><table class="mini" style="margin-bottom:6px"><tbody>${(v.rows || []).slice(0, 6).map((r) => `<tr><td>${esc(r.sym)}</td><td class="r ${r.points >= 0 ? "up" : "down"}">${r.points > 0 ? "+" : ""}${r.points}</td></tr>`).join("")}</tbody></table>`).join("") : `<p class="small muted" style="margin:0">While the scanner runs.</p>`;
    const fl = m.flows || {}, fd = fl.fii_dii || {}, pr = fl.participants || [];
    const cash = (w) => fd[w] && fd[w].net != null ? `${fd[w].net > 0 ? "+" : ""}${fk(fd[w].net)} cr` : "–";
    $("#lz-flows").innerHTML = `${fd.FII || fd.DII ? `<p class="small" style="margin:0 0 6px">${esc(dayLabel((fd.FII || fd.DII).date))}: FII cash <b>${cash("FII")}</b> · DII cash <b>${cash("DII")}</b></p>` : ""}
      ${pr.length ? `<table class="mini"><thead><tr><th>Who</th><th class="r">Index fut long %</th><th class="r">Calls net</th><th class="r">Puts net</th></tr></thead><tbody>${pr.map((r) => `<tr><td>${esc(r.who)}</td><td class="r">${r.fut_long_pct ?? "–"}</td><td class="r">${fk(r.call_net)}</td><td class="r">${fk(r.put_net)}</td></tr>`).join("")}</tbody></table>` : `<p class="small muted" style="margin:0">From NSE after the close (Market context).</p>`}`;
    const ig = m.iv_grid || [];
    $("#lz-iv-grid").innerHTML = ig.length ? `<div class="table-wrap" style="max-height:360px;overflow:auto"><table class="mini"><thead><tr><th>Stock</th><th class="r">ATM IV</th><th class="r">IV 15-min chg</th><th class="r">IV ÷ HV</th><th class="r">Price chg</th><th class="r">PCR</th></tr></thead><tbody>${ig.slice(0, 60).map((r) => `<tr><td><a href="#/lens?s=${encodeURIComponent(r.sym)}">${esc(r.sym)}</a></td><td class="r">${n2(r.atm_iv)}</td><td class="r ${(r.iv_chg_15m || 0) > 0 ? "up" : (r.iv_chg_15m || 0) < 0 ? "down" : ""}">${n2(r.iv_chg_15m)}</td><td class="r">${n2(r.iv_hv)}</td><td class="r ${(r.chg_pct || 0) >= 0 ? "up" : "down"}">${n2(r.chg_pct)}%</td><td class="r">${n2(r.pcr)}</td></tr>`).join("")}</tbody></table></div>` : `<p class="small muted" style="margin:0">While the scanner runs.</p>`;
    Object.values(LZ.charts).forEach((ch) => { if (!ch._fit) { ch.timeScale().fitContent(); ch._fit = true; } });
    stopPageTimer(); L.pageTimer = setTimeout(draw, 60000);
  };
  draw();
}
/* 2.98 Day calendar (live/daybook.py): every market day green or red; a day's market, trades, why, misses, AI review */
const CAL = { month: null, day: null, acct: "all", data: null };
const kRs = (v) => { const a = Math.abs(v || 0); const s = v < 0 ? "−" : v > 0 ? "+" : ""; return a >= 100000 ? `${s}₹${(a / 100000).toFixed(1)}L` : a >= 1000 ? `${s}₹${(a / 1000).toFixed(1)}k` : `${s}₹${Math.round(a)}`; };
function calSpark(path, w = 150, h = 34) {
  if (!path || path.length < 2) return "";
  const lo = Math.min(...path), hi = Math.max(...path), span = hi - lo || 1;
  const pts = path.map((v, i) => `${(i / (path.length - 1) * w).toFixed(1)},${(h - 2 - (v - lo) / span * (h - 4)).toFixed(1)}`).join(" ");
  const up = path[path.length - 1] >= path[0];
  return `<svg class="cal-spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><polyline fill="none" stroke="var(${up ? "--up" : "--down"})" stroke-width="1.6" points="${pts}"/></svg>`;
}
function calNet(d) { return CAL.acct === "all" ? d.net : ((d.accounts || {})[CAL.acct] || {}).net || 0; }
function calGrid(c) {
  const [y, m] = c.month.split("-").map(Number);
  const byDay = Object.fromEntries((c.days || []).map((d) => [d.day, d]));
  const max = Math.max(1, ...(c.days || []).map((d) => Math.abs(calNet(d))));
  const first = new Date(Date.UTC(y, m - 1, 1)), last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const cells = [];
  let lead = (first.getUTCDay() + 6) % 7; if (lead > 4) lead = 0;
  for (let i = 0; i < lead; i++) cells.push(`<div></div>`);
  for (let dd = 1; dd <= last; dd++) {
    const dt_ = new Date(Date.UTC(y, m - 1, dd)), wd = dt_.getUTCDay();
    if (wd === 0 || wd === 6) continue;
    const key = `${c.month}-${String(dd).padStart(2, "0")}`, d = byDay[key];
    if (!d) { cells.push(`<div class="cal-day empty" aria-hidden="true"><span class="d"><span>${dd}</span></span>${key === c.today ? `<span class="x">today</span>` : ""}</div>`); continue; }
    const net = calNet(d), a = Math.round(12 + 40 * Math.min(1, Math.abs(net) / max));
    const bg = net ? `background: color-mix(in srgb, var(${net > 0 ? "--up" : "--down"}) ${a}%, var(--paper))` : "";
    const tags = `${d.expiry ? `<span class="cal-tag" title="Options expiring that day were traded">Expiry</span>` : ""}${(d.reviews || []).length ? `<span class="cal-tag" title="AI review written">AI</span>` : ""}`;
    cells.push(`<button class="cal-day ${CAL.day === key ? "sel" : ""}" data-cal="${key}" style="${bg}" aria-label="${key}: ${rupees(net)}">
      <span class="d"><span>${dd}${key === c.today ? `<span class="x"> · today</span>` : ""}</span><span class="tags">${tags}</span></span>
      <span class="n">${net ? kRs(net) : "₹0"}</span>
      <span class="x">${d.n} closed${d.open ? ` · ${d.open} open` : ""}${d.void ? ` · <span title="filled at a frozen quote: kept, not counted">${d.void} void</span>` : ""}${d.nifty_chg != null ? ` · Nifty ${d.nifty_chg > 0 ? "+" : ""}${d.nifty_chg}%` : ""}</span></button>`);
  }
  return `<div class="cal-grid">${["Mon", "Tue", "Wed", "Thu", "Fri"].map((w) => `<div class="cal-head">${w}</div>`).join("")}${cells.join("")}</div>`;
}
function calReview(r, notes) {
  if (!r) return "";
  const rep = r.report, when = r.slot && /^\d{4}$/.test(r.slot) ? `${r.slot.slice(0, 2)}:${r.slot.slice(2)}` : "on request";
  if (!rep) return `<p class="small muted">AI review (${esc(when)}): ${esc(r.note || "no answer")}</p>`;
  Object.assign(notes, rep.trade_notes || {});
  const sec = (t, xs) => xs && xs.length ? `<h4>${t}</h4><ul class="small">${xs.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "";
  return `<div class="cal-review"><p class="small muted" style="margin:0">AI review written at ${esc(when)}${r.ideas_added ? ` · ${r.ideas_added} idea(s) put on trial in the multiverse` : ""}</p>
    ${rep.market ? `<p style="margin:6px 0">${esc(rep.market)}</p>` : ""}
    ${sec("What went right", rep.right)}${sec("What went wrong", rep.wrong)}${sec("Missed, late or left early", rep.missed)}
    ${sec("Trades the system could have taken", rep.could_take)}${sec("What the system can learn", rep.learn)}${sec("What to change in its training", rep.training)}
    ${rep.next ? `<p class="small"><b>Next session:</b> ${esc(rep.next)}</p>` : ""}</div>`;
}
async function calShowDay(day) {
  const el = $("#cal-detail"); if (!el) return;
  CAL.day = day;
  document.querySelectorAll("[data-cal]").forEach((b) => b.classList.toggle("sel", b.dataset.cal === day));
  el.innerHTML = `<p class="muted">Loading ${esc(day)}…</p>`;
  let b; try { b = await api(`/api/live/day/${day}`); } catch (e) { el.innerHTML = `<p class="down">${esc(e.message)}</p>`; return; }
  const notes = {}, revs = (b.reviews || []).slice().reverse();
  const revHtml = revs.length ? calReview(revs[0], notes) : `<p class="small muted">No AI review for this day yet: it is written at ${esc((CAL.data && CAL.data.times || []).join(" and "))} on market days, or now with the button.</p>`;
  const older = revs.slice(1).map((r) => `<details><summary class="small muted">Earlier review (${esc(/^\d{4}$/.test(String(r.slot)) ? `${String(r.slot).slice(0, 2)}:${String(r.slot).slice(2)}` : r.slot)})</summary>${calReview(r, {})}</details>`).join("");
  const dt_ = new Date(day + "T00:00:00").toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  const acc = (b.accounts || []).map((a) => `<span class="chip ${a.net > 0 ? "good" : a.net < 0 ? "bad" : ""}">${esc(a.name)} ${rupees(a.net)}${a.open_pnl ? ` · open ${rupees(a.open_pnl)}` : ""}${a.void ? ` · <span title="filled at a frozen quote: kept, not counted">${a.void} void</span>` : ""}</span>`).join("");
  const nf = (v) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 1 });
  const mk = (b.market || []).map((m) => `<tr><td><b>${esc(m.sym)}</b></td><td class="r">${nf(m.open)}</td><td class="r">${nf(m.last)} <small class="muted">${esc(m.last_at)}</small></td>
      <td class="r ${m.chg_from_open >= 0 ? "up" : "down"}">${m.chg_from_open > 0 ? "+" : ""}${m.chg_from_open}%</td><td class="small nw">high ${nf(m.high)} at ${esc(m.high_at)}<br>low ${nf(m.low)} at ${esc(m.low_at)}</td><td>${calSpark(m.path)}</td></tr>`).join("");
  const rows = (b.trades || []).filter((t) => CAL.acct === "all" || t.account === CAL.acct).map((t) => {
    const seg = `${t.seg === "index" ? "Index" : "Stock"} ${esc(t.side || "")}${t.same_day ? ` <span class="cal-tag">expiry today</span>` : ""}`;
    const pc = t.pct == null ? "" : ` <small class="${t.pct >= 0 ? "up" : "down"}">${t.pct > 0 ? "+" : ""}${t.pct}%</small>`;
    const chips = (t.chips || []).filter((c) => c.code !== "target" && c.code !== "stop").map((c) => `<span class="chip ${c.tone}">${esc(c.text)}</span>`).join("");
    const note = notes[t.id] ? `<div class="small" style="margin-top:3px"><b>AI:</b> ${esc(notes[t.id])}</div>` : "";
    return `<tr><td class="small nw">${esc(t.entry_at)}–${esc(t.exit_at)}</td><td class="small">${esc(t.account_name)}</td><td><b>${esc(t.label || t.sym)}</b><div class="small muted">${seg}</div></td>
      <td class="small">${esc(t.kind_name || t.kind || "")}${t.alert_at && t.alert_at !== "–" ? ` <span class="muted">alert ${esc(t.alert_at)}</span>` : ""}</td>
      <td class="r small">${t.entry} → ${t.exit != null ? t.exit : "open"}${pc}${t.peak_pct != null ? `<div class="muted">best ${t.peak_pct > 0 ? "+" : ""}${t.peak_pct}%</div>` : ""}</td>
      <td class="r nw ${t.net > 0 ? "up" : t.net < 0 ? "down" : ""}"><b>${t.status === "closed" ? rupees(t.net) : t.status === "void" ? `<span title="filled at a frozen quote: kept, not counted">void</span>` : "open"}</b></td>
      <td class="small"><div>${esc(t.why)}</div><div>${chips}</div>${note}</td></tr>`;
  }).join("");
  const missed = (b.missed || []).map((m) => `<li>${esc(m.text)}</li>`).join("");
  const lessons = (b.lessons || []).map((x) => `<li>${esc(x.text)}</li>`).join("");
  el.innerHTML = `<div class="panel" style="margin-top:14px">
    <h2 style="margin:0 0 4px">${esc(dt_)} <span class="${b.net >= 0 ? "up" : "down"}">${rupees(b.net)}</span></h2>
    <p class="small muted" style="margin:0 0 8px">${b.n} closed (${b.won} won)${b.open ? ` · ${b.open} open` : ""}${b.void ? ` · ${b.void} void` : ""} · every paper account, after charges${(b.gaps || []).length ? ` · app not running: ${b.gaps.map((g) => esc(g.join("–"))).join(", ")}` : ""}</p>
    <div style="margin-bottom:10px">${acc || `<span class="muted small">No paper trades this day.</span>`}</div>
    ${mk ? `<h3 style="margin:10px 0 4px">The market</h3><div class="table-wrap"><table class="mini"><thead><tr><th>Index</th><th class="r">Open</th><th class="r">Last</th><th class="r">Day</th><th>Range</th><th>Path</th></tr></thead><tbody>${mk}</tbody></table></div>` : ""}
    <h3 style="margin:14px 0 4px">AI review</h3>${revHtml}${older}
    <p style="margin:8px 0 0"><button class="btn" id="cal-ai" ${b.reviewing ? "disabled" : ""}>${b.reviewing ? "Writing the review…" : "Write the AI review now"}</button> <span class="small muted">one deep AI message (a minute or two); its ideas go on trial, nothing trades on them</span></p>
    ${lessons ? `<h3 style="margin:14px 0 4px">What cost money (rule checks)</h3><ul class="small" style="margin:0 0 0 18px">${lessons}</ul>` : ""}
    <h3 style="margin:14px 0 4px">Every trade and why</h3>
    ${rows ? `<div class="table-wrap"><table class="mini"><thead><tr><th>Time</th><th>Account</th><th>Trade</th><th>Signal</th><th class="r">Entry → exit</th><th class="r">Net</th><th>Why it made or lost money</th></tr></thead><tbody>${rows}</tbody></table></div>` : `<p class="small muted">No trades${CAL.acct !== "all" ? " in this account" : ""} this day.</p>`}
    ${missed ? `<h3 style="margin:14px 0 4px">Missed</h3><ul class="small" style="margin:0 0 0 18px">${missed}</ul>` : ""}</div>`;
  const btn = $("#cal-ai");
  if (btn) btn.onclick = async () => {
    btn.disabled = true; btn.textContent = "Writing the review…";
    try { await api(`/api/live/day/${day}/review`, { method: "POST" }); } catch (e) { toast(e.message); }
    const poll = async () => { if (state.page !== "calendar" || CAL.day !== day) return; let x; try { x = await api(`/api/live/day/${day}`); } catch (_) { return; }
      if (x.reviewing) setTimeout(poll, 5000); else { calShowDay(day); calLoad(CAL.month, true); } };
    setTimeout(poll, 5000);
  };
}
async function calLoad(month, keepDay) {
  const el = $("#cal-grid"); if (!el) return;
  let c; try { c = await api(`/api/live/calendar?month=${month}`); } catch (e) { el.innerHTML = `<p class="down">${esc(e.message)}</p>`; return; }
  CAL.data = c; CAL.month = c.month;
  const t = c.total || {};
  const sel = $("#cal-acct");
  if (sel) { const cur = CAL.acct; sel.innerHTML = `<option value="all">All accounts</option>` + Object.entries(c.names || {}).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join(""); sel.value = cur; }
  const tot = CAL.acct === "all" ? t.net : (c.days || []).reduce((s, d) => s + calNet(d), 0);
  $("#cal-month").textContent = new Date(c.month + "-01T00:00:00").toLocaleDateString("en-IN", { month: "long", year: "numeric" });
  $("#cal-total").innerHTML = `Month <b class="${tot >= 0 ? "up" : "down"}">${rupees(tot)}</b> · ${t.green || 0} green, ${t.red || 0} red of ${t.days || 0} days`;
  el.innerHTML = calGrid(c);
  el.querySelectorAll("[data-cal]").forEach((b) => b.onclick = () => calShowDay(b.dataset.cal));
  if (!keepDay) {
    const pick = (c.days || []).some((d) => d.day === CAL.day) ? CAL.day : (c.days || []).length ? c.days[c.days.length - 1].day : null;
    if (pick) calShowDay(pick); else $("#cal-detail").innerHTML = `<p class="muted" style="margin-top:12px">No paper trades in this month.</p>`;
  }
}
async function pageCalendar() {
  main.innerHTML = `<h1 class="page-title">Day calendar</h1>
    <p class="muted" style="margin-top:0">Every market day green or red: the net after charges of all paper accounts (or one). Click a day for what the market did, every trade with its segment and why it made or lost money, what was missed, and the AI's review (written at 13:30 and after the close).</p>
    <div class="cal-bar"><button class="btn" id="cal-prev" aria-label="Previous month">‹</button><b id="cal-month" style="min-width:130px;text-align:center"></b><button class="btn" id="cal-next" aria-label="Next month">›</button>
      <label class="small" style="max-width:100%;min-width:0">Account <select id="cal-acct" style="max-width:220px"><option value="all">All accounts</option></select></label><span class="small" id="cal-total"></span></div>
    <div id="cal-grid"><p class="muted">Loading…</p></div><div id="cal-detail"></div>`;
  const shift = (n) => { const [y, m] = (CAL.month || new Date().toISOString().slice(0, 7)).split("-").map(Number); const d = new Date(Date.UTC(y, m - 1 + n, 1)); calLoad(d.toISOString().slice(0, 7)); };
  $("#cal-prev").onclick = () => shift(-1);
  $("#cal-next").onclick = () => shift(1);
  $("#cal-acct").onchange = (e) => { CAL.acct = e.target.value; calLoad(CAL.month, true); if (CAL.day) calShowDay(CAL.day); };
  const q = new URLSearchParams(location.hash.split("?")[1] || "");
  if (q.get("d")) CAL.day = q.get("d");
  await calLoad((q.get("d") || CAL.month || "").slice(0, 7) || new Date().toISOString().slice(0, 7));
}
Object.assign(PAGES, { lens: pageLens, board: pageBoard });
Object.assign(PAGES, { calendar: pageCalendar });

/* ---------------- 3.01: Stockway Pro v1 (on trial): option buying, every check voting together */
const PRO = { seg: "index" };
const PRO_WORDS = { breakout: "Breakout", trend_day: "Trend day", trend: "Trend", momentum: "Momentum", structure: "Levels / lines",
  vwap: "VWAP", flow: "Order flow / OI", option: "Option (premium / IV)", ema: "EMA 5 / 10 videos", chase: "Not chasing",
  move_vs_decay: "Move vs decay", tradability: "Tradable option", strength: "Strength vs Nifty", ghanshyam: "Ghanshyam's points",
  strategies: "Other strategies / patterns", mindgame: "MindGame (all)", forecast: "Candle forecast", pro_mind: "MindGame (proven 3 + 1)",
  daytype: "Day type (09:45)",
  /* 3.08: the early breakout's checks */
  first_candle: "Strong first candle", gap_same_way: "Gap and first candle the same way", vwap_side: "Right side of VWAP",
  index_with: "Index with it", flow_with: "Order flow with it", option_ok: "Tradable option", no_chase: "Not chasing" };
/* 3.08: the Vote Lab's votes are named in rules/pro_votes.json (x_<name> on a signal) */
const proW = (k) => PRO_WORDS[k] || (String(k).startsWith("x_") && PRO.data && (PRO.data.votes || {})[k.slice(2)] ? PRO.data.votes[k.slice(2)].words : k);
function proSig(s, strong) {
  const dir = s.dir === "up" ? `<span class="up">CALL ▲</span>` : `<span class="down">PUT ▼</span>`;
  const res = s.result ? ` · ${esc(s.result)} ${s.r != null ? `<b class="${s.r >= 0 ? "up" : "down"}">${s.r > 0 ? "+" : ""}${Number(s.r).toFixed(2)}R</b>` : ""}` : "";
  const why = Object.entries(s.why || {}).map(([k, v]) => `${esc(proW(k))}: ${esc(v)}`).join(" · ");
  return `<li class="pro-sig"><div class="pro-sig-h"><b>${esc(s.sym)}</b> ${dir} <span class="pill ${strong ? "good" : ""}">${Number(s.score).toFixed(0)}/100</span>
      <small class="muted">${esc(s.at)}${s.trigger ? ` · ${esc(s.trigger)}` : ""}${s.stop != null ? ` · stop ${fx(s.stop)}` : ""}${res}</small></div>
    <div class="small"><span class="muted">With:</span> ${(s.with || []).map((k) => esc(proW(k))).join(", ") || "–"}
      ${(s.against || []).length ? ` · <span class="muted">Against:</span> <span class="down">${s.against.map((k) => esc(proW(k))).join(", ")}</span>` : ""}
      ${(s.groups || []).length ? ` · <span class="muted">${s.groups.length} group${s.groups.length > 1 ? "s" : ""}</span>` : ""}
      ${s.gate ? ` · <span class="amber" title="This account's must-have / must-not checks">not bought here: ${esc(s.gate)}</span>` : ""}</div>
    ${why ? `<div class="small muted">${why}</div>` : ""}</li>`;
}
function proTradeRows(rows, live) {
  return rows.map((t) => `<tr ${live && t.opt_key ? `data-qk="${esc(t.opt_key)}" data-entry="${t.entry}" data-qty="${t.qty || 0}" data-dir="${t.dir || 1}"` : ""}>
      <td><b>${esc(t.label || t.sym)}</b><br><small class="muted">${esc(t.day || "")} ${t.entry_ts ? hms(t.entry_ts) : ""}${t.reason ? ` · ${esc(t.reason)}` : ""}</small></td>
      <td class="r nw">${fx(t.entry)}</td><td class="r nw" data-q="now">${fx(live ? t.last : t.exit)}</td>
      <td class="r nw ${t.peak && t.entry ? "" : "muted"}">${t.peak && t.entry ? fpc((t.peak / t.entry - 1) * 100, 0) : "–"}</td>
      <td class="r nw ${(t.net || 0) >= 0 ? "up" : "down"}" data-q="pnl"><b>${live ? "open" : rupees(t.net)}</b></td></tr>`).join("");
}
function proTrades(h) {
  h = h || {};
  const head = `<thead><tr><th>Trade</th><th class="r">Entry</th><th class="r">Now / exit</th><th class="r">Best</th><th class="r">P&amp;L</th></tr></thead>`;
  const open = h.open || [], rows = h.rows || [], days = h.days || [];
  return `<p class="small">All days: <b class="${(h.net || 0) >= 0 ? "up" : "down"}">${rupees(h.net || 0)}</b> · ${h.n || 0} closed · ${h.won || 0} won${h.n ? ` (${Math.round(100 * (h.won || 0) / h.n)}%)` : ""} · ${open.length} open</p>
    ${open.length ? `<h3 class="pro-h3">Open now</h3><div class="table-wrap"><table class="tbl">${head}<tbody>${proTradeRows(open, true)}</tbody></table></div>` : ""}
    ${days.length ? `<h3 class="pro-h3">Day by day</h3><div class="table-wrap"><table class="tbl"><thead><tr><th>Day</th><th class="r">Trades</th><th class="r">Won</th><th class="r">Net</th></tr></thead>
      <tbody>${days.map((d) => `<tr><td><a href="#/calendar?d=${esc(dayLabel(d.day))}">${esc(dayLabel(d.day))}</a></td><td class="r">${d.n}</td><td class="r">${d.won}</td><td class="r ${d.net >= 0 ? "up" : "down"}"><b>${rupees(d.net)}</b></td></tr>`).join("")}</tbody></table></div>` : ""}
    ${rows.length ? `<h3 class="pro-h3">Closed trades</h3><div class="table-wrap"><table class="tbl">${head}<tbody>${proTradeRows(rows, false)}</tbody></table></div>`
      : `<p class="muted small">No closed Pro trade yet. The account buys only STRONG signals (Strong tab).</p>`}`;
}
function proFactors(f, votes) {
  if (!f || !f.n) return `<p class="muted small">No graded Pro signals yet: this fills in after the first market days (each signal is graded by its own exit).</p>`;
  const lab = (f.factors || []).filter((r) => String(r.factor).startsWith("x_"));
  const own = { ...f, factors: (f.factors || []).filter((r) => !String(r.factor).startsWith("x_")) };
  return proFactorTable(own) + (lab.length ? `<h3 class="pro-h3">Vote Lab <span class="pill">recorded only</span></h3>
    <p class="small muted">Every book, video and course turned into votes on the same signals (EMA 5 / 10 videos, Ghanshyam's points, Aseem's 51 strategies and the PDFs, candle patterns). They don't change the score or any trade; a vote is used only after it wins on new days (7 replayed days: only "beyond VWAP ± 2σ" and "a pause at the level" helped, and Pro v2 uses those two).</p>
    ${proFactorTable({ ...f, factors: lab }, votes, true)}` : "");
}
function proFactorTable(f, votes, isLab) {
  const t = f.tiers || {};
  const tier = (k, l) => t[k] ? `<td>${l}</td><td class="r">${t[k].n}</td><td class="r ${t[k].avg_r >= 0 ? "up" : "down"}">${t[k].avg_r > 0 ? "+" : ""}${t[k].avg_r}R</td><td class="r">${Math.round((t[k].win || 0) * 100)}%</td>` : `<td>${l}</td><td class="r">0</td><td></td><td></td>`;
  const src = (k) => isLab && votes && votes[String(k).slice(2)] ? `<br><small class="muted">${esc(votes[String(k).slice(2)].source)}</small>` : "";
  return `${isLab ? "" : `<div class="table-wrap"><table class="tbl"><thead><tr><th>Tier</th><th class="r">Signals</th><th class="r">Avg</th><th class="r">Won</th></tr></thead>
      <tbody><tr>${tier("strong", "Strong")}</tr><tr>${tier("medium", "Watch")}</tr><tr>${tier("low", "Low")}</tr></tbody></table></div>`}
    <div class="table-wrap"><table class="tbl"><thead><tr><th>${isLab ? "Vote" : "Check"}</th><th class="r">With</th><th class="r">Avg when with</th><th class="r">Against</th><th class="r">Avg when against</th><th class="r" title="3.07: every signal where this check was not with it (against or no view)">Avg when not with</th><th>Verdict</th></tr></thead>
      <tbody>${(f.factors || []).map((r) => `<tr><td>${esc(proW(r.factor))}${src(r.factor)}</td><td class="r">${r.n_with}</td>
        <td class="r ${r.avg_with >= 0 ? "up" : "down"}">${r.avg_with != null ? `${r.avg_with > 0 ? "+" : ""}${r.avg_with}R` : "–"}</td><td class="r">${r.n_against}</td>
        <td class="r ${r.avg_against >= 0 ? "up" : "down"}">${r.avg_against != null ? `${r.avg_against > 0 ? "+" : ""}${r.avg_against}R` : "–"}</td>
        <td class="r ${r.avg_not >= 0 ? "up" : "down"}">${r.avg_not != null ? `${r.avg_not > 0 ? "+" : ""}${r.avg_not}R <small class="muted">× ${r.n_not}</small>` : "–"}</td>
        <td class="small ${r.verdict === "lined up and worked" ? "up" : r.verdict === "did not help" ? "down" : "muted"}">${esc(r.verdict)}</td></tr>`).join("")}</tbody></table></div>
    ${isLab ? "" : `<p class="small muted">${f.n} graded signals since ${esc(dayLabel(f.since))}. R = the move in units of the setup's own stop distance.</p>`}`;
}
/* 3.08: Pro v2's rules and every account side by side */
const PRO_ACCT = { pro2_index: "Pro v2 · Index", pro2_stocks: "Pro v2 · Stocks", pro2_stocks_rider: "Pro v2 · Stocks, rider exit (challenger)",
  pro2_early: "Pro v2 · Early", pro_index: "Pro v1 · Index",
  pro_stocks: "Pro v1 · Stocks", pro_stocks_strict: "Pro v1 · Stocks strict", trail: "Trailing exit", main: "Main account" };
function proV2(d) {
  const w = d.v2 || {}, cmp = d.compare || [];
  const rows = cmp.map((x) => `<tr${x.acct === proSeg().acct ? ` class="sel"` : ""}><td>${x.acct === proSeg().acct ? "<b>" : ""}${esc(PRO_ACCT[x.acct] || x.acct)}${x.acct === proSeg().acct ? "</b>" : ""}</td>
      <td class="r nw ${x.net >= 0 ? "up" : "down"}"><b>${rupees(x.net)}</b></td><td class="r">${x.n}</td><td class="r">${x.n ? Math.round(100 * x.won / x.n) + "%" : "–"}</td>
      <td class="r">${x.green} / ${x.red}</td><td class="r nw ${x.worst < 0 ? "down" : ""}">${x.days ? rupees(x.worst) : "–"}</td></tr>`).join("");
  return `<h3 class="pro-h3">Pro v2 rules</h3><ul class="small" style="margin:0 0 0 18px">
      <li><b>Stocks:</b> ${esc(w.stocks || "")}</li><li><b>Index:</b> ${esc(w.index || "")}</li><li><b>Ranking:</b> ${esc(w.rank || "")}</li>
      <li><b>Size:</b> ${esc(w.size || "")}</li><li><b>Exit:</b> ${esc(w.exit || "")}</li>
      <li><b>On trial:</b> 09:45–11:00 fresh breaks only ${w.midmorning ? "<b class=\"up\">on</b>" : "off"} · after 3 losses on one side, fresh breaks only ${w.same_side ? "<b class=\"up\">on</b>" : "off"}</li></ul>
    ${rows ? `<h3 class="pro-h3">Every account, all days</h3><div class="table-wrap"><table class="tbl"><thead><tr><th>Account</th><th class="r">Net</th><th class="r">Trades</th><th class="r">Won</th><th class="r">Green / red days</th><th class="r">Worst day</th></tr></thead><tbody>${rows}</tbody></table></div>
      <p class="small muted">Paper, after charges. A 2-lot v2 trade is two rows (one part sold at T1). 20 market days is the bar before any change to the main account (your call).</p>` : ""}`;
}
function proLearning(d) {
  const base = d.base_weights || {}, use = d.weights || {}, L_ = d.learn || {}, ch = L_.challenger || {};
  const keys = Object.keys(base);
  const hist = L_.history || [];
  return `<p class="small muted">Weights learn from new days only: a check's weight moves only with 100+ graded signals, at most 25%, and the new weights are used only after they beat the current ones on 5 market days they never saw.</p>
    <p class="small">${Object.keys(ch).length ? `Being tested since <b>${esc(dayLabel(L_.since))}</b>${L_.check ? ` · ${L_.check.days} new day(s) so far · strong signals: current ${L_.check.champion.n} (${L_.check.champion.avg_r ?? "–"}R) vs new ${L_.check.challenger.n} (${L_.check.challenger.avg_r ?? "–"}R)` : ""}.` : "Nothing being tested right now (not enough graded signals yet)."}</p>
    <div class="table-wrap"><table class="tbl"><thead><tr><th>Check</th><th class="r">Start</th><th class="r">In use</th><th class="r">Being tested</th></tr></thead>
      <tbody>${keys.map((k) => `<tr><td>${esc(proW(k))}</td><td class="r">${base[k]}</td><td class="r ${use[k] !== base[k] ? "up" : ""}">${use[k] ?? "–"}</td><td class="r">${ch[k] != null ? ch[k] : "–"}</td></tr>`).join("")}</tbody></table></div>
    ${hist.length ? `<h3 class="pro-h3">Earlier tests</h3><ul class="small">${hist.map((x) => `<li>${esc(dayLabel(x.day))}: ${x.won ? `<b class="up">used</b>` : `<span class="down">dropped</span>`} after ${x.days} new days (new ${x.challenger.avg_r ?? "–"}R vs current ${x.champion.avg_r ?? "–"}R a strong signal)</li>`).join("")}</ul>` : ""}
    ${proGates(L_)}`;
}
/* 3.07: must-have / must-not checks learned from graded signals, judged on new days, only suggested */
function proGates(L_) {
  const gs = (g) => Object.entries(g || {}).map(([seg, x]) => `<b>${seg === "index" ? "Index" : "Stocks"}</b>: ${(x.need_with || []).length ? `must have ${x.need_with.map((k) => esc(proW(k))).join(", ")} with it` : ""}${(x.need_with || []).length && (x.not_with || []).length ? "; " : ""}${(x.not_with || []).length ? `skip when ${x.not_with.map((k) => esc(proW(k))).join(", ")} is already with it` : ""}`).join(" · ");
  const chk = (c) => Object.entries(c || {}).filter(([k]) => k !== "days").map(([seg, v]) => `${seg}: passing ${v.pass.n} (${v.pass.avg_r ?? "–"}R) vs all strong ${v.all.n} (${v.all.avg_r ?? "–"}R)`).join(" · ");
  const gc = L_.gates_challenger, sg = L_.gates_suggested, gh = L_.gates_history || [];
  return `<h3 class="pro-h3">Must-have / must-not checks <span class="pill">on trial</span></h3>
    <p class="small muted">Weights alone can't pick: nearly every Trend Rider signal scores strong. So Pro also learns which checks a signal must have, or must not have yet (from 50+ graded signals each side, 0.25R apart), judges them on the next 5 market days, and only suggests a winner here. Pro · Stocks strict tests one such pair already (strength with, flow not yet with).</p>
    ${sg ? `<p class="small"><b class="up">Suggested</b> (${esc(dayLabel(sg.day))}, better on new days): ${gs(sg.gates)}. Adopting it in an account is your call.</p>` : ""}
    ${gc ? `<p class="small">Being judged since <b>${esc(dayLabel(gc.since))}</b>: ${gs(gc.gates)}${L_.gates_check ? ` · ${L_.gates_check.days} new day(s): ${chk(L_.gates_check)}` : ""}</p>` : `<p class="small muted">Nothing being judged yet (needs 50+ graded signals on each side).</p>`}
    ${gh.length ? `<ul class="small">${gh.map((x) => `<li>${esc(dayLabel(x.day))}: ${gs(x.gates)}: ${Object.entries(x.won || {}).map(([s, w]) => `${s} ${w ? `<b class="up">better</b>` : `<span class="down">not better</span>`}`).join(", ")} after ${x.days} new days</li>`).join("")}</ul>` : ""}`;
}
const PRO_TABS = [["strong", "Strong"], ["watch", "Watch"], ["recorded", "Recorded"], ["trades", "Trades"], ["calendar", "Calendar"], ["checks", "Checks"], ["learning", "Learning"]];

/* 3.03 (Mandeep: "make the separate calendar tab inside pro so we can compare it with main one; add all the things as per
   the pro the main has"): Pro's own calendar, every day next to the main account on the same segment. */
/* 3.07: the Pro page's three accounts (Pro · Stocks strict = the challenger with must-have / must-not checks) */
const PRO_SEG = { index: { acct: "pro_index", sk: "index", name: "Index" }, stock: { acct: "pro_stocks", sk: "stock", name: "Stocks" },
  strict: { acct: "pro_stocks_strict", sk: "stock", name: "Stocks strict" },
  /* 3.08: Stockway Pro v2 (its own accounts; v1 above stays as the control) */
  v2index: { acct: "pro2_index", sk: "index", name: "v2 Index", v2: true }, v2stock: { acct: "pro2_stocks", sk: "stock", name: "v2 Stocks", v2: true },
  v2early: { acct: "pro2_early", sk: "all", name: "v2 Early", v2: true } };
const proSeg = () => PRO_SEG[PRO.seg] || PRO_SEG.index;
function proCalVals(d) {
  const acct = proSeg().acct, sk = proSeg().sk;
  const A = d.accounts || {}, pro = A[acct] || null, main = A.main || {};
  return { pro, mainSeg: sk === "all" ? (A.main ? main : null) : (main.seg || {})[sk] || null, mainAll: A.main ? main : null };
}
function proCalGrid(c) {
  const [y, m] = c.month.split("-").map(Number);
  const byDay = Object.fromEntries((c.days || []).map((d) => [d.day, d]));
  const vals = (c.days || []).map((d) => proCalVals(d));
  const max = Math.max(1, ...vals.map((v) => Math.abs(v.pro ? v.pro.net : 0)));
  const first = new Date(Date.UTC(y, m - 1, 1)), last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const cells = [];
  let lead = (first.getUTCDay() + 6) % 7; if (lead > 4) lead = 0;
  for (let i = 0; i < lead; i++) cells.push(`<div></div>`);
  for (let dd = 1; dd <= last; dd++) {
    const wd = new Date(Date.UTC(y, m - 1, dd)).getUTCDay();
    if (wd === 0 || wd === 6) continue;
    const key = `${c.month}-${String(dd).padStart(2, "0")}`, d = byDay[key];
    if (!d) { cells.push(`<div class="cal-day empty" aria-hidden="true"><span class="d"><span>${dd}</span></span></div>`); continue; }
    const v = proCalVals(d), net = v.pro ? v.pro.net : 0, a = Math.round(12 + 40 * Math.min(1, Math.abs(net) / max));
    const bg = v.pro && net ? `background: color-mix(in srgb, var(${net > 0 ? "--up" : "--down"}) ${a}%, var(--paper))` : "";
    const ms = v.mainSeg ? v.mainSeg.net : 0;
    cells.push(`<button class="cal-day ${PRO.calDay === key ? "sel" : ""}" data-pcal="${key}" style="${bg}" aria-label="${key}: Pro ${v.pro ? rupees(net) : "no trade"}, main ${rupees(ms)}">
      <span class="d"><span>${dd}</span><span class="tags">${d.expiry ? `<span class="cal-tag">Expiry</span>` : ""}</span></span>
      <span class="n">${v.pro ? kRs(net) : "–"}</span>
      <span class="x">Main ${v.mainSeg ? kRs(ms) : "–"}${v.pro ? ` · ${v.pro.n} closed` : ""}${v.pro && v.pro.void ? ` · <span title="filled at a frozen quote: kept, not counted">${v.pro.void} void</span>` : ""}</span><span class="pcal-m">M ${v.mainSeg ? kRs(ms) : "–"}</span></button>`);
  }
  return `<div class="cal-grid">${["Mon", "Tue", "Wed", "Thu", "Fri"].map((w) => `<div class="cal-head">${w}</div>`).join("")}${cells.join("")}</div>`;
}
function proCalSum(c) {
  const days = c.days || [];
  const add = (f) => days.reduce((s, d) => { const x = f(proCalVals(d)); if (x) { s.net += x.net || 0; s.n += x.n || 0; s.won += x.won || 0; s.d += 1; s.g += (x.net || 0) > 0; s.r += (x.net || 0) < 0; } return s; }, { net: 0, n: 0, won: 0, d: 0, g: 0, r: 0 });
  const pro = add((v) => v.pro), ms = add((v) => v.mainSeg), ma = add((v) => v.mainAll);
  const cell = (l, x) => `<tr><td>${l}</td><td class="r nw ${x.net >= 0 ? "up" : "down"}"><b>${rupees(x.net)}</b></td><td class="r">${x.n}</td><td class="r">${x.n ? Math.round(100 * x.won / x.n) + "%" : "–"}</td><td class="r">${x.g} / ${x.r}</td></tr>`;
  const segName = proSeg().sk;
  return `<div class="table-wrap"><table class="tbl"><thead><tr><th>This month</th><th class="r">Net</th><th class="r">Trades</th><th class="r">Won</th><th class="r">Green / red days</th></tr></thead>
    <tbody>${cell(`<b>Pro · ${proSeg().name}</b>`, pro)}${cell(`Main account, ${segName} trades`, ms)}${cell("Main account, all trades", ma)}</tbody></table></div>
    <p class="small" style="margin:6px 0 10px">Pro vs main on ${segName} trades this month: <b class="${pro.net - ms.net >= 0 ? "up" : "down"}">${pro.net - ms.net >= 0 ? "+" : ""}${rupees(pro.net - ms.net)}</b> <span class="muted">(paper, after charges; a few days prove nothing, 20 market days is the bar)</span></p>`;
}
async function proCalDay(day) {
  const el = $("#pro-cal-detail"); if (!el) return;
  PRO.calDay = day;
  document.querySelectorAll("[data-pcal]").forEach((b) => b.classList.toggle("sel", b.dataset.pcal === day));
  el.innerHTML = `<p class="muted">Loading ${esc(day)}…</p>`;
  const acct = proSeg().acct;
  let b, sg;
  try { [b, sg] = await Promise.all([api(`/api/live/day/${day}?acct=${acct}`), api(`/api/live/pro?seg=${PRO.seg}&day=${day}`).catch(() => null)]); }
  catch (e) { el.innerHTML = `<p class="down">${esc(e.message)}</p>`; return; }
  const cd = ((PRO.calData || {}).days || []).find((x) => x.day === day);
  const v = cd ? proCalVals(cd) : {};
  const notes = {}, revs = (b.reviews || []).slice().reverse();
  const revHtml = revs.length ? calReview(revs[0], notes) : `<p class="small muted">No AI review for this day yet (written at 13:30 and after the close on market days, or now with the button). It covers every account, Pro's checks included.</p>`;
  const nf = (x) => Number(x).toLocaleString("en-IN", { maximumFractionDigits: 1 });
  const mk = (b.market || []).map((m) => `<tr><td><b>${esc(m.sym)}</b></td><td class="r">${nf(m.open)}</td><td class="r">${nf(m.last)} <small class="muted">${esc(m.last_at)}</small></td>
      <td class="r ${m.chg_from_open >= 0 ? "up" : "down"}">${m.chg_from_open > 0 ? "+" : ""}${m.chg_from_open}%</td><td>${calSpark(m.path)}</td></tr>`).join("");
  const rows = (b.trades || []).map((t) => {
    const pc = t.pct == null ? "" : ` <small class="${t.pct >= 0 ? "up" : "down"}">${t.pct > 0 ? "+" : ""}${t.pct}%</small>`;
    const chips = (t.chips || []).filter((c) => c.code !== "target" && c.code !== "stop").map((c) => `<span class="chip ${c.tone}">${esc(c.text)}</span>`).join("");
    const note = notes[t.id] ? `<div class="small" style="margin-top:3px"><b>AI:</b> ${esc(notes[t.id])}</div>` : "";
    return `<tr><td class="small nw">${esc(t.entry_at)}–${esc(t.exit_at)}</td><td><b>${esc(t.label || t.sym)}</b><div class="small muted">${t.seg === "index" ? "Index" : "Stock"} ${esc(t.side || "")}${t.same_day ? ` <span class="cal-tag">expiry today</span>` : ""}</div></td>
      <td class="r small">${t.entry} → ${t.exit != null ? t.exit : "open"}${pc}${t.peak_pct != null ? `<div class="muted">best ${t.peak_pct > 0 ? "+" : ""}${t.peak_pct}%</div>` : ""}</td>
      <td class="r nw ${t.net > 0 ? "up" : t.net < 0 ? "down" : ""}"><b>${t.status === "closed" ? rupees(t.net) : t.status === "void" ? `<span title="filled at a frozen quote: kept, not counted">void</span>` : "open"}</b></td>
      <td class="small"><div>${esc(t.why)}</div><div>${chips}</div>${note}</td></tr>`;
  }).join("");
  const s = (sg || {}).signals || {};
  const go = (tab, l, n) => `<a class="chip" href="#/pro?seg=${PRO.seg}&tab=${tab}&day=${day}">${l} ${n}</a>`;
  const cmp = (l, x) => `<span class="chip ${x && x.net > 0 ? "good" : x && x.net < 0 ? "bad" : ""}">${l} ${x ? rupees(x.net) : "–"}${x && x.n != null ? ` · ${x.n} closed` : ""}</span>`;
  const dt_ = new Date(day + "T00:00:00").toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  el.innerHTML = `<div class="panel" style="margin-top:14px">
    <h2 style="margin:0 0 6px">${esc(dt_)}</h2>
    <div style="margin-bottom:8px">${cmp(`Pro · ${proSeg().name}`, v.pro)} ${cmp(`Main (${proSeg().sk} trades)`, v.mainSeg)} ${cmp("Main (all)", v.mainAll)}
      <a class="small" href="#/calendar?d=${day}">Main's full day →</a></div>
    <div class="small" style="margin-bottom:6px"><span class="muted">Pro signals that day:</span> ${go("strong", "Strong", (s.strong || []).length)} ${go("watch", "Watch", (s.medium || []).length)} ${go("recorded", "Recorded", (s.low || []).length)}</div>
    ${mk ? `<h3 style="margin:10px 0 4px">The market</h3><div class="table-wrap"><table class="mini"><thead><tr><th>Index</th><th class="r">Open</th><th class="r">Last</th><th class="r">Day</th><th>Path</th></tr></thead><tbody>${mk}</tbody></table></div>` : ""}
    <h3 style="margin:14px 0 4px">Every Pro trade and why</h3>
    ${rows ? `<div class="table-wrap"><table class="mini"><thead><tr><th>Time</th><th>Trade</th><th class="r">Entry → exit</th><th class="r">Net</th><th>Why it made or lost money</th></tr></thead><tbody>${rows}</tbody></table></div>` : `<p class="small muted">No Pro trade this day.</p>`}
    ${(b.lessons || []).length ? `<h3 style="margin:14px 0 4px">What cost money (rule checks)</h3><ul class="small" style="margin:0 0 0 18px">${b.lessons.map((x) => `<li>${esc(x.text)}</li>`).join("")}</ul>` : ""}
    ${(b.missed || []).length ? `<h3 style="margin:14px 0 4px">What Pro missed</h3><ul class="small" style="margin:0 0 0 18px">${b.missed.map((m) => `<li>${esc(m.text)}</li>`).join("")}</ul>` : ""}
    <h3 style="margin:14px 0 4px">AI review</h3>${revHtml}
    <p style="margin:8px 0 0"><button class="btn" id="pro-cal-ai" ${b.reviewing ? "disabled" : ""}>${b.reviewing ? "Writing the review…" : "Write the AI review now"}</button></p></div>`;
  const btn = $("#pro-cal-ai");
  if (btn) btn.onclick = async () => {
    btn.disabled = true; btn.textContent = "Writing the review…";
    try { await api(`/api/live/day/${day}/review`, { method: "POST" }); } catch (e) { toast(e.message); }
    const poll = async () => { if (state.page !== "pro" || PRO.tab !== "calendar" || PRO.calDay !== day) return; let x; try { x = await api(`/api/live/day/${day}?acct=${acct}`); } catch (_) { return; }
      if (x.reviewing) setTimeout(poll, 5000); else proCalDay(day); };
    setTimeout(poll, 5000);
  };
}
async function proCalLoad(month) {
  const el = $("#pro-cal-grid"); if (!el) return;
  let c; try { c = await api(`/api/live/calendar?month=${month}`); } catch (e) { el.innerHTML = `<p class="down">${esc(e.message)}</p>`; return; }
  PRO.calData = c; PRO.calMonth = c.month;
  $("#pro-cal-month").textContent = new Date(c.month + "-01T00:00:00").toLocaleDateString("en-IN", { month: "long", year: "numeric" });
  $("#pro-cal-sum").innerHTML = proCalSum(c);
  el.innerHTML = proCalGrid(c);
  el.querySelectorAll("[data-pcal]").forEach((b) => b.onclick = () => proCalDay(b.dataset.pcal));
  const withPro = (c.days || []).filter((d) => proCalVals(d).pro);
  const pick = (c.days || []).some((d) => d.day === PRO.calDay) ? PRO.calDay : withPro.length ? withPro[withPro.length - 1].day : (c.days || []).length ? c.days[c.days.length - 1].day : null;
  if (pick) proCalDay(pick); else $("#pro-cal-detail").innerHTML = "";
}
function proCalendar() {
  return `<p class="small muted">Every market day: the Pro account (big number, green / red) next to the main account on the same segment (small). Click a day for its Pro trades and why, what Pro missed, the market and the AI review.</p>
    <div class="cal-bar"><button class="btn" id="pro-cal-prev" aria-label="Previous month">‹</button><b id="pro-cal-month" style="min-width:130px;text-align:center"></b><button class="btn" id="pro-cal-next" aria-label="Next month">›</button></div>
    <div id="pro-cal-sum"></div><div id="pro-cal-grid"><p class="muted">Loading…</p></div><div id="pro-cal-detail"></div>`;
}
function proCalInit() {
  PRO.calSeg = PRO.seg;
  const shift = (n) => { const [y, m] = (PRO.calMonth || new Date().toISOString().slice(0, 7)).split("-").map(Number); const d = new Date(Date.UTC(y, m - 1 + n, 1)); proCalLoad(d.toISOString().slice(0, 7)); };
  $("#pro-cal-prev").onclick = () => shift(-1);
  $("#pro-cal-next").onclick = () => shift(1);
  proCalLoad(PRO.calMonth || (PRO.day || (PRO.data && PRO.data.day) || new Date().toISOString()).slice(0, 7));
}
function proBody(d) {
  const s = d.signals || {}, r = d.rules || {}, ex = r.exit || {};
  const list = (xs, strong, none) => `<ul class="pro-list">${(xs || []).map((x) => proSig(x, strong)).join("") || `<li class="muted small">${none}</li>`}</ul>`;
  const t = PRO.tab;
  if (t === "watch") return `<p class="small muted">Score 75–85: worth watching, not bought. A watch signal that keeps getting stronger shows up in Strong.</p>${list(s.medium, false, `Nothing to watch on ${esc(dayLabel(d.day))}.`)}`;
  if (t === "recorded") return `<p class="small muted">Every other Trend Rider signal Pro scored below 75 on ${esc(dayLabel(d.day))}: recorded and graded, so the Checks tab can tell which checks really work.</p>${list(s.low, false, "Nothing recorded on this day.")}`;
  if (t === "trades" && proSeg().v2) return `${proTrades(d.trades)}${proV2(d)}`;
  if (t === "trades") return `${proTrades(d.trades)}<p class="small muted">Rules: strong only · 1 lot · no day locks (no trades-a-day count, no day loss stop${Number(r.cooloff_min || 0) ? `, but a ${esc(String(r.cooloff_min))} min cool-off after an exit on the same symbol and side` : ", no cool-off"}; the money set in the app is the only limit) · after ${esc(r.expiry_cutoff || "")} on a same-day expiry: bought unless the time-decay check votes against · Trend Rider exit + profit lock (at +${esc(String(ex.lock_premium_pct || "–"))}% keep +${esc(String(ex.lock_keep_pct || "–"))}%).</p>`;
  if (t === "calendar") return proCalendar();
  if (t === "checks") return proFactors(d.factors, d.votes);
  if (t === "learning") return proLearning(d);
  if (PRO.seg === "v2early") return `<p class="small muted">09:20–09:30 only: a close beyond the first 5-minute candle that also went through a key level, with the first candle strong, gap and candle the same way, a tradable option, no chase and a score of 85+. Pro v2 · Early buys these, 1 lot.</p>${list(s.strong, true, `No strong early breakout on ${esc(dayLabel(d.day))}.`)}`;
  if (proSeg().v2) return `<p class="small muted">Strong (85+, 3+ groups)${PRO.seg === "v2stock" ? ", strength with, flow not already with, a main-account PASS on the same stock and side in the last 15 minutes and not beyond VWAP ± 2σ" : ""}: Pro v2 may buy it (Trades tab). A strong one these checks skip is on the Watch tab with the reason.</p>${list(s.strong, true, `No strong signal on ${esc(dayLabel(d.day))}.`)}`;
  return `<p class="small muted">Score 85+ with 3+ different groups of checks agreeing: the Pro paper account may buy it (Trades tab).</p>${list(s.strong, true, `No strong signal on ${esc(dayLabel(d.day))}.`)}`;
}
function proDraw() {
  const d = PRO.data;
  if (!d) return;
  const s = d.signals || {};
  const n = { strong: (s.strong || []).length, watch: (s.medium || []).length, recorded: (s.low || []).length,
    trades: (d.trades || {}).open ? `${(d.trades.open || []).length} open` : "", calendar: "", checks: (d.factors || {}).n || "", learning: "" };
  $("#pro-tabs").innerHTML = PRO_TABS.map(([k, l]) => `<button data-tab="${k}" aria-pressed="${PRO.tab === k}">${l}${n[k] !== "" && n[k] != null ? ` <small class="muted">${n[k]}</small>` : ""}</button>`).join("");
  $("#pro-tabs").querySelectorAll("[data-tab]").forEach((b) => b.onclick = () => { PRO.tab = b.dataset.tab; LS.set("proTab", PRO.tab); PRO.calSeg = null; proDraw(); });
  const days = d.days && d.days.length ? d.days : [d.day];
  $("#pro-day").innerHTML = days.map((x) => `<option value="${esc(x)}" ${x === d.day ? "selected" : ""}>${esc(x)}</option>`).join("");
  if (PRO.tab === "calendar" && $("#pro-cal-grid") && PRO.calSeg === PRO.seg) return;      // the 15 s refresh keeps the open day
  $("#pro-body").innerHTML = proBody(d);
  if (PRO.tab === "calendar") proCalInit();
  qApply(); qStream("pro");
}
async function pagePro() {
  stopPageTimer();
  const q = new URLSearchParams(location.hash.split("?")[1] || "");
  if (q.get("seg")) PRO.seg = PRO_SEG[q.get("seg")] ? q.get("seg") : "index";
  PRO.tab = q.get("tab") || PRO.tab || LS.get("proTab", "strong");
  if (!PRO_TABS.some(([k]) => k === PRO.tab)) PRO.tab = "strong";
  PRO.day = q.get("day") || "";
  PRO.data = null; PRO.calSeg = null;
  main.innerHTML = `<h1 class="page-title">Pro <span class="pill">on trial</span></h1>
    <p class="muted" style="margin-top:0">Option buying only. Every check votes together on each Trend Rider signal; <b>strong</b> (85+ and 3+ different groups agreeing) is bought by the Pro paper account, <b>watch</b> (75–85) and the rest are kept here. <b>v2</b> buys only confirmed entries and exits from the chart (support / resistance), 2 lots when the money covers them; v1 runs next to it as the control. Paper only: the main account, Focus and Telegram don't change.</p>
    <div class="pro-bar"><div class="seg" role="group" aria-label="Segment">${Object.entries(PRO_SEG).map(([k, v]) => `<button data-seg="${k}" aria-pressed="${PRO.seg === k}"${k === "strict" ? ` title="Challenger: strong stock signals only with relative strength with us and order flow not already with us"` : v.v2 ? ` title="Stockway Pro v2 (3.08): confirmed entries, exits from the chart"` : ""}>${v.name}</button>`).join("")}</div>
      <label class="small">Day <select id="pro-day"></select></label></div>
    <div class="seg pro-tabs" id="pro-tabs" role="group" aria-label="Pro tabs"></div>
    <div id="pro-body"><p class="muted">Loading…</p></div>`;
  main.querySelectorAll("[data-seg]").forEach((b) => b.onclick = () => { location.hash = `#/pro?seg=${b.dataset.seg}&tab=${PRO.tab}`; });
  $("#pro-day").onchange = (e) => { location.hash = `#/pro?seg=${PRO.seg}&tab=${PRO.tab}&day=${e.target.value}`; };
  const seg = PRO.seg, day = PRO.day;
  const tick = async (first) => {
    if (state.page !== "pro" || PRO.seg !== seg) return;
    try {
      const d = await api(`/api/live/pro?seg=${seg}${day ? `&day=${encodeURIComponent(day)}` : ""}`);
      if (state.page !== "pro" || PRO.seg !== seg) return;
      PRO.data = d; proDraw();
    } catch (e) { if (first) $("#pro-body").innerHTML = `<p class="muted">${esc(e.message)}. Trying again…</p>`; }
    if (state.page === "pro" && PRO.seg === seg) L.pageTimer = setTimeout(() => tick(false), 15000);
  };
  tick(true);
}
Object.assign(PAGES, { pro: pagePro });

/* ---------------- 2.30: amounts the way people write them ("40k", "1.5 lakh", "2,00,000") */
function parseAmount(text) {
  const t = String(text ?? "").trim().toLowerCase().replace(/₹/g, "").replace(/^(rs\.?|inr)\s*/, "").replace(/[,_\s]/g, "");
  const m = t.match(/^(\d+(?:\.\d+)?)([a-z]*)$/);
  if (!m) return { error: `Couldn't read "${text}". Try 200000, 2 lakh, 1.5L or 1 cr.` };
  const U = { "": 1, k: 1e3, thousand: 1e3, l: 1e5, lac: 1e5, lacs: 1e5, lakh: 1e5, lakhs: 1e5, cr: 1e7, crore: 1e7, crores: 1e7, m: 1e6, mn: 1e6, million: 1e6 };
  if (!(m[2] in U)) return { error: `Unknown unit "${m[2]}". Use k, lakh (L) or crore (cr).` };
  const v = Number(m[1]) * U[m[2]];
  if (v < 10000) return { error: "Capital must be at least ₹10,000." };
  if (v > 1e8) return { error: "That looks too big: check the zeros (most ₹10 crore)." };
  return { value: Math.round(v) };
}

/* the capital box: type any amount, see what it means, save it for the whole app */
function capitalBox(cur) {
  return `<div class="panel tight capbox"><h3>Capital <span class="muted small">one amount for paper trading, the risk check, the Lab and the Strategy board</span></h3>
    <div class="btn-row" style="margin:0;align-items:center"><input type="text" id="cap-in" value="${esc(fk(Math.round(cur || 0)))}" aria-label="Capital" placeholder="2 lakh, 1.5L, 5,00,000, 1 cr" style="max-width:200px">
      <button class="btn primary" id="cap-save">Save</button><span id="cap-prev" class="small"></span></div>
    <p class="small muted" style="margin:6px 0 0">Saving also applies the account rules for that amount (lots, trades a day, daily loss, profit lock) from rules/capital.json. Paper trades never use more than the account's free money. You can change any rule in Data &amp; settings.</p></div>`;
}

function bindCapitalBox(after) {
  const inp = $("#cap-in"), prev = $("#cap-prev"); if (!inp) return;
  let t = null;
  const show = () => { const r = parseAmount(inp.value); if (r.error) { prev.innerHTML = `<span class="down">${esc(r.error)}</span>`; return; }
    clearTimeout(t); t = setTimeout(async () => { try { const x = await api(`/api/live/capital?amount=${encodeURIComponent(inp.value)}`);
      const s = x.settings || {}; prev.innerHTML = `= <b>${rupees(x.capital)}</b> · ${esc(x.tier.name)}: ${s.max_lots} lot${s.max_lots > 1 ? "s" : ""}, ${s.max_trades_day} trades a day, risk ${s.risk_pct}% (${rupees(x.capital * s.risk_pct / 100)}) a trade, stop at −${s.max_daily_loss_pct}% a day${s.profit_lock ? `, lock +${rupees(s.profit_lock)}` : ""}`; }
      catch (e) { prev.innerHTML = `<span class="down">${esc(e.message)}</span>`; } }, 250); };
  inp.oninput = show; show();
  $("#cap-save").onclick = async () => { const r = parseAmount(inp.value); if (r.error) { toast(r.error); return; }
    try { const x = await post("/api/live/capital", { amount: inp.value }); toast(`Capital ${rupees(x.capital)} saved (${x.tier.name})`); if (after) after(); } catch (e) { toast(e.message); } };
}

/* prop-firm challenge + your trading patterns (live/coach.py) */
function coachBox(c) {
  if (!c) return "";
  const ch = c.challenge || {}, r = ch.rules || {}, pt = c.patterns || {};
  const st = { "in progress": ["p-amber", "In progress"], passed: ["p-up", "Passed"], failed: ["p-down", "Failed"], "not started": ["", "Not started"] }[ch.state] || ["", ch.state];
  const chal = `<div class="panel tight"><div class="toolbar" style="margin:0 0 6px"><h3 style="margin:0">Prop-firm challenge <span class="pill ${st[0]}">${esc(st[1])}</span></h3><button class="btn" id="ch-new">Start a new one today</button></div>
    <p class="small" style="margin:0">Make <b>+${r.profit_target_pct}%</b> without losing more than ${r.daily_loss_pct}% in a day or ${r.max_drawdown_pct}% from the best point, over at least ${r.min_days} trading days (max ${r.max_days}). Pass it on paper before thinking about real money.</p>
    ${ch.days != null ? `<div class="kpis ch-kpis" style="margin-top:8px"><div class="kpi"><b class="${ch.net >= 0 ? "up" : "down"}">${rupees(ch.net)}</b><span>Net since ${esc(ch.start)} (target ${rupees(ch.target)})</span></div>
      <div class="kpi"><b>${ch.days}</b><span>Trading days${ch.days_left ? ` (${ch.days_left} more needed)` : ""}</span></div>
      <div class="kpi"><b class="down">${rupees(ch.worst_day)}</b><span>Worst day</span></div><div class="kpi"><b class="down">${rupees(ch.max_drawdown)}</b><span>Biggest drop</span></div></div>
      <div class="meter"><i class="${ch.progress_pct >= 100 ? "on" : ""}" style="width:${Math.min(100, ch.progress_pct || 0)}%"></i></div>` : ""}
    ${ch.why ? `<p class="small down" style="margin:6px 0 0">${esc(ch.why)}</p>` : ""}</div>`;
  const pat = (pt.lines || []).length ? `<div class="panel tight"><h3>Your patterns <span class="muted small">from ${pt.n} paper trades</span></h3><ul class="small">${pt.lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>
    <p class="small muted" style="margin:0">After two losses in a row the risk check now reminds you (a warning, never a block).</p></div>` : "";
  return `<div class="split" style="margin-top:14px"><div>${chal}</div><div>${pat}</div></div>`;
}

/* ---------------- page: Strategy board (2.30) */
const REGIMES = [["auto", "Today's day type"], ["all", "All days"], ["trend_up", "Trend up"], ["trend_down", "Trend down"], ["range", "Range"], ["quiet", "Quiet range"], ["volatile", "Volatile"]];
/* 2.65: the evening AI analyst (live/analyst.py): what worked, what failed, what looks broken, ideas on trial */
async function drawAnalyst() {
  const el = $("#bd-analyst"); if (!el) return;
  let a; try { a = await api("/api/analyst"); } catch (_) { return; }
  if (state.page !== "board") return;
  const r = a.report;
  const li = (xs, ic) => (xs || []).map((x) => `<li>${ic} ${esc(x)}</li>`).join("");
  el.innerHTML = `<div class="toolbar" style="margin:0"><h3 style="margin:0">Evening AI analyst <span class="muted small">${a.day ? esc(dayLabel(a.day)) : ""} · reads the whole day after the close (deep model)</span></h3>
      <button class="btn" id="an-run" title="Read today now (uses one deep AI call)">Run now</button></div>
    ${r ? `<ul class="small mv-list">${li(r.worked, "✅")}${li(r.failed, "❌")}${li(r.bugs, "🐞")}</ul>
      ${(r.ideas || []).length ? `<p class="small"><b>Ideas on trial in the multiverse:</b> ${r.ideas.map((x) => `${esc(x.name)} <span class="muted">(${esc(x.fact)} ${esc(x.op)} ${x.v}: ${esc(x.why)})</span>`).join(" · ")}</p>` : ""}
      ${r.tomorrow ? `<p class="small">➡️ <b>Tomorrow:</b> ${esc(r.tomorrow)}</p>` : ""}` : `<p class="small muted">${esc(a.note || "No report yet.")}</p>`}`;
  const b = $("#an-run"); if (b) b.onclick = async () => { b.disabled = true; try { await post("/api/analyst/run", {}); toast("The analyst is reading the day: this panel updates in a minute or two"); setTimeout(drawAnalyst, 60000); } catch (e) { toast(e.message); b.disabled = false; } };
}

/* 2.66: the day-type forecaster (lab/daytype.py): trend / range / quiet day from the 09:45 facts, judged walk-forward */
const DT_NAME = { NIFTY: "Nifty", BANKNIFTY: "Bank Nifty" };
/* 3.10: the read again at 10:15 ... 12:15 (the 09:45 facts cannot spot a trend day; the morning's own path can) */
function dayTypeReads(dt) {
  const reads = (dt && dt.reads) || [];
  if (!reads.length) return "";
  const last = {};
  reads.forEach((r) => { if (!last[r.sym] || r.at > last[r.sym].at) last[r.sym] = r; });
  const one = (r) => { const p = r.probs || {}, side = r.dir_hint > 0 ? "up" : r.dir_hint < 0 ? "down" : "";
    const call = r.trend_call
      ? `<b class="${side}">trend day likely${side ? `, ${side}` : ""}</b> <span class="muted">(p ${Math.round(p.trend || 0)}%; calls like this were right ${r.right_when_called}% of the time on days the model never saw, and the move so far pointed the day's way ${r.dir_right}%)</span>`
      : `no trend-day call <span class="muted">(p ${Math.round(p.trend || 0)}%${r.threshold ? `; a call needs ${Math.round(r.threshold * 100)}%` : "; no honest call at this time"})</span>`;
    return `<b>${esc(DT_NAME[r.sym] || r.sym)}</b> at ${esc(r.hhmm || "")}: ${call}${r.label ? ` → was <b class="${r.label === "trend" ? "up" : ""}">${esc(r.label)}</b>` : ""}`; };
  return `<p class="small" style="margin:6px 0 0">🧭 <b>Day type as the morning unfolds</b> <span class="muted">information only · the latest read</span><br>${Object.values(last).map(one).join("<br>")}</p>`;
}
function dayTypeLine(dt) {
  const rows = (dt && dt.rows) || [];
  if (!rows.length) return dayTypeReads(dt);
  const pc = (v) => v == null ? "–" : `${Math.round(v)}%`;
  const one = (r) => { const p = r.probs || {}, u = r.usual || {};
    const up = (p.trend || 0) >= (u.trend || 0) + 10, qu = (p.quiet || 0) >= (u.quiet || 0) + 10;
    const lean = up && r.dir_hint ? ` <span class="${r.dir_hint > 0 ? "up" : "down"}" title="On past trend days the move by 09:45 pointed the day's way about 8 times in 10">${r.dir_hint > 0 ? "↑ so far" : "↓ so far"}</span>` : "";
    return `<b>${esc(DT_NAME[r.sym] || r.sym)}</b>: <span class="${up ? "up" : ""}">trend ${pc(p.trend)}</span> <span class="muted">(usual ${pc(u.trend)})</span>${lean} · range ${pc(p.range)} · <span class="${qu ? "amber" : ""}">quiet ${pc(p.quiet)}</span> <span class="muted">(usual ${pc(u.quiet)})</span>${r.label ? ` → was <b class="${r.right ? "up" : "down"}">${esc(r.label)}</b>` : ""}${r.late ? ` <span class="muted">(app started late)</span>` : ""}`; };
  return `<p class="small" style="margin:6px 0 0">🔮 <b>Day type from the 09:45 facts</b> <span class="muted">${rows.some((r) => r.trusted) ? "trusted" : "on trial, information only"}${dt.live_graded ? ` · live ${dt.live_graded} day${dt.live_graded === 1 ? "" : "s"}, ${dt.live_right}% right` : ""}</span><br>${rows.map(one).join("<br>")}</p>${dayTypeReads(dt)}`;
}
/* 3.10: each later checkpoint on unseen days: when it calls a trend day, how often it was right and how many it caught */
function ckTable(ck) {
  const rows = Object.values(ck || {}).filter((x) => x && x.walk).sort((a, b) => a.at - b.at);
  if (!rows.length) return "";
  return `<table class="tbl small" style="margin-top:6px"><thead><tr><th>Read at</th><th class="r">Unseen days</th><th class="r">Skill</th><th class="r">Trend call from</th><th class="r">Right when called</th><th class="r">Trend days caught</th><th class="r">Direction so far right</th></tr></thead><tbody>${rows.map((x) => { const c = x.call || {};
    return `<tr><td>${esc(x.hhmm)}</td><td class="r">${x.walk.tested_days}</td><td class="r">${x.walk.logloss_skill > 0 ? "+" : ""}${x.walk.logloss_skill}%</td>
      <td class="r">${c.threshold != null ? `p ≥ ${Math.round(c.threshold * 100)}%` : "<span class=\"muted\">no honest call</span>"}</td>
      <td class="r">${c.right != null ? `<b>${c.right}%</b>` : "–"}</td><td class="r">${c.caught != null ? `${c.caught}%` : "–"}</td><td class="r">${x.dir_right != null ? `${x.dir_right}%` : "–"}</td></tr>`; }).join("")}</tbody></table>`;
}
async function drawDayType() {
  const el = $("#bd-daytype"); if (!el) return;
  let d; try { d = await api("/api/daytype"); } catch (e) { el.innerHTML = `<span class="muted small">${esc(e.message)}</span>`; return; }
  if (state.page !== "board") return;
  const sg = (v) => v == null ? "–" : `<b class="${v > 0 ? "up" : "down"}">${v > 0 ? "+" : ""}${v}%</b>`;
  const labs = Object.entries(d.labs || {}).map(([k, r]) => { const w = r.walk;
    if (!w) return `<li><b>Lab</b>: <span class="muted">${esc(r.note || "not trained yet")}</span></li>`;
    const ch = (r.runs || []).filter((x) => x.tested_days).map((x) => `${esc(x.model)} ${sg(x.logloss_skill)}`).join(" · ");
    return `<li><b>Lab</b> <span class="muted">(${(r.syms || []).map((s) => DT_NAME[s] || s).join(", ")}, ${r.days} index days, ${esc(dayLabel(r.first))} to ${esc(dayLabel(r.last))})</span>${oldStudy(r.first) ? ` <span class="pill p-amber" title="${esc(oldStudy(r.first, r.last))}">older study</span>` : ""}: ${w.tested_days} unseen days, ${sg(w.logloss_skill)} better than the usual shares.
      The 20% most trend-like mornings trended <b>${w.trend_top20}%</b> (all days ${w.trend_all}%, least trend-like 20%: ${w.trend_bottom20}%); the 20% most quiet-looking were quiet <b>${w.quiet_top20}%</b> (all days ${w.quiet_all}%).
      <span class="muted">Models tried: ${ch}. ${r.trusted ? "Clears the walk-forward trust rule; trusted only after 20+ live days agree too." : "Below the walk-forward trust rule: on trial."}</span>${ckTable(r.checkpoints)}</li>`; }).join("");
  const lv = d.live || {};
  const rec = (lv.recent || []).slice(0, 6).map((r) => `${esc(dayLabel(r.day))} ${esc(DT_NAME[r.sym] || r.sym)}: said ${esc(r.call)}, was <b class="${r.right ? "up" : "down"}">${esc(r.label)}</b>`).join(" · ");
  const lck = Object.values(lv.checkpoints || {}).sort((a, b) => String(a.hhmm).localeCompare(String(b.hhmm)))
    .map((k) => `${esc(k.hhmm)}: ${k.graded} graded, ${k.trend_calls} trend call${k.trend_calls === 1 ? "" : "s"}${k.trend_calls ? ` (${k.right_calls} right)` : ""}, ${k.trend_days} real trend day${k.trend_days === 1 ? "" : "s"}`).join(" · ");
  el.innerHTML = `<div class="toolbar" style="margin:0"><h3 style="margin:0">Day-type forecaster <span class="muted small">trend / range / quiet day, from the 09:45 facts and again at 10:15-12:15 · on trial</span></h3>
      <button class="btn" id="dt-run" title="Learn again from the Lab's bar tables (a few seconds)">Run now</button></div>
    <p class="small muted" style="margin:4px 0">Trend day = moved cleanly and wider than a usual day; quiet = under 60% of a usual day's range; range = the rest. Each month is forecast only by a model trained on the months before it.</p>
    <ul class="small mv-list">${labs}</ul>
    <p class="small"><b>Live:</b> ${lv.graded ? `${lv.graded} graded day${lv.graded === 1 ? "" : "s"}, ${lv.right_pct}% right${lv.skill != null ? `, ${sg(lv.skill)} vs the usual shares` : ""}. ${rec}` : "the first forecast comes at 09:45 on the next market day, graded at the close."}</p>
    ${lck ? `<p class="small"><b>Live, later reads:</b> ${lck}</p>` : `<p class="small muted">Later reads (10:15-12:15) start on the next market day after the nightly Lab has learnt them.</p>`}`;
  const b = $("#dt-run"); if (b) b.onclick = async () => { b.disabled = true; try { await post("/api/daytype/run", {}); toast("Learning: this panel updates in a few seconds"); setTimeout(drawDayType, 15000); } catch (e) { toast(e.message); b.disabled = false; } };
}

/* 3.16: the Day Router (live/router.py): one play per index per day from the day-type and direction reads, on paper;
   the Router Lab (lab/router_lab.py) replays its rules on every Lab day no read had seen; the 3% line is the target */
const RT_VAR = { router: "Day Router (as it trades)", router_full_size: "Same plays, buys at 30% of capital", sells_only: "Sells only (expiry day)",
  buys_only: "Buys only", router_quiet: "+ quiet-day sell", router_strict_conf: "Buys only on very confident reads" };
const RT_PLAY = { expiry_sell: "Expiry-day sell", quiet_sell: "Quiet-day sell", dir_buy: "Direction buy", weak_buy: "Small buy (weak read)" };
async function drawRouter() {
  const el = $("#bd-router"); if (!el) return;
  let d; try { d = await api("/api/router"); } catch (e) { el.innerHTML = `<span class="muted small">${esc(e.message)}</span>`; return; }
  if (state.page !== "board") return;
  const tgt = (d.rules || {}).target_pct || 3;
  const pc = (v, n = 2) => v == null ? "–" : `<span class="${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : ""}${Number(v).toFixed(n)}%</span>`;
  const rs = (v) => v == null ? "–" : `<span class="${v >= 0 ? "up" : "down"}">${rupees(v)}</span>`;
  const today = Object.entries(d.today || {}).map(([s, r]) => `<b>${esc(DT_NAME[s] || s)}</b>: ${r.p_trend != null ? `trend ${Math.round(r.p_trend)}% · quiet ${Math.round(r.p_quiet || 0)}%` : `<span class="muted">no day-type read yet</span>`}
      · ${r.p_up != null ? `direction <b class="${r.p_up >= 50 ? "up" : "down"}">${r.p_up >= 50 ? "up" : "down"} ${Math.round(Math.max(r.p_up, 100 - r.p_up))}%</b> <span class="muted">(${esc(r.ds_at || "")}, ${r.ds_trusted ? "trusted" : "on trial"})</span>` : `<span class="muted">no direction read yet</span>`}`).join("<br>");
  const acc = (d.accounts || []).map((a) => { const m = a.meter;
    const w = m ? Math.max(0, Math.min(100, 100 * (m.pct || 0) / tgt)) : 0;
    return `<li><b>${esc(a.name)}</b> ${m ? `today ${rs(m.now)} (${pc(m.pct)}) of the ${tgt}% line (${rupees(m.target_rs)})
      <span class="rt-bar" role="img" aria-label="${Math.round(w)}% of the target"><span style="width:${w}%"></span></span>` : `<span class="muted">starts trading on paper after a restart</span>`}</li>`; }).join("");
  const lab = (k, r) => { if (!r || !r.variants) return "";
    const rows = Object.entries(r.variants).filter(([, v]) => v && v.days).map(([n, v]) => `<tr><td>${esc(RT_VAR[n] || n)}</td><td class="r">${rs(v.avg_day)}</td><td class="r">${pc(v.avg_pct, 3)}</td>
      <td class="r">${v.green_pct}%</td><td class="r">${v.target_days_pct}%</td><td class="r">${rs(v.max_dd)}</td>
      <td class="r small">${(v.halves || []).map((h) => rs(h.avg_day)).join(" / ")}</td></tr>`).join("");
    const pl = Object.entries((r.variants.router || {}).plays || {}).map(([p, x]) => `${esc(RT_PLAY[p] || p)}: ${x.n} × ${rs(x.avg_lot)} a lot (${x.win_pct}% won)`).join(" · ");
    return `<p class="small" style="margin:6px 0 2px"><b>Lab</b> <span class="muted">${r.days} days no read had seen (${esc(r.first || "")} to ${esc(r.last || "")}), on ${rupees(r.capital)}</span></p>
      <div class="table-wrap"><table class="tbl small"><thead><tr><th>Rules</th><th class="r">₹ a day</th><th class="r">% a day</th><th class="r">Green days</th><th class="r">Days at ${tgt}%+</th><th class="r">Max drawdown</th><th class="r">1st / 2nd half</th></tr></thead><tbody>${rows}</tbody></table></div>
      ${pl ? `<p class="small muted" style="margin:2px 0">Plays (as it trades): ${pl}</p>` : ""}`; };
  const labs = ["1y"].map((k) => lab(k, (d.labs || {})[k])).join("") || `<p class="small muted">The Router Lab runs after the nightly Lab (or Run now).</p>`;
  const ds = d.disha || {}, dl = (ds.labs || {})["1y"];
  const ck = dl ? Object.values(dl.checkpoints || {}).filter((x) => x && x.champion).map((x) => { const c = x.champion;
    return `${esc(x.hhmm)}: right <b>${c.acc}%</b> vs ${c.acc_base}% usual, most confident 30% ${c.acc_conf}% <span class="muted">(${esc(c.model)} on ${esc(c.set)}, ${c.n} unseen days, ${x.trusted ? "trusted" : "on trial"})</span>`; }).join("<br>") : "";
  const src = ds.sources || {}, sp = src.participants || {}, sg = src.global || {}, sb = src.bhav || {};
  el.innerHTML = `<div class="toolbar" style="margin:0"><h3 style="margin:0">Day Router <span class="muted small">one play per index a day from the day type and the direction · paper only · on trial</span></h3>
      <button class="btn" id="rt-run" title="Fetch the sources, learn the direction read and replay the router's rules on the Lab (a few minutes)">Run now</button></div>
    <p class="small" style="margin:4px 0">${today || `<span class="muted">Reads come at 10:15, 10:45 and 11:15 on market days.</span>`}</p>
    ${acc ? `<ul class="small mv-list">${acc}</ul>` : ""}
    ${labs}
    <p class="small" style="margin:6px 0 2px"><b>Direction read</b> <span class="muted">will the index close above where it is now?</span><br>${ck || `<span class="muted">${esc((dl || {}).note || "learns with the nightly Lab")}</span>`}</p>
    <p class="small muted" style="margin:2px 0">Sources: NSE participant positions ${sp.days || 0} days (to ${esc(dayLabel(sp.last))}) · global markets ${sg.series || 0} series (to ${esc(dayLabel(sg.last))}) · bhavcopy ${sb.days || 0} days (to ${esc(dayLabel(sb.last))}) · the index's own stocks (5-minute, 5 years).</p>`;
  const b = $("#rt-run"); if (b) b.onclick = async () => { b.disabled = true; try { await post("/api/router/run", {}); toast("Running: this panel updates when it is done"); setTimeout(drawRouter, 60000); } catch (e) { toast(e.message); b.disabled = false; } };
}

/* 2.58: the multiverse (lab/multiverse.py): every bench signal down every timeline at once, judged walk-forward */
async function drawMultiverse() {
  const el = $("#bd-mv"); if (!el) return;
  let m; try { m = await api("/api/multiverse"); } catch (e) { el.innerHTML = `<span class="muted small">${esc(e.message)}</span>`; return; }
  if (state.page !== "board") return;
  const pc = (v) => v == null ? "–" : `<span class="${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : ""}${Number(v).toFixed(1)}%</span>`;
  const nf = (v) => v == null ? "–" : Number(v).toLocaleString("en-IN");
  const head = `<div class="toolbar" style="margin:0"><h3 style="margin:0">Multiverse <span class="muted small">every signal down every timeline at once: which signals × strike × entry time × exit</span></h3>
    <button class="btn" id="mv-run" title="Replay every recorded day now (runs by itself after each close)">Run now</button></div>`;
  if (!m.days || !m.days.length) {
    el.innerHTML = head + `<p class="small muted">${esc(m.note || "Not run yet.")}</p>`;
  } else {
    const wt = m.walk_total || {}, lk = m.luck || {}, ch = m.champion || {};
    const dayb = (b) => b.day_lcb != null ? ` · every day once ${pc(b.day_lcb)}` : "";      // 2.83: the day-level bound
    const best = (m.best || []).slice(0, 10).map((b) => `<li><b>${pc(b.avg)}</b> a trade × ${nf(b.n)} · won ${b.win != null ? b.win + "%" : "–"} ·
        lower bound <b>${pc(b.lcb)}</b>${dayb(b)} · green days ${b.green_days ?? "–"} of ${b.days}<br><span class="muted">${esc(b.words)}</span></li>`).join("");
    const walk = (m.walk || []).map((w) => `<li><b>${esc(dayLabel(w.day))}</b>: pick ${pc(w.best_avg)} × ${w.best_n} · top ${w.picks.length} ${pc(w.port_avg)} × ${w.port_n} ·
        main account's way ${pc(w.champ_avg)} × ${w.champ_n ?? 0}${w.strict ? ` · <span class="mv-strict">strict pick ${pc(w.strict.best_avg)} × ${w.strict.best_n}, its top ${w.strict.picks.length} ${pc(w.strict.port_avg)} × ${w.strict.port_n}</span>` : ""}<br><span class="muted">${esc((w.picks[0] || {}).words || "")}</span></li>`).join("");
    const st = m.strict || null, swt = (st && st.walk_total) || {};
    const strictHtml = !st ? "" : `<h4>Strict rule <span class="muted small">shadow: nothing trades it</span></h4>
      <p class="small">${esc(st.note || "")}</p>
      <p class="small">${swt.days ? `On ${swt.days} day${swt.days === 1 ? "" : "s"} it never saw: strict pick <b>${pc(swt.best_avg)}</b> × ${nf(swt.best_n)}, its top 5 <b>${pc(swt.port_avg)}</b> × ${nf(swt.port_n)} ·
        usual pick on the same days ${pc(swt.usual_best_avg)} × ${nf(swt.usual_best_n)}, its top 5 ${pc(swt.usual_port_avg)} × ${nf(swt.usual_port_n)}.` : `Its walk-forward starts once a pick has ${st.rule ? st.rule.min_days : 5}+ days behind it.`}</p>
      ${(st.best || []).length ? `<ol class="small mv-list">${st.best.slice(0, 5).map((b) => `<li><b>${pc(b.avg)}</b> a trade × ${nf(b.n)} · strict bound <b>${pc(b.strict_lcb)}</b> · green days ${b.green_days ?? "–"} of ${b.days}<br><span class="muted">${esc(b.words)}</span></li>`).join("")}</ol>` : `<p class="small muted">No timeline meets the strict rule yet.</p>`}
      <p class="small">Would trade on paper: ${(st.live_picks || []).length ? (st.live_picks || []).map((p) => `${esc(p.words)} (${pc(p.avg)} × ${nf(p.n)}, strict bound ${pc(p.strict_lcb)})`).join(" · ") : `<span class="muted">nothing (no strict bound above zero)</span>`}</p>`;
    const reg = (m.by_regime || []).map((r) => `<li><b>${esc(r.name)}</b>: ${r.n ? `${esc(r.words)} · ${pc(r.avg)} a trade × ${nf(r.n)}, lower bound ${pc(r.lcb)}` : `<span class="muted">no signals on such a day yet</span>`}</li>`).join("");
    const picks = (m.live_picks || []).map((p) => `<li>${esc(p.words)} · ${pc(p.avg)} × ${nf(p.n)}, lower bound ${pc(p.lcb)}${dayb(p)} · green days ${p.green_days ?? "–"} of ${p.days}</li>`).join("");
    el.innerHTML = head + `
      <p class="small">${nf(m.signals)} signals × ${nf(m.filters)} filters × ${nf(m.exits)} exits × ${m.strikes.length} strikes × ${m.delays.length} entry times =
        <b>${nf(m.timelines)} timelines</b>, judged in ${m.seconds}s · ${m.days.length} recorded day${m.days.length > 1 ? "s" : ""} (${esc(dayLabel(m.days[0]))} to ${esc(dayLabel(m.days[m.days.length - 1]))}).
        Net % of the premium after every charge, sold at the bid, 1 lot.</p>
      <div class="kpis kpi6"><div class="kpi"><b>${pc((m.best[0] || {}).lcb)}</b><span>Best timeline's lower bound</span></div>
        <div class="kpi"><b>${pc(lk.lcb)}</b><span>Luck line: the best of the same search on shuffled data</span></div>
        <div class="kpi"><b>${pc(wt.best_avg)}</b><span>Walk-forward pick, on days it never saw (${nf(wt.best_n)} trades)</span></div>
        <div class="kpi"><b>${pc(wt.port_avg)}</b><span>Its top ${(m.walk[0] || { picks: [] }).picks.length || 5} together (${nf(wt.port_n)} trades)</span></div>
        <div class="kpi"><b>${pc(wt.champ_avg)}</b><span>The main account's way, same days (${nf(wt.champ_n)} trades)</span></div>
        <div class="kpi"><b>${(m.live_picks || []).length}</b><span>Live picks for the "Multiverse pick" paper account</span></div></div>
      ${walk ? `<h4>Walk-forward: each day picked only from the days before it</h4><ul class="small mv-list">${walk}</ul>` : `<p class="small muted">Walk-forward starts once there are 3 recorded days.</p>`}
      <h4>Best timelines so far <span class="muted small">ranked by the lower bound (days, not signals, are the proof)</span></h4>
      <ol class="small mv-list">${best}</ol>
      ${m.brain && m.brain.walk ? `<h4>🧠 Brain (learned model, ${nf(m.brain.rows)} signals, ${m.brain.features} facts) <span class="muted small">${m.brain.trusted ? "trusted" : "on trial"}</span></h4>
        <ul class="small mv-list">${m.brain.walk.map((w) => `<li><b>${esc(dayLabel(w.day))}</b> (never seen): its top 10% ${pc(w.top_avg)} × ${w.top_n} vs all signals ${pc(w.all_avg)} × ${nf(w.n)}${w.auc != null ? ` · ranking AUC ${w.auc}` : ""}</li>`).join("") || `<li class="muted">${esc(m.brain.note || "Needs 3 recorded days.")}</li>`}</ul>` : ""}
      <h4>Best by day type</h4><ul class="small">${reg}</ul>
      <h4>Trading now on paper ("Multiverse pick" account)</h4>${picks ? `<ol class="small">${picks}</ol>` : `<p class="small muted">Nothing proven yet: the account takes no trade until a timeline's lower bound is above zero.</p>`}
      ${strictHtml}
      <p class="note">The main account's way here: its alert types and exit (${ch.avg != null ? `${pc(ch.avg)} a trade over ${nf(ch.n)}, won ${ch.win}%` : "–"}), without its risk check and limits.
        A few days can't prove much: the lower bound uses Student's t on the number of days, and a timeline beating the luck line on one day is still luck until more days agree.
        Nothing here changes alerts, the main account or the bench. Paper only.</p>`;
  }
  const b = $("#mv-run");
  if (b) b.onclick = async () => { b.disabled = true; try { await post("/api/multiverse/run", {}); toast("Multiverse running: this panel updates when it is done"); setTimeout(drawMultiverse, 20000); } catch (e) { toast(e.message); b.disabled = false; } };
}

/* 2.45: trade journeys (live/paths.py): every bench signal held to 15:15, peaks, givebacks, bottoms, recoveries */
async function drawJourneys() {
  const el = $("#bd-paths"); if (!el) return;
  let j; try { j = await api("/api/paths"); } catch (e) { el.innerHTML = `<span class="muted small">${esc(e.message)}</span>`; return; }
  const pc = (v) => v == null ? "–" : `<span class="${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : ""}${v}%</span>`;
  const mn = (v) => v == null ? "" : ` <small class="muted">@${Math.round(v)} min</small>`;
  const bx = (b) => !b ? `<span class="muted small">needs more days</span>` : `<small>${b.target ? "+" + b.target + "%" : "no target"} / ${b.stop ? "−" + b.stop + "%" : "no stop"} / ${b.time === "eod" ? "15:15" : b.time + " min"}<br>older days ${pc(b.train_avg)} · newer ${pc(b.hold_avg)} <span class="muted">(${b.hold_n})</span></small>`;
  const ctx = (c, what) => !c ? "" : `<li>${what} (${c.n}): underlying ${c.und_avg >= 0 ? "+" : ""}${c.und_avg}% with the trade since entry · ${c.vwap_avg >= 0 ? "+" : ""}${c.vwap_avg}% from VWAP (wrong side ${c.wrong_side_vwap}%) · last 5 min against ${c.last5_against}% · option IV ${c.iv_avg >= 0 ? "+" : ""}${c.iv_avg} (falling ${c.iv_falling}%) · Nifty against ${c.nifty_against}%</li>`;
  const a = j.all || {};
  const rows = (j.groups || []).slice(0, 25).map((g) => `<tr><td><b>${esc(g.name)}</b><br><small class="muted">${esc(g.kind)}</small></td><td class="r">${g.n}</td>
      <td class="r">${g.p20_first ?? "–"}% / ${g.m20_first ?? "–"}%</td><td class="r">${pc(g.mfe)}${mn(g.mfe_min)}</td><td class="r">${pc(g.giveback != null ? -g.giveback : null)}</td>
      <td class="r">${pc(g.mae)}${mn(g.mae_min)}</td><td class="r">${g.recovered != null ? g.recovered + "%" : "–"} <small class="muted">${g.deep ? "of " + g.deep : ""}</small></td>
      <td class="r">${pc(g.end)}</td><td>${bx(g.best_exit)}</td></tr>`).join("");
  el.innerHTML = `<h3 style="margin-top:0">Trade journeys <span class="muted small">every bench signal's option held to 15:15 with no exit: when it peaked, how much it gave back, how deep it went, whether it came back</span></h3>
    ${!j.ready || !a.n ? `<p class="small muted">Built after each close from the day's recording (also for earlier recorded days). Nothing yet.</p>` : `
    <p class="small">${a.n.toLocaleString("en-IN")} signals: +20% came first ${a.p20_first}%, −20% first ${a.m20_first}% · average max profit ${pc(a.mfe)}${mn(a.mfe_min)}, then gave back ${pc(a.giveback != null ? -a.giveback : null)} · average max loss ${pc(a.mae)} · of ${a.deep} that fell 20%+, ${a.recovered ?? "–"}% came back to entry · held to 15:15 ${pc(a.end)}. Option %, entry at the ask, valued at the bid, before charges.</p>
    <ul class="small">${ctx(j.at_peak, "At the peak (just before profit started dropping)")}${ctx(j.at_drop, "When the drop began (gave back a third)")}${ctx(j.at_bottom, "At the bottom (just before a loss turned back)")}${ctx(j.at_turn, "When it had won back half the loss")}</ul>
    <div class="table-wrap"><table class="mini"><thead><tr><th>Strategy</th><th class="r">Signals</th><th class="r">+20% / −20% first</th><th class="r">Max profit</th><th class="r">Gave back</th><th class="r">Max loss</th><th class="r">Back from −20%</th><th class="r">At 15:15</th><th>Best fixed exit (chosen on older days, judged on newer)</th></tr></thead>
      <tbody>${rows}</tbody></table></div>
    <p class="note">Recorded only: nothing here changes alerts, the paper account or the bench's exits. A better exit becomes a bench style only when it wins on days it never saw, on your say-so.</p>`}`;
}

async function pageBoard() {
  stopPageTimer();
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  const reg = params.get("regime") || LS.get("board_reg", "auto");
  const fitOnly = params.has("fit") ? params.get("fit") === "1" : LS.get("board_fit", true);
  const fam = params.get("fam") || LS.get("board_fam", "all");
  let style = params.get("style") || LS.get("board_style", "all");
  LS.set("board_reg", reg); LS.set("board_fit", fitOnly); LS.set("board_fam", fam); LS.set("board_style", style);
  const [b, cap, acc] = await Promise.all([api(`/api/live/board?regime=${reg}${fam !== "all" ? `&family=${fam}` : ""}`), api("/api/live/capital"),
    api("/api/live/accounts").catch(() => null)]);
  if (state.page !== "board") return;
  const styles = (b.styles || []).filter((x) => fam === "all" || x.family === fam);
  if (style !== "all" && !styles.some((x) => x.style === style)) style = "all";
  const go = (p) => { const q = new URLSearchParams({ regime: reg, fit: fitOnly ? "1" : "0", fam, style, ...p }); location.hash = `#/board?${q}`; };
  const S = (x) => x && x.n ? `<b class="${x.avg >= 0 ? "up" : "down"}">${rupees(x.avg)}</b> <small class="muted">× ${x.n}</small><br><small class="muted">${x.win_pct}% won${x.pf != null ? ` · PF ${x.pf}` : ""}</small>` : `<span class="muted small">–</span>`;
  const rowsAll = b.rows.filter((r) => (!fitOnly || r.fits) && (style === "all" || r.style === style));
  // 2.50 (Mandeep #6): candle patterns are chart reading, not strategies of their own: kept apart, folded
  const isCdl = (r) => String(r.kind || "").startsWith("candle_");
  const rows = rowsAll.filter((r) => !isCdl(r)), cdlRows = rowsAll.filter(isCdl);
  const keyed = reg !== "all" && b.regime;
  const needs = (r) => r.family === "buy" || r.need_lot == null ? `${rupees(r.cost_lot)}` : `${rupees(r.need_lot)} <span class="muted">blocked</span>`;
  const when = (ts) => ts ? new Date(ts * 1000).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }) : "";
  const rowHtml = (list) => list.slice(0, 150).map((r) => `<tr class="click" data-bk="${esc(r.kind)}" data-bv="${esc(r.variant || "")}" data-bs="${esc(r.style)}" title="Show this strategy's trades"><td><b>${esc(r.label)}</b> <small class="muted">▸</small><br><small class="muted">${esc(r.style_label)} · ${esc((b.family_labels || {})[r.family] || "")} · ${r.days} day${r.days === 1 ? "" : "s"}${r.fits ? "" : ` · <span class="down">needs more capital</span>`}</small>${r.last_ts ? `<br><small class="muted">first ${when(r.first_ts)} · last ${when(r.last_ts)}</small>` : ""}</td>
      <td class="r">${S(r.all)}</td>${keyed ? `<td class="r">${S(r.regime)}</td>` : ""}<td class="r">${S(r.today)}</td>
      <td class="r small">${needs(r)}<br><span class="muted">risk ${rupees(r.risk_lot)}</span></td>
      <td class="r">${(keyed ? r.regime.rank : r.all.rank) != null ? `<b class="${(keyed ? r.regime.rank : r.all.rank) > 0 ? "up" : "down"}">${rupees(keyed ? r.regime.rank : r.all.rank)}</b>` : `<span class="muted small">collecting</span>`}</td></tr>`).join("");
  const tr = rowHtml(rows), cdlTr = rowHtml(cdlRows);
  const cdlTot = cdlRows.reduce((a, r) => ({ n: a.n + (r.all.n || 0), s: a.s + (r.all.total || 0) }), { n: 0, s: 0 });
  const best = (b.best || []).map((r) => `<li><b>${esc(r.label)}</b> <span class="muted small">${esc(r.style_label)}</span> · <b class="up">${rupees((keyed ? r.regime : r.all).avg)}</b> a trade over ${(keyed ? r.regime : r.all).n} trades, ${(keyed ? r.regime : r.all).win_pct}% won</li>`).join("");
  const famChips = [["all", "All ways"], ["buy", "Only buying"], ["mixed", "Buying + selling"], ["sell", "Only selling"]]
    .map(([v, l]) => `<button class="chip" data-fam="${v}" aria-pressed="${fam === v}">${l}</button>`).join("");
  main.innerHTML = `<div class="toolbar"><h1 class="page-title" style="margin:0">Strategy board</h1>
      <div class="btn-row" style="margin:0"><a class="btn" href="/api/live/export.xlsx" download title="Alert check (working / not working), daily validation, every strategy on the test bench, exit styles, Strategy Lab results and the paper accounts">Download Excel</a></div></div>
    <p class="lede">Every strategy paper-traded on every signal in ${(b.styles || []).length} styles (only buying, buying + selling, only selling), 1 lot each, like the real paper account (ask in, bid out, all charges), ranked for ${keyed ? `<b>${esc((REGIMES.find((x) => x[0] === b.regime) || [0, b.regime])[1])}</b> days` : "all days"}${(b.dates || []).length ? ` (${esc(daySpan(b.dates))})` : ""} and your capital ${rupees(b.capital)}.
      ${b.day_type ? `Today so far: <b>${esc(b.day_type)}</b>.` : ""}</p>
    ${capitalBox(cap.capital)}
    ${accountsPanel(acc)}
    <div class="panel tight"><h3>Best for you right now <span class="muted small">fits ${rupees(b.capital)}, positive after costs, enough trades</span></h3>
      ${best ? `<ol class="small">${best}</ol>` : `<p class="small muted">Nothing has earned it yet: ${b.n_closed.toLocaleString("en-IN")} bench trades closed so far${b.n_open ? `, ${b.n_open} open` : ""}. A strategy needs at least ${b.min_n} closed trades and a positive average after its uncertainty. The record grows every market day.</p>`}</div>
    <div class="panel tight" id="bd-analyst"></div>
    <div class="panel tight" id="bd-mv"></div>
    <div class="panel tight" id="bd-daytype"></div>
    <div class="panel tight" id="bd-router"></div>
    <div class="panel tight" id="bd-paths"></div>
    <div class="toolbar"><div class="chips" role="group" aria-label="Way of trading">${famChips}</div></div>
    <div class="toolbar"><div class="btn-row">
      <label class="field inline">Day type <select id="bd-reg">${REGIMES.map(([v, l]) => `<option value="${v}" ${v === reg ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="field inline">Style <select id="bd-style"><option value="all">All styles</option>${styles.map((x) => `<option value="${esc(x.style)}" ${x.style === style ? "selected" : ""}>${esc(x.label)}</option>`).join("")}</select></label>
      <label class="check small"><input type="checkbox" id="bd-fit" ${fitOnly ? "checked" : ""}><span>Only what fits my capital</span></label></div></div>
    <div class="table-wrap"><table><thead><tr><th>Strategy</th><th class="r">All days<br><small class="muted">₹ a trade × trades</small></th>${keyed ? `<th class="r">This day type</th>` : ""}<th class="r">Today</th><th class="r">1 lot needs</th><th class="r" title="Average minus its uncertainty: what you can count on">Rank</th></tr></thead>
      <tbody>${tr || `<tr><td colspan="6" class="muted">No bench trades ${fam !== "all" ? "in this way of trading " : ""}yet: they start with the next scanner session (every directional alert, every idea on trial, every Lab library / book setup and every mover test).</td></tr>`}</tbody></table></div>
    ${cdlRows.length ? `<details class="lab-adv" style="margin-top:14px"><summary><b>Chart reading: candle patterns</b> <span class="muted small">${cdlRows.length} rows · ${cdlTot.n.toLocaleString("en-IN")} trades · ${rupees(cdlTot.n ? cdlTot.s / cdlTot.n : null)} a trade</span></summary>
      <p class="small muted">Candles read the chart: their job is to confirm (or warn against) other strategies, so they are not in the list above. Each one is still paper-tested on its own here to measure it. Whether a candle that agrees makes other signals better: Scorecard → Credibility check.</p>
      <div class="table-wrap"><table><thead><tr><th>Candle pattern</th><th class="r">All days</th>${keyed ? `<th class="r">This day type</th>` : ""}<th class="r">Today</th><th class="r">1 lot needs</th><th class="r">Rank</th></tr></thead><tbody>${cdlTr}</tbody></table></div></details>` : ""}
    <p class="note">${esc(b.note)} Last ${b.days} days.</p>`;
  bindCapitalBox(() => pageBoard());
  drawAnalyst();
  drawMultiverse();
  drawDayType();
  drawRouter();
  drawJourneys();
  main.querySelectorAll("tr[data-bk]").forEach((row) => row.onclick = async () => {      // 2.38: every trade with its date and time
    const nx = row.nextElementSibling;
    if (nx && nx.classList.contains("bd-trades")) { nx.remove(); return; }
    const cols = row.children.length;
    row.insertAdjacentHTML("afterend", `<tr class="bd-trades"><td colspan="${cols}" class="small muted">Loading trades…</td></tr>`);
    const box = row.nextElementSibling;
    try {
      const q = new URLSearchParams({ kind: row.dataset.bk, style: row.dataset.bs, variant: row.dataset.bv, limit: "60" });
      const t = await api(`/api/live/board/trades?${q}`);
      const body = (t.trades || []).map((x) => `<tr><td>${when(x.ts)}</td><td>${arrow(x.direction)} ${esc(x.sym)}</td>
        <td class="r">${fx(x.entry)} → ${x.exit != null ? fx(x.exit) : "<span class='muted'>open</span>"}<br><small class="muted">${x.exit_ts ? "out " + when(x.exit_ts) : ""}${x.reason ? " · " + esc(x.reason) : ""}</small></td>
        <td class="r">${x.lots} lot × ${(x.lot || 0).toLocaleString("en-IN")}<br><small class="muted">${(x.qty || 0).toLocaleString("en-IN")} qty · ${rupees(x.capital)}</small></td>
        <td class="r">${x.net != null ? `<b class="${x.net >= 0 ? "up" : "down"}">${rupees(x.net)}</b>` : "<span class='muted'>–</span>"}</td></tr>`).join("");
      box.firstElementChild.innerHTML = body ? `<div class="table-wrap"><table class="mini"><thead><tr><th>In at</th><th>Symbol</th><th class="r">Price</th><th class="r">Size · money</th><th class="r">Net</th></tr></thead><tbody>${body}</tbody></table></div>` : "No trades yet.";
    } catch (e) { box.firstElementChild.textContent = e.message; }
  });
  $("#bd-reg").onchange = (e) => go({ regime: e.target.value });
  $("#bd-style").onchange = (e) => go({ style: e.target.value });
  $("#bd-fit").onchange = (e) => go({ fit: e.target.checked ? "1" : "0" });
  main.querySelectorAll("[data-fam]").forEach((x) => x.onclick = () => go({ fam: x.dataset.fam, style: "all" }));
  L.pageTimer = setTimeout(() => { if (state.page === "board") pageBoard(); }, acc && acc.refreshing && !(acc.cells || []).length ? 6000 : 60000);
}

/* 2.31 capital test: virtual accounts at 4 capitals x 3 ways of trading x 2 choosing rules */
function accountsPanel(g) {
  if (!g) return "";
  if (!g.cells || !g.cells.length) return g.refreshing ? `<div class="panel tight"><h3>Capital test</h3><p class="small muted" style="margin:0">Working out the ${(g.levels || []).length || 4} capital accounts from the test bench… (refreshes by itself)</p></div>` : "";
  const find = (lv, f, p) => g.cells.find((c) => c.capital === lv && c.family === f && c.policy === p);
  const line = (c) => !c ? "" : c.n ? `<b class="${c.net >= 0 ? "up" : "down"}">${c.net >= 0 ? "+" : ""}${rupees(c.net)}</b> <small class="muted">(${c.return_pct >= 0 ? "+" : ""}${c.return_pct}%) · ${c.n} trade${c.n === 1 ? "" : "s"} · ${c.win_pct}% won · deepest fall ${c.max_dd_pct}%</small>`
    : `<small class="muted">no trade yet${c.candidates ? ` (${c.candidates.toLocaleString("en-IN")} signals, none fitted)` : ""}</small>`;
  const cards = g.levels.map((lv) => { const t = find(lv, "buy", "all");
    return `<div class="capcard"><h4>${rupees(lv)} <small class="muted">${esc((t && t.tier) || "")}</small></h4>
      <table class="mini"><tbody>${g.families.map((f) => `<tr><td><b>${esc(f.label)}</b><div>All signals: ${line(find(lv, f.family, "all"))}</div><div>Proven only: ${line(find(lv, f.family, "proven"))}</div></td></tr>`).join("")}</tbody></table></div>`; }).join("");
  return `<div class="panel tight"><h3>Capital test <span class="muted small">${g.levels.length} capitals × 3 ways of trading, paper, ${(g.dates || []).length ? esc(daySpan(g.dates)) : `last ${g.days} days`}${g.at ? ` · made ${esc(madeAt(g.at))}` : ""}</span></h3>
    <p class="small muted" style="margin:0 0 8px">Each account replays the test bench with its own rules (lots, risk a trade, trades a day, daily loss stop, money for premium and margin) and grows or shrinks with its profit. <b>All signals</b> = every signal that fits, first come. <b>Proven only</b> = only strategies already positive after costs on earlier days (${g.proven_min_n}+ trades)${g.proven_today ? `: ${g.proven_today} qualify today` : ": none qualify yet"}.</p>
    <div class="capgrid">${cards}</div>
    <p class="small muted" style="margin:6px 0 0">${g.n_trades.toLocaleString("en-IN")} closed bench trades. ${esc(g.note)}</p></div>`;
}

/* 2.35 Live page: today's events (scheduled days, world events, fresh official news) */
async function loadEventsMini() {
  let v; try { v = await api("/api/live/events"); } catch (_) { return; }
  v.fetched = Date.now() / 1000;
  L.eventsMini = v; const el = $("#lv-events"); if (el) el.outerHTML = eventsMini(v);
}
function eventsMini(v) {
  if (!v) return `<div id="lv-events"></div>`;
  const r = v.today || {}, items = r.items || [];
  const fresh = (v.items || []).filter((x) => (x.impact === "high" || (x.impact === "medium" && (x.syms || []).length)) && x.ago_min <= 24 * 60).slice(0, 4);
  if (!items.length && !fresh.length) return `<div id="lv-events"></div>`;
  const col = (l) => l === "high" ? "down" : l === "medium" ? "amber" : "muted";
  return `<div id="lv-events" class="panel tight"><h3 style="margin:0 0 4px">Events today <span class="muted small">information only</span> ${asOf(v.fetched)}</h3>
    ${items.length ? `<ul class="plain small" style="margin:0">${items.map((i) => `<li><span class="${col(i.level)}">●</span> ${esc(i.what)}</li>`).join("")}</ul>` : ""}
    ${fresh.length ? `<p class="small muted" style="margin:6px 0 2px">Latest official news</p><ul class="plain small" style="margin:0">${fresh.map((x) => `<li><span class="${col(x.impact)}">●</span> <b>${esc(x.who)}</b> ${x.link ? `<a href="${esc(x.link)}" target="_blank" rel="noopener">${esc(x.title)}</a>` : esc(x.title)} <span class="muted">${x.ago_min < 60 ? x.ago_min + " min" : Math.round(x.ago_min / 60) + " h"} ago${(x.syms || []).length ? " · " + x.syms.map(esc).join(", ") : ""}</span>${x.history && x.history.word ? `<br><small class="muted">History (${esc(String(x.kind || "").replace(/_/g, " "))}): ${esc(x.history.word)}</small>` : ""}</li>`).join("")}</ul>` : ""}</div>`;
}

/* Live page: what works today (top of the Strategy board) */
async function loadBoardMini() {
  let b; try { b = await api("/api/live/board?regime=auto&mini=1"); } catch (_) { return; }   // 2.95: no rows needed here
  b.fetched = Date.now() / 1000;
  L.boardMini = b; const el = $("#lv-board"); if (el) el.outerHTML = boardMini(b);
}
function boardMini(b) {
  if (!b) return `<div id="lv-board"></div>`;
  const keyed = !!b.regime;
  const best = (b.best || []).slice(0, 3).map((r) => { const x = keyed ? r.regime : r.all;
    return `<li><b>${esc(r.label)}</b> <span class="muted small">${esc(r.style_label)}</span> <b class="up">${rupees(x.avg)}</b><small class="muted"> × ${x.n}</small></li>`; }).join("");
  return `<div id="lv-board" class="panel tight"><div class="toolbar" style="margin:0 0 4px"><h3 style="margin:0">What works ${keyed ? `on ${esc(b.day_type || "days like today")}` : "so far"} ${asOf(b.fetched)}</h3><a class="small" href="#/board">Strategy board →</a></div>
    ${best ? `<ol class="small" style="margin:4px 0 0">${best}</ol>` : `<p class="small muted" style="margin:4px 0 0">Collecting: ${b.n_closed.toLocaleString("en-IN")} honest bench trades so far. Nothing fits ${rupees(b.capital)} with a positive record yet.</p>`}${dayTypeLine(b.daytype)}</div>`;
}
