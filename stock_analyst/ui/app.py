# ui/app.py
# 启动方式：streamlit run stock_analyst/ui/app.py
# PYTHONPATH=$(pwd) .venv/bin/streamlit run stock_analyst/ui/app.py

"""
Streamlit 前端界面：
1. 仅输入股票代码 → 外部行情上下文 → 大模型总结；
2. 上传 K 线图截图 → 结构化技术分析报告 → 多轮对话追问。
"""

from __future__ import annotations

import logging
import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st

from stock_analyst.config import load_settings
from stock_analyst.bot.config import load_bot_config
from stock_analyst.bot.state_store import load_latest_run_state
from stock_analyst.core.analyzer import AnalysisError, analyze_screenshot
from stock_analyst.core.conversation import MAX_DIALOGUE_ROUNDS, StockConversation
from stock_analyst.core.external_market_analyzer import (
    ExternalMarketSummaryError,
    analyze_external_market_by_code,
)
from stock_analyst.decision.analyzer import DecisionAnalysisError, analyze_decision_by_code
from stock_analyst.market.index_state import (
    MarketIndexStateError,
    analyze_market_index_state,
    available_market_indices,
)
from stock_analyst.storage.database import (
    get_recent_decision_assessments,
    save_analysis,
    save_decision_assessment,
)
from stock_analyst.storage.history import get_history_snippets
from stock_analyst.storage.models import PositionContext, RiskTolerance, TradeStyle
from stock_analyst.ui.components import (
    render_decision_assessment,
    render_external_market_summary,
    render_history_snippets,
    render_market_index_state,
    render_stock_analysis_report,
)
from stock_analyst.ui.state import init_session_state


st.set_page_config(page_title="Stock Analyst", layout="wide")
load_settings()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

HISTORY_LAST_N = 3
init_session_state(st.session_state)


def _same_ticker(left: str, right: str) -> bool:
    return str(left).strip().upper() == str(right).strip().upper()


def _should_refresh_market_context(text: str) -> bool:
    keywords = ("最新", "实时", "当前行情", "刷新", "重新看", "再看一下")
    return any(keyword in text for keyword in str(text))


# ── 侧边栏 ────────────────────────────────────────────────

st.sidebar.title("📈 Stock Analyst")

ticker_input: str = st.sidebar.text_input(
    "股票代码",
    placeholder="如 600980",
).strip().upper()

st.sidebar.markdown("---")
st.sidebar.markdown("### 📊 代码行情分析")

run_external_market = st.sidebar.button(
    "仅用代码生成行情总结",
    use_container_width=True,
    key="run_external_market_summary",
)

if run_external_market:
    code = ticker_input.strip()

    if not code:
        st.sidebar.warning("请先输入股票代码。")
    else:
        with st.spinner("正在获取行情数据并生成总结..."):
            try:
                summary, context = analyze_external_market_by_code(code)

                st.session_state.external_market_summary = summary
                st.session_state.external_market_context = context
                st.session_state.external_market_code = code

                st.sidebar.success("代码行情分析完成。")

            except ExternalMarketSummaryError as exc:
                st.sidebar.error(f"代码行情分析失败：{exc}")
            except Exception as exc:
                st.sidebar.error(f"未知错误：{exc}")
                logger.exception("Unexpected error during external market analysis")

if st.sidebar.button("清空代码行情", use_container_width=True, key="clear_external_market_summary"):
    st.session_state.external_market_summary = None
    st.session_state.external_market_context = None
    st.session_state.external_market_code = ""

st.sidebar.markdown("---")
st.sidebar.markdown("### 🧭 持仓决策参考")

with st.sidebar.form("position_decision_form"):
    cost_price_input = st.number_input(
        "持仓成本",
        min_value=0.0,
        value=0.0,
        step=0.01,
        format="%.2f",
    )
    position_pct_input = st.number_input(
        "当前仓位（%）",
        min_value=0,
        max_value=100,
        value=0,
        step=5,
    )
    holding_days_input = st.number_input(
        "持有天数",
        min_value=0,
        value=0,
        step=1,
    )
    risk_label = st.selectbox(
        "风险承受",
        options=["低", "中", "高"],
        index=1,
    )
    trade_style_label = st.selectbox(
        "交易风格",
        options=["中期趋势", "短线波段", "长期持有", "做 T"],
        index=0,
    )

    planned_support_input = st.number_input(
        "预设支撑位",
        min_value=0.0,
        value=0.0,
        step=0.01,
        format="%.2f",
    )
    planned_stop_input = st.number_input(
        "预设失败价",
        min_value=0.0,
        value=0.0,
        step=0.01,
        format="%.2f",
    )
    planned_take_profit_input = st.number_input(
        "止盈参考价",
        min_value=0.0,
        value=0.0,
        step=0.01,
        format="%.2f",
    )

    run_position_decision = st.form_submit_button(
        "结合我的持仓分析",
        use_container_width=True,
    )

if run_position_decision:
    code = ticker_input.strip()

    if not code:
        st.sidebar.warning("请先输入股票代码。")
    else:
        risk_mapping = {
            "低": RiskTolerance.LOW,
            "中": RiskTolerance.MEDIUM,
            "高": RiskTolerance.HIGH,
        }
        style_mapping = {
            "短线波段": TradeStyle.SHORT_SWING,
            "中期趋势": TradeStyle.MID_TREND,
            "长期持有": TradeStyle.LONG_POSITION,
            "做 T": TradeStyle.T_TRADE,
        }
        position_context = PositionContext(
            cost_price=cost_price_input or None,
            position_pct=position_pct_input / 100,
            holding_days=holding_days_input or None,
            risk_tolerance=risk_mapping[risk_label],
            trade_style=style_mapping[trade_style_label],
            planned_support_price=planned_support_input or None,
            planned_stop_price=planned_stop_input or None,
            planned_take_profit_price=planned_take_profit_input or None,
        )

        with st.spinner("正在生成持仓决策参考..."):
            try:
                assessment, context = analyze_decision_by_code(
                    code,
                    position_context=position_context,
                )

                st.session_state.decision_assessment = assessment
                st.session_state.decision_context = context
                st.session_state.decision_code = code
                try:
                    save_decision_assessment(assessment)
                except Exception:
                    logger.exception("Failed to save decision assessment history")

                conversation = st.session_state.conversation
                if conversation is not None and _same_ticker(conversation.ticker, code):
                    conversation.attach_decision_assessment(assessment)

                st.sidebar.success("持仓决策参考已生成。")

            except DecisionAnalysisError as exc:
                st.sidebar.error(f"持仓决策分析失败：{exc}")
            except Exception as exc:
                st.sidebar.error(f"未知错误：{exc}")
                logger.exception("Unexpected error during position decision analysis")

if st.sidebar.button("清空持仓决策", use_container_width=True, key="clear_position_decision"):
    st.session_state.decision_assessment = None
    st.session_state.decision_context = None
    st.session_state.decision_code = ""
    conversation = st.session_state.conversation
    if conversation is not None:
        conversation.clear_decision_assessment()

st.sidebar.markdown("#### 大盘状态补充")
market_index_options = available_market_indices()
market_index_name = st.sidebar.selectbox(
    "参考指数",
    options=list(market_index_options.keys()),
    index=0,
)
run_market_index_state = st.sidebar.button(
    "查询大盘状态",
    use_container_width=True,
    key="run_market_index_state",
)

if run_market_index_state:
    index_code = market_index_options[market_index_name]
    with st.spinner("正在查询大盘状态..."):
        try:
            market_state = analyze_market_index_state(index_code)
            st.session_state.market_index_state = market_state
            st.session_state.market_index_code = index_code
            st.sidebar.success("大盘状态已更新。")
        except MarketIndexStateError as exc:
            st.sidebar.error(f"大盘状态查询失败：{exc}")
        except Exception as exc:
            st.sidebar.error(f"未知错误：{exc}")
            logger.exception("Unexpected error during market index state analysis")

if st.sidebar.button("清空大盘状态", use_container_width=True, key="clear_market_index_state"):
    st.session_state.market_index_state = None
    st.session_state.market_index_code = ""

st.sidebar.markdown("---")
st.sidebar.markdown("### 🖼️ 截图分析")

uploaded_file = st.sidebar.file_uploader(
    "上传 K 线图截图",
    type=["png", "jpg", "jpeg", "webp"],
)

if uploaded_file is not None:
    st.sidebar.image(uploaded_file, use_container_width=True)

_btn_disabled = not ticker_input or uploaded_file is None
if _btn_disabled:
    st.sidebar.caption("截图分析需输入股票代码并上传截图")

analyze_clicked = st.sidebar.button(
    "🔍 开始分析",
    use_container_width=True,
    disabled=_btn_disabled,
)

st.sidebar.divider()

st.sidebar.subheader("📋 历史分析记录")
if ticker_input:
    render_history_snippets(get_history_snippets(ticker_input, last_n=HISTORY_LAST_N))
    decision_history = get_recent_decision_assessments(ticker_input, last_n=3)
    if decision_history:
        st.sidebar.caption("最近持仓决策")
        for item in decision_history:
            st.sidebar.caption(
                f"{item['assessed_at'][:10]}｜{item['final_stance']}｜"
                f"{float(item['confidence']):.0%}｜{item['rule_version']}"
            )
else:
    st.sidebar.caption("输入股票代码后显示历史记录")

with st.sidebar.expander("自动播报状态", expanded=False):
    try:
        bot_config = load_bot_config()
        latest_state = load_latest_run_state(bot_config.state_file)
        status_text = "启用" if bot_config.enabled else "未启用"
        st.caption(
            f"状态：{status_text}｜股票数：{len(bot_config.stock_list)}｜"
            f"通知：{bot_config.notify_channel}"
        )
        if latest_state:
            st.caption(
                "最近运行："
                f"{latest_state.get('finished_at') or latest_state.get('started_at') or '未知'}"
            )
            if latest_state.get("status"):
                st.caption(f"结果：{latest_state.get('status')}")
        else:
            st.caption("暂无运行记录")
    except Exception as exc:
        st.caption(f"自动播报状态不可用：{exc}")


# ── 分析触发逻辑 ──────────────────────────────────────────

if analyze_clicked and uploaded_file is not None and ticker_input:
    suffix = Path(uploaded_file.name).suffix or ".png"
    tmp_path: str | None = None

    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(uploaded_file.getvalue())
            tmp_path = tmp.name

        history_snippets = get_history_snippets(ticker_input, last_n=HISTORY_LAST_N)

        with st.spinner("正在分析截图，请稍候..."):
            result = analyze_screenshot(
                tmp_path,
                ticker_input,
                history_snippets=history_snippets,
            )

        save_analysis(result)

        decision_assessment = st.session_state.decision_assessment
        conversation_decision = (
            decision_assessment
            if decision_assessment is not None
            and _same_ticker(getattr(decision_assessment, "ticker", ""), ticker_input)
            else None
        )

        st.session_state.analysis = result
        st.session_state.conversation = StockConversation(
            result,
            decision_assessment=conversation_decision,
        )
        st.session_state.messages = []
        st.session_state.ticker = ticker_input

        logger.info("Analysis saved: ticker=%s, id=%s", ticker_input, result.id)

    except AnalysisError as exc:
        st.error(f"分析失败：{exc}")
        logger.error("AnalysisError: %s", exc)

    except Exception as exc:
        st.error(f"发生错误：{exc}")
        logger.exception("Unexpected error during analysis")

    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass


# ── 主区域 ────────────────────────────────────────────────

st.title("📈 Stock Analyst")

if st.session_state.decision_assessment is not None:
    render_decision_assessment(
        st.session_state.decision_assessment,
        st.session_state.decision_context,
    )
    if st.session_state.market_index_state is not None:
        render_market_index_state(st.session_state.market_index_state)
    st.divider()

elif st.session_state.market_index_state is not None:
    render_market_index_state(st.session_state.market_index_state)
    st.divider()

if (
    st.session_state.external_market_summary is not None
    and st.session_state.external_market_context is not None
):
    render_external_market_summary(
        st.session_state.external_market_summary,
        st.session_state.external_market_context,
        code=st.session_state.external_market_code,
    )
    st.divider()

if st.session_state.analysis is not None:
    render_stock_analysis_report(st.session_state.analysis)
    st.divider()

if st.session_state.conversation is not None:
    conv: StockConversation = st.session_state.conversation

    st.subheader("💬 深度追问")

    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    user_input = st.chat_input("输入你的问题...")

    if user_input:
        st.session_state.messages.append({"role": "user", "content": user_input})
        with st.chat_message("user"):
            st.markdown(user_input)

        with st.spinner("AI 思考中..."):
            try:
                if _should_refresh_market_context(user_input):
                    refreshed_assessment, refreshed_context = analyze_decision_by_code(
                        conv.ticker,
                        position_context=getattr(st.session_state.decision_assessment, "position_context", None),
                    )
                    st.session_state.decision_assessment = refreshed_assessment
                    st.session_state.decision_context = refreshed_context
                    st.session_state.decision_code = conv.ticker
                    conv.attach_decision_assessment(refreshed_assessment)
                    try:
                        save_decision_assessment(refreshed_assessment)
                    except Exception:
                        logger.exception("Failed to save refreshed decision assessment history")
                reply = conv.chat(user_input)
                reply = reply.encode("utf-8", errors="replace").decode("utf-8")
            except Exception as exc:
                reply = f"（对话出错：{exc}）"
                logger.exception("Chat error")

        st.session_state.messages.append({"role": "assistant", "content": reply})
        with st.chat_message("assistant"):
            st.markdown(reply)

        st.caption(f"第 {conv.round_count} 轮 / 最多 {MAX_DIALOGUE_ROUNDS} 轮")
