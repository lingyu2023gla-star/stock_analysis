"""
core/analyzer.py
Claude Vision API 调用，将股票截图解析为结构化 StockAnalysis。
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import anthropic

from stock_analyst.config import load_settings
from stock_analyst.storage.models import StockAnalysis
from stock_analyst.core.prompts import ANALYST_SYSTEM_PROMPT, build_analysis_prompt
from stock_analyst.core.image import load_image

logger = logging.getLogger(__name__)

MODEL = "claude-sonnet-4-6"

# 针对第三方代理偶发 400 的有限重试次数
MAX_API_RETRIES = 3

# 每次重试之间的等待时间，单位：秒
RETRY_SLEEP_SECONDS = 1.5


class AnalysisError(Exception):
    """LLM 返回内容无法解析为 StockAnalysis 时抛出。"""


def analyze_screenshot(
    image_path: str,
    ticker: str,
    history_snippets: list[str] | None = None,
) -> StockAnalysis:
    """
    调用 Claude Vision API 分析股票截图，返回结构化分析结果。

    Args:
        image_path: 截图文件路径（PNG / JPG / JPEG / WEBP / GIF）。
        ticker: 股票代码，如 "AAPL"。
        history_snippets: 历史分析摘要列表，由 StockAnalysis.to_history_snippet() 生成。

    Returns:
        解析后的 StockAnalysis 实例。

    Raises:
        AnalysisError: LLM 输出无法解析为合法 JSON 或不符合 StockAnalysis schema。
        anthropic.APIError: API 调用本身失败时透传。
    """
    settings = load_settings()
    client = anthropic.Anthropic(
        api_key=settings.anthropic_api_key,
        base_url=settings.anthropic_base_url,
    )

    image_b64, media_type = load_image(image_path)

    user_prompt = build_analysis_prompt(ticker, history_snippets)
    payload = _build_payload(
        image_b64=image_b64,
        media_type=media_type,
        user_prompt=user_prompt,
        model=settings.vision_model,
    )

    _log_payload_debug(
        payload=payload,
        image_b64=image_b64,
        media_type=media_type,
        user_prompt=user_prompt,
        label="with_history" if history_snippets else "no_history",
    )

    try:
        response = _call_claude_with_retry(client, payload)
    except anthropic.BadRequestError as exc:
        if history_snippets and _looks_like_proxy_json_error(exc):
            logger.warning(
                "Request with history failed due to proxy JSON error. "
                "Retrying without history. error=%s",
                exc,
            )

            fallback_prompt = build_analysis_prompt(ticker, history_snippets=None)
            fallback_payload = _build_payload(
                image_b64=image_b64,
                media_type=media_type,
                user_prompt=fallback_prompt,
                model=settings.vision_model,
            )

            _log_payload_debug(
                payload=fallback_payload,
                image_b64=image_b64,
                media_type=media_type,
                user_prompt=fallback_prompt,
                label="fallback_no_history",
            )

            response = _call_claude_with_retry(client, fallback_payload)
        else:
            raise

    raw_text = next(
        (block.text for block in response.content if block.type == "text"), ""
    )
    logger.debug("Raw LLM response length=%d", len(raw_text))

    return _parse_response(raw_text, ticker)


def _build_payload(
    image_b64: str,
    media_type: str,
    user_prompt: str,
    model: str = MODEL,
) -> dict[str, Any]:
    """
    构造 Anthropic Messages API 请求体。

    单独拆出该函数，便于在请求前进行本地 JSON 序列化检查、
    请求体大小统计和后续 mock 测试。
    """
    if not isinstance(user_prompt, str):
        raise TypeError(f"user_prompt 必须是 str，当前为 {type(user_prompt)}")

    messages = [
        {
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": image_b64,
                    },
                },
                {
                    "type": "text",
                    "text": user_prompt,
                },
            ],
        }
    ]

    return {
        "model": model,
        "max_tokens": 4096,
        "temperature": 0,
        "system": ANALYST_SYSTEM_PROMPT,
        "messages": messages,
    }


def _log_payload_debug(
    payload: dict[str, Any],
    image_b64: str,
    media_type: str,
    user_prompt: str,
    label: str,
) -> None:
    """
    记录请求体调试信息。

    不记录完整 base64 内容，只记录长度、prompt 长度和最终 JSON 请求体大小。
    json.dumps 成功说明本地 payload 可被正常 JSON 序列化。
    """
    try:
        payload_json = json.dumps(payload, ensure_ascii=False)
    except TypeError as exc:
        raise TypeError(f"本地 payload 无法 JSON 序列化: {exc}") from exc

    payload_size_kb = len(payload_json.encode("utf-8")) / 1024

    logger.debug(
        (
            "payload_debug label=%s base64_len=%d media_type=%s "
            "prompt_len=%d payload_size_kb=%.1f"
        ),
        label,
        len(image_b64),
        media_type,
        len(user_prompt),
        payload_size_kb,
    )


def _call_claude_with_retry(
    client: anthropic.Anthropic,
    payload: dict[str, Any],
) -> Any:
    """
    调用 Claude API。

    这里专门对第三方代理偶发的：
        400 - Invalid JSON request body
    做有限重试。

    正常情况下，400 表示请求格式错误，不应盲目重试。
    但当前测试现象是同一请求偶发成功/失败，因此将该类代理错误视作可重试错误。
    """
    last_exc: Exception | None = None

    for attempt in range(1, MAX_API_RETRIES + 1):
        try:
            logger.debug("Claude API request attempt %d/%d", attempt, MAX_API_RETRIES)
            return client.messages.create(**payload)

        except anthropic.BadRequestError as exc:
            last_exc = exc

            if not _looks_like_proxy_json_error(exc):
                raise

            logger.warning(
                "Proxy returned Invalid JSON request body on attempt %d/%d. error=%s",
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
            raise

    assert last_exc is not None
    raise last_exc


def _looks_like_proxy_json_error(exc: Exception) -> bool:
    """
    判断是否为第三方代理偶发 JSON 解析/转发错误。

    典型错误：
        anthropic.BadRequestError: Error code: 400 -
        {'error': {'type': '<nil>', 'message': 'Invalid JSON request body...'}}
    """
    text = str(exc)
    return (
        "Invalid JSON request body" in text
        or "invalid json request body" in text.lower()
        or "'type': '<nil>'" in text
        or '"type": "<nil>"' in text
    )


def _parse_response(raw_text: str, ticker: str) -> StockAnalysis:
    """将 LLM 原始文本解析为 StockAnalysis，失败时抛出 AnalysisError。"""
    text = raw_text.strip()

    if text.startswith("```"):
        lines = text.splitlines()
        start = 1 if lines[0].startswith("```") else 0
        end = len(lines) - 1 if lines[-1].strip() == "```" else len(lines)
        text = "\n".join(lines[start:end]).strip()

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AnalysisError(
            f"LLM 输出不是合法 JSON（ticker={ticker}）: {exc}\n原始内容：{raw_text[:300]}"
        ) from exc

    try:
        return StockAnalysis(ticker=ticker, raw_llm_response=raw_text, **data)
    except Exception as exc:
        raise AnalysisError(
            f"JSON 无法解析为 StockAnalysis（ticker={ticker}）: {exc}\n原始内容：{raw_text[:300]}"
        ) from exc
