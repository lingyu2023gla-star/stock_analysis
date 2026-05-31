"""
Central project settings.

This module keeps the existing .env names stable while giving the application a
single place to resolve defaults and provider-specific priority rules.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv


DEFAULT_VISION_MODEL = "claude-sonnet-4-6"
DEFAULT_VISION_BASE_URL = "https://lanyiapi.com"
DEFAULT_CONVERSATION_MODEL = "deepseek-v4-pro"
DEFAULT_DEEPSEEK_ANTHROPIC_BASE_URL = "https://api.deepseek.com/anthropic"
DEFAULT_MARKET_SUMMARY_MODEL = "deepseek-v4-pro"


@dataclass(frozen=True)
class ProjectSettings:
    """Resolved project settings loaded from the project root .env and environment."""

    project_root: Path

    anthropic_api_key: str | None
    anthropic_base_url: str
    vision_model: str

    deepseek_api_key: str | None
    deepseek_base_url: str

    conversation_api_key: str | None
    conversation_base_url: str
    conversation_model: str

    market_summary_api_key: str | None
    market_summary_base_url: str
    market_summary_model: str

    tushare_token: str | None
    tickflow_api_key: str | None
    request_timeout: int
    retry_count: int
    enable_tushare: bool
    enable_akshare: bool
    enable_efinance: bool
    enable_yfinance: bool
    enable_longbridge: bool
    enable_realtime_quote: bool
    realtime_source_priority: str
    prefetch_realtime_quotes: bool
    enable_chip_distribution: bool

    longbridge_app_key: str | None
    longbridge_app_secret: str | None
    longbridge_access_token: str | None
    longbridge_account_type: str | None

    enable_fundamental_pipeline: bool
    fundamental_stage_timeout_seconds: float
    fundamental_fetch_timeout_seconds: float
    fundamental_retry_max: int
    fundamental_cache_ttl_seconds: int
    fundamental_cache_max_entries: int


def project_root() -> Path:
    """Return the stock-analyst project root."""
    return Path(__file__).resolve().parents[2]


@lru_cache(maxsize=1)
def load_settings() -> ProjectSettings:
    """Load project settings from .env and process environment."""
    root = project_root()
    load_dotenv(dotenv_path=root / ".env")

    deepseek_base_url = _get_str("DEEPSEEK_BASE_URL", DEFAULT_DEEPSEEK_ANTHROPIC_BASE_URL)

    conversation_api_key = (
        _get_optional_str("CONVERSATION_API_KEY")
        or _get_optional_str("DEEPSEEK_API_KEY")
        or _get_optional_str("ANTHROPIC_API_KEY")
    )
    conversation_base_url = (
        _get_optional_str("CONVERSATION_BASE_URL")
        or deepseek_base_url
        or DEFAULT_DEEPSEEK_ANTHROPIC_BASE_URL
    )

    market_summary_api_key = (
        _get_optional_str("MARKET_SUMMARY_API_KEY")
        or _get_optional_str("CONVERSATION_API_KEY")
        or _get_optional_str("DEEPSEEK_API_KEY")
        or _get_optional_str("ANTHROPIC_API_KEY")
    )
    market_summary_base_url = (
        _get_optional_str("MARKET_SUMMARY_BASE_URL")
        or _get_optional_str("CONVERSATION_BASE_URL")
        or deepseek_base_url
        or DEFAULT_DEEPSEEK_ANTHROPIC_BASE_URL
    )

    return ProjectSettings(
        project_root=root,
        anthropic_api_key=_get_optional_str("ANTHROPIC_API_KEY"),
        anthropic_base_url=_get_str("BASE_URL", DEFAULT_VISION_BASE_URL),
        vision_model=_get_str("VISION_MODEL", _get_str("ANTHROPIC_MODEL", DEFAULT_VISION_MODEL)),
        deepseek_api_key=_get_optional_str("DEEPSEEK_API_KEY"),
        deepseek_base_url=deepseek_base_url,
        conversation_api_key=conversation_api_key,
        conversation_base_url=conversation_base_url,
        conversation_model=_get_str("CONVERSATION_MODEL", DEFAULT_CONVERSATION_MODEL),
        market_summary_api_key=market_summary_api_key,
        market_summary_base_url=market_summary_base_url,
        market_summary_model=_get_str("MARKET_SUMMARY_MODEL", _get_str("CONVERSATION_MODEL", DEFAULT_MARKET_SUMMARY_MODEL)),
        tushare_token=_get_optional_str("TUSHARE_TOKEN"),
        tickflow_api_key=_get_optional_str("TICKFLOW_API_KEY"),
        request_timeout=_get_int("REQUEST_TIMEOUT", 10),
        retry_count=_get_int("RETRY_COUNT", 2),
        enable_tushare=_get_bool("ENABLE_TUSHARE", True),
        enable_akshare=_get_bool("ENABLE_AKSHARE", True),
        enable_efinance=_get_bool("ENABLE_EFINANCE", True),
        enable_yfinance=_get_bool("ENABLE_YFINANCE", True),
        enable_longbridge=_get_bool("ENABLE_LONGBRIDGE", False),
        enable_realtime_quote=_get_bool("ENABLE_REALTIME_QUOTE", True),
        realtime_source_priority=_get_str(
            "REALTIME_SOURCE_PRIORITY",
            "akshare_sina,tencent,efinance,akshare_em,tushare",
        ),
        prefetch_realtime_quotes=_get_bool("PREFETCH_REALTIME_QUOTES", False),
        enable_chip_distribution=_get_bool("ENABLE_CHIP_DISTRIBUTION", False),
        longbridge_app_key=(
            _get_optional_str("LONGBRIDGE_APP_KEY") or _get_optional_str("LONGPORT_APP_KEY")
        ),
        longbridge_app_secret=(
            _get_optional_str("LONGBRIDGE_APP_SECRET") or _get_optional_str("LONGPORT_APP_SECRET")
        ),
        longbridge_access_token=(
            _get_optional_str("LONGBRIDGE_ACCESS_TOKEN") or _get_optional_str("LONGPORT_ACCESS_TOKEN")
        ),
        longbridge_account_type=(
            _get_optional_str("LONGBRIDGE_ACCOUNT_TYPE") or _get_optional_str("LONGPORT_ACCOUNT_TYPE")
        ),
        enable_fundamental_pipeline=_get_bool("ENABLE_FUNDAMENTAL_PIPELINE", False),
        fundamental_stage_timeout_seconds=_get_float("FUNDAMENTAL_STAGE_TIMEOUT_SECONDS", 8.0),
        fundamental_fetch_timeout_seconds=_get_float("FUNDAMENTAL_FETCH_TIMEOUT_SECONDS", 3.0),
        fundamental_retry_max=_get_int("FUNDAMENTAL_RETRY_MAX", 1),
        fundamental_cache_ttl_seconds=_get_int("FUNDAMENTAL_CACHE_TTL_SECONDS", 3600),
        fundamental_cache_max_entries=_get_int("FUNDAMENTAL_CACHE_MAX_ENTRIES", 256),
    )


def reload_settings() -> ProjectSettings:
    """Clear cached settings and reload them."""
    load_settings.cache_clear()
    return load_settings()


def get_secret_or_env(name: str, default: str | None = None) -> str | None:
    """Return Streamlit Cloud secret first, then local environment variable."""
    value = _get_streamlit_secret(name)
    if value is None:
        value = os.getenv(name)
    if value is None:
        return default
    value = str(value).strip()
    return value or default


def _get_streamlit_secret(name: str) -> str | None:
    try:
        import streamlit as st

        value = st.secrets.get(name)
    except Exception:
        return None

    if value is None:
        return None
    value = str(value).strip()
    return value or None


def _get_optional_str(name: str) -> str | None:
    return get_secret_or_env(name)


def _get_str(name: str, default: str) -> str:
    value = _get_optional_str(name)
    return value if value is not None else default


def _get_bool(name: str, default: bool) -> bool:
    value = get_secret_or_env(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _get_int(name: str, default: int) -> int:
    value = get_secret_or_env(name)
    if value is None or not value.strip():
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _get_float(name: str, default: float) -> float:
    value = get_secret_or_env(name)
    if value is None or not value.strip():
        return default
    try:
        return float(value)
    except ValueError:
        return default
