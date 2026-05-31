# extracted_core/single_stock_service.py
# -*- coding: utf-8 -*-

"""
Minimal single-stock analysis adapter.

Purpose:
    Expose the core capability:
    stock code -> market data preparation -> LLM analysis -> structured JSON.

Usage:
    python extracted_core/single_stock_service.py 600519
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

load_dotenv(dotenv_path=ROOT / ".env")


def _safe_to_dict(obj: Any) -> Dict[str, Any]:
    """Convert AnalysisResult or arbitrary object to a JSON-friendly dict."""
    if obj is None:
        return {}

    if hasattr(obj, "to_dict") and callable(obj.to_dict):
        return obj.to_dict()

    if hasattr(obj, "model_dump") and callable(obj.model_dump):
        return obj.model_dump()

    if hasattr(obj, "__dict__"):
        return {
            k: v
            for k, v in vars(obj).items()
            if not k.startswith("_")
        }

    return {"value": str(obj)}


def analyze_single_stock(
    code: str,
    *,
    force_refresh: bool = False,
    report_type: str = "full",
) -> Dict[str, Any]:
    """
    Analyze a single stock and return a stable JSON-like dict.

    Args:
        code: Stock code, e.g., "600519", "AAPL", "hk00700".
        force_refresh: Whether to ignore local cache and refresh data.
        report_type: "simple", "full", or "brief".

    Returns:
        Dict containing status, stock code, query_id, and analysis result.
    """
    from src.core.pipeline import StockAnalysisPipeline
    from src.enums import ReportType

    query_id = str(uuid.uuid4())
    pipeline = StockAnalysisPipeline()

    fetch_ok, fetch_error = pipeline.fetch_and_save_stock_data(
        code=code,
        force_refresh=force_refresh,
    )

    if not fetch_ok:
        return {
            "success": False,
            "stage": "fetch_and_save_stock_data",
            "code": code,
            "query_id": query_id,
            "error": fetch_error,
        }

    result = pipeline.analyze_stock(
        code=code,
        report_type=ReportType.from_str(report_type),
        query_id=query_id,
    )

    result_dict = _safe_to_dict(result)

    return {
        "success": bool(result_dict.get("success", result is not None)),
        "stage": "analyze_stock",
        "code": code,
        "query_id": query_id,
        "result": result_dict,
    }


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: python extracted_core/single_stock_service.py 600519")
        return 1

    code = sys.argv[1].strip()
    output = analyze_single_stock(code, force_refresh=True, report_type="full")

    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0 if output.get("success") else 2


if __name__ == "__main__":
    raise SystemExit(main())