#!/usr/bin/env python3
"""Gold / macro daily backfill — yfinance + Parquet cache.

Fetches the long-horizon daily series used for research and benchmarks back
to 2006 (or the earliest available bar), and merges into the existing Parquet
cache.  This feed is USD, daily, and separate from the 24/7 PAXG 10m feed.

Usage:
  python scripts/gold-fetch-daily.py                 # backfill all
  python scripts/gold-fetch-daily.py --symbol GLD    # one symbol
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Set the proxy before yfinance/requests are used.
os.environ.setdefault(
    "HTTPS_PROXY",
    os.environ.get("WT_PROXY_URL") or os.environ.get("HTTPS_PROXY") or "http://127.0.0.1:7892",
)
os.environ.setdefault("HTTP_PROXY", os.environ["HTTPS_PROXY"])

from whaletrail.data.yfinance_source import YFinanceSource  # noqa: E402

SYMBOLS = [
    "GLD",        # gold ETF (primary benchmark)
    "GC=F",       # gold futures price contrast
    "SLV",        # silver
    "GDX",        # gold miners
    "TLT",        # long Treasuries
    "TIP",        # TIPS — real-rate proxy
    "DX-Y.NYB",   # US dollar index
    "^VIX",       # volatility
]
START = date(2006, 1, 1)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--symbol", help="fetch only this symbol")
    parser.add_argument("--start", default=START.isoformat(), help="YYYY-MM-DD")
    args = parser.parse_args()

    symbols = [args.symbol] if args.symbol else SYMBOLS
    start = date.fromisoformat(args.start)
    end = date.today()

    src = YFinanceSource()
    failed = []
    for sym in symbols:
        try:
            df = src.get_daily(sym, start, end)
        except Exception as exc:  # noqa: BLE001
            failed.append((sym, str(exc)))
            print(f"{sym}: FAILED {exc}", flush=True)
            continue
        if df is None or df.empty:
            failed.append((sym, "empty"))
            print(f"{sym}: EMPTY", flush=True)
            continue
        print(
            f"{sym}: {len(df)} rows  {df.index.min().date()} → {df.index.max().date()}",
            flush=True,
        )

    if failed:
        print(f"{len(failed)} failed: {failed}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
