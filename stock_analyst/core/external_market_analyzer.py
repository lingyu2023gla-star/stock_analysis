"""
core/external_market_analyzer.py

股票代码行情分析旁路：
股票代码 → extracted_core compact context → LLM 总结 → ExternalMarketSummary
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import anthropic

from stock_analyst.config import load_settings
from stock_analyst.core.prompts import (
    EXTERNAL_MARKET_SUMMARY_SYSTEM_PROMPT,
    build_external_market_summary_prompt,
)
from stock_analyst.integrations.extracted_core_adapter import build_compact_external_context
from stock_analyst.storage.models import ExternalMarketSummary

logger = logging.getLogger(__name__)

MAX_API_RETRIES = 3
RETRY_SLEEP_SECONDS = 1.5


class ExternalMarketSummaryError(Exception):
    """代码行情总结失败。"""


def analyze_external_market_by_code(
    code: str,
) -> tuple[ExternalMarketSummary, dict[str, Any]]:
    """
    根据股票代码获取外部行情上下文，并调用 LLM 生成结构化总结。

    Returns:
        (summary, compact_context)
    """
    code = code.strip()
    if not code:
        raise ValueError("股票代码不能为空")

    compact_result = build_compact_external_context(code)

    if not compact_result.get("success"):
        raise ExternalMarketSummaryError(
            f"外部行情上下文构建失败：{compact_result.get('error') or compact_result}"
        )

    compact_context = compact_result.get("context") or {}

    raw_text = _call_summary_llm(compact_context)
    data = _parse_json(raw_text)

    return (
        ExternalMarketSummary(raw_llm_response=raw_text, **data),
        compact_context,
    )


def _call_summary_llm(compact_context: dict[str, Any]) -> str:
    """调用 LLM 生成代码行情总结。"""
    settings = load_settings()

    prompt = build_external_market_summary_prompt(compact_context)

    if not settings.market_summary_api_key:
        raise ExternalMarketSummaryError(
            "缺少 MARKET_SUMMARY_API_KEY / CONVERSATION_API_KEY / DEEPSEEK_API_KEY / ANTHROPIC_API_KEY"
        )

    client = anthropic.Anthropic(
        api_key=settings.market_summary_api_key,
        base_url=settings.market_summary_base_url,
    )

    last_exc: Exception | None = None

    for attempt in range(1, MAX_API_RETRIES + 1):
        try:
            response = client.messages.create(
                model=settings.market_summary_model,
                max_tokens=1600,
                temperature=0.2,
                system=EXTERNAL_MARKET_SUMMARY_SYSTEM_PROMPT,
                messages=[
                    {
                        "role": "user",
                        "content": prompt,
                    }
                ],
            )

            text = next(
                (block.text for block in response.content if block.type == "text"),
                "",
            ).strip()

            if not text:
                raise ExternalMarketSummaryError("LLM 返回为空")

            usage = getattr(response, "usage", None)
            if usage:
                logger.info(
                    "External market summary usage: input_tokens=%s output_tokens=%s",
                    getattr(usage, "input_tokens", None),
                    getattr(usage, "output_tokens", None),
                )

            return text

        except anthropic.BadRequestError:
            raise

        except anthropic.APIError as exc:
            last_exc = exc
            logger.warning(
                "External market summary API error on attempt %d/%d: %s",
                attempt,
                MAX_API_RETRIES,
                exc,
            )

            if attempt < MAX_API_RETRIES:
                time.sleep(RETRY_SLEEP_SECONDS)

        except Exception as exc:
            last_exc = exc
            logger.exception("External market summary failed on attempt %d", attempt)

            if attempt < MAX_API_RETRIES:
                time.sleep(RETRY_SLEEP_SECONDS)

    raise ExternalMarketSummaryError(f"代码行情总结失败：{last_exc}") from last_exc


def _parse_json(raw_text: str) -> dict[str, Any]:
    """解析 LLM 返回 JSON。"""
    text = raw_text.strip()

    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:].strip()

    start = text.find("{")
    end = text.rfind("}")

    if start == -1 or end == -1 or end <= start:
        raise ExternalMarketSummaryError(f"未找到合法 JSON：{raw_text[:300]}")

    json_text = text[start : end + 1]

    try:
        return json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise ExternalMarketSummaryError(
            f"LLM JSON 解析失败：{exc}\n原始内容：{raw_text[:500]}"
        ) from exc
