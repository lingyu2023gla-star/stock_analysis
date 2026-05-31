"""
scripts/test_bot_run_once.py

手动运行一次自动播报任务。
会调用真实行情和 LLM。
默认只生成报告，不发送通知。
加 --notify 后会发送短版报告到配置的通知渠道。
"""

from __future__ import annotations

import argparse
import json

from stock_analyst.bot.config import load_bot_config
from stock_analyst.bot.runner import run_broadcast_once


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--force",
        action="store_true",
        help="忽略 BOT_ENABLED=false，强制运行一次。",
    )

    parser.add_argument(
        "--notify",
        action="store_true",
        help="发送短版报告到 BOT_NOTIFY_CHANNEL。",
    )

    parser.add_argument(
        "--print-report",
        action="store_true",
        help="在终端打印完整报告正文。",
    )

    parser.add_argument(
        "--print-short",
        action="store_true",
        help="在终端打印短版报告正文。",
    )

    return parser.parse_args()


def main() -> None:
    args = parse_args()

    config = load_bot_config()

    result = run_broadcast_once(
        config=config,
        force=args.force,
        send_notify=args.notify,
    )

    print("\n===== Bot Run Summary =====")
    print(json.dumps(result.to_summary_dict(), ensure_ascii=False, indent=2, default=str))

    if args.print_short:
        print("\n===== Short Report =====")
        print(result.short_report_text)

    if args.print_report:
        print("\n===== Full Report =====")
        print(result.report_text)


if __name__ == "__main__":
    main()