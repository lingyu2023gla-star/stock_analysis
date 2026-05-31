"""
tests/test_storage.py
覆盖 storage/database.py 与 storage/history.py 的单元测试。
通过 monkeypatch 把 get_db_path 重定向到 tmp_path，避免污染用户目录。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from stock_analyst.storage import database, history
from stock_analyst.decision.rules import assess_decision_from_context
from stock_analyst.storage.models import StockAnalysis

# 复用 test_analyzer.py 里的结构，构造合法 LLM payload
VALID_PAYLOAD = {
    "forecast": {
        "direction": "bullish",
        "confidence": 0.75,
        "reasoning": "MA5 上穿 MA20，MACD 金叉，量能配合良好。",
    },
    "buy_points": [
        {
            "price": 150.5,
            "price_zone": "支撑位附近 149-151",
            "rationale": "回踩均线支撑，风险收益比合适。",
            "timeframe": "short",
        }
    ],
    "sell_points": [
        {
            "price": 162.0,
            "price_zone": "压力位附近 161-163",
            "rationale": "前高压力区，建议分批减仓。",
            "timeframe": "mid",
        }
    ],
    "signals": [
        {
            "name": "MA5/MA20 金叉",
            "description": "短期均线上穿中期均线，看涨信号。",
            "bullish": True,
        }
    ],
    "summary": "AAPL 短期趋势偏多，建议在支撑位附近分批买入。",
}


def _build_analysis(
    ticker: str = "AAPL",
    reasoning: str | None = None,
    analyzed_at: datetime | None = None,
) -> StockAnalysis:
    """根据 VALID_PAYLOAD 构造 StockAnalysis，可覆盖部分字段。"""
    payload = {
        **VALID_PAYLOAD,
        "ticker": ticker,
        "raw_llm_response": "{}",
    }
    if reasoning is not None:
        payload["forecast"] = {**VALID_PAYLOAD["forecast"], "reasoning": reasoning}
    if analyzed_at is not None:
        payload["analyzed_at"] = analyzed_at
    return StockAnalysis(**payload)


# ── fixture：把数据库重定向到 tmp_path ─────────────────────

@pytest.fixture(autouse=True)
def _patch_db_path(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setattr(database, "get_db_path", lambda: str(db_file))
    yield


# ── database.py 测试 ────────────────────────────────────────

def test_save_and_query():
    """保存一条分析，查询能取回，字段值正确。"""
    analysis = _build_analysis(ticker="AAPL")
    database.save_analysis(analysis)

    rows = database.get_recent_analyses("AAPL")
    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == analysis.id
    assert row["ticker"] == "AAPL"
    assert row["direction"] == "bullish"
    assert abs(row["confidence"] - 0.75) < 1e-6
    assert row["reasoning"] == VALID_PAYLOAD["forecast"]["reasoning"]
    # analyzed_at 以 ISO8601 字符串存储
    assert row["analyzed_at"] == analysis.analyzed_at.isoformat()


def test_reasoning_truncated():
    """reasoning 超过 100 字时入库后被截断到前 100 字。"""
    long_reason = "理" * 250
    analysis = _build_analysis(reasoning=long_reason)
    database.save_analysis(analysis)

    rows = database.get_recent_analyses(analysis.ticker)
    assert len(rows) == 1
    assert rows[0]["reasoning"] == long_reason[:100]
    assert len(rows[0]["reasoning"]) == 100


def test_empty_history():
    """未保存任何数据时 get_recent_analyses 返回 []。"""
    assert database.get_recent_analyses("AAPL") == []
    assert database.get_recent_analyses("nonexistent", last_n=10) == []


def test_last_n_limit():
    """保存 7 条同 ticker 数据，查询只返回 5 条（且为最新 5 条）。"""
    base = datetime(2026, 4, 1, 9, 0, 0, tzinfo=timezone.utc)
    for i in range(7):
        analysis = _build_analysis(
            ticker="AAPL",
            analyzed_at=base + timedelta(days=i),
        )
        database.save_analysis(analysis)

    rows = database.get_recent_analyses("AAPL", last_n=5)
    assert len(rows) == 5
    # 倒序：最新的在前
    dates = [row["analyzed_at"] for row in rows]
    assert dates == sorted(dates, reverse=True)


def test_ticker_isolation():
    """保存 AAPL 与 TSLA 各一条，查 AAPL 只返回 AAPL 的数据。"""
    aapl = _build_analysis(ticker="AAPL")
    tsla = _build_analysis(ticker="TSLA")
    database.save_analysis(aapl)
    database.save_analysis(tsla)

    rows = database.get_recent_analyses("AAPL")
    assert len(rows) == 1
    assert rows[0]["ticker"] == "AAPL"
    assert rows[0]["id"] == aapl.id

    # 大小写无关
    rows_lower = database.get_recent_analyses("aapl")
    assert len(rows_lower) == 1
    assert rows_lower[0]["ticker"] == "AAPL"


def test_save_and_query_decision_assessment():
    """持仓决策结果应可留痕并按 ticker 倒序查询。"""
    assessment = assess_decision_from_context(
        {
            "code": "600980",
            "stock_name": "测试股票",
            "date": "2026-05-29",
            "today": {
                "price": 10.0,
                "close": 10.0,
                "ma5": 10.2,
                "ma10": 10.4,
                "ma20": 10.6,
                "ma60": 11.0,
            },
            "status": {"trend_score": -5},
            "support_resistance": {"recent_high": 12.0, "recent_low": 9.0},
            "flags": {"risk_flags": []},
            "data_quality": {"price_source": "daily"},
        }
    )

    saved_id = database.save_decision_assessment(assessment)
    rows = database.get_recent_decision_assessments("600980")

    assert len(rows) == 1
    assert rows[0]["id"] == saved_id
    assert rows[0]["ticker"] == "600980"
    assert rows[0]["rule_version"] == assessment.rule_version
    assert rows[0]["final_stance"] == assessment.final_stance.value
    assert "测试股票" in rows[0]["payload"]


# ── history.py 测试 ─────────────────────────────────────────

def test_get_history_snippets_empty():
    """无数据时 get_history_snippets 返回 []。"""
    assert history.get_history_snippets("AAPL") == []


def test_get_history_snippets_format():
    """有数据时返回格式正确的字符串列表，最新的在前。"""
    base = datetime(2026, 4, 1, 9, 0, 0, tzinfo=timezone.utc)
    for i in range(3):
        analysis = _build_analysis(
            ticker="AAPL",
            analyzed_at=base + timedelta(days=i),
        )
        database.save_analysis(analysis)

    snippets = history.get_history_snippets("AAPL", last_n=5)
    assert isinstance(snippets, list)
    assert len(snippets) == 3
    assert all(isinstance(s, str) for s in snippets)

    # 最新的应在前：2026-04-03 > 2026-04-02 > 2026-04-01
    assert snippets[0].startswith("[2026-04-03]")
    assert snippets[1].startswith("[2026-04-02]")
    assert snippets[2].startswith("[2026-04-01]")

    # 格式校验：每条都包含 趋势= / 置信度 / 判断依据：
    for s in snippets:
        assert "趋势=bullish" in s
        assert "置信度75%" in s
        assert "判断依据：" in s
        assert VALID_PAYLOAD["forecast"]["reasoning"] in s
