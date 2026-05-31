# extracted_core/stock_market_data_service.py
# -*- coding: utf-8 -*-

"""
Stock market data service.

Purpose:
    Provide the second reusable interface:

        resolve_stock_identity()
            ↓
        get_stock_market_data()

This module fetches structured market data for a single stock, including:
    - stock identity,
    - daily K-line bars,
    - latest daily bar,
    - realtime quote,
    - chip distribution,
    - fundamental context.

It does NOT:
    - call LLM,
    - build final prompt context,
    - generate analysis report,
    - send notification,
    - run backtest.

Usage:
    python extracted_core/stock_market_data_service.py 600519
    python extracted_core/stock_market_data_service.py 600519 --days 120
    python extracted_core/stock_market_data_service.py 600519 --no-chip --no-fundamental
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from dotenv import load_dotenv
from enum import Enum


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

load_dotenv(dotenv_path=ROOT / ".env")


try:
    from extracted_core.stock_identity_service import (
        StockIdentity,
        resolve_stock_identity,
    )
except ImportError:
    # Allow direct execution if path resolution behaves differently.
    from stock_identity_service import StockIdentity, resolve_stock_identity


def _json_safe(value: Any) -> Any:
    """Convert common Python/Pandas/Numpy objects into JSON-safe values."""
    if value is None:
        return None

    if isinstance(value, Enum):
        return value.value

    if isinstance(value, (str, bool, int)):
        return value

    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value

    if isinstance(value, (datetime, date)):
        return value.isoformat()

    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            return None
        return value.isoformat()

    if isinstance(value, np.generic):
        return _json_safe(value.item())

    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}

    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]

    if is_dataclass(value):
        return _json_safe(asdict(value))

    if hasattr(value, "to_dict") and callable(value.to_dict):
        return _json_safe(value.to_dict())

    if hasattr(value, "__dict__"):
        return _json_safe(
            {
                k: v
                for k, v in vars(value).items()
                if not k.startswith("_")
            }
        )

    return str(value)


def _df_to_records(df: pd.DataFrame, *, tail: Optional[int] = None) -> List[Dict[str, Any]]:
    """Convert a DataFrame into JSON-safe record list."""
    if df is None or df.empty:
        return []

    out = df.copy()

    if tail is not None and tail > 0:
        out = out.tail(tail)

    # Keep a stable and compact column order.
    preferred_cols = [
        "date",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "amount",
        "pct_chg",
        "ma5",
        "ma10",
        "ma20",
        "ma60",
        "volume_ratio",
    ]
    existing_cols = [c for c in preferred_cols if c in out.columns]
    other_cols = [c for c in out.columns if c not in existing_cols]
    out = out[existing_cols + other_cols]

    records = out.to_dict(orient="records")
    return _json_safe(records)


def _latest_bar(df: pd.DataFrame) -> Optional[Dict[str, Any]]:
    """Extract latest daily bar from DataFrame."""
    records = _df_to_records(df, tail=1)
    return records[0] if records else None


def _build_market_snapshot(
    *,
    identity: StockIdentity,
    latest: Optional[Dict[str, Any]],
    realtime: Optional[Dict[str, Any]],
    daily_source: str,
) -> Dict[str, Any]:
    """
    Build a compact snapshot by preferring realtime quote when available
    and falling back to the latest daily bar.
    """
    latest = latest or {}
    realtime = realtime or {}

    price = realtime.get("price")
    if price is None:
        price = latest.get("close")

    change_pct = realtime.get("change_pct")
    if change_pct is None:
        change_pct = latest.get("pct_chg")

    snapshot = {
        "code": identity.canonical_code,
        "display_code": identity.display_code,
        "name": identity.name,
        "market": identity.market,
        "exchange": identity.exchange,
        "price": price,
        "change_pct": change_pct,
        "open": realtime.get("open_price", latest.get("open")),
        "high": realtime.get("high", latest.get("high")),
        "low": realtime.get("low", latest.get("low")),
        "close": latest.get("close"),
        "pre_close": realtime.get("pre_close"),
        "volume": latest.get("volume"),
        "realtime_volume": realtime.get("volume"),
        "amount": realtime.get("amount", latest.get("amount")),
        "volume_ratio": realtime.get("volume_ratio", latest.get("volume_ratio")),
        "turnover_rate": realtime.get("turnover_rate"),
        "ma5": latest.get("ma5"),
        "ma10": latest.get("ma10"),
        "ma20": latest.get("ma20"),
        "ma60": latest.get("ma60"),
        "daily_source": daily_source,
        "realtime_source": realtime.get("source"),
        "date": latest.get("date"),
    }

    return _json_safe(snapshot)


def get_stock_market_data(
    code_or_identity: str | StockIdentity,
    *,
    days: int = 120,
    daily_tail: int = 30,
    allow_realtime_name: bool = False,
    include_realtime: bool = True,
    include_chip: bool = True,
    include_fundamental: bool = True,
    fundamental_budget_seconds: Optional[float] = 8.0,
) -> Dict[str, Any]:
    """
    Fetch structured market data for a stock.

    Args:
        code_or_identity:
            Raw code such as "600519", or a StockIdentity object.

        days:
            Number of calendar-window days passed to data provider.

        daily_tail:
            Number of recent daily bars returned in JSON output.
            The provider may fetch more internally for indicator calculation.

        allow_realtime_name:
            Whether identity resolution may query realtime/provider data for stock name.

        include_realtime:
            Whether to fetch realtime quote.

        include_chip:
            Whether to fetch chip distribution.

        include_fundamental:
            Whether to fetch fundamental context.

        fundamental_budget_seconds:
            Soft budget for fundamental context aggregation.

    Returns:
        JSON-safe dict.
    """
    from data_provider import DataFetcherManager

    if isinstance(code_or_identity, StockIdentity):
        identity = code_or_identity
    else:
        identity = resolve_stock_identity(
            str(code_or_identity),
            allow_realtime=allow_realtime_name,
        )

    manager = DataFetcherManager()

    errors: List[Dict[str, str]] = []
    daily_df: Optional[pd.DataFrame] = None
    daily_source = ""

    try:
        # 1. Daily K-line data with indicators.
        try:
            daily_df, daily_source = manager.get_daily_data(
                identity.canonical_code,
                days=days,
            )
        except Exception as exc:
            errors.append(
                {
                    "stage": "daily_data",
                    "error": str(exc),
                }
            )
            daily_df = pd.DataFrame()
            daily_source = ""

        latest = _latest_bar(daily_df)

        # 2. Realtime quote.
        realtime_quote = None
        if include_realtime:
            try:
                realtime_quote = manager.get_realtime_quote(
                    identity.canonical_code,
                    log_final_failure=False,
                )
            except Exception as exc:
                errors.append(
                    {
                        "stage": "realtime_quote",
                        "error": str(exc),
                    }
                )
                realtime_quote = None

        realtime_dict = _json_safe(realtime_quote) if realtime_quote is not None else None

        # 3. Chip distribution.
        chip = None
        if include_chip:
            try:
                chip = manager.get_chip_distribution(identity.canonical_code)
            except Exception as exc:
                errors.append(
                    {
                        "stage": "chip_distribution",
                        "error": str(exc),
                    }
                )
                chip = None

        chip_dict = _json_safe(chip) if chip is not None else None

        # 4. Fundamental context.
        fundamental = None
        if include_fundamental:
            try:
                fundamental = manager.get_fundamental_context(
                    identity.canonical_code,
                    budget_seconds=fundamental_budget_seconds,
                )
            except Exception as exc:
                errors.append(
                    {
                        "stage": "fundamental_context",
                        "error": str(exc),
                    }
                )
                try:
                    fundamental = manager.build_failed_fundamental_context(
                        identity.canonical_code,
                        str(exc),
                    )
                except Exception:
                    fundamental = None

        fundamental_dict = _json_safe(fundamental) if fundamental is not None else None

        snapshot = _build_market_snapshot(
            identity=identity,
            latest=latest,
            realtime=realtime_dict,
            daily_source=daily_source,
        )

        daily_records = _df_to_records(daily_df, tail=daily_tail)

        return {
            "success": bool(daily_records or realtime_dict),
            "identity": _json_safe(identity),
            "market_snapshot": snapshot,
            "daily": {
                "source": daily_source,
                "rows_total": int(len(daily_df)) if daily_df is not None else 0,
                "rows_returned": len(daily_records),
                "records": daily_records,
                "latest": latest,
            },
            "realtime_quote": realtime_dict,
            "chip_distribution": chip_dict,
            "fundamental_context": fundamental_dict,
            "errors": errors,
        }

    finally:
        if hasattr(manager, "close"):
            manager.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fetch structured market data for a single stock."
    )
    parser.add_argument("code", help="Stock code, e.g., 600519, hk00700, AAPL")
    parser.add_argument("--days", type=int, default=120, help="Days passed to provider")
    parser.add_argument("--tail", type=int, default=30, help="Recent daily bars returned")
    parser.add_argument("--realtime-name", action="store_true", help="Allow realtime lookup for name")
    parser.add_argument("--no-realtime", action="store_true", help="Disable realtime quote")
    parser.add_argument("--no-chip", action="store_true", help="Disable chip distribution")
    parser.add_argument("--no-fundamental", action="store_true", help="Disable fundamental context")
    parser.add_argument(
        "--fundamental-budget",
        type=float,
        default=8.0,
        help="Soft time budget for fundamental context",
    )

    args = parser.parse_args()

    result = get_stock_market_data(
        args.code,
        days=args.days,
        daily_tail=args.tail,
        allow_realtime_name=args.realtime_name,
        include_realtime=not args.no_realtime,
        include_chip=not args.no_chip,
        include_fundamental=not args.no_fundamental,
        fundamental_budget_seconds=args.fundamental_budget,
    )

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("success") else 2


if __name__ == "__main__":
    raise SystemExit(main())
