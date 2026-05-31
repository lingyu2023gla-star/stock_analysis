"""
scripts/test_extracted_llm.py
验证 extracted_core LLM 分析服务是否能实际调用。
"""

from __future__ import annotations

import json

from dotenv import load_dotenv
from extracted_core.stock_llm_analysis_service import analyze_code_with_llm


def main() -> None:
    load_dotenv()

    code = "600980"

    print(f"\n===== analyze_code_with_llm({code}) =====")
    result = analyze_code_with_llm(code)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()