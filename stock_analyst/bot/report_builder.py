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

from datetime import datetime
from typing import Any

from stock_analyst.storage.models import ExternalMarketSummary


def build_broadcast_report(
    summaries: list[ExternalMarketSummary],
    errors: list[dict[str, Any]] | None = None,
    run_at: datetime | None = None,
    title: str = "📈 自动股票播报",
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

    if summaries:
        lines.append("## 个股摘要")
        lines.append("")

        for index, summary in enumerate(summaries, start=1):
            lines.extend(_format_summary_item(index, summary))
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

    for index, summary in enumerate(summaries[:max_items], start=1):
        direction = _direction_label(summary.direction)
        name = summary.name or summary.ticker
        price = _format_price(summary.price)
        confidence = _format_confidence(summary.confidence)

        lines.append(
            f"{index}. **{name}（{summary.ticker}）**｜{direction}｜价格 {price}｜置信度 {confidence}"
        )
        lines.append(f"   {summary.headline}")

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


def _format_summary_item(index: int, summary: ExternalMarketSummary) -> list[str]:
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