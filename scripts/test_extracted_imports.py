"""
test_extracted_imports.py
验证 extracted_core 是否能在 stock-analyst 项目中被独立导入。
"""

from __future__ import annotations


def main() -> None:
    from extracted_core.stock_identity_service import resolve_stock_identity
    from extracted_core.stock_market_data_service import get_stock_market_data
    from extracted_core.stock_analysis_context_service import (
        build_analysis_context,
        build_context_from_code,
    )

    print("✅ extracted_core basic imports OK")
    print("resolve_stock_identity:", resolve_stock_identity)
    print("get_stock_market_data:", get_stock_market_data)
    print("build_analysis_context:", build_analysis_context)
    print("build_context_from_code:", build_context_from_code)

    try:
        from extracted_core.stock_llm_analysis_service import analyze_with_llm
        print("✅ stock_llm_analysis_service import OK:", analyze_with_llm)
    except Exception as exc:
        print("⚠️ stock_llm_analysis_service import failed:", repr(exc))
        print("这通常是因为缺少 src.analyzer / GeminiAnalyzer 等原项目依赖。")


if __name__ == "__main__":
    main()