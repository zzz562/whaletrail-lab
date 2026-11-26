#!/usr/bin/env python3
"""KiT A-share daily backtest.

Sample liquid stocks across several historical anchors, run KiT daily
inference for each, and compare predicted terminal return (median path)
against the real 20-bar-ahead return. Fast params are used (8 paths / 16
steps) so a 30 x 4 grid finishes in ~20 minutes on the M4.

Writes results/kit_backtest/backtest.csv and summary.json.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch

KIT_REPO = Path(os.environ.get("KIT_REPO", "/Users/zeph/kit/KiT_repo"))
KIT_DATA = Path(os.environ.get("KIT_DATA", "/Users/zeph/kit/KiT/data"))
DB_PATH = Path(
    os.environ.get(
        "KIT_DB",
        "/Users/zeph/Projects/whaletrail-lab/projects/whaletrail/results/whaletrail.db",
    )
)
sys.path.insert(0, str(KIT_REPO))

from kit_v1.data.calendar import load_trading_days
from kit_v1.data.normalize import load_stats
from kit_v1.infer import (
    denormalize_paths,
    flow_sample,
    load_model_and_config,
    paths_to_ohlcv,
    prepare_inference_window,
)

MARKET = "ashare"
SCALE = "1d"
CKPT = "/Users/zeph/kit/KiT/ckpt/step_market_284M/step_market_284M.pt"
OUT_DIR = Path("/Users/zeph/Projects/whaletrail-lab/projects/whaletrail/results/kit_backtest")


def sample_stocks(n: int, seed: int) -> list[str]:
    """Liquid A-shares with >= 200 tradable bars, sampled from the top 300 by amount."""
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    df = pd.read_sql_query(
        "SELECT code, AVG(amount) AS avg_amount, COUNT(*) AS n FROM daily_kline "
        "WHERE tradestatus = 1 AND amount > 0 GROUP BY code "
        "HAVING n >= 200 ORDER BY avg_amount DESC LIMIT 300",
        conn,
    )
    conn.close()
    if df.empty:
        raise SystemExit("no liquid stocks found")
    rng = np.random.default_rng(seed)
    idx = rng.choice(len(df), size=min(n, len(df)), replace=False)
    return df["code"].iloc[idx].tolist()


def load_bars(code: str, anchor: str, keep: int = 400) -> tuple[pd.DataFrame, float] | None:
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    df = pd.read_sql_query(
        "SELECT trade_date, open, high, low, close, volume FROM daily_kline "
        "WHERE code = ? AND (tradestatus IS NULL OR tradestatus = 1) "
        "ORDER BY trade_date",
        conn,
        params=(code,),
    )
    conn.close()
    if df.empty:
        return None
    df["datetime"] = pd.to_datetime(df["trade_date"] + " 15:00:00")
    end = pd.Timestamp(anchor) + pd.Timedelta(hours=23, minutes=59, seconds=59)
    df = df[df["datetime"] <= end]
    if len(df) < 250:
        return None
    anchor_close = float(df["close"].iloc[-1])
    df = df.tail(keep).reset_index(drop=True)
    return df[["datetime", "open", "high", "low", "close", "volume"]], anchor_close


def actual_terminal_close(code: str, anchor: str, Lh: int) -> float | None:
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    rows = pd.read_sql_query(
        "SELECT close FROM daily_kline "
        "WHERE code = ? AND trade_date > ? AND (tradestatus IS NULL OR tradestatus = 1) "
        "ORDER BY trade_date LIMIT ?",
        conn,
        params=(code, anchor, int(Lh)),
    )
    conn.close()
    if len(rows) < Lh:
        return None
    return float(rows["close"].iloc[Lh - 1])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stocks", type=int, default=30)
    ap.add_argument("--anchors", default="2026-07-31,2026-08-31,2026-09-30,2026-10-23")
    ap.add_argument("--paths", type=int, default=8)
    ap.add_argument("--steps", type=int, default=16)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    anchors = [x.strip() for x in args.anchors.split(",") if x.strip()]
    stocks = sample_stocks(args.stocks, args.seed)
    print(f"sampled {len(stocks)} stocks, {len(anchors)} anchors, paths={args.paths} steps={args.steps}", flush=True)

    stats = load_stats(KIT_DATA / "stats.json")
    tdays = load_trading_days(KIT_DATA / "trade_dates.csv")
    if tdays is None:
        raise SystemExit("missing trade_dates.csv")
    model, cfg = load_model_and_config(CKPT, "tiny", 0)
    Lc, Lh = cfg.data.window_for(SCALE)
    device = torch.device("mps")
    model.to(device).eval()

    rows: list[dict] = []
    t0 = time.time()
    seed_ctr = args.seed
    for ai, anchor in enumerate(anchors):
        for ci, code in enumerate(stocks):
            loaded = load_bars(code, anchor)
            if loaded is None:
                continue
            df, anchor_close = loaded
            actual = actual_terminal_close(code, anchor, Lh)
            if actual is None or anchor_close <= 0:
                continue
            end_ts = pd.Timestamp(anchor) + pd.Timedelta(hours=23, minutes=59, seconds=59)
            win = prepare_inference_window(
                df, MARKET, SCALE, Lc=Lc, Lh=Lh, stats=stats,
                soft_clip_c=cfg.data.soft_clip_c,
                half_life_days=cfg.data.vol_ema_half_life_days,
                end_ts=end_ts, sector_id=0, inst_id=0, trading_days=tdays,
            )
            paths = flow_sample(
                model, win["x_ctx"], win["cond"], Lh=Lh, steps=args.steps,
                solver="euler", n_paths=args.paths, cfg_w=1.0, hist_cfg_w=1.0,
                generator=torch.Generator().manual_seed(seed_ctr), device=device,
                chunk_size=16, precision="fp32",
            )
            seed_ctr += 1
            feats = denormalize_paths(paths, MARKET, SCALE, stats, c=cfg.data.soft_clip_c)[0]
            pred = paths_to_ohlcv(feats, win["prev_close"], win["prev_ema"], win["half_life_bars"])
            pred_close = np.asarray(pred["close"])
            term = np.log(pred_close[:, -1] / anchor_close)
            pred_med = float(np.median(term))
            q05, q95 = float(np.quantile(term, 0.05)), float(np.quantile(term, 0.95))
            actual_log = float(np.log(actual / anchor_close))
            rows.append({
                "anchor": anchor,
                "code": code,
                "pred_med": pred_med,
                "q05": q05,
                "q95": q95,
                "actual": actual_log,
                "in_band": 1 if q05 <= actual_log <= q95 else 0,
            })
        print(f"anchor {anchor} done: {len(rows)} rows, {time.time()-t0:.0f}s elapsed", flush=True)

    if not rows:
        raise SystemExit("no backtest rows produced")
    out = pd.DataFrame(rows)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT_DIR / "backtest.csv", index=False)

    summary: dict = {"n_rows": int(len(out)), "stocks": int(out["code"].nunique()),
                     "anchors": sorted(out["anchor"].unique().tolist())}
    # per-anchor cross-sectional RankIC (Spearman)
    ric = []
    for a in sorted(out["anchor"].unique()):
        sub = out[out["anchor"] == a]
        if len(sub) >= 8:
            ric.append({"anchor": a, "rank_ic": float(sub["pred_med"].rank().corr(sub["actual"].rank())), "n": int(len(sub))})
    summary["rank_ic"] = ric
    summary["rank_ic_mean"] = float(np.mean([r["rank_ic"] for r in ric])) if ric else None
    # direction hit
    summary["direction_hit"] = float(np.mean(np.sign(out["pred_med"]) == np.sign(out["actual"])))
    # coverage of q05-q95
    summary["coverage_q05_q95"] = float(out["in_band"].mean())
    # quintile monotonicity by pred_med
    out["q_bucket"] = pd.qcut(out["pred_med"], 5, labels=False)
    summary["quintile_actual_mean"] = [float(out[out["q_bucket"] == i]["actual"].mean()) for i in range(5)]
    summary["quintile_actual_hit"] = [float(np.mean(out[out["q_bucket"] == i]["actual"] > 0)) for i in range(5)]
    summary["seconds"] = round(time.time() - t0, 1)

    (OUT_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
