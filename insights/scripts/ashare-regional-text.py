#!/usr/bin/env python3
"""A股公告 / 年报文本里的产能转移与异地投资信号。

两个测试：
1. 巨潮资讯公告标题检索：按年统计「设立子公司 / 搬迁 / 产能转移 / 异地」
   公告数量，并把「设立子公司」事件按公司总部的省份归类。
2. 抽样下载年报 PDF，统计内陆省份与海外基地的出现频次，抽取与
   「基地/子公司/项目/工厂/产能/建设/投产/搬迁」同窗的上下文。

Usage:
  projects/whaletrail/.venv/bin/python insights/scripts/ashare-regional-text.py announcements
  projects/whaletrail/.venv/bin/python insights/scripts/ashare-regional-text.py annualreports
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

import pandas as pd
import requests

REPO = Path(__file__).resolve().parents[2]
PROJECT = REPO / "projects" / "whaletrail"
DB_PATH = PROJECT / "results" / "whaletrail.db"
CACHE_DIR = PROJECT / "results" / "insights"
DATA_DIR = REPO / "insights" / "data"

CNINFO_QUERY = "http://www.cninfo.com.cn/new/hisAnnouncement/query"
CNINFO_STOCK = "http://www.cninfo.com.cn/new/data/szse_stock.json"
CNINFO_PDF = "http://static.cninfo.com.cn/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Referer": "http://www.cninfo.com.cn/new/commonUrl/pageOfSearch?url=disclosure/list/search",
    "X-Requested-With": "XMLHttpRequest",
}

KEYWORDS = ["设立子公司", "搬迁", "产能转移", "异地投资", "新设子公司"]
PROVINCES = [
    "江苏", "广东", "浙江", "上海", "福建", "山东", "天津", "河北", "辽宁", "海南",
    "安徽", "河南", "湖北", "湖南", "江西", "山西", "四川", "重庆", "陕西", "云南",
    "贵州", "广西", "内蒙古", "新疆", "甘肃", "宁夏", "青海", "西藏", "黑龙江", "吉林",
    "北京", "台湾", "香港",
]
OVERSEAS = ["越南", "印度", "泰国", "墨西哥", "匈牙利", "印度尼西亚", "马来西亚", "波兰",
            "土耳其", "巴西", "美国", "德国", "新加坡", "西班牙", "摩洛哥"]
RELOCATION = ["搬迁", "产能转移", "异地", "新设", "新建", "投产", "扩产", "生产基地"]
FACILITY = ["基地", "子公司", "项目", "工厂", "产能", "建设", "投产", "搬迁", "扩产"]

SAMPLE_CODES = [
    "002463", "603626", "002384", "600487", "002475", "600584", "002156", "688599",
    "000301", "688472", "000725", "600585", "603166", "002371", "300433",
]


def _session() -> requests.Session:
    s = requests.Session()
    s.trust_env = False
    return s


def _query(session: requests.Session, *, stock: str = "", searchkey: str = "",
           date: str = "", category: str = "", page: int = 1) -> dict:
    data = {
        "pageNum": page, "pageSize": 30, "column": "szse", "tabName": "fulltext",
        "plate": "", "stock": stock, "searchkey": searchkey, "secDate": date,
        "category": category, "trade": "", "seDate": date,
        "sortName": "", "sortType": "", "isHLtitle": "true",
    }
    for attempt in range(4):
        try:
            resp = session.post(CNINFO_QUERY, data=data, headers=HEADERS, timeout=30)
            return resp.json()
        except Exception:
            if attempt == 3:
                raise
            time.sleep(1.5 * (attempt + 1))
    return {}


def _clean_title(text: str) -> str:
    return re.sub(r"</?em>", "", text or "")


def _title_province(title: str) -> str:
    for province in PROVINCES:
        if re.search(rf"(?:在|于|落户|位于){province}", title) or \
           re.search(rf"{province}(?:省|市)", title):
            return province
    return ""


def announcement_counts() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    session = _session()
    rows = []
    for keyword in [""] + KEYWORDS:
        for year in range(2018, 2026):
            payload = _query(session, searchkey=keyword, date=f"{year}-01-01~{year}-12-31")
            total = int(payload.get("totalAnnouncement") or 0)
            rows.append({"keyword": keyword or "(all)", "year": year, "announcements": total})
            print(f"[ann] {keyword or '(all)'} {year}: {total}", flush=True)
            time.sleep(0.25)
    out = pd.DataFrame(rows)
    out.to_csv(DATA_DIR / "announcement_keyword_counts.csv", index=False)


def establish_events() -> None:
    """All '设立子公司' announcements 2018-2025, joined to HQ province."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / "establish_subsidiary_events.csv"
    session = _session()
    rows = []
    for year in range(2018, 2026):
        date = f"{year}-01-01~{year}-12-31"
        first = _query(session, searchkey="设立子公司", date=date)
        pages = int(first.get("totalpages") or 0)
        collected = 0
        for page in range(1, pages + 1):
            payload = first if page == 1 else _query(session, searchkey="设立子公司",
                                                      date=date, page=page)
            for ann in payload.get("announcements") or []:
                rows.append({
                    "year": year,
                    "code": str(ann.get("secCode") or ""),
                    "name": ann.get("secName"),
                    "title": _clean_title(ann.get("announcementTitle") or ""),
                    "date": str(ann.get("announcementTime") or ""),
                })
                collected += 1
            time.sleep(0.2)
        print(f"[events] {year}: pages={pages} rows={collected}", flush=True)
    frame = pd.DataFrame(rows).drop_duplicates()
    frame["title_province"] = frame["title"].map(_title_province)
    frame.to_csv(cache, index=False)

    conn = sqlite3.connect(str(DB_PATH))
    try:
        ind = pd.read_sql_query("SELECT code, industry FROM ashare_industry", conn)
        uni = pd.read_sql_query("SELECT code, name, ipo_date FROM ashare_universe", conn)
    finally:
        conn.close()
    ind["code6"] = ind["code"].str[-6:]
    frame = frame.merge(ind[["code6", "industry"]], left_on="code", right_on="code6", how="left")
    frame["is_manufacturing"] = frame["industry"].astype(str).str.startswith("C")
    org_path = CACHE_DIR / "orginfo_all.csv"
    if org_path.exists():
        org = pd.read_csv(org_path, dtype={"SECURITY_CODE": str})
        org["code6"] = org["SECURITY_CODE"].str.zfill(6)
        frame = frame.merge(org[["code6", "PROVINCE"]], on="code6", how="left")
    else:
        frame["PROVINCE"] = None
    frame.to_csv(cache, index=False)

    mfg = frame[frame["is_manufacturing"]]
    print(f"\n[events] total={len(frame):,} manufacturing={len(mfg):,} "
          f"province_mapped={mfg['PROVINCE'].notna().mean():.1%}")
    by_year = frame.groupby("year").size()
    mfg_year = mfg.groupby("year").size()
    print(pd.DataFrame({"all": by_year, "manufacturing": mfg_year,
                        "mfg_share_%": (mfg_year / by_year * 100).round(1)}).to_string())
    by_prov = mfg.groupby("PROVINCE").size().sort_values(ascending=False)
    print("\n[events] 制造业「设立子公司」公告数（2018-2025，按总部省份）")
    print(by_prov.head(15).to_string())
    by_prov.rename("announcements").rename_axis("province").to_csv(
        DATA_DIR / "establish_subsidiary_by_province.csv")

    located = mfg[mfg["title_province"] != ""]
    cross = located[located["title_province"] != located["PROVINCE"]]
    print(f"\n[events] 标题含地点：{len(located):,} 条，其中异地（≠总部省份）{len(cross):,} 条")
    print(cross.groupby(["year"]).size().to_string())
    print("\n[events] 异地设立子公司标题中的目的地 Top 10")
    print(cross.groupby("title_province").size().sort_values(ascending=False).head(10).to_string())
    cross[["year", "code", "name", "PROVINCE", "title_province", "title"]].to_csv(
        DATA_DIR / "establish_subsidiary_cross_province.csv", index=False)


def _pdf_text(session: requests.Session, url: str) -> tuple[str, int]:
    from pypdf import PdfReader  # optional dependency; installed in /tmp/pdflib for this test
    resp = session.get(url, headers={"User-Agent": HEADERS["User-Agent"]}, timeout=120)
    resp.raise_for_status()
    reader = PdfReader(io.BytesIO(resp.content))
    text = "".join((page.extract_text() or "") for page in reader.pages)
    return text, len(reader.pages)


def annual_reports() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    session = _session()
    stocks = {str(row["code"]): row for row in
              session.get(CNINFO_STOCK, headers=HEADERS, timeout=30).json()["stockList"]}
    rows = []
    snippets: dict[str, list[dict]] = {}
    for code in SAMPLE_CODES:
        stock = stocks.get(code)
        if not stock:
            print(f"[report] {code} not in cninfo list")
            continue
        payload = _query(session, stock=f"{code},{stock['orgId']}", category="category_ndbg_szsh",
                         date="2025-01-01~2025-12-31")
        anns = payload.get("announcements") or []
        annual = []
        for ann in anns:
            title = _clean_title(ann.get("announcementTitle") or "").replace(" ", "")
            if "2024年年度报告" in title and "摘要" not in title and "英文" not in title \
                    and "English" not in title:
                annual.append(ann)
        if not annual:
            print(f"[report] {code} {stock['zwjc']} no 2024 annual report found")
            continue
        annual.sort(key=lambda a: str(a.get("announcementTime") or ""), reverse=True)
        ann = annual[0]
        title = _clean_title(ann.get("announcementTitle") or "")
        print(f"[report] {code} {stock['zwjc']} {title}", flush=True)
        try:
            text, pages = _pdf_text(session, CNINFO_PDF + ann["adjunctUrl"])
        except Exception as exc:
            print(f"  !! extract failed: {exc}")
            continue
        provinces = {p: text.count(p) for p in PROVINCES}
        overseas = {p: text.count(p) for p in OVERSEAS}
        relocation = {k: text.count(k) for k in RELOCATION}
        rows.append({
            "code": code, "name": stock["zwjc"], "report": title, "pages": pages,
            "chars": len(text),
            "province_mentions": sum(provinces.values()),
            "top_provinces": ",".join(f"{k}:{v}" for k, v in
                                      sorted(provinces.items(), key=lambda kv: -kv[1])[:6]),
            "overseas_mentions": sum(overseas.values()),
            "top_overseas": ",".join(f"{k}:{v}" for k, v in
                                     sorted(overseas.items(), key=lambda kv: -kv[1])[:4]),
            "relocation_mentions": sum(relocation.values()),
            "relocation_detail": ",".join(f"{k}:{v}" for k, v in relocation.items()),
        })
        hits = []
        sentences = re.split(r"[。\n]", text)
        for province in provinces:
            if province in ("江苏", "上海", "北京", "广东", "浙江"):
                continue
            for sentence in sentences:
                if province not in sentence or not any(w in sentence for w in FACILITY):
                    continue
                if any(w in sentence for w in ("私募", "基金", "证券", "调研", "会议", "董事")):
                    continue
                hits.append({"province": province, "context": sentence.strip()[:220]})
                break
        snippets[f"{code} {stock['zwjc']}"] = hits[:12]

        # Subsidiary-registration table (年报附注「企业集团的构成」) when parseable.
        start = text.find("企业集团的构成")
        if start < 0:
            start = text.find("企业集团构成")
        end = text.find("重要的非全资子公司", start) if start >= 0 else -1
        register_text = text[start:end] if start >= 0 and end > start else ""
        domestic = re.findall(r"中国([\u4e00-\u9fa5]{2,3}省)", register_text)
        if not domestic:
            domestic = re.findall(r"中国([\u4e00-\u9fa5]{2,3}省)", text)
        rows[-1]["subsidiary_table_chars"] = len(register_text)
        rows[-1]["subsidiary_provinces"] = ",".join(
            f"{k}:{v}" for k, v in pd.Series(domestic).value_counts().head(8).items())
        time.sleep(0.5)
    pd.DataFrame(rows).to_csv(DATA_DIR / "annual_report_text_signals.csv", index=False)
    (DATA_DIR / "annual_report_contexts.json").write_text(
        json.dumps(snippets, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[report] wrote {len(rows)} reports; snippets for {len(snippets)} companies")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["announcements", "events", "annualreports"])
    args = parser.parse_args()
    if args.command == "announcements":
        announcement_counts()
    elif args.command == "events":
        establish_events()
    else:
        annual_reports()


if __name__ == "__main__":
    main()
