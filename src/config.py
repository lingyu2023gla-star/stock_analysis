"""
src/config.py

Compatibility shim for migrated data_provider.

This file intentionally does NOT import the original daily_stock_analysis
configuration stack. It only provides get_config() for data_provider modules
that expect `from src.config import get_config`.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from stock_analyst.config import get_secret_or_env, load_settings


def _to_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _to_int(value: str | None, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _to_float(value: str | None, default: float) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        return default


@dataclass
class CompatConfig:
    """
    Minimal config object for migrated data_provider.

    Unknown attributes return environment variables if present, otherwise None.
    This keeps legacy fetchers importable without pulling in the full original
    daily_stock_analysis configuration system.
    """
    enable_realtime_quote: bool = True
    realtime_source_priority: str = "akshare_sina,tencent,efinance,akshare_em,tushare"
    prefetch_realtime_quotes: bool = False
    enable_chip_distribution: bool = False
    tickflow_api_key: str | None = None

    # Common data-source tokens / switches
    tushare_token: str | None = None
    longbridge_app_key: str | None = None
    longbridge_app_secret: str | None = None
    longbridge_access_token: str | None = None
    longbridge_account_type: str | None = None

    # Generic runtime options
    request_timeout: int = 10
    retry_count: int = 2
    enable_tushare: bool = True
    enable_akshare: bool = True
    enable_efinance: bool = True
    enable_yfinance: bool = True
    enable_longbridge: bool = False
    enable_fundamental_pipeline: bool = False
    fundamental_stage_timeout_seconds: float = 8.0
    fundamental_fetch_timeout_seconds: float = 3.0
    fundamental_retry_max: int = 1
    fundamental_cache_ttl_seconds: int = 3600
    fundamental_cache_max_entries: int = 256

    def get(self, name: str, default: Any = None) -> Any:
        if hasattr(self, name):
            return getattr(self, name)

        env_name = name.upper()
        return get_secret_or_env(env_name, default)

    def __getitem__(self, name: str) -> Any:
        value = self.get(name)
        if value is None:
            raise KeyError(name)
        return value

    def __getattr__(self, name: str) -> Any:
        env_name = name.upper()
        return get_secret_or_env(env_name, None)


@lru_cache(maxsize=1)
def get_config() -> CompatConfig:
    """
    Return a minimal config object compatible with data_provider.

    Environment variables are loaded from the project settings module.
    """
    settings = load_settings()

    return CompatConfig(
        tushare_token=settings.tushare_token,
        longbridge_app_key=settings.longbridge_app_key,
        longbridge_app_secret=settings.longbridge_app_secret,
        longbridge_access_token=settings.longbridge_access_token,
        longbridge_account_type=settings.longbridge_account_type,
        request_timeout=settings.request_timeout,
        retry_count=settings.retry_count,
        enable_tushare=settings.enable_tushare,
        enable_akshare=settings.enable_akshare,
        enable_efinance=settings.enable_efinance,
        enable_yfinance=settings.enable_yfinance,
        enable_longbridge=settings.enable_longbridge,
        enable_realtime_quote=settings.enable_realtime_quote,
        realtime_source_priority=settings.realtime_source_priority,
        prefetch_realtime_quotes=settings.prefetch_realtime_quotes,
        enable_chip_distribution=settings.enable_chip_distribution,
        tickflow_api_key=settings.tickflow_api_key,
        enable_fundamental_pipeline=settings.enable_fundamental_pipeline,
        fundamental_stage_timeout_seconds=settings.fundamental_stage_timeout_seconds,
        fundamental_fetch_timeout_seconds=settings.fundamental_fetch_timeout_seconds,
        fundamental_retry_max=settings.fundamental_retry_max,
        fundamental_cache_ttl_seconds=settings.fundamental_cache_ttl_seconds,
        fundamental_cache_max_entries=settings.fundamental_cache_max_entries,
    )
