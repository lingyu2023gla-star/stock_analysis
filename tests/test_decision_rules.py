"""
tests/test_decision_rules.py

覆盖 Phase A/B 的结构化决策规则：周期判断、进场条件和单股入口。
"""

from __future__ import annotations

import pytest

from stock_analyst.decision.analyzer import DecisionAnalysisError, analyze_decision_by_code
from stock_analyst.decision.rules import assess_decision_from_context
from stock_analyst.storage.models import (
    DecisionConditionStatus,
    DecisionStance,
    ExitTriggerType,
    PositionAction,
    PositionContext,
    StockCycleStage,
    TradeStyle,
)


def _base_context(**overrides):
    context = {
        "code": "600980",
        "stock_name": "北矿科技",
        "date": "2026-05-29",
        "today": {
            "price": 12.0,
            "close": 12.0,
            "ma5": 11.0,
            "ma10": 10.5,
            "ma20": 10.0,
            "ma60": 9.5,
            "bias_ma5": 9.09,
            "bias_ma20": 20.0,
            "volume_ratio": 1.4,
            "pct_chg": 2.1,
        },
        "status": {
            "volume_status": "放量上涨",
            "trend_score": 8,
        },
        "support_resistance": {
            "support_level": 10.2,
            "resistance_level": 14.5,
            "recent_high": 15.0,
            "recent_low": 8.8,
            "rebound_from_recent_low_pct": 36.36,
        },
        "flags": {
            "bullish_flags": ["price_above_ma20"],
            "risk_flags": [],
        },
        "data_quality": {
            "success": True,
            "price_source": "daily",
            "errors": [],
        },
    }

    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(context.get(key), dict):
            context[key] = {**context[key], **value}
        else:
            context[key] = value

    return context


def test_assess_decision_marks_overextended_as_watch():
    """乖离过高时即使趋势偏强，也应避免被归入合格观察池。"""
    assessment = assess_decision_from_context(_base_context())

    assert assessment.stock_cycle.stage == StockCycleStage.OVEREXTENDED
    assert assessment.entry_conditions.overall_status == DecisionConditionStatus.MET
    assert assessment.final_stance == DecisionStance.WATCH
    assert assessment.ticker == "600980"
    assert assessment.rule_version == "decision_rules_v3"
    assert assessment.rule_metadata is not None
    assert "entry_pattern" in assessment.rule_metadata.enabled_modules
    assert "sector_selection" in assessment.rule_metadata.enabled_modules
    assert assessment.sector_selection is not None
    assert assessment.stock_selection is not None


def test_assess_decision_identifies_qualified_uptrend():
    """上升通道、MA60、量能和追高检查均满足时进入观察池。"""
    context = _base_context(
        today={
            "price": 11.2,
            "close": 11.2,
            "ma5": 10.8,
            "ma10": 10.3,
            "ma20": 9.9,
            "ma60": 9.1,
            "bias_ma5": 3.7,
            "bias_ma20": 13.13,
            "volume_ratio": 1.35,
            "pct_chg": 2.0,
        },
        support_resistance={
            "resistance_level": 13.8,
            "recent_high": 14.0,
        },
    )

    assessment = assess_decision_from_context(context)

    assert assessment.stock_cycle.stage == StockCycleStage.UPTREND
    assert assessment.entry_conditions.overall_status == DecisionConditionStatus.MET
    assert assessment.final_stance == DecisionStance.QUALIFIED_WATCHLIST


def test_assess_decision_avoids_downtrend():
    """下降通道直接降级为 avoid，不用跌幅替代底部确认。"""
    context = _base_context(
        today={
            "price": 8.0,
            "close": 8.0,
            "ma5": 8.5,
            "ma10": 9.0,
            "ma20": 10.0,
            "ma60": 11.0,
            "bias_ma5": -5.88,
            "bias_ma20": -20.0,
            "volume_ratio": 1.5,
            "pct_chg": -4.0,
        },
        status={
            "volume_status": "放量下跌",
            "trend_score": -8,
        },
        flags={"risk_flags": ["跌破 MA20"]},
    )

    assessment = assess_decision_from_context(context)

    assert assessment.stock_cycle.stage == StockCycleStage.DOWNTREND
    assert assessment.entry_conditions.overall_status == DecisionConditionStatus.UNMET
    assert assessment.final_stance == DecisionStance.AVOID
    assert assessment.risk_checklist.warnings


def test_assess_decision_missing_ma60_downgrades_entry_status():
    """MA60 缺失时不把进场条件误判为完全满足。"""
    context = _base_context(
        today={
            "price": 11.2,
            "close": 11.2,
            "ma5": 10.8,
            "ma10": 10.3,
            "ma20": 9.9,
            "bias_ma5": 3.7,
            "bias_ma20": 13.13,
            "volume_ratio": 1.35,
            "pct_chg": 2.0,
        },
    )
    context["today"].pop("ma60", None)

    assessment = assess_decision_from_context(context)

    assert assessment.entry_conditions.overall_status == DecisionConditionStatus.UNKNOWN
    assert assessment.final_stance == DecisionStance.WATCH
    assert "MA60 未接入，进场确认只能降级为等待确认。" in assessment.entry_conditions.missing_data


def test_entry_conditions_register_stable_entry_patterns():
    """W底、圆弧底、狠跌震荡和 V 型反转应作为稳健入场结构识别。"""
    context = _base_context(
        entry_patterns=["W底", "圆弧底", "狠跌震荡", "V型反转"],
        today={
            "price": 11.2,
            "close": 11.2,
            "ma5": 10.8,
            "ma10": 10.3,
            "ma20": 9.9,
            "ma60": 9.1,
            "bias_ma5": 3.7,
            "bias_ma20": 13.13,
            "volume_ratio": 1.35,
            "pct_chg": 2.0,
        },
    )

    assessment = assess_decision_from_context(context)
    condition = next(
        item
        for item in assessment.entry_conditions.conditions
        if item.name == "stable_entry_pattern_confirmed"
    )

    assert condition.status == DecisionConditionStatus.MET
    assert condition.data["entry_patterns"] == ["W 底", "圆弧底", "狠跌后震荡", "V 型反转"]


def test_entry_pattern_missing_is_data_gap_not_blocker():
    """没有形态识别数据时只登记缺口，不阻断原有进场判断。"""
    assessment = assess_decision_from_context(
        _base_context(
            today={
                "price": 11.2,
                "close": 11.2,
                "ma5": 10.8,
                "ma10": 10.3,
                "ma20": 9.9,
                "ma60": 9.1,
                "bias_ma5": 3.7,
                "bias_ma20": 13.13,
                "volume_ratio": 1.35,
                "pct_chg": 2.0,
            },
        )
    )
    condition = next(
        item
        for item in assessment.entry_conditions.conditions
        if item.name == "stable_entry_pattern_confirmed"
    )

    assert condition.status == DecisionConditionStatus.UNKNOWN
    assert assessment.entry_conditions.overall_status == DecisionConditionStatus.MET
    assert any("稳健入场形态未接入" in item for item in assessment.entry_conditions.missing_data)


def test_analyze_decision_by_code_uses_compact_context(monkeypatch):
    """单股入口调用 compact context，并返回结构化判断与原上下文。"""
    context = _base_context(
        today={
            "price": 11.2,
            "close": 11.2,
            "ma5": 10.8,
            "ma10": 10.3,
            "ma20": 9.9,
            "ma60": 9.1,
            "bias_ma5": 3.7,
            "bias_ma20": 13.13,
            "volume_ratio": 1.35,
            "pct_chg": 2.0,
        },
    )

    def fake_build_compact_external_context(code):
        return {
            "success": True,
            "ticker": code,
            "context": context,
        }

    monkeypatch.setattr(
        "stock_analyst.decision.analyzer.build_compact_external_context",
        fake_build_compact_external_context,
    )

    assessment, returned_context = analyze_decision_by_code("600980")

    assert returned_context is context
    assert assessment.ticker == "600980"
    assert assessment.final_stance == DecisionStance.QUALIFIED_WATCHLIST


def test_analyze_decision_by_code_raises_on_context_failure(monkeypatch):
    """外部行情上下文失败时抛出专用错误。"""

    def fake_build_compact_external_context(_code):
        return {
            "success": False,
            "ticker": "600980",
            "error": "mock failure",
        }

    monkeypatch.setattr(
        "stock_analyst.decision.analyzer.build_compact_external_context",
        fake_build_compact_external_context,
    )

    with pytest.raises(DecisionAnalysisError, match="mock failure"):
        analyze_decision_by_code("600980")


def test_empty_position_gets_small_trial_plan_when_entry_is_confirmed():
    """空仓且进场条件满足时，只给轻仓试错区间。"""
    context = _base_context(
        today={
            "price": 11.2,
            "close": 11.2,
            "ma5": 10.8,
            "ma10": 10.3,
            "ma20": 9.9,
            "ma60": 9.1,
            "bias_ma5": 3.7,
            "bias_ma20": 13.13,
            "volume_ratio": 1.35,
            "pct_chg": 2.0,
        },
    )

    assessment = assess_decision_from_context(
        context,
        position_context=PositionContext(position_pct=0.0),
    )

    assert assessment.position_plan is not None
    assert assessment.position_plan.action == PositionAction.SMALL_TRIAL
    assert assessment.position_plan.target_position_min_pct == 0.05
    assert assessment.position_plan.target_position_max_pct == 0.2
    assert assessment.final_stance == DecisionStance.QUALIFIED_WATCHLIST


def test_heavy_position_in_downtrend_gets_reduce_risk_plan():
    """重仓遇到下降通道时，最终姿态降级为降低风险暴露。"""
    context = _base_context(
        today={
            "price": 8.0,
            "close": 8.0,
            "ma5": 8.5,
            "ma10": 9.0,
            "ma20": 10.0,
            "ma60": 11.0,
            "bias_ma5": -5.88,
            "bias_ma20": -20.0,
            "volume_ratio": 1.5,
            "pct_chg": -4.0,
        },
        status={
            "volume_status": "放量下跌",
            "trend_score": -8,
        },
    )

    assessment = assess_decision_from_context(
        context,
        position_context={
            "cost_price": 10.0,
            "position_pct": 0.85,
            "holding_days": 20,
        },
    )

    assert assessment.position_plan is not None
    assert assessment.position_plan.action == PositionAction.REDUCE_EXPOSURE
    assert assessment.position_plan.profit_loss_pct == -20.0
    assert assessment.position_plan.target_position_max_pct == 0.3
    assert assessment.final_stance == DecisionStance.REDUCE_RISK


def test_light_position_without_confirmation_avoids_adding():
    """轻仓但 MA60 缺失或条件未确认时，不建议扩大仓位。"""
    context = _base_context(
        today={
            "price": 11.2,
            "close": 11.2,
            "ma5": 10.8,
            "ma10": 10.3,
            "ma20": 9.9,
            "bias_ma5": 3.7,
            "bias_ma20": 13.13,
            "volume_ratio": 1.35,
            "pct_chg": 2.0,
        },
    )
    context["today"].pop("ma60", None)

    assessment = assess_decision_from_context(
        context,
        position_context={"cost_price": 10.5, "position_pct": 0.1},
    )

    assert assessment.position_plan is not None
    assert assessment.position_plan.action == PositionAction.AVOID_ADDING
    assert assessment.position_plan.profit_loss_pct == 6.67
    assert assessment.position_plan.target_position_max_pct == 0.1


def test_analyze_decision_by_code_accepts_position_context(monkeypatch):
    """单股入口支持传入持仓上下文。"""
    context = _base_context(
        today={
            "price": 11.2,
            "close": 11.2,
            "ma5": 10.8,
            "ma10": 10.3,
            "ma20": 9.9,
            "ma60": 9.1,
            "bias_ma5": 3.7,
            "bias_ma20": 13.13,
            "volume_ratio": 1.35,
            "pct_chg": 2.0,
        },
    )

    def fake_build_compact_external_context(code):
        return {
            "success": True,
            "ticker": code,
            "context": context,
        }

    monkeypatch.setattr(
        "stock_analyst.decision.analyzer.build_compact_external_context",
        fake_build_compact_external_context,
    )

    assessment, _context = analyze_decision_by_code(
        "600980",
        position_context={"cost_price": 10.0, "position_pct": 0.5},
    )

    assert assessment.position_context is not None
    assert assessment.position_context.cost_price == 10.0
    assert assessment.position_plan is not None
    assert assessment.position_plan.action == PositionAction.HOLD_OBSERVE


def test_sector_and_stock_selection_use_fundamental_context():
    """板块、估值、成长和资金流数据可用时，应生成增强选择判断。"""
    context = _base_context(
        today={
            "price": 11.2,
            "close": 11.2,
            "ma5": 10.8,
            "ma10": 10.3,
            "ma20": 9.9,
            "ma60": 9.1,
            "bias_ma5": 3.7,
            "bias_ma20": 13.13,
            "volume_ratio": 1.35,
            "turnover_rate": 3.2,
            "pct_chg": 2.0,
        },
        optional_context={
            "fundamental_context": {
                "status": "ok",
                "valuation": {
                    "status": "ok",
                    "data": {"pe_ratio": 18.0, "pb_ratio": 2.1},
                },
                "growth": {
                    "status": "ok",
                    "data": {"revenue_yoy": 12.0, "net_profit_yoy": 18.0, "roe": 11.5},
                },
                "capital_flow": {
                    "status": "ok",
                    "data": {"stock_flow": {"main_net_inflow": 12000000}},
                },
                "boards": {
                    "status": "ok",
                    "data": {
                        "stock_boards": [{"name": "电力设备"}],
                        "top": [{"name": "电力设备", "change_pct": 3.2}],
                        "bottom": [{"name": "房地产", "change_pct": -2.4}],
                    },
                },
            },
        },
    )

    assessment = assess_decision_from_context(context)

    assert assessment.sector_selection is not None
    assert assessment.sector_selection.overall_status == DecisionConditionStatus.MET
    assert assessment.sector_selection.matched_strong_boards == ["电力设备"]
    assert assessment.stock_selection is not None
    assert assessment.stock_selection.overall_status == DecisionConditionStatus.MET
    assert "F10 财务、资金流和板块增强数据未接入或未启用。" not in assessment.risk_checklist.missing_data


def test_risk_checklist_uses_enhanced_fundamental_risks():
    """避雷清单应消费估值、成长、资金流和硬风险标记。"""
    context = _base_context(
        flags={"risk_flags": ["ST 风险提示"]},
        optional_context={
            "fundamental_context": {
                "status": "partial",
                "valuation": {
                    "status": "ok",
                    "data": {"pe_ratio": 120.0, "pb_ratio": 12.0},
                },
                "growth": {
                    "status": "ok",
                    "data": {"revenue_yoy": -25.0, "net_profit_yoy": -45.0, "roe": -3.0},
                },
                "earnings": {
                    "status": "ok",
                    "data": {
                        "financial_report": {
                            "net_profit_parent": 100000000,
                            "operating_cash_flow": -50000000,
                        }
                    },
                },
                "capital_flow": {
                    "status": "ok",
                    "data": {"stock_flow": {"main_net_inflow": -20000000}},
                },
                "dragon_tiger": {
                    "status": "ok",
                    "data": {"recent_count": 4},
                },
            },
        },
    )

    assessment = assess_decision_from_context(context)
    warning_names = {item.name for item in assessment.risk_checklist.warnings}

    assert assessment.final_stance == DecisionStance.AVOID
    assert assessment.risk_checklist.hard_blocks
    assert "high_pe_ratio" in warning_names
    assert "profit_growth_deterioration" in warning_names
    assert "negative_main_capital_flow" in warning_names
    assert "frequent_dragon_tiger_activity" in warning_names


def test_profit_position_gets_batch_take_profit_plan():
    """明显浮盈或乖离偏高时，仓位计划应补充分批止盈预案。"""
    context = _base_context(
        today={
            "price": 12.0,
            "close": 12.0,
            "ma5": 11.0,
            "ma10": 10.5,
            "ma20": 10.0,
            "ma60": 9.5,
            "bias_ma5": 4.0,
            "bias_ma20": 12.0,
            "volume_ratio": 1.2,
            "pct_chg": 1.5,
        },
    )

    assessment = assess_decision_from_context(
        context,
        position_context={
            "cost_price": 10.0,
            "position_pct": 0.5,
            "planned_take_profit_price": 11.8,
        },
    )

    assert assessment.position_plan is not None
    assert assessment.position_plan.action == PositionAction.BATCH_TAKE_PROFIT
    assert assessment.final_stance == DecisionStance.HOLD_WITH_RISK_CONTROL
    assert any(
        trigger.trigger_type == ExitTriggerType.PROFIT_PROTECTION
        for trigger in assessment.position_plan.exit_triggers
    )
    assert assessment.position_plan.failure_plan is not None
    assert assessment.position_plan.failure_plan.profit_protection_conditions


def test_planned_stop_price_adds_breakdown_trigger():
    """触及预设失败价时，应输出技术破位触发器和停止补仓预案。"""
    context = _base_context(
        today={
            "price": 9.0,
            "close": 9.0,
            "ma5": 9.6,
            "ma10": 9.8,
            "ma20": 10.0,
            "ma60": 10.5,
            "bias_ma5": -6.25,
            "bias_ma20": -10.0,
            "volume_ratio": 1.1,
            "pct_chg": -2.5,
        },
    )

    assessment = assess_decision_from_context(
        context,
        position_context={
            "cost_price": 10.0,
            "position_pct": 0.4,
            "planned_stop_price": 9.2,
            "trade_style": TradeStyle.T_TRADE.value,
        },
    )

    assert assessment.position_plan is not None
    trigger_types = {trigger.trigger_type for trigger in assessment.position_plan.exit_triggers}
    assert ExitTriggerType.TECHNICAL_BREAKDOWN in trigger_types
    assert ExitTriggerType.T_TRADE_FAILURE in trigger_types
    assert assessment.position_plan.failure_plan is not None
    assert assessment.position_plan.failure_plan.stop_adding_conditions
