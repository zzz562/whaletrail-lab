"""Deterministic gold/macro snapshot for the observation dashboard and bot.

No LLM and no model calls: everything here is arithmetic over the persisted
gold data (daily Parquet + SQLite).  The same snapshot feeds the Streamlit
``?page=gold`` page and the Telegram/bot status text.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from whaletrail.data.cache import ParquetCache

DAILY_SYMBOLS = ["GLD", "GC=F", "SLV", "GDX", "TLT", "TIP", "DX-Y.NYB", "^VIX"]


def load_daily(symbol: str, cache_dir: str | Path | None = None) -> pd.DataFrame | None:
    """Daily Parquet frame for *symbol*, or ``None`` when missing/empty."""
    try:
        df = ParquetCache(cache_dir).get(symbol)
    except Exception:
        return None
    return df if df is not None and not df.empty else None


def _num(val: Any) -> float | None:
    try:
        f = float(val)
        return f if pd.notna(f) else None
    except (TypeError, ValueError):
        return None


def _ret(closes: pd.Series, n: int) -> float | None:
    if len(closes) < n + 1:
        return None
    base = float(closes.iloc[-1 - n])
    last = float(closes.iloc[-1])
    return last / base - 1.0 if base else None


def _ma(closes: pd.Series, n: int) -> float | None:
    if len(closes) < n:
        return None
    return float(closes.iloc[-n:].mean())


def _vol20(closes: pd.Series) -> float | None:
    if len(closes) < 21:
        return None
    rets = closes.pct_change().dropna().tail(20)
    if rets.empty:
        return None
    return float(rets.std(ddof=1) * (252 ** 0.5) * 100.0)


def _atr_pct(df: pd.DataFrame, n: int = 14) -> float | None:
    if len(df) < n + 1:
        return None
    high = pd.to_numeric(df["high"], errors="coerce")
    low = pd.to_numeric(df["low"], errors="coerce")
    close = pd.to_numeric(df["close"], errors="coerce")
    prev_close = close.shift(1)
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    atr = tr.rolling(n).mean().iloc[-1]
    last_close = close.iloc[-1]
    if pd.isna(atr) or not last_close:
        return None
    return float(atr / last_close * 100.0)


def _above_ma_count(closes: pd.Series, n: int) -> bool | None:
    ma = _ma(closes, n)
    if ma is None:
        return None
    return bool(float(closes.iloc[-1]) > ma)


def daily_section(cache_dir: str | Path | None = None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for sym in DAILY_SYMBOLS:
        df = load_daily(sym, cache_dir)
        if df is None:
            out[sym] = {"available": False}
            continue
        closes = pd.to_numeric(df["close"], errors="coerce").dropna()
        row: dict[str, Any] = {
            "available": True,
            "date": str(df.index.max().date()),
            "close": _num(closes.iloc[-1]) if len(closes) else None,
            "ret1": _ret(closes, 1),
            "ret5": _ret(closes, 5),
            "ret20": _ret(closes, 20),
            "ma20": _ma(closes, 20),
            "ma50": _ma(closes, 50),
            "ma200": _ma(closes, 200),
            "above20": _above_ma_count(closes, 20),
            "above50": _above_ma_count(closes, 50),
            "above200": _above_ma_count(closes, 200),
            "vol20": _vol20(closes),
            "atr_pct": _atr_pct(df),
        }
        out[sym] = row
    return out


def _connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _zscore_last(values: list[float], n: int = 52) -> float | None:
    if len(values) < max(n, 10) or not values:
        return None
    window = values[-n:]
    mean = sum(window) / len(window)
    var = sum((v - mean) ** 2 for v in window) / len(window)
    std = var ** 0.5
    if std == 0:
        return 0.0
    return (values[-1] - mean) / std


def cot_section(db_path: str | Path) -> dict[str, Any]:
    try:
        conn = _connect(db_path)
        rows = conn.execute(
            "SELECT report_date, open_interest, managed_long, managed_short, "
            "producer_long, producer_short, swap_long, swap_short "
            "FROM cot_reports ORDER BY report_date"
        ).fetchall()
        conn.close()
    except Exception:
        return {"available": False}

    if not rows:
        return {"available": False}

    net = [(float(r["managed_long"]) - float(r["managed_short"])) for r in rows]
    last = rows[-1]
    return {
        "available": True,
        "report_date": last["report_date"],
        "open_interest": _num(last["open_interest"]),
        "managed_long": _num(last["managed_long"]),
        "managed_short": _num(last["managed_short"]),
        "managed_net": net[-1] if net else None,
        "managed_net_z": _zscore_last(net),
        "producer_long": _num(last["producer_long"]),
        "producer_short": _num(last["producer_short"]),
        "swap_long": _num(last["swap_long"]),
        "swap_short": _num(last["swap_short"]),
    }


def etf_section(db_path: str | Path) -> dict[str, Any]:
    try:
        conn = _connect(db_path)
        rows = conn.execute(
            "SELECT trade_date, total_ounces, tonnes, total_nav "
            "FROM gold_etf_holdings WHERE symbol='GLD' ORDER BY trade_date"
        ).fetchall()
        conn.close()
    except Exception:
        return {"available": False}

    if not rows:
        return {"available": False}

    last = rows[-1]
    last_date = date.fromisoformat(last["trade_date"])
    target = last_date - timedelta(days=30)
    baseline = None
    for r in rows:
        if date.fromisoformat(r["trade_date"]) <= target:
            baseline = r
        else:
            break
    tonnes = _num(last["tonnes"])
    base_tonnes = _num(baseline["tonnes"]) if baseline is not None else None
    change30 = tonnes - base_tonnes if tonnes is not None and base_tonnes is not None else None
    return {
        "available": True,
        "trade_date": last["trade_date"],
        "total_ounces": _num(last["total_ounces"]),
        "tonnes": tonnes,
        "total_nav": _num(last["total_nav"]),
        "tonnes_change30": change30,
    }


def paxg_section(db_path: str | Path) -> dict[str, Any]:
    try:
        conn = _connect(db_path)
        rows = conn.execute(
            "SELECT ts, open, high, low, close FROM gold_10m_kline ORDER BY ts"
        ).fetchall()
        conn.close()
    except Exception:
        return {"available": False}

    if len(rows) < 2:
        return {"available": False}

    last = rows[-1]
    ref = rows[-145] if len(rows) >= 145 else rows[0]
    last_close = _num(last["close"])
    ref_close = _num(ref["close"])
    return {
        "available": True,
        "ts": last["ts"],
        "close": last_close,
        "ret_24h": (last_close / ref_close - 1.0) if last_close and ref_close else None,
    }


def gold_snapshot(
    cache_dir: str | Path | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Assemble the full deterministic gold snapshot."""
    if db_path is None:
        raise ValueError("db_path is required")
    daily = daily_section(cache_dir)

    gld = daily.get("GLD", {})
    gdx = daily.get("GDX", {})
    slv = daily.get("SLV", {})
    tip = daily.get("TIP", {})
    tlt = daily.get("TLT", {})

    def ratio(a: dict, b: dict) -> float | None:
        ca, cb = a.get("close"), b.get("close")
        return ca / cb if ca and cb else None

    return {
        "daily": daily,
        "paxg": paxg_section(db_path),
        "cot": cot_section(db_path),
        "etf": etf_section(db_path),
        "derived": {
            "gld_gdx": ratio(gld, gdx),
            "gld_slv": ratio(gld, slv),
            "tip_tlt": ratio(tip, tlt),
            "gld_ma_align": (
                gld.get("above20"), gld.get("above50"), gld.get("above200")
            ),
        },
    }
