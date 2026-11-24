"""WhaleTrail CLI — gold module entry points + legacy data/strategy helpers.

Examples
--------
.. code-block:: bash

    python -m whaletrail.cli data fetch --symbol GLD --start 2006-01-01 --end 2026-11-24
    python -m whaletrail.cli strategies
    python -m whaletrail.cli gold snapshot
    python -m whaletrail.cli gold backtest --mode 5m
    python -m whaletrail.cli gold status
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import click

from whaletrail.strategy.registry import list_strategies

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
DB = RESULTS / "whaletrail.db"
CACHE = ROOT / "data_cache"


@click.group()
@click.version_option(version="0.1.0", prog_name="whaletrail")
def main() -> None:
    """WhaleTrail -- gold observation + paper trading + legacy data tools."""


# ── data ────────────────────────────────────────────────────────
@main.group()
def data() -> None:
    """Download and cache daily OHLCV data."""


@data.command("fetch")
@click.option("--symbol", "-s", required=True, help="Symbol (e.g. GLD, GC=F, ^VIX, DX-Y.NYB).")
@click.option("--start", required=True, help="Start date (YYYY-MM-DD).")
@click.option("--end", required=True, help="End date (YYYY-MM-DD).")
@click.option("--cache-dir", default=str(CACHE), show_default=True)
def data_fetch(symbol: str, start: str, end: str, cache_dir: str) -> None:
    """Fetch historical daily OHLCV for SYMBOL and merge into the Parquet cache."""
    from whaletrail.data.yfinance_source import YFinanceSource

    src = YFinanceSource(cache_dir)
    df = src.get_daily(symbol, date.fromisoformat(start), date.fromisoformat(end))
    if df is None or df.empty:
        raise click.ClickException(f"No data returned for {symbol}.")
    click.echo(f"{symbol}: {len(df)} rows  {df.index.min().date()} → {df.index.max().date()}")


@main.command("strategies")
def strategies() -> None:
    """List registered strategies."""
    for name in list_strategies():
        click.echo(name)


# ── gold ────────────────────────────────────────────────────────
@main.group()
def gold() -> None:
    """Gold observation, backtest, and paper status."""


@gold.command("snapshot")
@click.option("--db", default=str(DB), show_default=True)
@click.option("--cache", default=str(CACHE), show_default=True)
def gold_snapshot(db: str, cache: str) -> None:
    """Print the deterministic gold snapshot (no LLM)."""
    from whaletrail.gold_dynamics import gold_snapshot

    snap = gold_snapshot(cache_dir=cache, db_path=db)
    d = snap["daily"]
    gld = d.get("GLD", {})
    paxg = snap["paxg"]
    cot = snap["cot"]
    etf = snap["etf"]

    def f(v, digits=2):
        return "—" if v is None else f"{v:.{digits}f}"

    def pct(v):
        return "—" if v is None else f"{v * 100:+.2f}%"

    click.echo("🥇 黄金中枢快照")
    click.echo(f"PAXG 10m  {f(paxg.get('close'))}  ({paxg.get('ts') or '—'} UTC)  24h {pct(paxg.get('ret_24h'))}")
    click.echo(f"GLD 日线  {f(gld.get('close'))}  ({gld.get('date') or '—'})  1d {pct(gld.get('ret1'))}  20d {pct(gld.get('ret20'))}")
    click.echo(f"COT 报告 {cot.get('report_date') or '—'}  管理基金净 {f(cot.get('managed_net'))}  z {f(cot.get('managed_net_z'))}")
    click.echo(f"GLD 持仓 {etf.get('trade_date') or '—'}  {f(etf.get('tonnes'))} 吨  30d {f(etf.get('tonnes_change30'))} 吨")


@gold.command("backtest")
@click.option("--mode", default="5m", type=click.Choice(["5m", "10m", "daily"]), show_default=True)
@click.option("--capital", default=100000.0, show_default=True)
@click.option("--cost", default=0.005, show_default=True)
def gold_backtest(mode: str, capital: float, cost: float) -> None:
    """Run the 10-trader backtest sandbox via scripts/gold-backtest.py."""
    script = ROOT / "scripts" / "gold-backtest.py"
    subprocess.run(
        [sys.executable, str(script), "--mode", mode, "--capital", str(capital), "--cost", str(cost)],
        check=False,
    )


@gold.command("news")
@click.option("--out", default=str(RESULTS / "gold_news.json"), show_default=True)
def gold_news(out: str) -> None:
    """Print stored RSS keyword news items (no LLM)."""
    try:
        items = json.loads(Path(out).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        click.echo("暂无资讯。")
        return
    for item in items[:20]:
        click.echo(f"- {item.get('pub', '—')} {item.get('title', '')}  {item.get('link', '')}")


@gold.command("events")
@click.option("--days", default=14, show_default=True)
def gold_events(days: int) -> None:
    """Print upcoming macro events within --days from gold_events.yaml."""
    import yaml
    from datetime import date, timedelta

    path = ROOT / "config" / "gold_events.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        events = raw.get("events") or [] if isinstance(raw, dict) else []
    except (OSError, yaml.YAMLError):
        click.echo("gold_events.yaml 不可读。")
        return
    if not events:
        click.echo("事件日历为空（bot 每天维护 config/gold_events.yaml）。")
        return
    today = date.today()
    horizon = today + timedelta(days=days)
    upcoming = []
    for e in events:
        try:
            d = date.fromisoformat(str(e.get("date")))
        except ValueError:
            continue
        if today <= d <= horizon:
            upcoming.append(e)
    for e in sorted(upcoming, key=lambda x: str(x.get("date"))):
        line = f"- {e.get('date')} {e.get('name', '')}"
        if e.get("note"):
            line += f" — {e.get('note')}"
        click.echo(line)


@gold.command("status")
def gold_status() -> None:
    """Print the latest gold data/paper status probes."""
    for name, path in (
        ("gold-intraday", RESULTS / "gold-intraday-status.json"),
        ("gold-paper", RESULTS / "gold-paper-status.json"),
    ):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            click.echo(f"{name}: 无状态文件")
            continue
        click.echo(f"{name}: updated={data.get('updated_at') or data.get('phases', {}).get('loop', {}).get('completed_at') or '—'}")
        if name == "gold-paper" and isinstance(data.get("traders"), dict):
            for trader, st in sorted(data["traders"].items()):
                click.echo(f"  {trader:<14} equity={st.get('equity', 0):>12,.2f}  pending={st.get('pending')}")


if __name__ == "__main__":
    main()
