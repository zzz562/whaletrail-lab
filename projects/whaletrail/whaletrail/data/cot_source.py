"""CFTC Commitments of Traders (COT) source for gold positioning.

Free Socrata API, no key.  Uses the disaggregated futures-only dataset
(``72hh-3qpy``) and COMEX gold contract code ``088691``.  Reports are
weekly (positions as of the prior Tuesday, published Friday).
"""

from __future__ import annotations

import time
from typing import Any

import requests

BASE_URL = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
DEFAULT_CONTRACT = "088691"
HEADERS = {"User-Agent": "WhaleTrail/0.1 (+local gold research)"}


def fetch_page(
    contract: str = DEFAULT_CONTRACT,
    *,
    limit: int = 1000,
    offset: int = 0,
    start_date: str | None = None,
) -> list[dict[str, Any]]:
    """Return one page of raw COT rows (newest first)."""
    where = f"cftc_contract_market_code='{contract}'"
    if start_date:
        where += f" AND report_date_as_yyyy_mm_dd >= '{start_date}T00:00:00'"
    params: dict[str, Any] = {
        "$where": where,
        "$order": "report_date_as_yyyy_mm_dd DESC",
        "$limit": limit,
        "$offset": offset,
    }
    for attempt in range(3):
        if attempt:
            time.sleep(1.0 * attempt)
        try:
            resp = requests.get(BASE_URL, params=params, headers=HEADERS, timeout=30)
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
            data = resp.json()
            return data if isinstance(data, list) else []
        except (requests.RequestException, ValueError) as exc:
            if attempt == 2:
                raise RuntimeError(f"CFTC COT fetch failed: {exc}") from exc
    return []


def normalize(row: dict[str, Any]) -> dict[str, Any]:
    """Map a raw Socrata row to the ``cot_reports`` columns."""

    def num(key: str) -> float | None:
        val = row.get(key)
        try:
            return float(val)
        except (TypeError, ValueError):
            return None

    raw_date = str(row.get("report_date_as_yyyy_mm_dd", ""))
    return {
        "contract_code": str(row.get("cftc_contract_market_code", DEFAULT_CONTRACT)),
        "report_date": raw_date[:10],
        "open_interest": num("open_interest_all"),
        "managed_long": num("m_money_positions_long_all"),
        "managed_short": num("m_money_positions_short_all"),
        "producer_long": num("prod_merc_positions_long"),
        "producer_short": num("prod_merc_positions_short"),
        "swap_long": num("swap_positions_long_all"),
        "swap_short": num("swap__positions_short_all"),
        "source": "cftc",
    }


def fetch_all(
    contract: str = DEFAULT_CONTRACT,
    start_date: str | None = None,
) -> list[dict[str, Any]]:
    """Paginate all COT rows for *contract* since *start_date* (inclusive)."""
    out: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = fetch_page(contract, limit=1000, offset=offset, start_date=start_date)
        if not page:
            break
        out.extend(normalize(row) for row in page)
        if len(page) < 1000:
            break
        offset += len(page)
    return out
