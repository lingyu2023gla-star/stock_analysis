"""
scripts/test_extracted_context.py
验证 extracted_core 股票分析上下文构建功能。

用法：
    PYTHONPATH=$(pwd) python scripts/test_extracted_context.py
    PYTHONPATH=$(pwd) python scripts/test_extracted_context.py 600519
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv
from extracted_core.stock_analysis_context_service import build_context_from_code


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

    print(f"\n===== build_context_from_code({code}) =====")
    result = build_context_from_code(code)

    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))

    # 简短摘要，方便快速判断是否跑通
    print("\n===== summary =====")
    print("success:", result.get("success"))
    print("stage:", result.get("stage"))
    print("code:", result.get("code"))
    print("name:", result.get("name"))

    context = result.get("context") or {}
    today = context.get("today") or {}
    data_quality = context.get("data_quality") or {}
    support_resistance = (
        context.get("technical_features", {}).get("support_resistance", {})
        if isinstance(context.get("technical_features"), dict)
        else {}
    )

    print("date:", context.get("date"))
    print("price:", today.get("price"))
    print("close:", today.get("close"))
    print("pct_chg:", today.get("pct_chg"))
    print("ma_status:", context.get("ma_status"))
    print("volume_status:", context.get("volume_status"))
    print("trend_score:", context.get("trend_score"))
    print("support_level:", support_resistance.get("support_level"))
    print("resistance_level:", support_resistance.get("resistance_level"))
    print("recent_bars:", len(context.get("recent_bars") or []))
    print("daily_source:", data_quality.get("daily_source"))
    print("daily_rows_total:", data_quality.get("daily_rows_total"))
    print("daily_rows_returned:", data_quality.get("daily_rows_returned"))
    print("errors:", data_quality.get("errors"))


if __name__ == "__main__":
    main()