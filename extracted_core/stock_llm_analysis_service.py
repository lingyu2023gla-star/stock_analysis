# extracted_core/stock_llm_analysis_service.py
# -*- coding: utf-8 -*-

"""
Stock LLM analysis service.

Purpose:
    Provide the fourth reusable interface:

        resolve_stock_identity()
            ↓
        get_stock_market_data()
            ↓
        build_analysis_context()
            ↓
        analyze_with_llm()

This module receives an LLM-ready context and calls the project's unified
LLM analyzer. It returns a structured analysis result.

It does NOT:
    - generate markdown report files,
    - send Feishu / WeChat notifications,
    - run backtest,
    - start WebUI.

Note:
    The original project class is still named GeminiAnalyzer, but it routes
    LLM calls through LiteLLM and can use DeepSeek when .env is configured
    with LITELLM_MODEL=deepseek/deepseek-v4-flash.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

load_dotenv(dotenv_path=ROOT / ".env")


try:
    from extracted_core.stock_analysis_context_service import (
        build_context_from_code,
        build_analysis_context,
    )
except ImportError:
    from stock_analysis_context_service import (
        build_context_from_code,
        build_analysis_context,
    )


def _json_safe(value: Any) -> Any:
    """Convert common Python objects into JSON-safe values."""
    if value is None:
        return None

    if isinstance(value, (str, bool, int, float)):
        return value

    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}

    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]

    if hasattr(value, "to_dict") and callable(value.to_dict):
        return _json_safe(value.to_dict())

    if hasattr(value, "model_dump") and callable(value.model_dump):
        return _json_safe(value.model_dump())

    if hasattr(value, "__dict__"):
        return _json_safe(
            {
                k: v
                for k, v in vars(value).items()
                if not k.startswith("_")
            }
        )

    return str(value)


def _make_progress_callback(enabled: bool = False) -> Optional[Callable[[int, str], None]]:
    """Create a simple CLI progress callback."""
    if not enabled:
        return None

    def callback(percent: int, message: str) -> None:
        print(f"[progress] {percent:3d}% {message}", file=sys.stderr)

    return callback


def _make_stream_progress_callback(enabled: bool = False) -> Optional[Callable[[int], None]]:
    """Create a simple stream progress callback."""
    if not enabled:
        return None

    def callback(delta_tokens: int) -> None:
        print(f"[stream] +{delta_tokens}", file=sys.stderr)

    return callback


def _normalize_context_input(context_or_result: Dict[str, Any]) -> Dict[str, Any]:
    """
    Accept either:
        1. raw context dict;
        2. output from build_analysis_context(), i.e. {"success": true, "context": {...}}.
    """
    if not isinstance(context_or_result, dict):
        raise TypeError("context_or_result must be a dict")

    if "context" in context_or_result and isinstance(context_or_result["context"], dict):
        return context_or_result["context"]

    return context_or_result


def analyze_with_llm(
    context_or_result: Dict[str, Any],
    *,
    news_context: Optional[str] = None,
    query_id: Optional[str] = None,
    show_progress: bool = False,
) -> Dict[str, Any]:
    """
    Analyze a stock context with the configured LLM.

    Args:
        context_or_result:
            Either the raw context returned by build_analysis_context()["context"],
            or the whole result returned by build_analysis_context().

        news_context:
            Optional external news text. If None, analyzer will use only the provided context.

        query_id:
            Optional query id. If omitted, generated automatically.

        show_progress:
            Print progress callbacks to stderr.

    Returns:
        JSON-safe dict with analysis result.
    """
    from src.analyzer import GeminiAnalyzer, check_content_integrity

    context = _normalize_context_input(context_or_result)
    query_id = query_id or str(uuid.uuid4())

    # Make query_id visible to downstream usage/history logic if supported.
    context = dict(context)
    context["query_id"] = query_id

    analyzer = GeminiAnalyzer()

    started = time.time()

    result = analyzer.analyze(
        context,
        news_context=news_context,
        progress_callback=_make_progress_callback(show_progress),
        stream_progress_callback=_make_stream_progress_callback(show_progress),
    )

    elapsed = time.time() - started

    result_dict = _json_safe(result)

    # Some analyzer versions do not automatically expose query_id in to_dict().
    result_dict["query_id"] = result_dict.get("query_id") or query_id

    integrity_passed = None
    missing_fields = []
    try:
        integrity_passed, missing_fields = check_content_integrity(result)
    except Exception:
        integrity_passed = None
        missing_fields = []

    return {
        "success": bool(result_dict.get("success", False)),
        "stage": "analyze_with_llm",
        "code": context.get("code"),
        "name": context.get("stock_name") or context.get("name"),
        "query_id": query_id,
        "elapsed_seconds": round(elapsed, 2),
        "model_used": result_dict.get("model_used"),
        "integrity": {
            "checked": integrity_passed is not None,
            "passed": integrity_passed,
            "missing_fields": missing_fields,
        },
        "result": result_dict,
    }


def analyze_code_with_llm(
    code: str,
    *,
    days: int = 120,
    daily_tail: int = 60,
    recent_tail: int = 10,
    include_realtime: bool = True,
    include_chip: bool = False,
    include_fundamental: bool = False,
    news_context: Optional[str] = None,
    show_progress: bool = False,
) -> Dict[str, Any]:
    """
    Convenience wrapper:
        code -> context -> LLM analysis.
    """
    context_result = build_context_from_code(
        code,
        days=days,
        daily_tail=daily_tail,
        recent_tail=recent_tail,
        include_realtime=include_realtime,
        include_chip=include_chip,
        include_fundamental=include_fundamental,
    )

    if not context_result.get("success"):
        return {
            "success": False,
            "stage": "build_analysis_context",
            "code": code,
            "error": "failed to build analysis context",
            "context_result": context_result,
        }

    llm_result = analyze_with_llm(
        context_result,
        news_context=news_context,
        show_progress=show_progress,
    )

    # Keep the context for debugging and downstream reuse.
    return {
        "success": bool(llm_result.get("success")),
        "stage": "analyze_code_with_llm",
        "code": code,
        "context_result": context_result,
        "llm_result": llm_result,
    }


def analyze_context_file(
    path: str | Path,
    *,
    news_context: Optional[str] = None,
    show_progress: bool = False,
) -> Dict[str, Any]:
    """
    Analyze an already-built context JSON file.
    The file can contain either:
        - build_analysis_context() result;
        - raw context dict.
    """
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))

    return analyze_with_llm(
        data,
        news_context=news_context,
        show_progress=show_progress,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Analyze one stock context with configured LLM."
    )

    parser.add_argument("code", nargs="?", help="Stock code, e.g., 600519")
    parser.add_argument("--context-file", help="Analyze existing context JSON file")
    parser.add_argument("--days", type=int, default=120)
    parser.add_argument("--tail", type=int, default=60)
    parser.add_argument("--recent-tail", type=int, default=10)
    parser.add_argument("--no-realtime", action="store_true")
    parser.add_argument("--chip", action="store_true", help="Include chip distribution in context")
    parser.add_argument("--fundamental", action="store_true", help="Include fundamental context in context")
    parser.add_argument("--news-context", default=None, help="Optional external news context text")
    parser.add_argument("--progress", action="store_true", help="Print progress to stderr")

    args = parser.parse_args()

    if args.context_file:
        output = analyze_context_file(
            args.context_file,
            news_context=args.news_context,
            show_progress=args.progress,
        )
    else:
        if not args.code:
            parser.error("code is required when --context-file is not provided")

        output = analyze_code_with_llm(
            args.code,
            days=args.days,
            daily_tail=args.tail,
            recent_tail=args.recent_tail,
            include_realtime=not args.no_realtime,
            include_chip=args.chip,
            include_fundamental=args.fundamental,
            news_context=args.news_context,
            show_progress=args.progress,
        )

    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0 if output.get("success") else 2


if __name__ == "__main__":
    raise SystemExit(main())