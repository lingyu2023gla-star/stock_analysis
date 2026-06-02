"""
stock_analyst/bot/config.py

自动播报机器人的配置读取模块。

职责：
- 显式加载项目根目录 .env；
- 解析 BOT_* 配置；
- 提供 BotConfig 给 runner / scheduler / notification 使用；
- 不调用行情接口；
- 不调用 LLM；
- 不启动定时器。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from stock_analyst.config import get_secret_or_env, load_settings


DEFAULT_SCHEDULE_TIMES = ["09:35", "11:35", "14:55", "15:30"]
DEFAULT_TIMEZONE = "Asia/Shanghai"


@dataclass(frozen=True)
class BotConfig:
    """自动播报机器人配置。"""

    enabled: bool
    stock_list: list[str]

    timezone: str
    schedule_times: list[str]

    skip_non_trading_day: bool
    force_run: bool
    max_workers: int
    send_on_empty: bool

    report_dir: Path
    state_file: Path
    report_retention_count: int

    notify_channel: str
    feishu_webhook_url: str | None
    feishu_sign_secret: str | None
    wechat_webhook_url: str | None
    mention_all: bool

    @property
    def has_stocks(self) -> bool:
        return bool(self.stock_list)

    @property
    def notification_enabled(self) -> bool:
        return self.notify_channel != "none"


def load_bot_config() -> BotConfig:
    """
    从项目根目录 .env 读取自动播报机器人配置。

    Returns:
        BotConfig

    Raises:
        ValueError: 配置格式非法时抛出。
    """
    _load_project_env()

    project_root = _project_root()

    config = BotConfig(
        enabled=_get_bool("BOT_ENABLED", default=False),
        stock_list=_get_csv("BOT_STOCK_LIST"),
        timezone=(get_secret_or_env("BOT_TIMEZONE", DEFAULT_TIMEZONE) or DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE,
        schedule_times=_parse_schedule_times(
            get_secret_or_env("BOT_SCHEDULE_TIMES", ",".join(DEFAULT_SCHEDULE_TIMES))
        ),
        skip_non_trading_day=_get_bool("BOT_SKIP_NON_TRADING_DAY", default=True),
        force_run=_get_bool("BOT_FORCE_RUN", default=False),
        max_workers=_get_int("BOT_MAX_WORKERS", default=2, min_value=1, max_value=8),
        send_on_empty=_get_bool("BOT_SEND_ON_EMPTY", default=False),
        report_dir=_resolve_path(
            get_secret_or_env("BOT_REPORT_DIR", "reports/bot") or "reports/bot",
            project_root=project_root,
        ),
        state_file=_resolve_path(
            get_secret_or_env("BOT_STATE_FILE", "data/bot_state.json") or "data/bot_state.json",
            project_root=project_root,
        ),
        report_retention_count=_get_int(
            "BOT_REPORT_RETENTION_COUNT",
            default=120,
            min_value=0,
            max_value=10_000,
        ),
        notify_channel=_normalize_notify_channel(get_secret_or_env("BOT_NOTIFY_CHANNEL", "none")),
        feishu_webhook_url=_empty_to_none(get_secret_or_env("FEISHU_WEBHOOK_URL")),
        feishu_sign_secret=_empty_to_none(get_secret_or_env("FEISHU_SIGN_SECRET")),
        wechat_webhook_url=_empty_to_none(get_secret_or_env("WECHAT_WEBHOOK_URL")),
        mention_all=_get_bool("BOT_MENTION_ALL", default=False),
    )

    _validate_config(config)
    return config


def ensure_bot_dirs(config: BotConfig) -> None:
    """创建报告目录和状态文件父目录。"""
    config.report_dir.mkdir(parents=True, exist_ok=True)
    config.state_file.parent.mkdir(parents=True, exist_ok=True)


def _load_project_env() -> None:
    """
    显式加载项目根目录 .env。

    不使用无参数 load_dotenv()，避免在 python - <<'PY' 或脚本测试中
    触发 python-dotenv 的 find_dotenv 调用栈问题。
    """
    load_settings()


def _project_root() -> Path:
    """返回 stock-analyst 项目根目录。"""
    return load_settings().project_root


def _get_bool(name: str, default: bool) -> bool:
    value = get_secret_or_env(name)
    if value is None:
        return default

    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _get_int(
    name: str,
    default: int,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    raw = get_secret_or_env(name)
    if raw is None or not raw.strip():
        value = default
    else:
        try:
            value = int(raw)
        except ValueError as exc:
            raise ValueError(f"{name} must be an integer, got {raw!r}") from exc

    if min_value is not None and value < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {value}")

    if max_value is not None and value > max_value:
        raise ValueError(f"{name} must be <= {max_value}, got {value}")

    return value


def _get_csv(name: str) -> list[str]:
    raw = get_secret_or_env(name, "") or ""
    items = [item.strip().upper() for item in raw.split(",") if item.strip()]
    return _dedupe_keep_order(items)


def _parse_schedule_times(raw: str | None) -> list[str]:
    """解析 HH:MM,HH:MM 格式的定时时间。"""
    if raw is None or not raw.strip():
        return DEFAULT_SCHEDULE_TIMES.copy()

    times = [item.strip() for item in raw.split(",") if item.strip()]
    if not times:
        return DEFAULT_SCHEDULE_TIMES.copy()

    for value in times:
        _validate_hhmm(value)

    return _dedupe_keep_order(times)


def _validate_hhmm(value: str) -> None:
    """校验 HH:MM 时间格式。"""
    parts = value.split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid schedule time {value!r}, expected HH:MM")

    hour_text, minute_text = parts

    if not hour_text.isdigit() or not minute_text.isdigit():
        raise ValueError(f"Invalid schedule time {value!r}, expected HH:MM")

    hour = int(hour_text)
    minute = int(minute_text)

    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        raise ValueError(f"Invalid schedule time {value!r}, expected HH:MM")


def _normalize_notify_channel(value: str | None) -> str:
    channel = (value or "none").strip().lower()
    allowed = {"none", "feishu", "wechat"}

    if channel not in allowed:
        raise ValueError(f"BOT_NOTIFY_CHANNEL must be one of {sorted(allowed)}, got {channel!r}")

    return channel


def _resolve_path(value: str, project_root: Path) -> Path:
    path = Path(value).expanduser()
    if path.is_absolute():
        return path
    return project_root / path


def _empty_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def _dedupe_keep_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []

    for item in items:
        if item not in seen:
            output.append(item)
            seen.add(item)

    return output


def _validate_config(config: BotConfig) -> None:
    """配置级校验。"""
    if config.enabled and not config.stock_list:
        raise ValueError("BOT_ENABLED=true but BOT_STOCK_LIST is empty")

    if config.notify_channel == "feishu" and not config.feishu_webhook_url:
        raise ValueError("BOT_NOTIFY_CHANNEL=feishu but FEISHU_WEBHOOK_URL is empty")

    if config.notify_channel == "wechat" and not config.wechat_webhook_url:
        raise ValueError("BOT_NOTIFY_CHANNEL=wechat but WECHAT_WEBHOOK_URL is empty")
