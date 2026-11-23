#!/usr/bin/env python3
"""Backtest the 10 gold paper traders over PAXG 10m or GLD daily bars.

No model calls.  Each trader is one math rule with parameters in
``config/gold_traders.yaml``.  Fills happen at the next bar's open with the
strict per-side cost (default 0.005).  Results are printed as a table; the
10m run is the 24/7 live sandbox, the daily run is the 2006+ long sandbox.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from whaletrail.gold_traders import (  # noqa: E402
    DEFAULT_CAPITAL,
    DEFAULT_COST_PER_SIDE,
    DEFAULT_TRADERS,
    PERIODS_PER_YEAR_10M,
    PERIODS_PER_YEAR_5M,
    PERIODS_PER_YEAR_DAILY,
    backtest,
    load_bars_5m,
    load_bars_10m,
    load_bars_daily,
)

DB = ROOT / "results" / "whaletrail.db"
CACHE = ROOT / "data_cache"
CONFIG = ROOT / "config" / "gold_traders.yaml"


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:+.2f}%"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", default="5m", choices=["5m", "10m", "daily"])
    parser.add_argument("--db", default=str(DB))
    parser.add_argument("--cache", default=str(CACHE))
    parser.add_argument("--capital", type=float, default=DEFAULT_CAPITAL)
    parser.add_argument("--cost", type=float, default=DEFAULT_COST_PER_SIDE)
    parser.add_argument("--symbol", default="GLD")
    args = parser.parse_args()

    traders = DEFAULT_TRADERS
    if CONFIG.exists():
        try:
            raw = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("traders"), list):
                traders = raw["traders"]
        except Exception:
            pass

    if args.mode == "10m":
        bars = load_bars_10m(args.db)
        periods = PERIODS_PER_YEAR_10M
        label = f"PAXG 10m {len(bars)} bars"
    elif args.mode == "5m":
        bars = load_bars_5m(args.db)
        periods = PERIODS_PER_YEAR_5M
        label = f"PAXG 5m {len(bars)} bars"
    else:
        bars = load_bars_daily(args.symbol, args.cache)
        periods = PERIODS_PER_YEAR_DAILY
        label = f"{args.symbol} daily {len(bars)} bars"

    if len(bars) < 60:
        print(f"not enough bars: {label}")
        return 1

    print(f"mode={args.mode} · {label} · capital=${args.capital:,.0f} · cost={args.cost:.4f}/side")
    print(f"{'trader':<14}{'return':>10}{'maxDD':>10}{'sharpe':>9}{'trades':>8}{'commission':>12}")
    rows = []
    for t in traders:
        if not t.get("enabled", True):
            continue
        result = backtest(
            t, bars, capital=args.capital, cost_per_side=args.cost, periods_per_year=periods
        )
        if "error" in result:
            print(f"{t.get('name'):<14}{result['error']}")
            continue
        rows.append((t.get("name"), result))
        print(
            f"{t.get('name'):<14}"
            f"{_pct(result.get('total_return')):>10}"
            f"{_pct(result.get('max_drawdown')):>10}"
            f"{result.get('sharpe', 0.0):>9.2f}"
            f"{result.get('trades', 0):>8}"
            f"${result.get('total_commission', 0.0):>12,.2f}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
