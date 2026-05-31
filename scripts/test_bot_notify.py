"""
scripts/test_bot_notify.py

测试自动播报机器人通知发送。
只发送一条测试消息，不调用行情、不调用 LLM。
"""

from __future__ import annotations

import argparse
import json

from stock_analyst.bot.config import load_bot_config
from stock_analyst.bot.notification import send_notification


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--title",
        default="📈 Stock Analyst Bot 测试消息",
        help="测试消息标题。",
    )

    parser.add_argument(
        "--content",
        default=(
            "这是一条飞书机器人通知测试。\n"
            "如果你能看到这条消息，说明 FEISHU_WEBHOOK_URL 已配置成功。"
        ),
        help="测试消息内容。",
    )

    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = load_bot_config()

    result = send_notification(
        title=args.title,
        content=args.content,
        config=config,
    )

    print("\n===== Notify Result =====")
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()