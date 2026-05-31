"""
scripts/test_extracted_identity.py
验证 extracted_core 股票身份解析功能。

默认只测试代码，不反复测试中文名，避免触发 Tushare stock_basic 限频。

用法：
    PYTHONPATH=$(pwd) python scripts/test_extracted_identity.py
    PYTHONPATH=$(pwd) python scripts/test_extracted_identity.py 600519 AAPL
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv
from extracted_core.stock_identity_service import resolve_stock_identity


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "codes",
        nargs="*",
        default=["600980", "AAPL"],
        help="测试股票代码，建议用代码而不是中文名，例如 600980 / 600519 / 000001 / AAPL",
    )
    return parser.parse_args()


def main() -> None:
    load_dotenv(dotenv_path=Path(".env"))

    args = parse_args()

    for query in args.codes:
        query = query.strip()
        print(f"\n===== resolve_stock_identity({query}) =====")
        result = resolve_stock_identity(query)
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()