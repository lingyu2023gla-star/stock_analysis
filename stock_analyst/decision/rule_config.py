"""Configurable thresholds and aliases for the decision rule engine."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DecisionRuleConfig:
    """Thresholds that should remain stable across rule-version compatible changes."""

    high_pe_ratio: float = 80.0
    high_pb_ratio: float = 10.0
    weak_revenue_yoy: float = -20.0
    weak_net_profit_yoy: float = -30.0
    high_dragon_tiger_count: float = 3.0
    heavy_drop_pct: float = -3.0
    heavy_drop_volume_ratio: float = 1.2


DEFAULT_RULE_CONFIG = DecisionRuleConfig()

STABLE_ENTRY_PATTERN_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("W 底", ("w底", "wbottom", "doublebottom", "双底")),
    ("圆弧底", ("圆弧底", "roundedbottom", "roundingbottom", "弧形底")),
    ("狠跌后震荡", ("狠跌震荡", "狠跌后震荡", "急跌震荡", "暴跌后震荡", "sharpdropsideways")),
    ("V 型反转", ("v型反转", "v形反转", "vreversal", "v反转")),
)
