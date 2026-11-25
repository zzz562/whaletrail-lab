#!/usr/bin/env python3
"""WD 三家核心客户（立讯精密、蓝思科技、中际旭创）财务与产能深挖。

数据：
- 东方财富 F10：年度/三季度利润表、资产负债表、现金流量表、主要指标
- 东方财富 F10 主营构成：产品/地区拆分
- 巨潮资讯年报 PDF：前五大客户、子公司注册地/经营地、海外基地关键词

命令：
  projects/whaletrail/.venv/bin/python insights/scripts/wd-customers-deep-dive.py fetch
  projects/whaletrail/.venv/bin/python insights/scripts/wd-customers-deep-dive.py segments
  projects/whaletrail/.venv/bin/python insights/scripts/wd-customers-deep-dive.py reports
  projects/whaletrail/.venv/bin/python insights/scripts/wd-customers-deep-dive.py report
"""

from __future__ import annotations

import argparse
import io
import json
import re
import time
from pathlib import Path

import pandas as pd
import requests

REPO = Path(__file__).resolve().parents[2]
PROJECT = REPO / "projects" / "whaletrail"
DATA_DIR = REPO / "insights" / "data"
CACHE_DIR = PROJECT / "results" / "insights" / "wd_customers"

BASE = "https://datacenter.eastmoney.com/securities/api/data/v1/get"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Referer": "https://emweb.securities.eastmoney.com/",
    "X-Requested-With": "XMLHttpRequest",
}
CNINFO_QUERY = "http://www.cninfo.com.cn/new/hisAnnouncement/query"
CNINFO_STOCK = "http://www.cninfo.com.cn/new/data/szse_stock.json"
CNINFO_PDF = "http://static.cninfo.com.cn/"
CNINFO_HEADERS = {
    "User-Agent": HEADERS["User-Agent"],
    "Referer": "http://www.cninfo.com.cn/new/commonUrl/pageOfSearch?url=disclosure/list/search",
    "X-Requested-With": "XMLHttpRequest",
}

COMPANIES = [
    ("002475", "立讯精密"),
    ("300433", "蓝思科技"),
    ("300308", "中际旭创"),
]
PERIODS = [f"{year}-12-31" for year in range(2017, 2026)] + ["2026-09-30"]
REPORT_YEARS = [2019, 2022, 2025]
COUNTRIES = ["越南", "印度", "墨西哥", "泰国", "新加坡", "马来西亚", "印度尼西亚",
             "美国", "德国", "罗马尼亚", "匈牙利", "波兰", "巴西", "土耳其"]
PROVINCES = ["广东", "江苏", "浙江", "上海", "安徽", "江西", "湖南", "湖北", "河南",
             "四川", "重庆", "福建", "山东", "河北", "陕西", "贵州", "云南", "广西",
             "山西", "辽宁", "吉林", "黑龙江", "天津", "北京", "海南", "宁夏", "新疆"]


def _session() -> requests.Session:
    session = requests.Session()
    session.trust_env = False
    return session


def _get(session: requests.Session, report: str, secucode: str, period: str,
         columns: str) -> dict:
    params = {
        "reportName": report,
        "columns": columns,
        "filter": f'(SECUCODE="{secucode}")(REPORT_DATE=\'{period}\')',
        "pageNumber": 1,
        "pageSize": 5,
        "source": "HSF10",
        "client": "PC",
    }
    for attempt in range(4):
        try:
            payload = session.get(BASE, params=params, headers=HEADERS, timeout=30).json()
            rows = (payload.get("result") or {}).get("data") or []
            return rows[0] if rows else {}
        except Exception:
            if attempt == 3:
                return {}
            time.sleep(1.2 * (attempt + 1))
    return {}


def fetch() -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    session = _session()
    rows = []
    for code, name in COMPANIES:
        secucode = f"{code}.SZ"
        for period in PERIODS:
            income = _get(session, "RPT_F10_FINANCE_GINCOME", secucode, period,
                          "TOTAL_OPERATE_INCOME,OPERATE_COST,RESEARCH_EXPENSE,SALE_EXPENSE,"
                          "MANAGE_EXPENSE,FINANCE_EXPENSE,OPERATE_PROFIT,PARENT_NETPROFIT,"
                          "DEDUCT_PARENT_NETPROFIT")
            balance = _get(session, "RPT_F10_FINANCE_GBALANCE", secucode, period,
                           "FIXED_ASSET,CIP,INVENTORY,ACCOUNTS_RECE,MONETARYFUNDS,"
                           "TOTAL_ASSETS,TOTAL_LIABILITIES,TOTAL_PARENT_EQUITY,TOTAL_EQUITY")
            cash = _get(session, "RPT_F10_FINANCE_GCASHFLOW", secucode, period,
                        "CONSTRUCT_LONG_ASSET,NETCASH_OPERATE,PAY_STAFF_CASH")
            main = _get(session, "RPT_F10_FINANCE_MAINFINADATA", secucode, period,
                        "STAFF_NUM,ROEJQ,XSMLL,XSJLL,EPSJB")
            row = {"code": code, "name": name, "period": period,
                   "year": int(period[:4]),
                   "quarter": "Q3" if period.endswith("09-30") else "A"}
            row.update({k.lower(): v for k, v in {**income, **balance, **cash, **main}.items()})
            rows.append(row)
            time.sleep(0.12)
        print(f"[fetch] {name} done", flush=True)
    frame = pd.DataFrame(rows)
    frame.to_csv(DATA_DIR / "wd_customers_financials.csv", index=False)
    print(f"[fetch] wrote {len(frame)} rows")


def segments() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    session = _session()
    rows = []
    for code, name in COMPANIES:
        secucode = f"{code}.SZ"
        for year in REPORT_YEARS:
            params = {
                "reportName": "RPT_F10_FN_MAINOP",
                "columns": "SECUCODE,SECURITY_NAME_ABBR,MAINOP_TYPE,REPORT_DATE,ITEM_NAME,"
                           "MAIN_BUSINESS_INCOME,MAIN_BUSINESS_COST,GROSS_RPOFIT_RATIO,"
                           "MBI_RATIO,TOTAL_BUSINESS_INCOME",
                "filter": f'(SECUCODE="{secucode}")(REPORT_DATE=\'{year}-12-31\')',
                "pageNumber": 1, "pageSize": 500, "source": "HSF10", "client": "PC",
            }
            payload = session.get(BASE, params=params, headers=HEADERS, timeout=30).json()
            for item in (payload.get("result") or {}).get("data") or []:
                rows.append({
                    "code": code, "name": name, "year": year,
                    "type_code": item.get("MAINOP_TYPE"),
                    "item": item.get("ITEM_NAME"),
                    "revenue": item.get("MAIN_BUSINESS_INCOME"),
                    "cost": item.get("MAIN_BUSINESS_COST"),
                    "gross_margin": item.get("GROSS_RPOFIT_RATIO"),
                    "ratio": item.get("MBI_RATIO"),
                })
            time.sleep(0.2)
        print(f"[segments] {name} done", flush=True)
    frame = pd.DataFrame(rows)
    frame["type"] = frame["type_code"].map({"1": "行业", "2": "产品", "3": "地区", "4": "销售模式"})
    frame.to_csv(DATA_DIR / "wd_customers_segments.csv", index=False)
    print(f"[segments] wrote {len(frame)} rows")


def _query(session: requests.Session, stock: str, date: str) -> dict:
    data = {
        "pageNum": 1, "pageSize": 50, "column": "szse", "tabName": "fulltext",
        "plate": "", "stock": stock, "searchkey": "", "secDate": date,
        "category": "category_ndbg_szsh", "trade": "", "seDate": date,
        "sortName": "", "sortType": "", "isHLtitle": "true",
    }
    for attempt in range(4):
        try:
            return session.post(CNINFO_QUERY, data=data, headers=CNINFO_HEADERS, timeout=30).json()
        except Exception:
            if attempt == 3:
                return {}
            time.sleep(1.5 * (attempt + 1))
    return {}


def _pdf_text(session: requests.Session, url: str) -> str:
    from pypdf import PdfReader
    resp = session.get(url, headers={"User-Agent": HEADERS["User-Agent"]}, timeout=180)
    resp.raise_for_status()
    reader = PdfReader(io.BytesIO(resp.content))
    return "".join((page.extract_text() or "") for page in reader.pages)


def reports() -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    session = _session()
    stocks = {str(row["code"]): row for row in
              session.get(CNINFO_STOCK, headers=CNINFO_HEADERS, timeout=30).json()["stockList"]}
    concentration = []
    footprint = []
    snippets = {}
    for code, name in COMPANIES:
        stock = stocks[code]
        for year in REPORT_YEARS:
            date = f"{year + 1}-01-01~{year + 1}-12-31"
            payload = _query(session, f"{code},{stock['orgId']}", date)
            candidates = []
            for ann in payload.get("announcements") or []:
                title = re.sub(r"</?em>", "", ann.get("announcementTitle") or "").replace(" ", "")
                if f"{year}年年度报告" in title and "摘要" not in title \
                        and "英文" not in title and "English" not in title:
                    candidates.append(ann)
            if not candidates:
                print(f"[reports] {name} {year} no annual report")
                continue
            candidates.sort(key=lambda a: str(a.get("announcementTime") or ""), reverse=True)
            ann = candidates[0]
            text = _pdf_text(session, CNINFO_PDF + ann["adjunctUrl"])
            print(f"[reports] {name} {year} {len(text):,} chars", flush=True)

            top5 = re.search(r"前五名客户合计销售金额占年度销售总额比例\s*([\d.]+)%", text)
            top5_amount = re.search(r"前五名客户合计销售金额[（(]元[)）]\s*([\d,]+\.\d+)", text)
            idx = text.find("公司前 5 大客户资料")
            if idx < 0:
                idx = text.find("公司前5大客户资料")
            sub = text[idx: idx + 700] if idx >= 0 else ""
            pairs = re.findall(r"([\d,]{6,}\.\d{2})\s*([\d.]+)%", sub)
            first_amount, first_pct = (pairs[0] if pairs else (None, None))
            concentration.append({
                "code": code, "name": name, "year": year,
                "top5_amount": float(top5_amount.group(1).replace(",", "")) if top5_amount else None,
                "top5_pct": float(top5.group(1)) if top5 else None,
                "top1_amount": float(first_amount.replace(",", "")) if first_amount else None,
                "top1_pct": float(first_pct) if first_pct else None,
            })

            start = text.find("企业集团的构成")
            end = text.find("重要的非全资子公司", start) if start >= 0 else -1
            section = text[start:end] if start >= 0 and end > start else ""
            row = {"code": code, "name": name, "year": year,
                   "section_chars": len(section)}
            for country in COUNTRIES:
                row[f"sec_{country}"] = section.count(country)
                row[f"txt_{country}"] = text.count(country)
            row["txt_立臻"] = text.count("立臻")
            footprint.append(row)

            hits = {}
            for keyword in ["越南", "印度", "墨西哥", "泰国", "立臻"]:
                contexts = []
                for match in re.finditer(keyword, text):
                    window = text[max(0, match.start() - 100): match.start() + 160]
                    if any(w in window for w in ("基地", "工厂", "产能", "生产", "子公司", "制造")):
                        contexts.append(window.replace("\n", " "))
                    if len(contexts) >= 3:
                        break
                hits[keyword] = contexts
            snippets[f"{name} {year}"] = hits
            time.sleep(0.5)
    pd.DataFrame(concentration).to_csv(DATA_DIR / "wd_customers_concentration.csv", index=False)
    pd.DataFrame(footprint).to_csv(DATA_DIR / "wd_customers_footprint.csv", index=False)
    (DATA_DIR / "wd_customers_footprint_contexts.json").write_text(
        json.dumps(snippets, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[reports] wrote {len(concentration)} concentration rows, {len(footprint)} footprint rows")


def report() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    frame = pd.read_csv(DATA_DIR / "wd_customers_financials.csv")
    frame["revenue_yi"] = frame["total_operate_income"] / 1e8
    frame["net_profit_yi"] = frame["parent_netprofit"] / 1e8
    frame["capex_yi"] = frame["construct_long_asset"] / 1e8
    frame["ocf_yi"] = frame["netcash_operate"] / 1e8
    frame["labor_yi"] = frame["pay_staff_cash"] / 1e8
    frame["gross_margin"] = (frame["total_operate_income"] - frame["operate_cost"]) \
        / frame["total_operate_income"] * 100
    frame["net_margin"] = frame["parent_netprofit"] / frame["total_operate_income"] * 100
    frame["capex_ratio"] = frame["construct_long_asset"] / frame["total_operate_income"] * 100
    frame["labor_ratio"] = frame["pay_staff_cash"] / frame["total_operate_income"] * 100
    frame["rd_ratio"] = frame["research_expense"] / frame["total_operate_income"] * 100
    frame["debt_ratio"] = frame["total_liabilities"] / frame["total_assets"] * 100
    frame["fixed_asset_turnover"] = frame["total_operate_income"] / frame["fixed_asset"]
    frame["roe"] = frame["roejq"]
    frame = frame.sort_values(["code", "period"])

    # Average headcount and per-capita labor cash.
    frame["avg_staff"] = frame.groupby("code")["staff_num"].transform(
        lambda s: (s + s.shift(1)) / 2)
    frame["pay_per_emp"] = frame["pay_staff_cash"] / frame["avg_staff"]
    frame["revenue_per_emp"] = frame["total_operate_income"] / frame["avg_staff"]
    frame.to_csv(DATA_DIR / "wd_customers_derived.csv", index=False)

    annual = frame[frame["quarter"] == "A"]
    cols = ["name", "year", "revenue_yi", "net_profit_yi", "gross_margin", "net_margin",
            "capex_yi", "labor_yi", "labor_ratio", "rd_ratio", "staff_num",
            "pay_per_emp", "revenue_per_emp", "debt_ratio", "roe"]
    print("\n[annual] 2018/2022/2024/2025")
    show = annual[annual["year"].isin([2018, 2022, 2024, 2025])][cols].copy()
    for col in ("revenue_yi", "net_profit_yi", "capex_yi", "labor_yi"):
        show[col] = show[col].round(1)
    for col in ("gross_margin", "net_margin", "labor_ratio", "rd_ratio", "debt_ratio", "roe"):
        show[col] = show[col].round(1)
    show["pay_per_emp"] = (show["pay_per_emp"] / 1e4).round(1)
    show["revenue_per_emp"] = (show["revenue_per_emp"] / 1e4).round(1)
    print(show.to_string(index=False))

    print("\n[2026Q3]")
    q = frame[frame["quarter"] == "Q3"][
        ["name", "revenue_yi", "net_profit_yi", "gross_margin", "net_margin",
         "capex_yi", "labor_yi", "labor_ratio"]].round(1)
    print(q.to_string(index=False))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["fetch", "segments", "reports", "report"])
    args = parser.parse_args()
    if args.command == "fetch":
        fetch()
    elif args.command == "segments":
        segments()
    elif args.command == "reports":
        reports()
    else:
        report()


if __name__ == "__main__":
    main()
