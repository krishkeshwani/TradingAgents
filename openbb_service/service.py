"""OpenBB data micro-service for the TradingAgents dashboard.

Runs in the ISOLATED OpenBB venv (openbb_service/venv) as its own process so the
heavy OpenBB / pydantic / pandas stack never touches the main dashboard venv.

The dashboard (webapp/app.py, main venv) calls this over HTTP on port 6901 and
falls back to its own yfinance path if this service is down.

Start it with:
    start_openbb_service.bat
or:
    cd C:\\Users\\krish\\TradingAgents
    .\\openbb_service\\venv\\Scripts\\python.exe openbb_service\\service.py

Endpoints:
    GET /health                         -> {"ok": true, ...}
    GET /price?symbol=&asset=&start=&end=
                                        -> {symbol, candles:[...], source:"openbb"}
    GET /fundamentals?symbol=           -> flat dict of ~35 metrics (latest row)

Every OpenBB call is wrapped so the service returns {"error": ...} instead of
crashing. Provider is yfinance (free / keyless) everywhere.
"""
from __future__ import annotations

import sys
from datetime import date, timedelta

# Force UTF-8 so odd symbols never crash the process on Windows.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse

try:
    from openbb import obb  # noqa: E402
    _OBB_OK = True
    _OBB_ERR = ""
except Exception as exc:  # noqa: BLE001
    obb = None  # type: ignore
    _OBB_OK = False
    _OBB_ERR = str(exc)

app = FastAPI(title="OpenBB data service", version="1.0")

FOREX_SUFFIX = "=X"


def _is_forex(symbol: str) -> bool:
    return symbol.upper().endswith(FOREX_SUFFIX)


def _norm_forex(symbol: str) -> str:
    """EURUSD=X -> EURUSD (the currency endpoint wants the bare pair)."""
    return symbol.upper().replace(FOREX_SUFFIX, "")


def _candles_from_df(df) -> list[dict]:
    """DataFrame (lowercase cols, DatetimeIndex) -> list of OHLCV dicts."""
    out: list[dict] = []
    if df is None or len(df) == 0:
        return out
    # Always drop rows with no close (forex trailing bar is often NaN).
    if "close" in df.columns:
        df = df.dropna(subset=["close"])
    for idx, row in df.iterrows():
        try:
            t = idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)[:10]
            vol = row.get("volume")
            out.append({
                "time": t,
                "open": round(float(row["open"]), 5),
                "high": round(float(row["high"]), 5),
                "low": round(float(row["low"]), 5),
                "close": round(float(row["close"]), 5),
                "volume": int(vol) if vol is not None and vol == vol else 0,
            })
        except Exception:
            continue
    return out


@app.get("/health")
def health():
    return {"ok": _OBB_OK, "service": "openbb", "openbb_import_error": _OBB_ERR or None}


@app.get("/price")
def price(
    symbol: str = Query(..., min_length=1),
    asset: str = Query("equity"),
    start: str | None = Query(None),
    end: str | None = Query(None),
):
    """Daily OHLCV. asset='forex' uses the currency endpoint; everything else
    (equity / futures / crypto) uses the equity price endpoint."""
    if not _OBB_OK:
        return JSONResponse({"error": f"openbb unavailable: {_OBB_ERR}", "candles": []})

    symbol = symbol.strip()
    asset = (asset or "equity").strip().lower()
    end = end or date.today().isoformat()
    start = start or (date.today() - timedelta(days=730)).isoformat()

    # Auto-detect forex if the caller forgot to flag it.
    if _is_forex(symbol):
        asset = "forex"

    try:
        if asset == "forex":
            pair = _norm_forex(symbol)
            obj = obb.currency.price.historical(
                symbol=pair, start_date=start, end_date=end, provider="yfinance")
        else:
            obj = obb.equity.price.historical(
                symbol=symbol, start_date=start, end_date=end, provider="yfinance")
        df = obj.to_dataframe()
        candles = _candles_from_df(df)
        return {"symbol": symbol.upper(), "asset": asset,
                "candles": candles, "source": "openbb"}
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"error": str(exc), "symbol": symbol.upper(),
                             "candles": [], "source": "openbb"})


@app.get("/fundamentals")
def fundamentals(symbol: str = Query(..., min_length=1)):
    """OpenBB's richer equity metrics (~35 cols) as a flat JSON dict (latest row)."""
    if not _OBB_OK:
        return JSONResponse({"error": f"openbb unavailable: {_OBB_ERR}"})
    symbol = symbol.strip()
    try:
        df = obb.equity.fundamental.metrics(symbol=symbol, provider="yfinance").to_dataframe()
        if df is None or len(df) == 0:
            return JSONResponse({"error": "no metrics", "symbol": symbol.upper()})
        row = df.iloc[-1].to_dict()
        clean: dict = {}
        for k, v in row.items():
            # JSON-safe: drop NaN, cast numpy scalars to python.
            try:
                if v is None or (isinstance(v, float) and v != v):
                    clean[k] = None
                elif hasattr(v, "item"):
                    clean[k] = v.item()
                else:
                    clean[k] = v
            except Exception:
                clean[k] = None
        clean["symbol"] = symbol.upper()
        clean["source"] = "openbb"
        return clean
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"error": str(exc), "symbol": symbol.upper()})


if __name__ == "__main__":
    import uvicorn
    print("=" * 56)
    print("  OpenBB data service")
    print("  http://127.0.0.1:6901/health")
    print(f"  OpenBB import: {'OK' if _OBB_OK else 'FAILED - ' + _OBB_ERR}")
    print("=" * 56)
    uvicorn.run(app, host="127.0.0.1", port=6901, log_level="warning")
