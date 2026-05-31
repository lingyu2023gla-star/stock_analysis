"""
Position control rules for structured decision assessment.

The rules here only produce position range and risk-control references. They do
not turn technical context into a deterministic trading instruction.
"""

from __future__ import annotations

from stock_analyst.storage.models import (
    DecisionConditionStatus,
    DecisionStance,
    EntryConditionAssessment,
    ExitTrigger,
    ExitTriggerType,
    FailurePlan,
    PositionAction,
    PositionContext,
    PositionControlPlan,
    RiskChecklist,
    RiskSeverity,
    RiskTolerance,
    StockCycleAssessment,
    StockCycleStage,
    TradeStyle,
)


def assess_position_control(
    *,
    position_context: PositionContext,
    price: float | None,
    stock_cycle: StockCycleAssessment,
    entry_conditions: EntryConditionAssessment,
    risk_checklist: RiskChecklist,
    final_stance: DecisionStance,
) -> PositionControlPlan:
    """Build a position-control plan from user position and decision blocks."""
    missing_data: list[str] = []
    position_pct = position_context.position_pct
    if position_pct is None:
        missing_data.append("当前仓位比例缺失，无法给出精确仓位区间。")

    profit_loss_pct = _calc_profit_loss_pct(
        price=price,
        cost_price=position_context.cost_price,
    )
    if position_context.cost_price is None:
        missing_data.append("持仓成本缺失，无法判断浮盈浮亏。")
    if price is None:
        missing_data.append("当前价格缺失，无法判断浮盈浮亏。")

    if risk_checklist.hard_blocks or stock_cycle.stage == StockCycleStage.DOWNTREND:
        return _attach_exit_plan(
            _risk_reduction_plan(
                position_context=position_context,
                profit_loss_pct=profit_loss_pct,
                missing_data=missing_data,
                rationale="下降通道或硬风险优先级高于进场条件，仓位控制以降低暴露为主。",
            ),
            position_context=position_context,
            price=price,
            stock_cycle=stock_cycle,
            entry_conditions=entry_conditions,
            risk_checklist=risk_checklist,
        )

    if position_pct == 0:
        return _attach_exit_plan(
            _empty_position_plan(
                position_context=position_context,
                entry_conditions=entry_conditions,
                final_stance=final_stance,
                missing_data=missing_data,
            ),
            position_context=position_context,
            price=price,
            stock_cycle=stock_cycle,
            entry_conditions=entry_conditions,
            risk_checklist=risk_checklist,
        )

    if position_pct is None:
        return _attach_exit_plan(
            PositionControlPlan(
                action=PositionAction.HOLD_OBSERVE,
                current_position_pct=None,
                profit_loss_pct=profit_loss_pct,
                rationale="缺少仓位比例，只能给出观察型风险控制参考。",
                controls=_base_controls(stock_cycle, entry_conditions),
                missing_data=missing_data,
            ),
            position_context=position_context,
            price=price,
            stock_cycle=stock_cycle,
            entry_conditions=entry_conditions,
            risk_checklist=risk_checklist,
        )

    if _should_protect_profit(
        profit_loss_pct=profit_loss_pct,
        stock_cycle=stock_cycle,
        price=price,
        planned_take_profit_price=position_context.planned_take_profit_price,
    ):
        return _attach_exit_plan(
            _profit_protection_plan(
                position_context=position_context,
                profit_loss_pct=profit_loss_pct,
                missing_data=missing_data,
            ),
            position_context=position_context,
            price=price,
            stock_cycle=stock_cycle,
            entry_conditions=entry_conditions,
            risk_checklist=risk_checklist,
        )

    if position_pct >= 0.7:
        return _attach_exit_plan(
            _heavy_position_plan(
                position_context=position_context,
                profit_loss_pct=profit_loss_pct,
                stock_cycle=stock_cycle,
                entry_conditions=entry_conditions,
                risk_checklist=risk_checklist,
                final_stance=final_stance,
                missing_data=missing_data,
            ),
            position_context=position_context,
            price=price,
            stock_cycle=stock_cycle,
            entry_conditions=entry_conditions,
            risk_checklist=risk_checklist,
        )

    if position_pct <= 0.2:
        return _attach_exit_plan(
            _light_position_plan(
                position_context=position_context,
                profit_loss_pct=profit_loss_pct,
                stock_cycle=stock_cycle,
                entry_conditions=entry_conditions,
                final_stance=final_stance,
                missing_data=missing_data,
            ),
            position_context=position_context,
            price=price,
            stock_cycle=stock_cycle,
            entry_conditions=entry_conditions,
            risk_checklist=risk_checklist,
        )

    return _attach_exit_plan(
        _medium_position_plan(
            position_context=position_context,
            profit_loss_pct=profit_loss_pct,
            stock_cycle=stock_cycle,
            entry_conditions=entry_conditions,
            risk_checklist=risk_checklist,
            final_stance=final_stance,
            missing_data=missing_data,
        ),
        position_context=position_context,
        price=price,
        stock_cycle=stock_cycle,
        entry_conditions=entry_conditions,
        risk_checklist=risk_checklist,
    )


def _empty_position_plan(
    *,
    position_context: PositionContext,
    entry_conditions: EntryConditionAssessment,
    final_stance: DecisionStance,
    missing_data: list[str],
) -> PositionControlPlan:
    if (
        final_stance == DecisionStance.QUALIFIED_WATCHLIST
        and entry_conditions.overall_status == DecisionConditionStatus.MET
    ):
        min_pct, max_pct = _trial_range(position_context.risk_tolerance)
        return PositionControlPlan(
            action=PositionAction.SMALL_TRIAL,
            current_position_pct=0.0,
            target_position_min_pct=min_pct,
            target_position_max_pct=max_pct,
            rationale="空仓且主要进场条件满足时，只适合作为轻仓试错观察，不直接重仓。",
            controls=[
                "若跌回关键均线下方，取消试错计划。",
                "若放量突破后回踩不破，再考虑是否提高仓位。",
            ],
            missing_data=missing_data,
        )

    return PositionControlPlan(
        action=PositionAction.KEEP_EMPTY,
        current_position_pct=0.0,
        target_position_min_pct=0.0,
        target_position_max_pct=0.0,
        rationale="空仓且进场条件未完全确认，保持空仓观察更符合等待确认原则。",
        controls=[
            "不因短线反弹抢入下降或未确认结构。",
            "等待周期和进场条件同步改善。",
        ],
        missing_data=missing_data,
    )


def _light_position_plan(
    *,
    position_context: PositionContext,
    profit_loss_pct: float | None,
    stock_cycle: StockCycleAssessment,
    entry_conditions: EntryConditionAssessment,
    final_stance: DecisionStance,
    missing_data: list[str],
) -> PositionControlPlan:
    if final_stance == DecisionStance.QUALIFIED_WATCHLIST:
        _, max_pct = _trial_range(position_context.risk_tolerance)
        return PositionControlPlan(
            action=PositionAction.HOLD_OBSERVE,
            current_position_pct=position_context.position_pct,
            target_position_min_pct=position_context.position_pct,
            target_position_max_pct=max(max_pct, position_context.position_pct or 0.0),
            profit_loss_pct=profit_loss_pct,
            rationale="轻仓且结构较好时，以观察持有为主，不急于一次性加到重仓。",
            controls=[
                "只在回踩不破或突破确认后评估小幅提高仓位。",
                "若进场条件转弱，优先回到观察仓。",
            ],
            missing_data=missing_data,
        )

    return PositionControlPlan(
        action=PositionAction.AVOID_ADDING,
        current_position_pct=position_context.position_pct,
        target_position_min_pct=0.0,
        target_position_max_pct=position_context.position_pct,
        profit_loss_pct=profit_loss_pct,
        rationale="轻仓但进场条件未确认，不建议为了摊薄成本主动加仓。",
        controls=_base_controls(stock_cycle, entry_conditions),
        missing_data=missing_data,
    )


def _medium_position_plan(
    *,
    position_context: PositionContext,
    profit_loss_pct: float | None,
    stock_cycle: StockCycleAssessment,
    entry_conditions: EntryConditionAssessment,
    risk_checklist: RiskChecklist,
    final_stance: DecisionStance,
    missing_data: list[str],
) -> PositionControlPlan:
    if risk_checklist.warnings or final_stance in {DecisionStance.WATCH, DecisionStance.WAIT_FOR_CONFIRMATION}:
        return PositionControlPlan(
            action=PositionAction.HOLD_WITH_RISK_CONTROL,
            current_position_pct=position_context.position_pct,
            target_position_min_pct=min(position_context.position_pct or 0.0, 0.3),
            target_position_max_pct=position_context.position_pct,
            profit_loss_pct=profit_loss_pct,
            rationale="中等仓位遇到条件未完全确认时，应先控制风险，不把观察仓升级为进攻仓。",
            controls=[
                "若跌破关键支撑或 MA20，优先降低风险暴露。",
                "若重新满足 MA60 和量能确认，再评估是否维持原仓位。",
            ],
            missing_data=missing_data,
        )

    return PositionControlPlan(
        action=PositionAction.HOLD_OBSERVE,
        current_position_pct=position_context.position_pct,
        target_position_min_pct=position_context.position_pct,
        target_position_max_pct=min(0.6, max(position_context.position_pct or 0.0, 0.5)),
        profit_loss_pct=profit_loss_pct,
        rationale="中等仓位且结构较好时，以持有观察为主，避免频繁换股破坏节奏。",
        controls=_base_controls(stock_cycle, entry_conditions),
        missing_data=missing_data,
    )


def _heavy_position_plan(
    *,
    position_context: PositionContext,
    profit_loss_pct: float | None,
    stock_cycle: StockCycleAssessment,
    entry_conditions: EntryConditionAssessment,
    risk_checklist: RiskChecklist,
    final_stance: DecisionStance,
    missing_data: list[str],
) -> PositionControlPlan:
    if (
        risk_checklist.warnings
        or final_stance != DecisionStance.QUALIFIED_WATCHLIST
        or stock_cycle.stage == StockCycleStage.OVEREXTENDED
    ):
        return _risk_reduction_plan(
            position_context=position_context,
            profit_loss_pct=profit_loss_pct,
            missing_data=missing_data,
            rationale="重仓状态下只要结构未完全确认或存在风险提示，就应优先降低单票暴露。",
        )

    return PositionControlPlan(
        action=PositionAction.HOLD_WITH_RISK_CONTROL,
        current_position_pct=position_context.position_pct,
        target_position_min_pct=min(position_context.position_pct or 0.0, 0.5),
        target_position_max_pct=position_context.position_pct,
        profit_loss_pct=profit_loss_pct,
        rationale="重仓且结构仍较好时，也不建议继续加仓，应以持有和风险边界为主。",
        controls=_base_controls(stock_cycle, entry_conditions),
        missing_data=missing_data,
    )


def _risk_reduction_plan(
    *,
    position_context: PositionContext,
    profit_loss_pct: float | None,
    missing_data: list[str],
    rationale: str,
) -> PositionControlPlan:
    current = position_context.position_pct
    max_target = 0.0 if current == 0 else min(current or 0.0, 0.3)
    return PositionControlPlan(
        action=PositionAction.REDUCE_EXPOSURE if current and current > 0 else PositionAction.KEEP_EMPTY,
        current_position_pct=current,
        target_position_min_pct=0.0,
        target_position_max_pct=max_target,
        profit_loss_pct=profit_loss_pct,
        rationale=rationale,
        controls=[
            "不在下降通道或风险未解除时补仓。",
            "优先等待结构重新站上关键均线后再复核。",
        ],
        missing_data=missing_data,
    )


def _profit_protection_plan(
    *,
    position_context: PositionContext,
    profit_loss_pct: float | None,
    missing_data: list[str],
) -> PositionControlPlan:
    current = position_context.position_pct
    target_min = 0.0 if current is None else min(current, 0.3)
    target_max = 0.0 if current is None else min(current, 0.5)
    return PositionControlPlan(
        action=PositionAction.BATCH_TAKE_PROFIT,
        current_position_pct=current,
        target_position_min_pct=target_min,
        target_position_max_pct=target_max,
        profit_loss_pct=profit_loss_pct,
        rationale="已有明显浮盈或乖离偏高时，应优先设计分批止盈和利润保护，不追求卖在最高点。",
        controls=[
            "先处理止盈仓或机动仓，保留是否留底仓由趋势强弱决定。",
            "若冲高回落、放量滞涨或跌破短期趋势线，继续降低风险暴露。",
            "不因担心卖飞而把已形成的利润重新暴露在完整回撤中。",
        ],
        missing_data=missing_data,
    )


def _attach_exit_plan(
    plan: PositionControlPlan,
    *,
    position_context: PositionContext,
    price: float | None,
    stock_cycle: StockCycleAssessment,
    entry_conditions: EntryConditionAssessment,
    risk_checklist: RiskChecklist,
) -> PositionControlPlan:
    plan.exit_triggers = _build_exit_triggers(
        position_context=position_context,
        price=price,
        stock_cycle=stock_cycle,
        entry_conditions=entry_conditions,
        risk_checklist=risk_checklist,
        profit_loss_pct=plan.profit_loss_pct,
    )
    plan.failure_plan = _build_failure_plan(
        position_context=position_context,
        stock_cycle=stock_cycle,
        entry_conditions=entry_conditions,
        risk_checklist=risk_checklist,
    )
    return plan


def _build_exit_triggers(
    *,
    position_context: PositionContext,
    price: float | None,
    stock_cycle: StockCycleAssessment,
    entry_conditions: EntryConditionAssessment,
    risk_checklist: RiskChecklist,
    profit_loss_pct: float | None,
) -> list[ExitTrigger]:
    triggers: list[ExitTrigger] = []

    if stock_cycle.stage == StockCycleStage.DOWNTREND:
        triggers.append(
            ExitTrigger(
                trigger_type=ExitTriggerType.TECHNICAL_BREAKDOWN,
                severity=RiskSeverity.BLOCK,
                name="downtrend_breakdown",
                rationale="个股进入下降通道，原有上升通道持有逻辑失效。",
                action_hint="优先降低仓位，不按普通回调处理。",
                data={"stage": stock_cycle.stage.value},
            )
        )

    if position_context.planned_stop_price is not None and price is not None:
        if price <= position_context.planned_stop_price:
            triggers.append(
                ExitTrigger(
                    trigger_type=ExitTriggerType.TECHNICAL_BREAKDOWN,
                    severity=RiskSeverity.BLOCK,
                    name="planned_stop_triggered",
                    rationale="价格触及或跌破预设失败价位。",
                    action_hint="按买入前预案控制风险，不继续补错。",
                    data={
                        "price": price,
                        "planned_stop_price": position_context.planned_stop_price,
                    },
                )
            )

    if position_context.planned_support_price is not None and price is not None:
        if price < position_context.planned_support_price:
            triggers.append(
                ExitTrigger(
                    trigger_type=ExitTriggerType.TECHNICAL_BREAKDOWN,
                    severity=RiskSeverity.WARNING,
                    name="planned_support_lost",
                    rationale="价格跌破用户预设支撑位，短线买入逻辑需要复核。",
                    action_hint="停止加仓，观察能否快速收回关键位。",
                    data={
                        "price": price,
                        "planned_support_price": position_context.planned_support_price,
                    },
                )
            )

    if entry_conditions.overall_status == DecisionConditionStatus.UNMET:
        triggers.append(
            ExitTrigger(
                trigger_type=ExitTriggerType.LOGIC_INVALIDATION,
                severity=RiskSeverity.WARNING,
                name="entry_logic_unmet",
                rationale="关键进场条件已经不满足，原买入逻辑需要重新评估。",
                action_hint="不扩大仓位，必要时降低观察仓。",
                data={"entry_status": entry_conditions.overall_status.value},
            )
        )

    if _should_protect_profit(
        profit_loss_pct=profit_loss_pct,
        stock_cycle=stock_cycle,
        price=price,
        planned_take_profit_price=position_context.planned_take_profit_price,
    ):
        triggers.append(
            ExitTrigger(
                trigger_type=ExitTriggerType.PROFIT_PROTECTION,
                severity=RiskSeverity.WARNING,
                name="profit_protection",
                rationale="已有浮盈、达到预设止盈位或乖离偏高，需要避免盈利回撤成亏损。",
                action_hint="分批止盈或降低机动仓，保留趋势确认后的底仓选择。",
                data={
                    "profit_loss_pct": profit_loss_pct,
                    "planned_take_profit_price": position_context.planned_take_profit_price,
                    "stage": stock_cycle.stage.value,
                },
            )
        )

    for item in risk_checklist.hard_blocks:
        triggers.append(
            ExitTrigger(
                trigger_type=ExitTriggerType.RISK_EVENT,
                severity=RiskSeverity.BLOCK,
                name=item.name,
                rationale=item.rationale,
                action_hint="风险事件优先于技术反弹，先控制风险。",
                data=item.data,
            )
        )

    for item in risk_checklist.warnings:
        triggers.append(
            ExitTrigger(
                trigger_type=ExitTriggerType.RISK_EVENT,
                severity=RiskSeverity.WARNING,
                name=item.name,
                rationale=item.rationale,
                action_hint="降低仓位弹性，等待风险明朗。",
                data=item.data,
            )
        )

    if position_context.trade_style == TradeStyle.T_TRADE:
        triggers.append(
            ExitTrigger(
                trigger_type=ExitTriggerType.T_TRADE_FAILURE,
                severity=RiskSeverity.INFO,
                name="t_trade_failure_preplan",
                rationale="做 T 存在卖飞和接早风险，需要提前限定机动仓范围。",
                action_hint="只用小仓位做 T，失败后不加倍补错。",
                data={"trade_style": position_context.trade_style.value},
            )
        )

    return triggers


def _build_failure_plan(
    *,
    position_context: PositionContext,
    stock_cycle: StockCycleAssessment,
    entry_conditions: EntryConditionAssessment,
    risk_checklist: RiskChecklist,
) -> FailurePlan:
    invalidation_conditions = [
        "跌破 MA20/MA60 后迟迟收不回来。",
        "高点降低、低点降低，反弹无力。",
        "原突破或 W 底结构失败。",
    ]
    if position_context.planned_stop_price is not None:
        invalidation_conditions.append(
            f"跌破预设失败价 {position_context.planned_stop_price:.2f}。"
        )
    if stock_cycle.stage == StockCycleStage.DOWNTREND:
        invalidation_conditions.append("当前已被规则识别为下降通道。")
    if entry_conditions.overall_status == DecisionConditionStatus.UNMET:
        invalidation_conditions.append("主要进场条件已经转为不满足。")

    stop_adding_conditions = [
        "跌破原计划支撑后，不继续补仓摊低成本。",
        "继续放量下跌时，先减少机动仓或 T 仓。",
        "风险事件未明朗前，不把观察仓升级为进攻仓。",
    ]

    profit_protection_conditions = [
        "涨到阶段压力位后，优先处理部分止盈仓。",
        "出现冲高回落、放量滞涨或高位长上影线时，保护利润。",
        "跌破 5 日 / 10 日均线后无法收回时，减少短线仓位。",
    ]
    if position_context.planned_take_profit_price is not None:
        profit_protection_conditions.append(
            f"触及预设止盈参考价 {position_context.planned_take_profit_price:.2f} 后分批处理。"
        )

    return FailurePlan(
        invalidation_conditions=invalidation_conditions,
        stop_adding_conditions=stop_adding_conditions,
        profit_protection_conditions=profit_protection_conditions,
        t_trade_failure_rules=[
            "卖飞后不急追涨，等待回踩或新机会。",
            "接早后若跌破原计划支撑，停止加仓。",
            "做 T 不使用全部底仓，趋势坏了先控风险。",
        ],
        emergency_risk_rules=[
            "减持、监管问询、财务异常等事件出现后，先判断风险级别，再考虑反弹。",
            "退市、立案、财务造假等高风险事件不按普通技术回调处理。",
            "风险事件优先级高于短线指标修复。",
        ],
        missing_data=risk_checklist.missing_data,
    )


def _base_controls(
    stock_cycle: StockCycleAssessment,
    entry_conditions: EntryConditionAssessment,
) -> list[str]:
    controls = [
        "不把单日反弹当作周期反转。",
        "观察 MA20/MA60 与量能条件是否持续有效。",
    ]
    if stock_cycle.stage == StockCycleStage.OVEREXTENDED:
        controls.append("乖离过高时避免追高，等待回踩或新的确认。")
    if entry_conditions.overall_status != DecisionConditionStatus.MET:
        controls.append("进场条件未确认前，不扩大仓位。")
    return controls


def _trial_range(risk_tolerance: RiskTolerance) -> tuple[float, float]:
    if risk_tolerance == RiskTolerance.LOW:
        return 0.05, 0.1
    if risk_tolerance == RiskTolerance.HIGH:
        return 0.1, 0.3
    return 0.05, 0.2


def _should_protect_profit(
    *,
    profit_loss_pct: float | None,
    stock_cycle: StockCycleAssessment,
    price: float | None,
    planned_take_profit_price: float | None,
) -> bool:
    if profit_loss_pct is not None and profit_loss_pct >= 15:
        return True
    if stock_cycle.stage == StockCycleStage.OVEREXTENDED:
        return True
    if (
        planned_take_profit_price is not None
        and price is not None
        and price >= planned_take_profit_price
    ):
        return True
    return False


def _calc_profit_loss_pct(price: float | None, cost_price: float | None) -> float | None:
    if price is None or cost_price is None or cost_price <= 0:
        return None
    return round((price - cost_price) / cost_price * 100, 2)
