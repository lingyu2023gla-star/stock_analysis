"""End-to-end smoke script for local stock decision pipeline checks.

Default mode is offline and only verifies importable modules plus pure rule
execution. Pass --with-network to exercise external market/index providers.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from stock_analyst.decision.rules import assess_decision_from_context
from stock_analyst.market.index_state import analyze_market_index_state


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--code", default="600980", help="Stock code for network smoke mode.")
    parser.add_argument("--index", default="sh000001", help="Market index code for network smoke mode.")
    parser.add_argument("--with-network", action="store_true", help="Call external data providers.")
    args = parser.parse_args()

    if args.with_network:
        from stock_analyst.decision.analyzer import analyze_decision_by_code

        assessment, context = analyze_decision_by_code(args.code)
        market_state = analyze_market_index_state(args.index)
        payload = {
            "mode": "network",
            "ticker": assessment.ticker,
            "stance": assessment.final_stance.value,
            "rule_version": assessment.rule_version,
            "price_source": context.get("data_quality", {}).get("price_source"),
            "market_index": market_state.index_name,
            "market_low_status": market_state.low_point_status,
        }
    else:
        assessment = assess_decision_from_context(
            {
                "code": args.code,
                "stock_name": "SMOKE",
                "date": "2026-05-29",
                "today": {
                    "price": 10.0,
                    "close": 10.0,
                    "ma5": 10.2,
                    "ma10": 10.1,
                    "ma20": 9.8,
                    "ma60": 9.2,
                    "volume_ratio": 1.1,
                    "pct_chg": 1.0,
                },
                "status": {"trend_score": 8, "volume_status": "温和放量"},
                "support_resistance": {"recent_high": 11.0, "recent_low": 8.8},
                "entry_patterns": ["W 底"],
                "flags": {"risk_flags": []},
                "data_quality": {"price_source": "offline_smoke"},
            }
        )
        payload = {
            "mode": "offline",
            "ticker": assessment.ticker,
            "stance": assessment.final_stance.value,
            "rule_version": assessment.rule_version,
            "entry_status": assessment.entry_conditions.overall_status.value,
        }

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
