"""
Single-stock structured decision assessment.

This module is a rule-based side path:
stock code -> compact external context -> DecisionAssessment.
It does not call an LLM, write SQLite, or replace screenshot analysis.
"""

from __future__ import annotations

from typing import Any

from stock_analyst.decision.rules import assess_decision_from_context
from stock_analyst.integrations.extracted_core_adapter import build_compact_external_context
from stock_analyst.storage.models import DecisionAssessment, PositionContext


class DecisionAnalysisError(Exception):
    """Structured decision assessment failed."""


def analyze_decision_by_code(
    code: str,
    position_context: PositionContext | dict[str, Any] | None = None,
) -> tuple[DecisionAssessment, dict[str, Any]]:
    """
    Build a structured decision assessment for a single stock code.

    Returns:
        (DecisionAssessment, compact_context)
    """
    code = code.strip()
    if not code:
        raise ValueError("股票代码不能为空")

    compact_result = build_compact_external_context(code)
    if not compact_result.get("success"):
        raise DecisionAnalysisError(
            f"外部行情上下文构建失败：{compact_result.get('error') or compact_result}"
        )

    compact_context = compact_result.get("context") or {}
    if not isinstance(compact_context, dict):
        raise DecisionAnalysisError("外部行情上下文格式非法")

    assessment = assess_decision_from_context(
        compact_context,
        position_context=position_context,
    )
    return assessment, compact_context
