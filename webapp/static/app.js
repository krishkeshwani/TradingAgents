const $ = (s) => document.querySelector(s);
const el = (t, c) => { const e = document.createElement(t); if (c) e.className = c; return e; };

let selectedAnalysts = ["market", "fundamentals"];
let depth = 1;
let chart, candleSeries, sma50Series, sma200Series;
let currentReports = {};
let activeTab = null;

// pipeline step id -> label
const STEP_LABELS = {
  market: "Market / Technical", social: "Sentiment", news: "News & Macro",
  fundamentals: "Fundamentals", research: "Bull vs Bear", trader: "Trader",
  risk: "Risk & PM", final: "Final Decision",
};
// SSE stage key -> step id
const STAGE_MAP = {
  market_report: "market", sentiment_report: "social", news_report: "news",
  fundamentals_report: "fundamentals", research: "research", trader: "trader",
  risk: "risk", final: "final",
};
// stage key -> report tab id
const REPORT_TABS = [
  ["final", "Final Decision"], ["market", "Market"], ["fundamentals", "Fundamentals"],
  ["sentiment", "Sentiment"], ["news", "News"], ["research", "Debate"],
  ["trader", "Trader"], ["risk", "Risk"],
];

// ---------- init ----------
async function init() {
  $("#date").value = new Date().toISOString().slice(0, 10);
  const cfg = await fetch("/api/config").then(r => r.json()).catch(() => null);
  if (cfg) {
    $("#modelBadge").textContent = `${cfg.provider} · ${cfg.deep_model || "default"}`;
    const list = $("#analystList");
    list.innerHTML = "";
    cfg.analysts.forEach(a => {
      const on = selectedAnalysts.includes(a.key);
      const row = el("label", "analyst-row" + (on ? " on" : ""));
      row.innerHTML = `<input type="checkbox" ${on ? "checked" : ""} value="${a.key}"><span class="lab">${a.label}</span>`;
      row.querySelector("input").addEventListener("change", (e) => {
        const k = e.target.value;
        if (e.target.checked) { selectedAnalysts.push(k); row.classList.add("on"); }
        else { selectedAnalysts = selectedAnalysts.filter(x => x !== k); row.classList.remove("on"); }
      });
      list.appendChild(row);
    });
  }
  // telegram toggle
  const tg = $("#tgToggle");
  if (cfg && cfg.telegram) { tg.checked = true; }
  else { tg.checked = false; tg.disabled = true; $("#tgRow").classList.add("off"); $("#tgRow").title = "Set up Telegram: run set_telegram.py, then restart"; }
  $("#tgTest").addEventListener("click", async () => {
    $("#tgTest").textContent = "…";
    const r = await fetch("/api/telegram/test").then(x => x.json()).catch(() => ({ ok: false, detail: "error" }));
    $("#tgTest").textContent = "Test";
    toast(r.ok ? "✅ Telegram test sent — check your phone." : "Telegram: " + (r.detail || "failed"));
  });
  loadHistory();
  renderTape();
  setInterval(renderTape, 60000);
}

async function renderTape() {
  try {
    const q = await fetch("/api/quotes").then(r => r.json());
    if (!q || !q.length) return;
    const item = (x) => {
      const up = (x.chg_pct || 0) >= 0;
      const pct = x.chg_pct == null ? "" : `<span class="${up ? "up" : "down"}">${up ? "▲" : "▼"} ${Math.abs(x.chg_pct)}%</span>`;
      return `<span class="tape-item"><b>${x.sym}</b> ${x.last} ${pct}</span>`;
    };
    const html = q.map(item).join("");
    $("#tapeTrack").innerHTML = html + html; // duplicated for seamless marquee loop
  } catch (e) { /* tape optional */ }
}

// chips
$("#presetChips").addEventListener("click", (e) => {
  if (e.target.dataset.t) $("#ticker").value = e.target.dataset.t;
});
// depth seg
$("#depthSeg").addEventListener("click", (e) => {
  if (!e.target.dataset.d) return;
  depth = parseInt(e.target.dataset.d);
  document.querySelectorAll(".seg-btn").forEach(b => b.classList.toggle("active", b === e.target));
});
$("#ticker").addEventListener("keydown", (e) => { if (e.key === "Enter") run(); });
$("#runBtn").addEventListener("click", run);

let currentJobId = null;
$("#cancelBtn").addEventListener("click", async () => {
  if (!currentJobId) return;
  $("#cancelBtn").textContent = "Cancelling…"; $("#cancelBtn").disabled = true;
  $("#pipeStatus").textContent = "cancelling…";
  try { await fetch(`/api/cancel/${currentJobId}`, { method: "POST" }); } catch (e) {}
});

// ---------- run ----------
async function run() {
  const ticker = $("#ticker").value.trim().toUpperCase();
  if (!ticker) return toast("Enter a ticker first.");
  if (!selectedAnalysts.length) return toast("Pick at least one analyst.");

  $("#runBtn").disabled = true;
  $("#runBtn").textContent = "Running…";
  $("#heroEmpty").hidden = true;
  $("#heroResult").hidden = false;
  currentReports = {};
  $("#hTicker").textContent = ticker;
  $("#hCompany").textContent = "";
  $("#hMeta").textContent = `${$("#date").value} · ${selectedAnalysts.length} analysts · depth ${depth}`;
  setDecision("…", "na");
  $("#hPrice").textContent = "";
  buildPipeline();
  $("#pipelinePanel").hidden = false;
  $("#reportsPanel").hidden = true;
  loadChart(ticker);

  let res;
  try {
    res = await fetch("/api/analyze", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ticker, date: $("#date").value, analysts: selectedAnalysts, depth, telegram: $("#tgToggle").checked }),
    }).then(r => r.json());
  } catch (e) { return endRun("Network error."); }
  if (res.error) return endRun(res.error);

  $("#pipeStatus").textContent = "running…";
  currentJobId = res.job_id;
  $("#cancelBtn").hidden = false; $("#cancelBtn").disabled = false; $("#cancelBtn").textContent = "✕ Cancel";
  const es = new EventSource(`/api/stream/${res.job_id}`);
  es.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    if (ev.type === "stage") onStage(ev);
    else if (ev.type === "telegram") { if (!ev.ok) toast("Telegram alert failed: " + (ev.detail || "")); }
    else if (ev.type === "done") { es.close(); onDone(ev); }
    else if (ev.type === "error") { es.close(); endRun(ev.message); }
  };
  es.onerror = () => { es.close(); $("#runBtn").disabled = false; $("#runBtn").textContent = "Run analysis ▸"; };
}

function endRun(msg) {
  if (msg) { toast(msg); $("#pipeStatus").textContent = "stopped"; }
  $("#runBtn").disabled = false;
  $("#runBtn").textContent = "Run analysis ▸";
  currentJobId = null;
  $("#cancelBtn").hidden = true;
  $("#cancelBtn").disabled = false;
  $("#cancelBtn").textContent = "✕ Cancel";
}

// ---------- pipeline ----------
function pipelineOrder() {
  const order = ["market", "social", "news", "fundamentals"].filter(k => selectedAnalysts.includes(k));
  return [...order, "research", "trader", "risk", "final"];
}
function buildPipeline() {
  const p = $("#pipeline"); p.innerHTML = "";
  pipelineOrder().forEach((id, i) => {
    const s = el("div", "step" + (i === 0 ? " running" : ""));
    s.id = "step-" + id;
    s.innerHTML = `<span class="sdot"></span>${STEP_LABELS[id]}`;
    p.appendChild(s);
  });
}
function markStep(id) {
  const s = $("#step-" + id);
  if (s) { s.classList.remove("running"); s.classList.add("done"); }
  // light up next pending
  const order = pipelineOrder();
  const idx = order.indexOf(id);
  for (let j = idx + 1; j < order.length; j++) {
    const n = $("#step-" + order[j]);
    if (n && !n.classList.contains("done")) { n.classList.add("running"); break; }
  }
}

function onStage(ev) {
  const id = STAGE_MAP[ev.key];
  if (!id) return;
  markStep(id);
  // store report content
  if (id === "research") {
    currentReports.research = ev.content;
    currentReports.bull = ev.bull; currentReports.bear = ev.bear;
  } else if (id === "social") currentReports.sentiment = ev.content;
  else currentReports[id] = ev.content;
  renderTabs();
}

function onDone(ev) {
  const r = ev.result;
  currentReports = r.reports;
  if (r.company) $("#hCompany").textContent = r.company;
  setDecision(r.decision, (r.decision || "").toLowerCase());
  pipelineOrder().forEach(id => { const s = $("#step-" + id); if (s) { s.classList.remove("running"); s.classList.add("done"); } });
  $("#pipeStatus").textContent = "complete ✓";
  renderTabs(true);
  loadHistory();
  endRun(null);
  if (!document.hidden) {} // no-op
}

function setDecision(txt, cls) {
  const b = $("#decisionBadge");
  b.textContent = txt;
  b.className = "decision-badge " + (["buy", "sell", "hold"].includes(cls) ? cls : "na");
}

// ---------- reports ----------
function renderTabs(selectFinal) {
  const tabs = $("#tabs"); tabs.innerHTML = "";
  let firstWith = null;
  REPORT_TABS.forEach(([key, label]) => {
    const has = !!(currentReports[key] && currentReports[key].trim());
    const t = el("button", "tab" + (has ? "" : " disabled"));
    t.textContent = label;
    if (has && !firstWith) firstWith = key;
    if (has) t.addEventListener("click", () => showTab(key));
    t.id = "tab-" + key;
    tabs.appendChild(t);
  });
  $("#reportsPanel").hidden = false;
  const want = (selectFinal && currentReports.final) ? "final" : (activeTab && currentReports[activeTab] ? activeTab : firstWith);
  if (want) showTab(want);
}
function showTab(key) {
  activeTab = key;
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.id === "tab-" + key));
  let md = currentReports[key] || "";
  if (key === "research" && (currentReports.bull || currentReports.bear)) {
    md = `## 🧠 Research Manager verdict\n\n${currentReports.research || ""}\n\n---\n\n## 🐂 Bull case\n\n${currentReports.bull || "_n/a_"}\n\n---\n\n## 🐻 Bear case\n\n${currentReports.bear || "_n/a_"}`;
  }
  $("#reportBody").innerHTML = marked.parse(md || "_No content._");
}

// ---------- chart ----------
let volumeSeries, areaSeries, chartType = "candle";
let currentChartTicker = null, chartRange = "6mo", lastCandle = null;

document.querySelector("#chartToggle").addEventListener("click", (e) => {
  if (!e.target.dataset.ct) return;
  chartType = e.target.dataset.ct;
  document.querySelectorAll(".ctg").forEach(b => b.classList.toggle("active", b === e.target));
  applyChartType();
});
document.querySelector("#rangeSel").addEventListener("click", (e) => {
  if (!e.target.dataset.r) return;
  chartRange = e.target.dataset.r;
  document.querySelectorAll("#rangeSel button").forEach(b => b.classList.toggle("active", b === e.target));
  if (currentChartTicker) loadChart(currentChartTicker, chartRange);
});
function updateChartLegend(c) {
  const el = $("#chartLegend");
  if (!el) return;
  if (!c) { el.textContent = ""; return; }
  const up = c.close >= c.open;
  el.innerHTML = `<b>${currentChartTicker || ""}</b> &nbsp; O ${c.open} &nbsp; H ${c.high} &nbsp; L ${c.low} &nbsp; <b class="${up ? "up" : "down"}">C ${c.close}</b>`;
}
function applyChartType() {
  if (!chart) return;
  const candle = chartType === "candle";
  candleSeries.applyOptions({ visible: candle });
  areaSeries.applyOptions({ visible: !candle });
}

async function loadChart(ticker, range) {
  currentChartTicker = ticker;
  chartRange = range || "6mo";
  document.querySelectorAll("#rangeSel button").forEach(b => b.classList.toggle("active", b.dataset.r === chartRange));
  $("#chartPanel").hidden = false;
  if (!chart) {
    chart = LightweightCharts.createChart($("#chart"), {
      layout: { background: { color: "transparent" }, textColor: "#8a97ad", fontFamily: "JetBrains Mono, monospace" },
      grid: { vertLines: { color: "rgba(26,34,52,.55)" }, horzLines: { color: "rgba(26,34,52,.55)" } },
      rightPriceScale: { borderColor: "#212a3d", scaleMargins: { top: 0.08, bottom: 0.26 } },
      timeScale: { borderColor: "#212a3d" },
      crosshair: { mode: 1 },
      autoSize: true,
    });
    candleSeries = chart.addCandlestickSeries({
      upColor: "#16c784", downColor: "#ea3943", borderVisible: false,
      wickUpColor: "#16c784", wickDownColor: "#ea3943",
    });
    areaSeries = chart.addAreaSeries({
      lineColor: "#4c8dff", topColor: "rgba(76,141,255,.35)", bottomColor: "rgba(76,141,255,.02)",
      lineWidth: 2, priceLineVisible: false, visible: false,
    });
    sma50Series = chart.addLineSeries({ color: "#4c8dff", lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
    sma200Series = chart.addLineSeries({ color: "#f3b32b", lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
    volumeSeries = chart.addHistogramSeries({ priceFormat: { type: "volume" }, priceScaleId: "vol" });
    chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.84, bottom: 0 } });
    chart.subscribeCrosshairMove((param) => {
      const c = (param && param.seriesData) ? param.seriesData.get(candleSeries) : null;
      updateChartLegend(c || lastCandle);
    });
  }
  [candleSeries, areaSeries, sma50Series, sma200Series, volumeSeries].forEach(s => s.setData([]));
  $("#statTiles").hidden = true;
  try {
    const d = await fetch(`/api/price/${encodeURIComponent(ticker)}?range=${chartRange}`).then(r => r.json());
    if (!d.candles || !d.candles.length) return;
    candleSeries.setData(d.candles);
    areaSeries.setData(d.candles.map(c => ({ time: c.time, value: c.close })));
    sma50Series.setData(sma(d.candles, 50));
    sma200Series.setData(sma(d.candles, 200));
    volumeSeries.setData(d.candles.map(c => ({
      time: c.time, value: c.volume,
      color: c.close >= c.open ? "rgba(22,199,132,.4)" : "rgba(234,57,67,.4)",
    })));
    applyChartType();
    chart.timeScale().fitContent();
    lastCandle = d.candles[d.candles.length - 1];
    updateChartLegend(lastCandle);
    const cur = d.currency ? ` ${d.currency}` : "";
    $("#hPrice").textContent = `Last ${lastCandle.close}${cur}`;
    if (d.name && !$("#hCompany").textContent) $("#hCompany").textContent = d.name;
    renderStatTiles(d.stats || {}, d.currency);
  } catch (e) { /* chart optional */ }
}

function renderStatTiles(s, cur) {
  cur = cur ? " " + cur : "";
  const tiles = [];
  if (s.last != null) {
    const up = (s.day_chg_pct || 0) >= 0;
    const chg = s.day_chg_pct != null ? `${up ? "+" : ""}${s.day_chg_pct}%` : "";
    const abs = s.day_chg != null ? `${up ? "+" : ""}${s.day_chg}` : "";
    tiles.push(`<div class="tile"><div class="t-label">Last Price</div>
      <div class="t-val">${s.last}${cur}</div>
      <div class="t-sub ${up ? "up" : "down"}">${up ? "▲" : "▼"} ${abs} (${chg})</div></div>`);
  }
  if (s.w52_low != null && s.w52_high != null && s.last != null && s.w52_high > s.w52_low) {
    const pos = Math.max(0, Math.min(100, (s.last - s.w52_low) / (s.w52_high - s.w52_low) * 100));
    tiles.push(`<div class="tile"><div class="t-label">52-Week Range</div>
      <div class="range-bar"><span class="mk" style="left:${pos}%"></span></div>
      <div class="range-ends"><span>${s.w52_low}</span><span>${s.w52_high}</span></div></div>`);
  }
  const add = (label, val, sub) => { if (val != null && val !== "") tiles.push(`<div class="tile"><div class="t-label">${label}</div><div class="t-val">${val}</div>${sub ? `<div class="t-sub">${sub}</div>` : ""}</div>`); };
  add("Market Cap", fmtMoney(s.market_cap));
  add("P/E (TTM)", s.pe != null ? (+s.pe).toFixed(1) : null, s.forward_pe != null ? `Fwd ${(+s.forward_pe).toFixed(1)}` : "");
  add("Beta", s.beta != null ? (+s.beta).toFixed(2) : null);
  add("Volume", s.volume != null ? fmtMoney(s.volume).replace("$", "") : null);
  $("#statTiles").innerHTML = tiles.join("");
  $("#statTiles").hidden = !tiles.length;
}
function sma(candles, n) {
  const out = [];
  for (let i = n - 1; i < candles.length; i++) {
    let s = 0; for (let j = i - n + 1; j <= i; j++) s += candles[j].close;
    out.push({ time: candles[i].time, value: +(s / n).toFixed(2) });
  }
  return out;
}

// ---------- history ----------
async function loadHistory() {
  const items = await fetch("/api/history").then(r => r.json()).catch(() => []);
  const h = $("#history"); h.innerHTML = "";
  items.forEach(it => {
    const row = el("div", "hist-item");
    const cls = (it.decision || "").toLowerCase();
    const color = cls === "buy" ? "var(--green)" : cls === "sell" ? "var(--red)" : "var(--amber)";
    row.innerHTML = `<div><div class="hist-tk">${it.ticker}</div>
      <div class="hist-meta">${it.date} · ${(it.created || "").slice(5, 16).replace("T", " ")}</div></div>
      <span class="hist-badge" style="color:${color};background:${color}22">${it.decision || "—"}</span>`;
    row.addEventListener("click", () => loadRun(it.id));
    h.appendChild(row);
  });
}
async function loadRun(id) {
  const r = await fetch(`/api/run/${id}`).then(x => x.json()).catch(() => null);
  if (!r) return;
  $("#heroEmpty").hidden = true; $("#heroResult").hidden = false;
  $("#hTicker").textContent = r.ticker;
  $("#hCompany").textContent = r.company || "";
  $("#hMeta").textContent = `${r.date} · ${(r.analysts || []).length} analysts · depth ${r.depth} · ${(r.created || "").slice(0, 16).replace("T", " ")}`;
  setDecision(r.decision, (r.decision || "").toLowerCase());
  currentReports = r.reports; activeTab = null;
  $("#pipelinePanel").hidden = true;
  renderTabs(true);
  loadChart(r.ticker);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

// ---------- mode switch + compare ----------
let cmpChart, cmpA_series, cmpB_series;

document.querySelector(".mode-switch").addEventListener("click", (e) => {
  if (e.target.dataset.mode) setMode(e.target.dataset.mode);
});
function setMode(mode) {
  const single = mode === "single", compare = mode === "compare", backtest = mode === "backtest";
  document.querySelectorAll(".mode-btn").forEach(b => b.classList.toggle("active", b.dataset.mode === mode));
  $("#singleControls").hidden = !single;
  $("#compareControls").hidden = !compare;
  $("#backtestControls").hidden = !backtest;
  $("#compareView").hidden = !compare;
  $("#backtestView").hidden = !backtest;
  if (single) {
    $("#hero").hidden = false;
    if (currentReports && Object.keys(currentReports).length) $("#reportsPanel").hidden = false;
    if ($("#chart").querySelector("canvas")) $("#chartPanel").hidden = false;
    if ($("#statTiles").innerHTML.trim()) $("#statTiles").hidden = false;
  } else {
    ["hero", "statTiles", "pipelinePanel", "chartPanel", "reportsPanel"].forEach(id => $("#" + id).hidden = true);
  }
}

$("#compareBtn").addEventListener("click", runCompare);
["cmpA", "cmpB"].forEach(id => $("#" + id).addEventListener("keydown", e => { if (e.key === "Enter") runCompare(); }));

async function runCompare() {
  const a = $("#cmpA").value.trim().toUpperCase();
  const b = $("#cmpB").value.trim().toUpperCase();
  if (!a || !b) return toast("Enter both tickers to compare.");
  $("#compareBtn").disabled = true; $("#compareBtn").textContent = "Comparing…";
  try {
    const d = await fetch(`/api/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`).then(r => r.json());
    renderCompare(d);
  } catch (e) { toast("Compare failed."); }
  $("#compareBtn").disabled = false; $("#compareBtn").textContent = "Compare ▸";
}

const fmtMoney = v => v == null ? "—" : (Math.abs(v) >= 1e12 ? "$" + (v / 1e12).toFixed(2) + "T"
  : Math.abs(v) >= 1e9 ? "$" + (v / 1e9).toFixed(2) + "B"
  : Math.abs(v) >= 1e6 ? "$" + (v / 1e6).toFixed(2) + "M" : "$" + (+v).toFixed(0));
const fmtNum = v => v == null ? "—" : (+v).toFixed(2);
const fmtPct = v => v == null ? "—" : ((+v) * 100).toFixed(2) + "%";
const fmtRet = v => v == null ? "—" : (v > 0 ? "+" : "") + (+v).toFixed(1) + "%";
// yfinance (>=1.6) returns dividendYield already as a percentage, not a fraction.
const fmtYield = v => v == null ? "—" : (+v).toFixed(2) + "%";

const CMP_ROWS = [
  { l: "1-Year return", k: "ret_1y", f: fmtRet, b: "high" },
  { l: "Price", k: "price", f: fmtNum, b: null },
  { l: "Market cap", k: "market_cap", f: fmtMoney, b: null },
  { l: "P/E (TTM)", k: "pe", f: fmtNum, b: "low+" },
  { l: "Forward P/E", k: "forward_pe", f: fmtNum, b: "low+" },
  { l: "PEG ratio", k: "peg", f: fmtNum, b: "low+" },
  { l: "Price / Book", k: "pb", f: fmtNum, b: "low+" },
  { l: "Beta (volatility)", k: "beta", f: fmtNum, b: "low+" },
  { l: "Profit margin", k: "profit_margin", f: fmtPct, b: "high" },
  { l: "Revenue growth", k: "rev_growth", f: fmtPct, b: "high" },
  { l: "Dividend yield", k: "div_yield", f: fmtYield, b: "high" },
];

function renderCompare(d) {
  const A = d.a, B = d.b;
  if (A.error || !A.series || !A.series.length) return toast(`No data for ${A.ticker}.`);
  if (B.error || !B.series || !B.series.length) return toast(`No data for ${B.ticker}.`);
  $("#cmpEmpty").hidden = true; $("#cmpResult").hidden = false;

  // badges
  const badge = (s, cls) => {
    const up = (s.ret_1y || 0) >= 0;
    return `<div class="cmp-badge ${cls}">
      <div class="cb-tk">${s.ticker}</div>
      <div class="cb-name">${s.name || ""}</div>
      <div class="cb-ret ${up ? "up" : "down"}">${fmtRet(s.ret_1y)} <span class="cb-sub">1Y</span></div>
      <div class="cb-sub">${s.stats.price != null ? s.stats.price + " " + (s.currency || "") : ""}</div>
    </div>`;
  };
  $("#cmpBadges").innerHTML = badge(A, "a") + badge(B, "b");

  // chart (rebased to 100)
  if (!cmpChart) {
    cmpChart = LightweightCharts.createChart($("#cmpChart"), {
      layout: { background: { color: "transparent" }, textColor: "#8a97ad" },
      grid: { vertLines: { color: "#1a2234" }, horzLines: { color: "#1a2234" } },
      rightPriceScale: { borderColor: "#212a3d" }, timeScale: { borderColor: "#212a3d" },
      crosshair: { mode: 1 }, autoSize: true,
    });
    cmpA_series = cmpChart.addLineSeries({ color: "#4c8dff", lineWidth: 2, title: A.ticker });
    cmpB_series = cmpChart.addLineSeries({ color: "#f3b32b", lineWidth: 2, title: B.ticker });
  }
  const norm = s => { const base = s[0].close; return s.map(p => ({ time: p.time, value: +(p.close / base * 100).toFixed(2) })); };
  cmpA_series.applyOptions({ title: A.ticker }); cmpB_series.applyOptions({ title: B.ticker });
  cmpA_series.setData(norm(A.series)); cmpB_series.setData(norm(B.series));
  cmpChart.timeScale().fitContent();
  renderRadar(A, B);

  // table
  const sa = { ...A.stats, ret_1y: A.ret_1y }, sb = { ...B.stats, ret_1y: B.ret_1y };
  let rows = "";
  CMP_ROWS.forEach(r => {
    const va = sa[r.k], vb = sb[r.k];
    let aw = "", bw = "";
    if (r.b && va != null && vb != null) {
      const lowBetter = r.b.startsWith("low");
      const positiveOnly = r.b.endsWith("+");
      const ok = !positiveOnly || (va > 0 && vb > 0);
      if (ok && va !== vb) {
        const aWins = lowBetter ? va < vb : va > vb;
        if (aWins) aw = "win"; else bw = "win";
      }
    }
    rows += `<tr><td>${r.l}</td><td class="${aw}">${r.f(va)}</td><td class="${bw}">${r.f(vb)}</td></tr>`;
  });
  $("#cmpTable").innerHTML = `<table class="cmp-table">
    <thead><tr><th>Metric</th><th class="a-col">${A.ticker}</th><th class="b-col">${B.ticker}</th></tr></thead>
    <tbody>${rows}</tbody></table>
    <div class="note" style="margin-top:10px">Green = more favorable on that metric (lower valuation/volatility, higher growth/margin/return). Not advice.</div>`;
}

let radarChart;
function renderRadar(A, B) {
  const sa = { ...A.stats, ret_1y: A.ret_1y }, sb = { ...B.stats, ret_1y: B.ret_1y };
  // axes transformed so higher score = stronger; each axis = relative share between the two
  const axes = [
    { name: "Momentum", a: sa.ret_1y, b: sb.ret_1y, higher: true },
    { name: "Value", a: sa.pe, b: sb.pe, higher: false },
    { name: "Growth", a: sa.rev_growth, b: sb.rev_growth, higher: true },
    { name: "Margin", a: sa.profit_margin, b: sb.profit_margin, higher: true },
    { name: "Stability", a: sa.beta, b: sb.beta, higher: false },
    { name: "Size", a: sa.market_cap, b: sb.market_cap, higher: true },
  ];
  const indicator = [], av = [], bv = [];
  axes.forEach(ax => {
    indicator.push({ name: ax.name, max: 100 });
    let a = ax.a, b = ax.b;
    if (a == null || b == null) { av.push(50); bv.push(50); return; }
    if (!ax.higher) { a = a > 0 ? 1 / a : 0; b = b > 0 ? 1 / b : 0; }
    const min = Math.min(a, b, 0), aa = a - min, bb = b - min, tot = aa + bb;
    av.push(tot ? Math.round(aa / tot * 100) : 50);
    bv.push(tot ? Math.round(bb / tot * 100) : 50);
  });
  if (!radarChart) radarChart = echarts.init($("#cmpRadar"));
  radarChart.setOption({
    textStyle: { fontFamily: "Inter, sans-serif" },
    tooltip: {},
    legend: { data: [A.ticker, B.ticker], textStyle: { color: "#8a97ad" }, top: 2 },
    radar: {
      indicator, splitNumber: 4, radius: "66%",
      axisName: { color: "#c3ccda", fontSize: 12, fontWeight: 600 },
      splitLine: { lineStyle: { color: "rgba(43,54,80,.7)" } },
      splitArea: { areaStyle: { color: ["rgba(18,24,38,.35)", "rgba(10,14,23,.35)"] } },
      axisLine: { lineStyle: { color: "rgba(43,54,80,.7)" } },
    },
    series: [{
      type: "radar", symbolSize: 5,
      data: [
        { value: av, name: A.ticker, areaStyle: { color: "rgba(76,141,255,.28)" }, lineStyle: { color: "#4c8dff", width: 2 }, itemStyle: { color: "#4c8dff" } },
        { value: bv, name: B.ticker, areaStyle: { color: "rgba(243,179,43,.22)" }, lineStyle: { color: "#f3b32b", width: 2 }, itemStyle: { color: "#f3b32b" } },
      ],
    }],
  });
}
window.addEventListener("resize", () => { if (radarChart) radarChart.resize(); });

// ---------- toast ----------
let toastTimer;
function toast(msg) {
  if (!msg) return;
  const t = $("#toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.hidden = true, 6000);
}

// ---------- backtest ----------
let btChart, btStratSeries, btBhSeries;
const STRAT_NAMES = { sma: "SMA crossover", rsi: "RSI mean-reversion", buyhold: "Buy & hold" };

$("#btStrategy").addEventListener("change", () => {
  const s = $("#btStrategy").value;
  $("#btParamsSma").hidden = s !== "sma";
  $("#btParamsRsi").hidden = s !== "rsi";
});
$("#btPresets").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b || !b.dataset.s) return;
  $("#btStrategy").value = b.dataset.s;
  $("#btStrategy").dispatchEvent(new Event("change"));
  const map = { fast: "btFast", slow: "btSlow", period: "btPeriod", low: "btLow", high: "btHigh" };
  (b.dataset.p || "").split(",").forEach(pair => {
    const [k, v] = pair.split(":");
    if (map[k] && v && $("#" + map[k])) $("#" + map[k]).value = v;
  });
});
document.querySelector("#backtestControls .chips").addEventListener("click", (e) => {
  if (e.target.dataset.t) $("#btTicker").value = e.target.dataset.t;
});
$("#btTicker").addEventListener("keydown", e => { if (e.key === "Enter") runBacktest(); });
$("#btRun").addEventListener("click", runBacktest);

function btDefaults() {
  const t = new Date();
  $("#btEnd").value = t.toISOString().slice(0, 10);
  const s = new Date(); s.setFullYear(s.getFullYear() - 2);
  $("#btStart").value = s.toISOString().slice(0, 10);
}

async function runBacktest() {
  const ticker = $("#btTicker").value.trim().toUpperCase();
  if (!ticker) return toast("Enter a ticker to backtest.");
  const strategy = $("#btStrategy").value;
  const params = {};
  if (strategy === "sma") { params.fast = +$("#btFast").value; params.slow = +$("#btSlow").value; }
  if (strategy === "rsi") { params.period = +$("#btPeriod").value; params.low = +$("#btLow").value; params.high = +$("#btHigh").value; }
  const body = {
    ticker, strategy, params,
    start: $("#btStart").value || undefined, end: $("#btEnd").value || undefined,
    cash: +$("#btCash").value || 10000,
  };
  $("#btRun").disabled = true; $("#btRun").textContent = "Running…";
  try {
    const d = await fetch("/api/backtest", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    }).then(r => r.json());
    if (d.error) toast("Backtest: " + d.error);
    else renderBacktest(d);
  } catch (e) { toast("Backtest failed — is the dashboard running?"); }
  $("#btRun").disabled = false; $("#btRun").textContent = "Run backtest ▸";
}

function renderBacktest(d) {
  $("#btEmpty").hidden = true; $("#btResult").hidden = false;
  const m = d.metrics || {};
  const ret = m.total_return_pct, bh = m.buyhold_return_pct;
  const beat = (ret || 0) >= (bh || 0);
  $("#btTitle").textContent = `${d.ticker} · ${STRAT_NAMES[d.strategy] || d.strategy}`;
  $("#btMeta").textContent = `${d.first} → ${d.last} · ${d.bars} bars · data: ${d.source || "?"}`;
  const v = $("#btVerdict");
  v.textContent = (ret >= 0 ? "+" : "") + ret + "%";
  v.className = "decision-badge " + (ret >= 0 ? "buy" : "sell");
  $("#btVerdictSub").textContent = beat ? "beats buy & hold ✓" : "lags buy & hold";
  const pct = x => x == null ? "—" : (x >= 0 ? "+" : "") + x + "%";
  const tile = (label, val, cls) => `<div class="tile"><div class="t-label">${label}</div><div class="t-val ${cls || ""}">${val}</div></div>`;
  $("#btTiles").innerHTML =
    tile("Strategy return", pct(ret), ret >= 0 ? "up" : "down") +
    tile("Buy & hold", pct(bh), bh >= 0 ? "up" : "down") +
    tile("Final value", m.final_value != null ? "$" + Number(m.final_value).toLocaleString() : "—") +
    tile("Trades", m.num_trades ?? "—") +
    tile("Win rate", m.win_rate_pct == null ? "—" : m.win_rate_pct + "%") +
    tile("Max drawdown", m.max_drawdown_pct == null ? "—" : "-" + m.max_drawdown_pct + "%", "down") +
    tile("Sharpe", m.sharpe == null ? "—" : m.sharpe);
  if (!btChart) {
    btChart = LightweightCharts.createChart($("#btChart"), {
      layout: { background: { color: "transparent" }, textColor: "#8a97ad", fontFamily: "JetBrains Mono, monospace" },
      grid: { vertLines: { color: "rgba(26,34,52,.55)" }, horzLines: { color: "rgba(26,34,52,.55)" } },
      rightPriceScale: { borderColor: "#212a3d" }, timeScale: { borderColor: "#212a3d" },
      crosshair: { mode: 1 }, autoSize: true,
    });
    btStratSeries = btChart.addLineSeries({ color: "#4c8dff", lineWidth: 2, title: "strategy" });
    btBhSeries = btChart.addLineSeries({ color: "#f3b32b", lineWidth: 2, lineStyle: 2, title: "buy&hold" });
  }
  btStratSeries.setData((d.equity || []).filter(p => p.time));
  btBhSeries.setData((d.buyhold || []).filter(p => p.time));
  // trade markers: buy (▲ green) at entry, sell (▼ red) at exit
  const markers = [];
  (d.trades || []).forEach(t => {
    if (t.open) markers.push({ time: t.open, position: "belowBar", color: "#16c784", shape: "arrowUp", text: "B" });
    if (t.close) markers.push({ time: t.close, position: "aboveBar", color: "#ea3943", shape: "arrowDown", text: "S" });
  });
  markers.sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0));
  try { btStratSeries.setMarkers(markers); } catch (e) { /* markers optional */ }
  btChart.timeScale().fitContent();
}

btDefaults();
init();
