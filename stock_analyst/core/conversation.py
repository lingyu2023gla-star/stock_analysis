"""
core/conversation.py
多轮对话管理，基于已完成的 StockAnalysis 进行深度交流。
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import anthropic

from stock_analyst.config import load_settings
from stock_analyst.core.prompts import CONVERSATION_SYSTEM_PROMPT, build_conversation_context
from stock_analyst.storage.models import DecisionAssessment, StockAnalysis

logger = logging.getLogger(__name__)

MODEL = "deepseek-v4-pro"
DEFAULT_BASE_URL = "https://api.deepseek.com/anthropic"

# 滑动窗口保留的最大对话轮数（一轮 = user + assistant 各一条）
MAX_DIALOGUE_ROUNDS = 10

# 对话调用的稳定性参数
MAX_API_RETRIES = 3
RETRY_SLEEP_SECONDS = 1.5
CONVERSATION_TEMPERATURE = 0.2


class ConversationError(Exception):
    """多轮对话调用失败时抛出。"""


class StockConversation:
    """
    基于单次 StockAnalysis 的多轮对话会话。

    维护滑动窗口对话历史，自动调用 Claude / DeepSeek Anthropic-compatible API。
    初始上下文始终保留，用户对话按滑动窗口截断。

    设计原则：
    - 不在 conversation.py 中定义新的业务数据模型；
    - 用户持仓信息只做轻量识别，作为 prompt hint 注入；
    - 具体个性化建议仍由模型基于结构化分析上下文生成；
    - 后续若要强结构化个性化建议，应在 storage/models.py 中定义 PositionContext 等模型。
    """

    def __init__(
        self,
        analysis: StockAnalysis,
        decision_assessment: DecisionAssessment | None = None,
    ) -> None:
        """
        初始化对话会话。

        Args:
            analysis: 已完成的股票分析结果，作为对话上下文。
        """
        self.analysis = analysis
        self.ticker = analysis.ticker
        self.decision_assessment = decision_assessment

        settings = load_settings()
        self._model = settings.conversation_model
        self._base_url = settings.conversation_base_url
        self._api_key = settings.conversation_api_key

        if not self._api_key:
            logger.warning(
                "No API key found for conversation. "
                "Expected CONVERSATION_API_KEY, DEEPSEEK_API_KEY, or ANTHROPIC_API_KEY."
            )

        self._client = anthropic.Anthropic(
            api_key=self._api_key,
            base_url=self._base_url,
        )

        # 构建初始上下文消息（assistant 角色，让模型“记住”刚才的结构化分析）
        self._base_context_text = _clean_text(build_conversation_context(analysis))

        self._context_message: dict[str, str] = {
            "role": "assistant",
            "content": self._build_context_text(),
        }

        # 用户对话历史（不含初始上下文）
        self._dialogue: list[dict[str, str]] = []

        logger.info(
            "Initialized conversation: ticker=%s analysis_id=%s model=%s base_url=%s",
            self.ticker,
            analysis.id,
            self._model,
            self._base_url,
        )

    def attach_decision_assessment(self, decision_assessment: DecisionAssessment) -> None:
        """
        将结构化持仓决策参考注入后续对话上下文。

        重建上下文而不是在原内容上追加，避免用户重复点击决策分析后产生重复片段。
        """
        self.decision_assessment = decision_assessment
        self._context_message["content"] = self._build_context_text()

        logger.info(
            "Attached decision assessment to conversation: ticker=%s decision_ticker=%s",
            self.ticker,
            decision_assessment.ticker,
        )

    def clear_decision_assessment(self) -> None:
        """Remove structured decision context from subsequent chat prompts."""
        self.decision_assessment = None
        self._context_message["content"] = self._build_context_text()
        logger.info("Cleared decision assessment from conversation: ticker=%s", self.ticker)

    def chat(self, user_input: str) -> str:
        """
        发送用户消息并获取 AI 回复。

        Args:
            user_input: 用户输入文本。

        Returns:
            AI 回复文本。

        Raises:
            ValueError: 用户输入为空字符串。
            ConversationError: 对话返回为空或 API 调用失败。
            anthropic.APIError: 非可重试 API 错误透传。
        """
        user_input = _clean_text(user_input)
        if not user_input:
            raise ValueError("用户输入不能为空")

        # 对用户持仓信息做轻量识别，并将识别结果作为隐藏提示注入模型。
        # UI 中仍然展示用户原话，不展示 augmented_input。
        augmented_input = _augment_user_input_with_position_hints(user_input, self.analysis)

        self._dialogue.append(
            {
                "role": "user",
                "content": augmented_input,
            }
        )

        # 滑动窗口截断
        self._trim_dialogue()

        # 构造完整消息列表：初始上下文 + 用户对话历史
        messages = [self._context_message] + self._dialogue

        logger.debug(
            "Sending chat request: ticker=%s round=%d messages_count=%d",
            self.ticker,
            self.round_count + 1,
            len(messages),
        )

        response = self._call_api_with_retry(messages)

        reply_text = next(
            (block.text for block in response.content if block.type == "text"),
            "",
        )
        reply_text = _clean_text(reply_text)

        if not reply_text:
            raise ConversationError("多轮对话返回为空。")

        self._dialogue.append(
            {
                "role": "assistant",
                "content": reply_text,
            }
        )

        self._trim_dialogue()

        logger.debug(
            "Received reply: ticker=%s round=%d reply_length=%d",
            self.ticker,
            self.round_count,
            len(reply_text),
        )

        return reply_text

    def _call_api_with_retry(self, messages: list[dict[str, str]]) -> Any:
        """
        调用对话 API，并对代理或服务端偶发错误做有限重试。

        说明：
        - 对于明显的请求格式错误，不盲目重试；
        - 对于代理偶发的 Invalid JSON request body、429、5xx、连接错误等进行有限重试；
        - 这可以兼容未来切换不同 API URL 或兼容网关的场景。
        """
        last_exc: Exception | None = None

        for attempt in range(1, MAX_API_RETRIES + 1):
            try:
                logger.debug(
                    "Conversation API attempt %d/%d: ticker=%s",
                    attempt,
                    MAX_API_RETRIES,
                    self.ticker,
                )

                return self._client.messages.create(
                    model=self._model,
                    max_tokens=2048,
                    temperature=CONVERSATION_TEMPERATURE,
                    system=CONVERSATION_SYSTEM_PROMPT,
                    messages=messages,
                )

            except anthropic.BadRequestError as exc:
                last_exc = exc

                # BadRequest 通常不重试；只有代理侧偶发 JSON 转发错误才重试。
                if not _looks_like_proxy_json_error(exc):
                    raise

                logger.warning(
                    "Conversation proxy JSON error on attempt %d/%d: %s",
                    attempt,
                    MAX_API_RETRIES,
                    exc,
                )

                if attempt < MAX_API_RETRIES:
                    time.sleep(RETRY_SLEEP_SECONDS)
                else:
                    break

            except anthropic.APIError as exc:
                last_exc = exc

                if not _is_retryable_api_error(exc):
                    raise

                logger.warning(
                    "Retryable conversation API error on attempt %d/%d: %s",
                    attempt,
                    MAX_API_RETRIES,
                    exc,
                )

                if attempt < MAX_API_RETRIES:
                    time.sleep(RETRY_SLEEP_SECONDS)
                else:
                    break

        assert last_exc is not None
        raise ConversationError(f"多轮对话 API 调用失败：{last_exc}") from last_exc

    def _trim_dialogue(self) -> None:
        """
        滑动窗口逻辑：保持 _dialogue 最多 MAX_DIALOGUE_ROUNDS * 2 条消息。

        超出时从头部截断，始终保留最新对话。
        截断后尽量保证第一条消息是 role=="user"（user/assistant 成对）。
        """
        max_messages = MAX_DIALOGUE_ROUNDS * 2

        if len(self._dialogue) <= max_messages:
            return

        self._dialogue = self._dialogue[-max_messages:]

        if self._dialogue and self._dialogue[0]["role"] != "user":
            self._dialogue = self._dialogue[1:]

        logger.debug(
            "Trimmed dialogue: ticker=%s kept_messages=%d",
            self.ticker,
            len(self._dialogue),
        )

    def reset(self) -> None:
        """
        清空对话历史，重新开始对话。

        初始上下文保持不变。
        """
        self._dialogue = []
        logger.info("Reset conversation: ticker=%s", self.ticker)

    @property
    def round_count(self) -> int:
        """返回当前对话窗口内的轮数（一轮 = user + assistant 各一条）。"""
        return len(self._dialogue) // 2

    def _build_context_text(self) -> str:
        """组合截图分析上下文和可选的持仓决策上下文。"""
        if self.decision_assessment is None:
            return self._base_context_text

        return "\n\n".join(
            [
                self._base_context_text,
                _build_decision_context(self.decision_assessment),
            ]
        )


# ── 输入增强与持仓信息轻量识别 ─────────────────────────────

def _clean_text(text: str) -> str:
    """清洗非法 Unicode surrogate 字符，并去除首尾空白。"""
    return str(text).encode("utf-8", errors="replace").decode("utf-8").strip()


def _augment_user_input_with_position_hints(
    user_input: str,
    analysis: StockAnalysis,
) -> str:
    """
    对用户输入做轻量持仓信息识别，并将识别结果作为提示附加给模型。

    该函数不返回结构化业务对象，只构造 prompt hint。
    若用户输入与识别结果冲突，模型应以用户原话为准。
    """
    hints = _detect_position_hints(user_input)

    if not _should_augment_with_hints(user_input, hints):
        return user_input

    current_price = getattr(analysis, "current_price", None)
    current_price_text = (
        f"{current_price:.2f}" if isinstance(current_price, (int, float)) else "未识别"
    )

    cost_text = hints["cost_text"]
    cost_value = hints["cost_value"]

    cost_relation_text = "未判断"
    pnl_text = "未计算"

    if cost_value is not None and isinstance(current_price, (int, float)) and cost_value > 0:
        diff = float(current_price) - cost_value
        pnl_pct = diff / cost_value * 100
        if pnl_pct > 0:
            cost_relation_text = "当前价高于用户成本，用户大致处于浮盈状态"
        elif pnl_pct < 0:
            cost_relation_text = "当前价低于用户成本，用户大致处于浮亏状态"
        else:
            cost_relation_text = "当前价接近用户成本"
        pnl_text = f"{pnl_pct:+.1f}%"

    hint_lines = [
        "[系统辅助识别]",
        "以下内容仅用于帮助模型判断用户是否提供了持仓相关信息；若与用户原话不一致，必须以用户原话为准。",
        f"- 当前报告的 current_price：{current_price_text}",
        f"- 是否可能提供持仓成本：{'是' if hints['has_cost'] else '否'}",
        f"- 识别到的成本数字：{cost_text or '未识别'}",
        f"- 成本相对当前价：{cost_relation_text}",
        f"- 粗略浮盈亏比例：{pnl_text}",
        f"- 是否可能提供仓位：{'是' if hints['has_position'] else '否'}",
        f"- 识别到的仓位描述：{hints['position_text'] or '未识别'}",
        f"- 是否提供持仓周期：{'是' if hints['has_horizon'] else '否'}",
        f"- 识别到的持仓周期描述：{hints['horizon_text'] or '未识别'}",
        f"- 是否提供风险偏好：{'是' if hints['has_risk_preference'] else '否'}",
        f"- 识别到的风险偏好描述：{hints['risk_text'] or '未识别'}",
        f"- 是否讨论补仓/加仓/做T：{'是' if hints['mentions_add_position'] else '否'}",
        "",
        "[回答要求]",
        "- 如果用户提供了成本和仓位，必须结合 current_price、支撑区、压力区和技术动作区间回答。",
        "- 如果用户没有说明持仓周期或风险偏好，默认按短线风险控制口径回答，并明确说明该假设。",
        "- 回答必须采用条件化方案，不得给出绝对化投资指令。",
        "- 不得凭空引入初始报告中没有出现的新关键价位。",
        "",
        "[用户原话]",
        user_input,
    ]

    return "\n".join(hint_lines)


def _build_decision_context(assessment: DecisionAssessment) -> str:
    """将结构化决策结果压缩为对话可用的上下文片段。"""
    lines = [
        "[持仓决策参考]",
        "以下为规则引擎基于行情上下文和用户持仓信息生成的实验性决策参考；回答追问时应优先引用这些风险边界，且不得给出确定性投资指令。",
        f"- 股票：{assessment.name or assessment.ticker}（{assessment.ticker}）",
        f"- 当前价：{_format_optional_price(assessment.price)}",
        f"- 周期判断：{_stock_cycle_text(assessment.stock_cycle.stage)}；{assessment.stock_cycle.rationale}",
        f"- 进场条件：{_condition_status_text(assessment.entry_conditions.overall_status)}；{assessment.entry_conditions.rationale}",
        f"- 最终结论：{_decision_stance_text(assessment.final_stance)}；{assessment.summary}",
        f"- 置信度：{assessment.confidence:.0%}；规则版本：{assessment.rule_version}",
    ]

    if assessment.sector_selection is not None:
        sector = assessment.sector_selection
        lines.append(
            "- 板块选择："
            f"{_condition_status_text(sector.overall_status)}；{sector.rationale}"
        )
        if sector.primary_boards:
            lines.append("- 所属板块：" + "；".join(sector.primary_boards[:5]))
        if sector.strong_sectors:
            lines.append("- 领涨板块：" + "；".join(sector.strong_sectors[:5]))

    if assessment.stock_selection is not None:
        stock = assessment.stock_selection
        unmet = [
            condition.name
            for condition in stock.conditions
            if _enum_value(condition.status) == "unmet"
        ][:5]
        lines.append(
            "- 选股标准："
            f"{_condition_status_text(stock.overall_status)}；{stock.rationale}"
        )
        if unmet:
            lines.append("- 未通过选股项：" + "；".join(unmet))

    if assessment.position_context is not None:
        position = assessment.position_context
        lines.extend(
            [
                "- 用户持仓："
                f"成本={_format_optional_price(position.cost_price)}，"
                f"仓位={_format_pct(position.position_pct)}，"
                f"持有天数={position.holding_days if position.holding_days is not None else '未提供'}，"
                f"风格={_trade_style_text(position.trade_style)}，"
                f"风险承受={_risk_tolerance_text(position.risk_tolerance)}",
            ]
        )

    if assessment.position_plan is not None:
        plan = assessment.position_plan
        lines.extend(
            [
                "- 仓位控制："
                f"动作={_position_action_text(plan.action)}，"
                f"当前仓位={_format_pct(plan.current_position_pct)}，"
                f"目标区间={_format_pct(plan.target_position_min_pct)}-{_format_pct(plan.target_position_max_pct)}，"
                f"浮盈浮亏={_format_optional_pct(plan.profit_loss_pct)}；"
                f"{plan.rationale}",
            ]
        )

        if plan.controls:
            lines.append("- 仓位要点：" + "；".join(plan.controls[:4]))

        if plan.exit_triggers:
            trigger_text = "；".join(
                f"{trigger.name}（{_risk_severity_text(trigger.severity)}：{trigger.action_hint}）"
                for trigger in plan.exit_triggers[:5]
            )
            lines.append(f"- 卖出触发器：{trigger_text}")

        if plan.failure_plan is not None:
            failure_items = (
                plan.failure_plan.invalidation_conditions
                + plan.failure_plan.stop_adding_conditions
                + plan.failure_plan.profit_protection_conditions
                + plan.failure_plan.t_trade_failure_rules
                + plan.failure_plan.emergency_risk_rules
            )
            if failure_items:
                lines.append("- 失败预案：" + "；".join(failure_items[:6]))

    warnings = assessment.risk_checklist.hard_blocks + assessment.risk_checklist.warnings
    if warnings:
        lines.append(
            "- 避雷清单："
            + "；".join(
                f"{item.name}（{_risk_severity_text(item.severity)}：{item.rationale}）"
                for item in warnings[:5]
            )
        )

    if assessment.suggested_focus:
        lines.append("- 后续关注：" + "；".join(assessment.suggested_focus[:5]))

    return _clean_text("\n".join(lines))


def _enum_value(value: Any) -> str:
    return getattr(value, "value", str(value))


def _decision_stance_text(stance: Any) -> str:
    mapping = {
        "avoid": "回避",
        "watch": "观察",
        "wait_for_confirmation": "等待确认",
        "qualified_watchlist": "纳入观察池",
        "hold_with_risk_control": "持有并控风险",
        "reduce_risk": "降低风险",
    }
    value = _enum_value(stance)
    return mapping.get(value, value)


def _stock_cycle_text(stage: Any) -> str:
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
    value = _enum_value(stage)
    return mapping.get(value, value)


def _condition_status_text(status: Any) -> str:
    mapping = {
        "met": "满足",
        "unmet": "未满足",
        "unknown": "待确认",
    }
    value = _enum_value(status)
    return mapping.get(value, value)


def _position_action_text(action: Any) -> str:
    mapping = {
        "keep_empty": "保持空仓",
        "small_trial": "轻仓试错",
        "hold_observe": "持有观察",
        "hold_with_risk_control": "持有控风险",
        "batch_take_profit": "分批止盈",
        "reduce_exposure": "降低暴露",
        "avoid_adding": "避免加仓",
    }
    value = _enum_value(action)
    return mapping.get(value, value)


def _risk_severity_text(severity: Any) -> str:
    mapping = {
        "info": "提示",
        "warning": "警示",
        "block": "阻断",
    }
    value = _enum_value(severity)
    return mapping.get(value, value)


def _risk_tolerance_text(tolerance: Any) -> str:
    mapping = {
        "low": "低",
        "medium": "中",
        "high": "高",
    }
    value = _enum_value(tolerance)
    return mapping.get(value, value)


def _trade_style_text(style: Any) -> str:
    mapping = {
        "short_swing": "短线波段",
        "mid_trend": "中期趋势",
        "long_position": "长期持有",
        "t_trade": "做 T",
    }
    value = _enum_value(style)
    return mapping.get(value, value)


def _format_optional_price(value: float | None) -> str:
    return f"{value:.2f}" if isinstance(value, (int, float)) else "未提供"


def _format_pct(value: float | None) -> str:
    return f"{value:.0%}" if isinstance(value, (int, float)) else "未提供"


def _format_optional_pct(value: float | None) -> str:
    return f"{value:.2f}%" if isinstance(value, (int, float)) else "未计算"


def _should_augment_with_hints(user_input: str, hints: dict[str, Any]) -> bool:
    """
    判断是否需要向模型注入持仓识别提示。

    对明显的持仓/操作类问题注入提示；
    对纯技术解释类问题保持原始输入，避免上下文过重。
    """
    if (
        hints["has_cost"]
        or hints["has_position"]
        or hints["has_horizon"]
        or hints["has_risk_preference"]
        or hints["mentions_add_position"]
    ):
        return True

    intent_keywords = [
        "怎么办",
        "怎么处理",
        "怎么操作",
        "要不要",
        "能不能",
        "该不该",
        "持有",
        "拿着",
        "卖",
        "走",
        "割",
        "减仓",
        "止盈",
        "买",
        "追",
        "补",
        "加仓",
        "做T",
        "做t",
    ]

    return any(keyword in user_input for keyword in intent_keywords)


def _detect_position_hints(user_input: str) -> dict[str, Any]:
    """
    轻量识别用户输入中是否包含成本、仓位、周期、风险偏好和补仓意图。

    注意：
    - 这不是严格的自然语言解析器；
    - 结果只作为 prompt hint；
    - 最终判断仍由模型结合用户原话和结构化分析上下文完成。
    """
    text = user_input.strip()

    cost_text = _extract_cost_text(text)
    cost_value = _safe_float(cost_text)

    position_text = _extract_position_text(text)
    horizon_text = _extract_first_keyword(
        text,
        [
            "日内",
            "短线",
            "中线",
            "长线",
            "波段",
            "做T",
            "做t",
            "持有几天",
            "持有几周",
            "拿几天",
            "拿几周",
            "拿几个月",
        ],
    )
    risk_text = _extract_first_keyword(
        text,
        [
            "保守",
            "稳健",
            "激进",
            "风险偏好",
            "风险承受",
            "能承受",
            "亏多少",
            "最大亏损",
            "回撤",
        ],
    )

    add_position_keywords = [
        "补仓",
        "加仓",
        "摊平",
        "摊低",
        "做T",
        "做t",
        "低吸",
        "还能买吗",
        "要不要买",
        "能不能买",
        "可不可以买",
    ]

    return {
        "has_cost": cost_text is not None,
        "cost_text": cost_text,
        "cost_value": cost_value,
        "has_position": position_text is not None,
        "position_text": position_text,
        "has_horizon": horizon_text is not None,
        "horizon_text": horizon_text,
        "has_risk_preference": risk_text is not None,
        "risk_text": risk_text,
        "mentions_add_position": any(keyword in text for keyword in add_position_keywords),
    }


def _extract_cost_text(text: str) -> str | None:
    """提取用户输入中的成本价数字。"""
    patterns = [
        r"(?:成本|均价|买入价|持仓价|持仓成本)\s*(?:是|为|在|:|：)?\s*(\d+(?:\.\d+)?)",
        r"(\d+(?:\.\d+)?)\s*(?:的)?\s*(?:成本|均价|买入价|持仓价|买的|入的)",
    ]

    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1)

    return None


def _extract_position_text(text: str) -> str | None:
    """提取用户输入中的仓位描述。"""
    keyword_positions = [
        "空仓",
        "底仓",
        "轻仓",
        "半仓",
        "重仓",
        "满仓",
        "一成仓",
        "二成仓",
        "三成仓",
        "四成仓",
        "五成仓",
        "六成仓",
        "七成仓",
        "八成仓",
        "九成仓",
        "1成仓",
        "2成仓",
        "3成仓",
        "4成仓",
        "5成仓",
        "6成仓",
        "7成仓",
        "8成仓",
        "9成仓",
    ]

    found = _extract_first_keyword(text, keyword_positions)
    if found:
        return found

    patterns = [
        r"(?:仓位)?\s*(\d+(?:\.\d+)?)\s*成\s*(?:仓|仓位)?",
        r"(?:仓位)?\s*(\d+(?:\.\d+)?)\s*%\s*(?:仓|仓位)?",
    ]

    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(0).strip()

    return None


def _extract_first_keyword(text: str, keywords: list[str]) -> str | None:
    """返回文本中命中的第一个关键词。"""
    return next((keyword for keyword in keywords if keyword in text), None)


def _safe_float(value: str | None) -> float | None:
    """安全转换 float。"""
    if value is None:
        return None

    try:
        return float(value)
    except ValueError:
        return None


def _is_retryable_api_error(exc: anthropic.APIError) -> bool:
    """判断是否为可重试 API 错误。"""
    status_code = getattr(exc, "status_code", None)

    if status_code in {408, 409, 429, 500, 502, 503, 504}:
        return True

    text = str(exc).lower()
    retryable_keywords = [
        "timeout",
        "temporarily unavailable",
        "connection",
        "rate limit",
        "overloaded",
        "server error",
        "bad gateway",
        "service unavailable",
        "gateway timeout",
    ]

    return any(keyword in text for keyword in retryable_keywords)


def _looks_like_proxy_json_error(exc: Exception) -> bool:
    """
    判断是否为代理侧偶发 JSON 解析/转发错误。

    这类错误在代理场景下可能并非本地 payload 结构错误，
    因此允许有限重试。
    """
    text = str(exc)
    return (
        "Invalid JSON request body" in text
        or "invalid json request body" in text.lower()
        or "'type': '<nil>'" in text
        or '"type": "<nil>"' in text
    )
