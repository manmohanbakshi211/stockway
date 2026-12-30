/* 4.07 Swing: every share's analysis (#/swing: no trades) and the swing calls held for days (#/swingfo: paper only).
   Data: live/swing.py, lab/swingdata.py. Uses the helpers of app.js and live.js. */
const SWP = { rows: null, view: null, more: 40 };
const swP = (v, d = 1) => fpc(v == null ? null : v * 100, d);                    // a share of 1 as a signed, coloured %
const swN = (v, d = 0) => (v == null || isNaN(v) ? "–" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: d }));
const swPrice = (v) => (v == null ? "–" : `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: v < 100 ? 2 : v < 1000 ? 1 : 0 })}`);
const swPlural = (n, one, many) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many || one + "s"}`;

function swTrend(i) {
  if (!i) return "–";
  if (i.above50 && i.above200) return `<span class="up">Rising</span>`;
  if (!i.above50 && !i.above200) return `<span class="down">Falling</span>`;
  return i.above50 ? "Turning up" : "Losing strength";
}

const SWF = {
  best: ["Strongest", (r) => r.score >= 80],
  setup: ["A setup today", (r) => (r.setups || []).some((s) => s !== "new_low")],
  high: ["At a high", (r) => r.near_high >= 0.97],
  weak: ["Weakest", (r) => r.score <= 20],
  fo: ["F&O shares", (r) => r.fo],
  all: ["All", () => true],
};

/* ---------------- page: every share's analysis */
async function pageSwing() {
  stopPageTimer();
  const v = await api("/api/swing");
  if (state.page !== "swing") return;
  if (!(v.shares || []).length) {
    main.innerHTML = `<div class="empty"><h2>Share analysis</h2><p>The daily candles of every NSE share since January 2022 are being read from NSE's own files. The first time takes about ten minutes, outside market hours. This page fills by itself.</p></div>`;
    L.pageTimer = setTimeout(() => state.page === "swing" && pageSwing(), 20000);
    return;
  }
  SWP.view = v; SWP.rows = v.shares; SWP.more = 40;
  const m = v.market || {}, nf = (m.indices || []).find((x) => x.name === "Nifty 50"), b = m.breadth || {}, rec = v.score_info.record, g = v.grade || {};
  const sec = v.sectors || [];
  const names = Object.fromEntries(v.setup_info.map((s) => [s.id, s]));
  const q = new URLSearchParams(location.hash.split("?")[1] || "");
  main.innerHTML = `<div class="toolbar"><div><h1 class="page-title">Share analysis</h1>
      <p class="lede" style="margin-bottom:0">${swPlural(v.shares.length, "NSE share")} that trade ₹${v.min_value_cr} crore a day or more, from daily candles up to ${esc(dayLabel(v.day))}. Analysis only: nothing here is bought or sold.</p></div></div>
    <div class="kpis kpi4" style="margin-top:16px">
      <div class="kpi"><b>${swTrend(nf)}</b><span>Nifty 50 ${nf ? `at ${swN(nf.close)}, ${swP(nf.r20)} in 20 sessions` : ""}</span></div>
      <div class="kpi"><b>${b.above200 != null ? b.above200 + "%" : "–"}</b><span>of shares above their 200 day average, ${b.above50 ?? "–"}% above the 50 day</span></div>
      <div class="kpi"><b>${b.new_high ?? "–"} / ${b.new_low ?? "–"}</b><span>new 52-week highs / lows on the day</span></div>
      <div class="kpi"><b>${m.vix ? m.vix.now.toFixed(1) : "–"}</b><span>India VIX${m.vix ? `, higher than on ${m.vix.place}% of the last year's days` : ""}</span></div></div>
    <div class="split" style="margin-top:18px">
      <div class="panel tight"><h3>Sectors, strongest first (60 sessions)</h3><div class="sw-scroll"><table class="mini"><thead><tr><th>Sector</th><th class="r">20 d</th><th class="r">60 d</th><th class="r" title="Shares of the sector above their 50 day average">Above 50 d</th><th>Best names</th></tr></thead>
        <tbody>${sec.map((s) => `<tr class="click" data-sec="${esc(s.sector)}"><td>${esc(s.sector)} <small class="muted">${s.n}</small></td><td class="r">${swP(s.r20)}</td><td class="r">${swP(s.r60)}</td><td class="r">${swN(s.above50)}%</td><td class="small">${(s.best || []).map(esc).join(", ")}</td></tr>`).join("")}</tbody></table></div></div>
      <div class="panel tight"><h3>Indices and the world</h3><table class="mini"><thead><tr><th>Index</th><th></th><th class="r">20 d</th><th class="r">60 d</th><th class="r" title="Change over ${nf ? nf.roc_months : 18} to 20 months: near 0 came at the start of rises, very high near their end (Harsh)">Cycle</th></tr></thead>
        <tbody>${(m.indices || []).map((i) => `<tr><td>${esc(i.name)}</td><td>${swTrend(i)}</td><td class="r">${swP(i.r20)}</td><td class="r">${swP(i.r60)}</td><td class="r">${swP(i.roc, 0)}</td></tr>`).join("")}</tbody></table>
        <div id="sw-world" class="small muted" style="margin-top:10px">World markets are loading…</div></div></div>
    <div class="toolbar" style="margin-top:22px"><h2 style="margin:0">Every share</h2><input id="sw-q" type="search" placeholder="Find a share" aria-label="Find a share" value="${esc(q.get("q") || "")}" class="sw-find"></div>
    <div class="toolbar"><div class="seg wrap" id="sw-seg">${Object.entries(SWF).map(([k, [l]]) => `<button data-swf="${k}">${esc(l)}</button>`).join("")}</div>
      <select id="sw-sec" aria-label="Sector"><option value="">Every sector</option>${sec.map((s) => `<option>${esc(s.sector)}</option>`).join("")}</select></div>
    <div id="sw-list"></div>
    <h2>How good is the ranking?</h2>
    <p class="note">The score puts every share in order by four facts: ${Object.values(v.score_info.words).map(esc).join(", ")}.</p>
    <div class="table-wrap"><table><thead><tr><th>June 2021 to December 2026, after costs</th><th class="r">A year</th></tr></thead><tbody>
      <tr><td>The best ${v.score_info.best}, renewed every 20 sessions</td><td class="r"><b class="up">+${rec.best_pa}%</b> <small class="muted">(${esc(rec.range)}% by start day)</small></td></tr>
      <tr><td>Twenty shares picked blind from the same list</td><td class="r">+${rec.random_pa}%</td></tr><tr><td>Nifty 500</td><td class="r">+${rec.nifty500_pa}%</td></tr>
      <tr><td>The best ${v.score_info.best} of the F&amp;O shares only</td><td class="r">+${rec.in_fo_only}% <small class="muted">(blind +${rec.random_fo}%)</small></td></tr></tbody></table></div>
    <p class="note">By year: ${Object.entries(rec.years).map(([y, x]) => `${y} ${x > 0 ? "+" : ""}${x}%`).join(", ")}. Worst fall on the way: ${rec.worst_fall}%. ${esc(rec.note)}</p>
    <p class="note"><b>Since the lists are frozen${g.first ? ` (${esc(dayLabel(g.first))})` : ""}:</b> ${g["5"] ? [5, 10, 20].filter((h) => g[h]).map((h) => `after ${h} sessions the best ${v.score_info.best} made ${fp(g[h].best, 1)}, the average share ${fp(g[h].all, 1)} (${swPlural(g[h].n, "list")})`).join("; ") + "." : `${swPlural(g.days || 0, "list")} kept; the first grade comes five sessions after the first one.`}</p>
    <details class="fold"><summary>What each setup did in the past</summary><p class="note">${esc(v.record_words)}</p>
      <div class="table-wrap"><table><thead><tr><th>Setup</th><th>From the transcripts</th><th class="r">Times</th><th class="r">Beyond the average share, 10 sessions</th><th class="r">As an option buy</th></tr></thead>
      <tbody>${v.setup_info.map((s) => `<tr><td><b>${esc(s.name)}</b></td><td class="small">${esc(s.from)}</td><td class="r">${swN(s.record.n)}</td><td class="r">${fpc(s.record.extra10, 2)}</td><td class="r">${fpc(s.record.option, 1)}</td></tr>`).join("")}</tbody></table></div>
      <p class="note">No setup alone beat the average share by more than luck can. They say where a share stands, not that it will rise.</p></details>`;
  const pick = (k) => { LS.set("sw_f", k); SWP.more = 40; swList(names); };
  main.querySelectorAll("[data-swf]").forEach((x) => x.onclick = () => pick(x.dataset.swf));
  main.querySelectorAll("[data-sec]").forEach((x) => x.onclick = () => { $("#sw-sec").value = x.dataset.sec; pick("all"); $("#sw-list").scrollIntoView({ behavior: "smooth", block: "start" }); });
  $("#sw-sec").onchange = () => { SWP.more = 40; swList(names); };
  $("#sw-q").oninput = () => { SWP.more = 40; swList(names); };
  swList(names);
  api("/api/world").then((w) => {
    const el = $("#sw-world"); if (!el || state.page !== "swing") return;
    const want = ["S&P 500", "Nasdaq", "Nikkei", "Hang Seng", "Brent", "Gold", "USD/INR", "US 10"], all = (w.groups || []).flatMap((x) => x.rows);
    const got = want.map((n) => all.find((r) => r.name.toLowerCase().includes(n.toLowerCase()))).filter(Boolean);
    el.innerHTML = (got.length ? `<div class="chips">${got.map((r) => `<span class="pill">${esc(r.name)} ${fpc(r.chg_pct)}</span>`).join("")}</div>` : "") +
      (w.pressure && w.pressure.label ? `<p class="small" style="margin:8px 0 0">World's push on Nifty now: <b>${esc(w.pressure.label)}</b>. <a href="#/world">World page</a></p>` : "");
  }).catch(() => { const el = $("#sw-world"); if (el) el.textContent = "World markets could not be read."; });
}

function swList(names) {
  const el = $("#sw-list"); if (!el) return;
  const word = $("#sw-q").value.trim().toLowerCase(), sec = $("#sw-sec").value;
  let k = LS.get("sw_f", "best"); if (!SWF[k]) k = "best";
  main.querySelectorAll("[data-swf]").forEach((x) => x.setAttribute("aria-pressed", String(!word && x.dataset.swf === k)));
  let rows = SWP.rows.filter((r) => (!sec || r.sector === sec) && (word ? r.sym.toLowerCase().includes(word) || (r.name || "").toLowerCase().includes(word) : SWF[k][1](r)));
  if (k === "weak" && !word) rows = rows.slice().reverse();
  const cut = rows.slice(0, SWP.more);
  el.innerHTML = rows.length ? `<div class="table-wrap"><table class="sw-table"><thead><tr><th class="r">Score</th><th>Share</th><th class="r">Price</th><th class="r">20 d</th><th class="r">60 d</th><th class="r">1 year</th><th class="r" title="Weekly RSI: above 60 strong, below 40 weak">Week RSI</th><th>What is going on</th></tr></thead>
    <tbody>${cut.map((r) => `<tr class="click" data-swsym="${esc(r.sym)}" tabindex="0"><td class="r"><b>${swN(r.score)}</b></td><td><b>${esc(r.sym)}</b>${r.fo ? ` <span class="pill">F&amp;O</span>` : ""}<br><small class="muted">${esc(r.sector || r.name || "")}</small></td>
      <td class="r">${swPrice(r.close)}<br><small>${swP(r.r1)}</small></td><td class="r">${swP(r.r20)}</td><td class="r">${swP(r.r60, 0)}</td><td class="r">${swP(r.r250, 0)}</td><td class="r">${swN(r.rsi_week)}</td>
      <td class="small sw-words">${esc(r.words)}${(r.setups || []).length ? `<br>${r.setups.map((s) => `<span class="pill ${s === "new_low" ? "p-down" : "p-up"}">${esc((names[s] || {}).name || s)}</span>`).join(" ")}` : ""}</td></tr>`).join("")}</tbody></table></div>
    <p class="note">${swPlural(rows.length, "share")}${rows.length > cut.length ? `, the first ${cut.length} shown. <button class="link-btn" id="sw-more">Show ${Math.min(100, rows.length - cut.length)} more</button>` : ""}</p>`
    : `<div class="empty"><p>No share fits this. ${word ? "Only shares that trade ₹10 crore a day or more are on the list." : "Choose another group or sector."}</p></div>`;
  el.querySelectorAll("[data-swsym]").forEach((x) => { x.onclick = () => swOpen(x.dataset.swsym, names); x.onkeydown = (e) => { if (e.key === "Enter") swOpen(x.dataset.swsym, names); }; });
  const mo = $("#sw-more"); if (mo) mo.onclick = () => { SWP.more += 100; swList(names); };
}

/* one share: chart, facts, company */
async function swOpen(sym, names) {
  const r = SWP.rows.find((x) => x.sym === sym); if (!r) return;
  const body = $("#drawer-body"), dr = $("#drawer");
  const row = (l, v, why) => `<tr><td>${l}</td><td class="r"><b>${v}</b></td><td class="small muted">${why || ""}</td></tr>`;
  const side = (v) => v == null ? "–" : r.close >= v ? `<span class="up">above</span>` : `<span class="down">below</span>`;
  body.innerHTML = `<h1 class="day-title" id="drawer-title">${esc(sym)} <small class="muted">${esc(r.name || "")}</small></h1>
    <p><b>${swPrice(r.close)}</b> ${swP(r.r1)} on the day. ${esc(r.words)}</p>
    ${(r.setups || []).map((s) => `<p class="small"><span class="pill ${s === "new_low" ? "p-down" : "p-up"}">${esc(names[s].name)}</span> <span class="muted">${esc(names[s].from)}</span></p>`).join("")}
    <div id="sw-chart" style="height:320px"></div><p class="small muted">Daily candles, with the 21 and 44 day averages.</p>
    <table class="mini"><tbody>
      ${row("Score", swN(r.score), "place among all shares on the list, 100 is the strongest")}
      ${row("Sector", esc(r.sector || "–"), r.sector_rank ? `number ${r.sector_rank} of ${SWP.view.sectors.length} over 60 sessions` : "")}
      ${row("Averages", `${side(r.avg50)} 50, ${side(r.avg200)} 200`, `50 day ${swPrice(r.avg50)}, 200 day ${swPrice(r.avg200)}`)}
      ${row("52-week range", `${swPrice(r.low250)} to ${swPrice(r.high250)}`, r.near_high ? `${((1 - r.near_high) * 100).toFixed(0)}% below the high` : "")}
      ${row("RSI day / week / month", `${swN(r.rsi)} / ${swN(r.rsi_week)} / ${swN(r.rsi_month)}`, "above 60 strong, below 40 weak")}
      ${row("5 / 20 / 60 sessions", `${swP(r.r5)} / ${swP(r.r20)} / ${swP(r.r60)}`)}
      ${row("Volume", r.vol_x ? `${r.vol_x.toFixed(1)}x` : "–", `against its 20 day average; ₹${swN(r.value_cr)} crore a day`)}
      ${row("Taken home", r.deliv20 != null ? `${(r.deliv20 * 100).toFixed(0)}%` : "–", r.deliv_trend ? `of the volume over 20 sessions; ${r.deliv_trend >= 1 ? "up" : "down"} ${Math.abs((r.deliv_trend - 1) * 100).toFixed(0)}% against three months ago` : "")}
      ${row("A usual day's range", r.day_range ? `${(r.day_range * 100).toFixed(1)}%` : "–")}</tbody></table>
    <div id="sw-co"><p class="small muted">Loading…</p></div>
    ${r.fo ? `<p><a class="btn" href="#/chart?s=${encodeURIComponent(sym)}" data-close>Live chart</a> <a class="btn" href="#/sym?s=${encodeURIComponent(sym)}" data-close>Option chain</a></p>` : ""}`;
  dr.classList.add("open"); dr.setAttribute("aria-hidden", "false"); $(".drawer-close").focus();
  let d;
  try { d = await api(`/api/swing/share?s=${encodeURIComponent(sym)}`); } catch (e) { const c = $("#sw-co"); if (c) c.innerHTML = `<p class="small down">${esc(e.message)}</p>`; return; }
  const el = $("#sw-chart"); if (!el) return;
  if (window.LightweightCharts && d.candles.length) {
    const LW = window.LightweightCharts, css = getComputedStyle(document.documentElement), col = (n, f) => css.getPropertyValue(n).trim() || f;
    const chart = LW.createChart(el, lwOpts({ timeScale: { timeVisible: false, rightOffset: 3 } }));
    const up = col("--up", "#0a7d4f"), dn = col("--down", "#c0392b");
    const s = chart.addSeries(LW.CandlestickSeries, { upColor: up, borderUpColor: up, wickUpColor: up, downColor: dn, borderDownColor: dn, wickDownColor: dn });
    s.setData(d.candles.map((x) => ({ time: x[0], open: x[1], high: x[2], low: x[3], close: x[4] })));
    const line = (vals, color) => { const l = chart.addSeries(LW.LineSeries, { color, lineWidth: 2, priceLineVisible: false, lastValueVisible: false }); l.setData(vals); };
    const c = d.candles.map((x) => x[4]), t = d.candles.map((x) => x[0]);
    let e21 = c[0]; line(c.map((x, i) => { e21 = i ? x * 2 / 22 + e21 * 20 / 22 : x; return { time: t[i], value: e21 }; }).slice(21), col("--signal", "#3d2fa8"));
    line(c.map((_, i) => i < 43 ? null : { time: t[i], value: c.slice(i - 43, i + 1).reduce((a, b) => a + b, 0) / 44 }).filter(Boolean), col("--amber", "#b7791f"));
    chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, c.length - 130), to: c.length + 3 });
  } else el.innerHTML = `<p class="muted small">No candles for this share yet.</p>`;
  const k = d.company;
  $("#sw-co").innerHTML = k ? `<h3>The company</h3><table class="mini"><tbody>
      ${row("Size", k.market_cap_cr ? `₹${swN(k.market_cap_cr)} crore` : "–", esc(k.industry || ""))}
      ${row("PE", swN(k.pe, 1), k.pe_vs_sector ? `${k.pe_vs_sector.toFixed(2)} times its sector's` : "")}
      ${row("ROE / ROCE", `${swN(k.roe, 1)}% / ${swN(k.roce, 1)}%`, "Harsh asks for more than 20%")}
      ${row("Debt to equity", swN(k.debt, 2))}
      ${row("Promoters", k.promoter != null ? `${k.promoter}%` : "–")}
      ${row("Foreign funds", k.fii != null ? `${k.fii}%` : "–", k.fii_change != null ? `${fp(k.fii_change, 2)} in the last quarter` : "")}
      ${row("Indian funds", k.dii != null ? `${k.dii}%` : "–", k.dii_change != null ? `${fp(k.dii_change, 2)} in the last quarter` : "")}</tbody></table>
      <p class="small muted">From Dhan, read ${esc(madeAt(d.company_at))}.</p>` : `<p class="small muted">Company figures: only the F&amp;O shares have them in the app.</p>`;
}

/* ---------------- page: swing calls, paper only */
async function pageSwingFo() {
  stopPageTimer();
  const v = await api("/api/swing/account");
  if (state.page !== "swingfo") return;
  const s = v.sum, w = v.window, R = v.rules, X = R.exit, T = v.test, rec = R.record, days = Object.keys(v.days).sort().reverse(), last = days.length ? v.days[days[0]] : null;
  const buy = !w ? "–" : w.open ? `<span class="up">Open</span>` : "Closed";
  const when = !w ? "The list of expiries is not loaded yet" : w.open ? `for new buys until ${esc(dayLabel(w.until))} (${w.left} sessions to the expiry)` : `for new buys, opens again on ${w.next ? esc(dayLabel(w.next)) : "–"}`;
  const openRows = v.open.map((t) => `<tr><td><b>${esc(t.label)}</b><br><small class="muted">${esc((t.setups || []).join(", "))}</small></td><td>${esc(dayLabel(t.day))}<br><small class="muted">${swPlural(t.held, "session")} held</small></td><td class="r nw">${t.lots} × ${t.lot}</td>
      <td class="r">₹${t.entry.toFixed(2)}<br><small class="muted">${rupees(t.paid)}</small></td><td class="r">${t.now != null ? "₹" + t.now.toFixed(2) : "–"}<br><small>${fpc(t.pct, 0)}</small></td><td class="r ${t.open_pnl >= 0 ? "up" : "down"}">${rupees(t.open_pnl)}</td>
      <td class="small">₹${t.stop_at.toFixed(2)} or lower${t.trail_at ? `; now ₹${t.trail_at.toFixed(2)} after its best gain of ${fp(t.peak, 0)}` : ""}<br><span class="muted">${swPlural(t.to_go, "session")} to the expiry</span></td></tr>`).join("");
  const closed = v.closed.map((t) => `<tr><td><b>${esc(t.label)}</b><br><small class="muted">${esc((t.setups || []).join(", "))}</small></td><td>${esc(dayRange(t.day, t.exit_day))}</td><td class="r nw">${t.lots} × ${t.lot}</td><td class="r">₹${t.entry.toFixed(2)} → ₹${t.exit.toFixed(2)}</td><td class="r">${fpc(t.pct, 0)}</td><td class="r"><b class="${t.net >= 0 ? "up" : "down"}">${rupees(t.net)}</b></td><td class="small">${esc(t.reason)}</td></tr>`).join("");
  const steps = last && last.count ? `<ol class="sw-funnel">${v.steps.map(([k, l]) => `<li class="${last.count[k] ? "" : "nil"}"><b>${last.count[k] ?? 0}</b><span>${esc(l)}</span></li>`).join("")}</ol>` : "";
  const why = last && (last.names || []).length ? `<div class="table-wrap"><table class="sw-wide"><thead><tr><th>Share</th><th class="r">Score</th><th>Setup</th><th>Call</th><th class="r">One lot</th><th class="r">Spread</th><th>Result</th></tr></thead><tbody>${last.names.map((x) => `<tr><td><b>${esc(x.sym)}</b></td><td class="r">${swN(x.score)}</td><td class="small">${x.setups.map(esc).join(", ")}</td><td class="small">${esc(x.label || "–")}</td><td class="r">${x.one_lot ? rupees(x.one_lot) : "–"}</td><td class="r">${x.spread_pct != null ? x.spread_pct + "%" : "–"}</td><td class="small">${x.at === "done" ? `<span class="pill p-up">Bought, ${swPlural(x.lots, "lot")}</span>` : esc(x.why || "")}</td></tr>`).join("")}</tbody></table></div>` : "";
  const net = s.net + s.open_pnl;
  main.innerHTML = `<div class="toolbar"><div><h1 class="page-title">Swing calls</h1>
      <p class="lede" style="margin-bottom:0">Calls on strong F&amp;O shares, held for days. Once a day at ${esc(R.entry_at)} it looks at what is held, then buys. On paper only, in an account of its own with ${rupees(v.capital)}.</p></div></div>
    ${v.error ? `<p class="note"><span class="pill p-down">Problem</span> ${esc(v.error)} <span class="muted">(${esc(v.error_at || "")})</span></p>` : ""}
    ${v.on ? "" : `<p class="note"><span class="pill">Off</span> The account is switched off in rules/swing.json.</p>`}
    <div class="kpis kpi4" style="margin-top:16px">
      <div class="kpi"><b class="nw ${net > 0 ? "up" : net < 0 ? "down" : ""}">${rupees(net)}</b><span>so far: ${rupees(s.net)} booked, ${rupees(s.open_pnl)} open</span></div>
      <div class="kpi"><b>${v.open.length} of ${R.max_open}</b><span>calls held, ${rupees(s.out)} paid for them</span></div>
      <div class="kpi"><b>${s.closed ? Math.round(100 * s.won / s.closed) + "%" : "–"}</b><span>${s.closed ? `won, of ${swPlural(s.closed, "closed trade")}` : `no trade closed yet, first buys from ${esc(dayLabel(v.from))}`}</span></div>
      <div class="kpi"><b>${buy}</b><span>${when}</span></div></div>
    <h2>Held now</h2>
    ${openRows ? `<div class="table-wrap"><table class="sw-wide"><thead><tr><th>Call</th><th>Bought</th><th class="r">Lots</th><th class="r">Price</th><th class="r">Now</th><th class="r">Open</th><th>Sold at the next look if</th></tr></thead><tbody>${openRows}</tbody></table></div>` : `<p class="note">Nothing is held.</p>`}
    <h2>${last ? `The look of ${esc(dayLabel(days[0]))}, ${esc(last.at)}` : "From all F&amp;O shares to a trade"}</h2>
    ${last && last.missed ? `<p class="note"><span class="pill p-amber">Missed</span> ${esc(last.error)}. Nothing was bought that day.</p>` : ""}
    ${steps}${why}${last && !last.missed && !why ? `<p class="note">No strong F&amp;O share showed one of the three setups.</p>` : ""}
    <details class="fold" ${last ? "" : "open"}><summary>If the next session closed like ${esc(v.preview_day ? dayLabel(v.preview_day) : "the last one")}: ${swPlural(v.preview.length, "share")} would come through</summary>
      ${v.preview.length ? `<div class="table-wrap"><table class="sw-wide"><thead><tr><th>Share</th><th class="r">Score</th><th class="r">Price</th><th>Setup</th><th>What is going on</th></tr></thead><tbody>${v.preview.map((x) => `<tr><td><b>${esc(x.sym)}</b></td><td class="r">${swN(x.score)}</td><td class="r">${swPrice(x.close)}</td><td class="small">${x.setups.map(esc).join(", ")}</td><td class="small">${esc(x.words)}</td></tr>`).join("")}</tbody></table></div>` : `<p class="note">None.</p>`}</details>
    <h2>Closed</h2>
    ${closed ? `<div class="table-wrap"><table class="sw-wide"><thead><tr><th>Call</th><th>Held</th><th class="r">Lots</th><th class="r">Price</th><th class="r">Change</th><th class="r">After charges</th><th>Why sold</th></tr></thead><tbody>${closed}</tbody></table></div>` : `<p class="note">None yet.</p>`}
    <h2>The rule</h2>
    <ul class="sw-rule">
      <li><b>Which share:</b> among the strongest ${100 - R.min_score}% of the F&amp;O shares, with one of these today: ${R.setups.map((k) => esc(v.setup_names[k])).join("; ")}.</li>
      <li><b>Which call:</b> at the money, monthly expiry, ${R.sessions_left[0]} to ${R.sessions_left[1]} sessions left, spread up to ${R.max_spread_pct}%, one lot not above ${R.max_lot_pct}% of the account.</li>
      <li><b>How much:</b> about ${R.premium_pct}% of the account a trade, at least one lot; ${R.new_a_day} new a day, ${R.max_open} at most.</li>
      <li><b>When it is sold:</b> ${X.stop_pct}% down; half of a gain above ${X.trail_from_pct}% is gone; ${X.max_sessions} sessions; ${X.sessions_before_expiry} sessions before the expiry. Looked at once a day, so a sale can come below the line.</li>
      <li><b>No puts:</b> ${esc(v.puts.replace(/^No puts:\s*/, ""))}</li></ul>
    <h2>What the past says</h2>
    <p class="note">${esc(rec.what)}: <b>${rec.trades} trades, ${rec.win}% won, ${rupees(rec.each)} a trade, ${rupees(rec.a_year)} a year on ₹5 lakh</b>. By year, in thousands: ${Object.entries(rec.years).map(([y, x]) => `${y} ${x > 0 ? "+" : ""}${x}`).join(", ")}. The worst fall was <b class="down">${rupees(rec.worst_fall)}</b>.</p>
    <p class="note">${esc(rec.note)}</p>
    <p class="note"><b>The test:</b> ${T.state === "passed" ? `<span class="pill p-up">Passed</span>` : T.state === "failed" ? `<span class="pill p-down">Failed</span>` : `${T.closed} of ${T.next || T.looks[T.looks.length - 1]} closed trades`}. It is judged after ${T.looks.join(", ")} closed trades: money made after charges, and better than calls picked blind on the same days${v.luck && v.luck.n ? ` (now: ${fp(v.luck.ours, 1)} a trade against ${fp(v.luck.blind, 1)} blind)` : ""}. Until then the numbers of the rule stay as they are.</p>
    ${v.messages.length ? `<details class="fold"><summary>Messages</summary><ul class="small">${v.messages.map((m) => `<li>${esc(madeAt(m.ts))}: ${esc(m.text)}</li>`).join("")}</ul></details>` : ""}`;
  L.pageTimer = setTimeout(() => state.page === "swingfo" && pageSwingFo(), 60000);
}

Object.assign(PAGES, { swing: pageSwing, swingfo: pageSwingFo });

/* every open page: how many calls are held, and a corner card for a new buy or sell */
async function swBrief() {
  let b; try { b = await api("/api/swing/brief"); } catch (_) { return; }
  const el = $("#nav-swing"); if (el) el.textContent = b.open ? `${b.open} held` : "";
  const m = b.last, seen = LS.get("sw_msg", 0);
  if (!m || m.ts <= seen) return;
  LS.set("sw_msg", m.ts);
  if (Date.now() / 1000 - m.ts > 3600) return;
  const box = $("#alert-pops"); if (!box) return;
  const a = document.createElement("a");
  a.className = "alert-pop sev2"; a.href = "#/swingfo"; a.onclick = () => a.remove();
  a.innerHTML = `<b>Swing (paper)</b> ${esc(m.text.split(". ")[0].slice(0, 140))}`;
  box.prepend(a); setTimeout(() => a.remove(), 20000);
}
document.addEventListener("DOMContentLoaded", () => { swBrief(); setInterval(swBrief, 30000); });
