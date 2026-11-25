#!/usr/bin/env python3
"""A股制造业区域转移：总部省份口径的年度财务面板。

数据源：东方财富 F10 数据中心（只读 HTTP），本地 SQLite 提供行业、上市日、
地域板块映射。抓取的是**合并报表**的营收、固定资产、购建长期资产支付的现金，
按公司注册地/总部所在省份汇总——不是按工厂所在地拆分，见报告口径说明。

Usage:
  projects/whaletrail/.venv/bin/python insights/scripts/ashare-regional-financials.py fetch
  projects/whaletrail/.venv/bin/python insights/scripts/ashare-regional-financials.py orginfo
  projects/whaletrail/.venv/bin/python insights/scripts/ashare-regional-financials.py report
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

COASTAL = ["江苏", "广东", "浙江", "上海", "福建", "山东", "天津", "河北", "辽宁", "海南"]
MIDDLE = ["安徽", "河南", "湖北", "湖南", "江西", "山西"]
WEST = ["四川", "重庆", "陕西", "云南", "贵州", "广西", "内蒙古", "新疆", "甘肃", "宁夏", "青海", "西藏"]
NORTHEAST = ["黑龙江", "吉林"]
MUNICIPAL = ["北京"]

PROVINCES = COASTAL + MIDDLE + WEST + NORTHEAST + MUNICIPAL

INDUSTRY_GROUPS = {
    "电子": ("C39",),
    "通用/专用设备": ("C34", "C35"),
    "汽车": ("C36",),
    "铁路船舶航空航天": ("C37",),
    "电气机械": ("C38",),
    "化工": ("C26", "C28", "C29"),
    "黑色/有色/金属制品": ("C31", "C32", "C33"),
    "非金属矿物": ("C30",),
    "医药": ("C27",),
}

HIGH_ENERGY = ("C26", "C30", "C31", "C32")


def _session() -> requests.Session:
    s = requests.Session()
    s.trust_env = False
    return s


def _get(session: requests.Session, report: str, filt: str, columns: str, page: int,
         size: int = 500, retries: int = 4) -> tuple[list[dict], int]:
    params = {
        "reportName": report,
        "columns": columns,
        "filter": filt,
        "pageNumber": page,
        "pageSize": size,
        "source": "HSF10",
        "client": "PC",
    }
    for attempt in range(retries):
        try:
            resp = session.get(BASE, params=params, headers=HEADERS, timeout=30)
            payload = resp.json()
            result = payload.get("result") or {}
            return result.get("data") or [], int(result.get("pages") or 0)
        except Exception:
            if attempt == retries - 1:
                raise
            time.sleep(1.5 * (attempt + 1))
    return [], 0


def _fetch_all(session: requests.Session, report: str, filt: str, columns: str,
               size: int = 500) -> pd.DataFrame:
    rows: list[dict] = []
    page = 1
    while True:
        data, pages = _get(session, report, filt, columns, page, size)
        if not data:
            break
        rows.extend(data)
        if pages and page >= pages:
            break
        page += 1
        time.sleep(0.15)
    return pd.DataFrame(rows)


def fetch_financials(start_year: int = 2015, end_year: int = 2025) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    session = _session()
    frames = []
    for year in range(start_year, end_year + 1):
        date = f"{year}-12-31"
        print(f"[fetch] {year} balance / income / cashflow", flush=True)
        balance = _fetch_all(
            session, "RPT_DMSK_FN_BALANCE", f"(REPORT_DATE='{date}')",
            "SECUCODE,SECURITY_NAME_ABBR,REPORT_DATE,FIXED_ASSET,TOTAL_ASSETS",
        )
        income = _fetch_all(
            session, "RPT_DMSK_FN_INCOME", f"(REPORT_DATE='{date}')",
            "SECUCODE,SECURITY_NAME_ABBR,REPORT_DATE,TOTAL_OPERATE_INCOME,OPERATE_INCOME",
        )
        cash = _fetch_all(
            session, "RPT_DMSK_FN_CASHFLOW", f"(REPORT_DATE='{date}')",
            "SECUCODE,SECURITY_NAME_ABBR,REPORT_DATE,CONSTRUCT_LONG_ASSET",
        )
        if balance.empty or income.empty or cash.empty:
            print(f"  !! {year} empty: bal={len(balance)} inc={len(income)} cf={len(cash)}")
            continue
        for frame, col in ((income, "revenue"), (balance, "fixed_assets"), (cash, "capex")):
            frame["year"] = year
            frame["code"] = frame["SECUCODE"].str[:6]
            value_col = (
                "TOTAL_OPERATE_INCOME" if frame is income else
                "FIXED_ASSET" if frame is balance else "CONSTRUCT_LONG_ASSET"
            )
            frame[col] = pd.to_numeric(frame[value_col], errors="coerce")
        merged = (
            income[["code", "SECURITY_NAME_ABBR", "year", "revenue"]]
            .merge(balance[["code", "year", "fixed_assets"]], on=["code", "year"], how="outer")
            .merge(cash[["code", "year", "capex"]], on=["code", "year"], how="outer")
        )
        merged["name"] = merged["SECURITY_NAME_ABBR"]
        frames.append(merged[["code", "name", "year", "revenue", "fixed_assets", "capex"]])
        time.sleep(0.2)
    panel = pd.concat(frames, ignore_index=True)
    out = CACHE_DIR / "annual_financials.csv"
    panel.to_csv(out, index=False)
    print(f"[fetch] wrote {out}: {len(panel):,} rows, {panel['code'].nunique():,} codes")


def _fetch_orginfo(codes: pd.DataFrame, out_name: str) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    session = _session()
    rows = []
    for idx, row in enumerate(codes.itertuples(), start=1):
        market, digits = row.code.split(".")
        filt = f'(SECUCODE="{digits}.{market.upper()}")'
        data, _ = _get(session, "RPT_F10_BASIC_ORGINFO", filt,
                       "SECUCODE,SECURITY_CODE,SECURITY_NAME_ABBR,PROVINCE,ADDRESS,"
                       "REG_ADDRESS,EMP_NUM,MAIN_BUSINESS", 1, 1)
        if data:
            rows.append(data[0])
        if idx % 200 == 0:
            print(f"[orginfo] {idx}/{len(codes)}", flush=True)
        time.sleep(0.1)
    frame = pd.DataFrame(rows)
    out = CACHE_DIR / out_name
    frame.to_csv(out, index=False)
    print(f"[orginfo] wrote {out}: {len(frame):,} rows")


def _manufacturing_codes() -> pd.DataFrame:
    conn = sqlite3.connect(str(DB_PATH))
    try:
        return pd.read_sql_query(
            "SELECT code, name, industry FROM ashare_industry WHERE industry LIKE 'C%'",
            conn,
        )
    finally:
        conn.close()


def fetch_orginfo() -> None:
    """Registered address / province / employees for Jiangsu manufacturers."""
    conn = sqlite3.connect(str(DB_PATH))
    try:
        codes = pd.read_sql_query(
            """SELECT i.code, i.name, i.industry FROM ashare_industry i
               JOIN board_members b ON b.code = i.code
               WHERE b.board_type = 'region_em' AND b.board_name = '江苏板块'
                 AND b.snapshot_date = (SELECT MAX(snapshot_date) FROM board_members
                                        WHERE board_type = 'region_em')
                 AND i.industry LIKE 'C%'""",
            conn,
        )
    finally:
        conn.close()
    _fetch_orginfo(codes, "orginfo_jiangsu.csv")


def fetch_orginfo_all() -> None:
    _fetch_orginfo(_manufacturing_codes(), "orginfo_all.csv")


def load_panel() -> tuple[pd.DataFrame, pd.DataFrame]:
    fin = pd.read_csv(CACHE_DIR / "annual_financials.csv", dtype={"code": str})
    fin["code6"] = fin["code"].str[-6:]
    conn = sqlite3.connect(str(DB_PATH))
    try:
        industry = pd.read_sql_query(
            "SELECT code, name, industry FROM ashare_industry "
            "WHERE industry IS NOT NULL AND industry != ''",
            conn,
        )
        universe = pd.read_sql_query("SELECT code, ipo_date, out_date, status FROM ashare_universe", conn)
        region = pd.read_sql_query(
            """SELECT code, REPLACE(board_name, '板块', '') AS province
               FROM board_members
               WHERE board_type = 'region_em'
                 AND snapshot_date = (SELECT MAX(snapshot_date) FROM board_members
                                      WHERE board_type = 'region_em')""",
            conn,
        )
    finally:
        conn.close()
    region = region.drop_duplicates("code")
    industry["code6"] = industry["code"].str[-6:]
    universe["code6"] = universe["code"].str[-6:]
    region["code6"] = region["code"].str[-6:]
    industry["indu_code"] = industry["industry"].str.extract(r"^([A-Z]\d{2})")[0]
    panel = (
        fin.merge(industry[["code6", "industry", "indu_code"]], on="code6", how="left")
        .merge(region[["code6", "province"]], on="code6", how="left")
        .merge(universe[["code6", "ipo_date", "out_date", "status"]], on="code6", how="left")
    )
    org_path = CACHE_DIR / "orginfo_all.csv"
    if org_path.exists():
        org = pd.read_csv(org_path, dtype={"SECURITY_CODE": str})
        org["code6"] = org["SECURITY_CODE"].str.zfill(6)
        org["org_province"] = org["PROVINCE"].astype(str).str.strip()
        org["city"] = org["ADDRESS"].fillna("").map(
            lambda a: "昆山" if "昆山" in a else "苏州" if "苏州" in a else ""
        )
        panel = panel.merge(org[["code6", "org_province", "city", "ADDRESS"]].drop_duplicates("code6"),
                            on="code6", how="left")
        panel["province"] = panel["province"].fillna(panel["org_province"])
    else:
        panel["city"] = ""
        panel["ADDRESS"] = ""
    panel["province"] = panel["province"].where(panel["province"].isin(PROVINCES))
    # Offshore-incorporated issuers (Cayman/HK) have PROVINCE='境外'/'香港';
    # their main office address is the usable location proxy.
    missing = panel["province"].isna()
    if missing.any():
        panel.loc[missing, "province"] = panel.loc[missing, "ADDRESS"].map(_province_from_address)
    # Only Jiangsu-headquartered firms count toward the Suzhou/Kunshan cohort.
    panel.loc[panel["province"] != "江苏", "city"] = ""
    panel["is_manufacturing"] = panel["indu_code"].str.startswith("C", na=False)
    return panel, industry


def _province_from_address(address: object) -> str | None:
    text = str(address or "")
    for province in PROVINCES:
        if province in text:
            return province
    return None


def _region(province: str) -> str:
    if province in COASTAL:
        return "东部沿海"
    if province in MIDDLE:
        return "中部"
    if province in WEST:
        return "西部"
    if province in NORTHEAST:
        return "东北"
    if province in MUNICIPAL:
        return "北京"
    return "未映射"


def _share_table(df: pd.DataFrame, value: str, label: str) -> pd.DataFrame:
    pivot = df.pivot_table(index="province", columns="year", values=value, aggfunc="sum")
    pivot = pivot.reindex(columns=[2018, 2021, 2024, 2025])
    total = pivot.sum()
    share = pivot.divide(total, axis=1) * 100
    out = pd.DataFrame({
        f"{label}_2018": share[2018],
        f"{label}_2021": share[2021],
        f"{label}_2024": share[2024],
        f"{label}_2025": share[2025],
    })
    out[f"{label}_delta_18_25_pp"] = out[f"{label}_2025"] - out[f"{label}_2018"]
    return out.sort_values(f"{label}_2025", ascending=False)


def report() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    panel, industry = load_panel()
    mfg = panel[panel["is_manufacturing"]].copy()
    print(f"[panel] rows={len(panel):,} manufacturing rows={len(mfg):,} "
          f"codes={mfg['code'].nunique():,} years={sorted(mfg['year'].unique())}")
    print(f"[panel] province mapped: {mfg['province'].notna().mean():.1%}")

    # All-year province totals, manufacturing only.
    prov_year = (
        mfg.dropna(subset=["province"])
        .groupby(["province", "year"], as_index=False)
        .agg(n_firms=("code", "nunique"), revenue=("revenue", "sum"),
             fixed_assets=("fixed_assets", "sum"), capex=("capex", "sum"))
    )
    prov_year["region"] = prov_year["province"].map(_region)
    prov_year.to_csv(DATA_DIR / "province_year_manufacturing.csv", index=False)

    # Constant cohort: listed before 2018 and has 2018 & 2025 values.
    cohort = mfg[(mfg["ipo_date"].fillna("9999") <= "2017-12-31")]
    keep = set(
        cohort[cohort["year"] == 2018].dropna(subset=["capex"])["code"]
    ) & set(cohort[cohort["year"] == 2025].dropna(subset=["capex"])["code"])
    cohort = cohort[cohort["code"].isin(keep)]

    for label, frame in (("all", mfg), ("cohort", cohort)):
        frame = frame.dropna(subset=["province"])
        for value, name in (("revenue", "revenue"), ("fixed_assets", "fa"), ("capex", "capex")):
            table = _share_table(frame, value, name)
            table.to_csv(DATA_DIR / f"province_share_{name}_{label}.csv")
            if label == "all" and name == "capex":
                print("\n[share] 制造业资本开支（购建长期资产现金）省份份额 %")
                print(table.head(12).round(2).to_string())

    # Coastal / inland aggregation.
    rows = []
    for label, frame in (("all", mfg), ("cohort", cohort)):
        frame = frame.dropna(subset=["province"]).copy()
        frame["region"] = frame["province"].map(_region)
        for value in ("revenue", "fixed_assets", "capex"):
            agg = frame.groupby(["region", "year"])[value].sum().unstack()
            share = agg.divide(agg.sum(), axis=1) * 100
            for region in ("东部沿海", "中部", "西部", "东北", "北京"):
                if region not in share.index:
                    continue
                rows.append({
                    "cohort": label, "metric": value, "region": region,
                    "share_2018": share.loc[region].get(2018),
                    "share_2021": share.loc[region].get(2021),
                    "share_2024": share.loc[region].get(2024),
                    "share_2025": share.loc[region].get(2025),
                    "delta_18_25_pp": share.loc[region].get(2025) - share.loc[region].get(2018),
                })
    region_share = pd.DataFrame(rows)
    region_share.to_csv(DATA_DIR / "region_share.csv", index=False)
    print("\n[share] 区域份额（全部制造业 / 常量样本）")
    print(region_share.round(2).to_string(index=False))

    # 3-year averages smooth one-off mega projects.
    pv = mfg.dropna(subset=["province"]).pivot_table(
        index="province", columns="year", values="capex", aggfunc="sum")
    early = pv[[2018, 2019]].sum(axis=1) / pv[[2018, 2019]].sum().sum() * 100
    late = pv[[2022, 2023, 2024]].sum(axis=1) / pv[[2022, 2023, 2024]].sum().sum() * 100
    smooth = pd.DataFrame({"early_2018_19": early, "late_2022_24": late,
                           "delta_pp": late - early}).sort_values("delta_pp", ascending=False)
    smooth.to_csv(DATA_DIR / "province_share_capex_3yr.csv")
    print("\n[share] 资本开支省份份额：2018-19 均值 → 2022-24 均值（pp）")
    print(smooth.head(10).round(2).to_string())

    # Concentration check: how much of national capex is a handful of giants.
    conc = []
    for year in sorted(mfg["year"].unique()):
        values = mfg.loc[mfg["year"] == year, "capex"].dropna().sort_values(ascending=False)
        total = values.sum()
        conc.append({"year": year, "n_firms": len(values),
                     "top5_pct": values.head(5).sum() / total * 100,
                     "top10_pct": values.head(10).sum() / total * 100,
                     "top20_pct": values.head(20).sum() / total * 100})
    conc = pd.DataFrame(conc)
    conc.to_csv(DATA_DIR / "capex_concentration.csv", index=False)
    print("\n[concentration] 制造业资本开支集中度 %")
    print(conc.round(1).to_string(index=False))

    # Shares after dropping each year's national top 20.
    ex_rows = {}
    for year in sorted(mfg["year"].unique()):
        sub = mfg[(mfg["year"] == year)].dropna(subset=["capex", "province"])
        top = set(sub.nlargest(20, "capex")["code"])
        rest = sub[~sub["code"].isin(top)]
        ex_rows[year] = rest.groupby("province")["capex"].sum() / rest["capex"].sum() * 100
    ex = pd.DataFrame(ex_rows)
    ex["delta_18_25_pp"] = ex[2025] - ex[2018]
    ex = ex.sort_values("delta_18_25_pp", ascending=False)
    ex.to_csv(DATA_DIR / "province_share_capex_ex_top20.csv")
    print("\n[ex-top20] 剔除每年全国资本开支前 20 名后的省份份额 %")
    print(ex[[2018, 2024, 2025, "delta_18_25_pp"]].head(10).round(2).to_string())

    # Firm-level median capex growth, constant cohort with positive 2018 capex.
    co = cohort.dropna(subset=["province"])
    cp = co.pivot_table(index=["code", "province"], columns="year", values="capex", aggfunc="sum")
    cp = cp.dropna(subset=[2018, 2025])
    cp = cp[cp[2018] > 0]
    cp["growth"] = (cp[2025] / cp[2018] - 1).clip(-1, 10)
    med = cp.groupby("province")["growth"].agg(
        median_growth="median", n_firms="count", share_up=lambda s: (s > 0).mean())
    med = med[med["n_firms"] >= 10].sort_values("median_growth", ascending=False)
    med["median_growth_pct"] = (med["median_growth"] * 100).round(1)
    med["share_up_pct"] = (med["share_up"] * 100).round(1)
    med.to_csv(DATA_DIR / "median_capex_growth_by_province.csv")
    print("\n[cohort] 2018→2025 单家公司资本开支增速中位数（2018 年前上市，n≥10）")
    print(med[["median_growth_pct", "share_up_pct", "n_firms"]].to_string())
    for group_name, codes in {"电子": ("C39",), "高载能": HIGH_ENERGY}.items():
        sub = mfg[mfg["indu_code"].isin(codes)].dropna(subset=["province"])
        table = _share_table(sub, "capex", "capex")
        table.to_csv(DATA_DIR / f"province_share_capex_{group_name}.csv")
        print(f"\n[share] {group_name} 资本开支省份份额 %")
        print(table.head(10).round(2).to_string())

    # Jiangsu company-level.
    jiangsu = mfg[(mfg["province"] == "江苏") & mfg["year"].isin([2018, 2021, 2024, 2025])]
    pivot = jiangsu.pivot_table(index=["code", "name"], columns="year",
                                values=["revenue", "capex", "fixed_assets"], aggfunc="sum")
    flat = pd.DataFrame({
        "revenue_2018": pivot[("revenue", 2018)], "revenue_2025": pivot[("revenue", 2025)],
        "capex_2018": pivot[("capex", 2018)], "capex_2025": pivot[("capex", 2025)],
        "fa_2018": pivot[("fixed_assets", 2018)], "fa_2025": pivot[("fixed_assets", 2025)],
    }).reset_index()
    flat["capex_delta"] = flat["capex_2025"] - flat["capex_2018"]
    flat["capex_growth"] = flat["capex_2025"] / flat["capex_2018"].replace(0, pd.NA) - 1
    flat["revenue_growth"] = flat["revenue_2025"] / flat["revenue_2018"].replace(0, pd.NA) - 1
    flat = flat.sort_values("capex_delta", ascending=False)
    flat.to_csv(DATA_DIR / "jiangsu_manufacturing_companies.csv", index=False)
    print("\n[jiangsu] 资本开支增量前 15（2018→2025，亿元）")
    show = flat.head(15).copy()
    for col in ("capex_2018", "capex_2025", "capex_delta"):
        show[col] = (show[col] / 1e8).round(2)
    show["capex_growth"] = (show["capex_growth"] * 100).round(1)
    show["revenue_growth"] = (show["revenue_growth"] * 100).round(1)
    print(show[["name", "capex_2018", "capex_2025", "capex_delta", "capex_growth", "revenue_growth"]]
          .to_string(index=False))

    # Suzhou / Kunshan from Eastmoney registered address.
    flat["code6"] = flat["code"].str[-6:]
    city_map = mfg.drop_duplicates("code")[["code", "city", "province"]]
    sub = flat.merge(city_map, on="code", how="left")
    sub.to_csv(DATA_DIR / "suzhou_kunshan_companies.csv", index=False)
    city_year = (
        mfg[mfg["city"].isin(["苏州", "昆山"])]
        .groupby(["city", "year"], as_index=False)
        .agg(n_firms=("code", "nunique"), capex=("capex", "sum"),
             revenue=("revenue", "sum"), fixed_assets=("fixed_assets", "sum"))
    )
    city_year.to_csv(DATA_DIR / "suzhou_kunshan_year.csv", index=False)
    sk = sub[sub["city"].isin(["苏州", "昆山"])]
    if len(sk):
        print(f"\n[suzhou] 苏州/昆山制造业样本 {len(sk)} 家，资本开支合计 "
              f"{sk['capex_2018'].sum()/1e8:.1f} → {sk['capex_2025'].sum()/1e8:.1f} 亿元")
        print(sk[["name", "city", "capex_2018", "capex_2025", "capex_delta"]]
              .assign(capex_2018=lambda d: (d["capex_2018"] / 1e8).round(2),
                      capex_2025=lambda d: (d["capex_2025"] / 1e8).round(2),
                      capex_delta=lambda d: (d["capex_delta"] / 1e8).round(2))
              .head(20).to_string(index=False))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["fetch", "orginfo", "orginfo-all", "report"])
    args = parser.parse_args()
    if args.command == "fetch":
        fetch_financials()
    elif args.command == "orginfo":
        fetch_orginfo()
    elif args.command == "orginfo-all":
        fetch_orginfo_all()
    else:
        report()


if __name__ == "__main__":
    main()
