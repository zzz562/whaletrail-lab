#!/usr/bin/env python3
"""Render the regional-shift report charts from insights/data CSV outputs."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "insights" / "data"
OUT = ROOT / "insights" / "attachments"

plt.rcParams["font.sans-serif"] = ["PingFang SC", "Hiragino Sans GB", "Arial Unicode MS", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["figure.dpi"] = 150


def bar_capex_share() -> None:
    table = pd.read_csv(DATA / "province_share_capex_all.csv", index_col=0)
    table = table.sort_values("capex_2025", ascending=False).head(12)
    fig, ax = plt.subplots(figsize=(9, 5))
    x = range(len(table))
    ax.bar([i - 0.2 for i in x], table["capex_2018"], width=0.4, label="2018", color="#9ecae1")
    ax.bar([i + 0.2 for i in x], table["capex_2025"], width=0.4, label="2025", color="#2171b5")
    ax.set_xticks(list(x), table.index, rotation=0)
    ax.set_ylabel("占全国制造业资本开支 %")
    ax.set_title("制造业资本开支省份份额：总部口径（2018 vs 2025）")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "province_capex_share.png")
    plt.close(fig)


def bar_median_growth() -> None:
    table = pd.read_csv(DATA / "median_capex_growth_by_province.csv", index_col=0)
    table = table.sort_values("median_growth_pct")
    colors = ["#cb181d" if v < 0 else "#238b45" for v in table["median_growth_pct"]]
    fig, ax = plt.subplots(figsize=(8, 7))
    ax.barh(table.index, table["median_growth_pct"], color=colors)
    ax.axvline(0, color="#333333", linewidth=0.8)
    ax.set_xlabel("单家公司资本开支增速中位数 %（2018→2025）")
    ax.set_title("常量样本：内陆省份的中位公司扩张更快")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "median_capex_growth.png")
    plt.close(fig)


def index_series() -> None:
    panel = pd.read_csv(DATA / "province_year_manufacturing.csv")
    total = panel.groupby("year")["capex"].sum()
    jiangsu = panel[panel["province"] == "江苏"].set_index("year")["capex"]
    anhui = panel[panel["province"] == "安徽"].set_index("year")["capex"]
    fig, ax = plt.subplots(figsize=(9, 5))
    for series, label, color in (
        (total, "全国", "#636363"),
        (jiangsu, "江苏", "#2171b5"),
        (anhui, "安徽", "#cb181d"),
    ):
        ax.plot(series.index, series / series.loc[2018] * 100, marker="o", label=label, color=color)
    city_path = DATA / "suzhou_kunshan_year.csv"
    if city_path.exists():
        city = pd.read_csv(city_path)
        suzhou = city[city["city"].isin(["苏州", "昆山"])].groupby("year")["capex"].sum()
        ax.plot(suzhou.index, suzhou / suzhou.loc[2018] * 100, marker="s",
                label="苏州+昆山", color="#238b45")
    ax.axhline(100, color="#cccccc", linewidth=0.7, linestyle="--")
    ax.set_ylabel("资本开支指数（2018=100）")
    ax.set_title("总部口径资本开支：江苏与安徽 vs 全国")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "capex_index.png")
    plt.close(fig)


def electronics_share() -> None:
    table = pd.read_csv(DATA / "province_share_capex_电子.csv", index_col=0)
    table = table.sort_values("capex_2025", ascending=False).head(8)
    fig, ax = plt.subplots(figsize=(9, 5))
    x = range(len(table))
    ax.bar([i - 0.2 for i in x], table["capex_2018"], width=0.4, label="2018", color="#fdd0a2")
    ax.bar([i + 0.2 for i in x], table["capex_2025"], width=0.4, label="2025", color="#d94801")
    ax.set_xticks(list(x), table.index)
    ax.set_ylabel("占全国电子制造业资本开支 %")
    ax.set_title("电子制造业资本开支向上海、安徽集中")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "electronics_capex_share.png")
    plt.close(fig)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    bar_capex_share()
    bar_median_growth()
    index_series()
    electronics_share()
    print(f"wrote charts to {OUT}")


if __name__ == "__main__":
    main()
