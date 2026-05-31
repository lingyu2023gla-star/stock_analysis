# extracted_core/stock_analysis_context_service.py
# -*- coding: utf-8 -*-

"""
Stock analysis context service.

Purpose:
    Provide the third reusable interface:

        resolve_stock_identity()
            ↓
        get_stock_market_data()
            ↓
        build_analysis_context()

This module converts structured market data into an LLM-ready analysis context.

It does NOT:
    - call LLM,
    - generate final recommendation,
    - write database,
    - send notification,
    - run backtest.

Usage:
    python extracted_core/stock_analysis_context_service.py 600519
    python extracted_core/stock_analysis_context_service.py 600519 --days 120 --tail 60
    python extracted_core/stock_analysis_context_service.py 600519 --no-chip --no-fundamental
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date
from pathlib import Path
from statistics import mean
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

load_dotenv(dotenv_path=ROOT / ".env")


try:
    from extracted_core.stock_market_data_service import get_stock_market_data
except ImportError:
    from stock_market_data_service import get_stock_market_data


def _to_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    """Safely convert a value to float."""
    if value is None:
        return default

    if isinstance(value, str):
        text = value.strip().replace("%", "").replace(",", "")
        if not text or text.lower() in {"none", "null", "nan", "n/a"}:
            return default
        value = text

    try:
        out = float(value)
    except (TypeError, ValueError):
        return default

    if math.isnan(out) or math.isinf(out):
        return default

    return out


def _round(value: Any, digits: int = 2) -> Optional[float]:
    """Round numeric values while preserving None."""
    x = _to_float(value)
    return round(x, digits) if x is not None else None


def _parse_date(value: Any) -> str:
    """Normalize date-like value to YYYY-MM-DD if possible."""
    if value is None:
        return date.today().isoformat()

    text = str(value)
    if "T" in text:
        text = text.split("T", 1)[0]

    return text[:10]


def _safe_list(records: Any) -> List[Dict[str, Any]]:
    if isinstance(records, list):
        return [x for x in records if isinstance(x, dict)]
    return []


def _last_valid(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    return records[-1] if records else {}


def _previous_valid(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    return records[-2] if len(records) >= 2 else {}


def _numeric_series(records: List[Dict[str, Any]], key: str) -> List[float]:
    values: List[float] = []
    for item in records:
        v = _to_float(item.get(key))
        if v is not None:
            values.append(v)
    return values


def _pct_change(current: Optional[float], previous: Optional[float]) -> Optional[float]:
    if current is None or previous in (None, 0):
        return None
    return (current - previous) / previous * 100.0


def _bias(price: Optional[float], ma: Optional[float]) -> Optional[float]:
    if price is None or ma in (None, 0):
        return None
    return (price - ma) / ma * 100.0


def _classify_ma_status(
    ma5: Optional[float],
    ma10: Optional[float],
    ma20: Optional[float],
) -> str:
    if ma5 is None or ma10 is None or ma20 is None:
        return "均线数据不足"

    if ma5 > ma10 > ma20:
        return "多头排列 📈"

    if ma5 < ma10 < ma20:
        return "空头排列 📉"

    if abs(ma5 - ma10) / max(abs(ma10), 1e-9) < 0.005 and abs(ma10 - ma20) / max(abs(ma20), 1e-9) < 0.005:
        return "均线粘合"

    return "均线交织"


def _classify_volume(volume_ratio: Optional[float], pct_chg: Optional[float]) -> str:
    if volume_ratio is None:
        return "量能数据不足"

    if volume_ratio >= 1.5:
        if pct_chg is not None and pct_chg < 0:
            return "放量下跌"
        if pct_chg is not None and pct_chg > 0:
            return "放量上涨"
        return "明显放量"

    if volume_ratio >= 1.1:
        if pct_chg is not None and pct_chg < 0:
            return "温和放量下跌"
        if pct_chg is not None and pct_chg > 0:
            return "温和放量上涨"
        return "温和放量"

    if volume_ratio <= 0.7:
        return "缩量"

    return "平量"


def _classify_bias(bias_ma5: Optional[float]) -> str:
    if bias_ma5 is None:
        return "乖离率数据不足"

    if bias_ma5 >= 5:
        return "短线正乖离偏高"
    if bias_ma5 <= -5:
        return "短线负乖离偏高"
    if abs(bias_ma5) <= 2:
        return "短线乖离安全"

    return "短线乖离中性"


def _trend_score(
    *,
    price: Optional[float],
    pct_chg: Optional[float],
    ma5: Optional[float],
    ma10: Optional[float],
    ma20: Optional[float],
    volume_ratio: Optional[float],
) -> int:
    """
    A lightweight rule score for context construction only.
    It is not a final trading recommendation.
    """
    score = 50

    if ma5 is not None and ma10 is not None and ma20 is not None:
        if ma5 > ma10 > ma20:
            score += 20
        elif ma5 < ma10 < ma20:
            score -= 20

    if price is not None and ma20 is not None:
        if price > ma20:
            score += 10
        elif price < ma20:
            score -= 10

    if pct_chg is not None:
        if pct_chg >= 2:
            score += 8
        elif pct_chg <= -2:
            score -= 8
        elif pct_chg > 0:
            score += 3
        elif pct_chg < 0:
            score -= 3

    if volume_ratio is not None and pct_chg is not None:
        if volume_ratio >= 1.3 and pct_chg > 0:
            score += 8
        elif volume_ratio >= 1.3 and pct_chg < 0:
            score -= 8

    return max(0, min(100, int(score)))


def _technical_flags(
    *,
    price: Optional[float],
    pct_chg: Optional[float],
    ma5: Optional[float],
    ma10: Optional[float],
    ma20: Optional[float],
    volume_ratio: Optional[float],
    recent_high: Optional[float],
    recent_low: Optional[float],
) -> Tuple[List[str], List[str]]:
    bullish_flags: List[str] = []
    risk_flags: List[str] = []

    if ma5 is not None and ma10 is not None and ma20 is not None:
        if ma5 > ma10 > ma20:
            bullish_flags.append("MA5>MA10>MA20，多头排列")
        elif ma5 < ma10 < ma20:
            risk_flags.append("MA5<MA10<MA20，空头排列")

    if price is not None and ma20 is not None:
        if price > ma20:
            bullish_flags.append("价格位于MA20上方")
        elif price < ma20:
            risk_flags.append("价格跌破MA20")

    if volume_ratio is not None and pct_chg is not None:
        if volume_ratio >= 1.3 and pct_chg > 0:
            bullish_flags.append("放量上涨")
        elif volume_ratio >= 1.3 and pct_chg < 0:
            risk_flags.append("放量下跌")

    if price is not None and recent_low is not None and price <= recent_low * 1.01:
        risk_flags.append("价格接近近期低位")

    if price is not None and recent_high is not None and price >= recent_high * 0.99:
        bullish_flags.append("价格接近近期高位")

    return bullish_flags, risk_flags


def _support_resistance(records: List[Dict[str, Any]], window: int = 20) -> Dict[str, Optional[float]]:
    recent = records[-window:] if records else []

    lows = _numeric_series(recent, "low")
    highs = _numeric_series(recent, "high")
    closes = _numeric_series(recent, "close")

    support = min(lows) if lows else None
    resistance = max(highs) if highs else None
    recent_high = max(highs) if highs else None
    recent_low = min(lows) if lows else None

    current = closes[-1] if closes else None

    drawdown_from_high = None
    if current is not None and recent_high not in (None, 0):
        drawdown_from_high = (current - recent_high) / recent_high * 100.0

    rebound_from_low = None
    if current is not None and recent_low not in (None, 0):
        rebound_from_low = (current - recent_low) / recent_low * 100.0

    return {
        "support_level": _round(support),
        "resistance_level": _round(resistance),
        "recent_high": _round(recent_high),
        "recent_low": _round(recent_low),
        "drawdown_from_recent_high_pct": _round(drawdown_from_high),
        "rebound_from_recent_low_pct": _round(rebound_from_low),
    }


def _volatility(records: List[Dict[str, Any]], window: int = 20) -> Optional[float]:
    recent = records[-window:] if records else []
    pct_values = _numeric_series(recent, "pct_chg")

    if len(pct_values) < 2:
        return None

    avg = mean(pct_values)
    variance = sum((x - avg) ** 2 for x in pct_values) / (len(pct_values) - 1)
    return round(math.sqrt(variance), 2)


def _compact_recent_bars(records: List[Dict[str, Any]], tail: int = 10) -> List[Dict[str, Any]]:
    compact: List[Dict[str, Any]] = []

    for item in records[-tail:]:
        compact.append(
            {
                "date": _parse_date(item.get("date")),
                "open": _round(item.get("open")),
                "high": _round(item.get("high")),
                "low": _round(item.get("low")),
                "close": _round(item.get("close")),
                "pct_chg": _round(item.get("pct_chg")),
                "volume": _round(item.get("volume"), 0),
                "amount": _round(item.get("amount"), 0),
                "ma5": _round(item.get("ma5")),
                "ma10": _round(item.get("ma10")),
                "ma20": _round(item.get("ma20")),
                "ma60": _round(item.get("ma60")),
                "volume_ratio": _round(item.get("volume_ratio")),
            }
        )

    return compact


def build_analysis_context(
    market_data: Dict[str, Any],
    *,
    recent_tail: int = 10,
    support_window: int = 20,
) -> Dict[str, Any]:
    """
    Convert market_data into an LLM-ready analysis context.

    Args:
        market_data:
            Output from get_stock_market_data().

        recent_tail:
            Number of recent bars retained in compact context.

        support_window:
            Window for support/resistance estimation.

    Returns:
        Structured context dict.
    """
    identity = market_data.get("identity") or {}
    snapshot = market_data.get("market_snapshot") or {}
    daily = market_data.get("daily") or {}
    realtime = market_data.get("realtime_quote") or {}
    records = _safe_list(daily.get("records"))

    latest = daily.get("latest") or _last_valid(records)
    previous = _previous_valid(records)

    code = identity.get("canonical_code") or snapshot.get("code")
    name = identity.get("name") or snapshot.get("name") or code

    price = _to_float(snapshot.get("price"), _to_float(latest.get("close")))
    close = _to_float(latest.get("close"), price)
    prev_close = _to_float(snapshot.get("pre_close"), _to_float(previous.get("close")))
    open_price = _to_float(snapshot.get("open"), _to_float(latest.get("open")))
    high = _to_float(snapshot.get("high"), _to_float(latest.get("high")))
    low = _to_float(snapshot.get("low"), _to_float(latest.get("low")))

    pct_chg = _to_float(snapshot.get("change_pct"), _to_float(latest.get("pct_chg")))
    if pct_chg is None:
        pct_chg = _pct_change(close, prev_close)

    volume = _to_float(snapshot.get("volume"), _to_float(latest.get("volume")))
    realtime_volume = _to_float(snapshot.get("realtime_volume"), _to_float(realtime.get("volume")))
    amount = _to_float(snapshot.get("amount"), _to_float(latest.get("amount")))
    volume_ratio = _to_float(snapshot.get("volume_ratio"), _to_float(latest.get("volume_ratio")))
    turnover_rate = _to_float(snapshot.get("turnover_rate"), _to_float(realtime.get("turnover_rate")))

    ma5 = _to_float(snapshot.get("ma5"), _to_float(latest.get("ma5")))
    ma10 = _to_float(snapshot.get("ma10"), _to_float(latest.get("ma10")))
    ma20 = _to_float(snapshot.get("ma20"), _to_float(latest.get("ma20")))
    ma60 = _to_float(snapshot.get("ma60"), _to_float(latest.get("ma60")))

    bias_ma5 = _bias(price, ma5)
    bias_ma10 = _bias(price, ma10)
    bias_ma20 = _bias(price, ma20)
    bias_ma60 = _bias(price, ma60)

    sr = _support_resistance(records, window=support_window)
    recent_high = sr.get("recent_high")
    recent_low = sr.get("recent_low")

    ma_status = _classify_ma_status(ma5, ma10, ma20)
    volume_status = _classify_volume(volume_ratio, pct_chg)
    bias_status = _classify_bias(bias_ma5)

    trend_score = _trend_score(
        price=price,
        pct_chg=pct_chg,
        ma5=ma5,
        ma10=ma10,
        ma20=ma20,
        volume_ratio=volume_ratio,
    )

    bullish_flags, risk_flags = _technical_flags(
        price=price,
        pct_chg=pct_chg,
        ma5=ma5,
        ma10=ma10,
        ma20=ma20,
        volume_ratio=volume_ratio,
        recent_high=recent_high,
        recent_low=recent_low,
    )

    avg_volume_20 = None
    volume_values = _numeric_series(records[-20:], "volume")
    if volume_values:
        avg_volume_20 = mean(volume_values)

    today = {
        "date": _parse_date(latest.get("date") or snapshot.get("date")),
        "open": _round(open_price),
        "high": _round(high),
        "low": _round(low),
        "close": _round(close),
        "price": _round(price),
        "prev_close": _round(prev_close),
        "pct_chg": _round(pct_chg),
        "change_amount": _round(None if price is None or prev_close is None else price - prev_close),
        "volume": _round(volume, 0),
        "realtime_volume": _round(realtime_volume, 0),
        "amount": _round(amount, 0),
        "volume_ratio": _round(volume_ratio),
        "turnover_rate": _round(turnover_rate),
        "ma5": _round(ma5),
        "ma10": _round(ma10),
        "ma20": _round(ma20),
        "ma60": _round(ma60),
        "bias_ma5": _round(bias_ma5),
        "bias_ma10": _round(bias_ma10),
        "bias_ma20": _round(bias_ma20),
        "bias_ma60": _round(bias_ma60),
    }

    data_quality = {
        "success": bool(market_data.get("success")),
        "daily_source": daily.get("source") or snapshot.get("daily_source"),
        "realtime_source": realtime.get("source") or snapshot.get("realtime_source"),
        "daily_rows_total": daily.get("rows_total"),
        "daily_rows_returned": daily.get("rows_returned"),
        "has_realtime_quote": bool(realtime),
        "has_chip_distribution": market_data.get("chip_distribution") is not None,
        "has_fundamental_context": market_data.get("fundamental_context") is not None,
        "errors": market_data.get("errors") or [],
    }

    context = {
        "code": code,
        "stock_name": name,
        "display_code": identity.get("display_code") or snapshot.get("display_code"),
        "market": identity.get("market") or snapshot.get("market"),
        "exchange": identity.get("exchange") or snapshot.get("exchange"),
        "date": today["date"],

        "today": today,

        "ma_status": ma_status,
        "volume_status": volume_status,
        "bias_status": bias_status,
        "trend_score": trend_score,

        "price_change_ratio": _round(pct_chg),
        "volume_change_ratio": _round(volume_ratio),

        "technical_features": {
            "ma_alignment": {
                "ma5": _round(ma5),
                "ma10": _round(ma10),
                "ma20": _round(ma20),
                "ma60": _round(ma60),
                "status": ma_status,
                "is_bullish": bool(ma5 is not None and ma10 is not None and ma20 is not None and ma5 > ma10 > ma20),
                "is_bearish": bool(ma5 is not None and ma10 is not None and ma20 is not None and ma5 < ma10 < ma20),
            },
            "price_position": {
                "price": _round(price),
                "above_ma5": bool(price is not None and ma5 is not None and price > ma5),
                "above_ma10": bool(price is not None and ma10 is not None and price > ma10),
                "above_ma20": bool(price is not None and ma20 is not None and price > ma20),
                "above_ma60": bool(price is not None and ma60 is not None and price > ma60),
                "bias_ma5": _round(bias_ma5),
                "bias_ma10": _round(bias_ma10),
                "bias_ma20": _round(bias_ma20),
                "bias_ma60": _round(bias_ma60),
                "bias_status": bias_status,
            },
            "volume_analysis": {
                "volume": _round(volume, 0),
                "realtime_volume": _round(realtime_volume, 0),
                "avg_volume_20": _round(avg_volume_20, 0),
                "volume_ratio": _round(volume_ratio),
                "volume_status": volume_status,
                "turnover_rate": _round(turnover_rate),
            },
            "support_resistance": sr,
            "volatility": {
                "pct_chg_std_20": _volatility(records, window=20),
            },
        },

        "bullish_flags": bullish_flags,
        "risk_flags": risk_flags,

        "recent_bars": _compact_recent_bars(records, tail=recent_tail),

        "optional_context": {
            "chip_distribution": market_data.get("chip_distribution"),
            "fundamental_context": market_data.get("fundamental_context"),
        },

        "data_quality": data_quality,
    }

    return {
        "success": bool(market_data.get("success")),
        "stage": "build_analysis_context",
        "code": code,
        "name": name,
        "context": context,
    }


def build_context_from_code(
    code: str,
    *,
    days: int = 120,
    daily_tail: int = 60,
    recent_tail: int = 10,
    include_realtime: bool = True,
    include_chip: bool = False,
    include_fundamental: bool = False,
) -> Dict[str, Any]:
    """
    Convenience wrapper:
        code -> market_data -> analysis_context.
    """
    market_data = get_stock_market_data(
        code,
        days=days,
        daily_tail=daily_tail,
        include_realtime=include_realtime,
        include_chip=include_chip,
        include_fundamental=include_fundamental,
    )

    return build_analysis_context(
        market_data,
        recent_tail=recent_tail,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build LLM-ready analysis context for one stock without calling LLM."
    )
    parser.add_argument("code", help="Stock code, e.g., 600519")
    parser.add_argument("--days", type=int, default=120)
    parser.add_argument("--tail", type=int, default=60, help="Daily bars retained before context construction")
    parser.add_argument("--recent-tail", type=int, default=10, help="Recent bars kept in final context")
    parser.add_argument("--no-realtime", action="store_true")
    parser.add_argument("--chip", action="store_true", help="Include chip distribution")
    parser.add_argument("--fundamental", action="store_true", help="Include fundamental context")

    args = parser.parse_args()

    result = build_context_from_code(
        args.code,
        days=args.days,
        daily_tail=args.tail,
        recent_tail=args.recent_tail,
        include_realtime=not args.no_realtime,
        include_chip=args.chip,
        include_fundamental=args.fundamental,
    )

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("success") else 2


if __name__ == "__main__":
    raise SystemExit(main())
