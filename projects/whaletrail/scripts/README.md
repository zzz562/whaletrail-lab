# Scripts

| 脚本 | 用途 | 调用方式 |
|------|------|----------|
| `run-backtest.py` | 回测入口，策略+标的+日期+本金 | CLI / cron |
| `paper-live.py` | 实时多策略扫描 + Telegram 推送 | launchd 守护 (`tick` / `loop`) |
| `daily-report.sh` | 日报：回测 → 摘要 → stdout | cron / 手动 |
| `analyze.py` | 回测结果格式化（日报子模块） | 被 daily-report.sh 调用 |
| `dashboard.py` | Streamlit 看板（暗色终端风）。`/` 为相似选股；擂台 `?page=arena` | 生产 launchd `ai.whaletrail-dashboard`（`:8766`）；预发 `ai.whaletrail-dashboard-stage`（`:8768`）。设计见 `docs/DASHBOARD.md` |
| `arena-lock.py` / `arena-settle.py` / `arena-status.py` / `arena-mark-deleted.py` | 炒股擂台：锁单、日 K 结算、名次、删帖打标 | 手动或 Grok bot。规则见 `docs/ARENA.md` |
| `sentiment.py` | X/Twitter KOL 情绪扫描 → Ollama 打分 | cron |
| `fetch-tvscreener-watchlist.py` | TradingView scanner 快照拉取 | cron / 手动 |
| `fetch-baostock-universe.py` | A股全市场日 K + 申万一级 + 指数成分（baostock，Mac mini 直连） | 手动；加列后首次自动补旧 bar |
| `fetch-minute.py` | A股全市场 10 分钟 K：盘中批量快照聚合 + 收盘 kline 校准 + 5 日 prune | launchd `ai.whaletrail-minute`（KeepAlive）；手动 `eod` 可补跑 |
| `ashare-paper.py` | A股低频率 paper（快照积累→日线→SMA 信号） | cron / 手动 |
| `seed-ashare-history.py` | A股日线历史种子（tvdatafeed → quote_snapshots） | 手动 |
| `watchlist-report.py` | SQLite → Markdown watchlist 报表 | cron / 手动 |
| `ashare-similar.py` | 全市场相似选股 CLI（模板窗 vs 候选最近窗，K 召回 + 量/筹重排，读 `daily_kline`；`--start/--end` 选历史模板窗） | 手动；Mac mini |
| `check-similar-parity.py` | 相似选股一致性自检：同窗下看板页与 `ashare-similar.py` 排名必须逐只一致 | 手动；Mac mini |

策略注册表见 `whaletrail/strategy/registry.py`。
