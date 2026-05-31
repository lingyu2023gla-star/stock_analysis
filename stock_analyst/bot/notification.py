"""
stock_analyst/bot/notification.py

自动播报机器人的通知发送模块。

当前支持：
- none：测试模式，不发送
- feishu：飞书自定义机器人 webhook

职责：
- 发送文本通知；
- 兼容飞书签名校验；
- 返回结构化发送结果；
- 不调用行情；
- 不调用 LLM；
- 不生成报告；
- 不启动定时器。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import time
from dataclasses import dataclass
from typing import Any

import requests

from stock_analyst.bot.config import BotConfig, load_bot_config

logger = logging.getLogger(__name__)


class NotifyError(Exception):
    """通知发送失败。"""


@dataclass
class NotifyResult:
    """通知发送结果。"""

    success: bool
    channel: str
    skipped: bool = False
    status_code: int | None = None
    response: dict[str, Any] | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "channel": self.channel,
            "skipped": self.skipped,
            "status_code": self.status_code,
            "response": self.response,
            "error": self.error,
        }


def send_notification(
    title: str,
    content: str,
    config: BotConfig | None = None,
) -> NotifyResult:
    """
    发送通知。

    Args:
        title: 通知标题。
        content: 通知正文。
        config: BotConfig。若不传，则从 .env 读取。

    Returns:
        NotifyResult
    """
    config = config or load_bot_config()
    channel = config.notify_channel

    if channel == "none":
        logger.info("Notification skipped because BOT_NOTIFY_CHANNEL=none")
        return NotifyResult(
            success=True,
            channel="none",
            skipped=True,
        )

    if channel == "feishu":
        return _send_feishu_text(
            title=title,
            content=content,
            webhook_url=config.feishu_webhook_url,
            sign_secret=config.feishu_sign_secret,
            mention_all=config.mention_all,
        )

    if channel == "wechat":
        raise NotifyError("wechat notification is not implemented in this step")

    raise NotifyError(f"Unsupported notification channel: {channel}")


def _send_feishu_text(
    title: str,
    content: str,
    webhook_url: str | None,
    sign_secret: str | None = None,
    mention_all: bool = False,
) -> NotifyResult:
    """发送飞书文本消息。"""
    if not webhook_url:
        raise NotifyError("FEISHU_WEBHOOK_URL is empty")

    text = _build_text_message(title, content, mention_all=mention_all)

    payload: dict[str, Any] = {
        "msg_type": "text",
        "content": {
            "text": text,
        },
    }

    if sign_secret:
        timestamp = str(int(time.time()))
        payload["timestamp"] = timestamp
        payload["sign"] = _build_feishu_sign(timestamp, sign_secret)

    try:
        response = requests.post(
            webhook_url,
            json=payload,
            timeout=10,
        )

        response_data = _parse_response_json(response)

        success = _is_feishu_success(response.status_code, response_data)

        result = NotifyResult(
            success=success,
            channel="feishu",
            skipped=False,
            status_code=response.status_code,
            response=response_data,
            error=None if success else _extract_error_message(response_data),
        )

        if not success:
            logger.error("Feishu notification failed: %s", result.to_dict())

        return result

    except requests.RequestException as exc:
        logger.exception("Feishu notification request failed")
        return NotifyResult(
            success=False,
            channel="feishu",
            skipped=False,
            error=str(exc),
        )


def _build_text_message(
    title: str,
    content: str,
    mention_all: bool = False,
) -> str:
    """构建飞书 text 消息内容。"""
    title = title.strip()
    content = content.strip()

    if title and content:
        text = f"{title}\n\n{content}"
    elif title:
        text = title
    else:
        text = content

    if mention_all:
        text = f"{text}\n\n<at user_id=\"all\">所有人</at>"

    return text


def _build_feishu_sign(timestamp: str, secret: str) -> str:
    """
    构建飞书机器人签名。

    当飞书机器人开启“签名校验”时使用。
    """
    string_to_sign = f"{timestamp}\n{secret}"
    hmac_code = hmac.new(
        string_to_sign.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).digest()
    return base64.b64encode(hmac_code).decode("utf-8")


def _parse_response_json(response: requests.Response) -> dict[str, Any]:
    """解析响应 JSON。"""
    try:
        data = response.json()
        if isinstance(data, dict):
            return data
        return {"raw": data}
    except ValueError:
        return {"text": response.text}


def _is_feishu_success(status_code: int, data: dict[str, Any]) -> bool:
    """
    判断飞书 webhook 是否发送成功。

    兼容不同返回格式：
    - {"code": 0, "msg": "success"}
    - {"StatusCode": 0, "StatusMessage": "success"}
    """
    if status_code < 200 or status_code >= 300:
        return False

    if "code" in data:
        return data.get("code") == 0

    if "StatusCode" in data:
        return data.get("StatusCode") == 0

    return True


def _extract_error_message(data: dict[str, Any]) -> str:
    """提取错误信息。"""
    return str(
        data.get("msg")
        or data.get("message")
        or data.get("StatusMessage")
        or data
    )