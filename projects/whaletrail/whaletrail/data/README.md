# Data Layer

| 模块 | 说明 |
|------|------|
| `base.py` | `DataSource` 抽象基类 |
| `yfinance_source.py` | Yahoo Finance 日线 + Parquet 缓存 |
| `baostock_source.py` | A股全市场日 K（OHLCV + turn/ST/PE/PB）+ 证券基本资料 + 证监会行业分类（83 大类，非申万）+ 指数成分 + 基准指数日 K（`index_kline`，8 条）；失败查询记入 `BaostockSource.failures` 供调用方计数告警 |
| `tvscreener_source.py` | TradingView Scanner HTTP 端点（用于 watchlist 快照） |
| `sina_minute_source.py` | 新浪 A股 10 分钟源：`hq.sinajs.cn` 批量快照（800 只/请求）+ `CN_MarketDataService.getKLineData` 分钟 kline（scale=10）；直连、不走系统代理。不实现 `DataSource.get_daily`，供 `fetch-minute.py` 用 |
| `watchlist.py` | YAML/JSON 关注列表加载 |
| `cache.py` | Parquet 本地缓存（append/upsert） |
| `symbols.py` | 标的解析与校验（禁止 A 股/港股） |

除 `sina_minute_source.py`（分钟线专用，不走日线协议）外，所有数据源都实现 `DataSource.get_daily(symbol, start, end) -> DataFrame`。
