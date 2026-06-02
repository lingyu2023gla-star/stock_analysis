"""
stock_analyst/bot/report_builder.py

自动播报机器人报告构建模块。

职责：
- 将多只股票的 ExternalMarketSummary 聚合为 Markdown 播报文本；
- 汇总方向分布、成功数量、失败数量；
- 控制每只股票的播报长度，避免通知消息过长；
- 不调用行情接口；
- 不调用 LLM；
- 不发送通知；
- 不写数据库。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from stock_analyst.storage.models import DecisionAssessment, ExternalMarketSummary, MarketIndexState


@dataclass
class BroadcastStockReport:
    """One stock item in the enriched broadcast report."""

    summary: ExternalMarketSummary
    compact_context: dict[str, Any]
    decision_assessment: DecisionAssessment | None = None


def build_broadcast_report(
    summaries: list[ExternalMarketSummary],
    errors: list[dict[str, Any]] | None = None,
    run_at: datetime | None = None,
    title: str = "📈 自动股票播报",
    stock_reports: list[BroadcastStockReport] | None = None,
    market_state: MarketIndexState | None = None,
    market_state_error: str | None = None,
) -> str:
    """
    构建自动播报 Markdown 文本。

    Args:
        summaries: 成功生成的股票行情总结。
        errors: 失败项列表，例如 [{"code": "600089", "error": "..."}]。
        run_at: 本次运行时间。
        title: 报告标题。

    Returns:
        Markdown 文本。
    """
    errors = errors or []
    run_at = run_at or datetime.now()

    lines: list[str] = []

    lines.append(f"# {title}")
    lines.append("")
    lines.append(f"运行时间：{run_at.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")

    lines.extend(_build_overview(summaries, errors))
    lines.append("")

    lines.extend(_format_market_state(market_state, market_state_error))
    if market_state is not None or market_state_error:
        lines.append("")

    if summaries:
        lines.append("## 个股摘要")
        lines.append("")

        report_by_ticker = _reports_by_ticker(stock_reports)
        for index, summary in enumerate(summaries, start=1):
            lines.extend(_format_summary_item(index, summary, report_by_ticker.get(summary.ticker.upper())))
            lines.append("")

    if errors:
        lines.append("## 失败项")
        lines.append("")

        for item in errors:
            code = str(item.get("code") or item.get("ticker") or "UNKNOWN")
            error = str(item.get("error") or item.get("message") or "未知错误")
            lines.append(f"- `{code}`：{error}")

        lines.append("")

    lines.append("---")
    lines.append("说明：以上内容为基于行情数据和技术上下文生成的自动化技术分析参考，不构成确定性投资建议。")

    return "\n".join(lines).strip() + "\n"


def build_short_broadcast_report(
    summaries: list[ExternalMarketSummary],
    errors: list[dict[str, Any]] | None = None,
    run_at: datetime | None = None,
    title: str = "📈 自动股票播报",
    max_items: int = 5,
    stock_reports: list[BroadcastStockReport] | None = None,
    market_state: MarketIndexState | None = None,
    market_state_error: str | None = None,
) -> str:
    """
    构建更短的播报文本，适合消息长度受限的通知渠道。

    Args:
        summaries: 成功生成的股票行情总结。
        errors: 失败项列表。
        run_at: 本次运行时间。
        title: 报告标题。
        max_items: 最多展示多少只股票。

    Returns:
        Markdown 文本。
    """
    errors = errors or []
    run_at = run_at or datetime.now()

    lines: list[str] = []

    lines.append(f"# {title}")
    lines.append("")
    lines.append(f"运行时间：{run_at.strftime('%Y-%m-%d %H:%M')}")
    lines.append("")

    lines.extend(_build_overview(summaries, errors))
    lines.append("")

    market_line = _format_short_market_state(market_state, market_state_error)
    if market_line:
        lines.append(market_line)
        lines.append("")

    report_by_ticker = _reports_by_ticker(stock_reports)
    for index, summary in enumerate(summaries[:max_items], start=1):
        direction = _direction_label(summary.direction)
        name = summary.name or summary.ticker
        price = _format_price(summary.price)
        confidence = _format_confidence(summary.confidence)
        stock_report = report_by_ticker.get(summary.ticker.upper())
        extra = _format_short_stock_extra(stock_report)

        lines.append(
            f"{index}. **{name}（{summary.ticker}）**｜{direction}｜价格 {price}｜置信度 {confidence}"
        )
        lines.append(f"   {summary.headline}")
        if extra:
            lines.append(f"   {extra}")

    if len(summaries) > max_items:
        lines.append("")
        lines.append(f"其余 {len(summaries) - max_items} 只股票已省略。")

    if errors:
        lines.append("")
        lines.append(f"失败 {len(errors)} 项，详见任务日志。")

    lines.append("")
    lines.append("说明：自动化技术分析参考，不构成确定性投资建议。")

    return "\n".join(lines).strip() + "\n"


def _build_overview(
    summaries: list[ExternalMarketSummary],
    errors: list[dict[str, Any]],
) -> list[str]:
    """构建报告概览。"""
    total = len(summaries) + len(errors)

    bullish = sum(1 for item in summaries if _direction_value(item.direction) == "bullish")
    sideways = sum(1 for item in summaries if _direction_value(item.direction) == "sideways")
    bearish = sum(1 for item in summaries if _direction_value(item.direction) == "bearish")

    return [
        "## 概览",
        "",
        f"- 总计：{total} 只",
        f"- 成功：{len(summaries)} 只",
        f"- 失败：{len(errors)} 只",
        f"- 方向分布：🟢 看涨 {bullish}｜🟡 震荡 {sideways}｜🔴 看跌 {bearish}",
    ]


def _format_summary_item(
    index: int,
    summary: ExternalMarketSummary,
    stock_report: BroadcastStockReport | None = None,
) -> list[str]:
    """格式化单只股票摘要。"""
    name = summary.name or summary.ticker
    direction = _direction_label(summary.direction)
    price = _format_price(summary.price)
    confidence = _format_confidence(summary.confidence)
    data_date = summary.data_date or "未知日期"

    lines: list[str] = []

    lines.append(f"### {index}. {name}（{summary.ticker}）")
    lines.append("")
    lines.append(f"- 数据日期：{data_date}")
    lines.append(f"- 当前价格：{price}")
    lines.append(f"- 方向判断：{direction}")
    lines.append(f"- 置信度：{confidence}")
    lines.append(f"- 一句话结论：{summary.headline}")

    if stock_report is not None:
        lines.extend(_format_enriched_stock_lines(stock_report))

    if summary.key_observations:
        lines.append("- 关键观察：")
        for item in _limit_items(summary.key_observations, max_items=3):
            lines.append(f"  - {item}")

    if summary.opportunity_notes:
        lines.append("- 机会观察：")
        for item in _limit_items(summary.opportunity_notes, max_items=2):
            lines.append(f"  - {item}")

    if summary.risk_notes:
        lines.append("- 风险提示：")
        for item in _limit_items(summary.risk_notes, max_items=2):
            lines.append(f"  - {item}")

    if summary.suggested_focus:
        lines.append("- 后续关注：")
        for item in _limit_items(summary.suggested_focus, max_items=2):
            lines.append(f"  - {item}")

    lines.append("")
    lines.append(summary.summary)

    return lines


def _direction_value(direction: Any) -> str:
    """兼容 Enum 和普通字符串。"""
    return getattr(direction, "value", str(direction))


def _direction_label(direction: Any) -> str:
    """趋势方向中文标签。"""
    value = _direction_value(direction)

    mapping = {
        "bullish": "🟢 看涨",
        "sideways": "🟡 震荡",
        "bearish": "🔴 看跌",
    }

    return mapping.get(value, value)


def _format_price(price: float | None) -> str:
    """格式化价格。"""
    if price is None:
        return "无"
    return f"{price:.2f}"


def _format_confidence(confidence: float | None) -> str:
    """格式化置信度。"""
    if confidence is None:
        return "无"
    return f"{confidence:.0%}"


def _limit_items(items: list[str], max_items: int) -> list[str]:
    """限制列表输出数量。"""
    return items[:max_items]


def _reports_by_ticker(stock_reports: list[BroadcastStockReport] | None) -> dict[str, BroadcastStockReport]:
    reports = stock_reports or []
    return {item.summary.ticker.upper(): item for item in reports}


def _format_market_state(
    market_state: MarketIndexState | None,
    market_state_error: str | None,
) -> list[str]:
    if market_state is None and not market_state_error:
        return []

    lines = ["## 大盘状态"]
    if market_state is None:
        lines.append(f"- 查询失败：{market_state_error}")
        return lines

    position = (
        f"{market_state.year_position_pct:.0%}"
        if market_state.year_position_pct is not None
        else "未知"
    )
    lines.append(f"- 指数：{market_state.index_name}")
    lines.append(f"- 当前点位：{_format_price(market_state.price)}")
    lines.append(f"- 全年位置：{position}｜{market_state.low_point_label}")
    lines.append(f"- 趋势状态：{market_state.trend_label}")
    lines.append(f"- 简述：{market_state.brief}")
    return lines


def _format_short_market_state(
    market_state: MarketIndexState | None,
    market_state_error: str | None,
) -> str:
    if market_state is None:
        return f"大盘状态：查询失败（{market_state_error}）" if market_state_error else ""
    position = (
        f"{market_state.year_position_pct:.0%}"
        if market_state.year_position_pct is not None
        else "未知"
    )
    return (
        f"大盘状态：{market_state.index_name} {market_state.low_point_label}"
        f"｜全年位置 {position}｜{market_state.trend_label}"
    )


def _format_enriched_stock_lines(stock_report: BroadcastStockReport) -> list[str]:
    context = stock_report.compact_context or {}
    assessment = stock_report.decision_assessment
    sr = _dict(context.get("support_resistance"))
    risk_label = _risk_label(assessment)
    support = _format_price(_to_float(sr.get("support_level")))
    resistance = _format_price(_to_float(sr.get("resistance_level")))
    low_text = _low_location_text(sr)

    lines = [
        f"- 风险等级：{risk_label}",
        f"- 关键支撑/压力：{support} / {resistance}",
        f"- 低位判断：{low_text}",
    ]

    if assessment is not None:
        lines.append(
            "- 持仓决策摘要（未结合个人持仓）："
            f"{_decision_stance_label(assessment.final_stance)}；{assessment.summary}"
        )
        lines.append(
            "- 周期/进场："
            f"{_enum_value(assessment.stock_cycle.stage)} / "
            f"{_enum_value(assessment.entry_conditions.overall_status)}"
        )

    return lines


def _format_short_stock_extra(stock_report: BroadcastStockReport | None) -> str:
    if stock_report is None:
        return ""
    context = stock_report.compact_context or {}
    sr = _dict(context.get("support_resistance"))
    assessment = stock_report.decision_assessment
    items = [
        f"风险：{_risk_label(assessment)}",
        f"支撑/压力：{_format_price(_to_float(sr.get('support_level')))}/{_format_price(_to_float(sr.get('resistance_level')))}",
        f"低位：{_low_location_text(sr)}",
    ]
    if assessment is not None:
        items.append(f"决策：{_decision_stance_label(assessment.final_stance)}")
    return "｜".join(items)


def _risk_label(assessment: DecisionAssessment | None) -> str:
    if assessment is None:
        return "未知"
    if assessment.risk_checklist.hard_blocks:
        return "高"
    warning_count = len(assessment.risk_checklist.warnings)
    if warning_count >= 2:
        return "中高"
    if warning_count == 1:
        return "中"
    if _enum_value(assessment.final_stance) in {"avoid", "reduce_risk"}:
        return "中高"
    return "低"


def _low_location_text(sr: dict[str, Any]) -> str:
    rebound = _to_float(sr.get("rebound_from_recent_low_pct"))
    recent_low = _to_float(sr.get("recent_low"))
    if rebound is None:
        return "缺少近期低点数据"
    low = f"近期低点 {recent_low:.2f}" if recent_low is not None else "近期低点"
    if rebound <= 5:
        return f"接近低位（{low}，反弹 {rebound:.2f}%）"
    if rebound <= 12:
        return f"低位附近（{low}，反弹 {rebound:.2f}%）"
    return f"已脱离低位（{low}，反弹 {rebound:.2f}%）"


def _decision_stance_label(value: Any) -> str:
    mapping = {
        "avoid": "回避",
        "watch": "观察",
        "wait_for_confirmation": "等待确认",
        "qualified_watchlist": "纳入观察池",
        "hold_with_risk_control": "持有控风险",
        "reduce_risk": "降低风险",
    }
    raw = _enum_value(value)
    return mapping.get(raw, raw)


def _enum_value(value: Any) -> str:
    return getattr(value, "value", str(value))


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
