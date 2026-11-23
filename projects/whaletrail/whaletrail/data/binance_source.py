"""Binance spot kline source for the 24/7 gold intraday feed.

Uses the public market-data host ``data-api.binance.vision`` (no key, no
account) and the ``PAXGUSDT`` spot pair.  PAXG is tokenized gold: it tracks
gold closely and trades around the clock including weekends, so it is the
intraday gold-price proxy for observation and paper fills.  It is not a
bank/onshore gold quote and must be labelled as such in any UI.

Binance has no native 10-minute interval, so 5-minute bars are fetched and
aggregated locally into 10-minute bars.
"""

from __future__ import annotations

import os
import time
from typing import Any

import requests

BASE_URL = "https://data-api.binance.vision/api/v3/klines"
DEFAULT_SYMBOL = "PAXGUSDT"
INTERVAL = "5m"
BUCKET_MS = 10 * 60 * 1000

HEADERS = {"User-Agent": "WhaleTrail/0.1 (+local gold research)"}


def proxy_url() -> str:
    """Resolve the proxy like the rest of the WhaleTrail scripts."""
    return (
        os.environ.get("WT_PROXY_URL")
        or os.environ.get("HTTPS_PROXY")
        or "http://127.0.0.1:7892"
    )


def make_client() -> requests.Session:
    """Session pinned to the explicit proxy; ignores the system proxy."""
    session = requests.Session()
    session.proxies.update({"http": proxy_url(), "https": proxy_url()})
    session.trust_env = False
    return session


def fetch_5m_klines(
    symbol: str = DEFAULT_SYMBOL,
    *,
    start_ms: int | None = None,
    end_ms: int | None = None,
    limit: int = 1000,
    client: requests.Session | None = None,
) -> list[dict[str, Any]]:
    """Return one page of 5m klines as normalized dict rows."""
    params: dict[str, Any] = {"symbol": symbol, "interval": INTERVAL, "limit": limit}
    if start_ms is not None:
        params["startTime"] = start_ms
    if end_ms is not None:
        params["endTime"] = end_ms

    session = client or make_client()
    for attempt in range(3):
        if attempt:
            time.sleep(1.0 * attempt)
        try:
            resp = session.get(BASE_URL, params=params, headers=HEADERS, timeout=20)
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
            raw = resp.json()
            break
        except (requests.RequestException, ValueError) as exc:
            if attempt == 2:
                raise RuntimeError(f"binance klines failed: {exc}") from exc
            continue

    rows: list[dict[str, Any]] = []
    for item in raw:
        rows.append(
            {
                "open_ms": int(item[0]),
                "open": float(item[1]),
                "high": float(item[2]),
                "low": float(item[3]),
                "close": float(item[4]),
                "volume": float(item[5]),
                "close_ms": int(item[6]),
                "quote_volume": float(item[7]),
                "trades": int(item[8]),
            }
        )
    return rows


def fetch_5m_range(
    symbol: str,
    start_ms: int,
    end_ms: int,
    client: requests.Session | None = None,
) -> list[dict[str, Any]]:
    """Fetch all 5m klines in ``[start_ms, end_ms]`` by pagination."""
    session = client or make_client()
    out: list[dict[str, Any]] = []
    cursor = start_ms
    while True:
        rows = fetch_5m_klines(
            symbol, start_ms=cursor, end_ms=end_ms, limit=1000, client=session
        )
        if not rows:
            break
        out.extend(rows)
        last_close = rows[-1]["close_ms"]
        if last_close >= end_ms or len(rows) < 1000:
            break
        cursor = last_close + 1
    return out


def aggregate_10m(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate sorted 5m rows into 10-minute buckets.

    ``open_ms`` is the bucket's 10-minute-aligned start (UTC).  High/low are
    the bucket extremes, close is the last 5m close in the bucket, and volume
    fields are summed.
    """
    buckets: dict[int, dict[str, Any]] = {}
    for row in rows:
        key = row["open_ms"] // BUCKET_MS * BUCKET_MS
        bucket = buckets.get(key)
        if bucket is None:
            buckets[key] = {
                **row,
                "open_ms": key,
            }
            continue
        bucket["high"] = max(bucket["high"], row["high"])
        bucket["low"] = min(bucket["low"], row["low"])
        bucket["close"] = row["close"]
        bucket["close_ms"] = max(bucket["close_ms"], row["close_ms"])
        bucket["volume"] += row["volume"]
        bucket["quote_volume"] += row["quote_volume"]
        bucket["trades"] += row["trades"]
    return [buckets[k] for k in sorted(buckets)]


def ms_to_utc(ms: int) -> str:
    """UTC ``YYYY-MM-DD HH:MM:SS`` for a Unix epoch in milliseconds."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ms / 1000.0))
