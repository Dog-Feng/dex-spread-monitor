# dex-spread-monitor · 跨所代币化股票永续标记价差监控

实时对比 **币安 Binance (USDⓈ-M) / Hyperliquid (HIP-3) / SoDEX** 三家**同一代币化股票永续合约**的**标记价格 (mark price)**,计算两两价差、留存历史、Web 仪表盘展示,并按阈值告警。右侧另附**全球重要指数**(纳指100 / 日经225 / 韩国综合 / BTC,真实指数来自 Yahoo Finance)。

> **只读监控,不做下单/套利执行。** mark ≠ 可成交价,本项目盯的是套利台常用的「跨所永续溢价」信号。

---

## 目录

- [功能特性](#功能特性)
- [架构与数据流](#架构与数据流)
- [项目结构](#项目结构)
- [数据源说明](#数据源说明)
- [部署与运行](#部署与运行)
- [配置说明 config.yaml](#配置说明-configyaml)
- [仪表盘说明](#仪表盘说明)
- [交易时间段](#交易时间段)
- [HTTP / WebSocket 接口](#http--websocket-接口)
- [测试](#测试)
- [注意事项 / FAQ](#注意事项--faq)

---

## 功能特性

- **三所永续标记价对比**:每个标的一行,并列显示三家 mark price,取绝对值最大的两两**价差**(价格差 + bps,≥30bps 高亮)。
- **标的自动发现 + 每日同步**:启动时自动求三家「共同上市」交集作为监控标的,默认每 24h 重新同步;集合变化自动重连订阅。发现失败回退到 `config.yaml` 固定清单。
- **24 小时涨跌**:基于各标的 24h 前价,单行 `涨跌额 / 涨跌%` 显示。
- **交易时段标签**:按标的本地市场(美股/日股/韩股/A股/港股/加密)当地时区实时判定盘前/盘中/盘后/休市。
- **全球重要指数**:右侧独立表,取真实指数(Yahoo Finance,Stooq 兜底),含交易时间段说明。
- **历史留存**:价差写入 SQLite,可查询回放。
- **阈值告警**:价差持续超阈触发,输出到日志 / 通用 webhook / Telegram,带冷却防刷屏。
- **实时前端**:Vue 3 + Element Plus,WebSocket 增量推送,暗色主题;多列排序、冻结列。

---

## 架构与数据流

```
 Binance  (REST premiumIndex 轮询) ─┐
 Hyperliquid (WS activeAssetCtx) ───┼─► Quote 队列 ─► 价差引擎 ─┬─► SQLite (历史)
 SoDEX    (WS markPrice) ───────────┘   (统一归一化)   (时效护栏 ├─► FastAPI /ws ─► Web 仪表盘 (Vue+Element)
                                                       +时段标签) └─► 告警 (日志 / webhook / Telegram)

 Yahoo Finance (REST 轮询, 真实指数) ─────────────────────────────► FastAPI /ws ─► 右侧指数表
```

- **连接器 (connectors/)**:每家一个,把各所行情**归一化**成统一 `Quote`(venue / canonical / mark_px / prev_day_px / ts…),投入 `asyncio` 队列。
- **引擎 (engine.py)**:消费队列,维护每 (venue, canonical) 最新报价,增量计算两两价差;**时效护栏**——任一腿报价过期则标记 stale,不计入告警。
- **发现 (discovery.py)**:拉三家永续清单求交集,决定监控标的集合。
- **指数 (indices.py)**:独立轮询 Yahoo,推送真实指数快照。
- **服务 (server.py)**:FastAPI 提供静态页、REST 查询与 `/ws` 广播。
- **前端 (web/)**:Vue 3 + Element Plus,消费 `/ws` 增量渲染两张表。

---

## 项目结构

```
dex-spread-monitor/
├─ pyproject.toml          # 依赖与打包 (可编辑安装 pip install -e .)
├─ config.yaml             # 运行配置 (venue 开关 / 发现 / 指数 / 阈值 / 存储 / 服务)
├─ README.md
├─ src/dsm/                # 后端 Python 包
│  ├─ app.py               # 入口: 装配连接器/引擎/服务/告警, asyncio 事件循环
│  ├─ config.py            # 读取并校验 config.yaml -> 数据类
│  ├─ models.py            # Quote / Spread 等数据结构
│  ├─ registry.py          # 标的注册表 (canonical <-> 各所 symbol, market 归属)
│  ├─ discovery.py         # 三所永续清单发现 + 求共同上市交集
│  ├─ indices.py           # 全球指数抓取 (Yahoo Finance, Stooq 兜底)
│  ├─ engine.py            # 价差引擎 (消费队列, 计算两两价差, 时效护栏)
│  ├─ market_clock.py      # 各市场交易时段/时区判定
│  ├─ normalize.py         # 计价币归一化钩子 (USDT/USDC/vUSDC ≈ 1)
│  ├─ store.py             # SQLite 读写 (历史价差)
│  ├─ alerts.py            # 阈值告警 (日志 / webhook / Telegram)
│  ├─ server.py            # FastAPI: 静态页 + REST + /ws 广播
│  └─ connectors/
│     ├─ base.py           # 连接器基类 (重连/退避/归一化接口)
│     ├─ binance.py        # 币安 U 本位: REST premiumIndex 轮询
│     ├─ hyperliquid.py    # Hyperliquid: WS activeAssetCtx
│     └─ sodex.py          # SoDEX: WS markPrice 频道
├─ web/                    # 前端 (Vue 3 + Element Plus, CDN, 零构建)
│  ├─ index.html           # 页面骨架 + Element 组件模板
│  ├─ app.js               # Vue 应用: WS 接入 / 行聚合 / 排序 / 时段计算
│  └─ styles.css           # 暗色主题与 Element 微调
├─ scripts/
│  └─ discover.py          # 手动跑一次发现, 打印三家共同上市交集
└─ tests/                  # pytest 单测
   ├─ test_engine.py
   ├─ test_registry.py
   └─ test_discovery.py
```

> 运行时会生成 `data/`(SQLite)与 `.venv/`,均已在 `.gitignore` 中忽略。

---

## 数据源说明

| 交易所 | 接口 | 标记价来源 | 资金费 | 计价 |
|---|---|---|---|---|
| 币安 U 本位合约 | REST `fapi/v1/premiumIndex` 轮询 | `markPrice`/`indexPrice`/`lastFundingRate` | 8h | USDT |
| Hyperliquid | `wss://api.hyperliquid.xyz/ws` | `activeAssetCtx`(`markPx`/`oraclePx`/`funding`/`prevDayPx`),币名带 dex 前缀如 `xyz:AAPL` | 1h | USDC |
| SoDEX | `wss://mainnet-gw.sodex.dev/ws/perps` | `markPrice` 频道(`p`=mark, `i`=index, `r`=funding),符号 `AAPL-USD` | — | vUSDC≈USD |
| 全球指数 | Yahoo Finance `v8/finance/chart`(Stooq 兜底) | `regularMarketPrice` + `chartPreviousClose` | — | 各币种 |

**实测要点:**

1. 币安代币化股票永续在 fapi 上 `contractType = TRADIFI_PERPETUAL`(非 `PERPETUAL`),`underlyingType` 为 `EQUITY`/`KR_EQUITY`/`HK_EQUITY`,符号形如 `AAPLUSDT`;`market` 归属自动据此判定。
2. 币安这些符号的 `@markPrice@1s` WebSocket 实测不推送,故改用 REST `premiumIndex` 轮询。
3. Hyperliquid 代币化股票在 HIP-3 builder dex(默认 `xyz` / TradeXYZ);指数与股票均可经 `activeAssetCtx` 订阅。
4. SoDEX 主网可能存在**区域限制(403)**;不可达时发现会自动降级为「币安 ∩ Hyperliquid」。
5. 指数为**真实指数**,休市时段停在收盘价(与 24/7 的链上永续不同,属正常)。

---

## 部署与运行

### 前置

- Python **3.11+**
- 可访问外网(交易所 API + unpkg CDN + Yahoo)

### Windows (cmd / PowerShell)

```bat
cd D:\project\dex-spread-monitor
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"

REM (可选) 手动看一遍三家共同上市交集
.venv\Scripts\python.exe scripts\discover.py

REM 启动 (中文日志防乱码可加 set PYTHONUTF8=1)
set PYTHONUTF8=1
.venv\Scripts\python.exe -m dsm.app
```

### Linux / macOS

```bash
cd dex-spread-monitor
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

python scripts/discover.py        # 可选
python -m dsm.app
```

启动后打开 **http://127.0.0.1:8000**(首屏 CDN 资源较慢时可硬刷 Ctrl+F5)。日志出现 `dashboard at http://127.0.0.1:8000` 即就绪。`Ctrl+C` 退出。

### 指定配置文件

```bash
python -m dsm.app path/to/other-config.yaml      # 或 env: DSM_CONFIG=...
```

### 常驻部署建议

- Linux 用 `systemd` / `supervisor` 守护 `python -m dsm.app`;或 `nohup ... &`。
- 反向代理(Nginx)时需转发 WebSocket(`Upgrade`/`Connection` 头);把 `server.host` 设为 `0.0.0.0` 对外暴露(注意仅内网/加鉴权)。

---

## 配置说明 config.yaml

```yaml
venues:                         # 三家开关
  binance:     {enabled: true}
  hyperliquid: {enabled: true, dex: xyz}                 # HIP-3 builder dex 名
  sodex:       {enabled: true, ws_url: "wss://mainnet-gw.sodex.dev/ws/perps"}

discovery:                      # 标的自动发现
  enabled: true                 # false 则用下方 symbols 固定清单
  refresh_hours: 24             # 每隔多少小时重新同步共同标的
  min_venues: 2                 # 至少几家可达才信任发现结果

indices:                        # 右侧全球指数 (真实指数, Yahoo 代码)
  - {coin: "^NDX",    label: "纳指100 (NDX)",   market: US}
  - {coin: "^N225",   label: "日经225",          market: JP}
  - {coin: "^KS11",   label: "韩国综合 (KOSPI)", market: KR}
  - {coin: "BTC-USD", label: "BTC",              market: CRYPTO}

symbols:                        # 发现关闭/失败时的兜底清单
  - {canonical: AAPL, market: US, binance: AAPLUSDT, hyperliquid: "xyz:AAPL", sodex: "AAPL-USD", multiplier: 1}
  # ...

spread:
  stale_seconds: 10             # 报价超过该秒数视为陈旧, 不计价差/不告警
  alert_bps: 50                 # 告警阈值 (基点, 50=0.5%)
  alert_sustain_seconds: 10     # 需持续超阈多久才告警
  alert_cooldown_seconds: 300   # 同一场所对告警冷却

alerts:
  webhook_url: ""               # 通用 webhook (POST JSON); 空则只打日志
  telegram: {token: "", chat_id: ""}

storage:
  sqlite_path: "data/dsm.db"
  retention_days: 30
  persist_quotes: false         # true 额外落库每条原始报价 (量大, 调试用)

server:
  host: "127.0.0.1"
  port: 8000
```

- `market` 取值:`US`(美股)/`JP`(日股)/`KR`(韩股)/`CN`(A股)/`HK`(港股)/`CRYPTO`(7×24)。
- 指数的 `coin` 为数据源 symbol(Yahoo Finance 代码);`label` 为展示名。

---

## 仪表盘说明

**左表(代币化股票)**,列:`日期 | 交易对 | Binance | Hyperliquid | SoDEX | 价差最大 | 24小时涨跌 | 当前时段 | 交易时间段`

- 各所标记价:超过 12s 未刷新的单元格置灰。
- 价差最大:三家两两价差里绝对值最大的一对(价格差 + `场所对 · bps`),≥30bps 高亮;可点表头排序。
- 24小时涨跌:`涨跌额 / 涨跌%`,自适应小数位。
- 当前时段 / 交易时间段:按标的本地市场实时判定,可点「当前时段」表头排序。
- **多列排序**:点「价差最大」「当前时段」表头可叠加(表头箭头带 `▲₁ ▲₂` 优先级)。

**右表(全球重要指数)**,列:`日期 | 指数 | 价格 | 24小时涨跌 | 当前时段 | 交易时间段`,下方附**交易时间段说明**。

---

## 交易时间段

各市场按**当地时间**判定(周末/节假日休市未计入;表中「盘中/盘前/盘后/休市」实时判定):

| 市场 | 时区 | 盘前 | 盘中 | 盘后 |
|---|---|---|---|---|
| 美股 | ET (America/New_York) | 04:00–09:30 | **09:30–16:00** | 16:00–20:00 |
| 日经 | JST (Asia/Tokyo) | — | **09:00–11:30 · 12:30–15:00**(午休 11:30–12:30) | — |
| 韩股 | KST (Asia/Seoul) | — | **09:00–15:30** | — |
| 加密 | — | — | **7×24 全天** | — |

---

## HTTP / WebSocket 接口

服务默认 `http://127.0.0.1:8000`:

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 仪表盘页面 |
| GET | `/static/*` | 前端静态资源 (`web/`) |
| GET | `/api/symbols` | 当前监控标的、市场归属、同步状态 |
| GET | `/api/history?canonical=AAPL&limit=500` | 某标的历史价差 |
| WS | `/ws` | 实时推送 |

**`/ws` 消息类型**(JSON,`{type, data}`):

- `quote` / `quoteSnapshot` — 某所某标的最新标记价(含 `prev_day_px`)
- `index` / `indexSnapshot` — 指数快照
- `sync` — 标的集合与同步元信息(来源、数量、时间、市场归属)

---

## 测试

```bash
pytest -q            # 引擎价差、注册表、发现逻辑等单测
```

`web/app.js` 可用 `node --check web/app.js` 做语法校验。

---

## 注意事项 / FAQ

- **mark ≠ 可成交价**:监控标记价差(跨所永续溢价信号);执行级需另接盘口深度(`bbo`/`l2Book`)。
- **SoDEX 区域限制**:主网可能返回 403;此时自动降级为币安∩Hyperliquid 两家,不影响运行。
- **指数 24h 涨跌偏大**:个别指数(如 KOSPI)在数据源侧的「昨收」基准异常时,涨跌%可能偏大;当前忠实呈现真实源数据,不做离群修正。
- **稳定币**:USDT/USDC/vUSDC 在当前版本视作 ≈1.0,`normalize.py` 预留精确折算钩子。
- **CDN 依赖**:前端 Vue/Element 走 unpkg;内网/访问慢可改国内镜像或下载到 `web/vendor/` 离线加载。
- **免责声明**:仅供研究与监控参考,不构成投资建议。

---

## 许可

MIT
