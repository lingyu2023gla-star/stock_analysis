"""Tests for enriched bot broadcast report rendering."""

from __future__ import annotations

from datetime import datetime

from stock_analyst.bot.report_builder import (
    BroadcastStockReport,
    build_broadcast_report,
    build_short_broadcast_report,
)
from stock_analyst.decision.rules import assess_decision_from_context
from stock_analyst.storage.models import ExternalMarketSummary, MarketIndexState


def _summary() -> ExternalMarketSummary:
    return ExternalMarketSummary(
        ticker="600980",
        name="北矿科技",
        data_date="2026-06-02",
        price=20.53,
        direction="bearish",
        confidence=0.8,
        headline="空头排列放量破支撑，短期延续弱势",
        key_observations=["短均线偏空"],
        opportunity_notes=[],
        risk_notes=["跌破 MA20"],
        suggested_focus=["观察支撑修复"],
        summary="当前技术结构偏弱，适合等待确认。",
        raw_llm_response="{}",
    )


def _context() -> dict:
    return {
        "code": "600980",
        "stock_name": "北矿科技",
        "date": "2026-06-02",
        "today": {
            "price": 20.53,
            "close": 20.53,
            "ma5": 21.0,
            "ma10": 21.5,
            "ma20": 22.0,
            "ma60": 23.0,
            "pct_chg": -2.1,
            "volume_ratio": 1.4,
        },
        "status": {"trend_score": -8, "volume_status": "放量下跌"},
        "support_resistance": {
            "support_level": 20.0,
            "resistance_level": 22.5,
            "recent_high": 24.0,
            "recent_low": 20.0,
            "rebound_from_recent_low_pct": 2.65,
        },
        "flags": {"risk_flags": ["实时价跌破MA20"]},
        "data_quality": {"price_source": "daily"},
    }


def _market_state() -> MarketIndexState:
    return MarketIndexState(
        index_code="sh000001",
        index_name="上证指数",
        data_date="2026-06-02",
        price=3100.0,
        pct_chg=-0.3,
        year_high=3500.0,
        year_low=3000.0,
        year_position_pct=0.2,
        drawdown_from_year_high_pct=-14.29,
        rebound_from_year_low_pct=3.33,
        ma20=3120.0,
        ma60=3180.0,
        low_point_status="low_area",
        low_point_label="低位区域",
        trend_label="跌破 MA20",
        brief="上证指数 当前 3100.00，位于近一年收盘价区间约 20% 分位，判断为低位区域。",
        sample_days=252,
    )


def test_enriched_broadcast_reports_include_market_risk_levels_and_decision_summary():
    context = _context()
    stock_report = BroadcastStockReport(
        summary=_summary(),
        compact_context=context,
        decision_assessment=assess_decision_from_context(context),
    )
    run_at = datetime(2026, 6, 2, 10, 0, 0)

    full_report = build_broadcast_report(
        summaries=[stock_report.summary],
        run_at=run_at,
        stock_reports=[stock_report],
        market_state=_market_state(),
    )
    short_report = build_short_broadcast_report(
        summaries=[stock_report.summary],
        run_at=run_at,
        stock_reports=[stock_report],
        market_state=_market_state(),
    )

    assert "## 大盘状态" in full_report
    assert "低位区域" in full_report
    assert "风险等级" in full_report
    assert "关键支撑/压力：20.00 / 22.50" in full_report
    assert "低位判断：接近低位" in full_report
    assert "持仓决策摘要（未结合个人持仓）" in full_report

    assert "大盘状态：上证指数 低位区域" in short_report
    assert "风险：" in short_report
    assert "支撑/压力：20.00/22.50" in short_report
    assert "低位：接近低位" in short_report
    assert "决策：" in short_report
