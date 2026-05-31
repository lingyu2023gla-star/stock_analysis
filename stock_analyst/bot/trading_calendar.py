"""
stock_analyst/bot/trading_calendar.py

自动播报机器人的交易日判断模块。

第一版只做基础工作日判断：
- 周一到周五：视为交易日
- 周六、周日：视为非交易日

后续可扩展为 A 股交易日历、节假日判断、半日市判断等。
"""

from __future__ import annotations

from datetime import datetime


def is_basic_trading_day(now: datetime) -> bool:
    """
    判断是否为基础交易日。

    Args:
        now: 当前时间，建议传入带时区 datetime。

    Returns:
        周一到周五返回 True，周末返回 False。
    """
    return now.weekday() < 5


def describe_trading_day(now: datetime) -> str:
    """返回交易日判断说明。"""
    if is_basic_trading_day(now):
        return f"{now.date()} 是工作日，按基础规则视为交易日"

    return f"{now.date()} 是周末，按基础规则跳过"