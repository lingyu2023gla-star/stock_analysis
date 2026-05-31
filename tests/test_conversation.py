"""
tests/test_conversation.py
覆盖 core/conversation.py 的单元测试。
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from stock_analyst.core.conversation import MAX_DIALOGUE_ROUNDS, StockConversation
from stock_analyst.decision.rules import assess_decision_from_context
from stock_analyst.storage.models import PositionContext, StockAnalysis
from tests.test_analyzer import VALID_PAYLOAD


# ── 辅助函数 ──────────────────────────────────────────────

def _make_mock_client(reply_text: str):
    """
    返回一个 mock Anthropic 客户端。

    client.messages.create() 同步返回含 reply_text 的 response 对象。
    """
    text_block = MagicMock()
    text_block.type = "text"
    text_block.text = reply_text

    response = MagicMock()
    response.content = [text_block]

    mock_client = MagicMock()
    mock_client.messages.create.return_value = response

    return mock_client


def _make_test_analysis() -> StockAnalysis:
    """构造测试用 StockAnalysis（复用 test_analyzer.py 的 VALID_PAYLOAD）"""
    return StockAnalysis(ticker="AAPL", raw_llm_response="", **VALID_PAYLOAD)


def _make_test_decision_assessment():
    context = {
        "code": "AAPL",
        "stock_name": "Apple",
        "date": "2026-05-31",
        "today": {
            "price": 145.0,
            "close": 145.0,
            "ma5": 142.0,
            "ma10": 140.0,
            "ma20": 138.0,
            "ma60": 132.0,
            "bias_ma20": 5.07,
            "volume_ratio": 1.25,
            "pct_chg": 1.2,
        },
        "status": {
            "volume_status": "温和放量",
            "trend_score": 6,
        },
        "support_resistance": {
            "support_level": 138.0,
            "resistance_level": 156.0,
            "recent_high": 158.0,
            "recent_low": 126.0,
        },
        "flags": {
            "risk_flags": [],
        },
        "data_quality": {
            "success": True,
            "price_source": "daily",
            "errors": [],
        },
    }

    return assess_decision_from_context(
        context,
        position_context=PositionContext(
            cost_price=140.0,
            position_pct=0.4,
            holding_days=12,
        ),
    )


# ── 测试用例 ──────────────────────────────────────────────

def test_init_context():
    """初始化后 _dialogue 为空，round_count == 0，_context_message 包含 ticker 名称"""
    analysis = _make_test_analysis()

    with patch("stock_analyst.core.conversation.anthropic.Anthropic"):
        conv = StockConversation(analysis)

    assert conv._dialogue == []
    assert conv.round_count == 0
    assert conv._context_message["role"] == "assistant"
    assert "AAPL" in conv._context_message["content"]
    assert conv.ticker == "AAPL"
    assert conv.analysis is analysis


def test_init_context_can_include_decision_assessment():
    """初始化时传入持仓决策，后续对话上下文应包含规则结论。"""
    analysis = _make_test_analysis()
    decision = _make_test_decision_assessment()

    with patch("stock_analyst.core.conversation.anthropic.Anthropic"):
        conv = StockConversation(analysis, decision_assessment=decision)

    content = conv._context_message["content"]
    assert "持仓决策参考" in content
    assert "Apple（AAPL）" in content
    assert "最终结论" in content
    assert "仓位控制" in content


def test_attach_decision_assessment_rebuilds_context_without_duplicates():
    """重复注入决策上下文时应重建内容，不重复追加。"""
    analysis = _make_test_analysis()
    decision = _make_test_decision_assessment()

    with patch("stock_analyst.core.conversation.anthropic.Anthropic"):
        conv = StockConversation(analysis)

    assert "持仓决策参考" not in conv._context_message["content"]

    conv.attach_decision_assessment(decision)
    conv.attach_decision_assessment(decision)

    content = conv._context_message["content"]
    assert content.count("[持仓决策参考]") == 1
    assert conv.decision_assessment is decision


def test_chat_basic():
    """调用一次 chat，round_count == 1，_dialogue 长度为 2（user + assistant）"""
    analysis = _make_test_analysis()
    mock_client = _make_mock_client("建议止损设在 145 元附近。")

    with patch("stock_analyst.core.conversation.anthropic.Anthropic", return_value=mock_client):
        conv = StockConversation(analysis)
        reply = conv.chat("止损设在哪？")

    assert reply == "建议止损设在 145 元附近。"
    assert conv.round_count == 1
    assert len(conv._dialogue) == 2
    assert conv._dialogue[0]["role"] == "user"
    assert conv._dialogue[0]["content"] == "止损设在哪？"
    assert conv._dialogue[1]["role"] == "assistant"
    assert conv._dialogue[1]["content"] == "建议止损设在 145 元附近。"


def test_chat_builds_correct_messages():
    """调用 chat 时，传入 API 的 messages 参数格式正确"""
    analysis = _make_test_analysis()
    mock_client = _make_mock_client("回复内容")

    with patch("stock_analyst.core.conversation.anthropic.Anthropic", return_value=mock_client):
        conv = StockConversation(analysis)
        conv.chat("测试问题")

    # 捕获传入 client.messages.create 的参数
    call_kwargs = mock_client.messages.create.call_args.kwargs
    messages = call_kwargs["messages"]

    # 验证 messages[0] == _context_message（初始上下文始终在首位）
    assert messages[0] == conv._context_message
    assert messages[0]["role"] == "assistant"

    # 验证 messages[1] 是用户消息
    assert messages[1]["role"] == "user"
    assert messages[1]["content"] == "测试问题"


def test_sliding_window_trim():
    """连续调用 chat() 11 次（超过 MAX_DIALOGUE_ROUNDS=10），验证滑动窗口截断"""
    analysis = _make_test_analysis()
    mock_client = _make_mock_client("回复")

    with patch("stock_analyst.core.conversation.anthropic.Anthropic", return_value=mock_client):
        conv = StockConversation(analysis)

        # 连续调用 11 次
        for i in range(11):
            conv.chat(f"问题 {i + 1}")

    # 验证 _dialogue 长度为 MAX_DIALOGUE_ROUNDS * 2（即 20）
    assert len(conv._dialogue) == MAX_DIALOGUE_ROUNDS * 2
    assert conv.round_count == MAX_DIALOGUE_ROUNDS

    # 验证 _dialogue[0] 是 user 消息（截断后首条必须是 user）
    assert conv._dialogue[0]["role"] == "user"

    # 验证最早的对话被截断（问题 1 应该不在了）
    user_messages = [msg["content"] for msg in conv._dialogue if msg["role"] == "user"]
    assert "问题 1" not in user_messages
    assert "问题 11" in user_messages


def test_trim_preserves_pairs():
    """构造 _dialogue 为奇数条（模拟极端情况），调用 _trim_dialogue() 后首条必须是 user"""
    analysis = _make_test_analysis()

    with patch("stock_analyst.core.conversation.anthropic.Anthropic"):
        conv = StockConversation(analysis)

    # 手动构造奇数条消息（模拟极端情况）
    conv._dialogue = [
        {"role": "assistant", "content": "孤立的 assistant 消息"},
    ]
    for i in range(MAX_DIALOGUE_ROUNDS + 1):
        conv._dialogue.append({"role": "user", "content": f"user {i}"})
        conv._dialogue.append({"role": "assistant", "content": f"assistant {i}"})

    # 调用 _trim_dialogue
    conv._trim_dialogue()

    # 验证截断后首条是 user
    assert conv._dialogue[0]["role"] == "user"
    # 验证长度不超过 MAX_DIALOGUE_ROUNDS * 2
    assert len(conv._dialogue) <= MAX_DIALOGUE_ROUNDS * 2


def test_reset():
    """调用 chat() 若干次后调用 reset()，round_count == 0，_dialogue == []"""
    analysis = _make_test_analysis()
    mock_client = _make_mock_client("回复")

    with patch("stock_analyst.core.conversation.anthropic.Anthropic", return_value=mock_client):
        conv = StockConversation(analysis)

        # 调用若干次 chat
        conv.chat("问题 1")
        conv.chat("问题 2")
        conv.chat("问题 3")

        assert conv.round_count == 3
        assert len(conv._dialogue) == 6

        # 保存初始上下文引用
        original_context = conv._context_message

        # 调用 reset
        conv.reset()

        # 验证对话历史被清空
        assert conv.round_count == 0
        assert conv._dialogue == []

        # 验证初始上下文不变
        assert conv._context_message is original_context


def test_empty_input_raises():
    """chat("") 抛出 ValueError"""
    analysis = _make_test_analysis()

    with patch("stock_analyst.core.conversation.anthropic.Anthropic"):
        conv = StockConversation(analysis)

        with pytest.raises(ValueError, match="用户输入不能为空"):
            conv.chat("")
