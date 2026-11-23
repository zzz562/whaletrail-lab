"""Gold paper traders — deterministic math strategies + a thin backtester.

Each trader is one rule family over PAXG 10-minute bars (or GLD daily bars for
the long sandbox).  Signals are computed vectorised with pandas over the whole
series, then the backtester walks bars once: a signal on completed bar ``i``
becomes a fill at bar ``i+1``'s open.  Cost is a strict per-side rate
(default 0.005 = 50 bps), which is equivalent to the bank-paper-gold style
buy/sell spread we model.
"""

from __future__ import annotations

import math
from typing import Any, Callable

import numpy as np
import pandas as pd

BARS_PER_DAY_10M = 144  # 24/7 PAXG: 6 bars/hour * 24h
BARS_PER_DAY_5M = 288  # 12 bars/hour * 24h
PERIODS_PER_YEAR_10M = 365 * BARS_PER_DAY_10M
PERIODS_PER_YEAR_5M = 365 * BARS_PER_DAY_5M
PERIODS_PER_YEAR_DAILY = 252

DEFAULT_CAPITAL = 100_000.0
DEFAULT_COST_PER_SIDE = 0.005


def _series(values: list[float]) -> pd.Series:
    return pd.to_numeric(pd.Series(values, dtype="float64"), errors="coerce")


def _none_list(series: pd.Series) -> list[bool | None]:
    out: list[bool | None] = []
    for v in series.to_numpy():
        if pd.isna(v):
            out.append(None)
        else:
            out.append(bool(v))
    return out


def _truefalse(cond: pd.Series) -> pd.Series:
    """Mask with None where the condition is NaN."""
    return cond.mask(cond.isna())


def signal_sma(closes: pd.Series, highs: pd.Series, lows: pd.Series, p: dict) -> list[bool | None]:
    fast, slow = int(p.get("fast", 20)), int(p.get("slow", 50))
    a = closes.rolling(fast).mean()
    b = closes.rolling(slow).mean()
    return _none_list(_truefalse(a > b))


def signal_ema(closes: pd.Series, highs: pd.Series, lows: pd.Series, p: dict) -> list[bool | None]:
    fast, slow = int(p.get("fast", 12)), int(p.get("slow", 26))
    a = closes.ewm(span=fast, adjust=False).mean()
    b = closes.ewm(span=slow, adjust=False).mean()
    return _none_list(_truefalse(a > b))


def signal_macd(closes: pd.Series, highs: pd.Series, lows: pd.Series, p: dict) -> list[bool | None]:
    fast, slow, sig = int(p.get("fast", 12)), int(p.get("slow", 26)), int(p.get("signal", 9))
    macd_line = closes.ewm(span=fast, adjust=False).mean() - closes.ewm(span=slow, adjust=False).mean()
    signal_line = macd_line.ewm(span=sig, adjust=False).mean()
    return _none_list(_truefalse(macd_line > signal_line))


def signal_boll_break(closes: pd.Series, highs: pd.Series, lows: pd.Series, p: dict) -> list[bool | None]:
    n, k = int(p.get("period", 20)), float(p.get("k", 2.0))
    mid = closes.rolling(n).mean()
    sd = closes.rolling(n).std(ddof=0)
    upper = mid + k * sd
    return _none_list(_truefalse(closes > upper))


def _ternary(cond_true: pd.Series, cond_false: pd.Series) -> list[bool | None]:
    """True where *cond_true*, False where *cond_false*, else None."""
    arr = np.full(len(cond_true), None, dtype=object)
    t = cond_true.fillna(False).to_numpy()
    f = cond_false.fillna(False).to_numpy()
    arr[t] = True
    arr[f] = False
    return arr.tolist()


def signal_boll_revert(closes: pd.Series, highs: pd.Series, lows: pd.Series, p: dict) -> list[bool | None]:
    n, k = int(p.get("period", 20)), float(p.get("k", 2.0))
    mid = closes.rolling(n).mean()
    sd = closes.rolling(n).std(ddof=0)
    lower = mid - k * sd
    return _ternary(closes < lower, closes > mid)


def _rsi_series(closes: pd.Series, n: int) -> pd.Series:
    delta = closes.diff()
    gains = delta.clip(lower=0)
    losses = -delta.clip(upper=0)
    avg_gain = gains.rolling(n).mean()
    avg_loss = losses.rolling(n).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100.0 - 100.0 / (1.0 + rs)


def signal_rsi_revert(closes: pd.Series, highs: pd.Series, lows: pd.Series, p: dict) -> list[bool | None]:
    n, lo, hi = int(p.get("period", 14)), float(p.get("low", 30)), float(p.get("high", 70))
    rsi = _rsi_series(closes, n)
    return _ternary(rsi < lo, rsi > hi)


def signal_donchian(closes: pd.Series, highs: pd.Series, lows: pd.Series, p: dict) -> list[bool | None]:
    n = int(p.get("n", 20))
    prior_high = highs.rolling(n).max().shift(1)
    prior_low = lows.rolling(n).min().shift(1)
    return _ternary(closes >= prior_high, closes <= prior_low)


def signal_atr_mom(closes: pd.Series, highs: pd.Series, lows: pd.Series, p: dict) -> list[bool | None]:
    n, k = int(p.get("period", 20)), float(p.get("k", 2.0))
    prev_close = closes.shift(1)
    tr = pd.concat([highs - lows, (highs - prev_close).abs(), (lows - prev_close).abs()], axis=1).max(axis=1)
    atr = tr.rolling(n).mean()
    mid = closes.rolling(n).mean()
    upper = mid + k * atr
    lower = mid - k * atr
    return _ternary(closes > upper, closes < lower)


def signal_mom_ts(closes: pd.Series, highs: pd.Series, lows: pd.Series, p: dict) -> list[bool | None]:
    n = int(p.get("n", 20))
    return _none_list(_truefalse(closes > closes.shift(n)))


def signal_zscore_revert(closes: pd.Series, highs: pd.Series, lows: pd.Series, p: dict) -> list[bool | None]:
    n, entry = int(p.get("period", 60)), float(p.get("entry", 1.5))
    mid = closes.rolling(n).mean()
    sd = closes.rolling(n).std(ddof=0)
    z = (closes - mid) / sd.replace(0, np.nan)
    return _ternary(z < -entry, z > entry)


SIGNAL_FUNCTIONS: dict[str, Callable[[pd.Series, pd.Series, pd.Series, dict], list[bool | None]]] = {
    "sma_cross": signal_sma,
    "ema_cross": signal_ema,
    "macd": signal_macd,
    "boll_break": signal_boll_break,
    "boll_revert": signal_boll_revert,
    "rsi_revert": signal_rsi_revert,
    "donchian": signal_donchian,
    "atr_mom": signal_atr_mom,
    "mom_ts": signal_mom_ts,
    "zscore_revert": signal_zscore_revert,
}


DEFAULT_TRADERS = [
    {"name": "sma", "strategy": "sma_cross", "params": {"fast": 60, "slow": 120}, "enabled": True},
    {"name": "ema", "strategy": "ema_cross", "params": {"fast": 36, "slow": 72}, "enabled": True},
    {"name": "macd", "strategy": "macd", "params": {"fast": 48, "slow": 96, "signal": 24}, "enabled": True},
    {"name": "boll_break", "strategy": "boll_break", "params": {"period": 120, "k": 2.5}, "enabled": True},
    {"name": "boll_revert", "strategy": "boll_revert", "params": {"period": 120, "k": 2.5}, "enabled": True},
    {"name": "rsi_revert", "strategy": "rsi_revert", "params": {"period": 36, "low": 25, "high": 75}, "enabled": True},
    {"name": "donchian", "strategy": "donchian", "params": {"n": 144}, "enabled": True},
    {"name": "atr_mom", "strategy": "atr_mom", "params": {"period": 120, "k": 2.5}, "enabled": True},
    {"name": "mom_ts", "strategy": "mom_ts", "params": {"n": 144}, "enabled": True},
    {"name": "zscore_revert", "strategy": "zscore_revert", "params": {"period": 288, "entry": 2.0}, "enabled": True},
]


def compute_signals(trader: dict[str, Any], closes: pd.Series, highs: pd.Series, lows: pd.Series) -> list[bool | None]:
    fn = SIGNAL_FUNCTIONS.get(trader.get("strategy", ""))
    if fn is None:
        raise ValueError(f"unknown strategy {trader.get('strategy')}")
    return fn(closes, highs, lows, trader.get("params", {}))


def backtest(
    trader: dict[str, Any],
    bars: list[dict[str, Any]],
    *,
    capital: float = DEFAULT_CAPITAL,
    cost_per_side: float = DEFAULT_COST_PER_SIDE,
    periods_per_year: int = PERIODS_PER_YEAR_10M,
    allow_short: bool = False,
) -> dict[str, Any]:
    """Run one trader; signals precomputed, fills at the next bar's open."""
    if len(bars) < 60:
        return {"error": "not enough bars"}

    closes = _series([float(b["close"]) for b in bars])
    highs = _series([float(b["high"]) for b in bars])
    lows = _series([float(b["low"]) for b in bars])
    signals = compute_signals(trader, closes, highs, lows)

    cash = float(capital)
    qty = 0.0
    equity_curve: list[tuple[str, float]] = []
    fills: list[dict[str, Any]] = []
    total_commission = 0.0
    pending_target: bool | None = None

    for i, bar in enumerate(bars):
        open_price = float(bar["open"])
        close_price = float(bar["close"])
        ts = str(bar.get("ts", i))

        if pending_target is not None:
            holding = qty > 0
            if pending_target and not holding:
                notional = cash * float(trader.get("exposure", 1.0))
                fill_qty = math.floor(notional / (open_price * (1.0 + cost_per_side)))
                cost = fill_qty * open_price * cost_per_side
                if fill_qty > 0 and cash >= fill_qty * open_price + cost - 1e-6:
                    cash -= fill_qty * open_price + cost
                    qty += fill_qty
                    total_commission += cost
                    fills.append({"ts": ts, "side": "buy", "price": open_price, "qty": fill_qty, "commission": cost})
            elif not pending_target and holding:
                cost = qty * open_price * cost_per_side
                cash += qty * open_price - cost
                total_commission += cost
                fills.append({"ts": ts, "side": "sell", "price": open_price, "qty": qty, "commission": cost})
                qty = 0.0
            pending_target = None

        equity_curve.append((ts, cash + qty * close_price))

        sig = signals[i]
        if sig is not None:
            pending_target = bool(sig)

    final_equity = cash + qty * float(bars[-1]["close"])
    metrics = _metrics(equity_curve, final_equity, capital, periods_per_year)
    metrics["final_equity"] = final_equity
    metrics["total_return"] = final_equity / capital - 1.0
    metrics["trades"] = len(fills)
    metrics["total_commission"] = total_commission
    metrics["commission_ratio"] = total_commission / capital
    return {"trader": trader.get("name"), **metrics, "equity_curve": equity_curve, "fills": fills}


def _metrics(
    curve: list[tuple[str, float]],
    final_equity: float,
    capital: float,
    periods_per_year: int,
) -> dict[str, Any]:
    if not curve:
        return {}
    eq = [v for _, v in curve]
    peak = eq[0]
    max_dd = 0.0
    for v in eq:
        peak = max(peak, v)
        dd = v / peak - 1.0
        max_dd = min(max_dd, dd)
    rets = [(eq[i] / eq[i - 1] - 1.0) for i in range(1, len(eq)) if eq[i - 1] != 0]
    mean_ret = sum(rets) / len(rets) if rets else 0.0
    var = sum((r - mean_ret) ** 2 for r in rets) / len(rets) if rets else 0.0
    sd = var ** 0.5
    sharpe = (mean_ret / sd * (periods_per_year ** 0.5)) if sd else 0.0
    return {"max_drawdown": max_dd, "sharpe": sharpe}


def load_bars_10m(db_path: str, limit: int = 0) -> list[dict[str, Any]]:
    """Read PAXG 10m bars from SQLite, ascending."""
    import sqlite3
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    if limit:
        rows = conn.execute(
            "SELECT ts, open, high, low, close, volume FROM gold_10m_kline ORDER BY ts DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        rows = list(reversed(rows))
    else:
        rows = conn.execute(
            "SELECT ts, open, high, low, close, volume FROM gold_10m_kline ORDER BY ts"
        ).fetchall()
    conn.close()
    return [
        {"ts": r["ts"], "open": r["open"], "high": r["high"], "low": r["low"], "close": r["close"], "volume": r["volume"]}
        for r in rows
    ]


def load_bars_5m(db_path: str, limit: int = 0) -> list[dict[str, Any]]:
    """Read PAXG 5m bars from SQLite, ascending."""
    import sqlite3
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    if limit:
        rows = conn.execute(
            "SELECT ts, open, high, low, close, volume FROM gold_5m_kline ORDER BY ts DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        rows = list(reversed(rows))
    else:
        rows = conn.execute(
            "SELECT ts, open, high, low, close, volume FROM gold_5m_kline ORDER BY ts"
        ).fetchall()
    conn.close()
    return [
        {"ts": r["ts"], "open": r["open"], "high": r["high"], "low": r["low"], "close": r["close"], "volume": r["volume"]}
        for r in rows
    ]


def load_bars_daily(symbol: str = "GLD", cache_dir: str | None = None) -> list[dict[str, Any]]:
    """Read a daily Parquet series as bars for the long sandbox."""
    from whaletrail.data.cache import ParquetCache
    df = ParquetCache(cache_dir).get(symbol)
    if df is None or df.empty:
        return []
    bars = []
    for idx, row in df.iterrows():
        bars.append({
            "ts": str(pd.Timestamp(idx).date()),
            "open": float(row["open"]),
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
            "volume": float(row.get("volume", 0) or 0),
        })
    return bars
