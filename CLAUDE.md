# Stock Analyst — Claude Code 项目说明书

## 项目简介

基于 Claude Vision API / Anthropic-compatible API 的股票技术分析系统。

当前系统已经形成四条并行能力：

1. **截图客观技术分析**：用户上传 K 线图截图后，系统基于 K 线、均线、MACD、KDJ、DMA、成交量、资金流等图表可见信息，输出结构化趋势判断、当前价锚点、支撑区、压力区、技术动作参考区间和风险提示。
2. **代码行情分析（实验）**：用户仅输入股票代码后，系统通过迁移自 `daily_stock_analysis` 的 `extracted_core / data_provider` 旁路能力获取日线行情、实时行情、均线、量能、支撑压力和趋势特征，再由大模型生成结构化行情总结。
3. **多轮个性化解释**：在用户主动补充持仓成本、仓位、持仓周期或风险偏好后，基于第一层截图分析结果给出条件化持仓应对方案。
4. **定时自动播报机器人（本地长期运行）**：系统通过 APScheduler 按配置时间自动读取自选股列表，批量调用代码行情分析链路，生成 Markdown 播报报告，并可通过飞书自定义机器人推送短版报告。

第一轮截图报告只输出客观技术参考，不直接结合用户持仓均价生成个性化操作建议；用户个性化建议放在后续多轮对话中完成。代码行情分析与自动播报机器人均为旁路功能，不替代截图分析主链路。

---

## 技术栈

- Python 3.11+
- anthropic SDK（直接调用，不用 LangChain）
- Pydantic v2（所有 LLM 输出必须解析为 model）
- SQLite + sqlite3 标准库（不用 ORM）
- Streamlit（UI 层）
- Pillow（图片格式转换与压缩）
- uv（包管理）
- Claude Vision API / Anthropic-compatible API
- DeepSeek Anthropic-compatible API（多轮对话与代码行情总结当前默认）
- `extracted_core`（从 `daily_stock_analysis` 迁移来的股票代码、行情与上下文构建能力）
- `data_provider`（从 `daily_stock_analysis` 迁移来的多源行情数据层）
- 行情依赖：`efinance`、`akshare`、`baostock`、`yfinance`、`fake-useragent`、`tenacity`、`requests`、`pypinyin`
- APScheduler（自动播报机器人本地定时触发）
- 飞书自定义机器人 Webhook（当前通知渠道）

---

## 目录结构

```text
stock-analyst/
├── extracted_core/                         # 从 daily_stock_analysis 迁移来的核心功能模块
├── data_provider/                          # extracted_core 依赖的数据源层
├── src/
│   ├── config.py                           # 兼容 data_provider 的轻量配置 shim
│   └── data/
│       ├── stock_index_loader.py           # data_provider 所需的最小原项目依赖
│       └── stock_mapping.py                # data_provider 所需的最小原项目依赖
├── patch/
│   └── eastmoney_patch.py                  # data_provider 所需的东方财富补丁
├── requirements-extracted.txt              # 迁移功能与机器人旁路依赖清单
├── reports/
│   └── bot/                                # 自动播报生成的完整/短版 Markdown 报告
├── data/
│   └── bot_state.json                      # 自动播报最近一次运行状态文件
├── logs/
│   └── bot_scheduler.log                   # 预留：scheduler 后台运行日志
├── scripts/
│   ├── test_extracted_imports.py           # extracted_core import smoke test
│   ├── test_extracted_identity.py          # 股票身份解析测试
│   ├── test_extracted_market_data.py       # 行情数据测试
│   ├── test_extracted_context.py           # 行情上下文测试
│   ├── test_extracted_adapter.py           # adapter 测试
│   ├── test_external_market_summary.py     # 代码行情总结 LLM 测试
│   ├── test_bot_config.py                  # 自动播报配置读取测试
│   ├── test_bot_report.py                  # 自动播报 Markdown 报告构建测试
│   ├── test_bot_run_once.py                # 手动运行一次自动播报，可选推送
│   ├── test_bot_notify.py                  # 飞书通知测试
│   ├── test_decision_analysis.py           # 股票代码结构化决策规则测试
│   └── run_bot_scheduler.py                # 启动 APScheduler 本地长期运行
├── stock_analyst/
│   ├── bot/
│   │   ├── __init__.py
│   │   ├── config.py                       # 自动播报配置读取
│   │   ├── report_builder.py               # 多只股票结果聚合为 Markdown
│   │   ├── runner.py                       # 单次自动播报任务执行器
│   │   ├── state_store.py                  # 最近运行状态落盘与旧报告清理
│   │   ├── notification.py                 # none / feishu 通知发送
│   │   ├── scheduler.py                    # APScheduler 定时触发器
│   │   └── trading_calendar.py             # 基础工作日判断
│   ├── decision/
│   │   ├── analyzer.py                     # 股票代码 → 结构化决策判断
│   │   ├── position.py                     # 持仓上下文 → 仓位控制参考
│   │   └── rules.py                        # 周期判断、进场条件、避雷缺口规则
│   ├── core/
│   │   ├── analyzer.py                     # Claude Vision 调用：截图 → StockAnalysis
│   │   ├── conversation.py                 # 多轮对话管理：基于 StockAnalysis 进行追问
│   │   ├── external_market_analyzer.py     # 代码 → 外部行情上下文 → LLM 总结
│   │   ├── image.py                        # 图片加载、格式转换与压缩
│   │   └── prompts.py                      # 所有 prompt 模板（唯一来源）
│   ├── integrations/
│   │   ├── __init__.py
│   │   └── extracted_core_adapter.py       # extracted_core/data_provider 旁路适配层
│   ├── storage/
│   │   ├── models.py                       # Pydantic 数据模型（唯一数据契约）
│   │   ├── database.py                     # SQLite CRUD
│   │   └── history.py                      # 历史数据聚合
│   └── ui/
│       ├── app.py                          # Streamlit UI 入口
│       ├── components.py                   # Streamlit 渲染组件
│       ├── formatters.py                   # 展示标签与格式化工具
│       └── state.py                        # session_state 初始化
└── test_real.py                            # 截图分析主链路 CLI 测试
```

---

## 当前实现阶段

当前阶段：**Phase 7I：截图分析、多轮对话、代码行情分析、自动播报基础链路已完成；结构化决策规则、持仓仓位控制、卖出触发器与失败预案已接入旁路和 Streamlit 入口，MA60 数据链路已补齐，持仓决策结果已可注入后续多轮对话上下文，板块选择、选股标准、避雷清单增强、规则版本化、大盘状态补充、稳健入场形态登记、行情缓存、决策历史留痕和前端状态清理已完成。**

已完成能力：

- Phase 1：截图分析核心链路 `analyzer + models + prompts + image`
- Phase 2：数据库层 `database + history`
- Phase 3：多轮对话 `conversation.py`
- Phase 4：Streamlit UI `ui/app.py`
- Phase 5：代码行情分析旁路链路
  - 迁移 `extracted_core/`
  - 迁移 `data_provider/`
  - 补齐 `src/config.py` 轻量 shim、`src/data/*`、`patch/eastmoney_patch.py`
  - 新增 `stock_analyst/integrations/extracted_core_adapter.py`
  - 新增 `stock_analyst/core/external_market_analyzer.py`
  - 新增 `ExternalMarketSummary`
  - UI 中新增“仅用代码生成行情总结”入口
  - 支持 adapter 层合并实时行情，避免将日线收盘价误当作实时价
- Phase 6：自动播报机器人基础链路
  - 新增 `stock_analyst/bot/config.py` 读取 `BOT_*` 配置
  - 新增 `stock_analyst/bot/report_builder.py` 生成完整/短版 Markdown 报告
  - 新增 `stock_analyst/bot/runner.py` 批量执行 `analyze_external_market_by_code()`
  - 新增 `stock_analyst/bot/notification.py` 支持 `none / feishu` 通知
  - 新增 `stock_analyst/bot/trading_calendar.py` 基础工作日判断
  - 新增 `stock_analyst/bot/scheduler.py` 使用 APScheduler 注册定时任务
  - 新增 `scripts/test_bot_config.py / test_bot_report.py / test_bot_run_once.py / test_bot_notify.py / run_bot_scheduler.py`
  - 已验证飞书 Webhook 可收到测试消息与短版播报消息
- Phase 7A：结构化决策规则 Phase A/B
  - 新增 `DecisionAssessment / StockCycleAssessment / EntryConditionAssessment / RiskChecklist`
  - 新增 `stock_analyst/decision/rules.py`，基于 compact context 判断周期、进场条件和行情可见风险
  - 新增 `stock_analyst/decision/analyzer.py`，提供 `analyze_decision_by_code()`
  - 新增 `tests/test_decision_rules.py` 和 `scripts/test_decision_analysis.py`
- Phase 7B：持仓上下文与仓位控制
  - 新增 `PositionContext / PositionControlPlan`
  - 新增 `stock_analyst/decision/position.py`，根据持仓成本、仓位比例、周期判断和进场条件输出仓位控制参考
  - `analyze_decision_by_code()` 支持可选 `position_context`
- Phase 7C：卖出规则、失败预案与 UI 入口
  - 新增 `ExitTrigger / FailurePlan`，覆盖技术破位、盈利保护、逻辑失效、风险事件和做 T 失败预案
  - `PositionContext` 支持预设支撑位、失败价和止盈参考价
  - Streamlit 侧边栏新增“结合我的持仓分析”入口，主区域渲染仓位控制、卖出触发器和失败预案
- Phase 7D：MA60 数据链路修复
  - `data_provider` 日线指标新增 `ma60`
  - `extracted_core` market snapshot、analysis context、recent bars 透出 `ma60 / bias_ma60`
  - adapter compact context 继续透传 `ma60 / bias_ma60`，决策规则不再误判 MA60 未接入
- Phase 7E：持仓决策与对话上下文联动
  - `StockConversation` 支持可选 `DecisionAssessment`，并提供 `attach_decision_assessment()` 用于后续注入最新持仓决策
  - Streamlit 在“结合我的持仓分析”完成后，若当前截图对话股票与决策股票一致，会把仓位控制、卖出触发器、失败预案和避雷清单压缩进多轮追问上下文
  - 若先生成持仓决策、后做截图分析，创建 `StockConversation` 时会自动带入同股票的决策结果
  - UI 条件展示已从内部字段名改为中文标签，如“站上 MA60”“短均线多头排列”“基础风险标记”
- Phase 7F：板块选择、选股标准、避雷清单增强与规则版本化
  - 新增 `SectorSelectionAssessment / StockSelectionAssessment / DecisionRuleMetadata`
  - 决策规则版本从 `decision_rules_v2` 迭代到 `decision_rules_v3`，并通过 `rule_metadata` 登记 ruleset 名称、schema 版本和启用模块
  - compact context 透传 `optional_context.fundamental_context`，用于消费基础面、资金流、龙虎榜和板块增强数据
  - `data_provider` 的板块上下文会尽量同时提供板块涨跌榜与个股所属板块，失败时保持 fail-open
  - 板块选择支持板块涨跌榜、个股所属板块、强势板块匹配和弱势板块规避；所属板块缺失时登记数据缺口
  - 选股标准支持趋势结构、流动性、估值、业绩、资金流和基础风险标记检查
  - 避雷清单增强为可消费 PE/PB、营收/净利润/ROE、经营现金流、主力资金流、龙虎榜频次和硬风险文本标记
- Phase 7G：大盘状态补充
  - 新增 `MarketIndexState` 和 `stock_analyst/market/index_state.py`
  - Streamlit 侧边栏在“持仓决策参考”下方新增“参考指数”和“查询大盘状态”
  - 主区域在持仓决策参考下方展示大盘状态补充，基于近一年指数收盘价区间判断是否接近全年低点
  - 支持上证指数、沪深300、深证成指、创业板指和中证500，查询失败不影响持仓决策、代码行情或截图分析主流程
- Phase 7H：稳健入场形态登记
  - 决策规则版本升级为 `decision_rules_v3`
  - 在进场条件中新增“稳健入场结构”条件，登记 W 底、圆弧底、狠跌后震荡和 V 型反转
  - 支持从 `entry_patterns / patterns / technical_features.patterns / flags.bullish_flags` 等上下文字段识别形态
  - 未识别到形态时只登记为待确认和数据缺口，不阻断既有均线、量能、风险进场判断
- Phase 7I：稳定性、前端体验与工程质量优化
  - `stock_analyst/market/index_state.py` 增加指数状态 TTL 缓存和 provider 超时预算；支持通过 `MARKET_INDEX_CACHE_TTL_SECONDS / MARKET_INDEX_PROVIDER_TIMEOUT_SECONDS` 调整
  - `stock_analyst/integrations/extracted_core_adapter.py` 增加 compact context TTL 缓存；支持 `EXTERNAL_CONTEXT_CACHE_TTL_SECONDS` 和 `force_refresh`
  - Streamlit 增加“清空代码行情 / 清空持仓决策 / 清空大盘状态”，避免切换股票后误读旧结果
  - UI 展示数据日期、价格来源、日线来源、实时来源、大盘 provider 和缓存命中状态
  - 持仓决策新增 SQLite 留痕表 `decision_assessments`，侧边栏展示最近持仓决策摘要
  - `StockConversation` 增加 `clear_decision_assessment()`，清空持仓决策时同步移除后续追问上下文
  - 多轮追问中出现“最新/实时/刷新”等关键词时，会重新拉取持仓决策行情上下文并注入后续回答
  - adapter 基于 `recent_bars` 增加 W 底、圆弧底、狠跌后震荡、V 型反转的日线规则识别，并透传到 `entry_patterns`
  - 持仓决策 UI 增加“基础面增强覆盖”折叠区，展示 valuation、growth、earnings、capital_flow、dragon_tiger、boards 的接入状态
  - 决策阈值和稳健形态别名迁入 `stock_analyst/decision/rule_config.py`，为后续规则模块拆分和回测调参打基础
  - UI 新增只读“自动播报状态”，展示 bot 配置、通知渠道和最近运行状态，不在 Streamlit 内启动 scheduler
  - 新增 `scripts/test_smoke_pipeline.py`，默认离线 smoke，可用 `--with-network` 串起真实行情与大盘 provider
- 结构化技术区间升级：`current_price / support_levels / resistance_levels / action_type`
- UI 展示升级：支撑区、压力区、低吸/突破参考区、减仓/止盈/风控区
- 多轮持仓解释升级：用户成本、仓位、周期、风险偏好轻量识别与条件化回答

### 已存在但非主链路能力登记

以下能力已经存在于项目代码中，但不是当前 Streamlit 截图分析主链路的第一入口，需要按旁路或底层能力看待：

- `stock_analyst/core/image.py`：支持 `.jpg / .jpeg / .png / .gif / .webp` 图片读取；PNG、GIF、WEBP 或透明通道图片会转为 JPEG，并按 `IMAGE_MAX_KB=220` 做压缩。
- `data_provider/base.py`：`DataFetcherManager` 已提供多数据源日线获取、股票名称查询、实时行情、筹码分布、主要指数、市场涨跌统计、板块涨跌榜、所属板块、基础面上下文、资金流向、龙虎榜和板块上下文能力。
- `data_provider/realtime_types.py`：已实现统一实时行情结构 `UnifiedRealtimeQuote`、筹码结构 `ChipDistribution`、实时行情/筹码接口熔断器 `CircuitBreaker`。
- `data_provider/us_index_mapping.py`：已内置常见美股指数代码到 yfinance symbol 的映射，并能区分美股指数与美股股票代码。
- `data_provider/fundamental_adapter.py`：已通过 AkShare 适配基础面、分红、机构持仓、资金流和龙虎榜等增强数据；当前作为 `get_fundamental_context()` 的底层输入。
- `extracted_core/single_stock_service.py`：保留了原 `daily_stock_analysis` 完整单股分析管线适配器，但依赖未完整迁移的 `src.core.pipeline`，当前不属于本项目已验证四段最小链路。
- `scripts/test_bot_run_once.py`：除 `--force / --notify / --print-short` 外，还支持 `--print-report` 打印完整自动播报报告。
- `scripts/test_bot_notify.py`：支持 `--title` 和 `--content` 自定义测试通知内容，不调用行情或 LLM。

登记边界：

- 上述 `data_provider` 增强能力主要服务 `extracted_core` 和 adapter，不等同于当前 UI 已展示的产品功能。
- 自动播报目前只消费 `analyze_external_market_by_code()` 输出的 `ExternalMarketSummary`，不直接展示完整基础面、资金流、龙虎榜或市场宽度块。
- `single_stock_service.py` 属于迁移遗留入口；除非补齐原项目完整 `src.core.*` 管线，否则不要把它作为当前可运行能力对外承诺。

---

## 核心设计原则

### 1. 并行双入口架构

系统当前有两个分析入口：

#### 入口 A：截图客观技术分析

```text
股票代码 + K 线截图
    ↓
analyze_screenshot()
    ↓
StockAnalysis
    ↓
截图技术分析报告
    ↓
StockConversation 多轮追问
```

该入口只基于图表可见信息生成结构化技术报告。

#### 入口 B：代码行情分析（实验）

```text
股票代码
    ↓
extracted_core_adapter.build_compact_external_context()
    ↓
external_market_analyzer.analyze_external_market_by_code()
    ↓
ExternalMarketSummary
    ↓
代码行情分析报告
```

该入口基于真实行情数据、日线特征与实时行情生成结构化总结。它是旁路功能，不替代截图分析主链路。

---

### 2. 三层职责边界

#### 第一层：客观图形技术分析

输入：

- 股票代码
- K 线图截图
- 最近历史分析摘要（仅作参考）

输出：

- 当前价锚点 `current_price`
- 趋势判断 `forecast`
- 支撑区 `support_levels`
- 压力区 `resistance_levels`
- 技术动作参考区间 `buy_points / sell_points`
- 技术信号 `signals`
- 综合总结 `summary`

该层只基于图表可见信息，不考虑用户是否持仓、持股均价、仓位比例或风险偏好。

#### 第二层：代码行情上下文分析

输入：

- 股票代码

输出：

- 外部行情上下文 `compact_external_context`
- 实时价格、上一交易日日线收盘价、均线、量能、支撑压力、趋势分数
- 大模型结构化行情总结 `ExternalMarketSummary`

该层用于“仅输入股票代码”场景，强调数据来源、时间粒度和实时价格状态。

#### 第三层：多轮个性化解释

输入：

- 第一层生成的 `StockAnalysis`
- 用户主动提供的持仓成本、仓位、周期、风险偏好、是否愿意补仓等信息

输出：

- 基于当前价、支撑区、压力区和技术动作区间的条件化持仓应对方案
- 不输出确定性投资指令
- 不承诺收益
- 不凭空引入第一轮报告中没有出现的新关键价位

---

## 数据模型设计

所有业务数据结构必须集中定义在：

```text
stock_analyst/storage/models.py
```

不得在 UI、prompt、conversation、adapter 或其他模块中重复定义业务模型。

### 核心模型

#### `StockAnalysis`

一次完整股票截图分析结果。当前核心字段包括：

```text
id
ticker
analyzed_at
image_path
current_price
forecast
support_levels
resistance_levels
buy_points
sell_points
signals
summary
raw_llm_response
```

#### `TrendForecast`

趋势判断：

```text
direction: bullish | bearish | sideways
confidence: 0.0-1.0
reasoning: str
```

#### `TechnicalLevel`

支撑位或压力位结构化表示：

```text
level_type: support | resistance
lower_price
upper_price
price_zone
reference
strength: weak | medium | strong
rationale
```

#### `PricePoint`

技术动作参考区间：

```text
action_type
lower_price
upper_price
price_zone
reference_level
condition
rationale
timeframe
price  # 兼容旧字段，后续稳定后可考虑移除
```

#### `ActionType`

`action_type` 表示客观技术动作类型，不是特定用户的最终交易指令。

```text
pullback_buy        # 回踩支撑低吸
breakout_buy        # 突破确认买入
reduce_position     # 压力区减仓
take_profit         # 目标位或强压力区止盈参考
stop_loss           # 止损 / 风控位
wait_observe        # 观望
```

#### `ExternalMarketSummary`

代码行情分析旁路功能的结构化总结模型。

```text
ticker
name
data_date
price
direction: bullish | bearish | sideways
confidence: 0.0-1.0
headline
key_observations
opportunity_notes
risk_notes
suggested_focus
summary
raw_llm_response
```

约束：

- 该模型只用于“代码行情分析（实验）”。
- 不替代 `StockAnalysis`。
- 不写入当前 SQLite 历史表。
- `confidence` 允许做百分制容错归一化，但最终仍必须在 `0.0-1.0` 范围内。

---

## Prompt 设计原则

所有 prompt 必须集中维护在：

```text
stock_analyst/core/prompts.py
```

其他模块只能 import 使用，不得内联写 prompt。

### `ANALYST_SYSTEM_PROMPT`

用于第一轮截图分析。

关键要求：

- 先识别当前价锚点 `current_price`
- 再识别支撑区 `support_levels`
- 再识别压力区 `resistance_levels`
- 从支撑区派生 `pullback_buy`
- 从压力突破派生 `breakout_buy`
- 从压力区派生 `reduce_position / take_profit`
- 从关键支撑破位派生 `stop_loss`
- `summary` 必须复用同一组关键价位
- 不得在 `summary` 中引入前文未出现的新关键买卖区间
- `forecast.confidence` 必须为 `0.0-1.0` 小数
- 不考虑用户持仓成本、仓位和风险偏好

### `build_analysis_prompt()`

用于构建单次截图分析 user prompt。

要求：

- 历史记录仅作为参考，以当前图表为准
- JSON schema 必须与 `storage/models.py` 中的 Pydantic 模型保持一致
- LLM 输出必须严格为 JSON，不得输出 markdown 代码块或前后缀文字
- 历史摘要中的百分比置信度不得被模型直接照抄为 `confidence=55`

### `EXTERNAL_MARKET_SUMMARY_SYSTEM_PROMPT`

用于“仅输入股票代码”的代码行情分析总结。

关键要求：

- 只能基于输入的结构化行情上下文分析。
- 不得凭空引入上下文中没有出现的价格、事件或基本面信息。
- 必须区分实时价格与日线指标：
  - `today.price` 优先为实时价；
  - `daily_reference.latest_daily_close` 是最近日线收盘价；
  - 均线、支撑压力和 recent_bars 主要来自日线数据。
- 若实时价与上一交易日日线收盘价差异较大，应明确说明盘中状态变化。
- 不输出确定性买卖指令。
- 不承诺收益。
- 输出必须严格为 JSON，并解析为 `ExternalMarketSummary`。

### `build_external_market_summary_prompt()`

用于构建代码行情总结 user prompt。

输入：

```text
compact_external_context
```

输出要求：

```text
ExternalMarketSummary JSON schema
```

核心字段：

```text
ticker
name
data_date
price
direction
confidence
headline
key_observations
opportunity_notes
risk_notes
suggested_focus
summary
```

### `CONVERSATION_SYSTEM_PROMPT`

用于多轮对话。

关键要求：

- 基于第一轮结构化报告回答
- 不凭空引入未出现在报告中的关键价位
- 用户提供成本和仓位时，按条件化方案回答
- 缺少周期或风险偏好时，默认按“短线风险控制口径”分析
- 使用“若...则...”表达，不给绝对化投资指令
- 避免“生命线”“不能犹豫”“没有操作主动权”等情绪化、指令化表达

### `build_conversation_context()`

用于把 `StockAnalysis` 转为多轮对话初始上下文。

当前必须注入：

- 股票代码
- 当前价锚点
- 趋势判断与置信度
- 判断依据
- 技术信号
- 支撑区
- 压力区
- 低吸 / 突破参考区
- 减仓 / 止盈 / 风控区
- 综合总结
- 对话使用要求

---

## Analyzer 设计原则

### `stock_analyst/core/analyzer.py`

职责：

- 加载并压缩图片
- 构造 Anthropic Messages API payload
- 调用 Claude Vision API / Anthropic-compatible API
- 将 LLM 输出解析为 `StockAnalysis`

当前最佳实践：

- payload 单独构造，便于调试和测试
- 请求前进行本地 JSON 序列化检查
- 使用 `temperature=0` 降低同图多次输出漂移
- 对代理端偶发 `Invalid JSON request body` 做有限重试
- 带历史记录失败时，可降级为不带历史记录重试
- 不在正式模块中使用 `print()`，统一用 `logging`

### `stock_analyst/core/external_market_analyzer.py`

职责：

- 接收股票代码
- 调用 `build_compact_external_context(code)`
- 使用 `EXTERNAL_MARKET_SUMMARY_SYSTEM_PROMPT`
- 调用 Anthropic-compatible API / DeepSeek Anthropic-compatible API
- 将 LLM 输出解析为 `ExternalMarketSummary`

核心函数：

```python
analyze_external_market_by_code(code: str) -> tuple[ExternalMarketSummary, dict[str, Any]]
```

返回：

```text
(summary, compact_context)
```

实现要求：

- 不直接调用 `extracted_core` 底层函数，只通过 adapter 调用。
- 不写数据库。
- 不修改 `StockAnalysis`。
- LLM 输出必须解析为 `ExternalMarketSummary`。
- 支持环境变量覆盖模型、API Key 和 base URL。

---

## Image 处理原则

文件：

```text
stock_analyst/core/image.py
```

职责：

- 读取截图文件并转换为 Anthropic image block 可用的 base64。
- 支持 `.jpg / .jpeg / .png / .gif / .webp`。
- 小体积 JPEG 原样使用，避免无意义压缩损耗。
- PNG、GIF、WEBP 或带透明通道图片统一转为 JPEG 后上传。
- 默认压缩目标为 `IMAGE_MAX_KB=220`。
- 先逐级降低 JPEG quality，再在仍超限时等比缩小分辨率。

当前入口约束：

- Streamlit UI 当前 file uploader 放开 `.png / .jpg / .jpeg / .webp`。
- `load_image()` 底层支持 GIF，但 UI 当前未开放 GIF 上传。

---

## Data Provider 已登记能力

文件：

```text
data_provider/
```

这是从 `daily_stock_analysis` 迁移来的数据源策略层。当前主项目通过 `extracted_core` 和 `stock_analyst/integrations/extracted_core_adapter.py` 间接使用它，不建议 UI 或业务层直接调用底层 fetcher。

### 数据源管理

`DataFetcherManager` 负责：

- 按优先级管理 `Efinance / AkShare / Tushare / Pytdx / Baostock / YFinance / Longbridge`。
- 对日线数据做标准化列名、清洗、排序和技术指标计算。
- 计算 `ma5 / ma10 / ma20 / volume_ratio`。
- 按市场类型路由：A 股、ETF、美股、美股指数、港股。
- 对单个 fetcher 调用加锁，减少共享实例并发问题。
- 提供 `close()` 释放 TickFlow / Longbridge 等可能持有的资源。

### 代码与市场识别

已存在能力：

- `normalize_stock_code()`：清理 `SH600519 / 600519.SH / hk00700 / 1810.HK` 等输入。
- `canonical_stock_code()`：统一展示/存储边界的大小写。
- `is_bse_code()`：识别北交所代码。
- `is_st_stock()`：识别 ST / *ST 名称。
- `is_kc_cy_stock()`：识别科创板/创业板代码。
- `us_index_mapping.py`：识别常见美股指数与美股 ticker，并转换 yfinance symbol。

### 行情与增强数据

已存在能力：

- 日线行情：`get_daily_data()`，多源自动故障切换。
- 实时行情：`get_realtime_quote()`，按 `REALTIME_SOURCE_PRIORITY` 尝试不同实时源。
- 股票名称：`get_stock_name()`，优先本地映射，可选实时/数据源查询。
- 筹码分布：`get_chip_distribution()`，失败不应阻断主链路。
- 主要指数：`get_main_indices(region="cn" | "us")`。
- 市场统计：`get_market_stats()`，包括上涨、下跌、平盘、涨停、跌停、成交额等字段。
- 板块涨跌榜：`get_sector_rankings(n=5)`。
- 所属板块：`get_belong_boards()`。
- 基础面上下文：`get_fundamental_context()`，聚合估值、成长、盈利、机构、资金流、龙虎榜和板块信息。
- 资金流：`get_capital_flow_context()`。
- 龙虎榜：`get_dragon_tiger_context()`。
- 板块上下文：`get_board_context()`。

### 实时类型与熔断

`data_provider/realtime_types.py` 已定义：

- `UnifiedRealtimeQuote`：统一实时行情结构。
- `ChipDistribution`：统一筹码分布结构。
- `CircuitBreaker`：连续失败后熔断，冷却后半开探测。
- `get_realtime_circuit_breaker()`：实时行情熔断器。
- `get_chip_circuit_breaker()`：筹码接口熔断器。

边界：

- 当前 UI 和自动播报不直接展示完整市场宽度、板块榜、资金流、龙虎榜等增强块。
- 这些能力可作为后续“市场概览”“基础面增强”“播报增强”的候选底层能力。
- 增强数据必须 fail-open，不能因为基础面、筹码或榜单失败而阻断代码行情总结。

---

## Integration Adapter 设计原则

文件：

```text
stock_analyst/integrations/extracted_core_adapter.py
```

这是当前主项目与迁移模块之间的隔离层，作用是防止 `extracted_core / data_provider` 的复杂结构直接污染主链路。

### 职责

- 调用 `extracted_core.stock_identity_service.resolve_stock_identity`
- 调用 `extracted_core.stock_market_data_service.get_stock_market_data`
- 调用 `extracted_core.stock_analysis_context_service.build_context_from_code`
- 转换外部返回值为 JSON-safe dict
- 构建完整外部上下文
- 构建精简外部上下文
- 单独调用 `DataFetcherManager.get_realtime_quote(code)` 获取实时行情
- 在 adapter 层合并实时行情与日线技术上下文
- 提供健康检查函数

### 核心函数

```python
resolve_external_stock_identity(query: str) -> dict[str, Any]
get_external_market_data(code: str) -> dict[str, Any]
build_external_stock_context(code: str) -> dict[str, Any]
build_compact_external_context(code: str) -> dict[str, Any]
check_external_core_health(code: str = "600980") -> dict[str, Any]
```

### 实时行情合并规则

`build_context_from_code()` 主要提供日线技术上下文。实时行情通过 adapter 直接调用：

```python
DataFetcherManager().get_realtime_quote(code)
```

合并规则：

```text
如果实时行情可用：
  today.price = realtime_quote.price
  today.close = realtime_quote.price
  today.realtime_price = realtime_quote.price
  today.open = realtime_quote.open_price
  today.pre_close = realtime_quote.pre_close
  today.pct_chg = realtime_quote.change_pct
  today.volume = realtime_quote.volume
  today.amount = realtime_quote.amount
  today.volume_ratio = realtime_quote.volume_ratio
  data_quality.price_source = "realtime"
  data_quality.has_realtime_quote = true
  data_quality.realtime_source = realtime_quote.source

同时保留：
  daily_reference.latest_daily_close
  daily_reference.latest_daily_open
  daily_reference.latest_daily_high
  daily_reference.latest_daily_low
  daily_reference.latest_daily_pct_chg
```

如果实时行情不可用：

```text
today.price 使用最新日线 close
data_quality.price_source = "daily"
data_quality.has_realtime_quote = false
```

### 时间粒度约定

- `today.price`：当前用于分析的价格，优先实时价。
- `today.close`：若实时行情可用，前端和 LLM 可将其视为当前价；日线收盘价另存。
- `daily_reference.latest_daily_close`：最近一条日线数据的收盘价。
- `ma5 / ma10 / ma20`：来自日线数据。
- `support_resistance`：来自最近日线窗口。
- `recent_bars`：来自日线数据。
- `data_quality.price_source`：必须标明 `realtime` 或 `daily`。

### Adapter 禁止事项

- 不调用 LLM。
- 不写 SQLite。
- 不改 `StockAnalysis`。
- 不输出最终用户建议。
- 不承担多轮对话职责。
- 不直接在 UI 中调用 `extracted_core` 底层函数。

---

## 迁移依赖与配置

### `requirements-extracted.txt`

旁路迁移功能的依赖单独记录在：

```text
requirements-extracted.txt
```

当前基础内容：

```text
fake-useragent
tenacity
requests
efinance
akshare
baostock
yfinance
pypinyin
apscheduler
```

可选依赖：

```text
tushare
pytdx
longbridge
tickflow
```

说明：

- `efinance / akshare / baostock` 用于 A 股行情兜底。
- `yfinance` 用于美股兜底。
- `pypinyin` 用于名称/拼音辅助。
- `fake-useragent` 和 `patch/eastmoney_patch.py` 配合部分东方财富请求。
- `pytdx` 可选，当前即使不可用也不影响主链路。
- `tushare` 需要 `TUSHARE_TOKEN`，且可能触发接口限频。
- 依赖未完全稳定前，不建议直接并入主项目依赖声明；稳定后再决定是否合入 `pyproject.toml`。

安装方式：

```bash
uv pip install -r requirements-extracted.txt
```

### `src/config.py` shim

由于 `data_provider` 原始代码依赖：

```python
from src.config import get_config
```

当前项目不迁移原项目完整配置系统，而是保留轻量兼容层：

```text
stock-analyst/src/config.py
```

该文件只负责提供 `CompatConfig` 和 `get_config()`，避免引入原项目完整 `src` 栈。

必须支持的配置字段包括：

```text
tushare_token
longbridge_app_key
longbridge_app_secret
longbridge_access_token
longbridge_account_type
request_timeout
retry_count
enable_tushare
enable_akshare
enable_efinance
enable_yfinance
enable_longbridge
enable_realtime_quote
realtime_source_priority
prefetch_realtime_quotes
enable_chip_distribution
tickflow_api_key
```

其中实时行情相关字段推荐默认值：

```text
enable_realtime_quote = True
realtime_source_priority = "akshare_sina,tencent,efinance,akshare_em,tushare"
prefetch_realtime_quotes = False
enable_chip_distribution = False
```

### 环境变量

#### 第一轮截图分析

```env
ANTHROPIC_API_KEY=...
BASE_URL=...
```

`BASE_URL` 可选。如果未设置，则使用代码中的默认 base_url。

#### 多轮对话

```env
DEEPSEEK_API_KEY=...
DEEPSEEK_BASE_URL=https://api.deepseek.com/anthropic

# 可选覆盖项
CONVERSATION_API_KEY=...
CONVERSATION_BASE_URL=...
CONVERSATION_MODEL=...
```

优先级建议：

```text
CONVERSATION_API_KEY > DEEPSEEK_API_KEY > ANTHROPIC_API_KEY
CONVERSATION_BASE_URL > DEEPSEEK_BASE_URL > 默认 DeepSeek Anthropic-compatible URL
CONVERSATION_MODEL > 默认 conversation.py 中 MODEL
```

#### 代码行情总结

```env
MARKET_SUMMARY_API_KEY=...
MARKET_SUMMARY_BASE_URL=...
MARKET_SUMMARY_MODEL=...
```

优先级建议：

```text
MARKET_SUMMARY_API_KEY > CONVERSATION_API_KEY > DEEPSEEK_API_KEY > ANTHROPIC_API_KEY
MARKET_SUMMARY_BASE_URL > CONVERSATION_BASE_URL > DEEPSEEK_BASE_URL > 默认 DeepSeek Anthropic-compatible URL
MARKET_SUMMARY_MODEL > CONVERSATION_MODEL > 默认 external_market_analyzer.py 中 MODEL
```

#### 外部行情数据

```env
TUSHARE_TOKEN=...

ENABLE_REALTIME_QUOTE=true
REALTIME_SOURCE_PRIORITY=akshare_sina,tencent,efinance,akshare_em,tushare
PREFETCH_REALTIME_QUOTES=false
ENABLE_CHIP_DISTRIBUTION=false

REQUEST_TIMEOUT=10
RETRY_COUNT=2
ENABLE_TUSHARE=true
ENABLE_AKSHARE=true
ENABLE_EFINANCE=true
ENABLE_YFINANCE=true
ENABLE_LONGBRIDGE=false
```

#### 自动播报机器人

```env
BOT_ENABLED=true
BOT_STOCK_LIST=600089,600980,600519
BOT_TIMEZONE=Asia/Shanghai
BOT_SCHEDULE_TIMES=09:35,11:35,14:55,15:30
BOT_SKIP_NON_TRADING_DAY=true
BOT_FORCE_RUN=false
BOT_MAX_WORKERS=2
BOT_SEND_ON_EMPTY=false
BOT_REPORT_DIR=reports/bot
BOT_STATE_FILE=data/bot_state.json
BOT_REPORT_RETENTION_COUNT=120
```

说明：

- `BOT_STOCK_LIST` 是自动播报自选股列表，逗号分隔。
- `BOT_SCHEDULE_TIMES` 支持多个 `HH:MM` 时间点。
- `BOT_MAX_WORKERS` 代码默认值为 `2`，本地正式长期运行时可保守设为 `1`，避免 LLM 限流或行情源限频。
- `BOT_REPORT_RETENTION_COUNT` 控制保留最近多少次自动播报报告；`0` 表示不清理。
- `BOT_FORCE_RUN=true` 可在测试时忽略非交易日跳过逻辑。

#### 通知渠道

```env
BOT_NOTIFY_CHANNEL=none

# 飞书
FEISHU_WEBHOOK_URL=...
FEISHU_SIGN_SECRET=
BOT_MENTION_ALL=false

# 企业微信预留
WECHAT_WEBHOOK_URL=
```

说明：

- 当前已实现 `none / feishu`。
- `wechat` 作为预留渠道，`config.py` 已允许并校验 `WECHAT_WEBHOOK_URL`，但 `notification.py` 当前发送逻辑尚未实现。
- 飞书机器人若开启签名校验，需要填写 `FEISHU_SIGN_SECRET`。

安全要求：

- `.env` 不得提交。
- 已暴露过的 Tushare token 应尽快更换。
- `.gitignore` 应包含 `.env`、`*.env`、`.env.*`。

---

## 自动播报机器人设计原则

自动播报机器人位于：

```text
stock_analyst/bot/
```

它是独立于 Streamlit 的本地长期运行进程，负责按配置时间批量分析自选股并推送播报消息。

### 总体链路

```text
BOT_STOCK_LIST
    ↓
APScheduler / 手动 CLI 触发
    ↓
runner.run_broadcast_once()
    ↓
逐只股票 analyze_external_market_by_code()
    ↓
ExternalMarketSummary 列表 + errors 列表
    ↓
report_builder 生成完整报告与短版报告
    ↓
reports/bot/*.md 保存
    ↓
notification.send_notification() 可选推送飞书
```

### `stock_analyst/bot/config.py`

职责：

- 显式加载项目根目录 `.env`。
- 解析 `BOT_*` 配置。
- 提供 `BotConfig` 给 runner、scheduler 和 notification 使用。
- 创建报告目录和状态文件父目录。
- 不调用行情、不调用 LLM、不启动定时器。

核心函数：

```python
load_bot_config() -> BotConfig
ensure_bot_dirs(config: BotConfig) -> None
```

关键字段：

```text
enabled
stock_list
timezone
schedule_times
skip_non_trading_day
force_run
max_workers
send_on_empty
report_dir
state_file
report_retention_count
notify_channel
feishu_webhook_url
feishu_sign_secret
wechat_webhook_url
mention_all
```

### `stock_analyst/bot/report_builder.py`

职责：

- 将多只股票的 `ExternalMarketSummary` 聚合成 Markdown。
- 统计成功数量、失败数量和方向分布。
- 生成完整报告与短版报告。
- 控制单只股票的播报长度，避免通知消息过长。
- 不调用行情、不调用 LLM、不发送通知。

核心函数：

```python
build_broadcast_report(summaries, errors, run_at, title) -> str
build_short_broadcast_report(summaries, errors, run_at, title, max_items) -> str
```

### `stock_analyst/bot/runner.py`

职责：

- 读取 `BotConfig`。
- 遍历 `BOT_STOCK_LIST`。
- 对每只股票调用 `analyze_external_market_by_code()`。
- 单只股票失败不影响整批任务。
- 汇总成功结果与失败项。
- 调用 `report_builder` 生成完整报告和短版报告。
- 保存报告到 `BOT_REPORT_DIR`。
- 写入最近一次运行摘要到 `BOT_STATE_FILE`。
- 按 `BOT_REPORT_RETENTION_COUNT` 清理旧报告。
- 可选调用 `notification` 推送短版报告。
- 不负责定时，不写 SQLite，不接 Streamlit。

核心函数：

```python
run_broadcast_once(config=None, *, force=False, send_notify=False) -> BotRunResult
```

`BotRunResult` 记录：

```text
success
run_at
stock_list
summaries
errors
report_path
short_report_path
report_text
short_report_text
notify_result
```

运行原则：

- `send_notify=False` 时只生成并保存报告。
- `send_notify=True` 时发送短版报告。
- `BOT_MAX_WORKERS` 控制并发，代码默认值为 `2`；LLM 或数据源不稳定时建议设为 `1`。
- 若至少一只股票成功，整批任务可视为有有效输出。

### `stock_analyst/bot/state_store.py`

职责：

- 原子写入最近一次自动播报运行摘要。
- 支持读取 `BOT_STATE_FILE`，供后续 UI 只读展示使用。
- 按报告时间戳分组清理旧的完整/短版报告文件。
- 不调用行情、不调用 LLM、不发送通知。

核心函数：

```python
save_latest_run_state(state_file: Path, state: dict[str, Any]) -> None
load_latest_run_state(state_file: Path) -> dict[str, Any] | None
prune_report_files(report_dir: Path, keep_latest: int) -> list[Path]
```

### `stock_analyst/bot/notification.py`

职责：

- 提供统一通知接口。
- 当前支持：
  - `none`：测试模式，不发送。
  - `feishu`：飞书自定义机器人 Webhook。
- 兼容飞书签名校验 `FEISHU_SIGN_SECRET`。
- 返回结构化 `NotifyResult`。
- 不调用行情、不调用 LLM、不生成报告。

核心函数：

```python
send_notification(title: str, content: str, config: BotConfig | None = None) -> NotifyResult
```

`NotifyResult` 字段：

```text
success
channel
skipped
status_code
response
error
```

安全要求：

- `FEISHU_WEBHOOK_URL` 不得打印完整明文。
- 若飞书机器人启用签名校验，必须配置 `FEISHU_SIGN_SECRET`。
- 通知测试通过后再接入 runner。

### `stock_analyst/bot/trading_calendar.py`

职责：

- 第一版只做基础工作日判断。
- 周一至周五视为交易日。
- 周六、周日跳过。
- 后续可扩展 A 股节假日交易日历。

核心函数：

```python
is_basic_trading_day(now: datetime) -> bool
describe_trading_day(now: datetime) -> str
```

### `stock_analyst/bot/scheduler.py`

职责：

- 使用 APScheduler 的 `BlockingScheduler` 本地长期运行。
- 按 `BOT_SCHEDULE_TIMES` 注册 `CronTrigger`。
- 到点调用 `run_broadcast_once(send_notify=True)`。
- 支持 `--run-now` 启动后立即执行一次。
- 支持 `--no-notify` 仅生成报告。
- 支持 `--force` 忽略 `BOT_ENABLED=false` 和非交易日跳过。
- 不接入 Streamlit，避免 Streamlit rerun 导致重复启动任务。

核心函数：

```python
start_bot_scheduler(config=None, *, run_now=False, send_notify=True, force=False) -> None
run_scheduled_broadcast_once(*, send_notify=True, force=False) -> BotRunResult | None
```

调度参数：

```text
max_instances=1
coalesce=True
misfire_grace_time=300
```

### 自动播报机器人禁止事项

- 不在 Streamlit `app.py` 中启动 scheduler。
- 不让 scheduler 直接调用行情或 LLM；必须经 runner。
- 不让 notification 生成报告或调用分析函数。
- 不把机器人运行结果默认写入截图分析 SQLite 表。
- 不把飞书 Webhook 或签名密钥打印到日志。
- 不让单只股票失败中断整批任务。


---

## Conversation 设计原则

文件：

```text
stock_analyst/core/conversation.py
```

职责：

- 基于已完成的 `StockAnalysis` 初始化多轮对话
- 始终保留结构化分析上下文
- 维护滑动窗口对话历史
- 对用户输入中的持仓成本、仓位、周期、风险偏好、补仓意图做轻量识别
- 将识别结果作为 prompt hint 注入模型
- 调用 DeepSeek Anthropic-compatible API 或其他对话 API
- 返回自然语言回答

当前实现要求：

- 不在 `conversation.py` 中定义新的业务模型
- 只做轻量识别，不做强结构化个性化建议
- 如果识别结果与用户原话冲突，以用户原话为准
- 对明显持仓/操作类问题注入辅助提示
- 对纯技术解释类问题尽量保持原始输入，避免上下文过重
- 对代理偶发错误、429、5xx、连接异常做有限重试
- 对不可重试错误直接抛出

### 当前支持识别的信息

```text
持仓成本：如“成本 17.2”“17.2 买的”
仓位描述：如“半仓”“三成仓”“满仓”“30%仓位”
持仓周期：如“短线”“中线”“长线”“波段”“做T”
风险偏好：如“保守”“稳健”“激进”“最大亏损”“回撤”
补仓意图：如“补仓”“加仓”“摊平”“做T”“还能买吗”
```

---

## UI 设计原则

文件：

```text
stock_analyst/ui/app.py
```

职责：

- 输入股票代码
- 上传 K 线图截图
- 展示历史分析摘要
- 调用 `analyze_screenshot()`
- 调用 `analyze_external_market_by_code()`
- 保存截图分析记录
- 渲染截图结构化技术报告
- 渲染代码行情分析报告
- 创建 `StockConversation`
- 提供多轮追问入口

### 当前 UI 功能区

#### 侧边栏

```text
股票代码输入
代码行情分析：
  - 仅用代码生成行情总结

截图分析：
  - 上传 K 线图截图
  - 开始分析

历史分析记录
```

#### 主页面

```text
标题
代码行情分析（实验）
截图分析报告
深度追问
```

### 代码行情分析展示结构

```text
代码行情分析（实验）
数据说明：仅基于外部行情数据和技术上下文生成
股票 / 价格 / 方向 / 置信度
headline
summary
关键观察
机会观察
风险提示
后续关注
结构化行情上下文
```

### 截图分析报告展示结构

```text
标题行
趋势卡片：趋势方向 / 置信度 / 当前价 / 识别信号
判断依据
技术信号详情
关键价位：支撑区 / 压力区
技术动作参考：低吸/突破参考区 + 减仓/止盈/风控区
综合总结
深度追问
```

### UI 状态字段

```text
st.session_state.analysis
st.session_state.conversation
st.session_state.messages
st.session_state.ticker

st.session_state.external_market_summary
st.session_state.external_market_context
st.session_state.external_market_code
```

说明：

- `external_market_code` 用于标识当前代码行情分析结果对应的股票代码，避免用户切换输入框后误读旧结果。
- 代码行情分析结果与截图分析结果互不覆盖。
- 仅当截图分析完成后，才显示“深度追问”。

### UI 文案原则

第一轮截图报告和代码行情报告都不使用过强交易指令。

推荐使用：

```text
低吸 / 突破参考区
减仓 / 止盈 / 风控区
支撑区
压力区
技术动作参考
代码行情分析（实验）
实时价 / 日线参考
```

避免使用：

```text
必须买入
必须卖出
无脑补仓
一定突破
马上满仓
```

---

## 数据库存储原则

文件：

```text
stock_analyst/storage/database.py
```

当前数据库只保存截图分析核心历史字段：

```text
id
ticker
analyzed_at
direction
confidence
reasoning
```

暂不保存复杂字段：

```text
support_levels
resistance_levels
buy_points
sell_points
signals
summary
raw_llm_response
external_market_summary
external_market_context
```

原因：

- 历史上下文注入 prompt 只需要方向、置信度和简短判断依据。
- 避免复杂历史信息干扰当前图表判断。
- 避免历史记录快速膨胀。
- 保持 SQLite 表结构简单稳定。
- 代码行情分析当前仍是旁路实验功能，不写入历史库。

---

## 历史记录原则

文件：

```text
stock_analyst/storage/history.py
```

用途：

- 读取最近若干条历史截图分析
- 转换为 prompt 可用的摘要
- 仅作为参考，以当前图表为准

约束：

- 历史记录不能覆盖当前图表判断。
- 不应把多次同图测试形成的历史记录当成独立市场信号。
- 若测试时频繁运行同一张图，应注意数据库中可能产生重复历史摘要。
- 当前默认取最近 3 条历史记录，以减少 prompt token 和历史自反馈。

---

## 运行方式

### CLI 验证截图分析完整链路

```bash
python test_real.py
```

### CLI 验证 extracted_core import

```bash
PYTHONPATH=$(pwd) python scripts/test_extracted_imports.py
```

### CLI 验证股票身份解析

```bash
PYTHONPATH=$(pwd) python scripts/test_extracted_identity.py 600980 600519 000001 AAPL
```

### CLI 验证行情数据

```bash
PYTHONPATH=$(pwd) python scripts/test_extracted_market_data.py 600980
```

### CLI 验证行情上下文

```bash
PYTHONPATH=$(pwd) python scripts/test_extracted_context.py 600980
```

### CLI 验证 adapter

```bash
PYTHONPATH=$(pwd) python scripts/test_extracted_adapter.py 600980
PYTHONPATH=$(pwd) python scripts/test_extracted_adapter.py 600089 --full
```

### CLI 验证代码行情总结

```bash
PYTHONPATH=$(pwd) python scripts/test_external_market_summary.py 600980
PYTHONPATH=$(pwd) python scripts/test_external_market_summary.py 600089
```

### CLI 验证结构化决策规则

```bash
PYTHONPATH=$(pwd) python scripts/test_decision_analysis.py 600980
PYTHONPATH=$(pwd) python scripts/test_decision_analysis.py 600980 --print-context
PYTHONPATH=$(pwd) python scripts/test_decision_analysis.py 600980 --cost-price 10.5 --position-pct 0.3 --holding-days 20
PYTHONPATH=$(pwd) python scripts/test_decision_analysis.py 600980 --cost-price 10.5 --position-pct 0.3 --planned-support-price 10 --planned-stop-price 9.5 --planned-take-profit-price 12
```

### CLI 验证自动播报配置

```bash
PYTHONPATH=$(pwd) python scripts/test_bot_config.py
```

### CLI 验证自动播报报告构建

```bash
PYTHONPATH=$(pwd) python scripts/test_bot_report.py
```

### CLI 手动运行一次自动播报

只生成报告，不发送通知：

```bash
PYTHONPATH=$(pwd) python scripts/test_bot_run_once.py --force --print-short
```

打印完整报告正文：

```bash
PYTHONPATH=$(pwd) python scripts/test_bot_run_once.py --force --print-report
```

生成报告并发送飞书通知：

```bash
PYTHONPATH=$(pwd) python scripts/test_bot_run_once.py --force --notify --print-short
```

### CLI 验证飞书通知

```bash
PYTHONPATH=$(pwd) python scripts/test_bot_notify.py
```

自定义测试通知标题和正文：

```bash
PYTHONPATH=$(pwd) python scripts/test_bot_notify.py --title "Stock Analyst Bot 测试" --content "测试内容"
```

### 启动 APScheduler 本地定时机器人

启动后立即执行一次，但不发送通知：

```bash
PYTHONPATH=$(pwd) python scripts/run_bot_scheduler.py --run-now --no-notify --force
```

启动后立即执行一次并发送通知：

```bash
PYTHONPATH=$(pwd) python scripts/run_bot_scheduler.py --run-now --force
```

正式本地长期运行：

```bash
PYTHONPATH=$(pwd) python scripts/run_bot_scheduler.py
```

后台运行示例：

```bash
mkdir -p logs
nohup env PYTHONPATH=$(pwd) .venv/bin/python scripts/run_bot_scheduler.py   > logs/bot_scheduler.log 2>&1 &
```

查看日志：

```bash
tail -f logs/bot_scheduler.log
```

停止进程：

```bash
pkill -f run_bot_scheduler.py
```

### Streamlit UI

```bash
PYTHONPATH=$(pwd) .venv/bin/streamlit run stock_analyst/ui/app.py
```

### 内网穿透（ngrok）

```bash
PYTHONPATH=$(pwd) .venv/bin/streamlit run stock_analyst/ui/app.py \
  --server.address 0.0.0.0 \
  --server.port 8505
```

```bash
ngrok http 8505
```

---

## 测试建议

### 1. 后端截图链路测试

```bash
python test_real.py
```

检查：

- 是否成功读取历史
- 图片是否成功压缩
- API 是否返回合法 JSON
- 是否解析为 `StockAnalysis`
- 是否保存数据库记录

### 2. 语法检查

```bash
python -m py_compile stock_analyst/core/analyzer.py
python -m py_compile stock_analyst/core/prompts.py
python -m py_compile stock_analyst/core/conversation.py
python -m py_compile stock_analyst/core/external_market_analyzer.py
python -m py_compile stock_analyst/integrations/extracted_core_adapter.py
python -m py_compile stock_analyst/storage/models.py
python -m py_compile stock_analyst/ui/app.py
python -m py_compile stock_analyst/bot/config.py
python -m py_compile stock_analyst/bot/report_builder.py
python -m py_compile stock_analyst/bot/runner.py
python -m py_compile stock_analyst/bot/notification.py
python -m py_compile stock_analyst/bot/trading_calendar.py
python -m py_compile stock_analyst/bot/scheduler.py
```

### 3. 外部行情链路测试

```bash
PYTHONPATH=$(pwd) python scripts/test_extracted_adapter.py 600089
```

重点检查：

```text
success = true
context.today.price 为实时价
context.daily_reference.latest_daily_close 为最近日线收盘价
context.data_quality.price_source = realtime
context.data_quality.has_realtime_quote = true
context.data_quality.realtime_source 非空
```

### 4. 代码行情总结测试

```bash
PYTHONPATH=$(pwd) python scripts/test_external_market_summary.py 600089
```

检查：

```text
ExternalMarketSummary 能被 Pydantic 解析
direction 合理
confidence 在 0.0-1.0
summary 中区分实时价与日线参考
无确定性投资指令
```


### 5. 自动播报机器人测试

配置读取：

```bash
PYTHONPATH=$(pwd) python scripts/test_bot_config.py
```

报告构建：

```bash
PYTHONPATH=$(pwd) python scripts/test_bot_report.py
```

手动运行一次，不推送：

```bash
PYTHONPATH=$(pwd) python scripts/test_bot_run_once.py --force --print-short
```

手动运行一次并推送飞书：

```bash
PYTHONPATH=$(pwd) python scripts/test_bot_run_once.py --force --notify --print-short
```

飞书通知单测：

```bash
PYTHONPATH=$(pwd) python scripts/test_bot_notify.py
```

定时器立即运行测试：

```bash
PYTHONPATH=$(pwd) python scripts/run_bot_scheduler.py --run-now --no-notify --force
```

定时器真实触发测试：

```text
1. 临时将 BOT_SCHEDULE_TIMES 改为当前时间后 1 到 2 分钟。
2. 临时设置 BOT_SKIP_NON_TRADING_DAY=false。
3. 运行 PYTHONPATH=$(pwd) python scripts/run_bot_scheduler.py。
4. 等待到点触发。
5. 确认 reports/bot 生成报告，飞书收到消息。
6. 恢复正式 BOT_SCHEDULE_TIMES 和 BOT_SKIP_NON_TRADING_DAY=true。
```

检查点：

```text
success_count / error_count 合理
报告文件写入 reports/bot
飞书通知返回 success=true
单只失败不影响其他股票
scheduler 不依赖 Streamlit
Ctrl+C 可停止 scheduler
```


### 6. UI 测试

```bash
PYTHONPATH=$(pwd) .venv/bin/streamlit run stock_analyst/ui/app.py
```

检查：

- 只输入股票代码、不上传图片，能生成代码行情总结。
- 上传截图后，原截图分析功能仍正常。
- 先做代码行情分析，再做截图分析，两者互不覆盖。
- 先做截图分析，再做代码行情分析，多轮追问仍存在。
- “代码行情分析对象”与当前结果一致。
- “关键价位”和“技术信号详情”是平级模块。
- 第一轮报告和代码行情总结均避免强交易指令。

### 7. 多轮对话测试样例

```text
我成本 17.2，半仓，现在怎么办？
```

```text
我16.1成本，三成仓，短线要不要走？
```

```text
我空仓，现在能不能买？
```

```text
我17.5满仓被套，要不要补仓？
```

期望：

- 回答默认声明“按短线风险控制口径”。
- 引用 current_price、支撑区、压力区和技术动作区间。
- 使用“若反弹 / 若突破 / 若跌破支撑 / 若回踩企稳”的条件化结构。
- 不凭空引入新关键价位。
- 不输出确定性投资指令。

---

## 快速健康检查建议

后续可新增：

```text
scripts/check_all.sh
```

建议内容：

```bash
#!/usr/bin/env bash
set -e

python -m py_compile stock_analyst/ui/app.py
python -m py_compile stock_analyst/core/external_market_analyzer.py
python -m py_compile stock_analyst/integrations/extracted_core_adapter.py
python -m py_compile stock_analyst/core/prompts.py
python -m py_compile stock_analyst/storage/models.py

PYTHONPATH=$(pwd) python scripts/test_extracted_adapter.py 600089
PYTHONPATH=$(pwd) python scripts/test_external_market_summary.py 600089
PYTHONPATH=$(pwd) python scripts/test_bot_config.py
PYTHONPATH=$(pwd) python scripts/test_bot_report.py
PYTHONPATH=$(pwd) python scripts/test_bot_run_once.py --force --print-short
PYTHONPATH=$(pwd) python test_real.py
```

使用：

```bash
chmod +x scripts/check_all.sh
./scripts/check_all.sh
```

---

## 核心约定

1. LLM 输出必须经过 Pydantic 解析，任何地方不得直接使用 raw string 作为最终分析结果。
2. 所有 prompt 在 `core/prompts.py` 集中维护，其他模块 import 使用，不得内联写 prompt。
3. 数据库操作只在 `storage/database.py`，其他模块不直接执行 SQL。
4. 业务数据结构只在 `storage/models.py` 定义，不在 UI、conversation、adapter 或其他模块重复定义。
5. API Key 通过 `python-dotenv` 从 `.env` 加载，绝不 hardcode。
6. 所有对外函数加类型注解，核心函数加 docstring。
7. 不在测试以外使用 `print()`，统一用 `logging`。
8. 第一轮截图报告只输出客观技术参考，不直接结合用户持仓均价。
9. 个性化持仓建议优先放在多轮对话中完成。
10. 技术动作区间是参考，不是确定性交易指令。
11. 不引入报告中没有出现的新关键价位。
12. 不承诺收益，不输出绝对化投资判断。
13. 代码行情分析是旁路功能，不替代截图分析主链路。
14. 外部行情上下文必须标明实时价与日线参考的时间粒度。
15. Adapter 只做数据适配和实时行情合并，不调用 LLM、不写数据库、不生成最终建议。
16. `requirements-extracted.txt` 用于旁路依赖管理，稳定前不强制合入主依赖。
17. 自动播报机器人是独立长期运行进程，不得放入 Streamlit rerun 流程。
18. Scheduler 只负责定时触发，不直接写分析逻辑。
19. Runner 负责单次批量任务，单只股票失败不得中断整批任务。
20. Notification 只负责发送消息，不负责分析、不负责报告生成。
21. 飞书 Webhook、签名密钥和 API Key 不得在日志或测试输出中明文打印。
22. 自动播报报告是技术参考，不得包装成确定性投资指令。

---

## 禁止事项

- 不引入 LangChain / LlamaIndex 等框架
- 不引入 SQLAlchemy 等 ORM
- 不在 `storage/models.py` 以外定义业务数据结构
- 不在 `core/prompts.py` 以外内联写 prompt
- 不在测试以外使用 `print()`
- 不把技术分析参考包装成确定性买卖指令
- 不凭空编造历史行情、历史事件或未出现在图表/报告中的关键价位
- 不在第一轮截图报告中默认结合用户持仓成本
- 不把用户持仓成本写入历史分析记录
- 不让 UI 直接调用 `extracted_core` 或 `data_provider` 底层函数
- 不在 adapter 层调用 LLM
- 不把代码行情分析结果默认写入 SQLite
- 不把日线 close 伪装成实时价
- 不在 Streamlit `app.py` 中启动 APScheduler
- 不让 scheduler 直接调用 LLM 或行情底层接口
- 不让 notification 层调用分析函数或生成报告
- 不把飞书 Webhook、签名密钥、Tushare Token 提交到 Git

---

## 后续规划

### P0：数据接入与稳定性

1. **大盘状态数据源稳定化**
   - 当前 `stock_analyst/market/index_state.py` 已实现 Yahoo Finance 优先、AkShare 兜底。
   - 已增加 provider 级超时预算和指数状态 TTL 缓存，避免前端点击“大盘状态查询”时重复等待。
   - 已补充 provider 兜底、样本不足、空数据、缓存命中的回归测试。
2. **基础面增强链路产品化**
   - 当前 `ENABLE_FUNDAMENTAL_PIPELINE` 控制 F10、资金流、龙虎榜、板块增强数据。
   - 持仓决策 UI 已显示各 block 覆盖状态，避免用户把缺口误解为规则判断。
   - 对 `valuation / growth / earnings / capital_flow / dragon_tiger / boards` 增加独立 smoke test。
3. **稳健入场形态真实识别**
   - 当前 `decision_rules_v3` 已登记 W 底、圆弧底、狠跌后震荡、V 型反转，并已在 adapter 层基于 `recent_bars` 做轻量日线规则识别。
   - 后续可继续把截图分析 prompt/schema 也接入这些形态，形成“图像识别 + 日线规则”双证据。
   - 当前日线规则为保守启发式，后续需要用更多样本回测双底低点容差、圆弧底斜率变化、急跌后箱体震荡、V 型反转的跌幅与反弹幅度。
4. **行情上下文缓存**
   - 代码行情分析、持仓决策、大盘状态查询都会触发行情请求。
   - 已为 compact context 和大盘指数状态增加短 TTL 缓存，减少重复请求和 provider 限流；fundamental context 仍可在底层 provider 继续细化缓存。

### P1：决策规则可维护性

1. **规则模块拆分**
   - `stock_analyst/decision/rules.py` 已承载周期、进场、板块、选股、避雷、版本元数据等多类逻辑。
   - 后续可拆为 `cycle.py / entry.py / sector.py / selection.py / risk.py / metadata.py`，保留 `rules.py` 作为编排入口。
2. **规则阈值配置化**
   - 已新增 `decision/rule_config.py`，先收敛 PE/PB、业绩恶化、龙虎榜频次、放量下跌和形态别名等阈值。
   - 后续可继续把 MA 关系、量比、低位分位、乖离阈值迁入配置，并按 rule_version 固化。
3. **决策解释可追溯**
   - 现有 `DecisionCondition.data` 已保留原始数据。
   - 后续可增加 `evidence` 字段或统一 evidence formatter，让 UI 展示“为什么满足/不满足”时更紧凑。
4. **规则版本兼容策略**
   - 当前 `rule_version=decision_rules_v3`，`DecisionAssessment.rule_version` 默认值仍是兼容旧值。
   - 持久化决策结果已保存完整 payload，可保留 `rule_metadata`；后续 UI 仍需补旧版本字段缺失兼容展示。

### P1：前端体验优化

1. **结果状态隔离与清空**
   - 当前代码行情、持仓决策、大盘状态、截图分析共存于同一页面。
   - 已增加“清空代码行情 / 清空持仓决策 / 清空大盘状态”按钮，避免切换股票后误读旧结果。
2. **数据来源与时间粒度提示**
   - 需要在 UI 中更明确标出实时价、日线收盘价、均线、支撑压力、大盘指数的日期和来源。
   - 已在代码行情、持仓决策和大盘状态中展示数据日期、价格来源、日线来源、实时来源、大盘 provider 和缓存命中状态。
3. **决策结果折叠层级**
   - 当前持仓决策已包含周期、进场、板块、选股、仓位、卖出、失败预案、避雷、大盘补充。
   - 建议把“板块选择、选股标准、避雷清单、结构化上下文”默认折叠，顶部只保留结论、风险、下一步关注。
4. **形态识别展示**
   - 对 W 底、圆弧底、狠跌后震荡、V 型反转增加单独的“形态确认”小节。
   - 已增加单独“形态识别”折叠区；在尚未接入真实识别前，会明确展示为暂未识别/待确认。

### P1：持仓与对话增强

1. **持仓决策历史留痕**
   - 已新增 SQLite 表 `decision_assessments`，记录 ticker、DecisionAssessment payload、rule_version、assessed_at、结论和置信度。
   - 侧边栏已展示最近持仓决策摘要。
2. **多轮对话结构化输出**
   - 当前多轮追问仍以自然语言为主。
   - 可新增 `PersonalizedAdvice / AdviceScenario`，将追问回答拆成“继续持有、减仓、防守、补仓条件、失败处理”等情景卡片。
3. **动态刷新行情上下文**
   - 当前 `StockConversation` 可注入已有 `DecisionAssessment`。
   - 当前 Streamlit 对话在用户追问包含“最新/实时/当前行情/刷新/重新看/再看一下”时，会重新拉取持仓决策行情上下文并更新对话上下文。
   - 后续可将刷新触发从关键词升级为更稳定的意图识别。

### P2：自动播报与运维

1. **自动播报状态 UI**
   - `bot_state.json` 已落盘，后续可在 Streamlit 中只读展示最近一次运行状态。
   - Streamlit 已只读展示自动播报启用状态、股票数、通知渠道和最近运行状态；仍不在 Streamlit 内启动 scheduler。
2. **交易日历增强**
   - 当前自动播报使用基础工作日判断。
   - 后续可接入更严格的 A 股节假日交易日历。
3. **通知渠道扩展**
   - 当前支持 `none / feishu`。
   - 可扩展企业微信、Telegram、邮件，但通知层仍不应调用分析函数或生成报告。

### P2：工程质量

1. **依赖与测试环境收敛**
   - `pyproject.toml` 已登记基础依赖和 optional dependencies。
   - 后续可补充 lockfile 或 uv 工作流说明，减少本地环境漂移。
2. **缓存目录与生成文件清理**
   - 当前工作区存在 `__pycache__`、报告、状态文件等运行产物。
   - 建议补充 `.gitignore` 审计，确保运行产物不进入版本控制。
3. **端到端回归脚本**
   - 当前单测覆盖规则和核心模块。
   - 已新增 `scripts/test_smoke_pipeline.py`，默认离线校验规则链路，`--with-network` 可串起真实 compact context、decision 和 market index state。

### 暂不建议

1. 暂不做 RAG 技术分析知识库，当前 prompt + 结构化 schema + 规则引擎已能覆盖核心流程。
2. 暂不把用户持仓信息放入第一轮截图分析，保持截图报告客观图形分析边界。
3. 暂不把 `extracted_core` 与 `stock_analyst/core` 混合重构，先保持适配层隔离。
4. 暂不在 UI 内嵌常驻 scheduler。
5. 暂不把规则判断包装成确定性买卖指令。
