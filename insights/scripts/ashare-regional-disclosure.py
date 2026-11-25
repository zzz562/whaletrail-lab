#!/usr/bin/env python3
"""A股「分地区」主营构成披露覆盖率测试。

东方财富 F10 ``RPT_F10_FN_MAINOP``（MAINOP_TYPE=3）是年报「主营业务分地区」
的结构化版本。本脚本对制造业样本逐年判断披露粒度：

- ``province``      出现省名或地级市名（可直接用于区域转移）
- ``broad``         只到华东/华南/华北/华中/西南/西北/东北
- ``domestic_overseas`` 只有境内/境外、国内/国外
- ``none``          没有分地区口径

Usage:
  projects/whaletrail/.venv/bin/python insights/scripts/ashare-regional-disclosure.py --sample 300
"""

from __future__ import annotations

import argparse
import sqlite3
import time
from pathlib import Path

import pandas as pd
import requests

REPO = Path(__file__).resolve().parents[2]
PROJECT = REPO / "projects" / "whaletrail"
DB_PATH = PROJECT / "results" / "whaletrail.db"
CACHE_DIR = PROJECT / "results" / "insights"
DATA_DIR = REPO / "insights" / "data"

BASE = "https://datacenter.eastmoney.com/securities/api/data/v1/get"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://emweb.securities.eastmoney.com/",
}

PROVINCE_WORDS = [
    "江苏", "广东", "浙江", "上海", "福建", "山东", "天津", "河北", "辽宁", "海南",
    "安徽", "河南", "湖北", "湖南", "江西", "山西", "四川", "重庆", "陕西", "云南",
    "贵州", "广西", "内蒙古", "新疆", "甘肃", "宁夏", "青海", "西藏", "黑龙江", "吉林",
    "北京",
]
CITY_WORDS = [
    "苏州", "昆山", "无锡", "常州", "南京", "南通", "扬州", "镇江", "泰州", "盐城",
    "东莞", "佛山", "深圳", "广州", "珠海", "惠州", "宁波", "温州", "绍兴", "嘉兴",
    "合肥", "芜湖", "成都", "绵阳", "武汉", "郑州", "南昌", "长沙", "西安", "贵阳",
]
BROAD_WORDS = ["华东", "华南", "华北", "华中", "西南", "西北", "东北"]
DOMESTIC_WORDS = ["境内", "境外", "国内", "国外", "内销", "外销", "中国大陆", "海外",
                  "其他地区", "其他(补充)"]


def classify(items: list[str]) -> str:
    text = "|".join(items)
    if any(w in text for w in PROVINCE_WORDS):
        return "province"
    if any(w in text for w in CITY_WORDS):
        return "city"
    if any(w in text for w in BROAD_WORDS):
        return "broad"
    if any(w in text for w in DOMESTIC_WORDS):
        return "domestic_overseas"
    return "none"


def _session() -> requests.Session:
    s = requests.Session()
    s.trust_env = False
    return s


def fetch_mainop(session: requests.Session, code6: str, retries: int = 4) -> list[dict]:
    secucode = f"{code6}.SH" if code6[0] == "6" else f"{code6}.SZ"
    params = {
        "reportName": "RPT_F10_FN_MAINOP",
        "columns": "SECURITY_CODE,SECURITY_NAME_ABBR,MAINOP_TYPE,REPORT_DATE,ITEM_NAME,"
                   "MAIN_BUSINESS_INCOME,MBI_RATIO",
        "filter": f'(SECUCODE="{secucode}")(MAINOP_TYPE="3")(REPORT_DATE>=\'2017-12-31\')',
        "pageNumber": 1,
        "pageSize": 500,
        "source": "HSF10",
        "client": "PC",
    }
    for attempt in range(retries):
        try:
            resp = session.get(BASE, params=params, headers=HEADERS, timeout=30)
            payload = resp.json()
            result = payload.get("result") or {}
            return result.get("data") or []
        except Exception:
            if attempt == retries - 1:
                return []
            time.sleep(1.2 * (attempt + 1))
    return []


def sample_codes(n_random: int) -> pd.DataFrame:
    conn = sqlite3.connect(str(DB_PATH))
    try:
        base = pd.read_sql_query(
            """SELECT i.code, i.name, i.industry, b.board_name
               FROM ashare_industry i
               LEFT JOIN board_members b ON b.code = i.code
                    AND b.board_type = 'region_em'
                    AND b.snapshot_date = (SELECT MAX(snapshot_date) FROM board_members
                                           WHERE board_type = 'region_em')
               WHERE i.industry LIKE 'C%'""",
            conn,
        )
    finally:
        conn.close()
    base["province"] = base["board_name"].str.replace("板块", "", regex=False)
    base["code6"] = base["code"].str[-6:]
    jiangsu = base[base["province"] == "江苏"]
    electronics = base[base["industry"].str.startswith("C39")]
    forced = pd.concat([jiangsu, electronics]).drop_duplicates("code")
    rest = base.drop(forced.index).sample(min(n_random, len(base) - len(forced)), random_state=42)
    return pd.concat([forced, rest]).drop_duplicates("code").reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", type=int, default=300, help="additional random manufacturers")
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / "mainop_disclosure.jsonl"
    sample = sample_codes(args.sample)
    done: set[str] = set()
    if cache.exists() and not args.refresh:
        prev = pd.read_json(cache, lines=True)
        prev["code"] = prev["code"].astype(str).str.zfill(6)
        prev["granularity"] = prev["items"].fillna("").map(
            lambda s: classify(str(s).split("|")))
        done = set(prev["code"])
        records = prev.to_dict("records")
    else:
        records = []
    print(f"[disclosure] sample={len(sample):,} cached={len(done):,}")

    session = _session()
    appended = 0
    for idx, row in enumerate(sample.itertuples(), start=1):
        if row.code6 in done:
            continue
        rows = fetch_mainop(session, row.code6)
        by_year: dict[int, list[str]] = {}
        for item in rows:
            date = str(item.get("REPORT_DATE") or "")
            if not date.endswith("12-31 00:00:00"):
                continue
            year = int(date[:4])
            by_year.setdefault(year, []).append(str(item.get("ITEM_NAME") or ""))
        for year, items in by_year.items():
            records.append({
                "code": row.code6,
                "name": row.name,
                "industry": row.industry,
                "province": row.province if isinstance(row.province, str) else "",
                "year": year,
                "n_items": len(items),
                "granularity": classify(items),
                "items": "|".join(sorted(set(items)))[:300],
            })
        appended += 1
        if appended % 100 == 0:
            pd.DataFrame(records).to_json(cache, orient="records", lines=True, force_ascii=False)
            print(f"[disclosure] {idx}/{len(sample)} fetched", flush=True)
        time.sleep(0.12)

    frame = pd.DataFrame(records)
    frame.to_json(cache, orient="records", lines=True, force_ascii=False)
    if frame.empty:
        print("[disclosure] no rows")
        return
    slim = frame.drop(columns=["items"]).copy()
    slim.to_csv(DATA_DIR / "mainop_disclosure_sample.csv", index=False)

    summary = (
        frame.groupby(["year", "granularity"]).size().unstack(fill_value=0)
        .reindex(columns=["province", "city", "broad", "domestic_overseas", "none"], fill_value=0)
    )
    summary["total"] = summary.sum(axis=1)
    for col in ("province", "city", "broad", "domestic_overseas", "none"):
        summary[f"{col}_pct"] = (summary[col] / summary["total"] * 100).round(1)
    print("\n[disclosure] 披露粒度（公司-年）")
    print(summary.to_string())
    summary.to_csv(DATA_DIR / "mainop_disclosure_summary.csv")

    latest = frame[frame["year"] == frame["year"].max()]
    print(f"\n[disclosure] {frame['year'].max()} 年明细：")
    print(latest.groupby("granularity")["code"].nunique().to_string())
    prov = latest[latest["granularity"] == "province"]
    print(f"\n[disclosure] 省级/城市级样本 {len(prov)} 家，示例：")
    print(prov[["name", "industry", "items"]].head(20).to_string(index=False))


if __name__ == "__main__":
    main()
