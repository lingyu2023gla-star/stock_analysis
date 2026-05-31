"""
Rule-based stock decision assessment.

The rule engine stays fail-open: when sector, fundamental, or risk-enhancement
data is missing, the assessment records a data gap instead of blocking the
technical decision path.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from stock_analyst.decision.position import assess_position_control
from stock_analyst.decision.rule_config import DEFAULT_RULE_CONFIG, STABLE_ENTRY_PATTERN_ALIASES
from stock_analyst.storage.models import (
    DecisionAssessment,
    DecisionCondition,
    DecisionConditionStatus,
    DecisionRuleMetadata,
    DecisionStance,
    EntryConditionAssessment,
    PositionContext,
    RiskChecklist,
    RiskItem,
    RiskSeverity,
    SectorSelectionAssessment,
    StockSelectionAssessment,
    StockCycleAssessment,
    StockCycleStage,
)

RULESET_NAME = "stock_decision_rules"
RULE_VERSION = "decision_rules_v3"
DECISION_SCHEMA_VERSION = "decision_assessment_v3"
ENABLED_RULE_MODULES = [
    "cycle",
    "entry",
    "entry_pattern",
    "sector_selection",
    "stock_selection",
    "risk_checklist",
    "position_control",
    "exit_failure_plan",
]


def assess_decision_from_context(
    compact_context: dict[str, Any],
    position_context: PositionContext | dict[str, Any] | None = None,
) -> DecisionAssessment:
    """Build a structured decision assessment from compact external context."""
    context = compact_context or {}
    today = _dict(context.get("today"))
    data_quality = _dict(context.get("data_quality"))
    normalized_position = _normalize_position_context(position_context)

    price = _first_float(today, "realtime_price", "price", "close")
    stock_cycle = assess_stock_cycle(context)
    entry_conditions = assess_entry_conditions(context)
    sector_selection = assess_sector_selection(context)
    stock_selection = assess_stock_selection(context)
    risk_checklist = assess_risk_checklist(context)
    final_stance = infer_final_stance(
        stock_cycle=stock_cycle,
        entry_conditions=entry_conditions,
        risk_checklist=risk_checklist,
    )

    confidence = _combine_confidence(
        stock_cycle,
        entry_conditions,
        risk_checklist,
        sector_selection,
        stock_selection,
    )
    suggested_focus = _build_suggested_focus(
        stock_cycle,
        entry_conditions,
        risk_checklist,
        sector_selection,
        stock_selection,
    )
    position_plan = None
    if normalized_position is not None:
        position_plan = assess_position_control(
            position_context=normalized_position,
            price=price,
            stock_cycle=stock_cycle,
            entry_conditions=entry_conditions,
            risk_checklist=risk_checklist,
            final_stance=final_stance,
        )
        final_stance = _refine_final_stance_with_position(final_stance, position_plan.action.value)

    return DecisionAssessment(
        ticker=str(context.get("code") or context.get("display_code") or "").strip(),
        name=context.get("stock_name"),
        assessed_at=datetime.now(timezone.utc),
        data_date=context.get("date"),
        price=price,
        stock_cycle=stock_cycle,
        entry_conditions=entry_conditions,
        sector_selection=sector_selection,
        stock_selection=stock_selection,
        risk_checklist=risk_checklist,
        position_context=normalized_position,
        position_plan=position_plan,
        final_stance=final_stance,
        confidence=confidence,
        summary=_build_summary(final_stance, stock_cycle, entry_conditions, risk_checklist),
        suggested_focus=suggested_focus,
        data_quality=data_quality,
        rule_version=RULE_VERSION,
        rule_metadata=get_rule_metadata(),
    )


def get_rule_metadata() -> DecisionRuleMetadata:
    """Return current decision rule metadata for UI, logs, and regression tests."""
    return DecisionRuleMetadata(
        ruleset_name=RULESET_NAME,
        version=RULE_VERSION,
        schema_version=DECISION_SCHEMA_VERSION,
        enabled_modules=ENABLED_RULE_MODULES,
    )


def assess_stock_cycle(compact_context: dict[str, Any]) -> StockCycleAssessment:
    """Assess stock cycle stage from trend, moving averages, and price location."""
    context = compact_context or {}
    today = _dict(context.get("today"))
    status = _dict(context.get("status"))
    sr = _dict(context.get("support_resistance"))

    price = _first_float(today, "realtime_price", "price", "close")
    ma5 = _to_float(today.get("ma5"))
    ma10 = _to_float(today.get("ma10"))
    ma20 = _to_float(today.get("ma20"))
    ma60 = _to_float(today.get("ma60"))
    trend_score = _to_float(status.get("trend_score"))
    bias_ma5 = _to_float(today.get("bias_ma5"))
    bias_ma20 = _to_float(today.get("bias_ma20"))
    volume_status = _text(status.get("volume_status"))
    recent_low = _to_float(sr.get("recent_low"))
    resistance = _to_float(sr.get("resistance_level"))
    rebound_from_low = _to_float(sr.get("rebound_from_recent_low_pct"))

    conditions = [
        _condition(
            "price_above_ma20",
            _compare_status(price, ma20, ">"),
            "价格站上 MA20 说明短中期结构有修复基础。",
            {"price": price, "ma20": ma20},
        ),
        _condition(
            "short_ma_bullish_alignment",
            _alignment_status(ma5, ma10, ma20, bullish=True),
            "MA5 > MA10 > MA20 是短期上升通道的基础条件。",
            {"ma5": ma5, "ma10": ma10, "ma20": ma20},
        ),
        _condition(
            "short_ma_bearish_alignment",
            _alignment_status(ma5, ma10, ma20, bullish=False),
            "MA5 < MA10 < MA20 说明短期下降通道仍未修复。",
            {"ma5": ma5, "ma10": ma10, "ma20": ma20},
        ),
    ]

    missing_data: list[str] = []
    if ma60 is None:
        missing_data.append("MA60 未接入，无法确认 60 日均线条件。")
    if price is None:
        missing_data.append("当前价格缺失，无法判断周期。")
    if trend_score is None:
        missing_data.append("trend_score 缺失，周期判断置信度降低。")

    if price is None:
        return StockCycleAssessment(
            stage=StockCycleStage.UNKNOWN,
            confidence=0.1,
            rationale="缺少当前价格，无法进行周期判断。",
            conditions=conditions,
            missing_data=missing_data,
        )

    if _is_overextended(bias_ma5, bias_ma20):
        return StockCycleAssessment(
            stage=StockCycleStage.OVEREXTENDED,
            confidence=0.72,
            rationale="价格相对短中期均线乖离偏高，存在追高和回撤风险。",
            conditions=conditions,
            missing_data=missing_data,
        )

    if _is_breakout_attempt(price, resistance, volume_status):
        return StockCycleAssessment(
            stage=StockCycleStage.BREAKOUT_ATTEMPT,
            confidence=0.72,
            rationale="价格接近或突破压力区，且量能状态支持突破尝试。",
            conditions=conditions,
            missing_data=missing_data,
        )

    if _is_bullish_alignment(price, ma5, ma10, ma20, trend_score):
        return StockCycleAssessment(
            stage=StockCycleStage.UPTREND,
            confidence=0.82 if ma60 is not None else 0.72,
            rationale="价格和短期均线呈多头排列，符合上升通道基础特征。",
            conditions=conditions,
            missing_data=missing_data,
        )

    if _is_pullback_in_uptrend(price, ma5, ma10, ma20):
        return StockCycleAssessment(
            stage=StockCycleStage.PULLBACK_IN_UPTREND,
            confidence=0.68,
            rationale="短期均线仍偏多，但价格回踩短均线，属于上升通道中的回撤观察。",
            conditions=conditions,
            missing_data=missing_data,
        )

    if _is_downtrend(price, ma5, ma10, ma20, trend_score):
        return StockCycleAssessment(
            stage=StockCycleStage.DOWNTREND,
            confidence=0.82,
            rationale="价格位于关键短中期均线下方，且均线结构偏空，下降通道风险较高。",
            conditions=conditions,
            missing_data=missing_data,
        )

    if _is_bottoming_attempt(price, ma20, recent_low, rebound_from_low):
        return StockCycleAssessment(
            stage=StockCycleStage.BOTTOMING_ATTEMPT,
            confidence=0.58,
            rationale="价格从近期低点出现修复迹象，但尚不足以确认重新进入上升通道。",
            conditions=conditions,
            missing_data=missing_data,
        )

    if _is_sideways_base(price, ma20, trend_score):
        return StockCycleAssessment(
            stage=StockCycleStage.SIDEWAYS_BASE,
            confidence=0.56,
            rationale="价格围绕 MA20 附近波动，趋势分数中性，偏横盘观察。",
            conditions=conditions,
            missing_data=missing_data,
        )

    return StockCycleAssessment(
        stage=StockCycleStage.UNKNOWN,
        confidence=0.4,
        rationale="现有价格、均线和趋势分数不足以归类为明确周期。",
        conditions=conditions,
        missing_data=missing_data,
    )


def assess_entry_conditions(compact_context: dict[str, Any]) -> EntryConditionAssessment:
    """Assess entry conditions emphasized by the decision notes."""
    context = compact_context or {}
    today = _dict(context.get("today"))
    status = _dict(context.get("status"))
    flags = _dict(context.get("flags"))
    sr = _dict(context.get("support_resistance"))

    price = _first_float(today, "realtime_price", "price", "close")
    ma5 = _to_float(today.get("ma5"))
    ma10 = _to_float(today.get("ma10"))
    ma20 = _to_float(today.get("ma20"))
    ma60 = _to_float(today.get("ma60"))
    volume_ratio = _to_float(today.get("volume_ratio"))
    pct_chg = _to_float(today.get("pct_chg"))
    recent_high = _to_float(sr.get("recent_high"))
    risk_flags = _list(flags.get("risk_flags"))
    entry_patterns = _extract_entry_patterns(context)

    conditions = [
        _condition(
            "price_above_ma60",
            _compare_status(price, ma60, ">"),
            "站上 MA60 是下降通道修复后的重要确认条件。",
            {"price": price, "ma60": ma60},
        ),
        _condition(
            "price_above_ma20",
            _compare_status(price, ma20, ">"),
            "价格至少需要站上 MA20，才具备短中期修复基础。",
            {"price": price, "ma20": ma20},
        ),
        _condition(
            "short_ma_bullish_alignment",
            _alignment_status(ma5, ma10, ma20, bullish=True),
            "短期均线多头排列可视为上升通道的基础确认。",
            {"ma5": ma5, "ma10": ma10, "ma20": ma20},
        ),
        _condition(
            "volume_confirmation",
            _volume_confirmation_status(volume_ratio, pct_chg),
            "放量上涨或温和量能配合有助于确认启动有效性。",
            {"volume_ratio": volume_ratio, "pct_chg": pct_chg, "volume_status": status.get("volume_status")},
        ),
        _condition(
            "avoid_chasing_recent_high",
            _avoid_chasing_status(price, recent_high, pct_chg),
            "接近近期高点且涨幅过大时，追高风险上升。",
            {"price": price, "recent_high": recent_high, "pct_chg": pct_chg},
        ),
        _condition(
            "no_basic_risk_flags",
            DecisionConditionStatus.MET if not risk_flags else DecisionConditionStatus.UNMET,
            "行情上下文未出现基础风险标记时，技术进场条件才更可信。",
            {"risk_flags": risk_flags},
        ),
        _condition(
            "stable_entry_pattern_confirmed",
            _entry_pattern_status(entry_patterns),
            "W 底、圆弧底、狠跌后震荡和 V 型反转属于更稳健的入场结构，但仍需均线、量能和风险条件配合。",
            {"entry_patterns": entry_patterns},
        ),
    ]

    missing_data = []
    if ma60 is None:
        missing_data.append("MA60 未接入，进场确认只能降级为等待确认。")
    if volume_ratio is None:
        missing_data.append("量比缺失，无法确认量能配合。")
    if recent_high is None:
        missing_data.append("近期高点缺失，无法判断追高风险。")
    if not entry_patterns:
        missing_data.append("稳健入场形态未接入或未识别：W 底、圆弧底、狠跌后震荡、V 型反转。")

    overall = _infer_entry_overall(conditions)
    if ma60 is None and overall == DecisionConditionStatus.MET:
        overall = DecisionConditionStatus.UNKNOWN

    return EntryConditionAssessment(
        overall_status=overall,
        conditions=conditions,
        missing_data=missing_data,
        rationale=_entry_rationale(overall),
    )


def assess_sector_selection(compact_context: dict[str, Any]) -> SectorSelectionAssessment:
    """Assess sector selection from board rankings and optional stock-board membership."""
    context = compact_context or {}
    sector_context = _extract_sector_context(context)
    primary_boards = _extract_primary_boards(sector_context)
    strong_sectors = _sector_names(sector_context.get("top"))
    weak_sectors = _sector_names(sector_context.get("bottom"))

    matched_strong = _matched_names(primary_boards, strong_sectors)
    matched_weak = _matched_names(primary_boards, weak_sectors)

    has_rankings = bool(strong_sectors or weak_sectors)
    has_membership = bool(primary_boards)

    conditions = [
        _condition(
            "sector_rankings_available",
            DecisionConditionStatus.MET if has_rankings else DecisionConditionStatus.UNKNOWN,
            "板块涨跌榜可用于判断市场主线强弱。",
            {"strong_sectors": strong_sectors, "weak_sectors": weak_sectors},
        ),
        _condition(
            "stock_board_membership_available",
            DecisionConditionStatus.MET if has_membership else DecisionConditionStatus.UNKNOWN,
            "个股所属板块可用于判断是否贴近当前市场主线。",
            {"primary_boards": primary_boards},
        ),
        _condition(
            "matched_strong_sector",
            _sector_match_status(matched_strong, has_rankings, has_membership),
            "个股所属板块出现在领涨板块中，说明板块选择更有合力。",
            {"matched_strong_boards": matched_strong},
        ),
        _condition(
            "avoid_weak_sector",
            _avoid_weak_sector_status(matched_weak, has_rankings, has_membership),
            "个股所属板块若处于领跌区域，应降低候选优先级。",
            {"matched_weak_boards": matched_weak},
        ),
    ]

    missing_data: list[str] = []
    if not has_rankings:
        missing_data.append("板块涨跌榜未接入或无有效数据。")
    if not has_membership:
        missing_data.append("个股所属板块未接入，无法确认是否处于市场主线。")

    overall = _infer_sector_overall(conditions)
    return SectorSelectionAssessment(
        overall_status=overall,
        primary_boards=primary_boards,
        strong_sectors=strong_sectors,
        weak_sectors=weak_sectors,
        matched_strong_boards=matched_strong,
        matched_weak_boards=matched_weak,
        conditions=conditions,
        missing_data=missing_data,
        rationale=_sector_rationale(overall, matched_strong, matched_weak),
    )


def assess_stock_selection(compact_context: dict[str, Any]) -> StockSelectionAssessment:
    """Assess stock-selection standards beyond entry timing."""
    context = compact_context or {}
    today = _dict(context.get("today"))
    status = _dict(context.get("status"))
    flags = _dict(context.get("flags"))
    fundamental = _extract_fundamental_context(context)

    price = _first_float(today, "realtime_price", "price", "close")
    ma20 = _to_float(today.get("ma20"))
    ma60 = _to_float(today.get("ma60"))
    volume_ratio = _to_float(today.get("volume_ratio"))
    turnover_rate = _to_float(today.get("turnover_rate"))
    trend_score = _to_float(status.get("trend_score"))
    risk_flags = _list(flags.get("risk_flags"))

    valuation = _block_data(fundamental, "valuation")
    growth = _block_data(fundamental, "growth")
    capital_flow = _block_data(fundamental, "capital_flow")

    pe_ratio = _to_float(valuation.get("pe_ratio"))
    pb_ratio = _to_float(valuation.get("pb_ratio"))
    revenue_yoy = _to_float(growth.get("revenue_yoy"))
    net_profit_yoy = _to_float(growth.get("net_profit_yoy"))
    roe = _to_float(growth.get("roe"))
    stock_flow = _dict(capital_flow.get("stock_flow"))
    main_net_inflow = _to_float(stock_flow.get("main_net_inflow"))

    conditions = [
        _condition(
            "trend_structure_pass",
            _trend_structure_status(price, ma20, ma60, trend_score),
            "选股优先选择处于 MA20/MA60 上方且趋势分数不弱的标的。",
            {"price": price, "ma20": ma20, "ma60": ma60, "trend_score": trend_score},
        ),
        _condition(
            "liquidity_active",
            _liquidity_status(volume_ratio, turnover_rate),
            "量比或换手率处于活跃区间时，交易计划更容易执行。",
            {"volume_ratio": volume_ratio, "turnover_rate": turnover_rate},
        ),
        _condition(
            "valuation_not_extreme",
            _valuation_status(pe_ratio, pb_ratio),
            "估值不过度极端，可降低基本面定价风险。",
            {"pe_ratio": pe_ratio, "pb_ratio": pb_ratio},
        ),
        _condition(
            "growth_not_deteriorating",
            _growth_status(revenue_yoy, net_profit_yoy, roe),
            "营收、利润或 ROE 未明显恶化时，技术信号更可信。",
            {"revenue_yoy": revenue_yoy, "net_profit_yoy": net_profit_yoy, "roe": roe},
        ),
        _condition(
            "capital_flow_not_negative",
            _capital_flow_status(main_net_inflow),
            "主力资金流不明显为负时，短中期承接更可靠。",
            {"main_net_inflow": main_net_inflow},
        ),
        _condition(
            "no_selection_risk_flags",
            DecisionConditionStatus.MET if not risk_flags else DecisionConditionStatus.UNMET,
            "选股标准要求没有基础技术风险标记。",
            {"risk_flags": risk_flags},
        ),
    ]

    missing_data: list[str] = []
    if volume_ratio is None and turnover_rate is None:
        missing_data.append("量比与换手率缺失，无法确认流动性标准。")
    if not _has_block_data(fundamental, "valuation"):
        missing_data.append("估值数据未接入，无法确认 PE/PB 风险。")
    if not _has_block_data(fundamental, "growth"):
        missing_data.append("成长与盈利数据未接入，无法确认业绩质量。")
    if not _has_block_data(fundamental, "capital_flow"):
        missing_data.append("资金流数据未接入，无法确认资金承接。")

    overall = _infer_stock_selection_overall(conditions)
    return StockSelectionAssessment(
        overall_status=overall,
        conditions=conditions,
        missing_data=missing_data,
        rationale=_stock_selection_rationale(overall),
    )


def assess_risk_checklist(compact_context: dict[str, Any]) -> RiskChecklist:
    """Build a risk checklist from technical, data-quality, and optional fundamental context."""
    context = compact_context or {}
    today = _dict(context.get("today"))
    flags = _dict(context.get("flags"))
    quality = _dict(context.get("data_quality"))
    fundamental = _extract_fundamental_context(context)

    warnings: list[RiskItem] = []
    hard_blocks: list[RiskItem] = []

    for item in _list(flags.get("risk_flags")):
        severity = RiskSeverity.BLOCK if _is_hard_risk_text(item) else RiskSeverity.WARNING
        target = hard_blocks if severity == RiskSeverity.BLOCK else warnings
        target.append(
            RiskItem(
                name="market_context_risk_flag",
                severity=severity,
                rationale=str(item),
                source="compact_context.flags.risk_flags",
            )
        )

    valuation = _block_data(fundamental, "valuation")
    pe_ratio = _to_float(valuation.get("pe_ratio"))
    pb_ratio = _to_float(valuation.get("pb_ratio"))
    if pe_ratio is not None and pe_ratio >= DEFAULT_RULE_CONFIG.high_pe_ratio:
        warnings.append(
            RiskItem(
                name="high_pe_ratio",
                severity=RiskSeverity.WARNING,
                rationale="PE 处于高位，若缺少业绩兑现容易出现估值回撤。",
                source="fundamental_context.valuation.pe_ratio",
                data={"pe_ratio": pe_ratio},
            )
        )
    if pb_ratio is not None and pb_ratio >= DEFAULT_RULE_CONFIG.high_pb_ratio:
        warnings.append(
            RiskItem(
                name="high_pb_ratio",
                severity=RiskSeverity.WARNING,
                rationale="PB 处于高位，需警惕资产定价过热。",
                source="fundamental_context.valuation.pb_ratio",
                data={"pb_ratio": pb_ratio},
            )
        )

    growth = _block_data(fundamental, "growth")
    revenue_yoy = _to_float(growth.get("revenue_yoy"))
    net_profit_yoy = _to_float(growth.get("net_profit_yoy"))
    roe = _to_float(growth.get("roe"))
    if net_profit_yoy is not None and net_profit_yoy <= DEFAULT_RULE_CONFIG.weak_net_profit_yoy:
        warnings.append(
            RiskItem(
                name="profit_growth_deterioration",
                severity=RiskSeverity.WARNING,
                rationale="净利润同比明显下滑，需降低技术进场信号权重。",
                source="fundamental_context.growth.net_profit_yoy",
                data={"net_profit_yoy": net_profit_yoy},
            )
        )
    if revenue_yoy is not None and revenue_yoy <= DEFAULT_RULE_CONFIG.weak_revenue_yoy:
        warnings.append(
            RiskItem(
                name="revenue_growth_deterioration",
                severity=RiskSeverity.WARNING,
                rationale="营收同比明显下滑，说明基本面动能偏弱。",
                source="fundamental_context.growth.revenue_yoy",
                data={"revenue_yoy": revenue_yoy},
            )
        )
    if roe is not None and roe < 0:
        warnings.append(
            RiskItem(
                name="negative_roe",
                severity=RiskSeverity.WARNING,
                rationale="ROE 为负，盈利质量存在风险。",
                source="fundamental_context.growth.roe",
                data={"roe": roe},
            )
        )

    earnings = _block_data(fundamental, "earnings")
    report = _dict(earnings.get("financial_report"))
    operating_cash_flow = _to_float(report.get("operating_cash_flow"))
    net_profit_parent = _to_float(report.get("net_profit_parent"))
    if (
        operating_cash_flow is not None
        and operating_cash_flow < 0
        and net_profit_parent is not None
        and net_profit_parent > 0
    ):
        warnings.append(
            RiskItem(
                name="profit_cashflow_divergence",
                severity=RiskSeverity.WARNING,
                rationale="利润为正但经营现金流为负，需警惕利润质量。",
                source="fundamental_context.earnings.financial_report",
                data={"operating_cash_flow": operating_cash_flow, "net_profit_parent": net_profit_parent},
            )
        )

    capital_flow = _block_data(fundamental, "capital_flow")
    stock_flow = _dict(capital_flow.get("stock_flow"))
    main_net_inflow = _to_float(stock_flow.get("main_net_inflow"))
    if main_net_inflow is not None and main_net_inflow < 0:
        warnings.append(
            RiskItem(
                name="negative_main_capital_flow",
                severity=RiskSeverity.WARNING,
                rationale="主力资金净流出，短线承接需要观察。",
                source="fundamental_context.capital_flow.stock_flow.main_net_inflow",
                data={"main_net_inflow": main_net_inflow},
            )
        )

    dragon_tiger = _block_data(fundamental, "dragon_tiger")
    recent_count = _to_float(dragon_tiger.get("recent_count"))
    if recent_count is not None and recent_count >= DEFAULT_RULE_CONFIG.high_dragon_tiger_count:
        warnings.append(
            RiskItem(
                name="frequent_dragon_tiger_activity",
                severity=RiskSeverity.WARNING,
                rationale="近期多次上榜龙虎榜，交易波动和资金博弈风险较高。",
                source="fundamental_context.dragon_tiger.recent_count",
                data={"recent_count": recent_count},
            )
        )

    pct_chg = _to_float(today.get("pct_chg"))
    volume_ratio = _to_float(today.get("volume_ratio"))
    if (
        pct_chg is not None
        and volume_ratio is not None
        and pct_chg < DEFAULT_RULE_CONFIG.heavy_drop_pct
        and volume_ratio >= DEFAULT_RULE_CONFIG.heavy_drop_volume_ratio
    ):
        warnings.append(
            RiskItem(
                name="heavy_volume_drop",
                severity=RiskSeverity.WARNING,
                rationale="放量下跌说明短线抛压偏强，进场条件需要降级。",
                source="today.volume_ratio/today.pct_chg",
                data={"pct_chg": pct_chg, "volume_ratio": volume_ratio},
            )
        )

    errors = _list(quality.get("errors"))
    if errors:
        warnings.append(
            RiskItem(
                name="data_quality_errors",
                severity=RiskSeverity.WARNING,
                rationale="行情上下文存在数据错误，判断置信度需要降低。",
                source="data_quality.errors",
                data={"errors": errors},
            )
        )

    missing_data = ["公告/减持风险未接入。"]
    if not _has_fundamental_context(fundamental):
        missing_data.append("F10 财务、资金流和板块增强数据未接入或未启用。")
    else:
        if not _has_block_data(fundamental, "valuation"):
            missing_data.append("估值数据缺失，无法检查高估值风险。")
        if not _has_block_data(fundamental, "growth"):
            missing_data.append("业绩增长数据缺失，无法检查成长风险。")
        if not _has_block_data(fundamental, "dragon_tiger"):
            missing_data.append("龙虎榜数据缺失，无法检查短线资金博弈风险。")
    if not hard_blocks:
        missing_data.append("ST、退市风险、监管处罚等硬风险仍依赖外部风险标记。")

    return RiskChecklist(
        hard_blocks=hard_blocks,
        warnings=warnings,
        missing_data=missing_data,
    )


def infer_final_stance(
    stock_cycle: StockCycleAssessment,
    entry_conditions: EntryConditionAssessment,
    risk_checklist: RiskChecklist,
) -> DecisionStance:
    """Infer final stance from cycle, entry, and risk blocks."""
    if risk_checklist.hard_blocks:
        return DecisionStance.AVOID

    if stock_cycle.stage == StockCycleStage.DOWNTREND:
        return DecisionStance.AVOID

    if stock_cycle.stage == StockCycleStage.OVEREXTENDED:
        return DecisionStance.WATCH

    if entry_conditions.overall_status == DecisionConditionStatus.UNMET:
        return DecisionStance.WAIT_FOR_CONFIRMATION

    if (
        entry_conditions.overall_status == DecisionConditionStatus.MET
        and stock_cycle.stage
        in {
            StockCycleStage.UPTREND,
            StockCycleStage.PULLBACK_IN_UPTREND,
            StockCycleStage.BREAKOUT_ATTEMPT,
        }
    ):
        return DecisionStance.QUALIFIED_WATCHLIST

    if stock_cycle.stage in {StockCycleStage.SIDEWAYS_BASE, StockCycleStage.BOTTOMING_ATTEMPT}:
        return DecisionStance.WAIT_FOR_CONFIRMATION

    return DecisionStance.WATCH


def _condition(
    name: str,
    status: DecisionConditionStatus,
    rationale: str,
    data: dict[str, Any],
) -> DecisionCondition:
    return DecisionCondition(name=name, status=status, rationale=rationale, data=data)


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _extract_fundamental_context(context: dict[str, Any]) -> dict[str, Any]:
    optional = _dict(context.get("optional_context"))
    fundamental = context.get("fundamental_context") or optional.get("fundamental_context")
    return _dict(fundamental)


def _extract_sector_context(context: dict[str, Any]) -> dict[str, Any]:
    fundamental = _extract_fundamental_context(context)
    boards_block = _dict(fundamental.get("boards"))
    boards_data = _dict(boards_block.get("data"))

    sector_context = _dict(context.get("sector_context"))
    stock_boards = (
        context.get("stock_boards")
        or sector_context.get("stock_boards")
        or boards_data.get("stock_boards")
        or boards_data.get("belong_boards")
        or boards_data.get("primary_boards")
        or []
    )

    top = (
        sector_context.get("top")
        or boards_data.get("top")
        or _dict(boards_data.get("sector_rankings")).get("top")
        or []
    )
    bottom = (
        sector_context.get("bottom")
        or boards_data.get("bottom")
        or _dict(boards_data.get("sector_rankings")).get("bottom")
        or []
    )

    return {
        "stock_boards": stock_boards,
        "top": top,
        "bottom": bottom,
    }


def _extract_entry_patterns(context: dict[str, Any]) -> list[str]:
    candidates: list[Any] = []
    flags = _dict(context.get("flags"))
    technical = _dict(context.get("technical_features"))

    for key in ("entry_patterns", "patterns", "technical_patterns"):
        candidates.extend(_list(context.get(key)))

    for key in ("entry_patterns", "patterns", "technical_patterns"):
        candidates.extend(_list(technical.get(key)))

    candidates.extend(_list(flags.get("bullish_flags")))

    result: list[str] = []
    for item in candidates:
        label = _normalize_entry_pattern(item)
        if label and label not in result:
            result.append(label)
    return result


def _normalize_entry_pattern(value: Any) -> str | None:
    if isinstance(value, dict):
        raw = value.get("name") or value.get("pattern") or value.get("type") or value.get("label")
    else:
        raw = value

    text = str(raw or "").strip()
    if not text:
        return None

    normalized = text.lower().replace(" ", "").replace("_", "").replace("-", "")
    for label, aliases in STABLE_ENTRY_PATTERN_ALIASES:
        if any(alias in normalized for alias in aliases):
            return label
    return None


def _block_data(fundamental: dict[str, Any], block_name: str) -> dict[str, Any]:
    block = _dict(fundamental.get(block_name))
    return _dict(block.get("data"))


def _has_fundamental_context(fundamental: dict[str, Any]) -> bool:
    status = str(fundamental.get("status") or "").strip().lower()
    return bool(fundamental) and status not in {"", "not_supported", "failed"}


def _has_block_data(fundamental: dict[str, Any], block_name: str) -> bool:
    return bool(_block_data(fundamental, block_name))


def _extract_primary_boards(sector_context: dict[str, Any]) -> list[str]:
    boards = sector_context.get("stock_boards")
    result: list[str] = []
    for item in _list(boards):
        if isinstance(item, dict):
            name = item.get("name") or item.get("board_name") or item.get("板块名称") or item.get("板块")
        else:
            name = item
        text = str(name or "").strip()
        if text and text not in result:
            result.append(text)
    return result


def _sector_names(items: Any) -> list[str]:
    result: list[str] = []
    for item in _list(items):
        if isinstance(item, dict):
            name = item.get("name") or item.get("板块名称") or item.get("板块") or item.get("industry")
        else:
            name = item
        text = str(name or "").strip()
        if text and text not in result:
            result.append(text)
    return result


def _matched_names(left: list[str], right: list[str]) -> list[str]:
    matches: list[str] = []
    for board in left:
        for sector in right:
            if board == sector or board in sector or sector in board:
                if board not in matches:
                    matches.append(board)
    return matches


def _is_hard_risk_text(value: Any) -> bool:
    text = str(value).lower()
    hard_keywords = ["退市", "st", "*st", "重大违法", "监管处罚", "立案调查", "财务造假"]
    return any(keyword in text for keyword in hard_keywords)


def _normalize_position_context(
    position_context: PositionContext | dict[str, Any] | None,
) -> PositionContext | None:
    if position_context is None:
        return None
    if isinstance(position_context, PositionContext):
        return position_context
    return PositionContext.model_validate(position_context)


def _refine_final_stance_with_position(
    final_stance: DecisionStance,
    position_action: str,
) -> DecisionStance:
    if position_action == "reduce_exposure":
        return DecisionStance.REDUCE_RISK
    if position_action in {"hold_with_risk_control", "batch_take_profit"}:
        return DecisionStance.HOLD_WITH_RISK_CONTROL
    return final_stance


def _text(value: Any) -> str:
    return str(value or "").strip().lower()


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _first_float(mapping: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = _to_float(mapping.get(key))
        if value is not None:
            return value
    return None


def _compare_status(
    left: float | None,
    right: float | None,
    operator: str,
) -> DecisionConditionStatus:
    if left is None or right is None:
        return DecisionConditionStatus.UNKNOWN
    if operator == ">":
        return DecisionConditionStatus.MET if left > right else DecisionConditionStatus.UNMET
    raise ValueError(f"Unsupported operator: {operator}")


def _alignment_status(
    ma5: float | None,
    ma10: float | None,
    ma20: float | None,
    *,
    bullish: bool,
) -> DecisionConditionStatus:
    if ma5 is None or ma10 is None or ma20 is None:
        return DecisionConditionStatus.UNKNOWN
    if bullish:
        return DecisionConditionStatus.MET if ma5 > ma10 > ma20 else DecisionConditionStatus.UNMET
    return DecisionConditionStatus.MET if ma5 < ma10 < ma20 else DecisionConditionStatus.UNMET


def _is_overextended(bias_ma5: float | None, bias_ma20: float | None) -> bool:
    return bool((bias_ma5 is not None and bias_ma5 >= 8) or (bias_ma20 is not None and bias_ma20 >= 15))


def _is_breakout_attempt(price: float, resistance: float | None, volume_status: str) -> bool:
    if resistance is None or resistance <= 0:
        return False
    has_volume = any(token in volume_status for token in ["放量", "active", "strong", "increase"])
    return price >= resistance * 0.995 and has_volume


def _is_bullish_alignment(
    price: float,
    ma5: float | None,
    ma10: float | None,
    ma20: float | None,
    trend_score: float | None,
) -> bool:
    if ma5 is None or ma10 is None or ma20 is None:
        return False
    trend_ok = trend_score is None or trend_score >= 3
    return price > ma5 > ma10 > ma20 and trend_ok


def _is_pullback_in_uptrend(
    price: float,
    ma5: float | None,
    ma10: float | None,
    ma20: float | None,
) -> bool:
    if ma5 is None or ma10 is None or ma20 is None:
        return False
    return ma5 >= ma10 >= ma20 and ma20 <= price < ma5


def _is_downtrend(
    price: float,
    ma5: float | None,
    ma10: float | None,
    ma20: float | None,
    trend_score: float | None,
) -> bool:
    bearish_ma = ma5 is not None and ma10 is not None and ma20 is not None and ma5 < ma10 < ma20 and price < ma20
    bearish_score = trend_score is not None and trend_score <= -5 and (ma20 is None or price < ma20)
    return bearish_ma or bearish_score


def _is_bottoming_attempt(
    price: float,
    ma20: float | None,
    recent_low: float | None,
    rebound_from_low: float | None,
) -> bool:
    if ma20 is None or recent_low is None:
        return False
    rebound_ok = rebound_from_low is not None and rebound_from_low >= 5
    return price > recent_low and price >= ma20 * 0.98 and rebound_ok


def _is_sideways_base(price: float, ma20: float | None, trend_score: float | None) -> bool:
    if ma20 is None or ma20 == 0:
        return False
    near_ma20 = abs(price - ma20) / ma20 <= 0.03
    trend_neutral = trend_score is None or -4 <= trend_score <= 4
    return near_ma20 and trend_neutral


def _volume_confirmation_status(
    volume_ratio: float | None,
    pct_chg: float | None,
) -> DecisionConditionStatus:
    if volume_ratio is None:
        return DecisionConditionStatus.UNKNOWN
    pct_chg = pct_chg or 0.0
    if volume_ratio >= 1.2 and pct_chg >= 0:
        return DecisionConditionStatus.MET
    if volume_ratio < 0.7 or pct_chg < -2:
        return DecisionConditionStatus.UNMET
    return DecisionConditionStatus.UNKNOWN


def _avoid_chasing_status(
    price: float | None,
    recent_high: float | None,
    pct_chg: float | None,
) -> DecisionConditionStatus:
    if price is None or recent_high is None or recent_high <= 0:
        return DecisionConditionStatus.UNKNOWN
    pct_chg = pct_chg or 0.0
    if price >= recent_high * 0.98 and pct_chg >= 5:
        return DecisionConditionStatus.UNMET
    return DecisionConditionStatus.MET


def _entry_pattern_status(entry_patterns: list[str]) -> DecisionConditionStatus:
    if not entry_patterns:
        return DecisionConditionStatus.UNKNOWN
    return DecisionConditionStatus.MET


def _sector_match_status(
    matched_strong: list[str],
    has_rankings: bool,
    has_membership: bool,
) -> DecisionConditionStatus:
    if not has_rankings or not has_membership:
        return DecisionConditionStatus.UNKNOWN
    return DecisionConditionStatus.MET if matched_strong else DecisionConditionStatus.UNKNOWN


def _avoid_weak_sector_status(
    matched_weak: list[str],
    has_rankings: bool,
    has_membership: bool,
) -> DecisionConditionStatus:
    if not has_rankings or not has_membership:
        return DecisionConditionStatus.UNKNOWN
    return DecisionConditionStatus.UNMET if matched_weak else DecisionConditionStatus.MET


def _infer_sector_overall(conditions: list[DecisionCondition]) -> DecisionConditionStatus:
    by_name = {condition.name: condition.status for condition in conditions}
    if by_name.get("avoid_weak_sector") == DecisionConditionStatus.UNMET:
        return DecisionConditionStatus.UNMET
    if by_name.get("matched_strong_sector") == DecisionConditionStatus.MET:
        return DecisionConditionStatus.MET
    if by_name.get("sector_rankings_available") == DecisionConditionStatus.MET:
        return DecisionConditionStatus.UNKNOWN
    return DecisionConditionStatus.UNKNOWN


def _sector_rationale(
    status: DecisionConditionStatus,
    matched_strong: list[str],
    matched_weak: list[str],
) -> str:
    if status == DecisionConditionStatus.MET:
        return f"所属板块与当前领涨方向匹配：{'、'.join(matched_strong)}。"
    if status == DecisionConditionStatus.UNMET:
        return f"所属板块处于领跌方向：{'、'.join(matched_weak)}，应降低优先级。"
    return "板块热度或个股所属板块信息不足，暂不能确认是否处于市场主线。"


def _trend_structure_status(
    price: float | None,
    ma20: float | None,
    ma60: float | None,
    trend_score: float | None,
) -> DecisionConditionStatus:
    if price is None or ma20 is None or ma60 is None:
        return DecisionConditionStatus.UNKNOWN
    trend_score = 0.0 if trend_score is None else trend_score
    if price > ma20 and price > ma60 and trend_score >= 0:
        return DecisionConditionStatus.MET
    if price < ma20 or trend_score <= -5:
        return DecisionConditionStatus.UNMET
    return DecisionConditionStatus.UNKNOWN


def _liquidity_status(
    volume_ratio: float | None,
    turnover_rate: float | None,
) -> DecisionConditionStatus:
    if volume_ratio is None and turnover_rate is None:
        return DecisionConditionStatus.UNKNOWN
    if (volume_ratio is not None and volume_ratio >= 1.0) or (
        turnover_rate is not None and 1 <= turnover_rate <= 12
    ):
        return DecisionConditionStatus.MET
    if (volume_ratio is not None and volume_ratio < 0.6) or (
        turnover_rate is not None and turnover_rate > 20
    ):
        return DecisionConditionStatus.UNMET
    return DecisionConditionStatus.UNKNOWN


def _valuation_status(pe_ratio: float | None, pb_ratio: float | None) -> DecisionConditionStatus:
    if pe_ratio is None and pb_ratio is None:
        return DecisionConditionStatus.UNKNOWN
    if (
        (pe_ratio is not None and pe_ratio >= DEFAULT_RULE_CONFIG.high_pe_ratio)
        or (pb_ratio is not None and pb_ratio >= DEFAULT_RULE_CONFIG.high_pb_ratio)
    ):
        return DecisionConditionStatus.UNMET
    return DecisionConditionStatus.MET


def _growth_status(
    revenue_yoy: float | None,
    net_profit_yoy: float | None,
    roe: float | None,
) -> DecisionConditionStatus:
    if revenue_yoy is None and net_profit_yoy is None and roe is None:
        return DecisionConditionStatus.UNKNOWN
    if (
        (revenue_yoy is not None and revenue_yoy <= DEFAULT_RULE_CONFIG.weak_revenue_yoy)
        or (net_profit_yoy is not None and net_profit_yoy <= DEFAULT_RULE_CONFIG.weak_net_profit_yoy)
        or (roe is not None and roe < 0)
    ):
        return DecisionConditionStatus.UNMET
    return DecisionConditionStatus.MET


def _capital_flow_status(main_net_inflow: float | None) -> DecisionConditionStatus:
    if main_net_inflow is None:
        return DecisionConditionStatus.UNKNOWN
    return DecisionConditionStatus.MET if main_net_inflow >= 0 else DecisionConditionStatus.UNMET


def _infer_stock_selection_overall(conditions: list[DecisionCondition]) -> DecisionConditionStatus:
    by_name = {condition.name: condition.status for condition in conditions}
    blocking = {
        "trend_structure_pass",
        "valuation_not_extreme",
        "growth_not_deteriorating",
        "no_selection_risk_flags",
    }
    if any(by_name.get(name) == DecisionConditionStatus.UNMET for name in blocking):
        return DecisionConditionStatus.UNMET
    if all(
        by_name.get(name) == DecisionConditionStatus.MET
        for name in ["trend_structure_pass", "liquidity_active"]
    ):
        return DecisionConditionStatus.MET
    return DecisionConditionStatus.UNKNOWN


def _stock_selection_rationale(status: DecisionConditionStatus) -> str:
    if status == DecisionConditionStatus.MET:
        return "趋势结构和流动性满足选股基础标准，可继续结合进场条件观察。"
    if status == DecisionConditionStatus.UNMET:
        return "部分核心选股标准未通过，应降低候选优先级。"
    return "部分选股数据缺失或尚未确认，当前只能作为观察候选。"


def _infer_entry_overall(conditions: list[DecisionCondition]) -> DecisionConditionStatus:
    by_name = {condition.name: condition.status for condition in conditions}
    required_unmet = {
        "price_above_ma20",
        "short_ma_bullish_alignment",
        "avoid_chasing_recent_high",
        "no_basic_risk_flags",
    }
    if any(by_name.get(name) == DecisionConditionStatus.UNMET for name in required_unmet):
        return DecisionConditionStatus.UNMET

    if by_name.get("price_above_ma60") == DecisionConditionStatus.UNMET:
        return DecisionConditionStatus.UNMET

    if all(
        by_name.get(name) == DecisionConditionStatus.MET
        for name in ["price_above_ma60", "price_above_ma20", "short_ma_bullish_alignment"]
    ):
        return DecisionConditionStatus.MET

    return DecisionConditionStatus.UNKNOWN


def _entry_rationale(status: DecisionConditionStatus) -> str:
    if status == DecisionConditionStatus.MET:
        return "主要进场确认条件已满足，可进入观察池，但仍需避雷清单复核。"
    if status == DecisionConditionStatus.UNMET:
        return "关键进场条件尚未满足，当前更适合等待确认。"
    return "部分关键条件缺失或未完全确认，当前应降级为观察。"


def _combine_confidence(
    stock_cycle: StockCycleAssessment,
    entry_conditions: EntryConditionAssessment,
    risk_checklist: RiskChecklist,
    sector_selection: SectorSelectionAssessment | None = None,
    stock_selection: StockSelectionAssessment | None = None,
) -> float:
    known_conditions = [
        condition
        for condition in entry_conditions.conditions
        if condition.status != DecisionConditionStatus.UNKNOWN
    ]
    extra_conditions = []
    if sector_selection is not None:
        extra_conditions.extend(sector_selection.conditions)
    if stock_selection is not None:
        extra_conditions.extend(stock_selection.conditions)
    known_extra = [
        condition for condition in extra_conditions if condition.status != DecisionConditionStatus.UNKNOWN
    ]
    known_ratio = (len(known_conditions) + len(known_extra)) / max(
        len(entry_conditions.conditions) + len(extra_conditions),
        1,
    )
    penalty = 0.08 if risk_checklist.warnings else 0.0
    value = stock_cycle.confidence * 0.65 + known_ratio * 0.35 - penalty
    return max(0.0, min(1.0, round(value, 2)))


def _build_suggested_focus(
    stock_cycle: StockCycleAssessment,
    entry_conditions: EntryConditionAssessment,
    risk_checklist: RiskChecklist,
    sector_selection: SectorSelectionAssessment | None = None,
    stock_selection: StockSelectionAssessment | None = None,
) -> list[str]:
    focus = [
        "确认价格能否持续站稳 MA20/MA60。",
        "观察量能是否支持突破或修复，而不是单日脉冲。",
    ]
    if stock_cycle.stage == StockCycleStage.DOWNTREND:
        focus.append("下降通道中优先等待止跌结构，不用跌幅替代底部确认。")
    if entry_conditions.overall_status != DecisionConditionStatus.MET:
        focus.append("等待进场条件从 unknown/unmet 转为 met 后再提高优先级。")
    entry_pattern = next(
        (
            condition
            for condition in entry_conditions.conditions
            if condition.name == "stable_entry_pattern_confirmed"
        ),
        None,
    )
    if entry_pattern is not None and entry_pattern.status != DecisionConditionStatus.MET:
        focus.append("重点观察是否形成 W 底、圆弧底、狠跌后震荡或 V 型反转等稳健入场结构。")
    if sector_selection is not None and sector_selection.overall_status != DecisionConditionStatus.MET:
        focus.append("补充或复核所属板块与市场领涨方向是否匹配。")
    if stock_selection is not None and stock_selection.overall_status != DecisionConditionStatus.MET:
        focus.append("用估值、业绩、资金流和流动性标准过滤候选股。")
    if risk_checklist.missing_data:
        focus.append("补充公告、减持、F10 财务和 ST/退市风险检查。")
    return focus


def _build_summary(
    final_stance: DecisionStance,
    stock_cycle: StockCycleAssessment,
    entry_conditions: EntryConditionAssessment,
    risk_checklist: RiskChecklist,
) -> str:
    if final_stance == DecisionStance.AVOID:
        return f"当前周期为 {stock_cycle.stage.value}，不满足上升通道优先原则，暂不进入候选。"
    if final_stance == DecisionStance.QUALIFIED_WATCHLIST:
        return "周期与主要进场条件较匹配，可进入观察池，但仍需补充公告和基本面避雷。"
    if final_stance == DecisionStance.WAIT_FOR_CONFIRMATION:
        return f"当前进场条件为 {entry_conditions.overall_status.value}，更适合等待技术确认。"
    if final_stance == DecisionStance.REDUCE_RISK:
        return "结合当前持仓与周期风险，仓位控制应优先降低单票暴露。"
    if final_stance == DecisionStance.HOLD_WITH_RISK_CONTROL:
        return "结合当前持仓与技术结构，可继续观察，但需要明确风险边界。"
    if final_stance == DecisionStance.WATCH and risk_checklist.warnings:
        return "存在技术或数据风险提示，当前仅适合观察，不宜追高。"
    return "现有数据不足以形成明确结论，当前保持观察。"
