"""
scripts/run_bot_scheduler.py

启动自动播报机器人定时器。

用法：
    PYTHONPATH=$(pwd) python scripts/run_bot_scheduler.py

测试：
    PYTHONPATH=$(pwd) python scripts/run_bot_scheduler.py --run-now --no-notify --force

正式本地长期运行：
    PYTHONPATH=$(pwd) python scripts/run_bot_scheduler.py
"""

from __future__ import annotations

import argparse
import logging

from stock_analyst.bot.config import load_bot_config
from stock_analyst.bot.scheduler import start_bot_scheduler


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--run-now",
        action="store_true",
        help="启动后立即执行一次。",
    )

    parser.add_argument(
        "--no-notify",
        action="store_true",
        help="不发送通知，只生成报告。用于测试。",
    )

    parser.add_argument(
        "--force",
        action="store_true",
        help="忽略 BOT_ENABLED=false 和非交易日跳过。",
    )

    return parser.parse_args()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    )

    args = parse_args()
    config = load_bot_config()

    start_bot_scheduler(
        config=config,
        run_now=args.run_now,
        send_notify=not args.no_notify,
        force=args.force,
    )


if __name__ == "__main__":
    main()