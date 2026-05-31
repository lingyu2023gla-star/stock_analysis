"""
scripts/test_bot_report.py

测试自动播报报告构建。
不调用行情、不调用 LLM、不发送通知。
"""

from __future__ import annotations

from datetime import datetime

from stock_analyst.bot.report_builder import (
    build_broadcast_report,
    build_short_broadcast_report,
)
from stock_analyst.storage.models import ExternalMarketSummary


def _make_summary(
    ticker: str,
    name: str,
    direction: str,
    price: float,
    confidence: float,
    headline: str,
) -> ExternalMarketSummary:
    return ExternalMarketSummary(
        ticker=ticker,
        name=name,
        data_date="2026-05-14",
        price=price,
        direction=direction,
        confidence=confidence,
        headline=headline,
        key_observations=[
            "实时价与日线均线关系清晰",
            "量能状态较前期出现变化",
            "近期支撑压力区间较明确",
        ],
        opportunity_notes=[
            "若价格重新站稳近端均线，可观察短线修复机会",
            "若量能继续改善，可关注趋势延续性",
        ],
        risk_notes=[
            "若跌破关键支撑，短线结构可能转弱",
            "实时价与上一交易日收盘价存在差异，需注意盘中波动",
        ],
        suggested_focus=[
            "关注实时价与 MA20 的关系",
            "关注成交量是否持续放大",
        ],
        summary="该股当前处于技术信号分化阶段，需要结合实时价格、量能变化和关键支撑压力区间观察后续方向。",
        raw_llm_response="{}",
    )


def main() -> None:
    summaries = [
        _make_summary(
            ticker="600089",
            name="特变电工",
            direction="sideways",
            price=27.76,
            confidence=0.62,
            headline="盘中回落明显，短线关注支撑确认",
        ),
        _make_summary(
            ticker="600980",
            name="北矿科技",
            direction="bullish",
            price=23.73,
            confidence=0.68,
            headline="短期均线偏强，但量能仍需配合",
        ),
        _make_summary(
            ticker="600519",
            name="贵州茅台",
            direction="sideways",
            price=1500.00,
            confidence=0.57,
            headline="区间震荡特征明显，等待方向选择",
        ),
    ]

    errors = [
        {
            "code": "000001",
            "error": "模拟错误：LLM JSON 解析失败",
        }
    ]

    run_at = datetime(2026, 5, 14, 18, 0, 0)

    full_report = build_broadcast_report(
        summaries=summaries,
        errors=errors,
        run_at=run_at,
    )

    short_report = build_short_broadcast_report(
        summaries=summaries,
        errors=errors,
        run_at=run_at,
        max_items=2,
    )

    print("\n===== Full Report =====")
    print(full_report)

    print("\n===== Short Report =====")
    print(short_report)


if __name__ == "__main__":
    main()