"""
tests/test_ma60_context.py

覆盖 MA60 从 data_provider 到 extracted_core adapter 的传递链路。
"""

from __future__ import annotations

import pandas as pd

from data_provider.base import BaseFetcher
from extracted_core.stock_analysis_context_service import build_analysis_context
from stock_analyst.integrations import extracted_core_adapter


class _DummyFetcher(BaseFetcher):
    def _fetch_raw_data(self, stock_code, start_date, end_date):
        raise NotImplementedError

    def _normalize_data(self, df, stock_code):
        raise NotImplementedError


def test_data_provider_calculates_ma60():
    """日线指标计算应包含 MA60。"""
    df = pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=60, freq="D"),
            "open": range(1, 61),
            "high": range(1, 61),
            "low": range(1, 61),
            "close": range(1, 61),
            "volume": [1000] * 60,
        }
    )

    manager = _DummyFetcher()
    result = manager._calculate_indicators(df)

    assert "ma60" in result.columns
    assert result.iloc[-1]["ma60"] == 30.5


def test_build_analysis_context_includes_ma60():
    """extracted_core context 应输出 today.ma60 与 bias_ma60。"""
    records = []
    for index in range(60):
        close = float(index + 1)
        records.append(
            {
                "date": f"2026-03-{(index % 28) + 1:02d}",
                "open": close,
                "high": close,
                "low": close,
                "close": close,
                "volume": 1000,
                "pct_chg": 1.0,
                "ma5": close,
                "ma10": close,
                "ma20": close,
                "ma60": 30.5 if index == 59 else close,
                "volume_ratio": 1.0,
            }
        )

    context_result = build_analysis_context(
        {
            "success": True,
            "identity": {
                "canonical_code": "600089",
                "name": "特变电工",
            },
            "market_snapshot": {
                "code": "600089",
                "name": "特变电工",
                "price": 60.0,
                "ma5": 58.0,
                "ma10": 55.0,
                "ma20": 50.0,
                "ma60": 30.5,
            },
            "daily": {
                "source": "test",
                "rows_total": 60,
                "rows_returned": 60,
                "records": records,
                "latest": records[-1],
            },
            "errors": [],
        }
    )

    today = context_result["context"]["today"]
    assert today["ma60"] == 30.5
    assert today["bias_ma60"] == 96.72


def test_compact_external_context_passes_ma60(monkeypatch):
    """adapter 的 compact context 应透传 MA60，不再让决策层误判未接入。"""

    def fake_build_external_stock_context(_code):
        return {
            "success": True,
            "source": "test",
            "data": {
                "code": "600089",
                "name": "特变电工",
                "context": {
                    "code": "600089",
                    "stock_name": "特变电工",
                    "date": "2026-05-29",
                    "today": {
                        "price": 25.35,
                        "close": 25.35,
                        "ma5": 26.0,
                        "ma10": 27.0,
                        "ma20": 28.0,
                        "ma60": 24.0,
                        "bias_ma60": 5.62,
                    },
                    "technical_features": {
                        "support_resistance": {},
                    },
                    "optional_context": {
                        "fundamental_context": {
                            "status": "ok",
                            "boards": {
                                "status": "ok",
                                "data": {"top": [{"name": "电力设备"}]},
                            },
                        }
                    },
                    "data_quality": {
                        "success": True,
                        "has_fundamental_context": True,
                    },
                },
            },
        }

    monkeypatch.setattr(
        extracted_core_adapter,
        "build_external_stock_context",
        fake_build_external_stock_context,
    )
    monkeypatch.setattr(extracted_core_adapter, "_fetch_realtime_quote", lambda _code: None)

    result = extracted_core_adapter.build_compact_external_context("600089")

    assert result["success"] is True
    assert result["context"]["today"]["ma60"] == 24.0
    assert result["context"]["today"]["bias_ma60"] == 5.62
    assert result["context"]["data_quality"]["has_fundamental_context"] is True
    assert result["context"]["optional_context"]["fundamental_context"]["status"] == "ok"
