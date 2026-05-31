"""
scripts/test_bot_config.py

测试自动播报机器人配置读取。
不调用行情、不调用 LLM、不发送通知。
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from stock_analyst.bot.config import ensure_bot_dirs, load_bot_config


def _mask_secret(value: str | None) -> str | None:
    if not value:
        return value

    if len(value) <= 12:
        return "***"

    return f"{value[:6]}...{value[-6:]}"


def _json_safe(value):
    if isinstance(value, Path):
        return str(value)

    if isinstance(value, dict):
        masked = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if any(token in key_lower for token in ["webhook", "secret", "token", "key"]):
                masked[k] = _mask_secret(v) if isinstance(v, str) else "***"
            else:
                masked[k] = _json_safe(v)
        return masked

    if isinstance(value, list):
        return [_json_safe(item) for item in value]

    return value


def main() -> None:
    config = load_bot_config()
    ensure_bot_dirs(config)

    payload = _json_safe(asdict(config))

    print("\n===== BotConfig =====")
    print(json.dumps(payload, ensure_ascii=False, indent=2))

    print("\n===== Summary =====")
    print("enabled:", config.enabled)
    print("stock_list:", config.stock_list)
    print("timezone:", config.timezone)
    print("schedule_times:", config.schedule_times)
    print("notify_channel:", config.notify_channel)
    print("notification_enabled:", config.notification_enabled)
    print("report_dir exists:", config.report_dir.exists())
    print("state_dir exists:", config.state_file.parent.exists())


if __name__ == "__main__":
    main()