# Claude.md

## 项目说明

`extracted_core/` 是从 `daily_stock_analysis` 项目中拆分出的最小可复用核心能力层，用于把“股票代码输入”逐步转换为“结构化行情数据、分析上下文以及大模型分析结果”。

当前拆分遵循分层原则：

```text
resolve_stock_identity()
    ↓
get_stock_market_data()
    ↓
build_analysis_context()
    ↓
analyze_with_llm()
```

每一层只负责一个明确功能，便于后续迁移到其他项目中。

---

## 目录结构

```text
extracted_core/
  stock_identity_service.py          # 第一段：股票代码解析与名称查询
  stock_market_data_service.py       # 第二段：行情、实时快照与市场数据获取
  stock_analysis_context_service.py  # 第三段：构造 LLM 可用的分析上下文
  stock_llm_analysis_service.py      # 第四段：调用 LLM 并返回结构化分析结果
  single_stock_service.py            # 遗留完整单股分析适配器（依赖原项目完整 src.core.pipeline）
  Claude.md                          # 当前说明文件
```

---

## 环境要求

这些拆分模块依赖原项目的配置、数据源和分析器，因此应在 `daily_stock_analysis` 项目根目录下运行，并确保 `.env` 已配置。

推荐的最小 `.env` 配置包括：

```bash
# LLM
LITELLM_MODEL=deepseek/deepseek-v4-flash
AGENT_LITELLM_MODEL=deepseek/deepseek-v4-flash
DEEPSEEK_API_KEY=your_deepseek_api_key
OPENAI_BASE_URL=https://api.deepseek.com
OPENAI_MODEL=deepseek-v4-flash

# 数据源，可选但推荐
TUSHARE_TOKEN=your_tushare_token
TICKFLOW_API_KEY=your_tickflow_key
```

如使用飞书、搜索、更多行情源，可继续保留原项目 `.env` 中对应配置。

---

# 第一段：股票代码解析与名称查询

## 文件

```text
extracted_core/stock_identity_service.py
```

## 主要函数

```python
resolve_stock_identity(raw_code: str, *, allow_realtime: bool = False) -> StockIdentity
```

## 功能

输入股票代码或常见变体，输出统一身份信息，包括：

- 原始输入；
- 标准化代码；
- 展示代码；
- 市场类型；
- 交易所；
- 股票名称；
- 名称来源；
- 是否解析成功。

## 支持示例

```text
600519
SH600519
600519.SH
hk00700
1810.HK
AAPL
```

## 命令行调用

```bash
python extracted_core/stock_identity_service.py 600519
```

批量解析：

```bash
python extracted_core/stock_identity_service.py 600519 SH600519 600519.SH hk00700 AAPL
```

允许实时/数据源查询名称：

```bash
python extracted_core/stock_identity_service.py --realtime 600519 AAPL
```

## Python 调用

```python
from extracted_core.stock_identity_service import resolve_stock_identity

identity = resolve_stock_identity("600519")

print(identity.canonical_code)  # 600519
print(identity.display_code)  # 600519.SH
print(identity.market)  # cn
print(identity.exchange)  # SSE
print(identity.name)  # 贵州茅台
```

## 典型输出结构

```json
{
  "raw_input": "600519",
  "normalized_code": "600519",
  "canonical_code": "600519",
  "display_code": "600519.SH",
  "market": "cn",
  "exchange": "SSE",
  "name": "贵州茅台",
  "name_source": "static_map",
  "resolved": true,
  "allow_realtime": false
}
```

---

# 第二段：获取股市行情信息

## 文件

```text
extracted_core/stock_market_data_service.py
```

## 主要函数

```python
get_stock_market_data(
    code_or_identity: str | StockIdentity,
    *,
    days: int = 120,
    daily_tail: int = 30,
    allow_realtime_name: bool = False,
    include_realtime: bool = True,
    include_chip: bool = True,
    include_fundamental: bool = True,
    fundamental_budget_seconds: float | None = 8.0,
) -> dict
```

## 功能

输入股票代码或 `StockIdentity`，返回结构化市场数据，包括：

- 股票身份信息；
- 最新市场快照；
- 历史日线行情；
- 实时行情；
- 筹码分布；
- 基础面上下文；
- 错误信息。

## 命令行调用

轻量行情模式，不获取筹码和基本面：

```bash
python extracted_core/stock_market_data_service.py 600519 --days 120 --tail 20 --no-chip --no-fundamental
```

完整模式：

```bash
python extracted_core/stock_market_data_service.py 600519 --days 120 --tail 20
```

关闭实时行情：

```bash
python extracted_core/stock_market_data_service.py 600519 --days 120 --tail 20 --no-realtime
```

## Python 调用

```python
from extracted_core.stock_identity_service import resolve_stock_identity
from extracted_core.stock_market_data_service import get_stock_market_data

identity = resolve_stock_identity("600519")

market_data = get_stock_market_data(
    identity,
    days=120,
    daily_tail=20,
    include_realtime=True,
    include_chip=False,
    include_fundamental=False,
)

print(market_data["identity"]["name"])
print(market_data["market_snapshot"])
print(market_data["daily"]["source"])
print(market_data["daily"]["latest"])
```

## 典型输出结构

```json
{
  "success": true,
  "identity": {},
  "market_snapshot": {},
  "daily": {
    "source": "TushareFetcher",
    "rows_total": 155,
    "rows_returned": 20,
    "records": [],
    "latest": {}
  },
  "realtime_quote": {},
  "chip_distribution": null,
  "fundamental_context": null,
  "errors": []
}
```

## 注意事项

- `volume` 使用日线成交量；
- `realtime_volume` 保留实时行情原始量字段；
- `chip_distribution` 和 `fundamental_context` 属于增强信息，失败不应阻断核心行情获取；
- 若只迁移基础行情能力，推荐默认关闭 `include_chip` 和 `include_fundamental`。

---

# 第三段：构造分析上下文

## 文件

```text
extracted_core/stock_analysis_context_service.py
```

## 主要函数

```python
build_analysis_context(
    market_data: dict,
    *,
    recent_tail: int = 10,
    support_window: int = 20,
) -> dict
```

便捷函数：

```python
build_context_from_code(
    code: str,
    *,
    days: int = 120,
    daily_tail: int = 60,
    recent_tail: int = 10,
    include_realtime: bool = True,
    include_chip: bool = False,
    include_fundamental: bool = False,
) -> dict
```

## 功能

将第二段输出的 `market_data` 转换为 LLM 可直接使用的分析上下文，包括：

- 当日行情；
- 均线状态；
- 量能状态；
- 乖离率；
- 趋势评分；
- 支撑/压力；
- 波动率；
- 风险标记；
- 多头标记；
- 最近 K 线摘要；
- 数据质量说明。

这一层不调用 LLM。

## 命令行调用

```bash
python extracted_core/stock_analysis_context_service.py 600519 --days 120 --tail 60 --recent-tail 10
```

开启筹码上下文：

```bash
python extracted_core/stock_analysis_context_service.py 600519 --chip
```

开启基本面上下文：

```bash
python extracted_core/stock_analysis_context_service.py 600519 --fundamental
```

## Python 调用

方式一：从代码直接构造上下文。

```python
from extracted_core.stock_analysis_context_service import build_context_from_code

context_result = build_context_from_code(
    "600519",
    days=120,
    daily_tail=60,
    recent_tail=10,
    include_chip=False,
    include_fundamental=False,
)

context = context_result["context"]
print(context["ma_status"])
print(context["volume_status"])
print(context["risk_flags"])
```

方式二：接收第二段输出。

```python
from extracted_core.stock_market_data_service import get_stock_market_data
from extracted_core.stock_analysis_context_service import build_analysis_context

market_data = get_stock_market_data(
    "600519",
    days=120,
    daily_tail=60,
    include_chip=False,
    include_fundamental=False,
)

context_result = build_analysis_context(market_data)
context = context_result["context"]
```

## 典型输出结构

```json
{
  "success": true,
  "stage": "build_analysis_context",
  "code": "600519",
  "name": "贵州茅台",
  "context": {
    "today": {},
    "ma_status": "空头排列 📉",
    "volume_status": "温和放量下跌",
    "bias_status": "短线乖离安全",
    "trend_score": 17,
    "technical_features": {},
    "bullish_flags": [],
    "risk_flags": [],
    "recent_bars": [],
    "data_quality": {}
  }
}
```

## 注意事项

- `trend_score` 是轻量规则评分，不是最终投资建议；
- `risk_flags` 和 `bullish_flags` 是给 LLM 的结构化提示；
- 这一层只做上下文整理，不应写数据库、不应推送、不应调用 DeepSeek。

---

# 第四段：调用 LLM 生成结构化分析

## 文件

```text
extracted_core/stock_llm_analysis_service.py
```

## 主要函数

```python
analyze_with_llm(
    context_or_result: dict,
    *,
    news_context: str | None = None,
    query_id: str | None = None,
    show_progress: bool = False,
) -> dict
```

便捷函数：

```python
analyze_code_with_llm(
    code: str,
    *,
    days: int = 120,
    daily_tail: int = 60,
    recent_tail: int = 10,
    include_realtime: bool = True,
    include_chip: bool = False,
    include_fundamental: bool = False,
    news_context: str | None = None,
    show_progress: bool = False,
) -> dict
```

分析已有上下文文件：

```python
analyze_context_file(
    path: str | Path,
    *,
    news_context: str | None = None,
    show_progress: bool = False,
) -> dict
```

## 功能

接收第三段构造出的 `context`，调用项目已有统一 LLM 分析器，返回结构化分析结果。

输出通常包括：

- 情绪评分；
- 趋势判断；
- 操作建议；
- 决策类型；
- 置信度；
- 仪表盘；
- 技术分析；
- 风险提示；
- 总结；
- 使用模型；
- 完整性校验结果。

## 命令行调用

从股票代码直接完成四段流程：

```bash
python extracted_core/stock_llm_analysis_service.py 600519 --days 120 --tail 60 --recent-tail 10
```

显示进度：

```bash
python extracted_core/stock_llm_analysis_service.py 600519 --progress
```

传入外部新闻上下文：

```bash
python extracted_core/stock_llm_analysis_service.py 600519 --news-context "近期白酒板块承压，市场关注渠道库存与价格倒挂。"
```

## 基于上下文文件调用

先生成上下文：

```bash
python extracted_core/stock_analysis_context_service.py 600519 --days 120 --tail 60 --recent-tail 10 > /tmp/ctx_600519.json
```

再只运行 LLM 分析：

```bash
python extracted_core/stock_llm_analysis_service.py --context-file /tmp/ctx_600519.json
```

## Python 调用

方式一：从第三段结果调用。

```python
from extracted_core.stock_analysis_context_service import build_context_from_code
from extracted_core.stock_llm_analysis_service import analyze_with_llm

context_result = build_context_from_code("600519")
llm_result = analyze_with_llm(context_result)

print(llm_result["model_used"])
print(llm_result["result"]["trend_prediction"])
print(llm_result["result"]["operation_advice"])
print(llm_result["result"]["analysis_summary"])
```

方式二：一行完成代码到 LLM 分析。

```python
from extracted_core.stock_llm_analysis_service import analyze_code_with_llm

output = analyze_code_with_llm(
    "600519",
    days=120,
    daily_tail=60,
    recent_tail=10,
    include_chip=False,
    include_fundamental=False,
)

print(output["llm_result"]["result"]["decision_type"])
```

## 典型输出结构

```json
{
  "success": true,
  "stage": "analyze_with_llm",
  "code": "600519",
  "name": "贵州茅台",
  "query_id": "...",
  "elapsed_seconds": 31.98,
  "model_used": "deepseek/deepseek-v4-flash",
  "integrity": {
    "checked": true,
    "passed": true,
    "missing_fields": []
  },
  "result": {
    "sentiment_score": 25,
    "trend_prediction": "看空",
    "operation_advice": "减持/观望",
    "decision_type": "sell",
    "analysis_summary": "..."
  }
}
```

## 注意事项

- 该层只负责 LLM 分析，不生成日报文件；
- 不发送飞书、企业微信或其他通知；
- 不执行回测；
- 使用哪个模型由 `.env` 中 `LITELLM_MODEL` 决定；
- 若 `model_used=deepseek/deepseek-v4-flash`，说明 DeepSeek 调用链路生效；
- 若 `integrity.passed=true` 且 `missing_fields=[]`，说明结构化结果通过完整性检查。

---

# 遗留单股完整分析适配器

## 文件

```text
extracted_core/single_stock_service.py
```

## 主要函数

```python
analyze_single_stock(
    code: str,
    *,
    force_refresh: bool = False,
    report_type: str = "full",
) -> dict
```

## 功能

该文件是从原 `daily_stock_analysis` 思路保留下来的“完整单股分析管线”适配器，目标是把：

```text
stock code
    ↓
原项目 StockAnalysisPipeline.fetch_and_save_stock_data()
    ↓
原项目 StockAnalysisPipeline.analyze_stock()
    ↓
JSON-like dict
```

包装为稳定字典输出。

## 当前状态

- 该入口依赖原项目未完整迁移的 `src.core.pipeline` 和 `src.enums.ReportType`。
- 在当前 `stock-analyst` 最小迁移环境中，它不是已验证可运行链路。
- 当前已验证链路仍以四段式服务为准：
  - `stock_identity_service.py`
  - `stock_market_data_service.py`
  - `stock_analysis_context_service.py`
  - `stock_llm_analysis_service.py`
- 除非后续明确补齐原项目完整 pipeline，否则不要把 `single_stock_service.py` 作为对外承诺能力。

## 命令行调用

```bash
python extracted_core/single_stock_service.py 600519
```

预期边界：

```text
当前项目可能因缺少 src.core.pipeline 直接失败；
该命令只用于记录遗留入口和后续迁移参考，不作为当前验收命令。
```

---

# 推荐组合方式

## 只解析股票代码

```python
from extracted_core.stock_identity_service import resolve_stock_identity

identity = resolve_stock_identity("600519")
```

## 只获取行情

```python
from extracted_core.stock_market_data_service import get_stock_market_data

market_data = get_stock_market_data(
    "600519",
    include_chip=False,
    include_fundamental=False,
)
```

## 只构造上下文

```python
from extracted_core.stock_analysis_context_service import build_context_from_code

context_result = build_context_from_code("600519")
```

## 完整分析但不推送

```python
from extracted_core.stock_llm_analysis_service import analyze_code_with_llm

result = analyze_code_with_llm("600519")
```

## 分层组合

```python
from extracted_core.stock_identity_service import resolve_stock_identity
from extracted_core.stock_market_data_service import get_stock_market_data
from extracted_core.stock_analysis_context_service import build_analysis_context
from extracted_core.stock_llm_analysis_service import analyze_with_llm

identity = resolve_stock_identity("600519")

market_data = get_stock_market_data(
    identity,
    days=120,
    daily_tail=60,
    include_chip=False,
    include_fundamental=False,
)

context_result = build_analysis_context(market_data)

llm_result = analyze_with_llm(context_result)

print(llm_result["result"]["analysis_summary"])
```

---

# 验收命令

## 第一段

```bash
python extracted_core/stock_identity_service.py 600519
```

## 第二段

```bash
python extracted_core/stock_market_data_service.py 600519 --days 120 --tail 20 --no-chip --no-fundamental
```

## 第三段

```bash
python extracted_core/stock_analysis_context_service.py 600519 --days 120 --tail 60 --recent-tail 10
```

## 第四段

```bash
python extracted_core/stock_analysis_context_service.py 600519 --days 120 --tail 60 --recent-tail 10 > /tmp/ctx_600519.json
python extracted_core/stock_llm_analysis_service.py --context-file /tmp/ctx_600519.json
```

或直接：

```bash
python extracted_core/stock_llm_analysis_service.py 600519 --days 120 --tail 60 --recent-tail 10
```

---

# 当前拆分边界

这些功能已经被纳入 `extracted_core/`：

```text
股票代码解析
股票名称查询
市场/交易所识别
日线行情获取
实时行情获取
市场快照构造
技术上下文构造
LLM 结构化分析
```

这些功能暂未纳入 `extracted_core/`：

```text
WebUI
FastAPI 服务
飞书推送
企业微信推送
报告文件生成
自动回测
定时任务
大盘复盘
完整新闻搜索链路
数据库写入
```

如后续需要，可以继续单独拆分为新的服务层。
