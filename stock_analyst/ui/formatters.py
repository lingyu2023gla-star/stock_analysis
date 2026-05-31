"""Display formatting helpers for the Streamlit UI."""

from __future__ import annotations

from stock_analyst.storage.models import PricePoint, TrendDirection


def trend_icon(direction: str) -> str:
    return {"bullish": "🟢", "bearish": "🔴", "sideways": "🟡"}.get(direction, "⚪")


def trend_label(direction: TrendDirection) -> str:
    return {"bullish": "🟢 看涨", "bearish": "🔴 看跌", "sideways": "🟡 震荡"}.get(
        direction.value, direction.value
    )


def enum_value(value) -> str:
    """兼容 Enum 和普通字符串，统一取展示值。"""
    return getattr(value, "value", str(value))


def format_price_range(
    lower_price: float | None,
    upper_price: float | None,
    fallback: str | None = None,
) -> str:
    """格式化价格区间。"""
    if lower_price is not None and upper_price is not None:
        if abs(lower_price - upper_price) < 1e-9:
            return f"{lower_price:.2f}"
        return f"{lower_price:.2f}-{upper_price:.2f}"

    if lower_price is not None:
        return f"{lower_price:.2f}"

    if upper_price is not None:
        return f"{upper_price:.2f}"

    return fallback or "未给出明确区间"


def format_price_point_zone(point: PricePoint) -> str:
    """格式化买入/卖出参考区间，兼容旧 price 字段。"""
    lower_price = getattr(point, "lower_price", None)
    upper_price = getattr(point, "upper_price", None)
    price_zone = getattr(point, "price_zone", None)
    price = getattr(point, "price", None)

    if lower_price is not None or upper_price is not None:
        return format_price_range(lower_price, upper_price, price_zone)

    if price is not None:
        return f"{price:.2f}"

    return price_zone or "未给出明确区间"


def action_label(action_type) -> str:
    """技术动作类型中文标签。"""
    mapping = {
        "pullback_buy": "回踩低吸",
        "breakout_buy": "突破确认",
        "reduce_position": "压力减仓",
        "take_profit": "止盈参考",
        "stop_loss": "风控止损",
        "wait_observe": "观望",
    }
    value = enum_value(action_type)
    return mapping.get(value, value)


def timeframe_label(timeframe) -> str:
    """周期中文标签。"""
    mapping = {
        "short": "短期",
        "mid": "中期",
        "long": "长期",
    }
    value = enum_value(timeframe)
    return mapping.get(value, value)


def strength_label(strength) -> str:
    """支撑/压力强度中文标签。"""
    mapping = {
        "weak": "弱",
        "medium": "中",
        "strong": "强",
    }
    value = enum_value(strength)
    return mapping.get(value, value)


def stock_cycle_label(stage) -> str:
    mapping = {
        "uptrend": "上升通道",
        "pullback_in_uptrend": "上升回踩",
        "breakout_attempt": "突破尝试",
        "sideways_base": "横盘筑底",
        "bottoming_attempt": "见底尝试",
        "downtrend": "下降通道",
        "overextended": "乖离偏高",
        "unknown": "不明确",
    }
    value = enum_value(stage)
    return mapping.get(value, value)


def decision_stance_label(stance) -> str:
    mapping = {
        "avoid": "回避",
        "watch": "观察",
        "wait_for_confirmation": "等待确认",
        "qualified_watchlist": "纳入观察池",
        "hold_with_risk_control": "持有并控风险",
        "reduce_risk": "降低风险",
    }
    value = enum_value(stance)
    return mapping.get(value, value)


def condition_status_label(status) -> str:
    mapping = {
        "met": "满足",
        "unmet": "未满足",
        "unknown": "待确认",
    }
    value = enum_value(status)
    return mapping.get(value, value)


def decision_condition_name_label(name: str) -> str:
    """决策条件内部字段名的中文展示标签。"""
    mapping = {
        "price_above_ma60": "站上 MA60",
        "price_above_ma20": "站上 MA20",
        "short_ma_bullish_alignment": "短均线多头排列",
        "short_ma_bearish_alignment": "短均线空头排列",
        "volume_confirmation": "量能确认",
        "avoid_chasing_recent_high": "追高风险检查",
        "no_basic_risk_flags": "基础风险标记",
        "stable_entry_pattern_confirmed": "稳健入场结构",
        "sector_rankings_available": "板块热度数据",
        "stock_board_membership_available": "所属板块数据",
        "matched_strong_sector": "匹配强势板块",
        "avoid_weak_sector": "避开弱势板块",
        "trend_structure_pass": "趋势结构达标",
        "liquidity_active": "流动性活跃",
        "valuation_not_extreme": "估值不过热",
        "growth_not_deteriorating": "业绩未恶化",
        "capital_flow_not_negative": "资金流不为负",
        "no_selection_risk_flags": "选股风险标记",
    }
    return mapping.get(name, name)


def position_action_label(action) -> str:
    mapping = {
        "keep_empty": "保持空仓",
        "small_trial": "轻仓试错",
        "hold_observe": "持有观察",
        "hold_with_risk_control": "持有控风险",
        "batch_take_profit": "分批止盈",
        "reduce_exposure": "降低暴露",
        "avoid_adding": "避免加仓",
    }
    value = enum_value(action)
    return mapping.get(value, value)


def risk_severity_label(severity) -> str:
    mapping = {
        "info": "提示",
        "warning": "警示",
        "block": "阻断",
    }
    value = enum_value(severity)
    return mapping.get(value, value)


def exit_trigger_type_label(trigger_type) -> str:
    mapping = {
        "technical_breakdown": "技术破位",
        "profit_protection": "盈利保护",
        "logic_invalidation": "逻辑失效",
        "risk_event": "风险事件",
        "t_trade_failure": "做T预案",
        "data_gap": "数据缺口",
    }
    value = enum_value(trigger_type)
    return mapping.get(value, value)
