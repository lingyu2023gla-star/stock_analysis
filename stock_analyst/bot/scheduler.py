"""
stock_analyst/bot/scheduler.py

自动播报机器人定时调度模块。

职责：
- 使用 APScheduler 按 BOT_SCHEDULE_TIMES 注册定时任务；
- 到点触发 run_broadcast_once(send_notify=True)；
- 支持工作日跳过；
- 支持手动 run_now；
- 不负责行情分析细节；
- 不负责报告构建细节；
- 不负责通知发送细节；
- 不接入 Streamlit。

注意：
- scheduler.py 应作为独立长期进程运行；
- 不要在 Streamlit app.py 中启动 scheduler，避免 rerun 导致重复任务。
"""

from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from stock_analyst.bot.config import BotConfig, load_bot_config
from stock_analyst.bot.runner import BotRunResult, run_broadcast_once
from stock_analyst.bot.trading_calendar import describe_trading_day, is_basic_trading_day

logger = logging.getLogger(__name__)


def start_bot_scheduler(
    config: BotConfig | None = None,
    *,
    run_now: bool = False,
    send_notify: bool = True,
    force: bool = False,
) -> None:
    """
    启动自动播报调度器。

    Args:
        config: BotConfig。若不传，则从 .env 读取。
        run_now: 启动后是否立即执行一次。
        send_notify: 是否发送通知。
        force: 是否忽略 BOT_ENABLED=false 和非交易日跳过。
    """
    config = config or load_bot_config()
    timezone = _get_timezone(config.timezone)

    if not config.enabled and not force:
        logger.warning("BOT_ENABLED=false，scheduler 不启动。")
        return

    if not config.stock_list:
        logger.warning("BOT_STOCK_LIST 为空，scheduler 不启动。")
        return

    scheduler = BlockingScheduler(timezone=timezone)

    for schedule_time in config.schedule_times:
        hour, minute = _parse_hhmm(schedule_time)

        trigger = CronTrigger(
            hour=hour,
            minute=minute,
            second=0,
            timezone=timezone,
        )

        job_id = f"stock_broadcast_{hour:02d}_{minute:02d}"

        scheduler.add_job(
            func=_scheduled_broadcast_job,
            trigger=trigger,
            id=job_id,
            name=f"Stock broadcast {schedule_time}",
            kwargs={
                "send_notify": send_notify,
                "force": force,
            },
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )

        logger.info("Registered bot job: id=%s time=%s timezone=%s", job_id, schedule_time, config.timezone)

    if run_now:
        logger.info("run_now=true，启动后立即执行一次自动播报。")
        _scheduled_broadcast_job(send_notify=send_notify, force=force)

    logger.info(
        "Bot scheduler started: timezone=%s schedule_times=%s send_notify=%s",
        config.timezone,
        config.schedule_times,
        send_notify,
    )

    try:
        scheduler.start()
    except KeyboardInterrupt:
        logger.info("Bot scheduler stopped by user.")
    finally:
        scheduler.shutdown(wait=False)


def run_scheduled_broadcast_once(
    *,
    send_notify: bool = True,
    force: bool = False,
) -> BotRunResult | None:
    """
    执行一次被 scheduler 触发的自动播报任务。

    这个函数会重新读取 .env 中的配置，方便长期进程中调整股票列表或通知配置后生效。
    """
    config = load_bot_config()
    now = datetime.now(_get_timezone(config.timezone))

    if not config.enabled and not force:
        logger.info("BOT_ENABLED=false，本次定时任务跳过。")
        return None

    if config.skip_non_trading_day and not force and not config.force_run:
        if not is_basic_trading_day(now):
            logger.info("非交易日跳过：%s", describe_trading_day(now))
            return None

    logger.info("开始执行定时自动播报：now=%s stocks=%s", now.isoformat(), config.stock_list)

    result = run_broadcast_once(
        config=config,
        force=force or config.force_run,
        send_notify=send_notify,
    )

    logger.info("定时自动播报完成：%s", result.to_summary_dict())
    logger.info("定时自动播报短报：\n%s", result.short_report_text.strip())
    return result


def _scheduled_broadcast_job(
    *,
    send_notify: bool = True,
    force: bool = False,
) -> None:
    """APScheduler job 包装函数，捕获异常，避免调度器退出。"""
    try:
        run_scheduled_broadcast_once(
            send_notify=send_notify,
            force=force,
        )
    except Exception as exc:
        logger.exception("Scheduled broadcast job failed: %s", exc)


def _get_timezone(timezone_name: str) -> ZoneInfo:
    """获取 ZoneInfo 时区。"""
    try:
        return ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Invalid BOT_TIMEZONE: {timezone_name}") from exc


def _parse_hhmm(value: str) -> tuple[int, int]:
    """解析 HH:MM。config.py 已做校验，这里只做转换。"""
    hour_text, minute_text = value.split(":", 1)
    return int(hour_text), int(minute_text)
