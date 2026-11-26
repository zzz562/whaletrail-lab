#!/usr/bin/env python3
"""KiT single-stock forecast CLI.

Runs under ~/kit/venv (torch + MPS). Reads A-share daily bars from the
WhaleTrail analysis DB, runs one KiT inference window, and writes a JSON
result that the dashboard renders. Stdout carries a one-line JSON summary.

Example:
  ~/kit/venv/bin/python scripts/kit_predict_one.py --code sh.600577 --scale 1d
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

KIT_REPO = Path(os.environ.get("KIT_REPO", "/Users/zeph/kit/KiT_repo"))
KIT_DATA = Path(os.environ.get("KIT_DATA", "/Users/zeph/kit/KiT/data"))
DB_PATH = Path(
    os.environ.get(
        "KIT_DB",
        "/Users/zeph/Projects/whaletrail-lab/projects/whaletrail/results/whaletrail.db",
    )
)
sys.path.insert(0, str(KIT_REPO))

import numpy as np
import pandas as pd
import torch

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


def to_kit_code(code: str) -> str:
    """sh.600577 -> 600577.SH; sz.000042 -> 000042.SZ; bj.* -> *.BJ."""
    if code.startswith("sh."):
        return code[3:] + ".SH"
    if code.startswith("sz."):
        return code[3:] + ".SZ"
    if code.startswith("bj."):
        return code[3:] + ".BJ"
    return code


def load_bars(code: str, anchor: str | None, keep: int = 400) -> tuple[pd.DataFrame, str]:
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
        raise SystemExit(f"no daily bars for {code}")
    if anchor is None:
        anchor = str(df["trade_date"].iloc[-1])
    end = pd.Timestamp(anchor) + pd.Timedelta(hours=23, minutes=59, seconds=59)
    df = df[pd.to_datetime(df["trade_date"]) <= end]
    if len(df) < 250:
        raise SystemExit(f"{code} has only {len(df)} bars <= {anchor}, need >= 250")
    df = df.tail(keep).reset_index(drop=True)
    df["datetime"] = pd.to_datetime(df["trade_date"] + " 15:00:00")
    return df[["datetime", "open", "high", "low", "close", "volume"]], anchor


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", required=True, help="WhaleTrail baostock code, e.g. sh.600577")
    ap.add_argument("--scale", default="1d", help="timescale; only 1d is wired in v1")
    ap.add_argument("--anchor", default=None, help="YYYY-MM-DD; default = latest bar")
    ap.add_argument("--paths", type=int, default=16)
    ap.add_argument("--steps", type=int, default=32)
    ap.add_argument("--ckpt", default="/Users/zeph/kit/KiT/ckpt/step_market_284M/step_market_284M.pt")
    ap.add_argument("--out-dir", default="/Users/zeph/Projects/whaletrail-lab/projects/whaletrail/results/kit_predict")
    ap.add_argument("--device", default="mps")
    ap.add_argument("--ctx-show", type=int, default=120, help="history bars returned for the chart")
    args = ap.parse_args()

    t0 = time.time()
    df, anchor = load_bars(args.code, args.anchor)
    stats = load_stats(KIT_DATA / "stats.json")
    tdays = load_trading_days(KIT_DATA / "trade_dates.csv")
    if tdays is None:
        raise SystemExit(f"missing trading-day table: {KIT_DATA / 'trade_dates.csv'}")
    model, cfg = load_model_and_config(args.ckpt, "tiny", 0)
    Lc, Lh = cfg.data.window_for(args.scale)
    device = torch.device(args.device)
    model.to(device).eval()

    end_ts = pd.Timestamp(anchor) + pd.Timedelta(hours=23, minutes=59, seconds=59)
    win = prepare_inference_window(
        df,
        MARKET,
        args.scale,
        Lc=Lc,
        Lh=Lh,
        stats=stats,
        soft_clip_c=cfg.data.soft_clip_c,
        half_life_days=cfg.data.vol_ema_half_life_days,
        end_ts=end_ts,
        sector_id=0,
        inst_id=0,
        trading_days=tdays,
    )
    if win["n_pad"] != 0:
        raise SystemExit(f"{args.code} has valid history {Lc - win['n_pad']} < {Lc}")

    paths = flow_sample(
        model,
        win["x_ctx"],
        win["cond"],
        Lh=Lh,
        steps=args.steps,
        solver="euler",
        n_paths=args.paths,
        cfg_w=1.0,
        hist_cfg_w=1.0,
        generator=torch.Generator().manual_seed(0),
        device=device,
        chunk_size=16,
        precision="fp32",
    )
    feats = denormalize_paths(paths, MARKET, args.scale, stats, c=cfg.data.soft_clip_c)[0]
    pred = paths_to_ohlcv(feats, win["prev_close"], win["prev_ema"], win["half_life_bars"])
    pred = {k: np.asarray(v) for k, v in pred.items()}

    prev_close = float(win["prev_close"])
    term = np.log(pred["close"][:, -1] / prev_close)
    q05, q25, q50, q75, q95 = np.quantile(term, [0.05, 0.25, 0.50, 0.75, 0.95])
    close_q = np.quantile(pred["close"], [0.05, 0.25, 0.50, 0.75, 0.95], axis=0)

    ctx = df.tail(args.ctx_show)
    result = {
        "code": args.code,
        "kit_code": to_kit_code(args.code),
        "scale": args.scale,
        "anchor": str(win["ctx_timestamps"][-1]),
        "Lc": Lc,
        "Lh": Lh,
        "prev_close": prev_close,
        "term_return": {
            "mean": float(term.mean()),
            "q05": float(q05),
            "q25": float(q25),
            "q50": float(q50),
            "q75": float(q75),
            "q95": float(q95),
        },
        "future_timestamps": [str(ts) for ts in win["future_timestamps"]],
        "close_quantiles": {
            "q05": close_q[0].tolist(),
            "q25": close_q[1].tolist(),
            "q50": close_q[2].tolist(),
            "q75": close_q[3].tolist(),
            "q95": close_q[4].tolist(),
        },
        "paths": {
            k: v.tolist() for k, v in pred.items()
        },  # each [K, Lh]
        "ctx": {
            "trade_date": [str(x) for x in pd.to_datetime(ctx["datetime"]).dt.strftime("%Y-%m-%d")],
            "open": ctx["open"].tolist(),
            "high": ctx["high"].tolist(),
            "low": ctx["low"].tolist(),
            "close": ctx["close"].tolist(),
            "volume": ctx["volume"].tolist(),
        },
        "seconds": round(time.time() - t0, 1),
    }

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = f"{to_kit_code(args.code).replace('.', '')}_{args.scale}_{anchor.replace('-', '')}"
    out_path = out_dir / f"{tag}.json"
    out_path.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding="utf-8")

    print(
        json.dumps(
            {
                "ok": True,
                "result_path": str(out_path),
                "code": args.code,
                "scale": args.scale,
                "anchor": result["anchor"],
                "seconds": result["seconds"],
            },
            ensure_ascii=False,
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
