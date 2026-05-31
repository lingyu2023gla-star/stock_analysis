"""Tests for compact external context cache behavior."""

from __future__ import annotations

from stock_analyst.integrations import extracted_core_adapter


def _wrapped_context(price: float = 10.0) -> dict:
    return {
        "success": True,
        "source": "test_context",
        "data": {
            "context": {
                "code": "600980",
                "stock_name": "测试股票",
                "date": "2026-05-29",
                "today": {
                    "price": price,
                    "close": price,
                    "ma5": 9.8,
                    "ma10": 9.7,
                    "ma20": 9.5,
                    "ma60": 9.0,
                },
                "technical_features": {
                    "support_resistance": {
                        "support_level": 9.2,
                        "resistance_level": 10.8,
                        "recent_high": 11.0,
                        "recent_low": 8.8,
                    }
                },
                "data_quality": {
                    "success": True,
                    "daily_source": "test_daily",
                    "daily_rows_total": 252,
                    "daily_rows_returned": 252,
                    "errors": [],
                },
            }
        },
    }


def test_build_compact_external_context_uses_cache(monkeypatch):
    """TTL 有效时，第二次构建不再重复调用外部上下文。"""
    extracted_core_adapter.clear_external_context_cache()
    calls = {"count": 0}

    def fake_build(_code):
        calls["count"] += 1
        return _wrapped_context()

    monkeypatch.setattr(extracted_core_adapter, "build_external_stock_context", fake_build)
    monkeypatch.setattr(extracted_core_adapter, "_fetch_realtime_quote", lambda _code: None)

    first = extracted_core_adapter.build_compact_external_context("600980", cache_ttl_seconds=60)
    second = extracted_core_adapter.build_compact_external_context("600980", cache_ttl_seconds=60)

    assert calls["count"] == 1
    assert first["context"]["data_quality"]["cache_hit"] is False
    assert second["context"]["data_quality"]["cache_hit"] is True


def test_build_compact_external_context_force_refresh(monkeypatch):
    """force_refresh 应绕过缓存，重新构建行情上下文。"""
    extracted_core_adapter.clear_external_context_cache()
    calls = {"count": 0}

    def fake_build(_code):
        calls["count"] += 1
        return _wrapped_context(price=10.0 + calls["count"])

    monkeypatch.setattr(extracted_core_adapter, "build_external_stock_context", fake_build)
    monkeypatch.setattr(extracted_core_adapter, "_fetch_realtime_quote", lambda _code: None)

    extracted_core_adapter.build_compact_external_context("600980", cache_ttl_seconds=60)
    refreshed = extracted_core_adapter.build_compact_external_context(
        "600980",
        cache_ttl_seconds=60,
        force_refresh=True,
    )

    assert calls["count"] == 2
    assert refreshed["context"]["today"]["price"] == 12.0


def test_detects_stable_entry_patterns_from_recent_bars(monkeypatch):
    """adapter 应从 recent_bars 中识别稳健入场形态并透传给规则层。"""
    extracted_core_adapter.clear_external_context_cache()
    closes = (
        [15, 14.5, 14, 13.5, 13, 12, 10, 11, 12, 11.5, 10.2, 10.8, 11.5, 12.2]
        + [12.0, 12.1, 11.9, 12.2, 12.0, 12.3, 12.1, 12.4]
        + [12.2, 12.5, 12.3, 12.6, 12.4, 12.7, 12.5, 12.8]
    )
    wrapped = _wrapped_context()
    wrapped["data"]["context"]["recent_bars"] = [{"close": value} for value in closes]

    monkeypatch.setattr(extracted_core_adapter, "build_external_stock_context", lambda _code: wrapped)
    monkeypatch.setattr(extracted_core_adapter, "_fetch_realtime_quote", lambda _code: None)

    result = extracted_core_adapter.build_compact_external_context("600980", cache_ttl_seconds=0)

    assert "W 底" in result["context"]["entry_patterns"]
    assert "V 型反转" in result["context"]["entry_patterns"]
