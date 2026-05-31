"""
scripts/test_external_market_summary.py
测试：股票代码 → 外部行情上下文 → LLM 总结。
"""

from __future__ import annotations

import argparse
import json

from stock_analyst.core.external_market_analyzer import analyze_external_market_by_code


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "code",
        nargs="?",
        default="600980",
        help="股票代码，例如 600980 / 600519 / 000001",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    summary, context = analyze_external_market_by_code(args.code)

    print("\n===== compact context =====")
    print(json.dumps(context, ensure_ascii=False, indent=2, default=str))

    print("\n===== LLM summary =====")
    print(summary.model_dump_json(indent=2, exclude={"raw_llm_response"}))


if __name__ == "__main__":
    main()