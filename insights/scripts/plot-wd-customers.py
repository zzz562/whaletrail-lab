#!/usr/bin/env python3
"""Charts for the WD customer deep-dive report."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
DATA = REPO / "insights" / "data"
OUT = REPO / "insights" / "attachments"

plt.rcParams["font.sans-serif"] = ["PingFang SC", "Hiragino Sans GB", "Arial Unicode MS", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["figure.dpi"] = 150

COLORS = {"立讯精密": "#2171b5", "蓝思科技": "#cb181d", "中际旭创": "#238b45"}


def revenue_index() -> None:
    d = pd.read_csv(DATA / "wd_customers_derived.csv")
    d = d[(d["quarter"] == "A") & (d["year"].between(2018, 2025))]
    fig, ax = plt.subplots(figsize=(9, 5))
    for name, sub in d.groupby("name"):
        sub = sub.sort_values("year")
        ax.plot(sub["year"], sub["revenue_yi"] / sub["revenue_yi"].iloc[0] * 100,
                marker="o", label=name, color=COLORS[name])
    ax.axhline(100, color="#cccccc", linewidth=0.7, linestyle="--")
    ax.set_ylabel("营业收入指数（2018=100）")
    ax.set_title("三家客户营收增长：旭创最快，立讯规模最大")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "wd_customers_revenue_index.png")
    plt.close(fig)


def margin_2025() -> None:
    d = pd.read_csv(DATA / "wd_customers_derived.csv")
    d = d[(d["period"] == "2025-12-31")]
    fig, ax = plt.subplots(figsize=(8, 4.5))
    x = range(len(d))
    ax.bar([i - 0.2 for i in x], d["gross_margin"], width=0.4, label="毛利率", color="#9ecae1")
    ax.bar([i + 0.2 for i in x], d["net_margin"], width=0.4, label="净利率", color="#2171b5")
    ax.set_xticks(list(x), d["name"])
    ax.set_ylabel("%")
    ax.set_title("2025 年盈利能力：旭创显著高于两家组装/结构件公司")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "wd_customers_margin.png")
    plt.close(fig)


def labor_ratio() -> None:
    d = pd.read_csv(DATA / "wd_customers_derived.csv")
    d = d[(d["quarter"] == "A") & (d["year"].between(2018, 2025))]
    fig, ax = plt.subplots(figsize=(9, 5))
    for name, sub in d.groupby("name"):
        sub = sub.sort_values("year")
        ax.plot(sub["year"], sub["labor_ratio"], marker="o", label=name, color=COLORS[name])
    ax.set_ylabel("支付给职工的现金 / 营业收入 %")
    ax.set_title("人力成本强度：蓝思约 19%，立讯约 10%，旭创约 5%")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "wd_customers_labor_ratio.png")
    plt.close(fig)


def capex() -> None:
    d = pd.read_csv(DATA / "wd_customers_derived.csv")
    d = d[(d["quarter"] == "A") & (d["year"].between(2018, 2025))]
    fig, ax = plt.subplots(figsize=(9, 5))
    for name, sub in d.groupby("name"):
        sub = sub.sort_values("year")
        ax.plot(sub["year"], sub["capex_yi"], marker="o", label=name, color=COLORS[name])
    ax.set_ylabel("资本开支（亿元）")
    ax.set_title("资本开支：立讯 2025 年重新加速，旭创 2026 年大幅抬升")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "wd_customers_capex.png")
    plt.close(fig)


def concentration() -> None:
    d = pd.read_csv(DATA / "wd_customers_concentration.csv")
    fig, ax = plt.subplots(figsize=(8, 4.5))
    years = [2019, 2022, 2025]
    width = 0.25
    for i, (name, sub) in enumerate(d.groupby("name")):
        vals = [sub[sub["year"] == y]["top1_pct"].iloc[0] for y in years]
        ax.bar([j + (i - 1) * width for j in range(len(years))], vals,
               width=width, label=name, color=COLORS[name])
    ax.set_xticks(range(len(years)), years)
    ax.set_ylabel("第一大客户占营收 %")
    ax.set_title("第一大客户集中度：立讯、蓝思 2022 年见顶后回落")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "wd_customers_concentration.png")
    plt.close(fig)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    revenue_index()
    margin_2025()
    labor_ratio()
    capex()
    concentration()
    print(f"wrote charts to {OUT}")


if __name__ == "__main__":
    main()
