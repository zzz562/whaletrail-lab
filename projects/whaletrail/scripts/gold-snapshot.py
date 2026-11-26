#!/usr/bin/env python3
"""Deterministic gold snapshot for the bot / Telegram.

Prints one compact text block built only from persisted gold data.  No LLM,
no model calls.  Exit 0 when the snapshot has a usable PAXG and GLD series.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from whaletrail.gold_dynamics import gold_snapshot  # noqa: E402

DB = ROOT / "results" / "whaletrail.db"
CACHE = ROOT / "data_cache"


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:+.2f}%"


def _f(v: float | None, digits: int = 2) -> str:
    return "—" if v is None else f"{v:.{digits}f}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(DB))
    parser.add_argument("--cache", default=str(CACHE))
    args = parser.parse_args()

    snap = gold_snapshot(cache_dir=args.cache, db_path=args.db)
    d = snap["daily"]
    gld = d.get("GLD", {})
    paxg = snap["paxg"]
    cot = snap["cot"]
    etf = snap["etf"]
    der = snap["derived"]
    dxy = d.get("DX-Y.NYB", {})
    vix = d.get("^VIX", {})

    print("🥇 黄金中枢快照")
    print(f"PAXG 10m  {_f(paxg.get('close'))}  ({paxg.get('ts') or '—'} UTC)  24h {_pct(paxg.get('ret_24h'))}")
    print(f"GLD 日线  {_f(gld.get('close'))}  ({gld.get('date') or '—'})  1d {_pct(gld.get('ret1'))}  5d {_pct(gld.get('ret5'))}  20d {_pct(gld.get('ret20'))}")
    print(
        "MA 对齐  MA20 "
        + ("上" if gld.get("above20") else ("下" if gld.get("above20") is False else "—"))
        + "  MA50 " + ("上" if gld.get("above50") else ("下" if gld.get("above50") is False else "—"))
        + "  MA200 " + ("上" if gld.get("above200") else ("下" if gld.get("above200") is False else "—"))
    )
    print(f"波动率  20d {_f(gld.get('vol20'))}%  ATR {_f(gld.get('atr_pct'))}%")
    print(f"美元指数 {_f(dxy.get('close'))}  20d {_pct(dxy.get('ret20'))}  ·  VIX {_f(vix.get('close'))}  1d {_pct(vix.get('ret1'))}")
    print(
        f"比价  GLD/GDX {_f(der.get('gld_gdx'))}  ·  GLD/SLV {_f(der.get('gld_slv'))}  ·  TIP/TLT {_f(der.get('tip_tlt'))}"
    )
    print(f"COT     报告 {cot.get('report_date') or '—'}  管理基金净 {_f(cot.get('managed_net'))}  z {_f(cot.get('managed_net_z'))}")
    print(f"GLD 持仓 {etf.get('trade_date') or '—'}  {_f(etf.get('tonnes'))} 吨  30d {_f(etf.get('tonnes_change30'))} 吨")
    ok = paxg.get("available") and gld.get("available")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
