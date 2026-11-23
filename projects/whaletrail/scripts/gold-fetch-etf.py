#!/usr/bin/env python3
"""Backfill GLD ETF trust holdings into ``gold_etf_holdings``.

Daily SPDR archive, no key.  Run on a schedule (or manually) to refresh the
latest trust totals; upsert overwrites by date.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from whaletrail.data.gld_holdings_source import fetch_archive  # noqa: E402
from whaletrail.storage.repository import Repository  # noqa: E402

DB = ROOT / "results" / "whaletrail.db"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--product", default="gld")
    parser.add_argument("--db", default=str(DB))
    args = parser.parse_args()

    rows = fetch_archive(args.product)
    repo = Repository(args.db)
    try:
        written = repo.save_gold_etf_holdings(rows) if rows else 0
    finally:
        repo.close()
    print(f"etf: fetched={len(rows)} written={written}")
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
