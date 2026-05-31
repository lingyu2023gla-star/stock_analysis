"""Tests for market index one-year low assessment."""

from __future__ import annotations

import pandas as pd
import pytest

from stock_analyst.market import index_state
from stock_analyst.market.index_state import MarketIndexStateError, analyze_market_index_state


def _frame_from_closes(closes: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.date_range("2025-01-01", periods=len(closes), freq="B"),
            "open": closes,
            "high": closes,
            "low": closes,
            "close": closes,
            "volume": [1000] * len(closes),
            "pct_chg": pd.Series(closes).pct_change().fillna(0) * 100,
        }
    )


def test_market_index_state_marks_near_year_low(monkeypatch):
    """指数接近一年收盘低点时，应标记为 near_year_low。"""
    index_state.clear_market_index_cache()
    closes = [100 + i * 0.4 for i in range(251)] + [105.0]

    monkeypatch.setattr(
        index_state,
        "_fetch_index_daily_data",
        lambda _code, _days, **_kwargs: (_frame_from_closes(closes), "test"),
    )

    state = analyze_market_index_state("sh000001")

    assert state.index_name == "上证指数"
    assert state.low_point_status == "near_year_low"
    assert state.low_point_label == "接近全年低点"
    assert state.year_position_pct is not None
    assert state.year_position_pct <= 0.1
    assert "近一年收盘价区间" in state.data_quality["basis"]


def test_market_index_state_marks_high_area(monkeypatch):
    """指数处于一年高位时，应标记为 high_area。"""
    index_state.clear_market_index_cache()
    closes = [100 + i * 0.4 for i in range(252)]

    monkeypatch.setattr(
        index_state,
        "_fetch_index_daily_data",
        lambda _code, _days, **_kwargs: (_frame_from_closes(closes), "test"),
    )

    state = analyze_market_index_state("沪深300")

    assert state.index_code == "sh000300"
    assert state.low_point_status == "high_area"
    assert state.year_position_pct == 1.0


def test_market_index_state_raises_on_empty_data(monkeypatch):
    """指数数据为空时，应抛出专用错误。"""
    index_state.clear_market_index_cache()
    monkeypatch.setattr(
        index_state,
        "_fetch_index_daily_data",
        lambda _code, _days, **_kwargs: (pd.DataFrame(), "test"),
    )

    with pytest.raises(MarketIndexStateError, match="行情数据为空"):
        analyze_market_index_state("sz399006")


def test_fetch_index_daily_data_falls_back_to_akshare(monkeypatch):
    """Yahoo Finance 缺失创业板指数据时，应使用 AkShare 兜底。"""
    closes = [100 + i * 0.1 for i in range(252)]

    def fake_yfinance(_yf_code, _days):
        raise MarketIndexStateError("Yahoo Finance 未查询到 399006.SZ 的数据")

    monkeypatch.setattr(index_state, "_fetch_index_with_yfinance", fake_yfinance)
    monkeypatch.setattr(
        index_state,
        "_fetch_index_with_akshare",
        lambda ak_code, _days: _frame_from_closes(closes).assign(code=ak_code),
    )

    df, source = index_state._fetch_index_daily_data("sz399006", 370, provider_timeout_seconds=0)

    assert source == "AkShare index daily"
    assert not df.empty
    assert df.iloc[-1]["code"] == "sz399006"


def test_fetch_index_daily_data_falls_back_when_yfinance_sample_is_too_short(monkeypatch):
    """Yahoo Finance 只有少量样本时，也应进入 AkShare 兜底。"""
    yf_frame = _frame_from_closes([4037.95])
    ak_frame = _frame_from_closes([100 + i * 0.2 for i in range(252)])

    monkeypatch.setattr(
        index_state,
        "_fetch_index_with_yfinance",
        lambda _yf_code, _days: yf_frame,
    )
    monkeypatch.setattr(
        index_state,
        "_fetch_index_with_akshare",
        lambda _ak_code, _days: ak_frame,
    )

    df, source = index_state._fetch_index_daily_data("sz399006", 370, provider_timeout_seconds=0)

    assert source == "AkShare index daily"
    assert len(df) == 252


def test_normalize_akshare_index_frame_accepts_chinese_columns():
    """AkShare 中文列名应标准化为 date/close/pct_chg。"""
    df = pd.DataFrame(
        {
            "日期": ["2026-01-01", "2026-01-02"],
            "开盘": [100, 101],
            "最高": [102, 103],
            "最低": [99, 100],
            "收盘": [101, 102],
            "涨跌幅": [0.0, 0.99],
        }
    )

    normalized = index_state._normalize_akshare_index_frame(df)

    assert list(normalized["close"]) == [101, 102]
    assert list(normalized["pct_chg"]) == [0.0, 0.99]


def test_market_index_state_uses_ttl_cache(monkeypatch):
    """TTL 有效时，同一指数重复查询应复用内存缓存。"""
    index_state.clear_market_index_cache()
    calls = {"count": 0}

    def fake_fetch(_code, _days, *, provider_timeout_seconds=None):
        calls["count"] += 1
        return _frame_from_closes([100 + i * 0.1 for i in range(252)]), "test"

    monkeypatch.setattr(index_state, "_fetch_index_daily_data", fake_fetch)

    first = analyze_market_index_state("sh000001", cache_ttl_seconds=60)
    second = analyze_market_index_state("sh000001", cache_ttl_seconds=60)

    assert calls["count"] == 1
    assert first.data_quality["cache_hit"] is False
    assert second.data_quality["cache_hit"] is True


def test_provider_timeout_reports_readable_error(monkeypatch):
    """Provider 超时时应给出可读错误并进入后续兜底/最终错误汇总。"""
    index_state.clear_market_index_cache()

    def fake_timeout(*_args, **_kwargs):
        raise MarketIndexStateError("YfinanceFetcher 查询超时（1s）")

    monkeypatch.setattr(index_state, "_call_provider_with_timeout", fake_timeout)

    with pytest.raises(MarketIndexStateError, match="查询超时"):
        index_state._fetch_index_daily_data("sh000001", 370, provider_timeout_seconds=1)
