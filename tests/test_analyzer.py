"""
tests/test_analyzer.py
覆盖 core/analyzer.py 的单元测试：正常解析 + JSON 格式错误两种情况。
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from stock_analyst.core.analyzer import AnalysisError, analyze_screenshot
from stock_analyst.storage.models import StockAnalysis, TrendDirection

FAKE_B64 = "ZmFrZWltYWdl"  # base64 of "fakeimage"

# ── 测试用 fixture ────────────────────────────────────────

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
    "summary": "AAPL 短期趋势偏多，建议在支撑位附近分批买入，目标压力位附近止盈。",
}


# ── 辅助：构造 mock messages.create 返回值 ───────────────

def _make_mock_response(text: str):
    """返回一个模拟同步响应对象。"""
    text_block = MagicMock()
    text_block.type = "text"
    text_block.text = text

    message = MagicMock()
    message.content = [text_block]
    return message


# ── 测试用例 ──────────────────────────────────────────────

def test_analyze_screenshot_success(tmp_path):
    """正常情况：LLM 返回合法 JSON，应解析为 StockAnalysis。"""
    img_file = tmp_path / "chart.png"
    img_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)
    raw_json = json.dumps(VALID_PAYLOAD)

    with patch("stock_analyst.core.analyzer.load_image", return_value=(FAKE_B64, "image/jpeg")), \
         patch("stock_analyst.core.analyzer.anthropic.Anthropic") as MockClient:
        instance = MockClient.return_value
        instance.messages.create.return_value = _make_mock_response(raw_json)

        result = analyze_screenshot(str(img_file), "aapl")

    assert isinstance(result, StockAnalysis)
    assert result.ticker == "AAPL"
    assert result.forecast.direction == TrendDirection.BULLISH
    assert abs(result.forecast.confidence - 0.75) < 1e-6
    assert len(result.buy_points) == 1
    assert result.buy_points[0].price == 150.5
    assert len(result.sell_points) == 1
    assert len(result.signals) == 1
    assert result.signals[0].bullish is True
    assert "AAPL" in result.summary or "支撑位" in result.summary


def test_analyze_screenshot_with_markdown_fence(tmp_path):
    """LLM 偶尔用 ```json 包裹输出，应自动剥离后正常解析。"""
    img_file = tmp_path / "chart.png"
    img_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)
    raw_json = f"```json\n{json.dumps(VALID_PAYLOAD)}\n```"

    with patch("stock_analyst.core.analyzer.load_image", return_value=(FAKE_B64, "image/jpeg")), \
         patch("stock_analyst.core.analyzer.anthropic.Anthropic") as MockClient:
        instance = MockClient.return_value
        instance.messages.create.return_value = _make_mock_response(raw_json)

        result = analyze_screenshot(str(img_file), "TSLA")

    assert isinstance(result, StockAnalysis)
    assert result.ticker == "TSLA"


def test_analyze_screenshot_invalid_json(tmp_path):
    """LLM 返回非 JSON 内容时，应抛出 AnalysisError。"""
    img_file = tmp_path / "chart.png"
    img_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)

    with patch("stock_analyst.core.analyzer.load_image", return_value=(FAKE_B64, "image/jpeg")), \
         patch("stock_analyst.core.analyzer.anthropic.Anthropic") as MockClient:
        instance = MockClient.return_value
        instance.messages.create.return_value = _make_mock_response("抱歉，我无法分析这张图片。")

        with pytest.raises(AnalysisError, match="不是合法 JSON"):
            analyze_screenshot(str(img_file), "GOOG")


def test_analyze_screenshot_schema_mismatch(tmp_path):
    """LLM 返回合法 JSON 但缺少必填字段时，应抛出 AnalysisError。"""
    img_file = tmp_path / "chart.png"
    img_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)
    incomplete = json.dumps({"summary": "只有摘要，缺少 forecast 等字段"})

    with patch("stock_analyst.core.analyzer.load_image", return_value=(FAKE_B64, "image/jpeg")), \
         patch("stock_analyst.core.analyzer.anthropic.Anthropic") as MockClient:
        instance = MockClient.return_value
        instance.messages.create.return_value = _make_mock_response(incomplete)

        with pytest.raises(AnalysisError, match="无法解析为 StockAnalysis"):
            analyze_screenshot(str(img_file), "MSFT")


def test_analyze_screenshot_passes_history_snippets(tmp_path):
    """传入 history_snippets 时，应正常调用 API（不抛出异常）。"""
    img_file = tmp_path / "chart.png"
    img_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)
    snippets = ["[2026-04-01] 趋势=bullish（置信度 80%），判断依据：均线多头排列…"]

    with patch("stock_analyst.core.analyzer.load_image", return_value=(FAKE_B64, "image/jpeg")), \
         patch("stock_analyst.core.analyzer.anthropic.Anthropic") as MockClient:
        instance = MockClient.return_value
        instance.messages.create.return_value = _make_mock_response(json.dumps(VALID_PAYLOAD))

        result = analyze_screenshot(str(img_file), "NVDA", history_snippets=snippets)

    assert isinstance(result, StockAnalysis)
    assert result.ticker == "NVDA"