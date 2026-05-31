"""
storage/models.py
系统全局数据模型，所有模块共享此契约，不得在其他地方重复定义业务结构。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ── 枚举 ────────────────────────────────────────────────

class TrendDirection(str, Enum):
    BULLISH  = "bullish"   # 看涨
    BEARISH  = "bearish"   # 看跌
    SIDEWAYS = "sideways"  # 震荡


class Timeframe(str, Enum):
    SHORT  = "short"   # 短期（数日）
    MID    = "mid"     # 中期（数周）
    LONG   = "long"    # 长期（数月）


class ActionType(str, Enum):
    """
    技术动作类型。

    注意：这里表示基于图形结构的客观技术动作，
    不直接等同于用户最终操作指令。
    """
    PULLBACK_BUY = "pullback_buy"          # 回踩支撑低吸
    BREAKOUT_BUY = "breakout_buy"          # 突破确认买入
    REDUCE_POSITION = "reduce_position"    # 压力区减仓
    TAKE_PROFIT = "take_profit"            # 目标位止盈参考
    STOP_LOSS = "stop_loss"                # 止损 / 风控位
    WAIT_OBSERVE = "wait_observe"          # 观望


class LevelType(str, Enum):
    SUPPORT = "support"        # 支撑位 / 支撑区
    RESISTANCE = "resistance"  # 压力位 / 压力区


class LevelStrength(str, Enum):
    WEAK = "weak"
    MEDIUM = "medium"
    STRONG = "strong"


class DecisionConditionStatus(str, Enum):
    MET = "met"
    UNMET = "unmet"
    UNKNOWN = "unknown"


class StockCycleStage(str, Enum):
    UPTREND = "uptrend"
    PULLBACK_IN_UPTREND = "pullback_in_uptrend"
    BREAKOUT_ATTEMPT = "breakout_attempt"
    SIDEWAYS_BASE = "sideways_base"
    BOTTOMING_ATTEMPT = "bottoming_attempt"
    DOWNTREND = "downtrend"
    OVEREXTENDED = "overextended"
    UNKNOWN = "unknown"


class DecisionStance(str, Enum):
    AVOID = "avoid"
    WATCH = "watch"
    WAIT_FOR_CONFIRMATION = "wait_for_confirmation"
    QUALIFIED_WATCHLIST = "qualified_watchlist"
    HOLD_WITH_RISK_CONTROL = "hold_with_risk_control"
    REDUCE_RISK = "reduce_risk"


class RiskSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    BLOCK = "block"


class RiskTolerance(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TradeStyle(str, Enum):
    SHORT_SWING = "short_swing"
    MID_TREND = "mid_trend"
    LONG_POSITION = "long_position"
    T_TRADE = "t_trade"


class PositionAction(str, Enum):
    KEEP_EMPTY = "keep_empty"
    SMALL_TRIAL = "small_trial"
    HOLD_OBSERVE = "hold_observe"
    HOLD_WITH_RISK_CONTROL = "hold_with_risk_control"
    BATCH_TAKE_PROFIT = "batch_take_profit"
    REDUCE_EXPOSURE = "reduce_exposure"
    AVOID_ADDING = "avoid_adding"


class ExitTriggerType(str, Enum):
    TECHNICAL_BREAKDOWN = "technical_breakdown"
    PROFIT_PROTECTION = "profit_protection"
    LOGIC_INVALIDATION = "logic_invalidation"
    RISK_EVENT = "risk_event"
    T_TRADE_FAILURE = "t_trade_failure"
    DATA_GAP = "data_gap"


# ── 子模型 ──────────────────────────────────────────────

class TechnicalLevel(BaseModel):
    """支撑位或压力位的结构化表示。"""
    level_type: LevelType
    lower_price: Optional[float] = None
    upper_price: Optional[float] = None
    price_zone: Optional[str] = None
    reference: Optional[str] = None       # 如 MA30、MA120、前高、前低、密集成交区
    strength: LevelStrength = LevelStrength.MEDIUM
    rationale: str

    @field_validator("price_zone", "reference", "rationale", mode="before")
    @classmethod
    def strip_text_fields(cls, v: str | None) -> str | None:
        return v.strip() if isinstance(v, str) else v

    @model_validator(mode="after")
    def validate_price_range(self) -> "TechnicalLevel":
        if (
            self.lower_price is not None
            and self.upper_price is not None
            and self.lower_price > self.upper_price
        ):
            raise ValueError("lower_price 不能大于 upper_price")
        return self


class PricePoint(BaseModel):
    """单个技术交易参考区间。"""
    action_type: ActionType

    # 新结构化字段
    lower_price: Optional[float] = None
    upper_price: Optional[float] = None
    price_zone: Optional[str] = None
    reference_level: Optional[str] = None   # 如 MA30、MA120、前高、前低、支撑区、压力区
    condition: Optional[str] = None         # 如 放量突破并站稳、缩量回踩不破

    rationale: str
    timeframe: Timeframe = Timeframe.SHORT

    # 兼容旧字段：旧版本只有 price。后续稳定后可以移除。
    price: Optional[float] = None

    @field_validator(
        "price_zone",
        "reference_level",
        "condition",
        "rationale",
        mode="before",
    )
    @classmethod
    def strip_text_fields(cls, v: str | None) -> str | None:
        return v.strip() if isinstance(v, str) else v

    @model_validator(mode="after")
    def normalize_and_validate_price_range(self) -> "PricePoint":
        """
        兼容旧 price 字段，并校验价格区间。

        - 如果只给了 price，则自动转为 lower_price=upper_price=price；
        - 如果只给了 lower_price 或 upper_price，则自动补齐为单点区间；
        - 如果上下界同时存在，则要求 lower_price <= upper_price。
        """
        if self.price is not None and self.lower_price is None and self.upper_price is None:
            self.lower_price = self.price
            self.upper_price = self.price

        if self.lower_price is not None and self.upper_price is None:
            self.upper_price = self.lower_price

        if self.upper_price is not None and self.lower_price is None:
            self.lower_price = self.upper_price

        if (
            self.lower_price is not None
            and self.upper_price is not None
            and self.lower_price > self.upper_price
        ):
            raise ValueError("lower_price 不能大于 upper_price")

        return self


class TechnicalSignal(BaseModel):
    """识别到的技术信号"""
    name: str           # 如 "MA5/MA20 金叉"、"MACD 顶背离"
    description: str    # 信号说明
    bullish: bool       # True = 看涨信号，False = 看跌信号


class TrendForecast(BaseModel):
    """趋势预测（LLM 核心输出）"""
    direction: TrendDirection
    confidence: float = Field(ge=0.0, le=1.0)   # 置信度 0-1
    reasoning: str                               # 判断依据


class DecisionCondition(BaseModel):
    """决策规则中的单个条件判断。"""

    name: str
    status: DecisionConditionStatus
    rationale: str
    data: dict[str, Any] = Field(default_factory=dict)


class StockCycleAssessment(BaseModel):
    """个股技术周期判断。"""

    stage: StockCycleStage
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str
    conditions: list[DecisionCondition] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)


class EntryConditionAssessment(BaseModel):
    """进场条件判断。"""

    overall_status: DecisionConditionStatus
    conditions: list[DecisionCondition] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)
    rationale: str


class RiskItem(BaseModel):
    """避雷清单中的单个风险项。"""

    name: str
    severity: RiskSeverity
    rationale: str
    source: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class RiskChecklist(BaseModel):
    """避雷清单。Phase A/B 只登记行情可见风险和未接入的数据缺口。"""

    hard_blocks: list[RiskItem] = Field(default_factory=list)
    warnings: list[RiskItem] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)


class SectorSelectionAssessment(BaseModel):
    """板块选择判断。"""

    overall_status: DecisionConditionStatus
    primary_boards: list[str] = Field(default_factory=list)
    strong_sectors: list[str] = Field(default_factory=list)
    weak_sectors: list[str] = Field(default_factory=list)
    matched_strong_boards: list[str] = Field(default_factory=list)
    matched_weak_boards: list[str] = Field(default_factory=list)
    conditions: list[DecisionCondition] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)
    rationale: str


class StockSelectionAssessment(BaseModel):
    """选股标准判断。"""

    overall_status: DecisionConditionStatus
    conditions: list[DecisionCondition] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)
    rationale: str


class DecisionRuleMetadata(BaseModel):
    """决策规则版本元数据。"""

    ruleset_name: str
    version: str
    schema_version: str
    enabled_modules: list[str] = Field(default_factory=list)


class PositionContext(BaseModel):
    """用户持仓上下文。所有字段均由用户主动提供或上层显式传入。"""

    cost_price: float | None = Field(default=None, gt=0)
    position_pct: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="当前仓位比例，0.0 表示空仓，1.0 表示满仓。",
    )
    holding_days: int | None = Field(default=None, ge=0)
    risk_tolerance: RiskTolerance = RiskTolerance.MEDIUM
    trade_style: TradeStyle = TradeStyle.MID_TREND
    planned_support_price: float | None = Field(default=None, gt=0)
    planned_stop_price: float | None = Field(default=None, gt=0)
    planned_take_profit_price: float | None = Field(default=None, gt=0)


class ExitTrigger(BaseModel):
    """卖出或降风险触发器。"""

    trigger_type: ExitTriggerType
    severity: RiskSeverity
    name: str
    rationale: str
    action_hint: str
    data: dict[str, Any] = Field(default_factory=dict)


class FailurePlan(BaseModel):
    """买错、卖飞、接早和风险事件的预案。"""

    invalidation_conditions: list[str] = Field(default_factory=list)
    stop_adding_conditions: list[str] = Field(default_factory=list)
    profit_protection_conditions: list[str] = Field(default_factory=list)
    t_trade_failure_rules: list[str] = Field(default_factory=list)
    emergency_risk_rules: list[str] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)


class PositionControlPlan(BaseModel):
    """基于决策判断和用户持仓上下文生成的仓位控制参考。"""

    action: PositionAction
    current_position_pct: float | None = None
    target_position_min_pct: float | None = Field(default=None, ge=0.0, le=1.0)
    target_position_max_pct: float | None = Field(default=None, ge=0.0, le=1.0)
    profit_loss_pct: float | None = None
    rationale: str
    controls: list[str] = Field(default_factory=list)
    exit_triggers: list[ExitTrigger] = Field(default_factory=list)
    failure_plan: FailurePlan | None = None
    missing_data: list[str] = Field(default_factory=list)


class DecisionAssessment(BaseModel):
    """
    基于外部行情上下文生成的结构化决策参考。

    该模型用于规则化判断周期和进场条件，不构成确定性交易指令。
    """

    ticker: str
    name: str | None = None
    assessed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    data_date: str | None = None
    price: float | None = None

    stock_cycle: StockCycleAssessment
    entry_conditions: EntryConditionAssessment
    sector_selection: SectorSelectionAssessment | None = None
    stock_selection: StockSelectionAssessment | None = None
    risk_checklist: RiskChecklist
    position_context: PositionContext | None = None
    position_plan: PositionControlPlan | None = None

    final_stance: DecisionStance
    confidence: float = Field(ge=0.0, le=1.0)
    summary: str
    suggested_focus: list[str] = Field(default_factory=list)
    data_quality: dict[str, Any] = Field(default_factory=dict)
    rule_version: str = "decision_rules_v1"
    rule_metadata: DecisionRuleMetadata | None = None

    @field_validator("ticker", mode="before")
    @classmethod
    def normalize_decision_ticker(cls, v: str) -> str:
        return str(v).strip().upper()


# ── 主模型 ──────────────────────────────────────────────

class StockAnalysis(BaseModel):
    """
    一次完整的股票截图分析结果。
    analyzer.py 生成，database.py 持久化，conversation.py 作为上下文使用。
    """
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    ticker: str = Field(description="股票代码，大写，如 AAPL")
    analyzed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    image_path: Optional[str] = None

    # 图形价格锚点
    current_price: Optional[float] = Field(
        default=None,
        description="从图中读取的当前价、最新价或最新收盘价；不可读时为 None。",
    )

    # LLM 结构化输出
    forecast: TrendForecast
    support_levels: list[TechnicalLevel] = Field(default_factory=list)
    resistance_levels: list[TechnicalLevel] = Field(default_factory=list)
    buy_points: list[PricePoint] = Field(default_factory=list)
    sell_points: list[PricePoint] = Field(default_factory=list)
    signals: list[TechnicalSignal] = Field(default_factory=list)
    summary: str = Field(description="面向用户的自然语言总结，200 字以内")

    # 调试保留
    raw_llm_response: str = Field(exclude=True)

    @field_validator("ticker", mode="before")
    @classmethod
    def normalize_ticker(cls, v: str) -> str:
        return v.strip().upper()

    @model_validator(mode="before")
    @classmethod
    def fill_legacy_price_point_action_types(cls, data):
        """
        兼容旧版 buy_points / sell_points。

        旧版本 PricePoint 只有 price，没有 action_type。当前模型保留旧 price
        字段兼容，同时在 StockAnalysis 边界按列表语义补齐默认动作类型。
        """
        if not isinstance(data, dict):
            return data

        for item in data.get("buy_points") or []:
            if isinstance(item, dict) and not item.get("action_type"):
                item["action_type"] = ActionType.PULLBACK_BUY.value

        for item in data.get("sell_points") or []:
            if isinstance(item, dict) and not item.get("action_type"):
                item["action_type"] = ActionType.REDUCE_POSITION.value

        return data

    def to_history_snippet(self) -> str:
        """生成供下次分析使用的历史摘要片段（单次）"""
        date_str = self.analyzed_at.strftime("%Y-%m-%d")
        direction = self.forecast.direction.value
        confidence = f"{self.forecast.confidence:.0%}"
        return (
            f"[{date_str}] 趋势={direction}（置信度 {confidence}）"
            f"，判断依据：{self.forecast.reasoning[:80]}…"
        )


# ── 对话模型 ────────────────────────────────────────────

class ChatMessage(BaseModel):
    """多轮对话中的单条消息（对应 Claude API message 格式）"""
    role: str
    content: str


class ConversationSession(BaseModel):
    """一次分析后的多轮对话会话"""
    analysis_id: str
    ticker: str
    messages: list[ChatMessage] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class MarketIndexState(BaseModel):
    """大盘指数近一年位置判断。"""

    index_code: str
    index_name: str
    data_date: str | None = None
    price: float | None = None
    pct_chg: float | None = None
    year_high: float | None = None
    year_low: float | None = None
    year_position_pct: float | None = Field(default=None, ge=0.0, le=1.0)
    drawdown_from_year_high_pct: float | None = None
    rebound_from_year_low_pct: float | None = None
    ma20: float | None = None
    ma60: float | None = None
    low_point_status: str
    low_point_label: str
    trend_label: str
    brief: str
    sample_days: int = 0
    missing_data: list[str] = Field(default_factory=list)
    data_quality: dict[str, Any] = Field(default_factory=dict)


class ExternalMarketSummary(BaseModel):
    """
    基于股票代码和外部行情上下文生成的结构化总结。

    该模型用于“代码行情分析”旁路功能，不替代 StockAnalysis。
    """
    ticker: str
    name: str | None = None
    data_date: str | None = None
    price: float | None = None

    direction: TrendDirection
    confidence: float = Field(ge=0.0, le=1.0)

    headline: str
    key_observations: list[str] = Field(default_factory=list)
    opportunity_notes: list[str] = Field(default_factory=list)
    risk_notes: list[str] = Field(default_factory=list)
    suggested_focus: list[str] = Field(default_factory=list)
    summary: str

    raw_llm_response: str = Field(exclude=True)

    @field_validator("ticker", mode="before")
    @classmethod
    def normalize_ticker(cls, v: str) -> str:
        return str(v).strip().upper()

    @field_validator("confidence", mode="before")
    @classmethod
    def normalize_confidence(cls, v):
        """
        兼容 LLM 偶发输出百分制置信度。
        目标格式仍然是 0.0-1.0。
        """
        if isinstance(v, str):
            text = v.strip().replace("%", "")
            try:
                value = float(text)
            except ValueError:
                return v
        else:
            value = v

        if isinstance(value, (int, float)) and 1 < value <= 100:
            return value / 100

        return value


class ExternalMarketToday(BaseModel):
    """外部行情上下文中的当前行情块。"""

    model_config = ConfigDict(extra="allow")

    price: float | None = None
    close: float | None = None
    realtime_price: float | None = None
    open: float | None = None
    high: float | None = None
    low: float | None = None
    pre_close: float | None = None
    pct_chg: float | None = None
    change_amount: float | None = None
    volume: float | None = None
    amount: float | None = None
    volume_ratio: float | None = None
    turnover_rate: float | None = None
    amplitude: float | None = None
    pe_ratio: float | None = None
    pb_ratio: float | None = None
    ma5: float | None = None
    ma10: float | None = None
    ma20: float | None = None
    ma60: float | None = None
    bias_ma5: float | None = None
    bias_ma10: float | None = None
    bias_ma20: float | None = None
    bias_ma60: float | None = None


class ExternalMarketStatus(BaseModel):
    """外部行情上下文中的技术状态块。"""

    model_config = ConfigDict(extra="allow")

    ma_status: str | None = None
    volume_status: str | None = None
    bias_status: str | None = None
    trend_score: float | None = None


class ExternalSupportResistance(BaseModel):
    """外部行情上下文中的支撑压力块。"""

    model_config = ConfigDict(extra="allow")

    support_level: float | None = None
    resistance_level: float | None = None
    recent_high: float | None = None
    recent_low: float | None = None
    drawdown_from_recent_high_pct: float | None = None
    rebound_from_recent_low_pct: float | None = None


class ExternalMarketFlags(BaseModel):
    """外部行情上下文中的多空标记块。"""

    model_config = ConfigDict(extra="allow")

    bullish_flags: list[Any] = Field(default_factory=list)
    risk_flags: list[Any] = Field(default_factory=list)


class ExternalDataQuality(BaseModel):
    """外部行情上下文中的数据质量块。"""

    model_config = ConfigDict(extra="allow")

    success: bool | None = None
    daily_source: str | None = None
    realtime_source: str | None = None
    daily_rows_total: int | None = None
    daily_rows_returned: int | None = None
    has_realtime_quote: bool | None = None
    price_source: str | None = None
    errors: list[Any] = Field(default_factory=list)


class ExternalDailyReference(BaseModel):
    """外部行情上下文中保留的日线参考块。"""

    model_config = ConfigDict(extra="allow")

    latest_daily_date: str | None = None
    latest_daily_close: float | None = None
    latest_daily_open: float | None = None
    latest_daily_high: float | None = None
    latest_daily_low: float | None = None
    latest_daily_pct_chg: float | None = None


class ExternalCompactContext(BaseModel):
    """adapter 输出给代码行情总结使用的稳定精简上下文。"""

    model_config = ConfigDict(extra="allow")

    code: str | None = None
    stock_name: str | None = None
    display_code: str | None = None
    market: str | None = None
    exchange: str | None = None
    date: str | None = None
    today: ExternalMarketToday = Field(default_factory=ExternalMarketToday)
    status: ExternalMarketStatus = Field(default_factory=ExternalMarketStatus)
    support_resistance: ExternalSupportResistance = Field(default_factory=ExternalSupportResistance)
    flags: ExternalMarketFlags = Field(default_factory=ExternalMarketFlags)
    data_quality: ExternalDataQuality = Field(default_factory=ExternalDataQuality)
    daily_reference: ExternalDailyReference = Field(default_factory=ExternalDailyReference)
    optional_context: dict[str, Any] = Field(default_factory=dict)
    updated_at: str | None = None


class ExternalCompactContextResult(BaseModel):
    """adapter 顶层返回结构，保持 dict 调用方式但提供 schema 校验。"""

    model_config = ConfigDict(extra="allow")

    success: bool
    ticker: str
    source: str | None = None
    error: Any = None
    context: ExternalCompactContext = Field(default_factory=ExternalCompactContext)
