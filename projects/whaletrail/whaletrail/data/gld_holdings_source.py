"""SPDR Gold Shares (GLD) holdings source.

The official historical archive is an XLSX with daily trust totals back to
2004.  We keep the trust-level columns that describe ETF gold flows:
total ounces, tonnes, NAV per share, closing price, share volume, and total
trust NAV.
"""

from __future__ import annotations

import io
import os
from typing import Any

import pandas as pd
import requests

ARCHIVE_URL = (
    "https://api.spdrgoldshares.com/api/v1/historical-archive"
    "?product={product}&exchange=NYSE&lang=en"
)
SHEET = "US GLD Historical Archive"
HEADERS = {"User-Agent": "WhaleTrail/0.1 (+local gold research)"}

_COLUMNS = {
    "Date": "date_raw",
    "Closing Price": "closing_price",
    "NAV/Share at 10:30am NYT": "nav_per_share",
    "Daily Share Volume": "share_volume",
    "Total Ounces of Gold in the Trust": "total_ounces",
    "Tonnes of Gold": "tonnes",
    "Total Net Asset Value in the Trust": "total_nav",
}


def proxy_url() -> str:
    return (
        os.environ.get("WT_PROXY_URL")
        or os.environ.get("HTTPS_PROXY")
        or "http://127.0.0.1:7892"
    )


def fetch_archive(product: str = "gld") -> list[dict[str, Any]]:
    """Download and parse the GLD historical archive into normalized rows."""
    url = ARCHIVE_URL.format(product=product)
    resp = None
    for attempt in range(2):
        try:
            if attempt == 0:
                resp = requests.get(url, headers=HEADERS, timeout=60)
            else:
                proxies = {"http": proxy_url(), "https": proxy_url()}
                resp = requests.get(url, headers=HEADERS, timeout=60, proxies=proxies)
            if resp.status_code == 200:
                break
        except requests.RequestException:
            continue
    if resp is None or resp.status_code != 200:
        raise RuntimeError(f"GLD archive fetch failed: {resp.status_code if resp else 'no response'}")

    df = pd.read_excel(io.BytesIO(resp.content), sheet_name=SHEET, engine="openpyxl")
    df = df.rename(columns=_COLUMNS)
    keep = ["date_raw", "closing_price", "nav_per_share", "share_volume",
            "total_ounces", "tonnes", "total_nav"]
    df = df[[c for c in keep if c in df.columns]]
    dates = pd.to_datetime(df["date_raw"], format="%d-%b-%Y", errors="coerce")
    df["trade_date"] = dates.dt.strftime("%Y-%m-%d")
    df = df[df["trade_date"].notna()]

    rows: list[dict[str, Any]] = []
    for _, r in df.iterrows():
        row = {
            "symbol": product.upper(),
            "trade_date": r["trade_date"],
            "closing_price": _num(r.get("closing_price")),
            "nav_per_share": _num(r.get("nav_per_share")),
            "share_volume": _num(r.get("share_volume")),
            "total_ounces": _num(r.get("total_ounces")),
            "tonnes": _num(r.get("tonnes")),
            "total_nav": _num(r.get("total_nav")),
            "source": "spdr",
        }
        rows.append(row)
    return rows


def _num(val: Any) -> float | None:
    try:
        if pd.isna(val):
            return None
        return float(val)
    except (TypeError, ValueError):
        return None
