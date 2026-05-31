"""
scripts/test_extracted_adapter.py
验证 stock_analyst.integrations.extracted_core_adapter。

用法：
    PYTHONPATH=$(pwd) python scripts/test_extracted_adapter.py
    PYTHONPATH=$(pwd) python scripts/test_extracted_adapter.py 600519
"""

from __future__ import annotations

import argparse
import json

from stock_analyst.integrations.extracted_core_adapter import (
    build_compact_external_context,
    build_external_stock_context,
    check_external_core_health,
    get_external_market_data,
    resolve_external_stock_identity,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "code",
        nargs="?",
        default="600980",
        help="测试股票代码，例如 600980 / 600519 / 000001 / AAPL",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="是否打印完整 external context。默认只打印摘要。",
    )
    return parser.parse_args()


def print_json(title: str, payload) -> None:
    print(f"\n===== {title} =====")
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def main() -> None:
    args = parse_args()
    code = args.code.strip()

    identity = resolve_external_stock_identity(code)
    print_json("identity", identity)

    market = get_external_market_data(code)
    print_json("market summary", market.get("summary"))

    compact = build_compact_external_context(code)
    print_json("compact context", compact)

    health = check_external_core_health(code)
    print_json("health", {
        "success": health.get("success"),
        "ticker": health.get("ticker"),
        "market_summary": health.get("market_summary"),
        "compact_context_success": health.get("compact_context", {}).get("success"),
    })

    if args.full:
        full_context = build_external_stock_context(code)
        print_json("full external context", full_context)


if __name__ == "__main__":
    main()