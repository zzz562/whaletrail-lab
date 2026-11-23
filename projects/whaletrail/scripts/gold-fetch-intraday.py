#!/usr/bin/env python3
"""Gold 24/7 intraday feed — Binance PAXGUSDT 5m → local 10m bars.

``backfill`` fetches the last ``--days`` days (default 365) once, aggregates
5-minute bars into 10-minute bars, upserts them into ``gold_10m_kline``, and
prunes anything older than the retention window.

``loop`` runs forever, waking every ``--interval`` seconds (default 600) to
pull the last 24 hours of 5m bars, aggregate, upsert, and prune.  This is the
launchd KeepAlive job's entry point.

PAXG is tokenized gold and trades 24/7 including weekends; treat it as an
intraday gold-price proxy, not a bank/onshore quote.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from whaletrail.data.binance_source import (  # noqa: E402
    DEFAULT_SYMBOL,
    aggregate_10m,
    fetch_5m_range,
    fetch_5m_klines,
    make_client,
    ms_to_utc,
)
from whaletrail.reporting.telegram import send as tg_send  # noqa: E402
from whaletrail.storage.repository import Repository  # noqa: E402

DB = ROOT / "results" / "whaletrail.db"
STATUS_PATH = ROOT / "results" / "gold-intraday-status.json"
DEFAULT_DAYS = 365
DEFAULT_INTERVAL = 600
RECENT_WINDOW_MS = 24 * 60 * 60 * 1000  # loop pulls the last 24h of 5m bars


def now_ms() -> int:
    return int(time.time() * 1000)


def write_status(phase: str, ok: bool, rows: int, note: str) -> None:
    record = {
        "phase": phase,
        "ok": ok,
        "rows_written": rows,
        "completed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": note,
    }
    status: dict = {}
    if STATUS_PATH.exists():
        try:
            status = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            status = {}
    status.setdefault("phases", {})[phase] = record
    status["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    STATUS_PATH.write_text(
        json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def rows_from_10m(bars: list[dict], symbol: str) -> list[dict]:
    out = []
    for bar in bars:
        ts = ms_to_utc(bar["open_ms"])
        out.append(
            {
                "symbol": symbol,
                "ts": ts,
                "trade_date": ts[:10],
                "open": bar["open"],
                "high": bar["high"],
                "low": bar["low"],
                "close": bar["close"],
                "volume": bar["volume"],
                "quote_volume": bar["quote_volume"],
                "trades": bar["trades"],
                "source": "binance",
            }
        )
    return out


def rows_from_5m(bars: list[dict], symbol: str) -> list[dict]:
    out = []
    for bar in bars:
        ts = ms_to_utc(bar["open_ms"])
        out.append(
            {
                "symbol": symbol,
                "ts": ts,
                "trade_date": ts[:10],
                "open": bar["open"],
                "high": bar["high"],
                "low": bar["low"],
                "close": bar["close"],
                "volume": bar["volume"],
                "quote_volume": bar["quote_volume"],
                "trades": bar["trades"],
                "source": "binance",
            }
        )
    return out


def upsert_and_prune(
    repo: Repository, raw5m: list[dict], bars10m: list[dict], symbol: str, keep_days: int
) -> tuple[int, int, int, int]:
    rows5 = rows_from_5m(raw5m, symbol)
    rows10 = rows_from_10m(bars10m, symbol)
    written5 = repo.save_gold_5m_bars(rows5) if rows5 else 0
    written10 = repo.save_gold_10m_bars(rows10) if rows10 else 0
    cutoff = (datetime.now(timezone.utc) - timedelta(days=keep_days)).strftime("%Y-%m-%d")
    pruned5 = repo.prune_gold_5m_bars(cutoff)
    pruned10 = repo.prune_gold_10m_bars(cutoff)
    return written5, written10, pruned5, pruned10


def run_backfill(
    repo: Repository, symbol: str, days: int, client=None
) -> tuple[int, int]:
    end_ms = now_ms()
    start_ms = end_ms - days * 24 * 60 * 60 * 1000
    raw = fetch_5m_range(symbol, start_ms, end_ms, client=client)
    bars = aggregate_10m(raw)
    written5, written10, pruned5, pruned10 = upsert_and_prune(repo, raw, bars, symbol, days)
    latest = raw[-1]["open_ms"] if raw else None
    note = (
        f"raw5m={len(raw)} bars10m={len(bars)} written5={written5} written10={written10} "
        f"latest={ms_to_utc(latest) if latest else '-'} pruned5={pruned5} pruned10={pruned10}"
    )
    write_status("backfill", bool(raw), written5 + written10, note)
    print(note, flush=True)
    return written5 + written10, pruned5 + pruned10


def run_loop(
    repo: Repository, symbol: str, days: int, interval: int, client=None
) -> None:
    while True:
        try:
            end_ms = now_ms()
            start_ms = end_ms - RECENT_WINDOW_MS
            raw = fetch_5m_range(symbol, start_ms, end_ms, client=client)
            bars = aggregate_10m(raw)
            written5, written10, pruned5, pruned10 = upsert_and_prune(repo, raw, bars, symbol, days)
            latest = raw[-1]["open_ms"] if raw else None
            write_status(
                "loop",
                bool(raw),
                written5 + written10,
                f"latest={ms_to_utc(latest) if latest else '-'} written5={written5} written10={written10}",
            )
            print(
                f"loop ok: written5={written5} written10={written10} latest={ms_to_utc(latest) if latest else '-'}",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001
            write_status("loop", False, 0, f"{type(exc).__name__}: {exc}")
            print(f"loop failed: {exc}", flush=True)
            tg_send(f"⚠️ gold-intraday loop failed: {exc}", quiet=True)
        time.sleep(interval)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "mode", nargs="?", default="backfill", choices=["backfill", "loop"]
    )
    parser.add_argument("--symbol", default=DEFAULT_SYMBOL)
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--interval", type=int, default=DEFAULT_INTERVAL)
    parser.add_argument("--db", default=str(DB))
    args = parser.parse_args()

    repo = Repository(args.db)
    client = make_client()
    try:
        if args.mode == "backfill":
            run_backfill(repo, args.symbol, args.days, client)
        else:
            run_loop(repo, args.symbol, args.days, args.interval, client)
    finally:
        repo.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
