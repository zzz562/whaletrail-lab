#!/usr/bin/env python3
"""Backfill CFTC COT gold positioning into ``cot_reports``.

Weekly data, no key.  Defaults to COMEX gold ``088691`` and 2006 onwards
to match the daily research window.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from whaletrail.data.cot_source import DEFAULT_CONTRACT, fetch_all  # noqa: E402
from whaletrail.storage.repository import Repository  # noqa: E402

DB = ROOT / "results" / "whaletrail.db"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--contract", default=DEFAULT_CONTRACT)
    parser.add_argument("--start", default="2006-01-01")
    parser.add_argument("--db", default=str(DB))
    args = parser.parse_args()

    rows = fetch_all(args.contract, args.start)
    repo = Repository(args.db)
    try:
        written = repo.save_cot_reports(rows) if rows else 0
    finally:
        repo.close()
    print(f"cot: fetched={len(rows)} written={written}")
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
