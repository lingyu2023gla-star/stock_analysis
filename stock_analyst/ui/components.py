"""Streamlit rendering components."""

from __future__ import annotations

import streamlit as st

from stock_analyst.storage.models import (
    DecisionAssessment,
    DecisionCondition,
    MarketIndexState,
    PricePoint,
    StockAnalysis,
    TechnicalLevel,
)
from stock_analyst.ui.formatters import (
    action_label,
    condition_status_label,
    decision_condition_name_label,
    decision_stance_label,
    exit_trigger_type_label,
    format_price_point_zone,
    format_price_range,
    position_action_label,
    risk_severity_label,
    strength_label,
    stock_cycle_label,
    timeframe_label,
    trend_icon,
    trend_label,
)


def render_history_snippets(snippets: list[str]) -> None:
    """Render compact history snippets in the sidebar."""
    if not snippets:
        st.sidebar.caption("暂无历史记录")
        return

    for snippet in snippets:
        try:
            date_part = snippet[1:11]
            rest = snippet[13:]
            direction = rest.split("=")[1].split("（")[0]
            confidence = rest.split("置信度")[1].split("）")[0]
            reasoning_raw = rest.split("判断依据：")[1] if "判断依据：" in rest else ""
            reasoning = reasoning_raw[:40] + ("…" if len(reasoning_raw) > 40 else "")
            icon = trend_icon(direction)

            st.sidebar.markdown(
                f"{icon} **{date_part}** {direction} {confidence}  \n"
                f"<small>判断依据：{reasoning}</small>",
                unsafe_allow_html=True,
            )

        except Exception:
            st.sidebar.caption(snippet[:60])


def render_external_market_summary(summary, context: dict, code: str = "") -> None:
    """Render code-only market summary."""
    st.subheader("📊 代码行情分析（实验）")
    st.caption("该结果仅基于外部行情数据和技术上下文生成，不影响截图分析主链路。")

    if code:
        st.caption(f"代码行情分析对象：{code}")
    _render_context_source_caption(context)

    col1, col2, col3, col4 = st.columns(4)

    with col1:
        st.metric("股票", summary.name or summary.ticker)

    with col2:
        st.metric("价格", f"{summary.price:.2f}" if summary.price is not None else "无")

    with col3:
        st.metric("方向", trend_label(summary.direction))

    with col4:
        st.metric("置信度", f"{summary.confidence:.0%}")

    st.markdown(f"**{summary.headline}**")
    st.write(summary.summary)

    obs_col, risk_col = st.columns(2)

    with obs_col:
        st.markdown("**关键观察**")
        _render_list_or_empty(summary.key_observations, "暂无关键观察")

        st.markdown("**机会观察**")
        _render_list_or_empty(summary.opportunity_notes, "暂无机会观察")

    with risk_col:
        st.markdown("**风险提示**")
        _render_list_or_empty(summary.risk_notes, "暂无风险提示")

        st.markdown("**后续关注**")
        _render_list_or_empty(summary.suggested_focus, "暂无后续关注点")

    with st.expander("查看结构化行情上下文", expanded=False):
        st.json(context)


def render_stock_analysis_report(analysis: StockAnalysis) -> None:
    """Render screenshot analysis report."""
    analyzed_time = analysis.analyzed_at.strftime("%Y-%m-%d %H:%M")
    st.subheader(f"{analysis.ticker} 分析报告")
    st.caption(f"分析时间：{analyzed_time}")

    current_price = getattr(analysis, "current_price", None)

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("趋势方向", trend_label(analysis.forecast.direction))
    with col2:
        st.metric("置信度", f"{analysis.forecast.confidence:.0%}")
    with col3:
        st.metric("当前价", f"{current_price:.2f}" if current_price is not None else "未识别")
    with col4:
        st.metric("识别信号", f"{len(analysis.signals)} 个")

    st.caption("判断依据")
    st.info(analysis.forecast.reasoning)

    with st.expander("📊 技术信号详情", expanded=True):
        bullish_signals = [s for s in analysis.signals if s.bullish]
        bearish_signals = [s for s in analysis.signals if not s.bullish]

        sig_col1, sig_col2 = st.columns(2)

        with sig_col1:
            st.markdown("**看涨信号**")
            if bullish_signals:
                for signal in bullish_signals:
                    st.markdown(f"📈 **{signal.name}**  \n{signal.description}")
            else:
                st.caption("无看涨信号")

        with sig_col2:
            st.markdown("**看跌信号**")
            if bearish_signals:
                for signal in bearish_signals:
                    st.markdown(f"📉 **{signal.name}**  \n{signal.description}")
            else:
                st.caption("无看跌信号")

    with st.expander("📍 关键价位：支撑区与压力区", expanded=True):
        sup_col, res_col = st.columns(2)

        with sup_col:
            st.markdown("**支撑区**")
            if analysis.support_levels:
                for level in analysis.support_levels:
                    render_level(level)
            else:
                st.caption("暂无明确支撑区")

        with res_col:
            st.markdown("**压力区**")
            if analysis.resistance_levels:
                for level in analysis.resistance_levels:
                    render_level(level)
            else:
                st.caption("暂无明确压力区")

    st.subheader("技术动作参考")
    st.caption("以下为基于图形结构的客观技术参考，尚未结合个人持仓均价、仓位比例和风险偏好。")

    buy_col, sell_col = st.columns(2)

    with buy_col:
        st.success("**低吸 / 突破参考区**")
        if analysis.buy_points:
            for point in analysis.buy_points:
                render_price_point(point)
        else:
            st.caption("暂无明确低吸或突破参考区")

    with sell_col:
        st.error("**减仓 / 止盈 / 风控区**")
        if analysis.sell_points:
            for point in analysis.sell_points:
                render_price_point(point)
        else:
            st.caption("暂无明确减仓、止盈或风控参考区")

    st.subheader("综合总结")
    st.write(analysis.summary)


def render_decision_assessment(assessment: DecisionAssessment, context: dict | None = None) -> None:
    """Render structured decision and position-control assessment."""
    st.subheader("🧭 持仓决策参考（实验）")
    st.caption("该结果基于行情上下文和规则判断生成，用于复盘交易计划与风险边界。")

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("股票", assessment.name or assessment.ticker)
    with col2:
        st.metric("价格", f"{assessment.price:.2f}" if assessment.price is not None else "无")
    with col3:
        st.metric("周期", stock_cycle_label(assessment.stock_cycle.stage))
    with col4:
        st.metric("结论", decision_stance_label(assessment.final_stance))

    st.markdown(f"**{assessment.summary}**")
    st.caption(f"置信度：{assessment.confidence:.0%}｜规则版本：{assessment.rule_version}")
    _render_decision_source_caption(assessment, context)

    cycle_col, entry_col = st.columns(2)
    with cycle_col:
        st.markdown("**周期判断**")
        st.write(assessment.stock_cycle.rationale)
        for condition in assessment.stock_cycle.conditions:
            _render_decision_condition(condition)
        _render_list_or_empty(assessment.stock_cycle.missing_data, "暂无周期数据缺口")

    with entry_col:
        st.markdown("**进场条件**")
        st.write(assessment.entry_conditions.rationale)
        for condition in assessment.entry_conditions.conditions:
            _render_decision_condition(condition)
        _render_list_or_empty(assessment.entry_conditions.missing_data, "暂无进场条件数据缺口")

    _render_entry_pattern_panel(assessment.entry_conditions.conditions)

    if assessment.sector_selection is not None or assessment.stock_selection is not None:
        sector_col, stock_col = st.columns(2)

        with sector_col:
            st.markdown("**板块选择**")
            if assessment.sector_selection is None:
                st.caption("暂无板块选择判断")
            else:
                sector = assessment.sector_selection
                st.write(sector.rationale)
                if sector.primary_boards:
                    st.caption(f"所属板块：{'、'.join(sector.primary_boards)}")
                if sector.strong_sectors:
                    st.caption(f"领涨板块：{'、'.join(sector.strong_sectors[:5])}")
                if sector.weak_sectors:
                    st.caption(f"领跌板块：{'、'.join(sector.weak_sectors[:5])}")
                for condition in sector.conditions:
                    _render_decision_condition(condition)
                _render_list_or_empty(sector.missing_data, "暂无板块数据缺口")

        with stock_col:
            st.markdown("**选股标准**")
            if assessment.stock_selection is None:
                st.caption("暂无选股标准判断")
            else:
                stock = assessment.stock_selection
                st.write(stock.rationale)
                for condition in stock.conditions:
                    _render_decision_condition(condition)
                _render_list_or_empty(stock.missing_data, "暂无选股数据缺口")

    _render_fundamental_coverage(context)

    if assessment.position_plan is not None:
        plan = assessment.position_plan
        st.markdown("**仓位控制**")
        pos_cols = st.columns(4)
        with pos_cols[0]:
            st.metric("动作", position_action_label(plan.action))
        with pos_cols[1]:
            st.metric(
                "当前仓位",
                _format_pct(plan.current_position_pct),
            )
        with pos_cols[2]:
            st.metric(
                "目标下限",
                _format_pct(plan.target_position_min_pct),
            )
        with pos_cols[3]:
            st.metric(
                "目标上限",
                _format_pct(plan.target_position_max_pct),
            )

        if plan.profit_loss_pct is not None:
            st.caption(f"浮盈浮亏：{plan.profit_loss_pct:.2f}%")

        st.write(plan.rationale)
        _render_list_or_empty(plan.controls, "暂无仓位控制要点")

        if plan.exit_triggers:
            with st.expander("卖出触发器", expanded=True):
                for trigger in plan.exit_triggers:
                    st.markdown(
                        f"- **{exit_trigger_type_label(trigger.trigger_type)}｜"
                        f"{risk_severity_label(trigger.severity)}｜{trigger.name}**  \n"
                        f"  {trigger.rationale}  \n"
                        f"  处理：{trigger.action_hint}"
                    )

        if plan.failure_plan is not None:
            with st.expander("失败预案", expanded=True):
                st.markdown("**逻辑失效条件**")
                _render_list_or_empty(plan.failure_plan.invalidation_conditions, "暂无")
                st.markdown("**停止加仓条件**")
                _render_list_or_empty(plan.failure_plan.stop_adding_conditions, "暂无")
                st.markdown("**盈利保护条件**")
                _render_list_or_empty(plan.failure_plan.profit_protection_conditions, "暂无")
                st.markdown("**做 T 失败规则**")
                _render_list_or_empty(plan.failure_plan.t_trade_failure_rules, "暂无")
                st.markdown("**风险事件处理**")
                _render_list_or_empty(plan.failure_plan.emergency_risk_rules, "暂无")
                _render_list_or_empty(plan.failure_plan.missing_data, "暂无预案数据缺口")

    with st.expander("避雷清单", expanded=False):
        if assessment.risk_checklist.hard_blocks:
            st.markdown("**硬风险**")
            for item in assessment.risk_checklist.hard_blocks:
                st.markdown(f"- **{item.name}**：{item.rationale}")
        if assessment.risk_checklist.warnings:
            st.markdown("**风险提示**")
            for item in assessment.risk_checklist.warnings:
                st.markdown(f"- **{item.name}**：{item.rationale}")
        st.markdown("**未接入数据**")
        _render_list_or_empty(assessment.risk_checklist.missing_data, "暂无")

    if context is not None:
        with st.expander("查看结构化决策上下文", expanded=False):
            st.json(context)


def render_market_index_state(state: MarketIndexState) -> None:
    """Render concise market-index state below the decision assessment."""
    st.markdown("**大盘状态补充**")
    st.caption("基于近一年指数收盘价区间判断，仅作为持仓风险环境参考。")
    source = state.data_quality.get("source")
    basis = state.data_quality.get("basis")
    cache_hit = state.data_quality.get("cache_hit")
    source_parts = []
    if state.data_date:
        source_parts.append(f"数据日期：{state.data_date}")
    if source:
        source_parts.append(f"来源：{source}")
    if basis:
        source_parts.append(str(basis))
    if cache_hit:
        source_parts.append("来自缓存")
    if source_parts:
        st.caption("｜".join(source_parts))

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("指数", state.index_name)
    with col2:
        st.metric(
            "当前点位",
            f"{state.price:.2f}" if state.price is not None else "无",
            delta=f"{state.pct_chg:.2f}%" if state.pct_chg is not None else None,
        )
    with col3:
        st.metric(
            "全年位置",
            f"{state.year_position_pct:.0%}" if state.year_position_pct is not None else "无",
        )
    with col4:
        st.metric("低点判断", state.low_point_label)

    st.info(state.brief)

    detail_parts = []
    if state.year_low is not None and state.year_high is not None:
        detail_parts.append(f"近一年收盘区间：{state.year_low:.2f}-{state.year_high:.2f}")
    if state.drawdown_from_year_high_pct is not None:
        detail_parts.append(f"距年内高点：{state.drawdown_from_year_high_pct:.2f}%")
    if state.rebound_from_year_low_pct is not None:
        detail_parts.append(f"距年内低点：+{state.rebound_from_year_low_pct:.2f}%")
    if state.ma20 is not None:
        detail_parts.append(f"MA20：{state.ma20:.2f}")
    if state.ma60 is not None:
        detail_parts.append(f"MA60：{state.ma60:.2f}")

    if detail_parts:
        st.caption("｜".join(detail_parts))

    _render_list_or_empty(state.missing_data, "暂无大盘数据缺口")


def render_level(level: TechnicalLevel) -> None:
    """Render a single support or resistance level."""
    zone = format_price_range(
        getattr(level, "lower_price", None),
        getattr(level, "upper_price", None),
        getattr(level, "price_zone", None),
    )
    reference = getattr(level, "reference", None) or "未标明参考"
    strength = strength_label(getattr(level, "strength", "medium"))
    rationale = getattr(level, "rationale", "")

    st.markdown(
        f"- **{zone}**  \n"
        f"  参考：{reference}｜强度：{strength}  \n"
        f"  {rationale}"
    )


def render_price_point(point: PricePoint) -> None:
    """Render a single technical action reference zone."""
    zone = format_price_point_zone(point)
    action = action_label(getattr(point, "action_type", ""))
    timeframe = timeframe_label(getattr(point, "timeframe", "short"))
    reference = getattr(point, "reference_level", None)
    condition = getattr(point, "condition", None)
    rationale = getattr(point, "rationale", "")

    st.markdown(f"- **{action}｜{zone}**（{timeframe}）")

    details: list[str] = []
    if reference:
        details.append(f"参考：{reference}")
    if condition:
        details.append(f"条件：{condition}")

    if details:
        st.caption("；".join(details))

    st.markdown(f"  {rationale}")


def _render_list_or_empty(items: list[str], empty_text: str) -> None:
    if items:
        for item in items:
            st.markdown(f"- {item}")
    else:
        st.caption(empty_text)


def _render_decision_condition(condition: DecisionCondition) -> None:
    label = decision_condition_name_label(condition.name)
    extra = _format_condition_extra(condition)
    st.markdown(
        f"- **{condition_status_label(condition.status)}**｜{label}："
        f"{condition.rationale}{extra}"
    )


def _format_condition_extra(condition: DecisionCondition) -> str:
    risk_flags = condition.data.get("risk_flags")
    if condition.name == "no_basic_risk_flags" and risk_flags:
        return f"（当前风险标记：{'、'.join(str(flag) for flag in risk_flags)}）"

    entry_patterns = condition.data.get("entry_patterns")
    if condition.name == "stable_entry_pattern_confirmed" and entry_patterns:
        return f"（已识别：{'、'.join(str(pattern) for pattern in entry_patterns)}）"

    return ""


def _render_entry_pattern_panel(conditions: list[DecisionCondition]) -> None:
    condition = next((item for item in conditions if item.name == "stable_entry_pattern_confirmed"), None)
    if condition is None:
        return

    with st.expander("形态识别", expanded=False):
        st.markdown(
            f"**{condition_status_label(condition.status)}｜"
            f"{decision_condition_name_label(condition.name)}**"
        )
        patterns = condition.data.get("entry_patterns") or []
        if patterns:
            st.caption("已识别：" + "、".join(str(pattern) for pattern in patterns))
        else:
            st.caption("暂未识别稳健入场形态：W 底、圆弧底、狠跌后震荡、V 型反转。")
        st.write(condition.rationale)


def _render_context_source_caption(context: dict | None) -> None:
    if not context:
        return
    quality = context.get("data_quality") if isinstance(context, dict) else None
    if not isinstance(quality, dict):
        return
    parts = []
    if context.get("date"):
        parts.append(f"数据日期：{context.get('date')}")
    if quality.get("price_source"):
        parts.append(f"价格来源：{quality.get('price_source')}")
    if quality.get("daily_source"):
        parts.append(f"日线：{quality.get('daily_source')}")
    if quality.get("realtime_source"):
        parts.append(f"实时：{quality.get('realtime_source')}")
    if quality.get("cache_hit"):
        parts.append("来自缓存")
    if parts:
        st.caption("｜".join(parts))


def _render_decision_source_caption(assessment: DecisionAssessment, context: dict | None) -> None:
    parts = []
    if assessment.data_date:
        parts.append(f"行情日期：{assessment.data_date}")
    source_context = context.get("context") if isinstance(context, dict) and isinstance(context.get("context"), dict) else context
    quality = None
    if isinstance(source_context, dict):
        quality = source_context.get("data_quality")
    if not isinstance(quality, dict):
        quality = assessment.data_quality
    if isinstance(quality, dict):
        if quality.get("price_source"):
            parts.append(f"价格来源：{quality.get('price_source')}")
        if quality.get("daily_source"):
            parts.append(f"日线：{quality.get('daily_source')}")
        if quality.get("realtime_source"):
            parts.append(f"实时：{quality.get('realtime_source')}")
        if quality.get("cache_hit"):
            parts.append("来自缓存")
    if parts:
        st.caption("｜".join(parts))


def _render_fundamental_coverage(context: dict | None) -> None:
    if not isinstance(context, dict):
        return
    optional = context.get("optional_context")
    if not isinstance(optional, dict):
        return
    fundamental = optional.get("fundamental_context")
    if not isinstance(fundamental, dict):
        return

    blocks = ["valuation", "growth", "earnings", "capital_flow", "dragon_tiger", "boards"]
    available = []
    missing = []
    for block in blocks:
        value = fundamental.get(block)
        data = value.get("data") if isinstance(value, dict) else value
        if data:
            available.append(block)
        else:
            missing.append(block)

    with st.expander("基础面增强覆盖", expanded=False):
        status = str(fundamental.get("status") or "unknown")
        st.caption(f"状态：{status}")
        _render_list_or_empty([f"已接入：{item}" for item in available], "暂无已接入基础面模块")
        _render_list_or_empty([f"缺失：{item}" for item in missing], "暂无基础面缺口")


def _format_pct(value: float | None) -> str:
    if value is None:
        return "无"
    return f"{value:.0%}"
