# insights

存放专题研究报告、评估结论和支撑数据。每个报告一个 Markdown 文件，数据与图表放在子目录。

## 目录约定

```
insights/
├── YYYY-MM-DD-<topic>.md      # 报告正文
├── data/                      # 报告用的小型聚合 CSV（可提交）
├── attachments/               # 图表 PNG（可提交）
├── scripts/                   # 复现脚本
└── README.md
```

原始抓取缓存、完整 PDF、全市场明细放在 `projects/whaletrail/results/insights/`（被 `.gitignore` 忽略），不提交。

## 报告索引

| 日期 | 报告 | 主题 |
|---|---|---|
| 2026-11-25 | [A股上市公司数据监测制造业区域转移](2026-11-25-ashare-manufacturing-regional-shift.md) | 数据盘点、可行性评估、2015–2025 省份份额与昆山/苏州测试 |
| 2026-11-25 | [WD 三家核心客户深度：立讯精密、蓝思科技、中际旭创](2026-11-25-wd-customers-luxshare-lens-innolight.md) | 客户财务、经营、产能迁移、人力成本与立讯/立臻关系 |

## 复现脚本

| 脚本 | 作用 |
|---|---|
| `insights/scripts/ashare-regional-financials.py` | 东财年度财务抓取；省份/区域份额、集中度、中位数、江苏/苏州/昆山 |
| `insights/scripts/ashare-regional-disclosure.py` | 分地区主营构成披露粒度测试 |
| `insights/scripts/ashare-regional-text.py` | 公告关键词、设立子公司事件、年报文本抽样 |
| `insights/scripts/plot-regional-shift.py` | 区域转移报告图表 |
| `insights/scripts/wd-customers-deep-dive.py` | 立讯/蓝思/旭创财务、主营构成、客户集中度、产能与人力成本 |
| `insights/scripts/plot-wd-customers.py` | 客户报告图表 |

运行环境与命令见每份报告的“复现”一节。数据抓取在 Mac mini 上执行，读取 `projects/whaletrail/results/whaletrail.db`。
