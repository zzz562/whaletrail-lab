# WhaleTrail Scope — 基建定界

> 更新：2026-09-29

## 一句话

**低频率 paper trading：黄金主线，美股指数辅助对冲，A 股 watchlist 观察并逐步纳入低频率 paper；不做高频。**

## In scope

| 层级 | 内容 |
|------|------|
| 主资产 | 黄金：`GLD`（首选）、可选 `IAU`/`GC=F`/`SLV` |
| 辅资产 | 美股指数/个股：`SPY`、`QQQ`、`AAPL` 等 |
| A股（低频率） | tvscreener 快照积累；watchlist 观察为主，逐步纳入低频率 paper |
| 数据 | 日线 OHLCV（yfinance + Parquet 缓存）+ tvscreener 快照 |
| 引擎 | 事件驱动回测、模拟佣金（美股风格） |
| 策略 | gold_sma 为主；bollinger/turtle/momentum/ma_cross 对照 |
| 交付 | CLI、Streamlit 看板（`docs/DASHBOARD.md`）、Telegram 日报 cron |

## Out of scope

- 港股（暂不纳入）
- 分钟级交易 / tick / 高频（全市场 10 分钟只读观察层见决策 35，5 日保留，不据此交易）
- 实盘下单（暂无交易账号）
- LEAN / Docker / 东方财富爬虫

## 数据流（定稿）

```
yfinance ──► ParquetCache ──► Backtester ──► results/*.json
                                      │
                                      ├── dashboard.py 生产 :8766 / 预发 :8768
                                      └── daily-report → Ollama → Telegram
```

## 默认参数

| 项 | 默认 |
|----|------|
| 主标的 | `GLD` |
| 主策略 | `gold_sma` |
| 对冲对照 | `SPY` / `QQQ` |
| 回测区间 | 2018-01-01 → 近端 |
| 初始资金 | 100_000 USD |
| 佣金 | 5 bps，无最低 5 元 |

## 决策记录

1. 放弃 A股：akshare/东财不稳定，且策略重心不在 A股。
2. 放弃港股：同上，减少分叉。
3. 黄金用 `GLD` 而非 `GC=F`：ETF 连续日线更稳，paper 更友好。
4. 美股保留：作为对冲与相对强弱，不是主战场。
5. A 股纳入低频率 paper trading 目标（2026-08-13）：数据走 tvscreener 快照积累成日线，不走 yfinance 历史回测；稳定性受限，不追求高频。
6. live paper 增加交易时段检查（2026-08-17）：`paper-live.py`（美股）与 `ashare-paper.py`（A股）此前不检查营业时间，周末也会扫描并更新 paper 仓位。现由 `whaletrail/engine/session.py` 统一门禁：美股 Mon–Fri 09:30–16:00 ET + K 线当日新鲜度兜底（覆盖节假日）；A股交易日+时段窗口。
7. A股节假日走深交所官方日历（2026-08-17）：周末排除无法覆盖十一/春节等长假。`ashare-paper.py` 交易日判断改用深交所官方接口 `whaletrail/data/trading_calendar.py`（含调休），缓存 `data_cache/trading_calendar_cn.txt`、按月增量拉取；未公告月份与断网时回退周一~五判断。美股已由 paper-live 的 K 线新鲜度兜底，无需日历。
8. ~~Live 信号统一为已收盘日线~~（2026-08-18，已被决策 13 推翻）：曾把 paper-live 改成日线信号、按当日开盘价记账。
9. 回测数据加价格量纲门禁（2026-08-18）：发现 GLD 回测结果的价格是 GC=F 量级（2018 年 $1227–1340，真实 GLD 为 $113–131），缓存张冠李戴。`whaletrail/data/cache.py` 按 symbol 校验中位价区间（`PRICE_BOUNDS`），读写双向拦截；`scripts/verify-cache.py` 在 Mac mini 审计存量缓存并可用 `--drop-invalid` 清理。
10. A 股 paper 补交易规则与成本（2026-08-18）：信号=昨收、成交=今收（消除"信号价即成交价"的前视）；佣金万2.5（¥5 底）+ 卖出印花税 0.05% + 单边滑点 0.1%；涨跌停封板无法成交、挂单顺延（创业板/科创板 20%，主板 10%）；T+1；整手 100 股、每笔名义 ¥5 万。代码：`scripts/ashare-paper.py`。
11. Live 簿记按 (symbol, strategy) 隔离 + 行情质检（2026-08-18）：多策略此前共用 `positions["GLD"]` 互相踩踏，gold_sma_v2 的 ATR 止损被污染。仓位/止损 key 统一为 `symbol|strategy`（`whaletrail/strategy/base.py position_key`），旧 state 加载时自动迁移。行情经 `validate_daily`（bar 数 / 非正价 / 单日 >25% 异动）+ 跨标的同价检测，不合格不出信号。代码：`scripts/paper-live.py`。
12. 参数稳健性用网格验证（2026-08-18）：SMA 20/50 是否过拟合，用 `scripts/param-sweep.py` 的 fast×slow 网格 + B&H 基准判断：邻域成片为高原则可信，孤峰则过拟合。默认区间 2011 起，把 2011–2015 黄金熊市纳入样本。sweep 结果不写入 runs 表。
13. Live 保持 5m/10m 盯盘，回测侧对齐 intradaily（2026-08-18，推翻决策 8）：日线化损失了盘内响应，改为让回测验证"正在跑的策略"。回测引擎改为按 bar 驱动、周期无感（`whaletrail/engine/backtester.py`，订单仍在下一根 bar 开盘成交，防前视不变）；`run-backtest.py`/`param-sweep.py` 支持 `--interval 5m|10m|15m|30m|1h`；intraday 数据走 `whaletrail/data/intraday.py`（yfinance 5m 上限 60 天，Parquet 缓存跨窗口累积；10m 由 5m 重采样）；metrics 年化按 bar 周期数折算。live 信号只用已完成 bar、按现价（≈下一根 bar 开盘）记账。注意：5m 参数（SMA20/50 等）本身未经优化，先用 param-sweep --interval 5m 体检再谈信任。
14. 5m live 面板降级为观察信号（2026-08-18）：`param-sweep --interval 5m` 全网格 0/35 跑赢 B&H、中位 Sharpe -1.24，5m 快速交叉无正期望、佣金磨损严重（40 日 $2.7k/10 万）。扫描与推送保留，但 Telegram/看板统一标记"🔎 观察（勿跟单）"（`paper-live.py OBSERVATION_ONLY`），不作为进场依据；找到 5m 正期望参数前不恢复 paper 跟单。日线层面另注：gold_sma 20/50 在 2011→今也跑输 B&H（+80.6% vs +193.8%，Sharpe 0.23 vs 0.38），其价值在压回撤（-16.6% vs -45.6%），参数稳健性不足（3/35 胜出且散点分布），是否继续作为主策略待复审。
15. 运行面诚实化（2026-08-31）：看板改 launchd `ai.whaletrail-dashboard`（重启自愈，不再手动 nohup）；`daily-report.sh` 结束日改为当天，并打印 GLD/SPY 买入持有对照（冻结的 `2026-08-12` 会让日报变成旧回测复印件）；`sentiment.py` 在 X API 全失败或 0 条新评分时不覆盖 `sentiment_latest.json`；`ashare-paper.py` 对缺 `qty` 的旧 LONG 按 ¥5 万名义补齐手数。代码：`scripts/daily-report.sh`、`scripts/sentiment.py`、`scripts/ashare-paper.py`、`scripts/ai.whaletrail-dashboard.plist`。
16. 不做大而全平台（2026-08-31）：产品形状收成两本薄账——黄金日线（GLD 策略 vs B&H vs SPY 对照 + 情绪天气）和 A 股 8 标的 15:30 paper。不扩市场、不扩到 100 KOL、不恢复 5m 跟单。`gold_sma` 是否替换仍按决策 14 的网格标准，不在这次改。
17. A股相似选股（DTW）+ baostock 全市场日线（2026-09-01）：移植 ValarmClub 的「找相似走势」到 WhaleTrail（`whaletrail/similarity.py`，纯 NumPy 重写，不引入 dtaidistance），看板新增「🔍 相似选股」页（`scripts/dashboard.py`）。数据源用 baostock（免费无 token、国内直连，非 akshare/东财，不推翻决策 1），全市场日线落 SQLite `daily_kline`（`whaletrail/data/baostock_source.py` + `scripts/fetch-baostock-universe.py`）。定位是**读线**：形态筛选 + 观察，不是交易信号、不扩交易范围（决策 16 的两本薄账不变），与 `whale_flag`（量价异常）叠加使用；tvscreener 快照路径（决策 5）继续承担 8 只 paper。详见 `notes/2026-09-01-ashare-similarity-dtw.md`。
18. 看板收成四页（2026-09-02）：Streamlit 是人看的只读 UI，侧栏仅 **Paper** / **相似选股** / **KOL 评测** / **跟庄复盘**。Telegram / OpenClaw 不走主路径（进程不停）。**跟庄 ≠ KOL**：跟庄只表示现有 watchlist 上的标签「观察 / 接近 / 触发」，用已收盘日 K，不是当日阴、不是左压，不与 KOL 混页；KOL 评测是 A 股荐股推文 vs 事后对照（18 账号冻结），文案不称跟庄。Paper 黄金账是 GLD `gold_sma` vs 买入持有 vs SPY；`gold_sma` 弱于 B&H，价值在压回撤；5m/live 仅观察；A 股 paper 是 15:30 日频。GLD / GC=F 只作监控/对照，须标「不是银行牌价 / 不是纸黄金账」。A 股阴线高低点用 baostock 复权日 K、仅 watchlist；tvscreener 是快照，不是已完成日线；交易日历 = 深交所官方。**仍未决（本次不改、不假装已定）：** 纸黄金独立 paper 的数据源与日切；`watchlist.yaml`；`yin-right.json`（不新建）。代码：`scripts/dashboard.py`、`docs/DASHBOARD.md`。
19. 看板收成五页（2026-09-03）：主区 `st.tabs`（非侧栏）名字严格为 **黄金 Paper** / **A股 Paper** / **相似选股** / **KOL 评测** / **跟庄复盘**；同一 URL，不按 UA 分端。黄金账 = GLD 日线 `gold_sma` vs 买入持有 vs SPY；金价对照 = GC=F 日线。两份 yfinance Parquet 不得混用，禁止把 GC=F 价格写入 GLD 缓存。黄金两列日历 = 美股交易日，不是北京银行日切，不是深交所。A股 Paper = 仅 15:30 paper 账（tvscreener 快照 + 深交所日历）。「观察 / 接近 / 触发」只留在跟庄复盘（baostock 复权日 K、仅现有 watchlist）。纸黄金 / AU9999 本轮无源、不上板、不冒充。GLD / GC=F 文案须标「不是银行牌价 / 不是境内可玩」。**仍未决（不假装已定）：** 纸黄金独立 paper 的数据源与日切；`watchlist.yaml`；`yin-right.json`（不新建）。代码：`scripts/dashboard.py`、`docs/DASHBOARD.md`。
20. baostock 日 K 加列 + 静态快照（2026-09-16）：相似选股仍走 baostock，不接东财/akshare/Tushare。`daily_kline` 在 OHLCV/amount 之外补 `turn`（换手）、`tradestatus`、`pct_chg`、`is_st`、`pe_ttm`、`pb_mrq`，供后续量柱/筹码（本地用 OHLC+turn 算）/ST·估值过滤；同脚本落 `ashare_universe`（上市日/退市/状态）、`ashare_industry`（**仅申万一级**，无概念板块）、`ashare_index_constituents`（上证50/沪深300/中证500）。季频财务、前复权第二套日 K、概念/龙虎榜本次不拉。旧行 `tradestatus IS NULL` 视为缺字段，拉取脚本自动从缺口日重拉（`--skip-refill` 可关）。代码：`whaletrail/data/baostock_source.py`、`whaletrail/storage/schema.py`、`scripts/fetch-baostock-universe.py`。详见 `notes/2026-09-16-baostock-kline-extras.md`。
21. 相似选股三通道拟合（2026-09-16）：K 线 DTW + 换手对齐 L1 + 窗口内本地 CYQ（Wasserstein）按全市场分位加权，默认 0.50/0.30/0.20，看板可调；缺换手则关掉筹码通道。量不用无约束 DTW（会把不同日的放量尖峰拉成一样）。仍是读线观察，不扩可交易名单，不拉东财筹码、不复权第二套日 K、不落筹码表。代码：`whaletrail/chips.py`、`whaletrail/similarity.py`（`rank_multi`）、`scripts/dashboard.py`、`scripts/ashare-similar.py`。详见 `notes/2026-09-16-similarity-volume-chip.md`。
22. 相似选股改召回–重排（2026-09-16）：不再三通道直接加权。全市场只按 K 线 DTW 召回（默认 80），再在召回池内按换手 L1 + 筹码 EMD 分位重排（默认量 0.60 / 筹 0.40）。K 线不像的票进不了结果，避免茅台因筹码形状混进紫金邻居。看板对照改为点选一只，不再 Top5 三张通铺。代码：`retrieve_rank`。仍观察、不扩名单。
23. 精排默认按远东×斯迪克标定（2026-09-16）：正向案例 `sh.600869` 远东股份 vs `sz.300806` 斯迪克（2026-02-25–08-26）。K 线 DTW 第 55、换手 L1 在召回池偏弱、筹码 EMD 前 16%。量 0.60/筹 0.40 精排第 35；改为筹 0.65/量 0.35 进前 20。默认精排偏筹码，看板提供偏筹码/均衡/偏换手三档。表增列收盘相关。代码：`DEFAULT_RANK_WEIGHTS`、`RANK_PRESETS`。
24. 相似选股候选股改看最近窗（2026-09-17，修正 a98d70c 的「同一日期窗」）：圈定日期此前同时切模板和全市场，于是问的是「2025-12~2026-05 谁长得像超声电子」，与「现在谁长得像它大涨前」无关。实测 `sz.000823` 2025-12-02～2026-05-21（111 根）那次：把候选换成各自最近 111 根后，原榜前 20 掉到 86~5070 名（5188 只），榜面全换；用最近窗重算的榜（金发拉比/昭衍新药/飞龙股份…）与看板重跑一致。现约定：**标记窗口只取模板**（demo 波形/筹码），**候选取各自最近 N 根**（N=模板根数，尾部=各自最新交易日），入池门槛改为「最近序列 ≥ 85% N」——此前要求模板窗内满 bar，大涨后才上市的票被整批丢掉，现在能进池。看板文案、1v1 对照标题、`logs/similar-scan.log` 新增 `cand_end` 同步。代码：`whaletrail/similarity.py`（`build_scan_pool`/`slice_by_dates`/`tail_bars`）、`scripts/dashboard.py`。CLI `scripts/ashare-similar.py` 走同一个 `build_scan_pool`：`--start/--end` 给历史模板窗，不给时取参考股最近 `--window` 根；老窗口同样只为参考股深取历史。两入口同窗实测排名逐只一致（`scripts/check-similar-parity.py` 可复跑）。定位不变：读线观察，不扩可交易名单。

26. 板块/指数「配置表」入库（2026-09-30）：新增 `board_members` 快照表（`board_id/board_type/board_name/code/name/weight/vendor_date/source/snapshot_date`），只存**成分与权重**；板块与指数的点位、轮动一律用 `daily_kline` 本地计算（沿用 `sector-rotation.py` 口径），不依赖任何一家的板块指数点位。三源：东财 `datacenter-web` 报表 `RPT_BOARD_CONSTITUENT`（概念 400 + 行业 496 + 地域 31 + 其他 104，共 1,031 个板块 / 9.4 万条成分，无权重）、中证指数公司官方 closeweight xls（7 条指数，**权重完整**，实测 + 本地日线复算 15 个交易日平均误差 0.02–0.03pp）、国证/深证信息 sample-detail xls（4 条指数，成分完整但**权重仅前 10 名**，不可用于复算）。脚本 `scripts/fetch-board-members.py`，crontab 每周六 09:00；新增依赖 `xlrd`。运作细节：东财 `push2/api/qt/clist/get`（akshare 所用）按源 IP 限流（VPS 正常、家宽被丢），故改走 datacenter 报表；三源均国内站点，脚本直连并绕开系统代理；北交所成员（`bj.`）入库但 `daily_kline` 只有 sh/sz，聚合时自动脱落（概念板块约 3.6%）。此条把决策 20 的「不接东财/akshare/Tushare」窄化为：**仅配置表可接东财，日线仍只走 baostock（+ TradingView scanner 作当日兜底，见待定决策）**。本次只建数据底座，不做轮动产品。

25. 板块轮动数据底座（2026-09-18）：补基准指数日 K——新表 `index_kline` 存 8 条基准（上证指数/深证成指/创业板指/上证50/沪深300/中证500/中证1000/国证2000）日线（baostock 无科创50/中证全指，实测返回空），随 `scripts/fetch-baostock-universe.py` 一并增量；同时新增系统 crontab 工作日 16:30/20:00 两班例行抓取（此前 baostock 拉数全靠手动）。行业口径订正：`ashare_industry` 实为**证监会行业分类**（83 大类，baostock `query_stock_industry` 返回值），非此前注释所称申万一级；相关注释/文案同步修正。仅数据补数，不新产品。
26. 看板默认相似选股，预发与生产分进程（2026-09-28）：公网 `/` 打开相似选股，顶栏分段按钮去掉。`?page=gold|ashare|similar|kol|genzhuang` 仍在同一地址打开对应页，页内没有去其他页的入口。生产跑 `~/Projects/whaletrail-prod`（同一仓库的 worktree，停在已发布 SHA，`server.fileWatcherType=none`，`:8766`，nginx `:80`）。预发跑 `~/Projects/whaletrail-lab`（`:8768`，`baseUrlPath=stage`，公网 `/stage/`）。两进程读 lab 的 `results/` 与 `whaletrail.db`（`WT_DATA_ROOT`）。预发扫描日志 `logs/similar-scan.stage.log`。Git 仍只有 `main`；`prod` 只是指向已发布提交的书签，不在上面开发。代码：`scripts/dashboard.py`、`scripts/ai.whaletrail-dashboard.plist`、`scripts/ai.whaletrail-dashboard-stage.plist`。
27. 相似选股预发改为特征距离（2026-09-29）：召回仍是收盘 DTW，默认池 500。池内不再用整段换手 L1 + 筹码 EMD 分位，改为到模板的分组距离：筹码（末日 / 该股自己的 A 峰日 / 谷日的峰数、离散、偏度、收盘下方面积）、做盘痕迹（跌幅、速度、连阴、修复）、量（相对此前放量峰、20 日均量、换手）、箱体（宽度、Choppiness、效率比、箱内位置）、末端确认（日收益、收盘在当日高低的位置）、均线（相对 MA7/30/55/120；四条均线都在价格上方是组内的一个数，不是剔除条件）。缺一项就跳过该项，不做硬与。A 峰只说明这只股票此前有过急跌痕迹，不跟模板对齐日历。三档权重偏筹码 / 均衡 / 偏确认是起点，不是标定。旧 `retrieve_rank` 与 `scripts/ashare-similar.py` 保留。新入口 `screen_similar`（`whaletrail/screen.py`）和 `scripts/similar-screen.py`。册子 `docs/SIMILAR_DEMOS.md`。最新交易日若只到了全市场的八成以下，进打分前丢掉。仍是观察，不扩两本账，不拉概念板块，这一版只上预发。

28. 相似选股表上增加背景，不进排序（2026-09-29）：候选窗口最后一天相对上证、相对该股证监会行业（等权，停牌和 ST 除外）记顺涨/顺跌/逆涨/逆跌/平/独立/未跟；涨跌不到 0.1 个百分点视为没动。属性按代码分沪主板、深主板、创业板、科创板、北交所。流通市值由收盘、成交量和换手推出来（库里没有总市值），分档：30 亿以下偏小，30–100 亿合适，100–300 亿偏大，300–1000 亿大，1000 亿及以上超大。这几列和 1v1 点评不进入 `screen_similar` 的分数。点评顺序固定为波形、近期走势、阳线与放量、均线、筹码、当天顺逆，最后一句才判断近期有没有沿蓝本那段走出来的可能；体量写在这句里，顺逆只陈述。科创50仍不在库里。仍是观察，不扩两本账。代码：`whaletrail/context.py`、`scripts/dashboard.py`、`scripts/similar-screen.py`。话术见 `docs/SIMILAR_DEMOS.md`。
29. 相似选股默认档改为均衡（2026-09-30）：跟公网页面一致。`scripts/similar-screen.py` 不传 `--preset`、`screen_similar` 不传 weights，都用均衡（筹码 0.30、做盘 0.20、量 0.20、箱体 0.15、末端 0.10、均线 0.05）。偏筹码和偏确认还在，要写明才用。旧 `scripts/ashare-similar.py` 的量筹精排默认不动。册子里已印出的榜仍是 2026-09-28 偏筹码的结果。仍是观察。代码：`whaletrail/screen.py`、`scripts/similar-screen.py`、`docs/SIMILAR_DEMOS.md`。

30. 相似选股限一年、召回提速（2026-10-13）：公网页面查「精达股份 2025-03-25 → 2026-10-13」召回为空，`logs/similar-scan.log` 记 `bars=375 eligible=1 top20=[]`。两个原因：取数窗口硬编码 420 个自然日（≈276 个交易日），而 `build_scan_pool` 要求每只候选至少有 `模板根数 × 0.85` 根（376 根模板 → 门槛 320 根），池里只剩精达自己、召回时又被剔除；以及 376 根模板的召回要 70 秒。现定三条。**一、模板跨自然日上限 365 天**（`SIMILAR_TEMPLATE_MAX_DAYS`），超了页面和 CLI 都直接拒绝并说明理由，不再静默空榜——候选一律取各自最近 N 根，区间越长越容易撞出巧合，这跟决策 24 的「标记窗口只取模板」是同一件事的两面。**二、取数窗口按模板跨度自适应**：`窗口 = max(120, 模板跨自然日 × 1.25 + 40)`，一年模板约 496 天。**三、召回 DTW 改批处理**：`dtw_distance` 由逐行双循环改为按反对角线整块 NumPy（同一算术，逐位相同），`dtw_distances_batch` 再把全市场候选压成一个矩阵一次算完，尾对齐与 min-max 顺序保持不变。实测 376 根 70s → 22s、一年模板（243 根）70s → 4.4s、远东 demo（123 根）8s → 1.6s，DTW 数值与逐行实现逐位一致（400 组随机对最大差 0.0）。`scripts/check-similar-parity.py` 仍 MATCH，34 个单测通过。定位不变：读线观察，不扩可交易名单。代码：`scripts/dashboard.py`（`_similar_window_days`、`_similarity_universe`、`page_similar`）、`whaletrail/similarity.py`（`dtw_distance`、`dtw_distances_batch`）、`whaletrail/screen.py`、`scripts/similar-screen.py`。

31. 相似选股把均线和近期趋势真正计入，默认只看主板（2026-10-15）：精达模板的第一名是汇隆新材 `sz.301057`，但它的末端方向和模板相反（末 5 日 −5.1% 对模板 +7.8%，末日只贴在 MA7 上 +0.4%），老权重里 `ma` 只有 0.05、末端方向根本不进分数。现定四条。**一、新增「近期趋势」组**（`trend`）：末 3 / 5 / 10 根涨幅、连续收阳根数、MA7 近五天的斜率；**二、`ma` 组加重**（0.05 → 均衡 0.13），并补 `all_above`。均衡权重改为 筹码 0.25 / 做盘 0.15 / 量 0.15 / 箱体 0.12 / 确认 0.08 / 趋势 0.12 / 均线 0.13，偏筹码与偏确认同步重排。**三、默认剔除科创板和创业板**（`DEFAULT_EXCLUDE_BOARDS`，`board_of` 判板，页面勾选框「只看主板」默认开启、CLI `--keep-boards` 关闭），全市场 5149 只里掉 1977 只、留 3172 只。**四、K 线图补 MA7/30/55/120 四条线**，模板预览和 1v1 两张图都画，均线用完整日线算完再切窗口，窗口第一根就有真 MA120。改后同一精达模板的榜首是英派斯 `sz.002899`（深主板，召回第 2，3 日 +1.3%、5 日 +1.0%、高于 MA7 +1.2% 与 MA55 +4.8%、低于 MA120 12.5%），汇隆新材因是创业板被默认剔掉。权重是从精达模板与候选池的实测差异定的（模板 ma7 +3.7% / ma30 +5.9%，池内中位 ma7 −1.2% / ma30 −2.6%），不是标定结果。仍是观察，不扩可交易名单。代码：`whaletrail/screen.py`（权重、`_GROUPS`、`_simple_return`、`_up_streak`、`_ma_slope`、`exclude_boards`）、`whaletrail/context.py`（`_short_trend_clause`）、`scripts/dashboard.py`（`_ma_frame`、`_render_kline_panel`、`_trend_accent`）、`scripts/similar-screen.py`。册子 `docs/SIMILAR_DEMOS.md`。

32. A股取数层多源化（2026-10-15）：日线从「只走 baostock」改为可配置的多源取数层。`config/ashare_sources.yaml` 是唯一配置入口；`scripts/fetch-ashare.py` 按阶段跑（fast/extras/fallback/verify），每阶段状态写 `results/fetch-status.json`；`scripts/ashare-fetch-status.py --json` 给 Grok bot 当运维探针。角色分工不做无脑回退、字段级权威：**fast**（cron 15:10）东财 `push2` 全市场快照（收盘后快照即当日 OHLCV），best-effort——实测 `push2`/`push2his` 按源 IP 限流（家宽与 VPS 都会被限，`clist` 每页上限 100 行），写多少算多少、失败不告警；**extras**（cron 17:45）baostock 权威补 `tradestatus/is_st/pe_ttm/pb_mrq` + 停牌行 + 8 条 `index_kline` + 静态快照，并给静态查询补上 3×`--query-timeout` 的 signal 超时（防半关闭连接挂死）；**fallback**（cron 20:00）同 extras 兜底；**verify**（cron 15:35）跑 `check-ashare-data.py` 体检。Tushare 免费档留位（`enabled: false`，需 token；整日批量最稳但免费档无换手）；tvscreener 仍只做实时快照。东财与 baostock 均为不复权，抽验 OHLC 一致（150 只 × 2 日，OHLC 零差异；turn/pct_chg 四舍五入到 2 位小数可忽略）。此条放宽决策 20/26 的「日线只走 baostock」，但 baostock 仍是扩展字段与指数的唯一权威，配置表仍可接东财不变。代码：`config/ashare_sources.yaml`、`whaletrail/data/sources_config.py`、`whaletrail/data/eastmoney_source.py`、`scripts/fetch-ashare.py`、`scripts/ashare-fetch-status.py`、`scripts/fetch-baostock-universe.py`。

33. 炒股擂台替换 KOL 评测和跟庄复盘（2026-10-19）：这两页删掉。新页 `?page=arena` 是一张只读的短线纸面成绩，不进黄金账，不进 A 股 paper，不发 Telegram。名册在 `config/arena_roster.yaml`（21 个 X 账号 + Grok），入赛日 2026-10-20，每人 10 万。规则写死在 `whaletrail/arena/`：09:25 前锁定的向前喊单按当日开盘买，09:25 之后的向前喊单顺延到下一开盘，一帖超过 3 只整帖作废，复盘和长名单不成交，T+1，预测分用下一交易日收盘，账户在可卖的第一天按 −6% 止损或收盘卖。原文存在 `arena_posts`。Grok 是同一套账上的参赛者，喊单文件 `grok:YYYY-MM-DD`，不是规则的作者。结算只用已完成的 `daily_kline` / `index_kline`。代码：`whaletrail/arena/`、`scripts/arena-lock.py`、`scripts/arena-settle.py`、`scripts/arena-status.py`、`scripts/arena-mark-deleted.py`、`scripts/dashboard.py`。操作说明：`docs/ARENA.md`。

34. 擂台新人入赛、满员与出局（2026-10-19）：名册外的账号交来 1 到 3 只对得上代码的向前喊单就入赛，领 10 万。同时在赛最多 100 人。空仓且净值低于 2 万出局（亏完）；空仓且连续 10 个交易日没新帖出局（停更）。出局不重置本金、不自动回来。09:25 之后的帖，含午休和盘中，只进下一交易日开盘，日 K 没有午盘价。运维由 Grok bot 定时跑，不走 OpenClaw。代码：`whaletrail/arena/ledger.py`、`whaletrail/arena/rules.py`。说明：`docs/ARENA.md`。

35. 全市场 10 分钟 K 线（盘中快照聚合 + 收盘校准，2026-10-29）：新增 `minute_kline` 表存全市场 10 分钟 bar，只留 5 个交易日，作「5 天分时走势」只读观察层，不扩交易名单、不做高频交易。两条路组合：**B 盘中**——交易时段每分钟用新浪批量快照 `hq.sinajs.cn`（800 只/请求，全天约 1,680 请求）采全市场，本地聚合 10 分钟 bar（高低为分钟采样近似、量为累计量差分）；**A 收盘**——15:00 后用新浪 `CN_MarketDataService.getKLineData` `scale=10` 全市场拉真 10 分钟 OHLCV 校准当天并补历史（5,224 请求/天，3 并发约 5 分钟），同日 prune 到 5 个交易日。腾讯分钟 K 线两机 SSL 重置不可用；东财 `klt=1` 限流只作兜底。调度 launchd `ai.whaletrail-minute`（KeepAlive）；状态写 `results/minute-status.json`；失败才推 Telegram。代码：`whaletrail/data/sina_minute_source.py`、`scripts/fetch-minute.py`、`whaletrail/storage/schema.py`、`whaletrail/storage/repository.py`。

36. 擂台提频次（2026-11-18）：账本实测每天只有 23–34/100 人活跃、人均 1.7 笔/天、持仓周期中位 1 天，瓶颈是活跃选手少，不是每日上限。两条小改：停更出局从连续 10 个交易日缩到 5 个交易日（清僵尸、腾名额给新人，当前只有 6 人停更 ≥5 天，波及小）；每人每天新买单上限 3 → 5 笔（给高产者空间，防刷的「同一代码同一天只留第一笔」「一帖超 3 只整帖作废」不变）。单笔名义仍 2 万、Grok 每单仍最多 3 只不变。代码：`whaletrail/arena/rules.py`（`STALE_TRADING_DAYS`、`DAILY_NEW_BUYS`）、`docs/ARENA.md`。

37. 放宽 bot 的 stance 识别偏好，多收 forward 喊单（2026-11-18）：实测帖子 stance 分布里 `ambiguous` 15,688 条、`forward` 只有 747 条，识别太保守导致可用喊单少。调整 bot 填 JSON 的判定偏好：只要帖子给出「对得上代码的票 + 方向」就标 `forward`，语气是疑问/对比/讽刺/转发/自嘲不影响；收评、龙虎榜、午评、盘中吹票里点名具体票并给方向也标 `forward`，不再一律 recap。`recap` 只给「没点名票」或「点了票但只复述涨跌」的帖；`ambiguous` 只给真的没票没方向的。底线不变：代码/票名仍必须对得上，暗语外号对不上全称的不猜，一帖超 3 只仍整帖标 list。只改 `docs/ARENA.md` 的 bot 提示词，不改 `arena-lock.py` 代码。

38. 下掉黄金 paper 与 A股 paper（2026-11-18）：用户决定不要这两本纸面账，看板只留 相似选股 / 板块指数 / 炒股擂台 / 盘中（10 分钟）。删除 `page_gold_paper`、`page_ashare_paper` 及其只读账本/live 面板，`PAGE_DEFS` 只保留四页，顶部改成「WhaleTrail 品牌 + 页内导航」同一行。删除黄金回测/live/情绪/A股 paper 脚本：`run-backtest.py`、`param-sweep.py`、`paper-live.py`、`sentiment.py`、`ashare-paper.py`、`gold_sma.py`、`gold_sma_v2.py`、`SENTIMENT_RUNBOOK.md`；下线 launchd `ai.whaletrail-live`。`daily-status.py` 去掉黄金日线、watchlist 快照、OpenClaw Gateway / live 服务检查。保留 `engine/`（通用回测引擎）、其余策略、`tvscreener_source.py`/`watchlist.py`（相似选股 fallback 依赖）暂不删。代码：`scripts/dashboard.py`、`scripts/daily-status.py`。

39. 重建黄金模块：24/7 观察 + 自动化 paper（2026-11-23）：推翻决策 38 的「下掉黄金」，重建为只读黄金中枢 + 10 个纯数学 trader。交易市场 = Binance `PAXGUSDT` 现货 5m（24/7，含周末），10m 只作看板 K 线；日线研究仍走 yfinance `GLD/GC=F/SLV/GDX/TLT/TIP/DX-Y.NYB/^VIX`（2006 起）。数据源：`data-api.binance.vision`（免 key）、CFTC COT disaggregated `72hh-3qpy`（088691，**2006-06-13 起，此前暂空**）、SPDR GLD archive XLSX。资讯零 LLM：investing.com RSS 关键词 + `config/gold_events.yaml` 本地事件日历。10 个 trader（sma/ema/macd/boll_break/boll_revert/rsi_revert/donchian/atr_mom/mom_ts/zscore_revert），每个 `$100,000`，单边成本 0.5%（对标银行纸黄金 3 元/克价差），信号用已完成 bar、下一根 bar 开盘成交。调度 launchd `ai.whaletrail-gold-intraday`（5m/10m 数据）与 `ai.whaletrail-gold-paper`（paper runner）。看板 `?page=gold`。代码：`whaletrail/data/binance_source.py`、`whaletrail/data/cot_source.py`、`whaletrail/data/gld_holdings_source.py`、`whaletrail/gold_dynamics.py`、`whaletrail/gold_traders.py`、`scripts/gold-fetch-intraday.py`、`scripts/gold-fetch-daily.py`、`scripts/gold-fetch-cot.py`、`scripts/gold-fetch-etf.py`、`scripts/gold-news.py`、`scripts/gold-snapshot.py`、`scripts/gold-backtest.py`、`scripts/gold-paper.py`。

40. 允许 Aurum bot 用 LLM 做日频基本面/消息面复盘，并据此小步调整黄金 paper trader 技术参数（2026-11-26）：交易 pipeline 本身仍零 LLM（信号/成交/记账/新鲜度均为确定性脚本）；bot 每天读确定性体检 + 公开可核对事实，形成判断后只改 `config/gold_traders.yaml` 的 `params`/`enabled`（1–2 个 trader、每个 1–2 个参数），改动必须写 YAML 注释并过 pytest 后 push + kickstart `ai.whaletrail-gold-paper`。每天默认要调整，只有数据异常/无法形成判断时才只监控并在报告中说明。决策 39 的「资讯零 LLM」指交易/资讯 pipeline；本条只允许 Aurum 的每日判断与调参这一处用 LLM，二者不冲突。

## 决策记录规范

- 每个重大决策写一条，带日期；一句话说清"定了什么、为什么、影响哪里"。
- 决策若由代码执行，注明代码位置（如 `whaletrail/engine/broker.py`），不要重复抄数字。
- 新会话改业务边界前，先读本节；改完同步更新。
