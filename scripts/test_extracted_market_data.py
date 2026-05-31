"""
scripts/test_extracted_market_data.py
验证 extracted_core 行情数据获取功能。

用法：
    PYTHONPATH=$(pwd) python scripts/test_extracted_market_data.py
    PYTHONPATH=$(pwd) python scripts/test_extracted_market_data.py 600519
    PYTHONPATH=$(pwd) python scripts/test_extracted_market_data.py AAPL
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv
from extracted_core.stock_market_data_service import get_stock_market_data


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "code",
        nargs="?",
        default="600980",
        help="测试股票代码，建议使用代码而不是中文名，例如 600980 / 600519 / 000001 / AAPL",
    )
    return parser.parse_args()


def main() -> None:
    load_dotenv(dotenv_path=Path(".env"))

    args = parse_args()
    code = args.code.strip()

    print(f"\n===== get_stock_market_data({code}) =====")
    result = get_stock_market_data(code)

    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))

    # 简短摘要，方便快速判断是否跑通
    print("\n===== summary =====")
    print("success:", result.get("success"))

    identity = result.get("identity") or {}
    snapshot = result.get("market_snapshot") or {}
    daily = result.get("daily") or {}

    print("display_code:", identity.get("display_code"))
    print("name:", identity.get("name") or snapshot.get("name"))
    print("price:", snapshot.get("price"))
    print("close:", snapshot.get("close"))
    print("daily_source:", daily.get("source") or snapshot.get("daily_source"))
    print("rows_total:", daily.get("rows_total"))
    print("rows_returned:", daily.get("rows_returned"))
    print("errors:", result.get("errors"))


if __name__ == "__main__":
    main()