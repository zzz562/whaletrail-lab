# Environment — 机器与运行环境

> 本文档回答"某个任务该在哪台机器、用什么命令跑"。代码逻辑见 ARCHITECTURE.md，业务边界见 SCOPE.md。

## 拓扑

| 机器 | 角色 | 路径 | 关键能力 |
|------|------|------|----------|
| Mac mini | 唯一开发机/源码唯一来源 + 运行/部署 | `~/Projects/whaletrail-lab` | 写代码、git push、venv、BoostNet 代理、Ollama、OpenClaw、cron/launchd。Thunderbolt IP 会变，SSH 不稳时用 `macmini-remote` |
| MacBook | 观察者/只读 | `~/github_code/whaletrail-lab` | git pull 后人工查看代码；无 Telegram/OpenClaw/cron |
| VPS | 公网跳板 | — | OpenClaw 公网入口、SSH 反向隧道 |

## 服务与端口

| 服务 | 主机 | 端口 | MacBook 访问 |
|------|------|------|--------------|
| WhaleTrail 看板（生产） | Mac mini | 8766 | 公网 `http://139.224.244.214/`（VPS nginx `:80` → 反向隧道） |
| WhaleTrail 看板（预发） | Mac mini | 8768 | 公网 `http://139.224.244.214/stage/`（nginx 把 `/stage/` 转到隧道 `8768`）。跑 lab 工作区，改代码不重启生产 |
| OpenClaw Gateway | Mac mini | 18789 | `http://localhost:18789/health` |
| Ollama | Mac mini | 11434 | `http://localhost:11434/api/tags` |
| BoostNet 代理 | Mac mini | 7892 | 脚本默认 `HTTPS_PROXY` |

## 公网入口（看板）

看板经「Mac mini 反向隧道 + VPS nginx」对外提供，隧道与 nginx 均由常驻进程托管（launchd `com.zeph.reverse-tunnel` / systemd `nginx`），MacBook 无需再起转发。

```bash
open http://139.224.244.214/               # 生产
open http://139.224.244.214/stage/        # 预发
curl -s http://139.224.244.214/_stcore/health
curl -s http://139.224.244.214/stage/_stcore/health
```

链路：VPS nginx（websocket 代理）→ VPS 本机反向隧道 → Mac mini streamlit。阿里云安全组只放了 22 和 80，所以预发挂在 `/stage/`，不另开端口。

| 公网 | VPS nginx | 隧道 | mini |
|------|-----------|------|------|
| `:80` `/` | `127.0.0.1:8766` | `-R 127.0.0.1:8766:localhost:8766` | 生产 `:8766`，代码在 `~/Projects/whaletrail-prod` |
| `:80` `/stage/` | `127.0.0.1:8768/stage/` | `-R 127.0.0.1:8768:localhost:8768` | 预发 `:8768`，`baseUrlPath=stage`，代码在 `~/Projects/whaletrail-lab` |

端口转发（MacBook 上执行）：

```bash
ssh -L 8766:localhost:8766 -L 18789:localhost:18789 -L 11434:localhost:11434 macmini
```

## 代理

脚本访问 Yahoo / X / DeepSeek 需要代理，默认 `http://127.0.0.1:7892`（Mac mini 的 BoostNet）。

- `run-backtest.py`、`paper-live.py`、`sentiment.py`：读 `HTTPS_PROXY`，未设则回落到 7892。
- `daily-report.sh`：先探测 7892 可用，不可用则直连。

**注意：`7892` / `11434` / `18789` 目前多为 `127.0.0.1` 硬编码，指向 Mac mini 本地。** 在 MacBook 上运行时，必须先建立上面的端口转发，否则会连到 MacBook 自己的 localhost。

## 密钥与凭证

| 凭证 | 变量 | 存放位置 |
|------|------|----------|
| Telegram Bot | `TG_BOT_TOKEN` | `~/.config/whaletrail/telegram.env`（600，cron 告警读它）；副本在 `~/Library/LaunchAgents/ai.whaletrail-live.plist` |
| Telegram Chat | `TG_CHAT_ID` | 同上，默认 `5102138680` |
| X/Twitter | `TWITTER_BEARER_TOKEN` | `sentiment.py` 内置默认值 |
| DeepSeek | `DEEPSEEK_API_KEY` | 环境变量，或 `~/.openclaw/service-env/ai.openclaw.gateway.env` |
| Ollama | 无密钥 | 本地 `http://127.0.0.1:11434`，模型 `qwen3:4b` |

## 运行矩阵

| 脚本 | 用途 | 运行机 | 依赖 |
|------|------|--------|------|
| `scripts/run-backtest.py` | 回测 | Mac mini（主）；MacBook 需 venv+代理 | yfinance、venv、代理 |
| `scripts/analyze.py` | 回测结果格式化 | 任意（本地读 results） | venv |
| `scripts/daily-report.sh` | 日报串联 | Mac mini（cron） | venv、代理 |
| `scripts/paper-live.py` | 实时扫描（非交易时段自动跳过）；Telegram 推送已停用（`WT_TG_PUSH=0`），仍写 `results/paper_live_state.json` 供看板黄金 paper 页 | Mac mini（launchd） | yfinance、代理 |
| `scripts/sentiment.py` | X 情绪扫描 | Mac mini（cron） | X token、DeepSeek/Ollama、代理 |
| `scripts/fetch-tvscreener-watchlist.py` | TradingView watchlist 快照 | Mac mini（cron/手动） | 直连 TV，无需代理 |
| `scripts/ashare-paper.py` | A股低频率 paper（快照积累→日线→信号；交易日历+时段门禁） | Mac mini（cron/手动） | venv、tvscreener、SQLite、直连 SZSE（无需代理） |
| `scripts/fetch-ashare.py` | A股多源取数 runner：`--phase fast`（东财全市场快照，15:10）/ `extras`（baostock 权威扩展字段+指数+静态，17:45）/ `fallback`（20:00 兜底）/ `verify`（15:35 体检）；读 `config/ashare_sources.yaml`，各阶段状态写 `results/fetch-status.json` | Mac mini（cron 工作日 15:10/15:35/17:45/20:00；手动亦可） | venv、requests+PySocks、baostock、直连或 VPS SOCKS |
| `scripts/ashare-fetch-status.py` | A股取数状态探针：`--json` 输出最近 3 个交易日覆盖率 + 各阶段最后结果 + 是否健康，退出码 0/1 | Mac mini（手动 / Grok bot 调用） | venv、SQLite、SZSE 日历 |
| `scripts/fetch-baostock-universe.py` | A股全市场日 K（OHLCV+turn/ST/PE/PB）+ 证监会行业分类 + 指数成分 + 基准指数日 K；单查询超时 + 静态快照批量超时 + 整轮预算 + 并发锁 + 失败 Telegram 告警 | Mac mini（被 `fetch-ashare.py --phase extras/fallback` 调用；手动亦可） | venv、baostock、直连（无需代理） |
| `scripts/check-ashare-data.py` | A股数据完整性体检（最近 3 个交易日的日线覆盖率 + 基准指数）；`--daily` 时自己也推一条入库心跳 | Mac mini（手动；被每日状态调用） | venv、SQLite、SZSE 日历、`TG_BOT_TOKEN` |
| `scripts/daily-status.py` | 每日数据状态汇总（A股判定 + 配置表 + 黄金日线天数 + 快照 + 常驻服务 + 最近班次结果）→ Telegram | Mac mini（cron 工作日 21:45） | venv、SQLite、launchctl、`TG_BOT_TOKEN` |
| `scripts/fetch-board-members.py` | 板块/指数配置表（成分 + 权重）→ `board_members`：东财概念/行业/地域/其他 + 中证 7 条 + 国证 4 条指数 | Mac mini（cron 每周六 09:00；手动亦可） | venv、xlrd、直连（绕开系统代理，无需代理） |
| `scripts/similar-screen.py` | 相似选股 CLI（页面同一条 `screen_similar`：DTW 批量召回 + 七组特征距离；默认均衡、只看主板；`--keep-boards` / `--include-st` 关筛；`--demo yuandong\|chaosheng\|jingda`） | Mac mini（手动） | venv、SQLite `daily_kline` |
| `scripts/ashare-similar.py` | 旧的相似选股 CLI（K 召回 + 量/筹重排，`retrieve_rank`；页面已不走这条） | Mac mini（手动） | venv、SQLite `daily_kline` |
| `scripts/seed-ashare-history.py` | A股日线历史种子 | Mac mini（手动） | venv、tvdatafeed、代理 |
| `scripts/watchlist-report.py` | watchlist Markdown 报表 | 任意（本地读 SQLite） | venv |
| `scripts/dashboard.py` | Streamlit 看板。生产 launchd `ai.whaletrail-dashboard`（worktree，`:8766`）；预发 `ai.whaletrail-dashboard-stage`（lab，`:8768`）。擂台页 `?page=arena` | Mac mini | venv、`WT_DATA_ROOT`（生产指向 lab 的 `results/`） |
| `scripts/arena-lock.py` | 把 inbox JSON 锁成擂台订单。09:25 前锁定才算当日开盘；名册外的合格喊单会入赛，在赛上限 100 | Mac mini（Grok bot，交易日 09:10 与 15:40） | venv、SQLite、名册 YAML、深交所日历 |
| `scripts/arena-settle.py` | 用已入库日 K 给擂台成交、止损和记账 | Mac mini（Grok bot，日 K 健康之后） | venv、SQLite `daily_kline` + `index_kline` |
| `scripts/arena-status.py` | 打印擂台名次。`--json` 给 bot | Mac mini / 本地 | venv、SQLite |
| `scripts/arena-mark-deleted.py` | 给已归档帖子打上删除时间，不动成交 | Mac mini（Grok bot） | venv、SQLite |
| `scripts/fetch-minute.py` | A股全市场 10 分钟 K：盘中批量快照聚合 + 收盘 kline 校准 + 5 日 prune | Mac mini（launchd `ai.whaletrail-minute`，KeepAlive） | venv、新浪直连（绕开系统代理）、SQLite `minute_kline` |
| `scripts/gold-fetch-intraday.py` | PAXGUSDT 5m→10m：backfill 或 loop 每 10 分钟更新，保留 365 天 | Mac mini（launchd `ai.whaletrail-gold-intraday`，KeepAlive） | venv、`data-api.binance.vision`、代理 7892、SQLite `gold_5m_kline`/`gold_10m_kline` |
| `scripts/gold-fetch-daily.py` / `gold-fetch-cot.py` / `gold-fetch-etf.py` | 黄金日线（yfinance 2006 起）/ CFTC COT / GLD ETF 持仓 回补 | Mac mini（cron/手动） | venv、yfinance、CFTC Socrata、SPDR XLSX、openpyxl |
| `scripts/gold-paper.py` | 24/7 paper：10 个 trader、每个 $100k、单边 0.5%，5m 已完成 bar 信号 → 下一根开盘成交 | Mac mini（launchd `ai.whaletrail-gold-paper`，KeepAlive，每 5 分钟） | venv、SQLite `gold_paper_fills`/`gold_paper_equity`、`results/gold_paper_state.json`、`results/gold-paper-status.json` |
| `scripts/gold-news.py` / `gold-snapshot.py` | 黄金资讯 RSS 关键词 / 确定性黄金快照（bot 探针） | Mac mini（cron/手动） | venv、investing.com RSS、`results/gold_news.json`、`config/gold_events.yaml` |

## venv（MacBook 本地需要时）

```bash
cd ~/github_code/whaletrail-lab/projects/whaletrail
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

MacBook 当前没有 `.venv`；本地跑回测前先建 venv，并确保 7892 代理可用（或经隧道连 Mac mini）。

## 配置项（环境变量）

| 变量 | 默认值 | 用途 |
|------|--------|------|
| `WT_PROXY_URL` | `http://127.0.0.1:7892` | 代理（优先于 `HTTPS_PROXY`） |
| `WT_OLLAMA_URL` | `http://127.0.0.1:11434/api/generate` | Ollama 打分端点 |
| `WT_OPENCLAW_ENV_FILE` | `~/.openclaw/service-env/ai.openclaw.gateway.env` | DeepSeek 密钥文件 |
| `HTTPS_PROXY` | — | 标准代理变量，`WT_PROXY_URL` 未设时生效 |

MacBook 本地跑脚本时，先建端口转发（默认值即可用），或设 `WT_*` 指向其它位置。

## 已知耦合

- 默认地址仍指向 Mac mini 本地（`127.0.0.1:7892`、`127.0.0.1:11434`、`~/.openclaw/...`）。MacBook 迭代需建立端口转发，或用 `WT_*` 环境变量覆盖。
