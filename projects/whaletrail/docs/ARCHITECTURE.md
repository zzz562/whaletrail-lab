# Architecture — 代码逻辑不变量

> 本文档记录代码层面"不能违反"的约定，避免跨会话实现冲突。业务边界见 SCOPE.md，运行环境见 ENVIRONMENT.md。

## 模块地图

```
whaletrail/
├── data/          DataLayer 门面 + yfinance(历史日线) + intraday(5m/10m/1h) + tvscreener(快照) + baostock(A股全市场日K+静态+基准指数日K) + Parquet 缓存 + watchlist + A股交易日历(trading_calendar) + sina_minute_source(A股10分钟批量快照/分钟K) + binance_source(PAXGUSDT 5m/10m，免 key) + cot_source(CFTC COT) + gld_holdings_source(SPDR GLD 持仓)
├── engine/        事件驱动回测（Backtester / Broker / Account / Clock / Event）+ 实时交易时段检查（session）
├── strategy/      策略基类 + 注册表 + 6 个策略
├── metrics/       收益/回撤/夏普/胜率/盈亏比（FIFO 计算 PnL）
├── reporting/     watchlist Markdown 报表
├── storage/       SQLite（runs / trades / snapshots / daily_kline / index_kline / ashare_* / minute_kline / gold_5m_kline / gold_10m_kline / cot_reports / gold_etf_holdings / gold_paper_fills / gold_paper_equity）
├── similarity.py  收盘 DTW 召回（dtw_distance 按反对角线整块算、dtw_distances_batch 全市场一次算完）+ 旧版换手 L1/筹码 EMD 重排（retrieve_rank；ashare-similar.py 仍走这条；rank_multi 仍保留）
├── screen.py      相似选股现用打分：DTW 批量召回后按筹码/做盘/量/箱体/确认/近期趋势/均线到模板的距离排序（screen_similar）；默认剔除科创板与创业板
├── context.py     相似选股表上的背景：板块属性、流通市值档、当日相对上证和证监会行业；`board_of` 也供筛板用。这些背景不进 screen_similar 的分数
├── chips.py       窗口内 CYQ 直方图 + 1 维 Wasserstein + 分布峰与矩（distribution_stats）
├── indicators.py  共享指标（sma / atr / cross_signal）
├── gold_dynamics.py  黄金快照（行情/动态/筹码/PAXG）纯算术，无 LLM
└── gold_traders.py  10 个纯数学 trader + 单标的回测器（5m/daily，严格单边成本）
```

## 数据流（定稿）

```
yfinance ─► YFinanceSource ─► ParquetCache(data_cache/) ─► Backtester ─► results/*.json
                                                               │             └► SQLite whaletrail.db
                                                               ├─ dashboard.py（生产 :8766 / 预发 :8768，同一脚本）
                                                               └─ daily-report.sh ─► analyze.py ─► Telegram

tvscreener ─► TVScreenerSource ─► quote_snapshots ─► build_daily_history ─► ashare-paper.py
                                          └────────► watchlist_report.md

baostock  ─► BaostockSource ─► daily_kline / index_kline / ashare_universe / ashare_industry / ashare_index_constituents
                                          ├────────► dashboard 相似选股（daily_bars → screen_similar：K 召回，特征距离；retrieve_rank 仅旧 CLI）
                                          └────────► check-ashare-data.py（21:45 完整性体检）/ 抓取失败 ─► Telegram 告警

东财报表 / 中证 / 国证 ─► fetch-board-members.py ─► board_members（成分+权重，快照式）
                                                        └─► 板块/指数序列 = board_members × daily_kline（本地算，同 sector-rotation.py 口径）

新浪批量快照 ─► fetch-minute.py(loop) ─► minute_kline（10 分钟 bar，盘中聚合，留 5 日）

Binance data-api ─► binance_source ─► gold_5m_kline / gold_10m_kline ─► gold-paper.py(loop) ─► gold_paper_fills / gold_paper_equity
                                                                      └────────► dashboard ?page=gold（K 线 + Paper 账）
CFTC Socrata ─► cot_source ─► cot_reports ─► gold_dynamics / dashboard ?page=gold
SPDR archive ─► gld_holdings_source ─► gold_etf_holdings ─► gold_dynamics / dashboard ?page=gold
investing.com RSS ─► gold-news.py ─► results/gold_news.json ─► dashboard ?page=gold（关键词过滤，无 LLM）
新浪分钟 kline ─► fetch-minute.py(eod) ─► minute_kline（收盘校准为真 OHLCV）
                                                        └─► dashboard ?page=minute
```

## 数据层组合

数据源按角色组合，不做朴素 fallback：

| 用途 | 主源 | 说明 |
|------|------|------|
| 历史日线（回测） | yfinance + Parquet 缓存 | tvscreener 不提供历史；缓存做覆盖检查 + 头尾补缺口，减少 yfinance 配额 |
| intraday 历史（5m/10m/1h 回测） | yfinance + Parquet 累积 | `data/intraday.py`；yfinance 5m 上限 60 天，缓存 key `<symbol>_<interval>` 跨窗口累积；10m 由 5m 重采样 |
| 实时快照 / watchlist / A股 paper | tvscreener | `get_quotes`；快照积累进 `quote_snapshots`，经 `build_daily_history` 生成日线 |
| A股全市场日 K / 相似选股 / 行业 / 基准指数 | baostock | `daily_kline`（不复权 OHLCV + turn/ST/PE/PB）；`ashare_universe`；证监会行业分类（83 大类，非申万）；sz50/hs300/zz500；`index_kline` 8 条基准指数日 K。无概念板块。Mac mini 直连，工作日 16:30/20:00 cron 例行；单只失败记入 `BaostockSource.failures`，异常与不完整数据走 Telegram 告警（`whaletrail/reporting/telegram.py`） |
| 板块/指数 配置表（成分+权重） | 东财 datacenter 报表 / 中证官网 / 国证官网 | `board_members` 快照表。东财 push2 clist 端点按源 IP 限流，故走 datacenter 报表（1,031 个板块）。中证权重完整可复算；国证仅前 10 名权重，只能用成分表。点位与轮动本地用 `daily_kline` 算，不取第三方板块指数点位 |
| paper-live 5m 信号 | yfinance | 实时扫描仍走 yfinance（`intraday.fetch_bars`，不写缓存） |
| A股全市场 10 分钟 K（盘中观察） | 新浪批量快照 + 分钟 kline | `sina_minute_source.py`：盘中每分钟 `hq.sinajs.cn` 批量快照（800 只/请求）本地聚合 10 分钟 bar，收盘后用 `scale=10` kline 校准成真 OHLCV；`minute_kline` 只留 5 个交易日。只读观察，不扩交易名单 |

资产清单、刷新频率、落库位置与当前缺口：见 `docs/DATA_INVENTORY.md`。

10 分钟 K 口径：`minute_kline.ts` 是 bar 结束时间（与新浪 kline 对齐，09:40–11:30 / 13:10–15:00 共 24 根/日）；盘中 `source='snapshot'`（高低为分钟采样近似），收盘 `source='kline'`（真 OHLCV，覆盖同日 snapshot 行）；prune 在收盘校准后跑，只留最近 5 个交易日。

入口：`whaletrail/data/layer.py` 的 `DataLayer`。快照源的 yfinance fallback 是待办（需 tv/yahoo 符号映射）。

A 股低频率 paper 入口：`scripts/ashare-paper.py`（SMA 20/50 昨收信号 + 成本/涨跌停/T+1 模型 + 跟庄量价代理，状态存 `results/ashare_paper_state.json`）。

## 引擎不变量（重要）

1. **无前视偏差顺序**（`backtester._process_bar`；引擎按 bar 驱动、周期无感，日线与 intraday 同一套语义）：
   1. 成交上一根 bar 的挂单（按本 bar open）
   2. 喂本 bar 给策略（新订单进 `pending_orders`）
   3. 挂单提交给 broker，下一根 bar 执行
   4. 记录本 bar equity 快照
2. **市场单按 open 成交**；限价单在 bar 的 high/low 范围内按限价成交。
3. **全额成交**（无部分成交）；委托数量向下取整到整股；佣金 `max(0.0005 * qty * price, 0)`，无滑点。订单单根 bar 有效：本 bar 未成交的挂单由 `broker.cancel_unfilled()` 作废，不会滞留后续 bar 按过时价格成交。
4. **Account**：`equity = cash + Σ(position qty * latest_price)`；买扣现金，卖加现金，佣金累加 `total_commission`。持仓估值以 `last_prices` 缓存兜底（apply_fill / mark_prices 记录），价格表缺 symbol 时按最后已知价估值，不会静默从净值中消失。
5. **数据源协议**：`get_daily(symbol, start, end) -> DataFrame`，列 `open/high/low/close/volume`，索引 `DatetimeIndex` 升序、tz-naive。

## 策略

- 基类 `Strategy`：实现 `on_bar`；用 `buy` / `sell` / `order_target_percent` 下单；`pending_orders` 每 bar 被引擎清空。
- 注册表 `strategy/registry.py` 是**唯一**策略来源：`STRATEGY_CLASSES`（回测用）+ `_build_signal_registry()`（paper-live 信号用）。新增策略两处都要登记。
- `gold_sma`：SMA 20/50；金叉 → 目标仓位 80%；死叉 → 0%。

## Live paper 不变量

- `paper-live.py` 只在美股交易时段（Mon–Fri 09:30–16:00 ET，`engine/session.py`）扫描。信号周期 5m（`INTERVAL` 常量，10m 由 5m 重采样），只用**已完成 bar**（剔除成型中的当根 bar），按**现价**（≈下一根 bar 开盘）记账——与回测 `--interval 5m` 的"bar N 收盘出信号 → bar N+1 开盘成交"同构。数据须过 `validate_bars`（bar 数 ≥260 / 非正价 / 单 bar >25% 异动）与跨标的同价检测，不合格不出信号。paper 仓位与 ATR 止损按 `symbol|strategy` 隔离（`strategy/base.py` 的 `position_key`），旧 state 加载时自动迁移。
- `ashare-paper.py` 只在 A 股交易日运行：交易日判断走深交所官方日历（`data/trading_calendar.py`，覆盖周末/节假日/调休，缓存于 `data_cache/`，断网回退周一~周五），时段窗口 09:30–16:00 CST（`engine/session.py` 的 `ashare_hours`）。15:30 CST 的 cron 在此窗口内。信号用截至昨日的日线、成交记今日收盘价；成本模型为佣金万2.5（¥5 底）+ 卖出印花税 0.05% + 单边滑点 0.1%；涨跌停封板（创业板/科创板 20%、主板 10%）无法成交则挂单顺延；T+1；整手 100 股、每笔名义 ¥5 万。

## 标的与市场边界

- `parse_symbol`（`data/symbols.py`）是 yfinance 回测标的守门人：**拒绝** A 股（`\d{6}.(SH|SZ)`）和港股（`\d{1,5}.HK`）。这只约束 yfinance 历史回测路径。
- A 股低频率 paper 走 tvscreener 快照积累（`quote_snapshots`），不走 yfinance；不要把 A 股 yahoo 代码接进 yfinance 回测。
- 港股暂不纳入。

## 缓存

- `ParquetCache`：`data_cache/<symbol>.parquet`，按日期 upsert（新行覆盖旧行）；文件名字符 `/`、`\`、`:` 替换为 `_`。读写均过 `price_scale_violation` 中位价区间校验（`PRICE_BOUNDS`，防 GLD/GC=F 张冠李戴）；存量缓存用 `scripts/verify-cache.py` 审计（`--drop-invalid` 清理）。
- 参数稳健性工具：`scripts/param-sweep.py`（fast×slow 网格 + B&H 基准，默认 2011 起含黄金熊市；结果只写 JSON，不进 runs 表）。
- yfinance 的 `GC=F` 等期货用 `auto_adjust=False`，其余 `auto_adjust=True`。

## 存储

- SQLite `results/whaletrail.db`（WAL）：`runs`、`trades`、`portfolio_snapshots`、`quote_snapshots`、`daily_kline`、`index_kline`、`ashare_universe`、`ashare_industry`、`ashare_index_constituents`，以及擂台的 `arena_participants` / `arena_posts` / `arena_claims` / `arena_orders` / `arena_equity`。
- 炒股擂台是只读成绩，不是第三本实盘账。锁单不读价格，结算只吃已经入库的日 K。规则和 Grok 参赛方式见 `docs/ARENA.md`。
- `runs.symbols`、`metrics_json`、`positions_json`、`raw_json` 为 JSON 文本。
- 回测结果 JSON：`trades[]`（含 FIFO 计算的 `pnl`）、`equity_curve[]`、`final_equity`、`total_commission`、`total_return`、`metrics`、`strategy`、`symbol`、`role`、`market`、`start`、`end`。

## 指标约定

- `calculate_metrics`：默认 252 交易日年化，intraday 由调用方传 `periods_per_year`（5m = 252×78）；无风险利率 2%；夏普 / 回撤 / 胜率 / 盈亏比。
- `compute_trade_pnl`：FIFO 配对卖单与最早买单，卖单带 `pnl` / `pnl_per_share`。
- `indicators` 另提供 `volume_zscore` / `is_breakout` / `whale_flag`：跟庄量价代理（放量 z≥2 + 20 日收盘新高），ashare-paper 观察用——是价量趋势代理，不是大单/龙虎榜数据。
