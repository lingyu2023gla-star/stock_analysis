"""
scripts/test_decision_analysis.py

测试：股票代码 → 外部行情上下文 → 结构化决策规则判断。
不调用 LLM，不写数据库。
"""

from __future__ import annotations

import argparse
import json

from stock_analyst.decision.analyzer import analyze_decision_by_code
from stock_analyst.storage.models import RiskTolerance, TradeStyle


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "code",
        nargs="?",
        default="600980",
        help="股票代码，例如 600980 / 600519 / 000001",
    )
    parser.add_argument(
        "--print-context",
        action="store_true",
        help="同时打印 compact context。",
    )
    parser.add_argument(
        "--cost-price",
        type=float,
        default=None,
        help="可选：持仓成本价。",
    )
    parser.add_argument(
        "--position-pct",
        type=float,
        default=None,
        help="可选：当前仓位比例，0.0 表示空仓，1.0 表示满仓。",
    )
    parser.add_argument(
        "--holding-days",
        type=int,
        default=None,
        help="可选：已持有天数。",
    )
    parser.add_argument(
        "--risk-tolerance",
        choices=["low", "medium", "high"],
        default="medium",
        help="可选：风险承受能力。",
    )
    parser.add_argument(
        "--trade-style",
        choices=["short_swing", "mid_trend", "long_position", "t_trade"],
        default="mid_trend",
        help="可选：交易风格。",
    )
    parser.add_argument(
        "--planned-support-price",
        type=float,
        default=None,
        help="可选：预设支撑位。",
    )
    parser.add_argument(
        "--planned-stop-price",
        type=float,
        default=None,
        help="可选：预设失败价。",
    )
    parser.add_argument(
        "--planned-take-profit-price",
        type=float,
        default=None,
        help="可选：止盈参考价。",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    position_context = None
    if (
        args.cost_price is not None
        or args.position_pct is not None
        or args.holding_days is not None
        or args.planned_support_price is not None
        or args.planned_stop_price is not None
        or args.planned_take_profit_price is not None
    ):
        position_context = {
            "cost_price": args.cost_price,
            "position_pct": args.position_pct,
            "holding_days": args.holding_days,
            "risk_tolerance": RiskTolerance(args.risk_tolerance),
            "trade_style": TradeStyle(args.trade_style),
            "planned_support_price": args.planned_support_price,
            "planned_stop_price": args.planned_stop_price,
            "planned_take_profit_price": args.planned_take_profit_price,
        }

    assessment, context = analyze_decision_by_code(
        args.code,
        position_context=position_context,
    )

    if args.print_context:
        print("\n===== compact context =====")
        print(json.dumps(context, ensure_ascii=False, indent=2, default=str))

    print("\n===== decision assessment =====")
    print(assessment.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
