#!/usr/bin/env python3
"""Gold 24/7 paper runner — one account per math trader, 5m bars.

Runs continuously (launchd KeepAlive), wakes every ``--interval`` seconds
(default 300), and for each enabled trader:

- executes its pending signal at the newest completed 5m bar's open,
- computes a fresh target from completed bars and schedules it for the next
  completed bar,
- records fills and equity into SQLite and a JSON state file.

No LLM, no model calls.  Cost is the strict per-side rate from the config
(default 0.005).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from whaletrail.gold_traders import (  # noqa: E402
    DEFAULT_CAPITAL,
    DEFAULT_COST_PER_SIDE,
    DEFAULT_TRADERS,
    compute_signals,
    _series,
)
from whaletrail.storage.repository import Repository  # noqa: E402

DB = ROOT / "results" / "whaletrail.db"
STATE_PATH = ROOT / "results" / "gold_paper_state.json"
STATUS_PATH = ROOT / "results" / "gold-paper-status.json"
CONFIG = ROOT / "config" / "gold_traders.yaml"
BAR_MS = 5 * 60 * 1000
WARMUP_BARS = 2000


def _now_ms() -> int:
    return int(time.time() * 1000)


def _ts_ms(ts: str) -> int:
    dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def _completed_bars(rows: list[dict], now: int) -> list[dict]:
    return [r for r in rows if _ts_ms(r["ts"]) + BAR_MS <= now]


def _load_traders() -> list[dict]:
    if CONFIG.exists():
        try:
            raw = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("traders"), list):
                return raw["traders"]
        except Exception:
            pass
    return DEFAULT_TRADERS


def _load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def _save_state(state: dict) -> None:
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _init_trader(t: dict, capital: float) -> dict:
    return {
        "cash": float(capital),
        "qty": 0.0,
        "pending": None,
        "last_signal_ts": None,
        "initial_cash": float(capital),
    }


def _execute(repo: Repository, t: dict, st: dict, bar: dict, cost: float) -> None:
    price = float(bar["open"])
    ts = str(bar["ts"])
    holding = st["qty"] > 0
    if st["pending"] and not holding:
        notional = st["cash"] * float(t.get("exposure", 1.0))
        qty = math.floor(notional / (price * (1.0 + cost)))
        commission = qty * price * cost
        if qty > 0 and st["cash"] >= qty * price + commission - 1e-6:
            st["cash"] -= qty * price + commission
            st["qty"] += qty
            repo.save_gold_paper_fills([
                {"trader": t.get("name"), "ts": ts, "side": "buy", "price": price, "qty": qty, "commission": commission}
            ])
    elif not st["pending"] and holding:
        commission = st["qty"] * price * cost
        st["cash"] += st["qty"] * price - commission
        repo.save_gold_paper_fills([
            {"trader": t.get("name"), "ts": ts, "side": "sell", "price": price, "qty": st["qty"], "commission": commission}
        ])
        st["qty"] = 0.0
    st["pending"] = None


def _run_once(repo: Repository, traders: list[dict], state: dict, capital: float, cost: float) -> None:
    now = _now_ms()
    rows = repo.conn.execute(
        "SELECT ts, open, high, low, close FROM gold_5m_kline ORDER BY ts DESC LIMIT ?",
        (WARMUP_BARS,),
    ).fetchall()
    if not rows:
        return
    bars = _completed_bars([dict(r) for r in reversed(rows)], now)
    if len(bars) < 60:
        return

    newest = bars[-1]
    closes = _series([b["close"] for b in bars])
    highs = _series([b["high"] for b in bars])
    lows = _series([b["low"] for b in bars])

    equity_rows = []
    status_rows = {}
    for t in traders:
        if not t.get("enabled", True):
            continue
        name = t.get("name", t.get("strategy"))
        st = state.get(name)
        if st is None:
            st = _init_trader(t, capital)
            state[name] = st

        # Execute pending only when a newer completed bar has arrived.
        if st.get("pending") is not None and st.get("last_signal_ts"):
            if _ts_ms(newest["ts"]) > _ts_ms(st["last_signal_ts"]):
                _execute(repo, t, st, newest, cost)

        sig = compute_signals(t, closes, highs, lows)[-1]
        st["pending"] = bool(sig) if sig is not None else None
        st["last_signal_ts"] = newest["ts"]

        equity = st["cash"] + st["qty"] * float(newest["close"])
        equity_rows.append({"trader": name, "ts": newest["ts"], "equity": equity, "cash": st["cash"], "qty": st["qty"]})
        status_rows[name] = {
            "equity": round(equity, 2),
            "cash": round(st["cash"], 2),
            "qty": st["qty"],
            "pending": st["pending"],
            "ts": newest["ts"],
        }

    if equity_rows:
        repo.save_gold_paper_equity(equity_rows)
    _save_state(state)
    STATUS_PATH.write_text(
        json.dumps({"updated_at": newest["ts"], "traders": status_rows}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval", type=int, default=300)
    parser.add_argument("--capital", type=float, default=DEFAULT_CAPITAL)
    parser.add_argument("--cost", type=float, default=DEFAULT_COST_PER_SIDE)
    parser.add_argument("--db", default=str(DB))
    args = parser.parse_args()

    repo = Repository(args.db)
    traders = _load_traders()
    state = _load_state()
    try:
        while True:
            try:
                _run_once(repo, traders, state, args.capital, args.cost)
            except Exception as exc:  # noqa: BLE001
                print(f"paper run failed: {exc}", flush=True)
            time.sleep(args.interval)
    finally:
        repo.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
