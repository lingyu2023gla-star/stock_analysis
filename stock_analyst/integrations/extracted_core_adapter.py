"""
stock_analyst/integrations/extracted_core_adapter.py

对 extracted_core / data_provider 的旁路适配层。

设计目标：
1. 允许 stock-analyst 并行调用从 daily_stock_analysis 迁移来的能力；
2. 不修改 StockAnalysis；
3. 不写数据库；
4. 不替换当前截图分析链路；
5. 为后续 UI 实验区或多轮对话增强提供稳定、JSON-safe 的外部上下文。
"""

from __future__ import annotations

import copy
import logging
import os
import time
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any

from stock_analyst.config import load_settings
from stock_analyst.storage.models import ExternalCompactContext, ExternalCompactContextResult

logger = logging.getLogger(__name__)

DEFAULT_COMPACT_CONTEXT_CACHE_TTL_SECONDS = 120
_COMPACT_CONTEXT_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def resolve_external_stock_identity(query: str) -> dict[str, Any]:
    """
    使用 extracted_core 解析股票代码或名称。

    当前建议优先传入股票代码，如：
        600980
        600519
        000001
        AAPL

    中文名反查可能触发 Tushare stock_basic 限频，
    暂不作为主测试路径。
    """
    _load_project_env()

    query = query.strip()
    if not query:
        return _failure(
            source="extracted_core.stock_identity_service",
            stage="resolve_external_stock_identity",
            query=query,
            error="empty query",
        )

    try:
        from extracted_core.stock_identity_service import resolve_stock_identity

        result = resolve_stock_identity(query)

        return {
            "success": _infer_success(result),
            "source": "extracted_core.stock_identity_service",
            "stage": "resolve_external_stock_identity",
            "query": query,
            "data": _json_safe(result),
        }

    except Exception as exc:
        logger.exception("Failed to resolve external stock identity: query=%s", query)
        return _failure(
            source="extracted_core.stock_identity_service",
            stage="resolve_external_stock_identity",
            query=query,
            error=str(exc),
        )


def get_external_market_data(code: str) -> dict[str, Any]:
    """
    使用 extracted_core 获取股票行情数据。

    返回原始 market data 的 JSON-safe 包装结果。
    不对字段做业务解释，不写入 StockAnalysis。
    """
    _load_project_env()

    code = code.strip()
    if not code:
        return _failure(
            source="extracted_core.stock_market_data_service",
            stage="get_external_market_data",
            ticker=code,
            error="empty code",
        )

    try:
        from extracted_core.stock_market_data_service import get_stock_market_data

        result = get_stock_market_data(code)
        result_safe = _json_safe(result)

        return {
            "success": bool(result_safe.get("success")) if isinstance(result_safe, dict) else _infer_success(result),
            "source": "extracted_core.stock_market_data_service",
            "stage": "get_external_market_data",
            "ticker": code,
            "data": result_safe,
            "summary": _summarize_market_data(result_safe),
        }

    except Exception as exc:
        logger.exception("Failed to get external market data: ticker=%s", code)
        return _failure(
            source="extracted_core.stock_market_data_service",
            stage="get_external_market_data",
            ticker=code,
            error=str(exc),
        )


def build_external_stock_context(code: str) -> dict[str, Any]:
    """
    使用 extracted_core 构建股票分析上下文。

    这是后续最适合接入多轮对话的旁路结果。
    它包含价格、均线、量能、支撑压力、trend_score、recent_bars 等。
    """
    _load_project_env()

    code = code.strip()
    if not code:
        return _failure(
            source="extracted_core.stock_analysis_context_service",
            stage="build_external_stock_context",
            ticker=code,
            error="empty code",
        )

    try:
        from extracted_core.stock_analysis_context_service import build_context_from_code

        result = build_context_from_code(
            code,
            include_fundamental=True,
        )
        result_safe = _json_safe(result)

        return {
            "success": bool(result_safe.get("success")) if isinstance(result_safe, dict) else _infer_success(result),
            "source": "extracted_core.stock_analysis_context_service",
            "stage": "build_external_stock_context",
            "ticker": code,
            "data": result_safe,
            "summary": _summarize_external_context(result_safe),
        }

    except Exception as exc:
        logger.exception("Failed to build external stock context: ticker=%s", code)
        return _failure(
            source="extracted_core.stock_analysis_context_service",
            stage="build_external_stock_context",
            ticker=code,
            error=str(exc),
        )

def build_compact_external_context(
    code: str,
    *,
    force_refresh: bool = False,
    cache_ttl_seconds: int | None = None,
) -> dict[str, Any]:
    """
    构建适合后续注入多轮对话或 UI 展示的精简行情上下文。

    该函数会执行两步：
    1. 使用 build_context_from_code() 获取日线技术上下文；
    2. 使用 DataFetcherManager.get_realtime_quote() 获取实时行情，并在 adapter 层合并。

    合并原则：
    - 若实时行情可用，today.price / today.close 使用实时价；
    - latest_daily_close 单独保留在 daily_reference 中；
    - data_quality.price_source 标记为 realtime 或 daily；
    - 不修改 extracted_core 原始代码。
    """
    normalized_code = code.strip().upper()
    ttl = _resolve_int_setting(
        "EXTERNAL_CONTEXT_CACHE_TTL_SECONDS",
        cache_ttl_seconds,
        DEFAULT_COMPACT_CONTEXT_CACHE_TTL_SECONDS,
    )

    if not force_refresh and ttl > 0:
        cached = _COMPACT_CONTEXT_CACHE.get(normalized_code)
        if cached is not None and time.time() - cached[0] <= ttl:
            result = copy.deepcopy(cached[1])
            context = result.get("context")
            if isinstance(context, dict):
                quality = context.setdefault("data_quality", {})
                quality["cache_hit"] = True
                quality["cache_ttl_seconds"] = ttl
            return result

    wrapped = build_external_stock_context(code)

    if not wrapped.get("success"):
        return ExternalCompactContextResult(
            success=False,
            ticker=code,
            source=wrapped.get("source"),
            error=wrapped.get("error") or wrapped.get("summary", {}).get("errors"),
            context=ExternalCompactContext(),
        ).model_dump(mode="json")

    data = wrapped.get("data") or {}
    context = data.get("context") or {}
    today = context.get("today") or {}
    technical = context.get("technical_features") or {}
    sr = technical.get("support_resistance") or {}
    quality = context.get("data_quality") or {}
    optional_context = context.get("optional_context") or {}
    entry_patterns = _detect_stable_entry_patterns(context.get("recent_bars") or [])

    compact = {
        "code": context.get("code") or data.get("code") or code,
        "stock_name": context.get("stock_name") or data.get("name"),
        "display_code": context.get("display_code"),
        "market": context.get("market"),
        "exchange": context.get("exchange"),
        "date": context.get("date"),
        "today": {
            "price": today.get("price"),
            "close": today.get("close"),
            "open": today.get("open"),
            "high": today.get("high"),
            "low": today.get("low"),
            "pre_close": today.get("prev_close"),
            "pct_chg": today.get("pct_chg"),
            "change_amount": today.get("change_amount"),
            "volume": today.get("volume"),
            "amount": today.get("amount"),
            "volume_ratio": today.get("volume_ratio"),
            "turnover_rate": today.get("turnover_rate"),
            "ma5": today.get("ma5"),
            "ma10": today.get("ma10"),
            "ma20": today.get("ma20"),
            "ma60": today.get("ma60"),
            "bias_ma5": today.get("bias_ma5"),
            "bias_ma10": today.get("bias_ma10"),
            "bias_ma20": today.get("bias_ma20"),
            "bias_ma60": today.get("bias_ma60"),
        },
        "status": {
            "ma_status": context.get("ma_status"),
            "volume_status": context.get("volume_status"),
            "bias_status": context.get("bias_status"),
            "trend_score": context.get("trend_score"),
        },
        "support_resistance": {
            "support_level": sr.get("support_level"),
            "resistance_level": sr.get("resistance_level"),
            "recent_high": sr.get("recent_high"),
            "recent_low": sr.get("recent_low"),
            "drawdown_from_recent_high_pct": sr.get("drawdown_from_recent_high_pct"),
            "rebound_from_recent_low_pct": sr.get("rebound_from_recent_low_pct"),
        },
        "flags": {
            "bullish_flags": context.get("bullish_flags") or [],
            "risk_flags": context.get("risk_flags") or [],
        },
        "entry_patterns": entry_patterns,
        "data_quality": {
            "success": quality.get("success"),
            "daily_source": quality.get("daily_source"),
            "realtime_source": quality.get("realtime_source"),
            "daily_rows_total": quality.get("daily_rows_total"),
            "daily_rows_returned": quality.get("daily_rows_returned"),
            "has_realtime_quote": quality.get("has_realtime_quote"),
            "has_fundamental_context": quality.get("has_fundamental_context"),
            "price_source": "daily",
            "errors": quality.get("errors") or [],
        },
        "daily_reference": {
            "latest_daily_date": context.get("date"),
            "latest_daily_close": today.get("close"),
            "latest_daily_open": today.get("open"),
            "latest_daily_high": today.get("high"),
            "latest_daily_low": today.get("low"),
            "latest_daily_pct_chg": today.get("pct_chg"),
        },
        "optional_context": {
            "fundamental_context": optional_context.get("fundamental_context"),
            "chip_distribution": optional_context.get("chip_distribution"),
        },
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }

    realtime_quote = _fetch_realtime_quote(code)
    compact = _merge_realtime_quote(compact, realtime_quote)

    result = ExternalCompactContextResult(
        success=True,
        ticker=code,
        source=wrapped.get("source"),
        context=ExternalCompactContext.model_validate(compact),
    ).model_dump(mode="json")
    context_for_result = result.get("context")
    if isinstance(context_for_result, dict):
        quality = context_for_result.setdefault("data_quality", {})
        quality["cache_hit"] = False
        quality["cache_ttl_seconds"] = ttl
    if ttl > 0:
        cached_result = copy.deepcopy(result)
        _COMPACT_CONTEXT_CACHE[normalized_code] = (time.time(), cached_result)
    return result


def check_external_core_health(code: str = "600980") -> dict[str, Any]:
    """
    快速健康检查。

    用于确认：
    1. identity 是否可用；
    2. market_data 是否可用；
    3. context 是否可用。

    不用于生产业务逻辑。
    """
    identity = resolve_external_stock_identity(code)
    market = get_external_market_data(code)
    context = build_compact_external_context(code)

    return {
        "success": bool(
            identity.get("success")
            and market.get("success")
            and context.get("success")
        ),
        "ticker": code,
        "identity": identity,
        "market_summary": market.get("summary"),
        "compact_context": context,
    }


# ── internal helpers ─────────────────────────────────────
def _fetch_realtime_quote(code: str) -> dict[str, Any] | None:
    """
    直接调用 data_provider 获取实时行情。

    说明：
    - 不依赖 build_context_from_code() 是否合并实时行情；
    - 只在 adapter 层使用；
    - 失败时返回 None，不影响日线 context 的可用性。
    """
    try:
        _load_project_env()

        from data_provider import DataFetcherManager

        manager = DataFetcherManager()
        quote = manager.get_realtime_quote(code)

        if quote is None:
            return None

        return _json_safe(quote)

    except Exception as exc:
        logger.warning("Failed to fetch realtime quote: code=%s error=%s", code, exc)
        return None


def _merge_realtime_quote(
    compact: dict[str, Any],
    realtime_quote: dict[str, Any] | None,
) -> dict[str, Any]:
    """
    将实时行情合并进 compact context。

    合并后：
    - today.price 使用实时价；
    - today.close 同步为实时价，便于 LLM 理解当前价格；
    - daily_reference 保留上一条日线数据；
    - data_quality 标注 price_source=realtime；
    - 支撑压力的回撤/反弹比例按实时价重算。
    """
    if not realtime_quote:
        compact["data_quality"]["has_realtime_quote"] = False
        compact["data_quality"]["price_source"] = "daily"
        return compact

    price = _safe_float(realtime_quote.get("price"))
    if price is None:
        compact["data_quality"]["has_realtime_quote"] = False
        compact["data_quality"]["price_source"] = "daily"
        return compact

    today = compact.setdefault("today", {})
    status = compact.setdefault("status", {})
    sr = compact.setdefault("support_resistance", {})
    flags = compact.setdefault("flags", {})
    data_quality = compact.setdefault("data_quality", {})

    source = realtime_quote.get("source")
    if isinstance(source, dict):
        source = source.get("value") or source.get("name")
    source = str(source) if source is not None else "unknown"

    today["price"] = price
    today["close"] = price
    today["realtime_price"] = price
    today["open"] = _safe_float(realtime_quote.get("open_price")) or today.get("open")
    today["high"] = _safe_float(realtime_quote.get("high")) or today.get("high")
    today["low"] = _safe_float(realtime_quote.get("low")) or today.get("low")
    today["pre_close"] = _safe_float(realtime_quote.get("pre_close")) or today.get("pre_close")
    today["pct_chg"] = _round_or_none(realtime_quote.get("change_pct"), 2)
    today["change_amount"] = _round_or_none(realtime_quote.get("change_amount"), 2)
    today["volume"] = _safe_float(realtime_quote.get("volume")) or today.get("volume")
    today["amount"] = _safe_float(realtime_quote.get("amount")) or today.get("amount")
    today["volume_ratio"] = _round_or_none(realtime_quote.get("volume_ratio"), 2)
    today["turnover_rate"] = _round_or_none(realtime_quote.get("turnover_rate"), 2)
    today["amplitude"] = _round_or_none(realtime_quote.get("amplitude"), 2)
    today["pe_ratio"] = _round_or_none(realtime_quote.get("pe_ratio"), 2)
    today["pb_ratio"] = _round_or_none(realtime_quote.get("pb_ratio"), 2)

    # 基于实时价重算乖离率。均线仍来自最新日线。
    ma5 = _safe_float(today.get("ma5"))
    ma10 = _safe_float(today.get("ma10"))
    ma20 = _safe_float(today.get("ma20"))
    ma60 = _safe_float(today.get("ma60"))

    today["bias_ma5"] = _calc_bias(price, ma5)
    today["bias_ma10"] = _calc_bias(price, ma10)
    today["bias_ma20"] = _calc_bias(price, ma20)
    today["bias_ma60"] = _calc_bias(price, ma60)

    status["volume_status"] = _infer_volume_status(
        volume_ratio=_safe_float(today.get("volume_ratio")),
        pct_chg=_safe_float(today.get("pct_chg")),
        fallback=status.get("volume_status"),
    )
    status["bias_status"] = _infer_bias_status(today.get("bias_ma5"))

    # 支撑压力仍来自日线窗口，但按实时价重算当前相对位置。
    recent_high = _safe_float(sr.get("recent_high"))
    recent_low = _safe_float(sr.get("recent_low"))

    if recent_high:
        sr["drawdown_from_recent_high_pct"] = round((price - recent_high) / recent_high * 100, 2)

    if recent_low:
        sr["rebound_from_recent_low_pct"] = round((price - recent_low) / recent_low * 100, 2)

    flags["bullish_flags"], flags["risk_flags"] = _rebuild_basic_flags(
        price=price,
        ma5=ma5,
        ma10=ma10,
        ma20=ma20,
        volume_status=status.get("volume_status"),
        pct_chg=_safe_float(today.get("pct_chg")),
    )

    data_quality["has_realtime_quote"] = True
    data_quality["realtime_source"] = source
    data_quality["price_source"] = "realtime"

    compact["date"] = date.today().isoformat()
    compact["updated_at"] = datetime.now().isoformat(timespec="seconds")

    return compact


def _detect_stable_entry_patterns(recent_bars: list[Any]) -> list[str]:
    """Detect conservative entry structures from daily close sequences."""
    bars = [dict(item) for item in recent_bars if isinstance(item, dict)]
    closes = [_safe_float(bar.get("close") or bar.get("price")) for bar in bars]
    closes = [value for value in closes if value is not None and value > 0]
    if len(closes) < 20:
        return []

    patterns: list[str] = []
    if _detect_w_bottom(closes):
        patterns.append("W 底")
    if _detect_rounded_bottom(closes):
        patterns.append("圆弧底")
    if _detect_sharp_drop_sideways(closes):
        patterns.append("狠跌后震荡")
    if _detect_v_reversal(closes):
        patterns.append("V 型反转")
    return patterns


def _detect_w_bottom(closes: list[float]) -> bool:
    window = closes[-60:]
    if len(window) < 30:
        return False
    local_lows = [
        (idx, price)
        for idx, price in enumerate(window[1:-1], start=1)
        if price <= window[idx - 1] and price <= window[idx + 1]
    ]
    for left_idx, left_price in local_lows:
        for right_idx, right_price in local_lows:
            if right_idx - left_idx < 5:
                continue
            low_diff = abs(left_price - right_price) / max(left_price, right_price)
            if low_diff > 0.06:
                continue
            neckline = max(window[left_idx:right_idx + 1])
            if neckline / min(left_price, right_price) - 1 >= 0.06 and window[-1] >= neckline * 0.97:
                return True
    return False


def _detect_rounded_bottom(closes: list[float]) -> bool:
    window = closes[-60:]
    if len(window) < 45:
        return False
    thirds = _split_three(window)
    first_avg = sum(thirds[0]) / len(thirds[0])
    middle_avg = sum(thirds[1]) / len(thirds[1])
    last_avg = sum(thirds[2]) / len(thirds[2])
    if not (middle_avg < first_avg and middle_avg < last_avg):
        return False
    return last_avg > middle_avg * 1.05 and abs(last_avg - first_avg) / first_avg <= 0.18


def _detect_sharp_drop_sideways(closes: list[float]) -> bool:
    window = closes[-45:]
    if len(window) < 30:
        return False
    early_high = max(window[:15])
    post_low = min(window[10:])
    if early_high <= 0 or post_low / early_high - 1 > -0.15:
        return False
    recent = window[-12:]
    recent_range = (max(recent) - min(recent)) / min(recent)
    return recent_range <= 0.10 and window[-1] >= post_low * 1.04


def _detect_v_reversal(closes: list[float]) -> bool:
    window = closes[-35:]
    if len(window) < 20:
        return False
    low_idx = min(range(len(window)), key=window.__getitem__)
    if low_idx < 5 or low_idx > len(window) - 5:
        return False
    pre_high = max(window[:low_idx])
    low = window[low_idx]
    latest = window[-1]
    if low <= 0 or pre_high <= 0:
        return False
    drop = low / pre_high - 1
    rebound = latest / low - 1
    return drop <= -0.12 and rebound >= 0.08


def _split_three(values: list[float]) -> tuple[list[float], list[float], list[float]]:
    size = len(values) // 3
    return values[:size], values[size: size * 2], values[size * 2:]


def _safe_float(value: Any) -> float | None:
    """安全转换为 float。"""
    if value is None:
        return None

    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _round_or_none(value: Any, digits: int = 2) -> float | None:
    """安全四舍五入。"""
    value_float = _safe_float(value)
    if value_float is None:
        return None
    return round(value_float, digits)


def _calc_bias(price: float, ma: float | None) -> float | None:
    """计算价格相对均线乖离率。"""
    if ma is None or ma == 0:
        return None
    return round((price - ma) / ma * 100, 2)


def _infer_volume_status(
    volume_ratio: float | None,
    pct_chg: float | None,
    fallback: str | None = None,
) -> str | None:
    """基于实时量比和涨跌幅推断量能状态。"""
    if volume_ratio is None:
        return fallback

    pct_chg = pct_chg or 0.0

    if volume_ratio >= 1.2 and pct_chg > 0:
        return "放量上涨"

    if volume_ratio >= 1.2 and pct_chg < 0:
        return "放量下跌"

    if volume_ratio <= 0.8:
        return "缩量"

    return "量能平稳"


def _infer_bias_status(bias_ma5: float | None) -> str | None:
    """基于 MA5 乖离率给出简要状态。"""
    if bias_ma5 is None:
        return None

    if bias_ma5 >= 5:
        return "短线乖离偏高"

    if bias_ma5 <= -5:
        return "短线乖离偏低"

    return "短线乖离安全"


def _rebuild_basic_flags(
    price: float,
    ma5: float | None,
    ma10: float | None,
    ma20: float | None,
    volume_status: str | None,
    pct_chg: float | None,
) -> tuple[list[str], list[str]]:
    """
    用实时价重建最基础的 bullish/risk flags。

    只做轻量重建，避免保留基于上一日 close 的陈旧 flags。
    """
    bullish_flags: list[str] = []
    risk_flags: list[str] = []

    if ma5 is not None and ma10 is not None and ma20 is not None:
        if ma5 > ma10 > ma20:
            bullish_flags.append("MA5>MA10>MA20，多头排列")
        elif ma5 < ma10 < ma20:
            risk_flags.append("MA5<MA10<MA20，空头排列")

    if ma20 is not None:
        if price > ma20:
            bullish_flags.append("实时价位于MA20上方")
        else:
            risk_flags.append("实时价跌破MA20")

    if volume_status == "放量上涨":
        bullish_flags.append("实时量能放大且价格上涨")
    elif volume_status == "放量下跌":
        risk_flags.append("实时放量下跌")
    elif volume_status == "缩量" and pct_chg is not None and pct_chg < 0:
        risk_flags.append("缩量下跌，短线承接偏弱")

    return bullish_flags, risk_flags

def _load_project_env() -> None:
    """
    显式加载项目根目录 .env。

    不使用无参数 load_dotenv()，避免在 python - <<'PY' 这类 stdin 测试中
    触发 python-dotenv 的 find_dotenv() 调用栈断言问题。
    """
    load_settings()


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


def clear_external_context_cache() -> None:
    """Clear in-memory compact context cache. Primarily used by tests and manual refresh paths."""
    _COMPACT_CONTEXT_CACHE.clear()


def _failure(
    source: str,
    stage: str,
    error: str,
    query: str | None = None,
    ticker: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "success": False,
        "source": source,
        "stage": stage,
        "error": error,
    }

    if query is not None:
        payload["query"] = query

    if ticker is not None:
        payload["ticker"] = ticker

    return payload


def _infer_success(value: Any) -> bool:
    """
    尽量从外部结果中判断成功状态。

    兼容：
    - dict: success 字段
    - dataclass / pydantic: resolved 字段
    - 其他对象：非空即视为可用
    """
    if isinstance(value, dict):
        if "success" in value:
            return bool(value.get("success"))
        if "resolved" in value:
            return bool(value.get("resolved"))

    if hasattr(value, "resolved"):
        return bool(getattr(value, "resolved"))

    return value is not None


def _json_safe(value: Any) -> Any:
    """
    将外部模块返回值转换为 JSON-safe 结构。

    处理：
    - pydantic model
    - dataclass
    - datetime/date
    - numpy scalar / ndarray
    - pandas DataFrame / Series
    - dict/list/tuple/set
    """
    if value is None:
        return None

    if hasattr(value, "model_dump") and callable(value.model_dump):
        return _json_safe(value.model_dump())

    if is_dataclass(value):
        return _json_safe(asdict(value))

    if isinstance(value, (datetime, date)):
        return value.isoformat()

    if isinstance(value, Enum):
        return value.value

    # numpy / pandas optional handling
    try:
        import numpy as np

        if isinstance(value, np.generic):
            return value.item()

        if isinstance(value, np.ndarray):
            return _json_safe(value.tolist())
    except Exception:
        pass

    try:
        import pandas as pd

        if isinstance(value, pd.DataFrame):
            return _json_safe(value.to_dict(orient="records"))

        if isinstance(value, pd.Series):
            return _json_safe(value.to_dict())

        if isinstance(value, pd.Timestamp):
            return value.isoformat()
    except Exception:
        pass

    if isinstance(value, dict):
        return {
            str(_json_safe(k)): _json_safe(v)
            for k, v in value.items()
        }

    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]

    return value


def _summarize_market_data(result: Any) -> dict[str, Any]:
    """提取行情数据摘要，便于测试和 UI 实验展示。"""
    if not isinstance(result, dict):
        return {"success": False, "error": "market data result is not a dict"}

    identity = result.get("identity") or {}
    snapshot = result.get("market_snapshot") or {}
    daily = result.get("daily") or {}

    return {
        "success": bool(result.get("success")),
        "code": snapshot.get("code") or identity.get("canonical_code"),
        "display_code": snapshot.get("display_code") or identity.get("display_code"),
        "name": snapshot.get("name") or identity.get("name"),
        "market": snapshot.get("market") or identity.get("market"),
        "exchange": snapshot.get("exchange") or identity.get("exchange"),
        "price": snapshot.get("price"),
        "close": snapshot.get("close"),
        "change_pct": snapshot.get("change_pct"),
        "volume": snapshot.get("volume"),
        "amount": snapshot.get("amount"),
        "ma5": snapshot.get("ma5"),
        "ma10": snapshot.get("ma10"),
        "ma20": snapshot.get("ma20"),
        "ma60": snapshot.get("ma60"),
        "daily_source": daily.get("source") or snapshot.get("daily_source"),
        "rows_total": daily.get("rows_total"),
        "rows_returned": daily.get("rows_returned"),
        "errors": result.get("errors") or [],
    }


def _summarize_external_context(result: Any) -> dict[str, Any]:
    """提取分析上下文摘要，便于测试和 UI 实验展示。"""
    if not isinstance(result, dict):
        return {"success": False, "error": "context result is not a dict"}

    context = result.get("context") or {}
    today = context.get("today") or {}
    technical = context.get("technical_features") or {}
    sr = technical.get("support_resistance") or {}
    quality = context.get("data_quality") or {}

    return {
        "success": bool(result.get("success")),
        "code": context.get("code") or result.get("code"),
        "name": context.get("stock_name") or result.get("name"),
        "display_code": context.get("display_code"),
        "date": context.get("date"),
        "price": today.get("price"),
        "close": today.get("close"),
        "pct_chg": today.get("pct_chg"),
        "ma5": today.get("ma5"),
        "ma10": today.get("ma10"),
        "ma20": today.get("ma20"),
        "ma60": today.get("ma60"),
        "ma_status": context.get("ma_status"),
        "volume_status": context.get("volume_status"),
        "trend_score": context.get("trend_score"),
        "support_level": sr.get("support_level"),
        "resistance_level": sr.get("resistance_level"),
        "recent_bars_count": len(context.get("recent_bars") or []),
        "daily_source": quality.get("daily_source"),
        "daily_rows_total": quality.get("daily_rows_total"),
        "daily_rows_returned": quality.get("daily_rows_returned"),
        "errors": quality.get("errors") or [],
    }
