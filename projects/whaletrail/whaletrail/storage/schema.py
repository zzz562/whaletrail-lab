"""SQLite schema for the WhaleTrail paper trading system.

Tables
------
- ``runs``          — one row per backtest run; stores parameters and summary metrics.
- ``trades``        — every fill (executed trade) during a run.
- ``portfolio_snapshots`` — daily equity/cash/positions snapshots.
- ``quote_snapshots`` — tvscreener watchlist snapshots.
- ``daily_kline``   — baostock A-share daily bars (similarity + extras).
- ``ashare_universe`` — stock basic (ipo/status).
- ``ashare_industry`` — 证监会行业分类（大类，非申万）.
- ``ashare_index_constituents`` — sz50 / hs300 / zz500 membership.
- ``index_kline``   — benchmark index daily bars (sector-rotation baselines).
- ``board_members`` — 板块/指数成分配置表（东财概念・东财行业・中证・国证），带权重与生效日。
- ``gold_10m_kline`` — PAXGUSDT 24/7 10 分钟 bar（Binance 5m 聚合），保留近 365 天。
- ``arena_participants`` / ``arena_posts`` / ``arena_claims`` / ``arena_orders`` / ``arena_equity`` — KOL 短线擂台。规则见 ``docs/ARENA.md``。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy_name   TEXT    NOT NULL,
    symbols         TEXT    NOT NULL,  -- JSON array of symbol strings
    start_date      TEXT    NOT NULL,  -- YYYY-MM-DD
    end_date        TEXT    NOT NULL,  -- YYYY-MM-DD
    initial_cash    REAL    NOT NULL,
    final_equity    REAL,
    metrics_json    TEXT,              -- JSON blob with all performance metrics
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS trades (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    symbol          TEXT    NOT NULL,
    side            TEXT    NOT NULL CHECK(side IN ('buy', 'sell')),
    quantity        REAL    NOT NULL,
    price           REAL    NOT NULL,
    commission      REAL    NOT NULL DEFAULT 0.0,
    timestamp       TEXT    NOT NULL,  -- ISO-8601 or YYYY-MM-DD
    pnl             REAL              -- realised P&L for closing trades
);

CREATE INDEX IF NOT EXISTS idx_trades_run_id ON trades(run_id);

CREATE TABLE IF NOT EXISTS portfolio_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    date            TEXT    NOT NULL,  -- YYYY-MM-DD
    equity          REAL    NOT NULL,
    cash            REAL    NOT NULL,
    positions_json  TEXT    NOT NULL   -- JSON blob: {symbol: {qty, avg_cost, market_value}}
);


CREATE TABLE IF NOT EXISTS quote_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    tv_symbol       TEXT    NOT NULL,
    local_name      TEXT,
    yahoo_symbol    TEXT,
    asset_class     TEXT,
    exchange        TEXT,
    close           REAL,
    open            REAL,
    high            REAL,
    low             REAL,
    change_percent  REAL,
    volume          REAL,
    rsi             REAL,
    sma20           REAL,
    sma50           REAL,
    sma200          REAL,
    recommend_all   REAL,
    description     TEXT,
    source          TEXT    NOT NULL DEFAULT tvscreener,
    endpoint        TEXT    NOT NULL DEFAULT global,
    raw_json        TEXT,
    timestamp       TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_snapshots_run_id ON portfolio_snapshots(run_id);


CREATE TABLE IF NOT EXISTS daily_kline (
    code            TEXT    NOT NULL,  -- baostock code: sh.600690
    trade_date      TEXT    NOT NULL,  -- YYYY-MM-DD
    open            REAL,
    high            REAL,
    low             REAL,
    close           REAL,
    volume          REAL,
    amount          REAL,
    turn            REAL,              -- 换手率 %；停牌为空
    tradestatus     INTEGER,           -- 1 正常 / 0 停牌
    pct_chg         REAL,
    is_st           INTEGER,           -- 1 ST / 0 否
    pe_ttm          REAL,
    pb_mrq          REAL,
    PRIMARY KEY (code, trade_date)
);
CREATE INDEX IF NOT EXISTS idx_daily_kline_date ON daily_kline(trade_date);

CREATE TABLE IF NOT EXISTS ashare_universe (
    code            TEXT    PRIMARY KEY,  -- baostock code
    name            TEXT,
    ipo_date        TEXT,
    out_date        TEXT,
    stock_type      TEXT,              -- baostock type: 1=股票
    status          TEXT               -- 1=上市 0=退市
);

CREATE TABLE IF NOT EXISTS ashare_industry (
    code            TEXT    PRIMARY KEY,
    name            TEXT,
    industry        TEXT,              -- 证监会行业分类（大类）
    classification  TEXT,              -- e.g. 申万一级行业
    update_date     TEXT
);

CREATE TABLE IF NOT EXISTS ashare_index_constituents (
    index_id        TEXT    NOT NULL,  -- sz50 / hs300 / zz500
    code            TEXT    NOT NULL,
    name            TEXT,
    update_date     TEXT,
    PRIMARY KEY (index_id, code)
);

CREATE TABLE IF NOT EXISTS index_kline (
    code            TEXT    NOT NULL,  -- baostock index code: sh.000300
    name            TEXT,
    trade_date      TEXT    NOT NULL,  -- YYYY-MM-DD
    open            REAL,
    high            REAL,
    low             REAL,
    close           REAL,
    volume          REAL,
    amount          REAL,
    pct_chg         REAL,
    PRIMARY KEY (code, trade_date)
);

-- 板块/指数「配置表」：只存成分与权重，点位/轮动全部用 daily_kline 本地计算。
-- board_id 形如 EM:BK1753（东财板块）/ CSI:000300（中证）/ CN:399303（国证）。
-- 快照式写入：同一 board_id 每天一行，历史可回溯（成分变化看得见）。
CREATE TABLE IF NOT EXISTS board_members (
    board_id        TEXT    NOT NULL,
    board_type      TEXT    NOT NULL,  -- concept_em / industry_em / index_csi / index_cn
    board_name      TEXT,
    code            TEXT    NOT NULL,  -- 本库口径：sh.600690 / sz.000338 / bj.920489
    name            TEXT,              -- 来源给出的成分名称
    weight          REAL,              -- 权重 %；概念/行业板块为空
    vendor_date     TEXT,              -- 来源标注的生效日（中证/国证提供）
    source          TEXT,              -- eastmoney / csindex / cnindex
    snapshot_date   TEXT    NOT NULL,  -- 抓取日 YYYY-MM-DD
    PRIMARY KEY (board_id, code, snapshot_date)
);
CREATE INDEX IF NOT EXISTS idx_board_members_code ON board_members(code);
CREATE INDEX IF NOT EXISTS idx_board_members_type ON board_members(board_type, snapshot_date);

CREATE TABLE IF NOT EXISTS arena_participants (
    handle          TEXT    PRIMARY KEY,
    display_name    TEXT    NOT NULL,
    kind            TEXT    NOT NULL,          -- kol | grok
    joined_on       TEXT    NOT NULL,          -- YYYY-MM-DD，这一天起才接单
    cash            REAL    NOT NULL,
    created_at      TEXT    NOT NULL,
    status          TEXT    NOT NULL DEFAULT 'active',  -- active | eliminated
    eliminated_on   TEXT,
    eliminated_reason TEXT
);

CREATE TABLE IF NOT EXISTS arena_posts (
    post_id         TEXT    PRIMARY KEY,
    handle          TEXT    NOT NULL,
    created_at      TEXT    NOT NULL,          -- 帖子时间，+08:00
    captured_at     TEXT    NOT NULL,          -- arena-lock 读到文件的时间
    text            TEXT    NOT NULL,
    ocr_text        TEXT    NOT NULL DEFAULT '',
    permalink       TEXT,
    raw_json        TEXT,
    stance          TEXT    NOT NULL,
    late_capture    INTEGER NOT NULL DEFAULT 0,
    deleted_at      TEXT
);
CREATE INDEX IF NOT EXISTS idx_arena_posts_handle ON arena_posts(handle, created_at);

CREATE TABLE IF NOT EXISTS arena_claims (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id         TEXT    NOT NULL,
    handle          TEXT    NOT NULL,
    code            TEXT,
    name            TEXT,
    stance          TEXT    NOT NULL,
    entry_date      TEXT,
    evidence        TEXT,
    reject_reason   TEXT
);
CREATE INDEX IF NOT EXISTS idx_arena_claims_post ON arena_claims(post_id);

CREATE TABLE IF NOT EXISTS arena_orders (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id        INTEGER,
    handle          TEXT    NOT NULL,
    code            TEXT    NOT NULL,
    side            TEXT    NOT NULL,          -- buy | sell
    entry_date      TEXT    NOT NULL,          -- 买单=开盘日；卖单=执行日
    status          TEXT    NOT NULL,          -- locked | filled | skipped | closed
    skip_reason     TEXT,
    qty             INTEGER,
    entry_open      REAL,
    entry_fill      REAL,
    entry_cost      REAL,
    stop_price      REAL,
    exit_date       TEXT,
    exit_reason     TEXT,
    exit_raw        REAL,
    exit_fill       REAL,
    exit_cost       REAL,
    stamp           REAL,
    pnl             REAL,
    ret_pred        REAL,                      -- 下一交易日收盘的净收益，不止损
    ret_acct        REAL,
    excess          REAL,
    pred_date       TEXT,
    UNIQUE(handle, code, entry_date, side)
);
CREATE INDEX IF NOT EXISTS idx_arena_orders_status ON arena_orders(status, entry_date);

CREATE TABLE IF NOT EXISTS arena_equity (
    handle          TEXT    NOT NULL,
    trade_date      TEXT    NOT NULL,
    cash            REAL    NOT NULL,
    market_value    REAL    NOT NULL,
    equity          REAL    NOT NULL,
    PRIMARY KEY (handle, trade_date)
);

-- 全市场 10 分钟 K（盘中快照聚合 + 收盘 kline 校准；留 5 个交易日）。
CREATE TABLE IF NOT EXISTS minute_kline (
    code            TEXT    NOT NULL,  -- sh.600690
    ts              TEXT    NOT NULL,  -- bar 结束时间 YYYY-MM-DD HH:MM:SS（与新浪 kline 对齐）
    trade_date      TEXT    NOT NULL,  -- YYYY-MM-DD，供 prune
    open            REAL,
    high            REAL,
    low             REAL,
    close           REAL,
    volume          REAL,              -- 股
    amount          REAL,              -- 元
    source          TEXT    NOT NULL DEFAULT 'snapshot',  -- snapshot | kline
    PRIMARY KEY (code, ts)
);
CREATE INDEX IF NOT EXISTS idx_minute_kline_date ON minute_kline(trade_date);

CREATE TABLE IF NOT EXISTS gold_10m_kline (
    symbol          TEXT    NOT NULL,  -- PAXGUSDT
    ts              TEXT    NOT NULL,  -- bar 开始时间 YYYY-MM-DD HH:MM:SS（UTC，10 分钟对齐）
    trade_date      TEXT    NOT NULL,  -- UTC 日期 YYYY-MM-DD，供 prune
    open            REAL,
    high            REAL,
    low             REAL,
    close           REAL,
    volume          REAL,              -- 基础资产 PAXG
    quote_volume    REAL,              -- USDT
    trades          INTEGER,
    source          TEXT    NOT NULL DEFAULT 'binance',
    PRIMARY KEY (symbol, ts)
);
CREATE INDEX IF NOT EXISTS idx_gold_10m_kline_date ON gold_10m_kline(trade_date);

CREATE TABLE IF NOT EXISTS gold_5m_kline (
    symbol          TEXT    NOT NULL,  -- PAXGUSDT
    ts              TEXT    NOT NULL,  -- bar 开始时间 YYYY-MM-DD HH:MM:SS（UTC，5 分钟对齐）
    trade_date      TEXT    NOT NULL,  -- UTC 日期 YYYY-MM-DD，供 prune
    open            REAL,
    high            REAL,
    low             REAL,
    close           REAL,
    volume          REAL,              -- 基础资产 PAXG
    quote_volume    REAL,              -- USDT
    trades          INTEGER,
    source          TEXT    NOT NULL DEFAULT 'binance',
    PRIMARY KEY (symbol, ts)
);
CREATE INDEX IF NOT EXISTS idx_gold_5m_kline_date ON gold_5m_kline(trade_date);

CREATE TABLE IF NOT EXISTS cot_reports (
    contract_code   TEXT    NOT NULL,  -- CFTC contract code, gold=088691
    report_date     TEXT    NOT NULL,  -- YYYY-MM-DD（每周报告）
    open_interest   REAL,
    managed_long    REAL,
    managed_short   REAL,
    producer_long   REAL,
    producer_short  REAL,
    swap_long       REAL,
    swap_short      REAL,
    source          TEXT    NOT NULL DEFAULT 'cftc',
    PRIMARY KEY (contract_code, report_date)
);
CREATE INDEX IF NOT EXISTS idx_cot_reports_date ON cot_reports(report_date);

CREATE TABLE IF NOT EXISTS gold_etf_holdings (
    symbol          TEXT    NOT NULL,  -- GLD
    trade_date      TEXT    NOT NULL,  -- YYYY-MM-DD
    closing_price   REAL,
    nav_per_share   REAL,
    share_volume    REAL,
    total_ounces    REAL,
    tonnes          REAL,
    total_nav       REAL,
    source          TEXT    NOT NULL DEFAULT 'spdr',
    PRIMARY KEY (symbol, trade_date)
);
CREATE INDEX IF NOT EXISTS idx_gold_etf_holdings_date ON gold_etf_holdings(trade_date);

CREATE TABLE IF NOT EXISTS gold_paper_fills (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    trader          TEXT    NOT NULL,
    ts              TEXT    NOT NULL,  -- 成交 bar 开始时间 UTC
    side            TEXT    NOT NULL CHECK(side IN ('buy', 'sell')),
    price           REAL    NOT NULL,
    qty             REAL    NOT NULL,
    commission      REAL    NOT NULL,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_gold_paper_fills ON gold_paper_fills(trader, ts);

CREATE TABLE IF NOT EXISTS gold_paper_equity (
    trader          TEXT    NOT NULL,
    ts              TEXT    NOT NULL,  -- 快照 bar 开始时间 UTC
    equity          REAL    NOT NULL,
    cash            REAL    NOT NULL,
    qty             REAL    NOT NULL,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (trader, ts)
);
"""


def _ensure_columns(
    conn: sqlite3.Connection, table: str, columns: list[tuple[str, str]]
) -> None:
    """Add missing columns on a pre-existing table (CREATE IF NOT EXISTS is a no-op)."""
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    if not existing:
        return
    for name, decl in columns:
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def create_tables(db_path: str | Path) -> sqlite3.Connection:
    """Create (or upgrade) all tables in the SQLite database at *db_path*.

    Parameters
    ----------
    db_path : str or Path
        Filesystem path to the SQLite database file.

    Returns
    -------
    sqlite3.Connection
        An open connection to the database.  The caller is responsible for
        closing it when done.
    """
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(db_path))
    conn.executescript(SCHEMA_SQL)
    _ensure_columns(conn, "quote_snapshots", [("open", "REAL"), ("high", "REAL"), ("low", "REAL")])
    _ensure_columns(
        conn,
        "daily_kline",
        [
            ("turn", "REAL"),
            ("tradestatus", "INTEGER"),
            ("pct_chg", "REAL"),
            ("is_st", "INTEGER"),
            ("pe_ttm", "REAL"),
            ("pb_mrq", "REAL"),
        ],
    )
    _ensure_columns(
        conn,
        "ashare_universe",
        [
            ("ipo_date", "TEXT"),
            ("out_date", "TEXT"),
            ("stock_type", "TEXT"),
            ("status", "TEXT"),
        ],
    )
    _ensure_columns(
        conn,
        "arena_participants",
        [
            ("status", "TEXT"),
            ("eliminated_on", "TEXT"),
            ("eliminated_reason", "TEXT"),
        ],
    )
    conn.execute(
        "UPDATE arena_participants SET status = 'active' WHERE status IS NULL"
    )
    conn.commit()
    return conn
