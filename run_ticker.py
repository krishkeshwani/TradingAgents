"""Run a TradingAgents analysis for any ticker + date.

Usage:
    .\\venv\\Scripts\\python.exe run_ticker.py <TICKER> [YYYY-MM-DD] [ANALYSTS]

  TICKER    e.g. PARAS.NS, AAPL, BTC-USD
  DATE      analysis "as of" date (default: today)
  ANALYSTS  comma-separated subset of: market,social,news,fundamentals
            (default: market,fundamentals -> fewer LLM calls, friendlier to
             Gemini's free-tier daily limit. Use "all" for the full team.)

Examples:
    .\\venv\\Scripts\\python.exe run_ticker.py PARAS.NS 2026-08-14
    .\\venv\\Scripts\\python.exe run_ticker.py AAPL 2026-08-14 all
    .\\venv\\Scripts\\python.exe run_ticker.py BTC-USD today market,news

Uses the provider/models/keys from your .env automatically.
"""
import sys
from datetime import date as _date

# Windows: force UTF-8 on stdout/stderr so reports containing ₹, em-dashes,
# etc. don't crash the run with a cp1252 UnicodeEncodeError.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.graph.trading_graph import TradingAgentsGraph

ALL_ANALYSTS = ["market", "social", "news", "fundamentals"]

ticker = (sys.argv[1] if len(sys.argv) > 1 else "SPY").upper()

_date_arg = sys.argv[2] if len(sys.argv) > 2 else "today"
analysis_date = _date.today().isoformat() if _date_arg.lower() == "today" else _date_arg

if len(sys.argv) > 3:
    raw = sys.argv[3].lower()
    analysts = ALL_ANALYSTS if raw == "all" else [a.strip() for a in raw.split(",") if a.strip()]
else:
    # Lean default keeps the run within Gemini free-tier limits.
    analysts = ["market", "fundamentals"]

bad = [a for a in analysts if a not in ALL_ANALYSTS]
if bad:
    print(f"Unknown analyst(s): {bad}. Valid: {ALL_ANALYSTS} (or 'all').")
    raise SystemExit(2)

print(f"\n=== TradingAgents: {ticker} as of {analysis_date} ===")
print(f"    Analysts: {', '.join(analysts)}\n")

config = DEFAULT_CONFIG.copy()
ta = TradingAgentsGraph(selected_analysts=analysts, debug=True, config=config)
_, decision = ta.propagate(ticker, analysis_date)

print("\n" + "=" * 60)
print(f" FINAL DECISION for {ticker} ({analysis_date})")
print("=" * 60)
print(decision)
