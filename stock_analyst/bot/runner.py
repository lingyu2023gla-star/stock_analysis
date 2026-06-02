"""
stock_analyst/bot/runner.py

自动播报机器人单次任务执行器。

职责：
- 读取 BotConfig；
- 遍历 BOT_STOCK_LIST；
- 对每只股票调用 analyze_external_market_by_code()；
- 单只股票失败不影响其他股票；
- 汇总成功结果和失败项；
- 调用 report_builder 生成 Markdown 报告；
- 保存报告文件；
- 写入最近一次运行状态；
- 按配置清理旧报告文件；
- 可选调用 notification 发送短版报告；
- 不负责定时；
- 不写 SQLite。
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from stock_analyst.bot.config import BotConfig, ensure_bot_dirs, load_bot_config
from stock_analyst.bot.notification import NotifyResult, send_notification
from stock_analyst.bot.report_builder import (
    BroadcastStockReport,
    build_broadcast_report,
    build_short_broadcast_report,
)
from stock_analyst.bot.state_store import prune_report_files, save_latest_run_state
from stock_analyst.core.external_market_analyzer import analyze_external_market_by_code
from stock_analyst.decision.rules import assess_decision_from_context
from stock_analyst.market.index_state import MarketIndexStateError, analyze_market_index_state
from stock_analyst.storage.models import ExternalMarketSummary, MarketIndexState

logger = logging.getLogger(__name__)


@dataclass
class BotRunResult:
    """单次自动播报运行结果。"""

    success: bool
    run_at: datetime
    stock_list: list[str]
    summaries: list[ExternalMarketSummary]
    stock_reports: list[BroadcastStockReport]
    errors: list[dict[str, Any]]
    report_path: Path
    short_report_path: Path
    report_text: str
    short_report_text: str
    market_state: MarketIndexState | None = None
    market_state_error: str | None = None
    notify_result: NotifyResult | None = None

    @property
    def success_count(self) -> int:
        return len(self.summaries)

    @property
    def error_count(self) -> int:
        return len(self.errors)

    def to_summary_dict(self) -> dict[str, Any]:
        """返回适合 CLI 打印或后续 state_store 记录的摘要。"""
        return {
            "success": self.success,
            "run_at": self.run_at.isoformat(timespec="seconds"),
            "stock_list": self.stock_list,
            "success_count": self.success_count,
            "error_count": self.error_count,
            "market_state": _market_state_summary(self.market_state, self.market_state_error),
            "report_path": str(self.report_path),
            "short_report_path": str(self.short_report_path),
            "notification": (
                self.notify_result.to_dict()
                if self.notify_result is not None
                else None
            ),
            "errors": self.errors,
        }


def run_broadcast_once(
    config: BotConfig | None = None,
    *,
    force: bool = False,
    send_notify: bool = False,
) -> BotRunResult:
    """
    手动运行一次自动播报任务。

    Args:
        config: BotConfig。若不传，则从 .env 读取。
        force: 是否忽略 BOT_ENABLED=false。测试时可设为 True。
        send_notify: 是否发送通知。False 时只生成并保存报告。

    Returns:
        BotRunResult
    """
    config = config or load_bot_config()
    ensure_bot_dirs(config)

    run_at = datetime.now()

    if not config.enabled and not force:
        raise RuntimeError("BOT_ENABLED=false，已跳过运行。测试时可传 force=True。")

    if not config.stock_list:
        raise RuntimeError("BOT_STOCK_LIST 为空，无法运行自动播报。")

    logger.info(
        "Starting bot broadcast: stocks=%s max_workers=%s send_notify=%s",
        config.stock_list,
        config.max_workers,
        send_notify,
    )

    stock_reports: list[BroadcastStockReport] = []
    errors: list[dict[str, Any]] = []
    market_state, market_state_error = _load_market_state()

    with ThreadPoolExecutor(max_workers=config.max_workers) as executor:
        future_map = {
            executor.submit(_analyze_one_stock, code): code
            for code in config.stock_list
        }

        for future in as_completed(future_map):
            code = future_map[future]

            try:
                stock_report = future.result()
                stock_reports.append(stock_report)
                logger.info("Bot analysis success: code=%s", code)

            except Exception as exc:
                logger.exception("Bot analysis failed: code=%s", code)
                errors.append(
                    {
                        "code": code,
                        "error": str(exc),
                    }
                )

    stock_reports = _sort_stock_reports_by_watchlist(stock_reports, config.stock_list)
    summaries = [item.summary for item in stock_reports]

    if not summaries and not config.send_on_empty:
        logger.warning("No successful summaries and BOT_SEND_ON_EMPTY=false")

    report_text = build_broadcast_report(
        summaries=summaries,
        errors=errors,
        run_at=run_at,
        stock_reports=stock_reports,
        market_state=market_state,
        market_state_error=market_state_error,
    )

    short_report_text = build_short_broadcast_report(
        summaries=summaries,
        errors=errors,
        run_at=run_at,
        stock_reports=stock_reports,
        market_state=market_state,
        market_state_error=market_state_error,
    )

    report_path, short_report_path = _save_reports(
        report_dir=config.report_dir,
        run_at=run_at,
        report_text=report_text,
        short_report_text=short_report_text,
    )

    notify_result: NotifyResult | None = None

    if send_notify:
        notify_result = _send_broadcast_notification(
            config=config,
            short_report_text=short_report_text,
            summaries=summaries,
            errors=errors,
        )

    success = _infer_run_success(
        summaries=summaries,
        errors=errors,
        send_notify=send_notify,
        notify_result=notify_result,
        send_on_empty=config.send_on_empty,
    )

    result = BotRunResult(
        success=success,
        run_at=run_at,
        stock_list=config.stock_list,
        summaries=summaries,
        stock_reports=stock_reports,
        errors=errors,
        report_path=report_path,
        short_report_path=short_report_path,
        report_text=report_text,
        short_report_text=short_report_text,
        market_state=market_state,
        market_state_error=market_state_error,
        notify_result=notify_result,
    )

    _persist_run_state(config=config, result=result)

    logger.info(
        "Bot broadcast finished: success=%s success_count=%s error_count=%s report=%s notify=%s",
        result.success,
        result.success_count,
        result.error_count,
        result.report_path,
        result.notify_result.to_dict() if result.notify_result else None,
    )

    return result


def _persist_run_state(config: BotConfig, result: BotRunResult) -> None:
    """保存最近一次运行摘要，并按保留策略清理旧报告。"""
    try:
        pruned_files = prune_report_files(
            report_dir=config.report_dir,
            keep_latest=config.report_retention_count,
        )

        state = result.to_summary_dict()
        state["state_file"] = str(config.state_file)
        state["report_retention_count"] = config.report_retention_count
        state["pruned_report_files"] = [str(path) for path in pruned_files]

        save_latest_run_state(config.state_file, state)

    except Exception:
        logger.exception("Failed to persist bot run state")


def _analyze_one_stock(code: str) -> BroadcastStockReport:
    """
    分析单只股票。

    当前只返回 ExternalMarketSummary。
    compact_context 暂不写入报告，后续如需调试可扩展保存 JSON。
    """
    summary, context = analyze_external_market_by_code(code)
    decision_assessment = None
    try:
        decision_assessment = assess_decision_from_context(context)
    except Exception:
        logger.exception("Failed to build bot decision assessment: code=%s", code)

    return BroadcastStockReport(
        summary=summary,
        compact_context=context,
        decision_assessment=decision_assessment,
    )


def _load_market_state() -> tuple[MarketIndexState | None, str | None]:
    try:
        return analyze_market_index_state(), None
    except MarketIndexStateError as exc:
        logger.warning("Bot market state unavailable: %s", exc)
        return None, str(exc)
    except Exception as exc:
        logger.exception("Unexpected bot market state error")
        return None, str(exc)


def _send_broadcast_notification(
    config: BotConfig,
    short_report_text: str,
    summaries: list[ExternalMarketSummary],
    errors: list[dict[str, Any]],
) -> NotifyResult:
    """发送短版自动播报通知。"""
    title = _build_notification_title(
        summaries=summaries,
        errors=errors,
    )

    try:
        return send_notification(
            title=title,
            content=short_report_text,
            config=config,
        )

    except Exception as exc:
        logger.exception("Failed to send bot notification")
        return NotifyResult(
            success=False,
            channel=config.notify_channel,
            skipped=False,
            error=str(exc),
        )


def _build_notification_title(
    summaries: list[ExternalMarketSummary],
    errors: list[dict[str, Any]],
) -> str:
    """构建通知标题。"""
    total = len(summaries) + len(errors)
    return f"📈 Stock Analyst 自动播报｜成功 {len(summaries)}/{total}"


def _infer_run_success(
    summaries: list[ExternalMarketSummary],
    errors: list[dict[str, Any]],
    send_notify: bool,
    notify_result: NotifyResult | None,
    send_on_empty: bool,
) -> bool:
    """
    判断本次任务是否成功。

    规则：
    - 至少一只股票分析成功，且不要求通知时，任务成功；
    - 要求通知时，必须通知成功；
    - 若无成功结果，只有 send_on_empty=true 且通知成功/无需通知时才算成功。
    """
    has_summary = bool(summaries)

    if not has_summary and not send_on_empty:
        return False

    if send_notify:
        return bool(notify_result and notify_result.success)

    return has_summary or (not errors and send_on_empty)


def _save_reports(
    report_dir: Path,
    run_at: datetime,
    report_text: str,
    short_report_text: str,
) -> tuple[Path, Path]:
    """保存完整报告和短版报告。"""
    report_dir.mkdir(parents=True, exist_ok=True)

    timestamp = run_at.strftime("%Y%m%d_%H%M%S")

    report_path = report_dir / f"bot_report_{timestamp}.md"
    short_report_path = report_dir / f"bot_report_{timestamp}_short.md"

    report_path.write_text(report_text, encoding="utf-8")
    short_report_path.write_text(short_report_text, encoding="utf-8")

    return report_path, short_report_path


def _sort_stock_reports_by_watchlist(
    stock_reports: list[BroadcastStockReport],
    stock_list: list[str],
) -> list[BroadcastStockReport]:
    """按照 BOT_STOCK_LIST 原始顺序排序。"""
    order = {code.upper(): index for index, code in enumerate(stock_list)}

    return sorted(
        stock_reports,
        key=lambda item: order.get(item.summary.ticker.upper(), 10_000),
    )


def _market_state_summary(
    market_state: MarketIndexState | None,
    market_state_error: str | None,
) -> dict[str, Any] | None:
    if market_state is None:
        return {"error": market_state_error} if market_state_error else None
    return {
        "index_code": market_state.index_code,
        "index_name": market_state.index_name,
        "low_point_status": market_state.low_point_status,
        "low_point_label": market_state.low_point_label,
        "year_position_pct": market_state.year_position_pct,
        "trend_label": market_state.trend_label,
    }
