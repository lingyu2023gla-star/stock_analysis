"""Market index state assessment based on one-year price location."""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from datetime import datetime, timedelta
from typing import Any, Callable

import pandas as pd

from stock_analyst.storage.models import MarketIndexState


INDEX_OPTIONS: dict[str, tuple[str, str, str]] = {
    "sh000001": ("上证指数", "000001.SS", "sh000001"),
    "sh000300": ("沪深300", "000300.SS", "sh000300"),
    "sz399001": ("深证成指", "399001.SZ", "sz399001"),
    "sz399006": ("创业板指", "399006.SZ", "sz399006"),
    "sh000905": ("中证500", "000905.SS", "sh000905"),
}

DEFAULT_INDEX_CODE = "sh000001"
DEFAULT_LOOKBACK_DAYS = 370
YEAR_TRADING_DAYS = 252
DEFAULT_CACHE_TTL_SECONDS = 300
DEFAULT_PROVIDER_TIMEOUT_SECONDS = 12

_STATE_CACHE: dict[tuple[str, int], tuple[float, MarketIndexState]] = {}


class MarketIndexStateError(Exception):
    """Raised when market index state cannot be assessed."""


def analyze_market_index_state(
    index_code: str = DEFAULT_INDEX_CODE,
    *,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    force_refresh: bool = False,
    cache_ttl_seconds: int | None = None,
    provider_timeout_seconds: int | None = None,
) -> MarketIndexState:
    """Assess whether a market index is near its one-year low."""
    normalized_code = _normalize_index_code(index_code)
    index_name, _yf_code, _ak_code = INDEX_OPTIONS[normalized_code]
    ttl = _resolve_int_setting("MARKET_INDEX_CACHE_TTL_SECONDS", cache_ttl_seconds, DEFAULT_CACHE_TTL_SECONDS)
    timeout = _resolve_int_setting(
        "MARKET_INDEX_PROVIDER_TIMEOUT_SECONDS",
        provider_timeout_seconds,
        DEFAULT_PROVIDER_TIMEOUT_SECONDS,
    )
    cache_key = (normalized_code, lookback_days)

    if not force_refresh and ttl > 0:
        cached = _STATE_CACHE.get(cache_key)
        if cached is not None and time.time() - cached[0] <= ttl:
            state = cached[1].model_copy(deep=True)
            state.data_quality = {
                **state.data_quality,
                "cache_hit": True,
                "cache_ttl_seconds": ttl,
            }
            return state

    df, source = _fetch_index_daily_data(normalized_code, lookback_days, provider_timeout_seconds=timeout)
    if df is None or df.empty:
        raise MarketIndexStateError(f"{index_name} 近一年行情数据为空。")

    work_df = _normalize_daily_frame(df)
    if work_df.empty:
        raise MarketIndexStateError(f"{index_name} 近一年行情数据缺少收盘价。")

    year_df = work_df.tail(YEAR_TRADING_DAYS)
    latest = year_df.iloc[-1]

    price = _to_float(latest.get("close"))
    if price is None:
        raise MarketIndexStateError(f"{index_name} 最新收盘价缺失。")

    closes = pd.to_numeric(year_df["close"], errors="coerce").dropna()
    if closes.empty:
        raise MarketIndexStateError(f"{index_name} 近一年收盘价不可用。")

    year_high = float(closes.max())
    year_low = float(closes.min())
    year_position = _range_position(price, year_low, year_high)
    low_status, low_label = _low_point_status(year_position)

    ma20 = _rolling_mean(closes, 20)
    ma60 = _rolling_mean(closes, 60)
    trend = _trend_label(price, ma20, ma60)
    pct_chg = _to_float(latest.get("pct_chg"))
    data_date = _format_date(latest.get("date"))

    drawdown = _pct(price, year_high)
    rebound = _pct(price, year_low)

    missing_data: list[str] = []
    if len(year_df) < 180:
        missing_data.append("近一年交易样本不足 180 条，低位判断置信度降低。")
    if ma60 is None:
        missing_data.append("MA60 样本不足，趋势状态只能降级判断。")

    brief = _build_brief(
        index_name=index_name,
        price=price,
        year_position=year_position,
        low_label=low_label,
        trend=trend,
    )

    state = MarketIndexState(
        index_code=normalized_code,
        index_name=index_name,
        data_date=data_date,
        price=round(price, 2),
        pct_chg=round(pct_chg, 2) if pct_chg is not None else None,
        year_high=round(year_high, 2),
        year_low=round(year_low, 2),
        year_position_pct=year_position,
        drawdown_from_year_high_pct=drawdown,
        rebound_from_year_low_pct=rebound,
        ma20=round(ma20, 2) if ma20 is not None else None,
        ma60=round(ma60, 2) if ma60 is not None else None,
        low_point_status=low_status,
        low_point_label=low_label,
        trend_label=trend,
        brief=brief,
        sample_days=len(year_df),
        missing_data=missing_data,
        data_quality={
            "source": source,
            "lookback_days": lookback_days,
            "rows": len(work_df),
            "year_sample_days": len(year_df),
            "basis": "近一年收盘价区间",
            "cache_hit": False,
            "cache_ttl_seconds": ttl,
            "provider_timeout_seconds": timeout,
        },
    )
    if ttl > 0:
        _STATE_CACHE[cache_key] = (time.time(), state.model_copy(deep=True))
    return state


def available_market_indices() -> dict[str, str]:
    """Return UI-friendly market index options."""
    return {name: code for code, (name, _yf_code, _ak_code) in INDEX_OPTIONS.items()}


def _fetch_index_daily_data(
    index_code: str,
    lookback_days: int,
    *,
    provider_timeout_seconds: int | None = None,
) -> tuple[pd.DataFrame, str]:
    """Fetch daily index data with provider fallback."""
    _index_name, yf_code, ak_code = INDEX_OPTIONS[index_code]
    errors: list[str] = []
    fallback_frame: pd.DataFrame | None = None
    fallback_source = ""
    timeout = provider_timeout_seconds or DEFAULT_PROVIDER_TIMEOUT_SECONDS

    try:
        df = _call_provider_with_timeout(
            _fetch_index_with_yfinance,
            yf_code,
            lookback_days,
            timeout_seconds=timeout,
            provider_name="YfinanceFetcher",
        )
        if df is not None and not df.empty:
            if _is_usable_year_frame(df):
                return df, "YfinanceFetcher"
            fallback_frame = df
            fallback_source = "YfinanceFetcher"
            errors.append(f"YfinanceFetcher: {yf_code} 年度样本不足，尝试 AkShare 兜底")
    except Exception as exc:
        errors.append(f"YfinanceFetcher: {exc}")

    try:
        df = _call_provider_with_timeout(
            _fetch_index_with_akshare,
            ak_code,
            lookback_days,
            timeout_seconds=timeout,
            provider_name="AkShare index daily",
        )
        if df is not None and not df.empty:
            if _is_usable_year_frame(df):
                return df, "AkShare index daily"
            fallback_frame = df
            fallback_source = "AkShare index daily"
            errors.append(f"AkShare index daily: {ak_code} 年度样本不足")
    except Exception as exc:
        errors.append(f"AkShare index daily: {exc}")

    if fallback_frame is not None:
        return fallback_frame, fallback_source

    raise MarketIndexStateError("；".join(errors) or f"{index_code} 指数行情获取失败。")


def _call_provider_with_timeout(
    func: Callable[[str, int], pd.DataFrame],
    code: str,
    lookback_days: int,
    *,
    timeout_seconds: int,
    provider_name: str,
) -> pd.DataFrame:
    if timeout_seconds <= 0:
        return func(code, lookback_days)

    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="market-index-fetch")
    future = executor.submit(func, code, lookback_days)
    try:
        return future.result(timeout=timeout_seconds)
    except FuturesTimeoutError as exc:
        future.cancel()
        raise MarketIndexStateError(f"{provider_name} 查询超时（{timeout_seconds}s）") from exc
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def _fetch_index_with_yfinance(yf_code: str, lookback_days: int) -> pd.DataFrame:
    """Fetch index history from Yahoo Finance directly."""
    import yfinance as yf

    end = datetime.now()
    start = end - timedelta(days=max(lookback_days, DEFAULT_LOOKBACK_DAYS) + 10)
    df = yf.download(
        tickers=yf_code,
        start=start.strftime("%Y-%m-%d"),
        end=(end + timedelta(days=1)).strftime("%Y-%m-%d"),
        progress=False,
        auto_adjust=True,
        multi_level_index=False,
    )
    if df is None or df.empty:
        raise MarketIndexStateError(f"Yahoo Finance 未查询到 {yf_code} 的数据")
    return df


def _fetch_index_with_akshare(ak_code: str, lookback_days: int) -> pd.DataFrame:
    """Fetch index history from AkShare as the A-share index fallback."""
    import akshare as ak

    end = datetime.now()
    start = end - timedelta(days=max(lookback_days, DEFAULT_LOOKBACK_DAYS) + 10)
    start_text = start.strftime("%Y%m%d")
    end_text = end.strftime("%Y%m%d")

    errors: list[str] = []
    candidates = [
        ("stock_zh_index_daily_em", {"symbol": ak_code}),
        ("stock_zh_index_daily", {"symbol": ak_code}),
        ("index_zh_a_hist", {"symbol": ak_code, "period": "daily", "start_date": start_text, "end_date": end_text}),
    ]

    for func_name, kwargs in candidates:
        func = getattr(ak, func_name, None)
        if func is None:
            continue
        try:
            df = func(**kwargs)
            normalized = _normalize_akshare_index_frame(df)
            if not normalized.empty:
                return normalized
        except Exception as exc:
            errors.append(f"{func_name}: {exc}")

    raise MarketIndexStateError("；".join(errors) or f"AkShare 未查询到 {ak_code} 的数据")


def _normalize_index_code(index_code: str) -> str:
    code = str(index_code or "").strip().lower()
    if not code:
        return DEFAULT_INDEX_CODE

    aliases = {
        "上证指数": "sh000001",
        "沪深300": "sh000300",
        "深证成指": "sz399001",
        "创业板指": "sz399006",
        "中证500": "sh000905",
        "000001": "sh000001",
        "000300": "sh000300",
        "399001": "sz399001",
        "399006": "sz399006",
        "000905": "sh000905",
    }
    normalized = aliases.get(code, code)
    if normalized not in INDEX_OPTIONS:
        raise MarketIndexStateError(f"暂不支持的大盘指数：{index_code}")
    return normalized


def _normalize_daily_frame(df: pd.DataFrame) -> pd.DataFrame:
    work_df = df.copy()
    if isinstance(work_df.columns, pd.MultiIndex):
        work_df.columns = work_df.columns.get_level_values(0)
    if "date" not in work_df.columns:
        work_df = work_df.reset_index().rename(columns={"Date": "date", "index": "date"})
    if "close" not in work_df.columns and "Close" in work_df.columns:
        work_df = work_df.rename(columns={"Close": "close"})
    if "pct_chg" not in work_df.columns and "close" in work_df.columns:
        work_df["pct_chg"] = pd.to_numeric(work_df["close"], errors="coerce").pct_change() * 100

    if "date" in work_df.columns:
        work_df = work_df.sort_values("date")

    if "close" not in work_df.columns:
        return pd.DataFrame()

    work_df["close"] = pd.to_numeric(work_df["close"], errors="coerce")
    return work_df.dropna(subset=["close"]).reset_index(drop=True)


def _is_usable_year_frame(df: pd.DataFrame) -> bool:
    normalized = _normalize_daily_frame(df)
    if len(normalized) < 180:
        return False
    closes = pd.to_numeric(normalized["close"], errors="coerce").dropna()
    return len(closes) >= 180 and closes.nunique() > 1


def _normalize_akshare_index_frame(df: Any) -> pd.DataFrame:
    if df is None:
        return pd.DataFrame()
    work_df = pd.DataFrame(df).copy()
    if work_df.empty:
        return work_df

    rename_map: dict[str, str] = {}
    for column in work_df.columns:
        text = str(column)
        if text in {"日期", "date", "Date"}:
            rename_map[column] = "date"
        elif text in {"开盘", "open", "Open"}:
            rename_map[column] = "open"
        elif text in {"最高", "high", "High"}:
            rename_map[column] = "high"
        elif text in {"最低", "low", "Low"}:
            rename_map[column] = "low"
        elif text in {"收盘", "close", "Close"}:
            rename_map[column] = "close"
        elif text in {"成交量", "volume", "Volume"}:
            rename_map[column] = "volume"
        elif text in {"涨跌幅", "pct_chg", "涨跌幅(%)"}:
            rename_map[column] = "pct_chg"

    work_df = work_df.rename(columns=rename_map)
    return _normalize_daily_frame(work_df)


def _range_position(price: float, low: float, high: float) -> float | None:
    if high <= low:
        return None
    value = (price - low) / (high - low)
    return round(max(0.0, min(1.0, value)), 4)


def _low_point_status(position: float | None) -> tuple[str, str]:
    if position is None:
        return "unknown", "区间不足"
    if position <= 0.10:
        return "near_year_low", "接近全年低点"
    if position <= 0.25:
        return "low_area", "低位区域"
    if position <= 0.55:
        return "mid_range", "中性位置"
    return "high_area", "高位区域"


def _trend_label(price: float, ma20: float | None, ma60: float | None) -> str:
    if ma20 is None and ma60 is None:
        return "趋势样本不足"
    if ma20 is not None and ma60 is not None:
        if price >= ma20 >= ma60:
            return "短中期偏强"
        if price < ma20 < ma60:
            return "短中期偏弱"
    if ma20 is not None:
        return "站上 MA20" if price >= ma20 else "跌破 MA20"
    return "站上 MA60" if ma60 is not None and price >= ma60 else "跌破 MA60"


def _rolling_mean(series: pd.Series, window: int) -> float | None:
    if len(series) < window:
        return None
    return float(series.tail(window).mean())


def _pct(price: float, anchor: float) -> float | None:
    if anchor <= 0:
        return None
    return round((price - anchor) / anchor * 100, 2)


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _format_date(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    try:
        parsed = pd.to_datetime(value)
        return parsed.strftime("%Y-%m-%d")
    except Exception:
        return str(value)


def _build_brief(
    *,
    index_name: str,
    price: float,
    year_position: float | None,
    low_label: str,
    trend: str,
) -> str:
    if year_position is None:
        return f"{index_name} 当前 {price:.2f}，近一年区间不足，暂不能判断低位分位。"
    return (
        f"{index_name} 当前 {price:.2f}，位于近一年收盘价区间约 {year_position:.0%} 分位，"
        f"判断为{low_label}；趋势状态：{trend}。"
    )


def _resolve_int_setting(env_name: str, explicit: int | None, default: int) -> int:
    if explicit is not None:
        return explicit
    raw = os.getenv(env_name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def clear_market_index_cache() -> None:
    """Clear in-memory market index state cache. Primarily used by tests and manual refresh paths."""
    _STATE_CACHE.clear()
