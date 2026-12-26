"""TradingAgents web dashboard.

A local finance interface for the TradingAgents bot. Run it, then open the URL
it prints — on this PC or from your phone on the same Wi-Fi via the LAN IP.

    cd C:\\Users\\krish\\TradingAgents
    .\\venv\\Scripts\\python.exe webapp\\app.py

Your API key never reaches the browser — it stays server-side in .env.
"""
from __future__ import annotations

import io
import json
import os
import socket
import threading
import time
import uuid
from contextlib import redirect_stdout, redirect_stderr
from datetime import date as _date, datetime, timedelta
from pathlib import Path

# Force UTF-8 so ₹/em-dashes in reports never crash the process on Windows.
import sys
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from flask import Flask, Response, jsonify, request, send_from_directory

# Load .env so TELEGRAM_* / provider vars are available immediately (before any
# analysis imports the tradingagents package, which also loads it).
try:
    from dotenv import load_dotenv, find_dotenv
    load_dotenv(find_dotenv(usecwd=True))
except Exception:
    pass

import os

import tg_notify

HERE = Path(__file__).parent
RUNS_DIR = HERE / "runs"
RUNS_DIR.mkdir(exist_ok=True)

# OpenBB data micro-service (separate process / isolated venv). The dashboard
# tries it first for price + fundamentals and falls back to yfinance if it is
# down or errors, so the dashboard keeps working with or without it.
OPENBB_URL = os.environ.get("OPENBB_SERVICE_URL", "http://127.0.0.1:6901")
OPENBB_TIMEOUT = 8  # seconds; short so a dead service never hangs the UI

app = Flask(__name__, static_folder=str(HERE / "static"), static_url_path="")

ALL_ANALYSTS = ["market", "social", "news", "fundamentals"]
ANALYST_LABELS = {
    "market": "Market / Technical",
    "social": "Sentiment",
    "news": "News & Macro",
    "fundamentals": "Fundamentals",
}

# ---- job registry (single-worker: one analysis at a time) -------------------
_jobs: dict[str, dict] = {}
_lock = threading.Lock()
_busy = threading.Lock()

# Auto-stop a run after this many seconds (overloaded model / stuck retries).
RUN_TIMEOUT_S = int(os.environ.get("TRADINGAGENTS_RUN_TIMEOUT", "480"))


class RunCancelled(Exception):
    """Raised to stop a run early — user pressed Cancel, or it hit the timeout."""


def _emit(job: dict, etype: str, **data):
    job["events"].append({"type": etype, "t": time.time(), **data})


def _lan_ip() -> str:
    """Best-effort primary LAN IP of this machine."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def _detect_asset_type(ticker: str) -> str:
    return "crypto" if ticker.upper().endswith("-USD") else "stock"


def is_non_equity(ticker: str) -> bool:
    """True for FX (*=X), common futures (GC=F, CL=F, SI=F, ...) and crypto
    (*-USD). The fundamentals analyst is equity-only, so we skip it for these
    instruments — technical + macro carry the call."""
    t = (ticker or "").upper()
    return t.endswith("=X") or t.endswith("=F") or t.endswith("-USD")


def _range_to_start(rng: str) -> str:
    """Map a chart range (1mo/3mo/.../5y) to an ISO start date for OpenBB."""
    days = {"1mo": 35, "3mo": 100, "6mo": 190, "1y": 370, "2y": 740, "5y": 1850}
    return (_date.today() - timedelta(days=days.get(rng, 190))).isoformat()


def _openbb_candles(ticker: str, start: str | None = None, end: str | None = None,
                    timeout: int = OPENBB_TIMEOUT):
    """Fetch OHLCV candles from the OpenBB service. Returns a list of candle
    dicts, or None if the service is down / errored (caller then falls back)."""
    try:
        import requests
        asset = "forex" if ticker.upper().endswith("=X") else "equity"
        params = {"symbol": ticker, "asset": asset}
        if start:
            params["start"] = start
        if end:
            params["end"] = end
        r = requests.get(f"{OPENBB_URL}/price", params=params, timeout=timeout)
        d = r.json()
        if isinstance(d, dict) and d.get("candles"):
            return d["candles"]
    except Exception:
        pass
    return None


def _fetch_candles(ticker: str, start: str | None = None, end: str | None = None):
    """Unified price fetch for charts + backtests: OpenBB first, yfinance
    fallback. Returns (candles, source). Candles: [{time,open,high,low,close,volume}]."""
    ob = _openbb_candles(ticker, start=start, end=end)
    if ob:
        return ob, "openbb"
    try:
        import yfinance as yf
        kw = {}
        if start:
            kw["start"] = start
        if end:
            kw["end"] = end
        if not kw:
            kw["period"] = "2y"
        hist = yf.Ticker(ticker).history(**kw)
        out = []
        for idx, row in hist.iterrows():
            try:
                out.append({
                    "time": idx.strftime("%Y-%m-%d"),
                    "open": float(row["Open"]), "high": float(row["High"]),
                    "low": float(row["Low"]), "close": float(row["Close"]),
                    "volume": int(row["Volume"]) if row["Volume"] == row["Volume"] else 0,
                })
            except Exception:
                continue
        return out, "yfinance"
    except Exception:
        return [], "yfinance"


def _run_job(job: dict):
    """Worker: stream the TradingAgents graph, emitting a stage event per agent."""
    ticker = job["ticker"]
    date = job["date"]
    analysts = job["analysts"]
    depth = job["depth"]

    with _busy:
        job["status"] = "running"
        _emit(job, "status", status="running")
        try:
            from tradingagents.default_config import DEFAULT_CONFIG
            from tradingagents.graph.trading_graph import TradingAgentsGraph

            config = DEFAULT_CONFIG.copy()
            config["max_debate_rounds"] = depth
            config["max_risk_discuss_rounds"] = depth

            # Medium + Deep runs (depth >= 2) can tap Alpha Vantage for richer
            # fundamentals + news when a key is configured. AV free tier is ~25
            # req/day & 1 req/sec, so ONLY fundamentals + news use it — never
            # price / technical — and as a fallback CHAIN ("alpha_vantage,yfinance")
            # so an AV error or rate-limit automatically degrades to yfinance
            # instead of crashing the run. Shallow stays fully on yfinance.
            # NOTE: DEFAULT_CONFIG.copy() is shallow — copy the nested dict so we
            # never mutate the shared default.
            if depth >= 2 and os.environ.get("ALPHA_VANTAGE_API_KEY"):
                dv = dict(config.get("data_vendors") or {})
                dv["fundamental_data"] = "alpha_vantage,yfinance"
                dv["news_data"] = "alpha_vantage,yfinance"
                dv["core_stock_apis"] = "yfinance"
                dv["technical_indicators"] = "yfinance"
                config["data_vendors"] = dv

            ta = TradingAgentsGraph(selected_analysts=analysts, debug=True, config=config)
            asset_type = _detect_asset_type(ticker)

            past_context = ta.memory_log.get_past_context(ticker)
            instrument_context = ta.resolve_instrument_context(ticker, asset_type)
            init_state = ta.propagator.create_initial_state(
                ticker, date, asset_type=asset_type,
                past_context=past_context, instrument_context=instrument_context,
            )
            args = ta.propagator.get_graph_args()

            # Analyst report fields, in pipeline order.
            stage_defs = [
                ("market_report", "Market / Technical Analyst"),
                ("sentiment_report", "Sentiment Analyst"),
                ("news_report", "News & Macro Analyst"),
                ("fundamentals_report", "Fundamentals Analyst"),
            ]

            final_state: dict = {}
            seen: set[str] = set()
            _start_ts = time.time()

            # swallow the framework's heavy debug printing (keep the server log clean)
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                for chunk in ta.graph.stream(init_state, **args):
                    if job.get("cancel"):
                        raise RunCancelled("Analysis cancelled.")
                    if time.time() - _start_ts > RUN_TIMEOUT_S:
                        raise RunCancelled(
                            f"Timed out after {RUN_TIMEOUT_S // 60} min — the model may be "
                            f"overloaded. Try again, or use Shallow/Medium depth.")
                    final_state.update(chunk)

                    for key, label in stage_defs:
                        if key not in seen and final_state.get(key):
                            seen.add(key)
                            _emit(job, "stage", key=key, label=label,
                                  content=final_state[key])

                    ids = final_state.get("investment_debate_state") or {}
                    if "research" not in seen and ids.get("judge_decision"):
                        seen.add("research")
                        _emit(job, "stage", key="research",
                              label="Research Manager (Bull vs Bear)",
                              content=ids["judge_decision"],
                              bull=ids.get("bull_history", ""),
                              bear=ids.get("bear_history", ""))

                    if "trader" not in seen and final_state.get("trader_investment_plan"):
                        seen.add("trader")
                        _emit(job, "stage", key="trader", label="Trader",
                              content=final_state["trader_investment_plan"])

                    rds = final_state.get("risk_debate_state") or {}
                    if "risk" not in seen and rds.get("judge_decision"):
                        seen.add("risk")
                        _emit(job, "stage", key="risk",
                              label="Risk Management / Portfolio Manager",
                              content=rds["judge_decision"],
                              aggressive=rds.get("aggressive_history", ""),
                              conservative=rds.get("conservative_history", ""),
                              neutral=rds.get("neutral_history", ""))

                    if "final" not in seen and final_state.get("final_trade_decision"):
                        seen.add("final")
                        _emit(job, "stage", key="final", label="Final Decision",
                              content=final_state["final_trade_decision"])

            # Side effects: keep the decision log / reflection working like propagate().
            ta.curr_state = final_state
            try:
                ta._log_state(date, final_state)
            except Exception:
                pass
            try:
                ta.memory_log.store_decision(
                    ticker=ticker, trade_date=date,
                    final_trade_decision=final_state.get("final_trade_decision", ""),
                )
            except Exception:
                pass

            decision = ta.process_signal(final_state.get("final_trade_decision", ""))

            result = {
                "id": job["id"],
                "ticker": ticker,
                "company": instrument_context.get("company_name") if isinstance(instrument_context, dict) else None,
                "date": date,
                "analysts": analysts,
                "depth": depth,
                "decision": (decision or "").strip().upper() or "N/A",
                "created": job["created"],
                "reports": {
                    "market": final_state.get("market_report", ""),
                    "sentiment": final_state.get("sentiment_report", ""),
                    "news": final_state.get("news_report", ""),
                    "fundamentals": final_state.get("fundamentals_report", ""),
                    "research": (final_state.get("investment_debate_state") or {}).get("judge_decision", ""),
                    "bull": (final_state.get("investment_debate_state") or {}).get("bull_history", ""),
                    "bear": (final_state.get("investment_debate_state") or {}).get("bear_history", ""),
                    "trader": final_state.get("trader_investment_plan", ""),
                    "risk": (final_state.get("risk_debate_state") or {}).get("judge_decision", ""),
                    "final": final_state.get("final_trade_decision", ""),
                },
            }
            job["result"] = result
            # Persist to history.
            try:
                (RUNS_DIR / f"{job['id']}.json").write_text(
                    json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass

            # Telegram alert (dashboard -> your phone / JARVIS bot channel)
            if job.get("telegram") and tg_notify.is_configured():
                emoji = {"BUY": "🟢", "SELL": "🔴", "HOLD": "🟡"}.get(result["decision"], "⚪")
                final = (result["reports"].get("final") or "").strip()
                snippet = final[:600] + ("…" if len(final) > 600 else "")
                text = (f"{emoji} {result['ticker']} — {result['decision']}\n"
                        f"{result.get('company') or ''}\n"
                        f"{result['date']} · {len(result['analysts'])} analysts\n\n"
                        f"{snippet}\n\n— TradingAgents desk")
                ok, detail = tg_notify.send_telegram(text)
                _emit(job, "telegram", ok=ok, detail=detail)

            job["status"] = "done"
            _emit(job, "done", decision=result["decision"], result=result)
        except RunCancelled as exc:
            job["status"] = "cancelled"
            job["error"] = str(exc)
            _emit(job, "error", message=str(exc))
        except Exception as exc:  # noqa: BLE001
            import traceback
            job["status"] = "error"
            job["error"] = str(exc)
            msg = str(exc)
            if "RESOURCE_EXHAUSTED" in msg or "429" in msg:
                friendly = ("Gemini free-tier limit hit. Wait a minute and retry, "
                            "or run fewer analysts / lower depth.")
            else:
                friendly = msg.splitlines()[0] if msg else "Unknown error"
            _emit(job, "error", message=friendly, detail=traceback.format_exc()[-1500:])


# ---- routes -----------------------------------------------------------------
@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/config")
def api_config():
    import os
    prov = os.environ.get("TRADINGAGENTS_LLM_PROVIDER", "openai")
    return jsonify({
        "provider": prov,
        "deep_model": os.environ.get("TRADINGAGENTS_DEEP_THINK_LLM", ""),
        "quick_model": os.environ.get("TRADINGAGENTS_QUICK_THINK_LLM", ""),
        "analysts": [{"key": k, "label": ANALYST_LABELS[k]} for k in ALL_ANALYSTS],
        "telegram": tg_notify.is_configured(),
    })


@app.get("/api/telegram/test")
def api_telegram_test():
    ok, detail = tg_notify.send_telegram(
        "✅ TradingAgents is connected to Telegram. Alerts will arrive here.")
    return jsonify({"ok": ok, "detail": detail})


@app.get("/api/job/<job_id>")
def api_job(job_id):
    """Lightweight job status — used by the JARVIS Telegram bot / voice command."""
    job = _jobs.get(job_id)
    if not job:
        f = RUNS_DIR / f"{job_id}.json"
        if f.exists():
            return jsonify({"status": "done", "result": json.loads(f.read_text(encoding="utf-8"))})
        return jsonify({"error": "unknown job"}), 404
    stages = [e for e in job["events"] if e["type"] == "stage"]
    out = {"status": job["status"], "ticker": job["ticker"],
           "stage": stages[-1]["label"] if stages else None}
    if job["status"] == "done":
        out["result"] = job.get("result")
    if job["status"] == "error":
        out["error"] = job.get("error")
    return jsonify(out)


@app.post("/api/cancel/<job_id>")
def api_cancel(job_id):
    job = _jobs.get(job_id)
    if not job:
        return jsonify({"error": "unknown job"}), 404
    job["cancel"] = True
    return jsonify({"ok": True})


@app.post("/api/analyze")
def api_analyze():
    data = request.get_json(force=True) or {}
    ticker = (data.get("ticker") or "").strip().upper()
    if not ticker:
        return jsonify({"error": "Ticker is required."}), 400
    date = (data.get("date") or _date.today().isoformat()).strip()
    analysts = [a for a in (data.get("analysts") or ["market", "fundamentals"]) if a in ALL_ANALYSTS]
    if not analysts:
        analysts = ["market", "fundamentals"]
    try:
        depth = max(1, min(3, int(data.get("depth", 1))))
    except Exception:
        depth = 1

    # Forex / metals / crypto have no equity fundamentals — drop that analyst.
    note = None
    if is_non_equity(ticker) and "fundamentals" in analysts:
        analysts = [a for a in analysts if a != "fundamentals"] or ["market"]
        note = ("Fundamentals analyst skipped — not meaningful for FX / metals / "
                "crypto. Technical + macro carry this call.")

    if _busy.locked():
        return jsonify({"error": "Another analysis is already running. Please wait for it to finish."}), 409

    job_id = uuid.uuid4().hex[:12]
    job = {
        "id": job_id, "ticker": ticker, "date": date, "analysts": analysts,
        "depth": depth, "status": "queued", "events": [], "result": None,
        "error": None, "created": datetime.now().isoformat(timespec="seconds"),
        "telegram": bool(data.get("telegram", True)),
    }
    with _lock:
        _jobs[job_id] = job
    threading.Thread(target=_run_job, args=(job,), daemon=True).start()
    return jsonify({"job_id": job_id, "ticker": ticker, "date": date,
                    "analysts": analysts, "depth": depth, "note": note})


@app.get("/api/stream/<job_id>")
def api_stream(job_id):
    job = _jobs.get(job_id)
    if not job:
        return jsonify({"error": "Unknown job"}), 404

    def gen():
        i = 0
        yield "retry: 2000\n\n"
        while True:
            events = job["events"]
            while i < len(events):
                ev = events[i]
                i += 1
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                if ev["type"] in ("done", "error"):
                    return
            time.sleep(0.3)

    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/history")
def api_history():
    items = []
    for f in RUNS_DIR.glob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            items.append({"id": d["id"], "ticker": d["ticker"], "date": d["date"],
                          "decision": d.get("decision"), "created": d.get("created"),
                          "analysts": d.get("analysts", [])})
        except Exception:
            continue
    items.sort(key=lambda x: x.get("created", ""), reverse=True)
    return jsonify(items[:100])


@app.get("/api/run/<run_id>")
def api_run(run_id):
    f = RUNS_DIR / f"{run_id}.json"
    if not f.exists():
        return jsonify({"error": "Not found"}), 404
    return Response(f.read_text(encoding="utf-8"), mimetype="application/json")


def _round_candle(c: dict) -> dict:
    """Round OHLC sensibly: 2dp for normal prices, more for sub-10 (FX pairs)."""
    def rp(v):
        try:
            v = float(v)
        except Exception:
            return v
        return round(v, 2) if abs(v) >= 10 else round(v, 5)
    return {"time": c["time"], "open": rp(c["open"]), "high": rp(c["high"]),
            "low": rp(c["low"]), "close": rp(c["close"]),
            "volume": int(c.get("volume") or 0)}


@app.get("/api/price/<ticker>")
def api_price(ticker):
    """Recent daily OHLC for the candlestick chart. OpenBB service first
    (richer/consistent), yfinance fallback — keyless either way."""
    try:
        rng = request.args.get("range", "6mo")
        period = rng if rng in {"1mo", "3mo", "6mo", "1y", "2y", "5y"} else "6mo"

        # Candles: OpenBB first, then yfinance.
        out = []
        source = "yfinance"
        ob = _openbb_candles(ticker, start=_range_to_start(period))
        if ob:
            out = [_round_candle(c) for c in ob]
            source = "openbb"
        else:
            import yfinance as yf
            hist = yf.Ticker(ticker).history(period=period)
            for idx, row in hist.iterrows():
                try:
                    out.append(_round_candle({
                        "time": idx.strftime("%Y-%m-%d"),
                        "open": row["Open"], "high": row["High"], "low": row["Low"],
                        "close": row["Close"], "volume": row["Volume"],
                    }))
                except Exception:
                    continue

        # Name / currency / fundamentals snapshot still come from yfinance info.
        name = currency = None
        stats = {}
        try:
            import yfinance as yf
            info = yf.Ticker(ticker).info
            name = info.get("longName") or info.get("shortName")
            currency = info.get("currency")
            stats = {
                "market_cap": info.get("marketCap"),
                "pe": info.get("trailingPE"),
                "forward_pe": info.get("forwardPE"),
                "beta": info.get("beta"),
                "w52_high": info.get("fiftyTwoWeekHigh"),
                "w52_low": info.get("fiftyTwoWeekLow"),
                "div_yield": info.get("dividendYield"),
            }
        except Exception:
            pass

        day_chg = day_chg_pct = None
        if len(out) >= 2 and out[-2]["close"]:
            day_chg = round(out[-1]["close"] - out[-2]["close"], 4)
            day_chg_pct = round((out[-1]["close"] / out[-2]["close"] - 1) * 100, 2)
        stats.update({
            "last": out[-1]["close"] if out else None,
            "day_chg": day_chg, "day_chg_pct": day_chg_pct,
            "volume": out[-1]["volume"] if out else None,
        })
        return jsonify({"ticker": ticker.upper(), "name": name,
                        "currency": currency, "stats": stats, "candles": out,
                        "source": source})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc), "candles": [], "source": "error"}), 200


@app.get("/api/fundamentals/<ticker>")
def api_fundamentals(ticker):
    """Richer fundamentals from OpenBB's metrics endpoint (~35 fields); falls
    back to yfinance .info mapped onto the same key names."""
    # 1) OpenBB service
    try:
        import requests
        r = requests.get(f"{OPENBB_URL}/fundamentals",
                         params={"symbol": ticker}, timeout=OPENBB_TIMEOUT)
        d = r.json()
        if isinstance(d, dict) and not d.get("error") and len(d) > 3:
            d.setdefault("source", "openbb")
            return jsonify(d)
    except Exception:
        pass
    # 2) yfinance fallback (same key names as OpenBB metrics where possible)
    try:
        import yfinance as yf
        info = yf.Ticker(ticker).info or {}
        return jsonify({
            "symbol": ticker.upper(),
            "currency": info.get("currency"),
            "market_cap": info.get("marketCap"),
            "pe_ratio": info.get("trailingPE"),
            "forward_pe": info.get("forwardPE"),
            "peg_ratio": info.get("pegRatio") or info.get("trailingPegRatio"),
            "price_to_book": info.get("priceToBook"),
            "gross_margin": info.get("grossMargins"),
            "operating_margin": info.get("operatingMargins"),
            "profit_margin": info.get("profitMargins"),
            "revenue_growth": info.get("revenueGrowth"),
            "earnings_growth": info.get("earningsGrowth"),
            "return_on_equity": info.get("returnOnEquity"),
            "return_on_assets": info.get("returnOnAssets"),
            "debt_to_equity": info.get("debtToEquity"),
            "current_ratio": info.get("currentRatio"),
            "quick_ratio": info.get("quickRatio"),
            "dividend_yield": info.get("dividendYield"),
            "beta": info.get("beta"),
            "source": "yfinance",
        })
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc), "symbol": ticker.upper()}), 200


@app.get("/api/compare")
def api_compare():
    """Instant, keyless head-to-head: 1Y price series + key fundamentals for two tickers."""
    import yfinance as yf

    def pull(t: str) -> dict:
        t = (t or "").strip().upper()
        if not t:
            return {"ticker": t, "error": "empty"}
        try:
            tk = yf.Ticker(t)
            hist = tk.history(period="1y")
            series = [{"time": idx.strftime("%Y-%m-%d"), "close": round(float(r["Close"]), 2)}
                      for idx, r in hist.iterrows()]
            info = {}
            try:
                info = tk.info
            except Exception:
                pass
            ret = None
            if len(series) > 1 and series[0]["close"]:
                ret = round((series[-1]["close"] / series[0]["close"] - 1) * 100, 1)
            return {
                "ticker": t,
                "name": info.get("longName") or info.get("shortName") or t,
                "currency": info.get("currency"),
                "series": series,
                "ret_1y": ret,
                "stats": {
                    "price": series[-1]["close"] if series else None,
                    "market_cap": info.get("marketCap"),
                    "pe": info.get("trailingPE"),
                    "forward_pe": info.get("forwardPE"),
                    "peg": info.get("pegRatio") or info.get("trailingPegRatio"),
                    "pb": info.get("priceToBook"),
                    "beta": info.get("beta"),
                    "profit_margin": info.get("profitMargins"),
                    "rev_growth": info.get("revenueGrowth"),
                    "div_yield": info.get("dividendYield"),
                    "w52_high": info.get("fiftyTwoWeekHigh"),
                    "w52_low": info.get("fiftyTwoWeekLow"),
                },
            }
        except Exception as exc:  # noqa: BLE001
            return {"ticker": t, "error": str(exc)}

    return jsonify({"a": pull(request.args.get("a", "")),
                    "b": pull(request.args.get("b", ""))})


@app.get("/api/quotes")
def api_quotes():
    """Batch last-price + day-change for the market ticker tape (keyless)."""
    import yfinance as yf
    syms = [s.strip().upper() for s in request.args.get("syms", "").split(",") if s.strip()]
    if not syms:
        syms = ["SPY", "QQQ", "AAPL", "NVDA", "TSLA", "BTC-USD", "^NSEI"]
    labels = {"^NSEI": "NIFTY", "^GSPC": "S&P500"}
    out = []
    try:
        data = yf.download(syms, period="5d", progress=False,
                           group_by="ticker", threads=True)
        for s in syms:
            try:
                closes = (data[s]["Close"].dropna() if len(syms) > 1 else data["Close"].dropna())
                if len(closes) >= 2:
                    last, prev = float(closes.iloc[-1]), float(closes.iloc[-2])
                    out.append({"sym": labels.get(s, s), "last": round(last, 2),
                                "chg_pct": round((last / prev - 1) * 100, 2)})
                elif len(closes) >= 1:
                    out.append({"sym": labels.get(s, s),
                                "last": round(float(closes.iloc[-1]), 2), "chg_pct": None})
            except Exception:
                continue
    except Exception:
        pass
    return jsonify(out)


# ---- backtest (backtrader, main venv — no LLM cost) -------------------------
def _build_bt_strategies():
    """Define backtrader strategies lazily (only when a backtest is requested)."""
    import backtrader as bt

    class _EquityCurve(bt.Analyzer):
        """Record (date, portfolio value) on every bar for the equity curve."""
        def start(self):
            self.curve = []

        def next(self):
            try:
                dt = self.strategy.datetime.date(0).isoformat()
            except Exception:
                dt = None
            self.curve.append((dt, float(self.strategy.broker.getvalue())))

    class SmaCross(bt.Strategy):
        params = dict(fast=20, slow=50)

        def __init__(self):
            f = bt.ind.SMA(period=int(self.p.fast))
            s = bt.ind.SMA(period=int(self.p.slow))
            self.cross = bt.ind.CrossOver(f, s)

        def next(self):
            if not self.position:
                if self.cross > 0:
                    self.buy()
            elif self.cross < 0:
                self.close()

    class RsiReversion(bt.Strategy):
        params = dict(period=14, low=30, high=70)

        def __init__(self):
            self.rsi = bt.ind.RSI(period=int(self.p.period))

        def next(self):
            if not self.position:
                if self.rsi < self.p.low:
                    self.buy()
            elif self.rsi > self.p.high:
                self.close()

    class BuyHold(bt.Strategy):
        def next(self):
            if not self.position:
                self.buy()

    class _TradeList(bt.Analyzer):
        """Record each closed trade's open/close date + P&L for chart markers."""
        def start(self):
            self.trades = []

        def notify_trade(self, trade):
            if trade.isclosed:
                try:
                    self.trades.append({
                        "open": bt.num2date(trade.dtopen).date().isoformat(),
                        "close": bt.num2date(trade.dtclose).date().isoformat(),
                        "pnl": round(float(trade.pnlcomm), 2),
                    })
                except Exception:
                    pass

    return bt, _EquityCurve, _TradeList, {"sma": SmaCross, "rsi": RsiReversion, "buyhold": BuyHold}


def _run_backtest(candles, strat_cls, params, cash, bt, EquityCurve, TradeList):
    """Run one backtrader strategy over candles; return (equity_curve, metrics, trades)."""
    import pandas as pd
    df = pd.DataFrame(candles)
    df["dt"] = pd.to_datetime(df["time"])
    df = df.set_index("dt").sort_index()

    data = bt.feeds.PandasData(dataname=df, datetime=None, open="open", high="high",
                               low="low", close="close", volume="volume",
                               openinterest=-1)
    cerebro = bt.Cerebro(stdstats=False)
    cerebro.adddata(data)
    cerebro.broker.setcash(float(cash))
    cerebro.broker.setcommission(commission=0.0)
    cerebro.addsizer(bt.sizers.PercentSizer, percents=95)
    cerebro.addstrategy(strat_cls, **(params or {}))
    cerebro.addanalyzer(EquityCurve, _name="eq")
    cerebro.addanalyzer(TradeList, _name="tradelist")
    cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="trades")
    cerebro.addanalyzer(bt.analyzers.DrawDown, _name="dd")
    cerebro.addanalyzer(bt.analyzers.SharpeRatio, _name="sharpe",
                        timeframe=bt.TimeFrame.Days, riskfreerate=0.0)

    strat = cerebro.run()[0]
    final_value = float(cerebro.broker.getvalue())

    eq = [{"time": t, "value": round(v, 2)} for t, v in strat.analyzers.eq.curve if t]

    ta = strat.analyzers.trades.get_analysis()
    try:
        closed = int(ta.get("total", {}).get("closed", 0) or 0)
    except Exception:
        closed = 0
    try:
        won = int(ta.get("won", {}).get("total", 0) or 0)
    except Exception:
        won = 0
    win_rate = round(won / closed * 100, 1) if closed else None

    try:
        max_dd = round(float(strat.analyzers.dd.get_analysis()["max"]["drawdown"]), 2)
    except Exception:
        max_dd = None
    try:
        sharpe = strat.analyzers.sharpe.get_analysis().get("sharperatio")
        sharpe = round(float(sharpe), 2) if sharpe is not None else None
    except Exception:
        sharpe = None

    metrics = {
        "total_return_pct": round((final_value / float(cash) - 1) * 100, 2),
        "final_value": round(final_value, 2),
        "num_trades": closed,
        "win_rate_pct": win_rate,
        "max_drawdown_pct": max_dd,
        "sharpe": sharpe,
    }
    trades = list(getattr(strat.analyzers.tradelist, "trades", []))
    return eq, metrics, trades


@app.post("/api/backtest")
def api_backtest():
    data = request.get_json(force=True) or {}
    ticker = (data.get("ticker") or "").strip().upper()
    if not ticker:
        return jsonify({"error": "Ticker is required."}), 400
    strategy = (data.get("strategy") or "sma").strip().lower()
    start = (data.get("start") or "").strip() or None
    end = (data.get("end") or "").strip() or None
    try:
        cash = float(data.get("cash") or 10000)
        if cash <= 0:
            cash = 10000.0
    except Exception:
        cash = 10000.0

    # Collect strategy params (whitelisted, numeric).
    raw = data.get("params") or {}
    params = {}
    for k in ("fast", "slow", "period", "low", "high"):
        if k in raw and raw[k] not in (None, ""):
            try:
                params[k] = int(raw[k])
            except Exception:
                pass

    candles, source = _fetch_candles(ticker, start=start, end=end)
    if not candles or len(candles) < 30:
        return jsonify({"error": f"Not enough price data for {ticker} "
                                 f"({len(candles)} bars). Try a wider date range."}), 200

    try:
        bt, EquityCurve, TradeList, strat_map = _build_bt_strategies()
        strat_cls = strat_map.get(strategy)
        if strat_cls is None:
            return jsonify({"error": f"Unknown strategy '{strategy}'."}), 400

        eq, metrics, trades = _run_backtest(candles, strat_cls, params, cash, bt, EquityCurve, TradeList)
        bh_eq, bh_metrics, _ = _run_backtest(candles, strat_map["buyhold"], {}, cash, bt, EquityCurve, TradeList)
        metrics["buyhold_return_pct"] = bh_metrics["total_return_pct"]

        return jsonify({
            "ticker": ticker, "strategy": strategy, "params": params,
            "cash": cash, "source": source,
            "bars": len(candles),
            "first": candles[0]["time"], "last": candles[-1]["time"],
            "equity": eq, "buyhold": bh_eq, "trades": trades, "metrics": metrics,
        })
    except Exception as exc:  # noqa: BLE001
        import traceback
        return jsonify({"error": str(exc),
                        "detail": traceback.format_exc()[-800:]}), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    # Local only by default: there is no login, and /api/analyze spends your LLM
    # quota. Set HOST=0.0.0.0 to reach it from your phone on a trusted Wi-Fi.
    host = os.environ.get("HOST", "127.0.0.1")
    print("=" * 60)
    print("  TradingAgents dashboard is running")
    print(f"  On this PC:      http://localhost:{port}")
    if host == "0.0.0.0":
        print(f"  On your phone:   http://{_lan_ip()}:{port}   (same Wi-Fi)")
    else:
        print("  Network access is off (set HOST=0.0.0.0 to allow it)")
    print("=" * 60)
    app.run(host=host, port=port, threaded=True, debug=False)
