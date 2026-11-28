#!/usr/bin/env python3
"""WhaleTrail Dashboard — read-only monitor.

Pages: 黄金 paper / A股 paper / 相似选股 / 板块指数 / 炒股擂台 / 盘中.
Bare / renders 相似选股. Other pages: /?page=gold|ashare|boards|arena.
No tab bar — the query string is the only switch.
"""
from __future__ import annotations

import json, logging, os, subprocess, sys, time, urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from whaletrail.data.baostock_source import to_baostock_code
from whaletrail.data.history import build_daily_history
from whaletrail.data.watchlist import load_watchlist
from whaletrail.chips import chip_histogram, distribution_stats
from whaletrail.context import (
    board_of,
    cap_text,
    load_index_moves,
    name_context,
    sector_moves,
)
from whaletrail.screen import (
    DEFAULT_EXCLUDE_BOARDS,
    DEFAULT_SCREEN_RECALL,
    DEMOS,
    WEIGHT_PRESETS,
    screen_similar,
    trim_partial_session,
)
from whaletrail.similarity import (
    build_scan_pool,
    normalize,
)
from whaletrail.storage.repository import Repository

st.set_page_config(page_title="WhaleTrail", layout="wide")
CODE_ROOT = Path(__file__).resolve().parent.parent
# Prod worktree has no results/; WT_DATA_ROOT points both processes at the lab data.
DATA_ROOT = Path(os.environ.get("WT_DATA_ROOT", CODE_ROOT)).expanduser().resolve()
RESULTS_DIR = DATA_ROOT / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = RESULTS_DIR / "whaletrail.db"
DATA_CACHE_DIR = DATA_ROOT / "data_cache"
WATCHLIST_PATH = DATA_ROOT / "config" / "watchlist.yaml"
CN_TZ = ZoneInfo("Asia/Shanghai")

# Similar page template limits.  A template longer than a year is both slow to
# recall (DTW grows with the square of the bar count) and meaningless to match:
# candidates are cut to their own last N bars, so the longer the window the more
# the "similarity" is coincidental shape.  The universe fetch window is derived
# from the marked span and clamped below, so a year-long template still has a
# full pool.
SIMILAR_TEMPLATE_MAX_DAYS = 365
SIMILAR_WINDOW_MIN_DAYS = 120

st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600;700&display=swap');
:root { --wt-bg:#0a0e17; --wt-surface:#111826; --wt-surface2:#0d1320; --wt-border:#1e2a3a; --wt-text:#e6edf3; --wt-muted:#8b98a9; --wt-gold:#e6b450; --wt-blue:#38bdf8; --wt-up:#4ade80; --wt-down:#f87171; --wt-mono:'JetBrains Mono',ui-monospace,monospace; }
html,body,.stApp,[data-testid="stAppViewContainer"],[data-testid="stHeader"] { background:var(--wt-bg); color:var(--wt-text); font-family:'Inter',sans-serif; }
.block-container { padding:1rem 1.6rem 1.8rem; max-width:1440px; }
#MainMenu, footer { visibility:hidden; height:0; }
header[data-testid="stHeader"] { background:transparent; }
.stAppDeployButton, [data-testid="stToolbar"], [data-testid="stDecoration"], [data-testid="stStatusWidget"] { display:none !important; }
section[data-testid="stSidebar"], [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] { display:none !important; }
.stTabs [data-baseweb="tab-list"] { gap:4px; overflow-x:auto; flex-wrap:nowrap; border-bottom:1px solid var(--wt-border); margin-bottom:8px; }
.stTabs [data-baseweb="tab"] { color:var(--wt-muted) !important; background:transparent !important; padding:8px 12px !important; font-weight:600 !important; }
.stTabs [aria-selected="true"] { color:var(--wt-gold) !important; border-bottom:2px solid var(--wt-gold) !important; }
.topbar { display:flex; justify-content:space-between; align-items:center; gap:12px 24px; flex-wrap:wrap; margin:0 0 8px; }
.topbar .brand { display:flex; align-items:baseline; gap:8px; }
.topbar .brand-title { font-weight:800; font-size:1.05rem; }
.topbar .brand-sub { font-size:10px; letter-spacing:.18em; color:var(--wt-gold); font-weight:700; }
.topbar .top-links { display:flex; flex-wrap:wrap; gap:6px; align-items:center; }
.topbar a.top-link { display:inline-flex; align-items:center; height:32px; padding:0 12px; color:var(--wt-muted); text-decoration:none; font-size:13px; border:1px solid var(--wt-border); border-radius:999px; }
.topbar a.top-link:hover { color:var(--wt-text); border-color:#3a5566; }
.topbar a.top-link.active { color:#0d1320; background:var(--wt-gold); border-color:var(--wt-gold); font-weight:700; }
.topbar a.top-refresh { display:inline-flex; align-items:center; justify-content:center; width:32px; height:32px; border:1px solid var(--wt-border); border-radius:999px; color:var(--wt-muted); text-decoration:none; font-size:15px; }
.topbar a.top-refresh:hover { color:var(--wt-text); border-color:#3a5566; }
.kicker { font-size:10px; letter-spacing:.18em; text-transform:uppercase; color:var(--wt-muted); font-weight:700; }
.page-title { font-size:1.35rem; font-weight:800; letter-spacing:-.02em; margin:0 0 2px; color:var(--wt-text); }
.page-sub { color:var(--wt-muted); font-size:.82rem; margin-bottom:12px; }
.m-card { background:var(--wt-surface); border:1px solid var(--wt-border); border-radius:10px; padding:11px 14px 10px; position:relative; overflow:hidden; height:100%; }
.m-card::before { content:''; position:absolute; top:0; left:0; right:0; height:2px; background:var(--m-accent,var(--wt-gold)); }
.m-label { font-size:10.5px; letter-spacing:.14em; text-transform:uppercase; color:var(--wt-muted); font-weight:600; }
.m-value { font-family:var(--wt-mono); font-size:1.45rem; font-weight:700; margin-top:6px; font-variant-numeric:tabular-nums; }
.m-delta { font-size:.8rem; margin-top:4px; font-variant-numeric:tabular-nums; }
.m-sub { font-size:.74rem; color:var(--wt-muted); margin-top:2px; }
.pill { display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; }
.pill-ok { background:rgba(74,222,128,.1); color:var(--wt-up); border:1px solid rgba(74,222,128,.35); }
.pill-err { background:rgba(248,113,113,.1); color:var(--wt-down); border:1px solid rgba(248,113,113,.35); }
.pill-warn { background:rgba(251,191,36,.1); color:#fbbf24; border:1px solid rgba(251,191,36,.35); }
.pill-mut { background:rgba(139,152,169,.08); color:var(--wt-muted); border:1px solid rgba(139,152,169,.3); }
.pill-buy { background:rgba(74,222,128,.1); color:var(--wt-up); border:1px solid rgba(74,222,128,.35); }
.pill-sell { background:rgba(248,113,113,.1); color:var(--wt-down); border:1px solid rgba(248,113,113,.35); }
.svc { display:flex; justify-content:space-between; align-items:center; padding:7px 12px; border:1px solid var(--wt-border); border-radius:8px; background:var(--wt-surface2); margin-bottom:6px; }
.note { border:1px solid var(--wt-border); border-radius:8px; padding:8px 12px; color:var(--wt-muted); font-size:.8rem; background:var(--wt-surface2); margin:0 0 12px; }
.sec-label { font-size:.92rem; letter-spacing:0; text-transform:none; color:var(--wt-text); font-weight:700; margin:16px 0 8px; }
.brand { padding:4px 0 14px; border-bottom:1px solid var(--wt-border); margin-bottom:12px; }
.brand-title { font-weight:800; font-size:1.05rem; }
.brand-sub { font-size:10px; letter-spacing:.18em; color:var(--wt-gold); font-weight:700; margin-top:2px; }
[data-testid="stDataFrame"] { border:1px solid var(--wt-border); border-radius:10px; overflow:hidden; }
[data-testid="stVegaLiteChart"] { border:1px solid var(--wt-border); border-radius:10px; padding:6px; background:var(--wt-surface); overflow:hidden; max-width:100%; }
[data-testid="stVegaLiteChart"] > div, [data-testid="stVegaLiteChart"] svg { max-width:100% !important; }
[data-testid="stHorizontalBlock"] { gap:1.25rem; align-items:flex-start; }
[data-testid="column"] { min-width:0; overflow:hidden; }
[data-testid="stElementToolbar"], [data-testid="stElementToolbarButton"] { display:none !important; }
.stButton > button { background:var(--wt-surface); border:1px solid var(--wt-border); color:var(--wt-text); border-radius:8px; font-weight:600; min-height:38px; }
button[kind="primary"],
[data-testid="stBaseButton-primary"],
[data-testid="baseButton-primary"],
.stButton > button[data-testid="baseButton-primary"] {
  background:#e6b450 !important; color:#0a0e17 !important; border:0 !important;
  font-weight:700 !important; font-size:.95rem !important; min-height:38px !important;
  letter-spacing:0; border-radius:8px !important;
}
[data-testid="stWidgetLabel"] p { font-size:.85rem; font-weight:600; color:var(--wt-text); }
[data-testid="stVerticalBlockBorderWrapper"] { background:var(--wt-surface); border-radius:10px; }
.opt-rule { border-top:1px solid var(--wt-border); margin:2px 0 10px; padding-top:10px; font-size:.9rem; font-weight:700; color:var(--wt-text); }
.opt-rule span { color:var(--wt-muted); font-weight:500; }
.st-key-similar_scan_btn { margin-top: 10px; }
.st-key-similar_scan_btn button { width:100% !important; min-height:44px !important; font-size:1rem !important; }
</style>""", unsafe_allow_html=True)

_fragment = getattr(st, "fragment", None)
_autorun_every = None if __import__("os").environ.get("WHALETRAIL_NO_AUTOREFRESH") else 60

def _frag(run_every: Optional[int] = None):
    if _fragment is None:
        return lambda f: f
    return _fragment(run_every=_autorun_every)

def _cn_today() -> date:
    return datetime.now(CN_TZ).date()

def _read_json(path: Path) -> Optional[Any]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None

@st.cache_data(ttl=60, show_spinner=False)
def latest_quote_ts() -> Optional[str]:
    try:
        repo = Repository(DB_PATH)
        ts = repo.latest_quote_timestamp()
        repo.close()
        return ts
    except Exception:
        return None

def _staleness(ts_str: str) -> str:
    if not ts_str:
        return "?"
    try:
        ts = pd.to_datetime(ts_str)
        if pd.isna(ts):
            return "?"
        secs = int((datetime.now() - ts.to_pydatetime()).total_seconds())
        if secs < 0:
            return "时间异常"
        if secs < 90:
            return f"{secs}s 前"
        if secs < 3600:
            return f"{secs // 60} 分钟前"
        if secs < 86400:
            return f"{secs // 3600} 小时前"
        return f"{secs // 86400} 天前"
    except Exception:
        return "?"

def _service_checks() -> list[dict]:
    checks = {"Dashboard": ("http://127.0.0.1:8766", 8766), "Ollama": ("http://127.0.0.1:11434/api/tags", 11434)}
    rows = []
    for name, (url, port) in checks.items():
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                rows.append({"服务": name, "端口": str(port), "状态": "ok" if r.status < 400 else "warn"})
        except Exception:
            rows.append({"服务": name, "端口": str(port), "状态": "err"})
    return rows

def _launchd_rows() -> list[dict]:
    try:
        out = subprocess.check_output(["launchctl", "list"], text=True, timeout=5)
    except Exception:
        return []
    rows = []
    for label, display in [("ai.whaletrail-dashboard", "Dashboard"), ("homebrew.mxcl.ollama", "Ollama"), ("com.zeph.reverse-tunnel", "Reverse tunnel")]:
        rows.append({"服务": f"launchd: {display}", "端口": "-", "状态": "ok" if label in out else "err"})
    return rows

def _runs_count() -> int:
    try:
        repo = Repository(DB_PATH)
        n = len(repo.list_runs(limit=1000)); repo.close(); return n
    except Exception:
        return -1

def _page_header(title: str, sub: str = "") -> None:
    sub_html = f'<div class="page-sub">{sub}</div>' if sub else ""
    st.markdown(f'<div class="page-title">{title}</div>{sub_html}', unsafe_allow_html=True)

def _sec(label: str) -> None:
    st.markdown(f'<div class="sec-label">{label}</div>', unsafe_allow_html=True)

def _note(text: str) -> None:
    st.markdown(f'<div class="note">{text}</div>', unsafe_allow_html=True)

def _card(label: str, value: str, delta: str = "", delta_color: str = "", sub: str = "", accent: str = "#e6b450") -> str:
    delta_html = f'<div class="m-delta" style="color:{delta_color}">{delta}</div>' if delta else ""
    sub_html = f'<div class="m-sub">{sub}</div>' if sub else ""
    return f'<div class="m-card" style="--m-accent:{accent}"><div class="m-label">{label}</div><div class="m-value">{value}</div>{delta_html}{sub_html}</div>'

def _card_row(cards: list[dict], cols: int = 4) -> None:
    columns = st.columns(cols)
    for i, col in enumerate(columns):
        if i < len(cards):
            col.markdown(_card(**cards[i]), unsafe_allow_html=True)

def _num_color(v: float) -> str:
    return "#4ade80" if v > 0 else ("#f87171" if v < 0 else "#8b98a9")


def _trend_accent(value, reference) -> str | None:
    """Green when a reading points the same way as the template's, red when it
    points the other way, gold when either side is missing or flat."""
    if value is None or reference is None:
        return None
    try:
        v, r = float(value), float(reference)
    except (TypeError, ValueError):
        return None
    if not (v == v and r == r):
        return None
    if v == 0 or r == 0 or (v > 0) != (r > 0):
        return "#fbbf24"
    return "#4ade80" if v > 0 else "#f87171"


def _tnum(feat: dict, key: str, digits: int = 3) -> str:
    val = (feat or {}).get(key)
    if val is None:
        return "—"
    try:
        return f"{float(val):+.{digits}f}"
    except (TypeError, ValueError):
        return "—"

def _staleness_color(text: str) -> str:
    if "天" in text:
        return "#f87171"
    if "小时" in text:
        return "#fbbf24"
    return "#4ade80"

def _pill(text: str, tone: str = "mut") -> str:
    return f'<span class="pill pill-{tone}">{text}</span>'

def _show(obj, **kwargs) -> None:
    kwargs.setdefault("width", "stretch"); kwargs.setdefault("hide_index", True)
    st.dataframe(obj, **kwargs)

def _alt_dark(chart: alt.Chart) -> alt.Chart:
    return (chart.configure(background="#111826").configure_view(strokeOpacity=0)
            .configure_axis(gridColor="#1e2a3a", domainColor="#243244", labelColor="#8b98a9", titleColor="#8b98a9", tickColor="#243244")
            .configure_legend(labelColor="#8b98a9", titleColor="#8b98a9")
            .configure_title(color="#e6edf3"))

def _style_base(s: Any) -> Any:
    return (s.set_properties(**{"color": "#e6edf3", "font-family": "var(--wt-mono)", "font-size": "12.5px", "padding": "6px 12px", "border-bottom": "1px solid #182231", "text-align": "right"})
            .set_table_styles([{"selector": "th", "props": [("background-color", "#0d1320"), ("color", "#8b98a9"), ("font-size", "12px"), ("text-transform", "none"), ("letter-spacing", "0"), ("padding", "8px 12px"), ("border-bottom", "1px solid #1e2a3a")]}]))

def _num_style(v, fmt: str = "") -> str:
    try:
        if pd.isna(v):
            return ""
        return f"color:{_num_color(float(v))};font-weight:600"
    except (TypeError, ValueError):
        return ""

def _fmt_pct(v: Optional[float]) -> str:
    return "—" if v is None else f"{v:+.2f}%"

_BOARD_TYPE_LABELS = {
    "concept_em": "东财概念",
    "industry_em": "东财行业",
    "region_em": "东财地域",
    "other_em": "东财其他",
    "index_csi": "中证指数",
    "index_cn": "国证/深证",
}

def _board_type_label(board_type: str) -> str:
    return _BOARD_TYPE_LABELS.get(board_type, board_type or "—")

@st.cache_data(ttl=300, show_spinner=False)
def load_board_foundation() -> dict[str, Any]:
    try:
        repo = Repository(DB_PATH)
        tables = {r[0] for r in repo.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "board_members" not in tables:
            repo.close()
            return {"available": False}
        latest = repo.conn.execute("SELECT MAX(snapshot_date) FROM board_members").fetchone()[0]
        if not latest:
            repo.close()
            return {"available": False}
        summary = pd.read_sql_query(
            """SELECT board_type, COUNT(DISTINCT board_id) AS boards, COUNT(*) AS members,
                      SUM(CASE WHEN weight IS NOT NULL THEN 1 ELSE 0 END) AS weighted_rows,
                      MIN(vendor_date) AS vendor_min, MAX(vendor_date) AS vendor_max
               FROM board_members WHERE snapshot_date = ?
               GROUP BY board_type ORDER BY board_type""",
            repo.conn, params=[latest],
        )
        boards = pd.read_sql_query(
            """SELECT board_id, board_type, board_name, COUNT(*) AS members,
                      SUM(CASE WHEN weight IS NOT NULL THEN 1 ELSE 0 END) AS weighted_rows,
                      ROUND(SUM(COALESCE(weight, 0)), 2) AS weight_sum,
                      MAX(vendor_date) AS vendor_date, MAX(source) AS source,
                      MAX(snapshot_date) AS snapshot_date
               FROM board_members WHERE snapshot_date = ?
               GROUP BY board_id, board_type, board_name
               ORDER BY board_type, board_name""",
            repo.conn, params=[latest],
        )
        csrc = repo.conn.execute(
            "SELECT COUNT(*) AS rows, COUNT(NULLIF(industry,'')) AS mapped, COUNT(DISTINCT industry) AS industries FROM ashare_industry"
        ).fetchone()
        daily = repo.conn.execute(
            "SELECT MAX(trade_date), COUNT(*) FROM daily_kline WHERE trade_date = (SELECT MAX(trade_date) FROM daily_kline)"
        ).fetchone()
        idx = repo.conn.execute(
            "SELECT MAX(trade_date), COUNT(*) FROM index_kline WHERE trade_date = (SELECT MAX(trade_date) FROM index_kline)"
        ).fetchone()
        repo.close()
        summary["类型"] = summary["board_type"].map(_board_type_label)
        boards["类型"] = boards["board_type"].map(_board_type_label)
        return {
            "available": True,
            "latest": latest,
            "summary": summary,
            "boards": boards,
            "csrc": dict(csrc) if csrc else {},
            "daily": {"date": daily[0] if daily else None, "rows": daily[1] if daily else 0},
            "index": {"date": idx[0] if idx else None, "rows": idx[1] if idx else 0},
        }
    except Exception as exc:
        return {"available": False, "error": str(exc)}

@st.cache_data(ttl=300, show_spinner=False)
def load_board_member_view(board_id: str) -> dict[str, Any]:
    try:
        repo = Repository(DB_PATH)
        latest_row = repo.conn.execute(
            "SELECT MAX(snapshot_date) FROM board_members WHERE board_id = ?",
            (board_id,),
        ).fetchone()
        snapshot = latest_row[0] if latest_row else None
        asof_row = repo.conn.execute("SELECT MAX(trade_date) FROM daily_kline").fetchone()
        asof = asof_row[0] if asof_row else None
        if not snapshot:
            repo.close()
            return {"members": pd.DataFrame(), "stats": {}, "asof": asof}
        members = pd.read_sql_query(
            """SELECT m.code, m.name, m.weight, m.vendor_date, m.board_name, m.board_type, m.snapshot_date,
                      d.close, d.pct_chg, d.amount, d.tradestatus, d.is_st
               FROM board_members m
               LEFT JOIN daily_kline d ON d.code = m.code AND d.trade_date = ?
               WHERE m.board_id = ? AND m.snapshot_date = ?
               ORDER BY (m.weight IS NULL), m.weight DESC, m.code""",
            repo.conn, params=[asof, board_id, snapshot],
        )
        repo.close()
        covered = members[members["pct_chg"].notna()].copy() if not members.empty else members
        tradable = covered[(covered["tradestatus"] == 1) & (covered["is_st"] == 0)].copy() if not covered.empty else covered
        eq_ret = float(tradable["pct_chg"].mean()) if not tradable.empty else None
        weighted_ret = None
        w = pd.to_numeric(tradable.get("weight"), errors="coerce") if not tradable.empty else pd.Series(dtype=float)
        if len(w) and w.notna().any() and float(w.fillna(0).sum()) > 0:
            weighted_ret = float((tradable["pct_chg"] * w).sum() / w.sum())
        stats = {
            "members": int(len(members)),
            "covered": int(len(covered)),
            "tradable": int(len(tradable)),
            "coverage": (len(covered) / len(members) * 100.0) if len(members) else None,
            "eq_ret": eq_ret,
            "weighted_ret": weighted_ret,
            "adv_ratio": float((tradable["pct_chg"] > 0).mean() * 100.0) if not tradable.empty else None,
            "amount_yi": float(tradable["amount"].sum() / 1e8) if not tradable.empty else None,
        }
        return {"members": members, "stats": stats, "asof": asof, "snapshot": snapshot}
    except Exception as exc:
        return {"members": pd.DataFrame(), "stats": {}, "error": str(exc)}

_LIMIT_UP = {
    "沪主板": 9.9,
    "深主板": 9.9,
    "创业板": 19.9,
    "科创板": 19.9,
    "北交所": 29.9,
    "其他": 9.9,
}

_HEAT_SORT = {
    "成交额（亿）": "amount",
    "涨跌幅%": "ew_ret",
    "5日涨幅%": "ret5",
    "20日涨幅%": "ret20",
    "换手率%": "turn",
    "上涨家数%": "adv",
    "涨停家数": "limit_up",
    "放量比": "amount_ratio",
}

_BOARD_SCOPE = {
    "概念+行业": ("concept_em", "industry_em"),
    "东财概念": ("concept_em",),
    "东财行业": ("industry_em",),
    "东财地域": ("region_em",),
    "东财其他": ("other_em",),
    "中证指数": ("index_csi",),
    "国证/深证": ("index_cn",),
    "全部": None,
}

@st.cache_data(ttl=600, show_spinner=False)
def load_board_heat() -> dict[str, Any]:
    """Aggregate board members back onto local daily_kline for the latest day."""
    try:
        repo = Repository(DB_PATH)
        latest_snap = repo.conn.execute("SELECT MAX(snapshot_date) FROM board_members").fetchone()[0]
        latest_day = repo.conn.execute("SELECT MAX(trade_date) FROM daily_kline").fetchone()[0]
        if not latest_snap or not latest_day:
            repo.close()
            return {"available": False}
        members = pd.read_sql_query(
            "SELECT board_id, board_type, board_name, code FROM board_members WHERE snapshot_date = ?",
            repo.conn, params=[latest_snap],
        )
        dates = pd.read_sql_query(
            "SELECT DISTINCT trade_date FROM daily_kline WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 25",
            repo.conn, params=[latest_day],
        )["trade_date"].tolist()
        if len(dates) < 2:
            repo.close()
            return {"available": False, "error": "daily_kline 天数不足"}
        kline = pd.read_sql_query(
            "SELECT code, trade_date, close, pct_chg, amount, turn, tradestatus, is_st "
            "FROM daily_kline WHERE trade_date >= ?",
            repo.conn, params=[dates[-1]],
        )
        repo.close()
        kline = kline.sort_values(["code", "trade_date"]).reset_index(drop=True)
        kline["ret5"] = kline.groupby("code", sort=False)["close"].pct_change(5)
        kline["ret20"] = kline.groupby("code", sort=False)["close"].pct_change(20)
        kline["amt_ma5"] = (
            kline.groupby("code", sort=False)["amount"]
            .rolling(5, min_periods=5)
            .mean()
            .reset_index(level=0, drop=True)
        )
        kline["amt_prev5"] = kline.groupby("code", sort=False)["amt_ma5"].shift(1)
        today = kline[kline["trade_date"] == latest_day]
        today = today[(today["tradestatus"] == 1) & (today["is_st"] == 0) & today["pct_chg"].notna()]
        m = members.merge(
            today[["code", "pct_chg", "amount", "turn", "ret5", "ret20", "amt_prev5"]],
            on="code", how="left",
        )
        m["limit"] = m["code"].map(board_of).map(_LIMIT_UP)
        m["limit_up"] = (m["pct_chg"] >= m["limit"]).fillna(False).astype(int)
        valid = m[m["pct_chg"].notna()]
        g = valid.groupby(["board_id", "board_type", "board_name"], sort=False)
        panel = pd.DataFrame({
            "n": g["pct_chg"].size(),
            "ew_ret": g["pct_chg"].mean(),
            "amount": g["amount"].sum(),
            "turn": g["turn"].mean(),
            "adv": g["pct_chg"].apply(lambda s: (s > 0).mean()),
            "limit_up": g["limit_up"].sum(),
            "ret5": g["ret5"].mean(),
            "ret20": g["ret20"].mean(),
            "amt_prev5": g["amt_prev5"].sum(),
        }).reset_index()
        total = members.groupby("board_id").size().rename("total")
        panel = panel.merge(total, on="board_id", how="left")
        panel["amount_ratio"] = panel["amount"] / panel["amt_prev5"]
        panel["amount_yi"] = panel["amount"] / 1e8
        panel["类型"] = panel["board_type"].map(_board_type_label)
        panel["覆盖"] = panel["n"].astype(str) + "/" + panel["total"].astype(str)
        return {"available": True, "snapshot": latest_snap, "day": latest_day, "panel": panel}
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def page_board_heat() -> None:
    _note("把 board_members 成分映射回本地 A 股日线，按板块聚合当日热度：涨跌、成交额、换手、上涨家数、涨停、放量。默认看概念+行业，按成交额排序。")
    data = load_board_heat()
    if not data.get("available"):
        st.info(f"热度数据暂不可用：{data.get('error') or '无数据'}")
        return
    panel = data["panel"]
    st.caption(f"快照 {data['snapshot']} · 交易日 {data['day']} · 板块 {len(panel):,} 个")
    c1, c2, c3 = st.columns([1, 1, 1])
    with c1:
        scope_label = st.selectbox("范围", list(_BOARD_SCOPE), key="board_heat_scope")
    with c2:
        sort_label = st.selectbox("排序", list(_HEAT_SORT), key="board_heat_sort")
    with c3:
        top_n = st.number_input("显示", min_value=10, max_value=100, value=30, step=5, key="board_heat_top")
    types = _BOARD_SCOPE[scope_label]
    df = panel if types is None else panel[panel["board_type"].isin(types)]
    sort_col = _HEAT_SORT[sort_label]
    df = df.sort_values(sort_col, ascending=False).head(int(top_n)).reset_index(drop=True)
    if df.empty:
        st.info("这个范围没有板块。")
        return
    chart = df.sort_values(sort_col, ascending=False).head(15)
    plot = chart[["board_name", sort_col]].rename(columns={"board_name": "板块", sort_col: "value"})
    bar = alt.Chart(plot).mark_bar().encode(
        y=alt.Y("板块:N", sort="-x"),
        x=alt.X("value:Q", title=sort_label),
        color=alt.condition(alt.datum.value >= 0, alt.value("#4ade80"), alt.value("#f87171")),
        tooltip=["板块", alt.Tooltip("value:Q", format=".2f")],
    ).properties(height=320)
    st.altair_chart(_alt_dark(bar), width="stretch")
    view = pd.DataFrame({
        "板块": df["board_name"],
        "类型": df["类型"],
        "覆盖": df["覆盖"],
        "涨跌%": df["ew_ret"].round(2),
        "5日%": (df["ret5"] * 100).round(2),
        "20日%": (df["ret20"] * 100).round(2),
        "成交额亿": df["amount_yi"].round(1),
        "换手%": df["turn"].round(2),
        "上涨%": (df["adv"] * 100).round(1),
        "涨停": df["limit_up"].astype(int),
        "放量比": df["amount_ratio"].round(2),
    })
    view.insert(0, "排名", range(1, len(view) + 1))
    styled = _style_base(view.style.hide(axis="index")).format({
        "涨跌%": "{:+.2f}", "5日%": "{:+.2f}", "20日%": "{:+.2f}",
        "成交额亿": "{:,.1f}", "换手%": "{:,.2f}", "上涨%": "{:,.1f}",
        "涨停": "{:,.0f}", "放量比": "{:,.2f}",
    }, na_rep="—")
    for col in ("涨跌%", "5日%", "20日%"):
        styled = styled.map(_num_style, subset=[col])
    _show(styled, width="stretch")
    st.caption("涨停按交易所属性口径（主板≥9.9% / 创业·科创≥19.9% / 北交所≥29.9%）；放量比 = 当日成交额 / 前 5 日日均；覆盖 = 有当日行情的成分数 / 总成分数。")


def page_boards() -> None:
    _page_header("板块 / 指数", "热度监控 + 配置探查 · 本地日线聚合 5000+ 只 · 预发只读")
    tab_heat, tab_config = st.tabs(["热度监控", "配置探查"])
    with tab_heat:
        page_board_heat()
    with tab_config:
        page_boards_config()


def page_boards_config() -> None:
    _note("数据基建：board_members 只存板块/指数成分与权重；板块涨跌用本地 A 股日线即时聚合。东财行业/概念没有权重，中证指数权重完整，国证/深证文件只有前 10 名权重。")
    data = load_board_foundation()
    if not data.get("available"):
        st.info(f"board_members 暂不可用：{data.get('error') or '无数据'}")
        return
    summary = data["summary"]
    boards = data["boards"]
    csrc = data.get("csrc") or {}
    daily = data.get("daily") or {}
    idx = data.get("index") or {}
    _card_row([
        {"label": "配置快照", "value": str(data.get("latest") or "—"), "sub": "board_members 最新 snapshot_date", "accent": "#e6b450"},
        {"label": "板块/指数", "value": f"{int(summary['boards'].sum()):,}", "sub": f"成分 {int(summary['members'].sum()):,} 行", "accent": "#38bdf8"},
        {"label": "证监会行业", "value": f"{int(csrc.get('industries') or 0)}", "sub": f"映射 {int(csrc.get('mapped') or 0):,} 只", "accent": "#4ade80"},
        {"label": "本地行情", "value": str(daily.get("date") or "—"), "sub": f"股票 {int(daily.get('rows') or 0):,} 行 · 指数 {idx.get('rows') or 0}/8", "accent": "#fbbf24"},
    ], cols=4)

    _sec("配置表覆盖")
    view = summary[["类型", "boards", "members", "weighted_rows", "vendor_min", "vendor_max"]].rename(columns={
        "boards": "板块数", "members": "成分行", "weighted_rows": "有权重行",
        "vendor_min": "最早生效日", "vendor_max": "最新生效日",
    })
    _show(_style_base(view.style.hide(axis="index")).format({"板块数": "{:,.0f}", "成分行": "{:,.0f}", "有权重行": "{:,.0f}"}, na_rep="—"), width="stretch")

    _sec("查一个板块 / 指数")
    c1, c2 = st.columns([1, 2])
    type_labels = ["全部"] + [_BOARD_TYPE_LABELS[t] for t in sorted(_BOARD_TYPE_LABELS)]
    with c1:
        picked_label = st.selectbox("类型", type_labels, key="board_type_filter")
    with c2:
        keyword = st.text_input("搜索", placeholder="输入板块名、指数名、代码，如 半导体 / 沪深300 / BK / 000300", key="board_keyword")
    filtered = boards.copy()
    if picked_label != "全部":
        inv = {v: k for k, v in _BOARD_TYPE_LABELS.items()}
        filtered = filtered[filtered["board_type"] == inv[picked_label]]
    if keyword.strip():
        q = keyword.strip().lower()
        mask = (
            filtered["board_id"].astype(str).str.lower().str.contains(q, regex=False)
            | filtered["board_name"].fillna("").astype(str).str.lower().str.contains(q, regex=False)
        )
        filtered = filtered[mask]
    filtered = filtered.sort_values(["board_type", "board_name", "board_id"])
    if filtered.empty:
        st.info("没有匹配的板块/指数。")
        return
    options = filtered["board_id"].tolist()
    default = next((i for i, bid in enumerate(options) if bid in {"CSI:000300", "CN:399303"}), 0)
    selected = st.selectbox(
        "选择", options, index=default,
        format_func=lambda bid: f"{filtered.loc[filtered['board_id'] == bid, '类型'].iloc[0]} · {filtered.loc[filtered['board_id'] == bid, 'board_name'].iloc[0]} · {bid}",
        key="board_pick",
    )
    table = filtered[["类型", "board_id", "board_name", "members", "weighted_rows", "weight_sum", "vendor_date", "source", "snapshot_date"]].rename(columns={
        "board_id": "ID", "board_name": "名称", "members": "成分", "weighted_rows": "有权重",
        "weight_sum": "权重合计", "vendor_date": "生效日", "source": "来源", "snapshot_date": "快照",
    }).head(80)
    _show(_style_base(table.style.hide(axis="index")).format({"成分": "{:,.0f}", "有权重": "{:,.0f}", "权重合计": "{:,.2f}"}, na_rep="—"), width="stretch")
    st.caption(f"当前筛选 {len(filtered):,} 个，表格先显示前 80 个；下拉选择可查看成分。")

    detail = load_board_member_view(selected)
    members = detail.get("members", pd.DataFrame())
    stats = detail.get("stats") or {}
    row = boards[boards["board_id"] == selected].iloc[0]
    _sec(f"成分明细 · {row['board_name']} · {selected}")
    _card_row([
        {"label": "本地覆盖", "value": "—" if stats.get("coverage") is None else f"{stats['coverage']:.1f}%", "sub": f"{stats.get('covered', 0):,}/{stats.get('members', 0):,} 只 · {detail.get('asof') or '—'}", "accent": "#38bdf8"},
        {"label": "等权涨跌", "value": _fmt_pct(stats.get("eq_ret")), "sub": f"可交易 {stats.get('tradable', 0):,} 只", "accent": "#e6b450"},
        {"label": "权重涨跌", "value": _fmt_pct(stats.get("weighted_ret")), "sub": "仅权重完整时有参考意义", "accent": "#4ade80"},
        {"label": "上涨家数", "value": "—" if stats.get("adv_ratio") is None else f"{stats['adv_ratio']:.1f}%", "sub": "剔除停牌和 ST", "accent": "#fbbf24"},
        {"label": "成交额", "value": "—" if stats.get("amount_yi") is None else f"{stats['amount_yi']:.1f}亿", "sub": "本地成分合计", "accent": "#a78bfa"},
    ], cols=5)
    if members.empty:
        st.info("这个板块没有成分。")
        return
    mview = members[["code", "name", "weight", "close", "pct_chg", "amount", "tradestatus", "is_st"]].rename(columns={
        "code": "代码", "name": "名称", "weight": "权重%", "close": "收盘", "pct_chg": "涨跌%",
        "amount": "成交额", "tradestatus": "交易", "is_st": "ST",
    }).copy()
    if "成交额" in mview:
        mview["成交额"] = pd.to_numeric(mview["成交额"], errors="coerce") / 1e8
    styled = _style_base(mview.head(300).style.hide(axis="index")).format({
        "权重%": "{:,.4f}", "收盘": "{:,.2f}", "涨跌%": "{:+.2f}", "成交额": "{:,.2f}亿",
    }, na_rep="—")
    styled = styled.map(_num_style, subset=["涨跌%"])
    _show(styled, width="stretch")
    st.caption("成分表最多显示前 300 行；北交所或缺本地日线的成分会显示空行情。")

def _similar_window_days(span_days: int) -> int:
    """Calendar days of universe to load for a template spanning *span_days*.

    Every candidate is cut to its own last N bars, so the template's span is
    also the history the pool needs.  The 1.25 slack leaves room for halted
    names and the 120-day floor keeps short templates on a usable pool.
    """
    need = int(span_days * 1.25) + 40
    return max(SIMILAR_WINDOW_MIN_DAYS, need)


@st.cache_data(ttl=3600, show_spinner=False)
def _similarity_universe(
    window_days: int = 420,
    end: str | None = None,
) -> tuple[dict[str, dict[str, list]], dict[str, str], str, str | None]:
    """Aligned daily bars for the screen. Prefer baostock; never invent OHLC.

    *window_days* is how far back to load, in calendar days.  The page sizes
    it from the template's own length, because every candidate is cut to its
    last N bars and a template longer than the window leaves no pool at all.
    The fourth return value is a dropped partial session date, or None.
    """
    start = (date.today() - pd.Timedelta(days=int(window_days))).strftime("%Y-%m-%d")
    try:
        repo = Repository(DB_PATH)
        bars = repo.daily_bars(start=start, end=end)
        names = repo.universe_names()
        repo.close()
        if bars:
            bars, dropped = trim_partial_session(bars)
            try:
                for item in load_watchlist(WATCHLIST_PATH):
                    if item.market == "china":
                        names.setdefault(to_baostock_code(item.tv_symbol), item.name)
            except Exception:
                pass
            rng = f"{start or '?'}→{end or '最新'}"
            return bars, names, f"全市场 {len(bars)} 只 · baostock daily_kline · {rng}", dropped
    except Exception:
        pass
    if start is not None:
        return {}, {}, "无 baostock daily_kline · 固定窗不可用（不拿 tvscreener 冒充日 K）", None
    try:
        items = [i for i in load_watchlist(WATCHLIST_PATH) if i.market == "china"]
    except Exception:
        items = []
    bars, names = {}, {}
    for item in items:
        hist = build_daily_history(DB_PATH, item.tv_symbol)
        if hist.empty:
            continue
        bars[item.tv_symbol] = {
            "trade_date": [d.strftime("%Y-%m-%d") for d in hist.index],
            "open": [float(x) for x in hist["open"].tolist()],
            "high": [float(x) for x in hist["high"].tolist()],
            "low": [float(x) for x in hist["low"].tolist()],
            "close": [float(x) for x in hist["close"].tolist()],
            "volume": [float(x) for x in hist["volume"].tolist()],
        }
        names[item.tv_symbol] = item.name
    return bars, names, f"A股 watchlist {len(bars)} 只 · tvscreener 快照积累（仅 trailing，无换手/筹码）", None


@st.cache_data(ttl=3600, show_spinner=False)
def _market_frame() -> tuple[dict[str, str], dict[str, dict[str, float]]]:
    """CSRC industry and benchmark pct_chg. Empty when the analysis DB is absent."""
    try:
        repo = Repository(DB_PATH)
        industry = repo.industry_map()
        moves = load_index_moves(repo.conn)
        repo.close()
        return industry, moves
    except Exception:
        return {}, {}

_PAIR_SCALE = alt.Scale(range=["#e6b450", "#38bdf8"])
_CHART_W = 980
# MA colours read on the dark theme and stay clear of the red/green candles.
_MA_COLORS = ("#e6b450", "#38bdf8", "#a78bfa", "#f472b6", "#fbbf24")
_MA_PERIODS = (7, 30, 55, 120)


def _ma_frame(dates: list, close: list, slice_n: int, periods=None) -> pd.DataFrame:
    """Moving averages for the last *slice_n* bars, in long form.

    Averages are taken on the full series and sliced afterwards, so the first
    drawn bar already has a real long MA instead of a mean of whatever few
    bars fell inside the window.
    """
    periods = periods or _MA_PERIODS
    n = int(slice_n)
    if not dates or not close or len(dates) < 2:
        return pd.DataFrame()
    c = pd.to_numeric(pd.Series(close), errors="coerce")
    if c.isna().all():
        return pd.DataFrame()
    d = pd.to_datetime(pd.Series(dates))
    rows = []
    for period in periods:
        if c.size < period:
            continue
        ma = c.rolling(period).mean()
        tail_ma = ma.iloc[-n:]
        tail_d = d.iloc[-n:]
        rows.append(pd.DataFrame({
            "trade_date": tail_d.to_numpy(),
            f"ma{period}": tail_ma.to_numpy(),
        }))
    if not rows:
        return pd.DataFrame()
    out = rows[0]
    for extra in rows[1:]:
        out = out.merge(extra, on="trade_date", how="outer")
    long = out.melt("trade_date", var_name="ma", value_name="value").dropna(subset=["value"])
    return long


def _ohlc_from_bars(bars: dict, slice_n: int) -> pd.DataFrame:
    """Last *slice_n* bars as an OHLC frame. Empty if the slice is unusable."""
    n = int(slice_n)
    dates = bars.get("trade_date") or []
    if len(dates) < 2:
        return pd.DataFrame()
    def _tail(key: str) -> list:
        xs = bars.get(key) or []
        return xs[-n:]
    data = {
        "trade_date": pd.to_datetime(_tail("trade_date")),
        "open": pd.to_numeric(_tail("open"), errors="coerce"),
        "high": pd.to_numeric(_tail("high"), errors="coerce"),
        "low": pd.to_numeric(_tail("low"), errors="coerce"),
        "close": pd.to_numeric(_tail("close"), errors="coerce"),
        "volume": pd.to_numeric(_tail("volume"), errors="coerce"),
    }
    if bars.get("turn"):
        data["turn"] = pd.to_numeric(_tail("turn"), errors="coerce")
    df = pd.DataFrame(data)
    return df.dropna(subset=["open", "high", "low", "close"])


def _render_kline_panel(
    df: pd.DataFrame,
    title: str,
    width: int = _CHART_W,
    mark_start: date | None = None,
    mark_end: date | None = None,
    bars: dict | None = None,
    slice_n: int | None = None,
    zero_baseline: bool = True,
    ma_periods: tuple[int, ...] | list[int] | None = None,
) -> None:
    """K + volume + moving averages. Own price axis. Optional yellow band."""
    if df.empty:
        st.info("这段没有日 K。")
        return
    plot = df.copy()
    plot["up"] = plot["close"] >= plot["open"]
    tips = ["trade_date:T", "open:Q", "high:Q", "low:Q", "close:Q"]
    if "volume" in plot.columns:
        tips.append("volume:Q")
    if "turn" in plot.columns:
        tips.append("turn:Q")
    price_scale = alt.Scale(zero=zero_baseline)
    rules = alt.Chart(plot).mark_rule().encode(
        x="trade_date:T", y=alt.Y("low:Q", title=None, scale=price_scale), y2="high:Q",
        color=alt.condition("datum.up", alt.value("#f87171"), alt.value("#4ade80")),
    )
    candles = alt.Chart(plot).mark_bar(size=5).encode(
        x=alt.X("trade_date:T", title=None),
        y=alt.Y("open:Q", title=None, scale=price_scale),
        y2="close:Q",
        color=alt.condition("datum.up", alt.value("#f87171"), alt.value("#4ade80")),
        tooltip=tips,
    )
    layers = rules + candles
    ma_long = (
        _ma_frame(bars.get("trade_date") or [], bars.get("close") or [], slice_n, ma_periods)
        if bars is not None and slice_n
        else pd.DataFrame()
    )
    if not ma_long.empty:
        use_periods = list(ma_periods) if ma_periods else list(_MA_PERIODS)
        ma_order = [f"ma{p}" for p in use_periods if f"ma{p}" in set(ma_long["ma"])]
        layers = layers + alt.Chart(ma_long).mark_line(strokeWidth=1.4).encode(
            x="trade_date:T",
            y=alt.Y("value:Q", scale=price_scale),
            color=alt.Color(
                "ma:N",
                scale=alt.Scale(domain=ma_order, range=list(_MA_COLORS[: len(ma_order)])),
                legend=alt.Legend(title=None, orient="top", direction="horizontal"),
            ),
            tooltip=["ma:N", alt.Tooltip("value:Q", format=".2f")],
        )
    if mark_start is not None and mark_end is not None:
        band = alt.Chart(pd.DataFrame({
            "x": [pd.Timestamp(mark_start)],
            "x2": [pd.Timestamp(mark_end)],
        })).mark_rect(opacity=0.18, color="#e6b450").encode(x="x:T", x2="x2:T")
        layers = band + layers
    kline = layers.properties(height=220, width=width, title=title)
    if "volume" in plot.columns and plot["volume"].notna().any():
        vol = alt.Chart(plot).mark_bar(size=5).encode(
            x=alt.X("trade_date:T", title=None),
            y=alt.Y("volume:Q", title="量", axis=alt.Axis(format="~s")),
            color=alt.condition("datum.up", alt.value("#f87171"), alt.value("#4ade80")),
            tooltip=tips,
        ).properties(height=64, width=width)
        ch = alt.vconcat(kline, vol).resolve_scale(x="shared")
    else:
        ch = kline
    st.altair_chart(_alt_dark(ch), width="stretch")


def _chip_snapshot(bars: dict, slice_n: int) -> dict | None:
    """Chip pile on the last bar of this window, in yuan."""
    if not (bars.get("turn") and bars.get("high") and bars.get("low") and bars.get("close")):
        return None
    n = max(1, int(slice_n))
    high = bars["high"][-n:]
    low = bars["low"][-n:]
    close_s = bars["close"][-n:]
    turn = bars["turn"][-n:]
    if not close_s:
        return None
    ts = (bars.get("tradestatus") or [1] * len(close_s))[-n:]
    hist, pmin, pmax = chip_histogram(high, low, close_s, turn, ts)
    if float(sum(hist)) <= 0:
        return None
    last = close_s[-1]
    if last is None or last != last or float(last) <= 0:
        return None
    last = float(last)
    dates = [str(d)[:10] for d in (bars.get("trade_date") or [])]
    return {
        "hist": hist,
        "pmin": float(pmin),
        "pmax": float(pmax),
        "close": last,
        "day": dates[-1] if dates else "",
        "stats": distribution_stats(hist, float(pmin), float(pmax), last),
    }


def _last_chip_chart(snap: dict, title: str, width: int = 460) -> alt.Chart:
    """Last-day chip bars, close as a gold rule, winner ratio on that rule."""
    hist = snap["hist"]
    pmin, pmax = float(snap["pmin"]), float(snap["pmax"])
    close = float(snap["close"])
    n = len(hist)
    if pmax > pmin:
        step = (pmax - pmin) / n
        centers = [pmin + (i + 0.5) * step for i in range(n)]
        domain = [pmin, pmax]
        half = step / 2
    else:
        centers = [pmin] * n
        pad = max(abs(pmin) * 0.02, 0.05)
        domain = [pmin - pad, pmin + pad]
        half = pad
    stats = snap.get("stats") or {}
    winner = stats.get("mass_below_close")
    winner_txt = "—" if winner is None else f"{float(winner):.1%}"
    rows = []
    for i, mass in enumerate(hist):
        px = centers[i]
        rows.append({
            "x0": px - half,
            "x1": px + half,
            "px": px,
            "mass": float(mass),
            "side": "获利" if px <= close else "套牢",
        })
    df = pd.DataFrame(rows)
    x_scale = alt.Scale(domain=domain, nice=False, zero=False)
    bars = alt.Chart(df).mark_bar().encode(
        x=alt.X("x0:Q", scale=x_scale, title="价格"),
        x2="x1:Q",
        y=alt.Y("mass:Q", title="筹码", axis=alt.Axis(format="%")),
        color=alt.Color(
            "side:N",
            scale=alt.Scale(domain=["获利", "套牢"], range=["#f87171", "#64748b"]),
            legend=alt.Legend(title=None, orient="top"),
        ),
        tooltip=[
            alt.Tooltip("px:Q", title="价格", format=".2f"),
            alt.Tooltip("mass:Q", title="质量", format=".1%"),
            alt.Tooltip("side:N", title=""),
        ],
    )
    rule = alt.Chart(pd.DataFrame({"px": [close]})).mark_rule(
        color="#e6b450", strokeWidth=2,
    ).encode(x=alt.X("px:Q", scale=x_scale))
    align = "right" if close >= (domain[0] + domain[1]) / 2 else "left"
    label = alt.Chart(pd.DataFrame({
        "px": [close],
        "mass": [float(df["mass"].max()) if len(df) else 0.0],
        "text": [f"收盘 {close:.2f} · 获利 {winner_txt}"],
    })).mark_text(
        align=align, dx=-6 if align == "right" else 6, baseline="bottom",
        color="#e6edf3", fontSize=12, fontWeight=600, font="PingFang SC",
    ).encode(x=alt.X("px:Q", scale=x_scale), y="mass:Q", text="text:N")
    layers = bars + rule + label
    peaks = stats.get("peaks") or []
    if peaks:
        peak_rows = []
        for peak in peaks:
            i = min(range(n), key=lambda k: abs(centers[k] - float(peak["px"])))
            peak_rows.append({
                "px": centers[i],
                "mass": float(hist[i]),
                "text": f"{float(peak['px']):.2f}",
            })
        peak_df = pd.DataFrame(peak_rows)
        layers = layers + alt.Chart(peak_df).mark_point(
            shape="triangle-down", size=70, color="#e6b450", filled=True,
        ).encode(
            x=alt.X("px:Q", scale=x_scale), y="mass:Q",
            tooltip=[alt.Tooltip("text:N", title="峰")],
        )
    return layers.properties(height=220, width=width, title=title or None)


def _render_last_chip(snap: dict, title: str, width: int = 460) -> None:
    snap_stats = snap.get("stats") or {}
    peaks = snap_stats.get("peaks") or []
    winner = snap_stats.get("mass_below_close")
    winner_txt = "—" if winner is None else f"{float(winner):.1%}"
    st.altair_chart(_alt_dark(_last_chip_chart(snap, title, width)), width="stretch")
    peak_txt = "、".join(
        f"{float(p['px']):.2f}（{float(p['vs_close']):+.1%}，{float(p['mass']):.0%}）"
        for p in peaks
    ) or "没有分开的峰"
    day = snap.get("day") or "窗口最后一天"
    st.caption(f"{day} · 获利 {winner_txt} · 峰 {peak_txt}")


def _overlay_pair(
    eligible: dict,
    ref: str,
    pick: str,
    names: dict,
    key: str,
    slice_n: int,
    title: str,
    y_title: str,
    do_norm: bool,
) -> None:
    """Two-series overlay. *do_norm* min-maxes each name onto [0,1] (price shape).
    Leave it off when the unit is already comparable (换手 %)."""
    chart_rows = []
    for code in (ref, pick):
        raw = (eligible.get(code) or {}).get(key)
        if not raw:
            continue
        tail = raw[-slice_n:]
        vals = [0.0 if x is None or x != x else float(x) for x in tail]
        series = normalize(vals) if do_norm else vals
        label = names.get(code) or code
        chart_rows.extend({"t": i, "value": float(v), "series": label} for i, v in enumerate(series))
    if not chart_rows:
        st.caption(f"{title}：无序列")
        return
    line = alt.Chart(pd.DataFrame(chart_rows)).mark_line(strokeWidth=2).encode(
        x=alt.X("t:Q", title="窗口内第 N 个交易日"),
        y=alt.Y("value:Q", title=y_title),
        color=alt.Color("series:N", scale=_PAIR_SCALE, legend=alt.Legend(title=None, orient="top")),
        tooltip=["series", "t", "value"],
    ).properties(height=200, width=_CHART_W, title=title)
    st.altair_chart(_alt_dark(line), width="stretch")

def _similar_logger() -> logging.Logger:
    log = logging.getLogger("whaletrail.similar")
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    log.propagate = False
    log_name = "similar-scan.stage.log" if os.environ.get("WT_ENV") == "stage" else "similar-scan.log"
    path = DATA_ROOT / "logs" / log_name
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = logging.FileHandler(path, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(fh)
    return log


@st.cache_data(ttl=3600, show_spinner=False)
def _ref_deep_history(code: str, start: str) -> dict[str, dict[str, list]]:
    """The reference name's own bars from *start*, one symbol only.

    A template window can reach further back than the universe fetch; pulling
    deep history for just the template keeps that cheap.
    """
    try:
        repo = Repository(DB_PATH)
        bars = repo.daily_bars(start=start, codes=[code])
        repo.close()
        return bars
    except Exception:
        return {}


def _feat_cell(feat: dict, key: str, digits: int = 2, scale: float = 1.0):
    val = feat.get(key)
    if val is None:
        return None
    return round(float(val) * scale, digits)


def _template_choices() -> tuple[list[str], dict[str, str]]:
    labels: list[str] = []
    by_label: dict[str, str] = {}
    for key, spec in DEMOS.items():
        label = f"{spec['title']} （{spec['start']} 至 {spec['end']}）"
        labels.append(label)
        by_label[label] = key
    labels.append("自选")
    return labels, by_label


def _coerce_date(cur: Any, default: date) -> date:
    if isinstance(cur, datetime):
        return cur.date()
    if isinstance(cur, date):
        return cur
    if isinstance(cur, str):
        try:
            return date.fromisoformat(cur.strip()[:10].replace("/", "-").replace(".", "-"))
        except ValueError:
            return default
    return default


def page_similar() -> None:
    _page_header("相似选股", "选一个模板，看现在哪些股票走势接近。")
    labels, by_label = _template_choices()
    if "similar_book_demo" not in st.session_state:
        st.session_state["similar_book_demo"] = "自选"
    book = st.selectbox("模板", labels, key="similar_book_demo")
    demo_key = by_label.get(book)
    locked = demo_key is not None

    if locked and st.session_state.get("_similar_book_applied") != demo_key:
        spec = DEMOS[demo_key]
        st.session_state["similar_scan_start"] = date.fromisoformat(spec["start"])
        st.session_state["similar_scan_end"] = date.fromisoformat(spec["end"])
    elif not locked:
        st.session_state["_similar_book_applied"] = None
    for _date_key, _date_default in (
        ("similar_scan_start", _cn_today() - timedelta(days=126)),
        ("similar_scan_end", _cn_today()),
    ):
        fixed = _coerce_date(st.session_state.get(_date_key), _date_default)
        if st.session_state.get(_date_key) != fixed:
            st.session_state[_date_key] = fixed

    # Size the universe fetch from the template's own span, before loading it.
    pending_start = _coerce_date(st.session_state.get("similar_scan_start"), _cn_today() - timedelta(days=126))
    pending_end = _coerce_date(st.session_state.get("similar_scan_end"), _cn_today())
    span_days = max(1, (pending_end - pending_start).days)
    over_cap = span_days > SIMILAR_TEMPLATE_MAX_DAYS
    window_days = min(
        _similar_window_days(span_days),
        _similar_window_days(SIMILAR_TEMPLATE_MAX_DAYS),
    )

    bars, names, _source_label, dropped_session = _similarity_universe(window_days=window_days)
    all_codes = sorted(bars) if bars else []
    window_start = (date.today() - pd.Timedelta(days=window_days)).strftime("%Y-%m-%d")

    def _label(code: str) -> str:
        name = names.get(code) or ""
        return f"{name} ({code})" if name else code

    # A demo locks its own code, so switching templates must re-point the
    # picker.  The dates were set before the fetch; the code needs all_codes.
    if locked and st.session_state.get("_similar_book_applied") != demo_key:
        spec = DEMOS[demo_key]
        if spec["symbol"] in all_codes:
            st.session_state["similar_ref_pick"] = spec["symbol"]
        st.session_state["_similar_book_applied"] = demo_key

    pick_options = all_codes or ["—"]
    if st.session_state.get("similar_ref_pick") not in pick_options:
        fallback = DEMOS["yuandong"]["symbol"]
        st.session_state["similar_ref_pick"] = fallback if fallback in pick_options else pick_options[0]

    with st.container(border=True):
        left, right = st.columns([1.2, 1.25], gap="large")
        with left:
            ref_pick = st.selectbox(
                "代码或名称",
                pick_options,
                format_func=_label,
                key="similar_ref_pick",
                disabled=locked or not all_codes,
                filter_mode="fuzzy",
                placeholder="输入代码或名称",
            )
            d1, d2 = st.columns(2)
            with d1:
                mark_start = st.date_input(
                    "起始日期", key="similar_scan_start", disabled=locked,
                )
            with d2:
                mark_end = st.date_input(
                    "结束日期", key="similar_scan_end", disabled=locked,
                )
            clicked = st.button(
                "查询相似股票", type="primary", key="similar_scan_btn", width="stretch",
            )
        with right:
            st.markdown(
                '<div class="opt-rule">自定义选项<span>（一般不用改）</span></div>',
                unsafe_allow_html=True,
            )
            preset = st.radio(
                "打分偏好",
                tuple(WEIGHT_PRESETS.keys()),
                index=list(WEIGHT_PRESETS.keys()).index("均衡"),
                horizontal=True,
                key="similar_screen_preset",
            )
            n1, n2 = st.columns([1, 1])
            with n1:
                recall_n = st.number_input(
                    "召回池", min_value=20, max_value=500, value=DEFAULT_SCREEN_RECALL,
                    step=50, key="similar_screen_recall",
                )
            with n2:
                top_n = st.number_input("显示", min_value=5, max_value=80, value=40, step=5, key="similar_top_n")
            b1, b2 = st.columns([1, 1])
            with b1:
                exclude_st = st.checkbox("排除 ST", value=True, key="similar_exclude_st")
            with b2:
                exclude_growth = st.checkbox(
                    "只看主板（剔除科创/创业）", value=True, key="similar_exclude_growth",
                )
            preview = st.radio(
                "模板预览", ("日 K", "筹码", "K + 筹码"),
                horizontal=True, key="similar_tpl_view",
            )
    weights = WEIGHT_PRESETS[preset]
    scan_boards = DEFAULT_EXCLUDE_BOARDS if exclude_growth else ()
    if not bars:
        st.info("暂无行情。")
        return
    if mark_end < mark_start:
        st.warning("结束日期不能早于起始日期。")
        return
    if locked:
        ref = DEMOS[demo_key]["symbol"]
    else:
        ref = ref_pick
        if ref not in bars:
            st.caption("没有这只。")
            return

    scan_input = bars
    deep: dict = {}
    if ref not in scan_input or mark_start.isoformat() < window_start:
        deep = _ref_deep_history(ref, mark_start.isoformat())
        if deep.get(ref):
            scan_input = {**bars, ref: deep[ref]}
    if over_cap:
        st.warning(
            f"模板跨度约 {span_days} 天，超过一年（{SIMILAR_TEMPLATE_MAX_DAYS} 天）上限。"
            "这段长度下候选股是按各自最近 N 根比形态，越长的区间越容易撞出巧合，"
            "而且召回耗时随根数平方增长。请把起始日期收到一年以内再查。"
        )
        return
    built = build_scan_pool(scan_input, ref, mark_start.isoformat(), mark_end.isoformat())
    if built is None:
        st.caption("这段不足 10 个交易日。")
        return
    template_bars, eligible, slice_n = built
    cand_end = max(
        (str((b.get("trade_date") or [""])[-1])[:10] for b in bars.values()), default=""
    )

    if preview in ("日 K", "K + 筹码"):
        _render_kline_panel(
            _ohlc_from_bars(template_bars, slice_n), _label(ref),
            bars=template_bars, slice_n=slice_n,
        )
    if preview in ("筹码", "K + 筹码"):
        snap_ref = _chip_snapshot(template_bars, slice_n)
        if snap_ref is not None:
            _render_last_chip(snap_ref, f"末日筹码 · {_label(ref)}", width=_CHART_W)
        else:
            st.caption("这段没有换手，筹码图先不画。")
    st.caption(f"模板 {slice_n} 根 · {mark_start} 至 {mark_end}")
    if len(eligible) <= 2:
        st.warning(
            f"候选池只有 {len(eligible)} 只 —— 模板比取数窗口长。"
            f"这段约 {span_days} 天，取数窗口 {window_days} 天。"
        )

    sig = (
        ref, mark_start.isoformat(), mark_end.isoformat(),
        int(recall_n), preset, bool(exclude_st), tuple(scan_boards),
    )
    if clicked:
        t0 = time.perf_counter()
        with st.spinner("正在查询…"):
            ranked, info = screen_similar(
                eligible[ref],
                eligible,
                recall_n=int(recall_n),
                weights=weights,
                exclude_st=exclude_st,
                exclude_boards=scan_boards,
            )
        elapsed = time.perf_counter() - t0
        ranked = [m for m in ranked if m.code != ref]
        used_w = info["weights"]
        sidike = next(({"rank": i, "recall": m.recall_rank, "corr": m.close_corr, "score": m.score}
                       for i, m in enumerate(ranked, start=1) if m.code == "sz.300806"), None)
        payload = {
            "ref": ref,
            "ref_name": names.get(ref),
            "start": mark_start.isoformat(),
            "end": mark_end.isoformat(),
            "cand_end": cand_end,
            "dropped_session": dropped_session,
            "bars": slice_n,
            "eligible": len(eligible),
            "recall_n": int(recall_n),
            "top_n": int(top_n),
            "preset": preset,
            "weights": used_w,
            "exclude_st": bool(exclude_st),
            "exclude_boards": list(scan_boards),
            "elapsed_s": round(elapsed, 2),
            "template_stage": info["template_stage"],
            "template_features": info["template_features"],
            "top20": [m.code for m in ranked[:20]],
            "sz.300806": sidike,
        }
        keep = {ref} | {m.code for m in ranked}
        _similar_logger().info(json.dumps(payload, ensure_ascii=False))
        st.session_state["similar_scan"] = {
            "sig": sig, "ranked": ranked, "used_w": used_w, "slice_n": slice_n,
            "elapsed": elapsed, "payload": payload,
            "ref": ref,
            "bars": {c: eligible[c] for c in keep if c in eligible},
        }
    state = st.session_state.get("similar_scan")
    if not state:
        return
    ranked = state["ranked"]
    slice_n = state["slice_n"]
    view_bars = state.get("bars") or eligible
    view_ref = state.get("ref") or ref
    pl = state.get("payload") or {}
    stale = state.get("sig") != sig
    if pl:
        msg = (
            f"{pl.get('ref_name') or pl.get('ref')} {pl.get('start')} 至 {pl.get('end')}"
            f" · 召回 {len(ranked)} 只 · {pl.get('preset') or ''} · {pl.get('elapsed_s')} 秒"
        )
        if stale:
            st.warning("条件已改，这是上次的结果。再点查询。")
        else:
            st.caption(msg)
    if not ranked:
        st.caption("没有可对照的股票。")
        return

    shown = ranked[: int(top_n)]
    asof = (pl or {}).get("cand_end") or ""
    industry, index_by_day = _market_frame()
    sectors = sector_moves(bars, industry, asof) if asof else {}
    index_day = index_by_day.get(asof, {})
    contexts: dict[str, dict] = {}

    def _ctx(code: str) -> dict:
        cached = contexts.get(code)
        if cached is None:
            cached = name_context(
                code, bars.get(code) or {}, industry, sectors, index_day, asof,
            )
            contexts[code] = cached
        return cached

    rows = []
    for i, m in enumerate(shown, start=1):
        delta = m.delta
        feat = m.features or {}
        under = feat.get("all_under")
        ctx = _ctx(m.code)
        rows.append({
            "排序": i,
            "召回": m.recall_rank,
            "代码": m.code,
            "名称": names.get(m.code, ""),
            "属性": ctx.get("board") or "—",
            "行业": ctx.get("industry_cut") or "—",
            "流通市值": cap_text(ctx.get("float_yi")),
            "体量": ctx.get("cap_band") or "—",
            "对上证": ctx.get("vs_index") or "—",
            "对板块": ctx.get("vs_sector") or "—",
            "分数": round(m.score, 3),
            "末峰": _feat_cell(feat, "end_n_peaks", 0),
            "峰日峰": _feat_cell(feat, "peak_n_peaks", 0),
            "谷日峰": _feat_cell(feat, "trough_n_peaks", 0),
            "偏度": _feat_cell(feat, "end_skew", 2),
            "离散": _feat_cell(feat, "end_std", 1, 100),
            "前峰量比": _feat_cell(feat, "vol_climax", 2),
            "3日": _feat_cell(feat, "ret3", 1, 100),
            "5日": _feat_cell(feat, "ret5", 1, 100),
            "对MA7": _feat_cell(feat, "ma7", 1, 100),
            "对MA55": _feat_cell(feat, "ma55", 1, 100),
            "对MA120": _feat_cell(feat, "ma120", 1, 100),
            "箱内": _feat_cell(feat, "box_pos", 2),
            "箱高": _feat_cell(feat, "box_width", 1, 100),
            "震荡": _feat_cell(feat, "chop", 1),
            "四线": None if under is None else ("全在价格下" if under == 1.0 else "未全在下"),
            "Δ": None if delta is None else (f"+{delta}" if delta > 0 else str(delta)),
        })
    df = pd.DataFrame(rows)
    pick_codes = [m.code for m in shown]
    pick = pick_codes[0]
    try:
        event = st.dataframe(
            df,
            hide_index=True,
            width="stretch",
            on_select="rerun",
            selection_mode="single-row",
            key="similar_tbl",
        )
        sel_rows = list(getattr(getattr(event, "selection", None), "rows", []) or [])
        if sel_rows:
            idx = int(sel_rows[0])
            if 0 <= idx < len(pick_codes):
                pick = pick_codes[idx]
    except TypeError:
        styled = _style_base(df.style.hide(axis="index"))
        _show(styled, width="stretch")
        pick = st.selectbox("对照个股", pick_codes, format_func=_label)
    st.caption("点一行看对照。分数越小越接近模板。流通市值、对上证、对板块不参与排序。")

    m_pick = next((m for m in ranked if m.code == pick), shown[0])
    pick = m_pick.code
    feat = m_pick.features or {}

    def _fnum(key: str, digits: int = 2) -> str:
        val = feat.get(key)
        return "—" if val is None else f"{float(val):.{digits}f}"

    _sec(f"1v1 对照 · {_label(view_ref)}  vs  {_label(pick)}")
    tfeat = (pl or {}).get("template_features") or {}
    ma_same = None
    t_under, p_under = tfeat.get("all_under"), feat.get("all_under")
    if t_under is not None and p_under is not None:
        ma_same = "同侧" if t_under == p_under else "不同侧"
    _card_row(
        [
            {"label": "分数", "value": f"{m_pick.score:.3f}", "sub": "越小越接近模板"},
            {"label": "K DTW", "value": f"{m_pick.d_kline:.2f}", "sub": "召回距离"},
            {"label": "前峰量比", "value": _fnum("vol_climax"), "sub": "末日量 / 此前放量峰"},
            {"label": "末峰", "value": _fnum("end_n_peaks", 0), "sub": "末日筹码峰数"},
            {
                "label": "Δ",
                "value": "—" if m_pick.delta is None else (f"+{m_pick.delta}" if m_pick.delta > 0 else str(m_pick.delta)),
                "sub": "召回名次变化",
                "accent": "#4ade80" if (m_pick.delta or 0) > 0 else ("#f87171" if (m_pick.delta or 0) < 0 else "#e6b450"),
            },
        ],
        cols=5,
    )
    _card_row(
        [
            {
                "label": "3 日",
                "value": _fnum("ret3", 3),
                "sub": f"模板 {_tnum(tfeat, 'ret3')}",
                "accent": _trend_accent(feat.get("ret3"), tfeat.get("ret3")),
            },
            {
                "label": "5 日",
                "value": _fnum("ret5", 3),
                "sub": f"模板 {_tnum(tfeat, 'ret5')}",
                "accent": _trend_accent(feat.get("ret5"), tfeat.get("ret5")),
            },
            {
                "label": "对 MA7",
                "value": _fnum("ma7", 3),
                "sub": f"模板 {_tnum(tfeat, 'ma7')}",
                "accent": _trend_accent(feat.get("ma7"), tfeat.get("ma7")),
            },
            {
                "label": "对 MA55",
                "value": _fnum("ma55", 3),
                "sub": f"模板 {_tnum(tfeat, 'ma55')}",
                "accent": _trend_accent(feat.get("ma55"), tfeat.get("ma55")),
            },
            {
                "label": "对 MA120",
                "value": _fnum("ma120", 3),
                "sub": f"模板 {_tnum(tfeat, 'ma120')}" + (f" · {ma_same}" if ma_same else ""),
                "accent": _trend_accent(feat.get("ma120"), tfeat.get("ma120")),
            },
        ],
        cols=5,
    )
    st.caption(
        "绿=和模板同向，红=反了。均线差值 = 收盘 / 均线 − 1；模板的均线只取标记窗口内那几根。"
    )
    _render_kline_panel(
        _ohlc_from_bars(view_bars.get(view_ref, {}), slice_n),
        f"模板 · {_label(view_ref)} · {pl.get('start') or '?'}→{pl.get('end') or '?'}",
        bars=view_bars.get(view_ref, {}), slice_n=slice_n,
    )
    _render_kline_panel(
        _ohlc_from_bars(view_bars.get(pick, {}), slice_n),
        f"对照 · {_label(pick)} · 最近 {slice_n} 根（到 {pl.get('cand_end') or '—'}）",
        bars=view_bars.get(pick, {}), slice_n=slice_n,
    )
    st.caption("横轴是窗口里第几个交易日，两边的日期不对齐。")
    _overlay_pair(
        view_bars, view_ref, pick, names, "close", slice_n,
        "收盘形状", "0–1", True,
    )
    if (view_bars.get(view_ref) or {}).get("turn") and (view_bars.get(pick) or {}).get("turn"):
        _overlay_pair(
            view_bars, view_ref, pick, names, "turn", slice_n,
            "换手", "换手 %", False,
        )
    else:
        _overlay_pair(
            view_bars, view_ref, pick, names, "volume", slice_n,
            "成交量", "0–1", True,
        )
    _sec("末日筹码")
    h_ref = _chip_snapshot(view_bars.get(view_ref, {}), slice_n)
    h_pick = _chip_snapshot(view_bars.get(pick, {}), slice_n)
    chip_l, chip_r = st.columns(2)
    with chip_l:
        if h_ref is not None:
            _render_last_chip(h_ref, f"模板 · {_label(view_ref)}")
        else:
            st.caption(f"模板 {_label(view_ref)} 无换手，没有末日筹码。")
    with chip_r:
        if h_pick is not None:
            _render_last_chip(h_pick, f"对照 · {_label(pick)}")
        else:
            st.caption(f"对照 {_label(pick)} 无换手，没有末日筹码。")
    st.caption("红柱是收盘价及以下的筹码（获利），金色线是收盘价。")

def _arena_pct(v) -> str:
    return "—" if v is None else f"{v * 100:+.2f}%"

_ARENA_PLAYER_COLORS = [
    "#7dd3fc",  # 天蓝
    "#86efac",  # 浅绿
    "#f9a8d4",  # 粉
    "#c4b5fd",  # 紫
    "#fdba74",  # 橙
    "#67e8f9",  # 青
    "#fca5a5",  # 浅红
    "#a5b4fc",  # 蓝紫
]

def _arena_rank_color(rank: int, n: int) -> str:
    """Player line color: distinct hues for the top ranks, looping after 8."""
    return _ARENA_PLAYER_COLORS[rank % len(_ARENA_PLAYER_COLORS)]

def _arena_rank_opacity(rank: int, n: int) -> float:
    t = 0.0 if n <= 1 else rank / (n - 1)
    return round(0.95 + (0.28 - 0.95) * t, 3)

_ARENA_COLORS = [
    "#e6b450", "#7dd3fc", "#86efac", "#f9a8d4", "#c4b5fd",
    "#fdba74", "#67e8f9", "#fca5a5", "#fde68a", "#cbd5e1",
]

def _arena_ret(equity) -> float | None:
    if equity is None:
        return None
    return float(equity) / 100000.0 - 1.0

def _arena_when(raw: str) -> str:
    if not raw:
        return "—"
    try:
        dt = pd.to_datetime(raw)
        if getattr(dt, "tzinfo", None) is not None:
            dt = dt.tz_convert("Asia/Shanghai")
        return dt.strftime("%m-%d %H:%M")
    except Exception:
        return str(raw)[:16]

def _arena_blurb(text: str, n: int = 72) -> str:
    flat = " ".join((text or "").split())
    return flat[:n] + ("…" if len(flat) > n else "")

def _arena_esc(text: str) -> str:
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )

def _arena_verdict(row: dict) -> str:
    if row.get("order_status") == "filled":
        return "买入"
    if row.get("skip_reason") == "limit_up":
        return "买不进"
    if row.get("skip_reason"):
        return str(row["skip_reason"])
    stance = row.get("claim_stance") or row.get("post_stance") or ""
    if stance == "recap":
        return "复盘"
    if stance == "list":
        return "名单"
    if row.get("reject_reason"):
        return str(row["reject_reason"])
    if stance == "forward":
        return "向前"
    return stance or "归档"

def _arena_top_curves(conn, played: list[dict]) -> pd.DataFrame:
    from whaletrail.arena.report import equity_series
    top = played[:10]
    series = {row["handle"]: {p["date"]: p["equity"] for p in equity_series(conn, row["handle"])} for row in top}
    dates = sorted({d for points in series.values() for d in points})
    if not dates:
        return pd.DataFrame()
    frame = []
    labels = {row["handle"]: row["name"] for row in top}
    for row in top:
        last = 100000.0
        points = series[row["handle"]]
        label = f"{labels[row['handle']]}  {_arena_pct(_arena_ret(row['equity']))}"
        for day in dates:
            if day in points:
                last = float(points[day])
            frame.append({"日期": day, "收益": (last / 100000.0 - 1.0) * 100.0, "选手": label, "净值": last})
    return pd.DataFrame(frame)

_ARENA_EXIT_LABELS = {
    "stop_touch": "止损",
    "stop_gap": "跳空",
    "time": "到期",
    "exit_call": "跟卖",
}

def _arena_trade_state(row: dict) -> str:
    status = row.get("status")
    if status == "filled":
        if not row.get("exit_date"):
            return "持仓中"
        reason = _ARENA_EXIT_LABELS.get(row.get("exit_reason"))
        return f"已平·{reason}" if reason else "已平"
    if status == "locked":
        return "待成交"
    if status == "skipped":
        return "涨停未成" if row.get("skip_reason") == "limit_up" else "未成交"
    return status or "—"

_ARENA_TABLE_HEIGHT = 420

def _arena_pick(handle: str, row: dict | None, acct: dict, trade_rows: list[dict]) -> None:
    """Right-hand detail panel for the selected contestant."""
    position_rows = acct["positions"]
    equity = acct["equity"] if acct.get("equity") is not None else 100000.0
    ret = equity / 100000.0 - 1.0
    base = acct["cash"] + acct["market_value"]
    pos_ratio = (acct["market_value"] / base) if base else 0.0
    name = "Arena" if handle == "grok" else ((row or {}).get("name") or handle)
    seat = (row or {}).get("seat") or ""
    seat_html = f"<span class='seat'>{_arena_esc(seat)}</span>" if seat else ""
    home = "" if handle == "grok" else (
        f" · <a href='https://x.com/{_arena_esc(handle)}' target='_blank'>主页</a>"
    )
    with st.container(key="arena_pick_head"):
        title_col, view_col = st.columns([1.45, 1], gap="small")
        with title_col:
            st.markdown(
                f"<div class='arena-pick-titlebar'>"
                f"<span class='arena-pick-title'>{_arena_esc(name)}{seat_html}</span>"
                f"<span class='arena-handle'>@{_arena_esc(handle)}{home}</span>"
                f"</div>",
                unsafe_allow_html=True,
            )
        with view_col:
            view = st.segmented_control(
                "视图",
                ["hold", "trades"],
                default="hold",
                format_func=lambda v: (
                    f"持仓 {len(position_rows)}" if v == "hold" else f"交易记录 {len(trade_rows)}"
                ),
                label_visibility="collapsed",
                key="arena_panel_view",
            )
        if view is None:
            view = "hold"
        st.markdown(
            f"<div class='arena-pick-stats'>"
            f"净值 <span class='v'>¥{equity:,.0f}</span>"
            f"<span class='sep'>·</span>收益 "
            f"<span class='v {'gold' if ret > 0 else ('bad' if ret < 0 else '')}'>{_arena_pct(ret)}</span>"
            f"<span class='sep'>·</span>仓位 <span class='v'>{pos_ratio * 100:.0f}%</span>"
            f"<span class='sep'>·</span>现金 <span class='v'>¥{acct['cash']:,.0f}</span>"
            f"</div>",
            unsafe_allow_html=True,
        )

    if view == "hold":
        if position_rows:
            frame = pd.DataFrame([
                {
                    "股票": p["name"],
                    "代码": p["code"].split(".")[-1],
                    "数量": p["qty"],
                    "成本": p["entry_fill"],
                    "现价": p["mark"],
                    "市值": p["market_value"],
                    "浮动": p["pnl"],
                    "收益率": (p["ret"] or 0) * 100 if p["ret"] is not None else None,
                    "仓位": (p["weight"] or 0) * 100 if p["weight"] is not None else None,
                    "持有(天)": p["days"],
                    "距止损": (p["gap_stop"] or 0) * 100 if p["gap_stop"] is not None else None,
                }
                for p in position_rows
            ])
            styled = _style_base(frame.style.hide(axis="index")).format({
                "数量": "{:,.0f}", "成本": "{:,.2f}", "现价": "{:,.2f}", "市值": "{:,.0f}",
                "浮动": "{:+,.0f}", "收益率": "{:+.2f}%", "仓位": "{:.1f}%",
                "持有(天)": "{:.0f}", "距止损": "{:+.2f}%",
            }, na_rep="—")
            styled = styled.map(_num_style, subset=["浮动", "收益率"])
            _show(styled, height=_ARENA_TABLE_HEIGHT)
            st.caption("现价取最近日线收盘；仓位按现金 + 持仓市值。")
        else:
            st.markdown(
                f"<div class='arena-empty' style='height:{_ARENA_TABLE_HEIGHT}px'>当前空仓</div>",
                unsafe_allow_html=True,
            )
            st.caption("空仓。" if trade_rows else "还没有成交记录。")
    else:
        if trade_rows:
            frame = pd.DataFrame([
                {
                    "买入日": (t["entry_date"] or "")[5:] or "—",
                    "股票": t["name"],
                    "代码": t["code"].split(".")[-1],
                    "状态": _arena_trade_state(t),
                    "数量": t["qty"],
                    "买入价": t["entry_fill"],
                    "卖出日": (t["exit_date"] or "")[5:] or "—",
                    "卖出价": t["exit_fill"],
                    "收益": t["ret_acct"] * 100 if t["ret_acct"] is not None else None,
                    "盈亏": t["pnl"],
                }
                for t in trade_rows
            ])
            styled = _style_base(frame.style.hide(axis="index")).format({
                "数量": "{:,.0f}", "买入价": "{:,.2f}", "卖出价": "{:,.2f}",
                "收益": "{:+.2f}%", "盈亏": "{:+,.0f}",
            }, na_rep="—")
            styled = styled.map(_num_style, subset=["收益", "盈亏"])
            _show(styled, height=_ARENA_TABLE_HEIGHT)
            st.caption("收益和盈亏只算已平仓；显示最近 30 笔。")
        else:
            st.markdown(
                f"<div class='arena-empty' style='height:{_ARENA_TABLE_HEIGHT}px'>还没有成交记录</div>",
                unsafe_allow_html=True,
            )
            st.caption("空仓。" if not position_rows else "还没有成交记录。")

MINUTE_INDEX_CODE = "sh.000001"
MINUTE_INDEX_NAME = "上证指数"
MINUTE_INDEX_CODES = {MINUTE_INDEX_CODE}
MINUTE_WATCH: list[str] = [
    "sh.601398", "sh.601288", "sh.601988", "sh.601939",
    "sh.600036", "sz.002142", "sh.600926", "sh.600127", "sh.601899",
]


def _norm_code(raw: str) -> Optional[str]:
    """Normalize a user-typed A-share code to ``sh./sz./bj.`` form."""
    s = (raw or "").strip().lower()
    if s.startswith(("sh.", "sz.", "bj.")) and len(s) == 9:
        return s
    try:
        if ":" in s or s.endswith((".ss", ".sz", ".bj")):
            return to_baostock_code(s)
    except ValueError:
        return None
    if s.isdigit() and len(s) == 6:
        if s[0] == "6":
            return f"sh.{s}"
        if s[0] in ("0", "3"):
            return f"sz.{s}"
        if s[0] in ("4", "8", "9"):
            return f"bj.{s}"
    return None


def _code_names(codes: list[str]) -> dict[str, str]:
    try:
        repo = Repository(DB_PATH)
        q = ",".join("?" for _ in codes)
        rows = repo.conn.execute(
            f"SELECT code, name FROM ashare_universe WHERE code IN ({q})", codes
        ).fetchall()
        repo.close()
        return {r["code"]: r["name"] or "" for r in rows}
    except Exception:
        return {}


def _load_minute_bars(code: str) -> pd.DataFrame:
    try:
        repo = Repository(DB_PATH)
        df = pd.read_sql_query(
            "SELECT trade_date, ts, open, high, low, close, volume, amount "
            "FROM minute_kline WHERE code = ? ORDER BY ts",
            repo.conn, params=[code],
        )
        repo.close()
        return df
    except Exception:
        return pd.DataFrame()


def load_minute_market() -> dict[str, Any]:
    """Whole-market 10-minute snapshot from ``minute_kline`` (last 2 sessions)."""
    try:
        repo = Repository(DB_PATH)
        dates = pd.read_sql_query(
            "SELECT DISTINCT trade_date FROM minute_kline ORDER BY trade_date DESC LIMIT 2",
            repo.conn,
        )["trade_date"].tolist()
        if len(dates) < 2:
            repo.close()
            return {"available": False, "error": "分钟线不足两个交易日"}
        today, prev = dates[0], dates[1]
        df = pd.read_sql_query(
            "SELECT code, trade_date, ts, close, amount FROM minute_kline "
            "WHERE trade_date IN (?, ?)",
            repo.conn, params=[today, prev],
        )
        latest_ts = str(df["ts"].max())
        repo.close()

        cur = (
            df[df["trade_date"] == today]
            .sort_values("ts")
            .groupby("code", sort=False)
            .tail(1)
        )
        last = (
            df[df["trade_date"] == prev]
            .sort_values("ts")
            .groupby("code", sort=False)
            .tail(1)[["code", "close"]]
            .rename(columns={"close": "prev_close"})
        )
        merged = cur.merge(last, on="code", how="left")
        amt_today = (
            df[df["trade_date"] == today]
            .groupby("code", sort=False)["amount"]
            .sum()
            .rename("amount_today")
        )
        merged = merged.merge(amt_today, on="code", how="left")
        merged["pct"] = (merged["close"] / merged["prev_close"] - 1.0) * 100.0
        breadth = merged[~merged["code"].isin(MINUTE_INDEX_CODES)]
        up = int((breadth["pct"] > 0).sum())
        down = int((breadth["pct"] < 0).sum())
        flat = int((breadth["pct"] == 0).sum())
        amount = float(
            df[(df["trade_date"] == today) & (~df["code"].isin(MINUTE_INDEX_CODES))]["amount"].sum()
        )
        return {
            "available": True,
            "day": today,
            "latest_ts": latest_ts,
            "up": up,
            "down": down,
            "flat": flat,
            "amount": amount,
            "snap": merged,
        }
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def _minute_plot_bars(bars: pd.DataFrame) -> pd.DataFrame:
    """Keep only A-share trading-session bars and, while today's session is
    still in progress, pin the last x label to today's 15:00 close so the
    intraday line fills towards the close instead of stopping at the newest
    bar."""
    if bars.empty:
        return bars
    df = bars.copy()
    ts = pd.to_datetime(df["ts"], errors="coerce")
    df = df[ts.notna()].copy()
    ts = pd.to_datetime(df["ts"])
    t = ts.dt.time
    in_session = (
        ((t >= dtime(9, 30)) & (t <= dtime(11, 30)))
        | ((t >= dtime(13, 0)) & (t <= dtime(15, 0)))
    )
    df = df[in_session].sort_values("ts").copy()
    if df.empty:
        return df

    latest_day = df["trade_date"].max()
    today_cn = datetime.now(CN_TZ).date().isoformat()
    last_ts = pd.to_datetime(df["ts"]).max()
    if latest_day == today_cn and last_ts.time() < dtime(15, 0):
        df = pd.concat(
            [
                df,
                pd.DataFrame(
                    [
                        {
                            "ts": f"{latest_day} 15:00:00",
                            "trade_date": latest_day,
                            "open": float("nan"),
                            "high": float("nan"),
                            "low": float("nan"),
                            "close": float("nan"),
                            "volume": 0.0,
                            "amount": 0.0,
                        }
                    ]
                ),
            ],
            ignore_index=True,
        )
    return df


def _minute_chart(bars: pd.DataFrame) -> alt.Chart:
    df = _minute_plot_bars(bars)
    if df.empty:
        df = bars.copy()
    df = df.sort_values("ts").copy()
    ts = pd.to_datetime(df["ts"], errors="coerce")
    df["时间"] = ts.dt.strftime("%m-%d %H:%M")
    df["完整时间"] = ts.dt.strftime("%Y-%m-%d %H:%M")
    ticks = df["时间"].iloc[:: max(1, len(df) // 10)].tolist()
    if df["时间"].iloc[-1] not in ticks:
        ticks.append(df["时间"].iloc[-1])

    line = (
        alt.Chart(df)
        .mark_line(strokeWidth=1.2, color="#e6b450")
        .encode(
            x=alt.X("时间:N", title=None, axis=alt.Axis(values=ticks, labelAngle=-45)),
            y=alt.Y("close:Q", title=None, scale=alt.Scale(zero=False)),
            tooltip=[
                alt.Tooltip("完整时间:N", title="时间"),
                alt.Tooltip("close:Q", title="价格", format=".2f"),
            ],
        )
        .properties(height=220)
    )
    vbars = (
        alt.Chart(df)
        .mark_bar(size=3, color="#1e3a5f")
        .encode(
            x=alt.X("时间:N", title=None, axis=alt.Axis(values=ticks, labelAngle=-45)),
            y=alt.Y("volume:Q", title="量", axis=alt.Axis(format="~s")),
            tooltip=[
                alt.Tooltip("完整时间:N", title="时间"),
                alt.Tooltip("volume:Q", title="量", format=",.0f"),
            ],
        )
        .properties(height=70)
    )
    return alt.vconcat(line, vbars).resolve_scale(x="shared")


def page_minute() -> None:
    _page_header("盘中 · 10 分钟", "全市场 10 分钟 K · 保留 5 个交易日 · 只读观察")
    _note("盘中每分钟用新浪批量快照聚合 10 分钟 bar，收盘后自动用新浪 kline 校准成真实 OHLCV。数字约每 10 分钟更新一次，仅观察，不作为进场依据。")

    market = load_minute_market()
    if not market.get("available"):
        st.info(f"分钟线暂不可用：{market.get('error') or '无数据'}（先跑 fetch-minute.py 采集）")
        return

    st.caption(f"交易日 {market['day']} · 最新 bar {market['latest_ts']}")
    _card_row([
        {"label": "上涨", "value": f"{market['up']:,}", "accent": "#4ade80"},
        {"label": "下跌", "value": f"{market['down']:,}", "accent": "#f87171"},
        {"label": "平盘", "value": f"{market['flat']:,}", "accent": "#8b98a9"},
        {"label": "今日成交额", "value": f"{market['amount'] / 1e8:,.0f} 亿", "accent": "#e6b450"},
    ])

    names = _code_names(MINUTE_WATCH)
    opts = [f"{MINUTE_INDEX_NAME} {MINUTE_INDEX_CODE}"] + [f"{names.get(c, c)} {c}" for c in MINUTE_WATCH]
    if "minute_pick" not in st.session_state or st.session_state["minute_pick"] not in opts:
        st.session_state["minute_pick"] = opts[0]
    c1, c2 = st.columns([2, 1])
    with c1:
        pick = st.selectbox("盯盘名单", opts, key="minute_pick")
        idx = opts.index(pick)
        pick_code = MINUTE_INDEX_CODE if idx == 0 else MINUTE_WATCH[idx - 1]
    with c2:
        typed = st.text_input("或输入代码", placeholder="sh.600519 / 600519", key="minute_typed")
    code = _norm_code(typed) if typed.strip() else pick_code
    if not code:
        st.warning("代码认不出来，请输入 sh.600519 或 600519 这种格式。")
        return

    snap = market["snap"]
    row = snap[snap["code"] == code]
    bars = _load_minute_bars(code)
    if bars.empty:
        st.info(f"{code} 没有分钟线（停牌或未入库）。")
        return

    today = bars[bars["trade_date"] == market["day"]]
    prev_close = None
    if not row.empty and pd.notna(row["prev_close"].iloc[0]):
        prev_close = float(row["prev_close"].iloc[0])
    last_close = float(bars["close"].iloc[-1])
    pct = ((last_close / prev_close - 1.0) * 100.0) if prev_close else None
    _card_row([
        {"label": "最新价", "value": f"{last_close:,.2f}", "delta": (f"{pct:+.2f}%" if pct is not None else ""), "delta_color": _num_color(pct) if pct is not None else "", "accent": "#e6b450"},
        {"label": "今开", "value": f"{today['open'].iloc[0]:,.2f}" if not today.empty else "—"},
        {"label": "最高", "value": f"{today['high'].max():,.2f}" if not today.empty else "—", "accent": "#4ade80"},
        {"label": "最低", "value": f"{today['low'].min():,.2f}" if not today.empty else "—", "accent": "#f87171"},
        {"label": "今日成交额", "value": f"{today['amount'].sum() / 1e8:,.2f} 亿" if not today.empty else "—"},
    ])

    display_name = MINUTE_INDEX_NAME if code == MINUTE_INDEX_CODE else names.get(code, code)
    _sec(f"{display_name} · 5 天 10 分钟走势")
    st.altair_chart(_alt_dark(_minute_chart(bars.tail(120))), width="stretch")

    watch = snap[snap["code"].isin(MINUTE_WATCH)].copy()
    watch["name"] = watch["code"].map(names)
    view = pd.DataFrame({
        "代码": watch["code"],
        "名称": watch["name"],
        "最新价": watch["close"].round(2),
        "涨跌%": watch["pct"].round(2),
        "成交额亿": (watch["amount_today"] / 1e8).round(2),
    }).sort_values("涨跌%", ascending=False)
    styled = _style_base(view.style.hide(axis="index")).format({
        "最新价": "{:,.2f}", "涨跌%": "{:+.2f}", "成交额亿": "{:,.2f}",
    }, na_rep="—")
    styled = styled.map(_num_style, subset=["涨跌%"])
    _show(styled, width="stretch")


def page_arena() -> None:
    try:
        from whaletrail.arena.ledger import connect
        from whaletrail.arena.report import (
            account,
            contest_span,
            equity_series,
            hot_board,
            leaderboard,
            stock_board,
            tape,
            trades,
        )
        conn = connect(DB_PATH)
        board = leaderboard(conn)
        span = contest_span(conn)
        stocks = stock_board(conn)
        hot = hot_board(conn, recent_days=5)
    except Exception as exc:
        st.info(f"擂台账打不开：{exc}")
        return
    if not board:
        conn.close()
        st.info("名册还没入账。")
        return
    if st.session_state.pop("_arena_reset", False):
        for key in ("arena_focus", "arena_code", "arena_person"):
            st.session_state.pop(key, None)
        st.session_state["arena_pick_gen"] = int(st.session_state.get("arena_pick_gen", 0)) + 1

    names = {r["handle"]: r["name"] for r in board}
    by_handle = {r["handle"]: r for r in board}
    grok = by_handle.get("grok")
    played = [r for r in board if r.get("status") != "eliminated" and r["n"] > 0 and r["equity"] is not None and r["handle"] != "grok"]
    played.sort(key=lambda r: r["equity"], reverse=True)
    field = ([grok] if grok else []) + played
    focus = st.session_state.get("arena_focus")
    focus_code = st.session_state.get("arena_code")
    if focus not in names:
        focus = None
    panel_handle = st.session_state.get("arena_person")
    if panel_handle not in names:
        panel_handle = "grok" if "grok" in names else (board[0]["handle"] if board else None)
    # Bumping the generation clears the row selection of every arena table, so a
    # click in one table does not keep re-applying on the next rerun.
    pick_gen = int(st.session_state.get("arena_pick_gen", 0))

    grok_ret = _arena_pct(_arena_ret(grok["equity"])) if grok and grok.get("equity") is not None else "—"
    grok_ret_raw = _arena_ret(grok["equity"]) if grok and grok.get("equity") is not None else None
    in_race = sum(1 for r in board if r.get("status") not in ("eliminated", "removed"))
    grok_class = "bad" if (grok_ret_raw is not None and grok_ret_raw < 0) else ("gold" if (grok_ret_raw is not None and grok_ret_raw > 0) else "")
    st.markdown(
        f"<style>"
        f".arena-head{{display:flex;justify-content:space-between;align-items:flex-end;gap:16px 32px;flex-wrap:wrap;margin:4px 0 14px;}}"
        f".arena-head-left{{min-width:0;}}"
        f".arena-head-title{{font-size:32px;font-weight:800;letter-spacing:-.03em;line-height:1.05;margin:0 0 6px;}}"
        f".arena-head-sub{{color:#8b98a9;font-size:12px;line-height:1.6;}}"
        f".arena-head-stats{{display:flex;flex-wrap:wrap;gap:8px 26px;align-items:baseline;}}"
        f".arena-stat{{display:flex;flex-direction:column;gap:2px;white-space:nowrap;}}"
        f".arena-stat .k{{color:#5b6b7d;font-size:11px;letter-spacing:.08em;}}"
        f".arena-stat .v{{color:#e6edf3;font-size:15px;font-weight:700;}}"
        f".arena-stat .v.gold{{color:#e6b450;}}"
        f".arena-stat .v.bad{{color:#f87171;}}"
        f".arena-col-title,.arena-pick-title{{font-size:18px;font-weight:800;letter-spacing:-.02em;line-height:32px;margin:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}}"
        f".arena-pick-titlebar{{display:flex;align-items:center;gap:10px;height:32px;min-width:0;}}"
        f".arena-pick-title .seat{{margin-left:8px;font-size:11px;font-weight:600;line-height:16px;color:#8b98a9;"
        f"border:1px solid #1e2a3a;border-radius:999px;padding:1px 7px;vertical-align:middle;}}"
        f".arena-handle{{color:#8b98a9;font-size:11px;line-height:20px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}}"
        f".arena-handle a{{color:#7dd3fc;text-decoration:none;}}"
        f".arena-col-sub,.arena-pick-stats{{color:#8b98a9;font-size:12px;line-height:20px;margin:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}}"
        f".arena-pick-stats .v{{color:#e6edf3;font-weight:700;font-family:var(--wt-mono);}}"
        f".arena-pick-stats .v.gold{{color:#e6b450;}}"
        f".arena-pick-stats .v.bad{{color:#f87171;}}"
        f".arena-pick-stats .sep{{color:#3a4a5d;margin:0 7px;}}"
        f".arena-empty{{display:flex;align-items:center;justify-content:center;border:1px dashed #1e2a3a;border-radius:10px;color:#5b6b7d;font-size:13px;}}"
        f".st-key-arena_pick_head{{gap:0 !important;}}"
        f".st-key-arena_pick_head [data-testid='stHorizontalBlock']{{margin-bottom:0 !important;}}"
        f"@media (min-width:901px){{.st-key-arena_list_head,.st-key-arena_pick_head{{height:64px !important;min-height:64px;overflow:hidden;}}}}"
        f"@media (max-width:900px){{"
        f".arena-head{{flex-direction:column;align-items:flex-start;gap:12px;}}"
        f".arena-head-stats{{width:100%;justify-content:space-between;gap:10px 18px;}}"
        f"}}"
        f"</style>"
        f"<div class='arena-head'>"
        f"<div class='arena-head-left'>"
        f"<div class='arena-head-title'>KOL炒股大赛</div>"
        f"<div class='arena-head-sub'>纸面 10 万 · 模拟盘，非实盘跟单<br/>"
        f"账户收益来自模拟净值；胜率按「下一交易日收盘卖出」的预测口径。</div>"
        f"</div>"
        f"<div class='arena-head-stats'>"
        f"<div class='arena-stat'><span class='k'>在赛</span><span class='v'>{in_race} / 100</span></div>"
        f"<div class='arena-stat'><span class='k'>有成交</span><span class='v'>{len(played)}</span></div>"
        f"<div class='arena-stat'><span class='k'>结算到</span><span class='v'>{span.get('asof') or '—'}</span></div>"
        f"<div class='arena-stat'><span class='k'>Arena</span><span class='v {grok_class}'>{grok_ret}</span></div>"
        f"</div>"
        f"</div>",
        unsafe_allow_html=True,
    )

    race = played[:8]
    if grok and grok not in race:
        race = [grok] + race
    elif grok:
        race = [grok] + [r for r in race if r["handle"] != "grok"]
    dates = []
    series = {}
    for row in race:
        pts = {p["date"]: p["equity"] for p in equity_series(conn, row["handle"])}
        series[row["handle"]] = pts
        dates.extend(pts)
    dates = sorted(set(dates))
    ranked = [row["name"] for row in race if row["handle"] != "grok"]
    rank_of = {name: i for i, name in enumerate(ranked)}
    frame = []
    if dates:
        for row in race:
            tag = "Arena" if row["handle"] == "grok" else row["name"]
            last = 100000.0
            points = series[row["handle"]]
            layer = "Arena" if row["handle"] == "grok" else "其他人"
            if layer == "Arena":
                opacity, width = 1.0, 1.75
            else:
                opacity = _arena_rank_opacity(rank_of[tag], len(ranked))
                width = 1.15
            for day in dates:
                if day in points:
                    last = float(points[day])
                frame.append({
                    "日期": day,
                    "收益": (last / 100000.0 - 1) * 100,
                    "选手": tag,
                    "层": layer,
                    "净值": last,
                    "透": opacity,
                    "粗": width,
                })
        idx = conn.execute(
            "SELECT trade_date, open, close FROM index_kline WHERE code='sh.000300' AND trade_date>=? AND trade_date<=? ORDER BY trade_date",
            (dates[0], dates[-1]),
        ).fetchall()
        if idx and idx[0]["open"]:
            base = float(idx[0]["open"])
            for bar in idx:
                if bar["close"]:
                    frame.append({
                        "日期": bar["trade_date"],
                        "收益": (float(bar["close"]) / base - 1) * 100,
                        "选手": "沪深300",
                        "层": "沪深300",
                        "净值": float(bar["close"]),
                        "透": 0.85,
                        "粗": 1.15,
                    })
    conn_for_later = conn
    if frame:
        df = pd.DataFrame(frame)
        df["日期"] = pd.to_datetime(df["日期"])
        df["_draw"] = df["层"].map({"其他人": 0, "沪深300": 1, "Arena": 2}).fillna(0)
        df["_rank"] = df["选手"].map(lambda n: rank_of.get(n, -1))
        # Weaker names paint first, so the leader and Arena stay on top.
        df = df.sort_values(["_draw", "_rank", "日期"], ascending=[True, False, True])
        present = set(df["选手"])
        domain = [n for n in (["Arena", "沪深300"] + ranked) if n in present]
        colors = []
        for name in domain:
            if name == "Arena":
                colors.append("#e6b450")
            elif name == "沪深300":
                colors.append("#8b98a9")
            else:
                colors.append(_arena_rank_color(rank_of[name], len(ranked)))
        dashes = [[6, 4] if name == "沪深300" else [1, 0] for name in domain]
        span = [df["日期"].min(), df["日期"].max()]
        x = alt.X(
            "日期:T",
            title=None,
            scale=alt.Scale(domain=span),
            axis=alt.Axis(format="%m-%d", tickCount=int(df["日期"].nunique()), labelColor="#8b98a9", grid=False, tickColor="#1e2a3a"),
        )
        y = alt.Y("收益:Q", title=None, axis=alt.Axis(format="+.1f", labelColor="#8b98a9", gridColor="#182231"))
        tip = [
            "选手",
            alt.Tooltip("日期:T", title="日期", format="%m-%d"),
            alt.Tooltip("收益:Q", title="收益 %", format="+.2f"),
            alt.Tooltip("净值:Q", title="净值", format=",.0f"),
        ]
        # 图例：底部单行平铺、实心圆点，点击高亮单线，再点取消。
        legend_sel = alt.selection_point(
            name="ls", fields=["选手"], bind="legend", on="click", toggle=True, empty=True,
        )
        legend = alt.Legend(
            title=None,
            orient="bottom",
            direction="horizontal",
            columns=0,
            columnPadding=10,
            labelColor="#e6edf3",
            labelFontSize=11,
            labelLimit=110,
            symbolType="circle",
            symbolSize=80,
            symbolStrokeWidth=0,
            symbolOpacity=1,
        )
        color = alt.Color("选手:N", scale=alt.Scale(domain=domain, range=colors), legend=legend)
        dash = alt.StrokeDash("选手:N", scale=alt.Scale(domain=domain, range=dashes), legend=None)
        on = "length(data('ls_store'))"
        hit = "vlSelectionTest('ls_store', datum)"
        lines = (
            alt.Chart(df)
            .mark_line()
            .encode(
                x=x,
                y=y,
                color=color,
                strokeDash=dash,
                opacity=alt.Opacity(value={"expr": f"{on} ? ({hit} ? 1 : 0.14) : datum['透']"}),
                strokeWidth=alt.StrokeWidth(value={"expr": f"{on} && {hit} ? 2.4 : datum['粗']"}),
            )
            .add_params(legend_sel)
        )
        # 悬停看单点：透明点层做 nearest 命中，tooltip + 十字线。
        nearest = alt.selection_point(
            name="near", fields=["日期", "选手"], nearest=True,
            on="pointermove", clear="pointerout", empty=False,
        )
        points = (
            alt.Chart(df)
            .mark_point(size=80, filled=True)
            .encode(
                x=x,
                y=y,
                color=alt.Color("选手:N", scale=alt.Scale(domain=domain, range=colors), legend=None),
                opacity=alt.condition(nearest, alt.value(1), alt.value(0)),
                tooltip=tip,
            )
            .add_params(nearest)
        )
        rule = (
            alt.Chart(df)
            .mark_rule(color="#334155", size=1)
            .encode(x=alt.X("日期:T"), opacity=alt.value(0.7))
            .transform_filter(nearest)
        )
        zero = alt.Chart(pd.DataFrame({"收益": [0]})).mark_rule(color="#334155", strokeDash=[3, 3]).encode(y="收益:Q")
        st.altair_chart(_alt_dark((zero + lines + points + rule).properties(height=360)), width="stretch")
        st.caption(f"{span[0]:%m-%d} 到 {span[1]:%m-%d} · 点图例高亮单线，再点取消；鼠标沿线移动看每天净值。")
    else:
        st.caption("还没有足够的净值可以画走势。")

    people_col, pick_col = st.columns([1.05, 1], gap="large")
    with people_col:
        with st.container(key="arena_list_head"):
            st.markdown("<div class='arena-col-title'>参赛选手</div>", unsafe_allow_html=True)
            st.markdown(
                "<div class='arena-col-sub'>按账户净值排，Arena 固定第一行。点一行看右侧持仓与交易。</div>",
                unsafe_allow_html=True,
            )
        people_rows = []
        people_index = []
        if grok:
            people_index.append(grok)
            people_rows.append({
                "选手": "Arena",
                "账户收益": grok_ret,
                "预测胜率": _arena_pct(grok["win_rate"]),
                "笔数": grok["n"],
                "最大回撤": _arena_pct(grok["max_dd"]),
                "买不进": _arena_pct(grok["unfilled_rate"]),
                "席位": "—",
                "主页": "",
            })
        for row in played:
            people_index.append(row)
            people_rows.append({
                "选手": row["name"],
                "账户收益": _arena_pct(_arena_ret(row["equity"])),
                "预测胜率": _arena_pct(row["win_rate"]),
                "笔数": row["n"],
                "最大回撤": _arena_pct(row["max_dd"]),
                "买不进": _arena_pct(row["unfilled_rate"]),
                "席位": "主榜" if row["seat"] == "主榜" else "观察",
                "主页": f"https://x.com/{row['handle']}",
            })
        if people_rows:
            event = st.dataframe(
                pd.DataFrame(people_rows),
                column_config={"主页": st.column_config.LinkColumn("主页", display_text="打开")},
                hide_index=True,
                width="stretch",
                height=_ARENA_TABLE_HEIGHT,
                on_select="rerun",
                selection_mode="single-row",
                key=f"arena_people_{pick_gen}",
            )
            picked = list(getattr(getattr(event, "selection", None), "rows", []) or [])
            if picked:
                panel_handle = people_index[picked[0]]["handle"]
                focus = panel_handle
                st.session_state["arena_person"] = panel_handle
                st.session_state["arena_focus"] = panel_handle
                st.session_state.pop("arena_code", None)
                st.session_state["arena_pick_gen"] = pick_gen + 1
                focus_code = None
        st.caption(f"共 {len(played)} 位有成交，按账户净值排。")
        gone = [r for r in board if r.get("status") in ("eliminated", "removed")]
        if gone:
            with st.expander(f"已出局 / 移出（{len(gone)}）"):
                gone_rows = [
                    {
                        "选手": r["name"],
                        "状态": "出局" if r["status"] == "eliminated" else "移出",
                        "原因": r.get("eliminated_reason") or "—",
                        "笔数": r["n"],
                    }
                    for r in gone
                ]
                _show(_style_base(pd.DataFrame(gone_rows).style.hide(axis="index")), width="stretch")
    with pick_col:
        if panel_handle:
            acct = account(conn, panel_handle)
            trade_rows = trades(conn, panel_handle, limit=30)
            _arena_pick(panel_handle, by_handle.get(panel_handle), acct, trade_rows)
        else:
            st.caption("点左侧选手，这里显示持仓和交易记录。")

    st.markdown("**当下热推**")
    hot_view = hot[:12]
    if hot_view:
        hot_people = len({
            p.strip()
            for s in hot_view
            for p in (s.get("callers") or "").split(",")
            if p.strip()
        })
        st.caption(
            f"最近 5 个交易日 · {len(hot_view)} 只被推 · "
            f"{sum(int(s['n'] or 0) for s in hot_view)} 次喊单 · {hot_people} 位选手提到。"
            "点一行看该票的推票记录。"
        )
        max_n = max(int(s["n"] or 1) for s in hot_view)
        hot_frame = pd.DataFrame([
            {
                "股票": s["name"],
                "代码": s["code"],
                "行业": s.get("industry") or "—",
                "被推": s["n"],
                "人数": s["people"],
                "首推": (s.get("first") or "")[5:] or "—",
                "最近": _arena_when(s.get("last_post"))[:5],
                "次日均涨": (s["avg_pred"] * 100) if s.get("avg_pred") is not None else None,
                "最新价": s.get("close"),
                "当日": (s["pct"] * 100) if s.get("pct") is not None else None,
                "5日": (s["ret5"] * 100) if s.get("ret5") is not None else None,
                "在持": s.get("holders", 0),
                "谁": (s.get("callers") or "—")[:28],
            }
            for s in hot_view
        ])
        hevent = st.dataframe(
            hot_frame,
            hide_index=True,
            width="stretch",
            on_select="rerun",
            selection_mode="single-row",
            key=f"arena_hot_{pick_gen}",
            column_config={
                "被推": st.column_config.ProgressColumn(
                    "被推", min_value=0, max_value=max_n, format="%d",
                    help="最近 5 个交易日里被提到的次数",
                ),
                "人数": st.column_config.NumberColumn("人数", format="%d", help="提到它的选手数"),
                "次日均涨": st.column_config.NumberColumn(
                    "次日均涨", format="%+.2f%%", help="已结算喊单的次日收盘平均收益"
                ),
                "最新价": st.column_config.NumberColumn("最新价", format="%.2f"),
                "当日": st.column_config.NumberColumn("当日", format="%+.2f%%"),
                "5日": st.column_config.NumberColumn("5日", format="%+.2f%%"),
                "在持": st.column_config.NumberColumn(
                    "在持", format="%d", help="当前仍持有该票的参赛账号数"
                ),
            },
        )
        hpicked = list(getattr(getattr(hevent, "selection", None), "rows", []) or [])
        if hpicked:
            focus_code = hot_view[hpicked[0]]["code"]
            st.session_state["arena_code"] = focus_code
            st.session_state.pop("arena_focus", None)
            st.session_state["arena_pick_gen"] = pick_gen + 1
            focus = None
        st.caption("次日均涨只算已结算的次日收盘口径；首推 / 最近都指这个 5 日窗口；行情取最近一根日线收盘。")
    else:
        st.caption("最近还没有可识别的向前喊单。")

    with st.expander("历史推票表现（已平仓）"):
        st.caption("按胜率排，至少结算 2 笔的在前，1 笔的在后。这里只说明过去成绩，不是当前推荐。")
        hot_hist = [s for s in stocks if int(s["n"] or 0) >= 2]
        rest_hist = [s for s in stocks if int(s["n"] or 0) < 2]
        hot_hist.sort(key=lambda s: (-(s["wins"] or 0) / s["n"], -(s["avg_ret"] or -1)))
        show_stocks = (hot_hist + rest_hist)[:12]
        stock_rows = []
        for s in show_stocks:
            n = int(s["n"] or 0)
            wins = int(s["wins"] or 0)
            stock_rows.append({
                "股票": s["name"],
                "代码": s["code"],
                "被推": n,
                "胜率": _arena_pct(wins / n) if n else "—",
                "平均": _arena_pct(s["avg_ret"]),
                "谁": (s.get("callers") or "—")[:28],
            })
        if stock_rows:
            sevent = st.dataframe(
                pd.DataFrame(stock_rows),
                hide_index=True,
                width="stretch",
                on_select="rerun",
                selection_mode="single-row",
                key=f"arena_stocks_{pick_gen}",
            )
            spicked = list(getattr(getattr(sevent, "selection", None), "rows", []) or [])
            if spicked:
                focus_code = show_stocks[spicked[0]]["code"]
                st.session_state["arena_code"] = focus_code
                st.session_state.pop("arena_focus", None)
                st.session_state["arena_pick_gen"] = pick_gen + 1
                focus = None
        else:
            st.caption("还没有结算完的票。")

    bits = []
    if focus:
        bits.append(f"**{names.get(focus, focus)}**")
        if focus != "grok":
            bits.append(f"[主页](https://x.com/{focus})")
    if focus_code:
        label = next((s["name"] for s in hot if s["code"] == focus_code), None) or next(
            (s["name"] for s in stocks if s["code"] == focus_code), focus_code
        )
        bits.append(f"票 **{label}**")
    bar, clear = st.columns([8, 1])
    if bits:
        bar.markdown("正在看 " + " · ".join(bits))
    else:
        bar.caption("下面是推票记录，新的在上。点上面的人或票可以收窄。")
    if (focus or focus_code) and clear.button("全部", key="arena_clear"):
        st.session_state["_arena_reset"] = True
        st.rerun()

    st.markdown("**推票记录**")
    limit = st.session_state.get("arena_tape_limit", 30)
    feed = tape(conn_for_later, focus, focus_code, limit)
    conn_for_later.close()
    if not feed:
        st.caption("这条过滤下没有推票。")
        return
    body = []
    for r in feed:
        full = " ".join((r.get("text") or "").split())
        who_name = "Arena" if r["handle"] == "grok" else names.get(r["handle"], r["handle"])
        home = "" if r["handle"] == "grok" else f"<a href='https://x.com/{_arena_esc(r['handle'])}' target='_blank'>主页</a>"
        post = f"<a href='{_arena_esc(r.get('permalink') or '')}' target='_blank'>帖子</a>" if r.get("permalink") else "—"
        short = _arena_esc(_arena_blurb(full, 40)) or "—"
        body.append(
            "<tr>"
            f"<td>{_arena_esc(_arena_when(r.get('created_at')))}</td>"
            f"<td>{_arena_esc(who_name)}</td>"
            f"<td>{home}</td>"
            f"<td>{_arena_esc(r.get('name') or r.get('code') or '—')}</td>"
            f"<td>{_arena_esc(_arena_verdict(r))}</td>"
            f"<td>{_arena_esc(_arena_pct(r.get('ret_acct')))}</td>"
            f"<td>{_arena_esc(r.get('evidence') or '—')}</td>"
            f"<td class='orig'><details><summary>{short}</summary>"
            f"<div class='fulltext'>{_arena_esc(full) or '—'}</div></details></td>"
            f"<td>{post}</td>"
            "</tr>"
        )
    st.markdown(
        """
        <style>
        .arena-tape { width:100%; border-collapse:collapse; font-size:13px; }
        .arena-tape th { color:#8b98a9; font-weight:600; text-align:left; padding:8px 8px; border-bottom:1px solid #1e2a3a; }
        .arena-tape td { padding:8px 8px; border-bottom:1px solid #182231; vertical-align:top; color:#e6edf3; }
        .arena-tape a { color:#7dd3fc; text-decoration:none; }
        .arena-tape .orig { max-width:240px; }
        .arena-tape .orig summary { cursor:pointer; color:#7dd3fc; outline:none; }
        .arena-tape .orig details[open] summary { color:#e6b450; }
        .arena-tape .fulltext {
          margin-top:6px; white-space:pre-wrap; background:#0d1320; color:#e6edf3;
          border:1px solid #1e2a3a; border-radius:8px; padding:8px 10px; max-width:420px;
        }
        </style>
        <table class="arena-tape"><thead><tr>
        <th>时间</th><th>选手</th><th>主页</th><th>标的</th><th>判定</th><th>盈亏</th><th>摘句</th><th>原文</th><th>帖子</th>
        </tr></thead><tbody>
        """
        + "".join(body)
        + "</tbody></table>",
        unsafe_allow_html=True,
    )
    if len(feed) >= limit:
        if st.button("加载更多", key="arena_more"):
            st.session_state["arena_tape_limit"] = limit + 30
            st.rerun()


@_frag(run_every=60)
def _health_strip() -> None:
    with st.expander("健康 / 新鲜度", expanded=False):
        for r in _service_checks() + _launchd_rows():
            tone = "ok" if r["状态"] == "ok" else ("warn" if r["状态"] == "warn" else "err")
            label = "运行中" if tone == "ok" else ("异常" if tone == "warn" else "离线")
            st.markdown(f'<div class="svc"><span class="svc-name">{r["服务"]}</span><span>{_pill(str(r["端口"]), "mut")} {_pill(label, tone)}</span></div>', unsafe_allow_html=True)
        fresh = []
        qts = latest_quote_ts(); fresh.append({"数据": "tvscreener 快照", "时间": qts or "无", "距今": _staleness(qts) if qts else "—"})
        _show(_style_base(pd.DataFrame(fresh).style.hide(axis="index")).map(lambda v: f"color:{_staleness_color(str(v))};font-weight:600", subset=["距今"]), width="stretch")
        runs = _runs_count(); st.caption(f"SQLite runs: {runs}" if runs >= 0 else "SQLite 不可用")

@st.cache_data(ttl=60, show_spinner=False)
def _gold_snapshot() -> dict:
    from whaletrail.gold_dynamics import gold_snapshot
    return gold_snapshot(cache_dir=DATA_CACHE_DIR, db_path=DB_PATH)


@st.cache_data(ttl=300, show_spinner=False)
def _gold_events() -> list[dict]:
    try:
        import yaml
        raw = yaml.safe_load((DATA_ROOT / "config" / "gold_events.yaml").read_text(encoding="utf-8"))
        return raw.get("events") or [] if isinstance(raw, dict) else []
    except Exception:
        return []


@st.cache_data(ttl=300, show_spinner=False)
def _gold_news() -> list[dict]:
    try:
        import json
        data = json.loads((RESULTS_DIR / "gold_news.json").read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


@st.cache_data(ttl=60, show_spinner=False)
def _gold_bars(granularity: str, limit: int, lookback: int = 120) -> dict:
    import sqlite3
    table = "gold_10m_kline" if granularity == "10m" else "gold_5m_kline"
    try:
        conn = sqlite3.connect(DB_PATH)
        rows = conn.execute(
            f"SELECT ts, open, high, low, close, volume FROM {table} "
            "ORDER BY ts DESC LIMIT ?",
            (int(limit) + int(lookback),),
        ).fetchall()
        conn.close()
    except Exception:
        return {}
    rows = list(reversed(rows))
    return {
        "trade_date": [r[0] for r in rows],
        "open": [r[1] for r in rows],
        "high": [r[2] for r in rows],
        "low": [r[3] for r in rows],
        "close": [r[4] for r in rows],
        "volume": [r[5] for r in rows],
    }


@st.cache_data(ttl=30, show_spinner=False)
def _gold_leaderboard() -> tuple[pd.DataFrame, pd.DataFrame]:
    import sqlite3
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    eq = conn.execute(
        "SELECT e.trader, e.ts, e.equity, e.cash, e.qty FROM gold_paper_equity e "
        "JOIN (SELECT trader, MAX(ts) mx FROM gold_paper_equity GROUP BY trader) m "
        "ON e.trader = m.trader AND e.ts = m.mx"
    ).fetchall()
    fills = conn.execute(
        "SELECT trader, SUM(commission) commission, COUNT(*) n FROM gold_paper_fills GROUP BY trader"
    ).fetchall()
    series = conn.execute("SELECT trader, ts, equity FROM gold_paper_equity ORDER BY ts").fetchall()
    conn.close()
    series_df = pd.DataFrame([dict(r) for r in series])
    dd_map: dict[str, float] = {}
    if not series_df.empty:
        for trader, grp in series_df.groupby("trader"):
            eq_series = pd.to_numeric(grp["equity"], errors="coerce").dropna()
            if not eq_series.empty:
                peak = eq_series.cummax()
                dd_map[trader] = float((eq_series / peak - 1.0).min())
    fmap = {r["trader"]: {"commission": r["commission"] or 0.0, "trades": r["n"]} for r in fills}
    initial = 100000.0
    pending_map = {}
    try:
        import json as _json
        state = _json.loads((RESULTS_DIR / "gold_paper_state.json").read_text(encoding="utf-8"))
        pending_map = {k: v.get("pending") for k, v in state.items() if isinstance(v, dict)}
    except Exception:
        pass
    rows = []
    for r in eq:
        ret = (r["equity"] / initial - 1.0) if r["equity"] else 0.0
        f = fmap.get(r["trader"], {"commission": 0.0, "trades": 0})
        rows.append({
            "trader": r["trader"],
            "equity": r["equity"],
            "return": ret,
            "maxDD": dd_map.get(r["trader"], 0.0),
            "trades": f["trades"],
            "commission": f["commission"],
            "cost_ratio": (f["commission"] / initial) if initial else 0.0,
            "qty": r["qty"],
            "pending": pending_map.get(r["trader"]),
        })
    return pd.DataFrame(rows), series_df


@st.cache_data(ttl=300, show_spinner=False)
def _gold_daily_bars(start: str, end: str) -> dict:
    """PAXG daily OHLC, aggregated from the 5m feed (24/7 USD gold proxy)."""
    import sqlite3
    start_ext = (pd.Timestamp(start) - pd.Timedelta(days=250)).strftime("%Y-%m-%d")
    try:
        conn = sqlite3.connect(DB_PATH)
        rows = conn.execute(
            "SELECT trade_date, open, high, low, close, volume FROM gold_5m_kline "
            "WHERE trade_date BETWEEN ? AND ? ORDER BY ts",
            (start_ext, end),
        ).fetchall()
        conn.close()
    except Exception:
        return {}
    if not rows:
        return {}
    df = pd.DataFrame(rows, columns=["trade_date", "open", "high", "low", "close", "volume"])
    g = df.groupby("trade_date", as_index=False).agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
    )
    return {
        "trade_date": g["trade_date"].tolist(),
        "open": g["open"].tolist(),
        "high": g["high"].tolist(),
        "low": g["low"].tolist(),
        "close": g["close"].tolist(),
        "volume": g["volume"].tolist(),
    }


def _gnum(v) -> str:
    try:
        return "—" if v is None or pd.isna(v) else f"{float(v):,.2f}"
    except (TypeError, ValueError):
        return "—"


def _gdirection(v) -> str:
    if v is True:
        return "上"
    if v is False:
        return "下"
    return "—"


@st.cache_data(ttl=3600, show_spinner=False)
def _gold_backtest_table() -> pd.DataFrame:
    try:
        import yaml as _yaml
        from whaletrail.gold_traders import (
            PERIODS_PER_YEAR_5M,
            backtest,
            load_bars_5m,
        )
        cfg = _yaml.safe_load((DATA_ROOT / "config" / "gold_traders.yaml").read_text(encoding="utf-8"))
        traders = cfg.get("traders") if isinstance(cfg, dict) else []
        bars = load_bars_5m(DB_PATH)
    except Exception:
        return pd.DataFrame()
    rows = []
    for t in traders:
        if not t.get("enabled", True):
            continue
        r = backtest(t, bars, capital=100000.0, cost_per_side=0.005, periods_per_year=PERIODS_PER_YEAR_5M)
        if "error" in r:
            continue
        rows.append({
            "trader": t.get("name"),
            "return": r.get("total_return"),
            "maxDD": r.get("max_drawdown"),
            "sharpe": r.get("sharpe"),
            "trades": r.get("trades"),
            "commission": r.get("total_commission"),
        })
    return pd.DataFrame(rows)


_GOLD_TRADER_COLORS = [
    "#e6b450", "#38bdf8", "#4ade80", "#f87171", "#a78bfa",
    "#fbbf24", "#fb7185", "#34d399", "#60a5fa", "#f472b6",
]


def _gold_equity_chart(series: pd.DataFrame) -> None:
    """Arena-style interactive equity chart: legend click highlight + hover."""
    if series.empty:
        return
    df = series.copy()
    df["ts"] = pd.to_datetime(df["ts"])
    df["收益"] = (pd.to_numeric(df["equity"], errors="coerce") / 100000.0 - 1.0) * 100.0
    df = df.rename(columns={"trader": "trader"})
    domain = sorted(df["trader"].unique())
    colors = _GOLD_TRADER_COLORS[: len(domain)]
    x = alt.X(
        "ts:T", title=None,
        axis=alt.Axis(format="%m-%d %H:%M", labelColor="#8b98a9", grid=False, tickColor="#1e2a3a"),
    )
    y = alt.Y(
        "收益:Q", title=None, scale=alt.Scale(zero=False),
        axis=alt.Axis(format="+.1f", labelColor="#8b98a9", gridColor="#182231"),
    )
    tip = [
        "trader",
        alt.Tooltip("ts:T", title="时间", format="%m-%d %H:%M"),
        alt.Tooltip("收益:Q", title="收益 %", format="+.2f"),
        alt.Tooltip("equity:Q", title="净值", format=",.0f"),
    ]
    legend_sel = alt.selection_point(
        name="ls", fields=["trader"], bind="legend", on="click", toggle=True, empty=True,
    )
    legend = alt.Legend(
        title=None, orient="bottom", direction="horizontal", columns=0, columnPadding=10,
        labelColor="#e6edf3", labelFontSize=11, labelLimit=110,
        symbolType="circle", symbolSize=80, symbolStrokeWidth=0, symbolOpacity=1,
    )
    color = alt.Color("trader:N", scale=alt.Scale(domain=domain, range=colors), legend=legend)
    on = "length(data('ls_store'))"
    hit = "vlSelectionTest('ls_store', datum)"
    lines = (
        alt.Chart(df)
        .mark_line()
        .encode(
            x=x, y=y, color=color,
            opacity=alt.Opacity(value={"expr": f"{on} ? ({hit} ? 1 : 0.14) : 1"}),
            strokeWidth=alt.StrokeWidth(value={"expr": f"{on} && {hit} ? 2.4 : 1.2"}),
        )
        .add_params(legend_sel)
    )
    nearest = alt.selection_point(
        name="near", fields=["ts", "trader"], nearest=True,
        on="pointermove", clear="pointerout", empty=False,
    )
    points = (
        alt.Chart(df)
        .mark_point(size=70, filled=True)
        .encode(
            x=x, y=y,
            color=alt.Color("trader:N", scale=alt.Scale(domain=domain, range=colors), legend=None),
            opacity=alt.condition(nearest, alt.value(1), alt.value(0)),
            tooltip=tip,
        )
        .add_params(nearest)
    )
    rule = (
        alt.Chart(df)
        .mark_rule(color="#334155", size=1)
        .encode(x=alt.X("ts:T"), opacity=alt.value(0.7))
        .transform_filter(nearest)
    )
    zero = alt.Chart(pd.DataFrame({"收益": [0]})).mark_rule(color="#334155", strokeDash=[3, 3]).encode(y="收益:Q")
    st.altair_chart(_alt_dark((zero + lines + points + rule).properties(height=360)), width="stretch")
    st.caption("点图例高亮单线，再点取消；鼠标沿线移动看每个时间点的收益与净值。")


def page_gold() -> None:
    _page_header("黄金中枢", "行情 / 动态 / 筹码 / 资讯 · 只读 · PAXG 为 24/7 代币化黄金代理（非银行牌价/非境内黄金）")
    snap = _gold_snapshot()
    d = snap.get("daily", {})
    gld = d.get("GLD", {})
    paxg = snap.get("paxg", {})
    cot = snap.get("cot", {})
    etf = snap.get("etf", {})
    der = snap.get("derived", {})
    vix = d.get("^VIX", {})
    dxy = d.get("DX-Y.NYB", {})

    def color(v):
        return _num_color(v if v is not None else 0.0)

    now = datetime.now(timezone.utc)

    def age_note(label: str, ts: str | None):
        if not ts:
            return f"{label} 无", "err"
        try:
            if len(ts) == 10:
                dt = datetime.strptime(ts, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                days = (now - dt).days
                tone = "ok" if days <= 3 else ("warn" if days <= 7 else "err")
                return f"{label} {ts}（{days} 天前）", tone
            dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            mins = int((now - dt).total_seconds() / 60)
            tone = "ok" if mins <= 20 else ("warn" if mins <= 120 else "err")
            return f"{label} {ts}（{mins} 分钟前）", tone
        except Exception:
            return f"{label} {ts}", "mut"

    paxg_note, paxg_tone = age_note("PAXG 5m", snap.get("paxg", {}).get("ts"))
    gld_note, gld_tone = age_note("GLD", snap.get("daily", {}).get("GLD", {}).get("date"))
    cot_note, cot_tone = age_note("COT", snap.get("cot", {}).get("report_date"))
    etf_note, etf_tone = age_note("ETF", snap.get("etf", {}).get("trade_date"))
    _note(
        f"{_pill(paxg_note, paxg_tone)} {_pill(gld_note, gld_tone)} "
        f"{_pill(cot_note, cot_tone)} {_pill(etf_note, etf_tone)}"
    )

    _card_row([
        {"label": "PAXG 10m", "value": _gnum(paxg.get("close")), "delta": _fmt_pct(paxg.get("ret_24h")), "delta_color": color(paxg.get("ret_24h")), "sub": f"{paxg.get('ts') or '—'} UTC", "accent": "#e6b450"},
        {"label": "GLD 日线", "value": _gnum(gld.get("close")), "delta": _fmt_pct(gld.get("ret1")), "delta_color": color(gld.get("ret1")), "sub": f"{gld.get('date') or '—'} · 20d {_fmt_pct(gld.get('ret20'))}", "accent": "#38bdf8"},
        {"label": "VIX", "value": _gnum(vix.get("close")), "delta": _fmt_pct(vix.get("ret1")), "delta_color": color(vix.get("ret1")), "sub": "恐慌指数", "accent": "#f87171"},
        {"label": "美元指数", "value": _gnum(dxy.get("close")), "delta": _fmt_pct(dxy.get("ret20")), "delta_color": color(dxy.get("ret20")), "sub": "DX-Y.NYB · 20日", "accent": "#a78bfa"},
    ], cols=4)

    _sec("K 线")
    c1, c2, c3, _ = st.columns([1, 1, 1, 1])
    with c1:
        view = st.selectbox("视图", ["分时", "日线"], key="gold_kline_view")
    with c2:
        gran = st.selectbox("周期", ["10m", "5m"], key="gold_kline_gran", disabled=(view == "日线"), help="5m 更细，10m 更平滑")
    with c3:
        win = st.selectbox("时间窗", ["24h", "48h", "7d", "14d"], key="gold_kline_win", disabled=(view == "日线"))
    if view == "日线":
        dc1, dc2, _, _ = st.columns([1, 1, 1, 1])
        with dc1:
            dstart = st.date_input("开始", value=date.today() - timedelta(days=180), key="gold_kline_dstart")
        with dc2:
            dend = st.date_input("结束", value=date.today(), key="gold_kline_dend")
        bars = _gold_daily_bars(str(dstart), str(dend))
        all_dates = bars.get("trade_date") or []
        n = sum(1 for d in all_dates if d >= str(dstart))
        if bars and n >= 2:
            df = _ohlc_from_bars(bars, n)
            _render_kline_panel(
                df,
                f"PAXG 现货代理 · {dstart} → {dend}（USD，自动缩放 y 轴）",
                bars=bars,
                slice_n=n,
                zero_baseline=False,
                ma_periods=(5, 10, 20, 60, 120),
            )
            st.caption("日线由 PAXG 5m 聚合（24/7 代币化黄金，美元现货代理），MA 往前回补 250 天计算。")
        else:
            st.caption("该区间暂无 GLD 日线缓存。")
    else:
        hours = {"24h": 24, "48h": 48, "7d": 168, "14d": 336}[win]
        limit = hours * (6 if gran == "10m" else 12)
        bars = _gold_bars(gran, limit)
        if bars and len(bars.get("close") or []) >= 2:
            df = _ohlc_from_bars(bars, limit)
            _render_kline_panel(
                df,
                f"PAXG {gran} · 最近 {win}（UTC，自动缩放 y 轴）",
                bars=bars,
                slice_n=limit,
                zero_baseline=False,
                ma_periods=(5, 10, 20, 60, 120),
            )
            st.caption("MA5/10/20/60/120（完整回补，不因短窗缺线）；金叉/死叉看 MA5 × MA20。")
        else:
            st.caption("暂无 PAXG K 线。")

    _sec("行情")
    rows = []
    for sym, r in d.items():
        if not r.get("available"):
            rows.append({"标的": sym, "收盘": "—", "1日": "—", "5日": "—", "20日": "—", "MA20": "—", "MA50": "—", "MA200": "—", "20d波动": "—"})
            continue
        rows.append({
            "标的": sym,
            "收盘": _gnum(r.get("close")),
            "1日": r.get("ret1"),
            "5日": r.get("ret5"),
            "20日": r.get("ret20"),
            "MA20": _gdirection(r.get("above20")),
            "MA50": _gdirection(r.get("above50")),
            "MA200": _gdirection(r.get("above200")),
            "20d波动": r.get("vol20"),
        })
    view = pd.DataFrame(rows)
    styled = _style_base(view.style.hide(axis="index")).format({
        "1日": "{:+.2%}", "5日": "{:+.2%}", "20日": "{:+.2%}", "20d波动": "{:+.1f}%",
    }, na_rep="—")
    styled = styled.map(_num_style, subset=["1日", "5日", "20日"])
    _show(styled, width="stretch")

    _sec("动态")
    ma20, ma50, ma200 = der.get("gld_ma_align", (None, None, None))
    _card_row([
        {"label": "GLD/GDX", "value": _gnum(der.get("gld_gdx")), "sub": "黄金 / 金矿股", "accent": "#e6b450"},
        {"label": "GLD/SLV", "value": _gnum(der.get("gld_slv")), "sub": "金银比", "accent": "#38bdf8"},
        {"label": "TIP/TLT", "value": _gnum(der.get("tip_tlt")), "sub": "实际利率代理", "accent": "#4ade80"},
        {"label": "GLD 均线", "value": f"MA20 {_gdirection(ma20)} · MA50 {_gdirection(ma50)} · MA200 {_gdirection(ma200)}", "sub": "价格在均线上/下", "accent": "#fbbf24"},
    ], cols=4)

    _sec("筹码")
    _card_row([
        {"label": "COT 报告日", "value": cot.get("report_date") or "—", "sub": "CFTC 周频 · disaggregated", "accent": "#e6b450"},
        {"label": "管理基金净多", "value": _gnum(cot.get("managed_net")), "delta": f"z {_gnum(cot.get('managed_net_z'))}", "delta_color": color(cot.get("managed_net_z")), "sub": "过去 52 周 z-score", "accent": "#38bdf8"},
        {"label": "GLD 吨数", "value": _gnum(etf.get("tonnes")), "delta": f"30d {_gnum(etf.get('tonnes_change30'))}", "delta_color": color(etf.get("tonnes_change30")), "sub": f"{etf.get('trade_date') or '—'} · SPDR", "accent": "#4ade80"},
        {"label": "ETF 总值", "value": _gnum(etf.get("total_nav")), "sub": "总净值（美元）", "accent": "#fbbf24"},
    ], cols=4)
    st.caption("COT disaggregated 最早 2006-06-13，此前为空；GLD 持仓来自 SPDR 官方 archive。")

    _sec("Paper 账 · 10 traders")
    lb, series = _gold_leaderboard()
    if lb.empty:
        st.caption("还没有 paper 快照，gold-paper.py 跑起来后这里会有 10 个 trader 的净值。")
    else:
        view = lb.rename(columns={
            "trader": "trader",
            "equity": "净值",
            "return": "收益",
            "maxDD": "回撤",
            "trades": "成交",
            "commission": "手续费",
            "cost_ratio": "成本比",
            "qty": "持仓",
            "pending": "待成交",
        })
        view["待成交"] = view["待成交"].map({True: "买", False: "卖", None: "—"})
        view = view[["trader", "净值", "收益", "回撤", "成交", "手续费", "成本比", "持仓", "待成交"]]
        styled = _style_base(view.style.hide(axis="index")).format({
            "净值": "{:,.2f}", "收益": "{:+.2%}", "回撤": "{:+.2%}", "手续费": "{:,.2f}", "成本比": "{:.2%}", "持仓": "{:,.4f}",
        }, na_rep="—")
        styled = styled.map(_num_style, subset=["收益", "回撤"])
        _show(styled, width="stretch")
        if not series.empty:
            _gold_equity_chart(series)
        st.caption("成本比 = 累计手续费 / 初始本金；待成交 = 下一根完成 bar 要执行的目标（买/卖/—）。回撤按 paper 净值快照算。")

    _sec("回测 · 365 天 5m（严格成本 0.5%/side）")
    bt = _gold_backtest_table()
    if bt.empty:
        st.caption("暂无回测结果。")
    else:
        bview = bt.rename(columns={
            "trader": "trader", "return": "收益", "maxDD": "回撤", "sharpe": "Sharpe",
            "trades": "成交", "commission": "手续费",
        })
        bview = bview[["trader", "收益", "回撤", "Sharpe", "成交", "手续费"]]
        bstyled = _style_base(bview.style.hide(axis="index")).format({
            "收益": "{:+.2%}", "回撤": "{:+.2%}", "Sharpe": "{:+.2f}", "手续费": "{:,.2f}",
        }, na_rep="—")
        bstyled = bstyled.map(_num_style, subset=["收益", "回撤"])
        _show(bstyled, width="stretch")
        st.caption("回测为近 365 天 PAXG 5m，下一根 bar 开盘成交；只作参数参考，不是 live paper。")

    _sec("资讯")
    events = _gold_events()
    if events:
        for ev in sorted(events, key=lambda x: x.get("date", ""))[:8]:
            st.markdown(f"• **{ev.get('date')}** {ev.get('name')}" + (f" — {ev.get('note')}" if ev.get("note") else ""))
    else:
        st.caption("暂无宏观事件。bot 每天维护 config/gold_events.yaml。")
    news = _gold_news()
    if news:
        for n in news[:8]:
            st.markdown(f"• [{n.get('title')}]({n.get('link')})")
    else:
        st.caption("暂无关键资讯。")




@st.cache_data(ttl=3600, show_spinner=False)
def _kit_universe() -> dict[str, str]:
    """code -> name for the whole A-share universe."""
    try:
        repo = Repository(DB_PATH)
        names = repo.universe_names()
        repo.close()
        return names or {}
    except Exception:
        return {}


@st.cache_data(ttl=300, show_spinner=False)
def _kit_recent_bars(code: str, n: int = 120) -> dict:
    """Recent daily bars for one code, ascending."""
    import sqlite3
    try:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        df = pd.read_sql_query(
            "SELECT trade_date, open, high, low, close, volume FROM daily_kline "
            "WHERE code = ? AND (tradestatus IS NULL OR tradestatus = 1) "
            "ORDER BY trade_date DESC LIMIT ?",
            conn,
            params=(code, int(n)),
        )
        conn.close()
    except Exception:
        return {}
    df = df.sort_values("trade_date").reset_index(drop=True)
    return {
        "trade_date": df["trade_date"].tolist(),
        "open": df["open"].tolist(),
        "high": df["high"].tolist(),
        "low": df["low"].tolist(),
        "close": df["close"].tolist(),
        "volume": df["volume"].tolist(),
    }


def page_kit() -> None:
    _page_header("KiT 预测", "K-line Diffusion Transformer 路径预测 · 日 K 级别 · 研究用途，不构成投资建议")

    names = _kit_universe()
    all_codes = sorted(names)
    if not all_codes:
        st.info("暂无行情。")
        return

    def _label(code: str) -> str:
        name = names.get(code) or ""
        return f"{name} ({code})" if name else code

    with st.container(border=True):
        left, right = st.columns([1.3, 1], gap="large")
        with left:
            if st.session_state.get("kit_code_pick") not in all_codes:
                st.session_state["kit_code_pick"] = "sh.600577" if "sh.600577" in all_codes else all_codes[0]
            pick = st.selectbox(
                "代码或名称",
                all_codes,
                format_func=_label,
                key="kit_code_pick",
                filter_mode="fuzzy",
                placeholder="输入代码或名称",
            )
            anchor = st.text_input(
                "锚点日期",
                value="",
                key="kit_anchor",
                placeholder="YYYY-MM-DD 留空=最新",
                help="预测窗口的最后一根历史 K 线；留空表示最新交易日，预测未来 20 根。",
            )
            p1, p2 = st.columns(2)
            with p1:
                paths_n = st.number_input("路径数 K", min_value=2, max_value=64, value=16, step=2, key="kit_paths")
            with p2:
                steps_n = st.number_input("采样步数", min_value=8, max_value=64, value=32, step=8, key="kit_steps")
            run = st.button("开始预测", type="primary", key="kit_run", width="stretch")
        with right:
            st.markdown('<div class="opt-rule">预测参数<span>（一般不用改）</span></div>', unsafe_allow_html=True)
            st.caption("日 K：用 250 根历史预测未来 20 个交易日（约 1 个月）。")
            st.caption("路径数 K 越多越稳、越慢；采样步数越少越快、越糙。")
            st.caption("锚点留空 = 预测最新交易日之后的未来；填历史日期可回看当时预测。")

    recent = _kit_recent_bars(pick, 120)
    if not recent.get("trade_date"):
        st.caption("没有日线。")
        return
    n_ctx = len(recent["trade_date"])

    _sec("近期日 K")
    _render_kline_panel(
        _ohlc_from_bars(recent, n_ctx),
        _label(pick),
        bars=recent,
        slice_n=n_ctx,
    )

    if not run:
        return

    venv_py = "/Users/zeph/kit/venv/bin/python"
    script = CODE_ROOT / "scripts" / "kit_predict_one.py"
    cmd = [venv_py, str(script), "--code", pick, "--scale", "1d",
           "--paths", str(int(paths_n)), "--steps", str(int(steps_n))]
    if anchor.strip():
        cmd += ["--anchor", anchor.strip()]

    with st.spinner("KiT 预测中，约 30–60 秒，请稍候…"):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            st.error("预测超时（300 秒）。请稍后重试。")
            return
    if proc.returncode != 0:
        st.error(f"预测失败（exit {proc.returncode}）：{proc.stderr.strip()[-800:]}")
        return
    try:
        summary = json.loads(proc.stdout.strip().splitlines()[-1])
    except Exception:
        st.error("无法解析预测输出。")
        st.code(proc.stdout[-1000:])
        return
    if not summary.get("ok"):
        st.error(f"预测未成功：{summary}")
        return
    result_path = Path(summary["result_path"])
    if not result_path.is_file():
        st.error(f"结果文件不存在：{result_path}")
        return
    result = json.loads(result_path.read_text(encoding="utf-8"))

    tr = result["term_return"]
    _card_row([
        {"label": "锚点", "value": result["anchor"][:10], "sub": f"收盘 {result['prev_close']:.2f}", "accent": "#e6b450"},
        {"label": "预测中位收益", "value": f"{tr['q50']:+.2%}", "delta": f"均值 {tr['mean']:+.2%}", "delta_color": _num_color(tr["q50"]), "sub": "未来 20 个交易日", "accent": "#38bdf8"},
        {"label": "5% 分位", "value": f"{tr['q05']:+.2%}", "sub": "悲观区间", "accent": "#f87171"},
        {"label": "95% 分位", "value": f"{tr['q95']:+.2%}", "sub": "乐观区间", "accent": "#4ade80"},
    ], cols=4)

    _sec("历史 + 未来预测")
    hist_df = _ohlc_from_bars(recent, n_ctx)
    hist_df["up"] = hist_df["close"] >= hist_df["open"]
    fut_dates = pd.to_datetime(result["future_timestamps"])
    cq = result["close_quantiles"]
    pred_df = pd.DataFrame({
        "trade_date": fut_dates,
        "q05": cq["q05"],
        "q25": cq["q25"],
        "q50": cq["q50"],
        "q75": cq["q75"],
        "q95": cq["q95"],
    })

    rules = alt.Chart(hist_df).mark_rule().encode(
        x=alt.X("trade_date:T", title=None),
        y=alt.Y("low:Q", title="价格"),
        y2="high:Q",
        color=alt.condition("datum.up", alt.value("#f87171"), alt.value("#4ade80")),
    )
    candles = alt.Chart(hist_df).mark_bar(size=5).encode(
        x=alt.X("trade_date:T", title=None),
        y="open:Q",
        y2="close:Q",
        color=alt.condition("datum.up", alt.value("#f87171"), alt.value("#4ade80")),
        tooltip=["trade_date:T", alt.Tooltip("open:Q", format=".2f"), alt.Tooltip("high:Q", format=".2f"), alt.Tooltip("low:Q", format=".2f"), alt.Tooltip("close:Q", format=".2f")],
    )
    band = alt.Chart(pred_df).mark_area(opacity=0.18, color="#1f77b4").encode(
        x=alt.X("trade_date:T", title=None),
        y=alt.Y("q05:Q", title=None),
        y2="q95:Q",
        tooltip=["trade_date:T", alt.Tooltip("q05:Q", format=".2f"), alt.Tooltip("q50:Q", format=".2f"), alt.Tooltip("q95:Q", format=".2f")],
    )
    med = alt.Chart(pred_df).mark_line(strokeWidth=2, color="#1f77b4").encode(
        x=alt.X("trade_date:T", title=None),
        y=alt.Y("q50:Q", title=None),
    )
    anchor_rule = alt.Chart(pd.DataFrame({"x": [pd.Timestamp(result["anchor"])]})).mark_rule(
        strokeDash=[4, 4], color="#e6b450"
    ).encode(x="x:T")
    chart = alt.layer(rules, candles, band, med, anchor_rule).resolve_scale(y="shared").properties(
        height=300,
        width=_CHART_W,
        title=f"{_label(pick)} · 灰历史 {n_ctx} 根 → 蓝预测 20 根（带=q05–q95，线=中位数，黄虚线=锚点）",
    ).interactive()
    st.altair_chart(_alt_dark(chart), width="stretch")
    st.caption(f"{len(result['paths']['close'])} 条路径 · 用时 {result['seconds']} 秒 · 仅研究参考，不构成投资建议。")


PAGE_DEFS: list[tuple[str, str, Any]] = [
    ("similar", "相似选股", page_similar),
    ("gold", "黄金中枢", page_gold),
    ("boards", "板块指数", page_boards),
    ("arena", "炒股擂台", page_arena),
    ("minute", "盘中", page_minute),
    ("kit", "KiT 预测", page_kit),
]
PAGE_FN = {k: fn for k, _, fn in PAGE_DEFS}

def _page_key() -> str:
    raw = st.query_params.get("page", "similar")
    if isinstance(raw, (list, tuple)):
        raw = raw[0] if raw else "similar"
    key = str(raw or "similar").strip().lower()
    return key if key in PAGE_FN else "similar"

def _topbar(active: str) -> str:
    links = []
    for key, label, _ in PAGE_DEFS:
        cls = "top-link active" if key == active else "top-link"
        links.append(f"<a class='{cls}' href='?page={key}'>{label}</a>")
    refresh = f"<a class='top-refresh' href='?page={active}' title='刷新'>⟳</a>"
    return (
        "<div class='topbar'>"
        "<div class='brand'><div class='brand-title'>WhaleTrail</div>"
        "<div class='brand-sub'>READ-ONLY</div></div>"
        f"<div class='top-links'>{''.join(links)}{refresh}</div>"
        "</div>"
    )

active_key = _page_key()
st.markdown(_topbar(active_key), unsafe_allow_html=True)
PAGE_FN[active_key]()
_health_strip()
