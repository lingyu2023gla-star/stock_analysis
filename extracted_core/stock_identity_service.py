# extracted_core/stock_identity_service.py
# -*- coding: utf-8 -*-

"""
Stock identity resolver.

Purpose:
    Provide a minimal reusable interface for:
    raw stock code -> normalized code -> market/exchange -> stock name.

This module does NOT:
    - fetch historical market data,
    - call LLM,
    - search news,
    - write database,
    - send notifications.

Usage:
    python extracted_core/stock_identity_service.py 600519
    python extracted_core/stock_identity_service.py SH600519
    python extracted_core/stock_identity_service.py 600519.SH
    python extracted_core/stock_identity_service.py hk00700
    python extracted_core/stock_identity_service.py 1810.HK
    python extracted_core/stock_identity_service.py AAPL
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

load_dotenv(dotenv_path=ROOT / ".env")


@dataclass
class StockIdentity:
    raw_input: str
    normalized_code: str
    canonical_code: str
    display_code: str
    market: str
    exchange: str
    name: str
    name_source: str
    resolved: bool
    allow_realtime: bool


def _strip_hk_prefix(code: str) -> str:
    code = (code or "").strip().upper()
    if code.startswith("HK") and code[2:].isdigit():
        return code[2:]
    return code


def infer_market_and_exchange(normalized_code: str) -> tuple[str, str, str]:
    """
    Infer market, exchange, and display code from a normalized code.

    Returns:
        (market, exchange, display_code)

    market:
        cn / hk / us / unknown

    exchange:
        SSE / SZSE / BSE / HKEX / US / unknown
    """
    code = (normalized_code or "").strip().upper()

    if not code:
        return "unknown", "unknown", ""

    # Hong Kong stocks: HK00700
    if code.startswith("HK") and code[2:].isdigit():
        digits = code[2:].zfill(5)
        return "hk", "HKEX", f"{digits}.HK"

    # A-share and BSE numeric codes
    if code.isdigit() and len(code) == 6:
        if code.startswith(("600", "601", "603", "605", "688", "689", "900")):
            return "cn", "SSE", f"{code}.SH"
        if code.startswith(("000", "001", "002", "003", "300", "301", "200")):
            return "cn", "SZSE", f"{code}.SZ"
        if code.startswith(("43", "81", "82", "83", "87", "88", "92")):
            return "cn", "BSE", f"{code}.BJ"
        # ETF / fund style codes; exchange inference is approximate
        if code.startswith(("51", "52", "56", "58")):
            return "cn", "SSE", f"{code}.SH"
        if code.startswith(("15", "16", "18")):
            return "cn", "SZSE", f"{code}.SZ"
        return "cn", "unknown", code

    # US ticker fallback
    if code.replace(".", "").replace("-", "").isalnum():
        return "us", "US", code

    return "unknown", "unknown", code


def _candidate_codes(normalized_code: str) -> List[str]:
    """
    Generate candidate keys for local name lookup.
    """
    code = (normalized_code or "").strip().upper()
    candidates = [code]

    if code.startswith("HK") and code[2:].isdigit():
        digits = code[2:].zfill(5)
        candidates.extend([digits, f"{digits}.HK", f"HK{digits}"])

    if "." in code:
        base, suffix = code.rsplit(".", 1)
        candidates.extend([base, f"{base}.{suffix.upper()}"])

    # Deduplicate while keeping order
    seen = set()
    unique = []
    for item in candidates:
        if item and item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def _lookup_static_name(normalized_code: str) -> tuple[Optional[str], str]:
    """
    Try local static maps first.
    """
    from src.data.stock_mapping import STOCK_NAME_MAP, is_meaningful_stock_name
    from src.data.stock_index_loader import get_index_stock_name

    for candidate in _candidate_codes(normalized_code):
        name = STOCK_NAME_MAP.get(candidate)
        if is_meaningful_stock_name(name, candidate):
            return str(name), "static_map"

    for candidate in _candidate_codes(normalized_code):
        name = get_index_stock_name(candidate)
        if is_meaningful_stock_name(name, candidate):
            return str(name), "stock_index"

    return None, ""


def resolve_stock_identity(
    raw_code: str,
    *,
    allow_realtime: bool = False,
) -> StockIdentity:
    """
    Resolve stock identity from a code-like input.

    Args:
        raw_code:
            Examples: 600519, SH600519, 600519.SH, hk00700, 1810.HK, AAPL.

        allow_realtime:
            False:
                lightweight mode. Use local static map and frontend stock index first.
                If still missing, use DataFetcherManager.get_stock_name(..., allow_realtime=False).

            True:
                stronger mode. Allows DataFetcherManager to query realtime quote and data providers.
                This can be slower and may trigger external APIs.

    Returns:
        StockIdentity dataclass.
    """
    from data_provider import DataFetcherManager
    from data_provider.base import canonical_stock_code, normalize_stock_code

    raw = (raw_code or "").strip()
    if not raw:
        return StockIdentity(
            raw_input=raw_code,
            normalized_code="",
            canonical_code="",
            display_code="",
            market="unknown",
            exchange="unknown",
            name="",
            name_source="empty_input",
            resolved=False,
            allow_realtime=allow_realtime,
        )

    normalized = normalize_stock_code(raw)
    canonical = canonical_stock_code(normalized)
    market, exchange, display_code = infer_market_and_exchange(canonical)

    # 1. Pure local lookup: fast, stable, no network.
    name, source = _lookup_static_name(canonical)
    if name:
        return StockIdentity(
            raw_input=raw,
            normalized_code=normalized,
            canonical_code=canonical,
            display_code=display_code,
            market=market,
            exchange=exchange,
            name=name,
            name_source=source,
            resolved=True,
            allow_realtime=allow_realtime,
        )

    # 2. DataFetcherManager lookup.
    #    With allow_realtime=False, it avoids the realtime quote stage inside get_stock_name.
    manager = DataFetcherManager()
    try:
        provider_name = manager.get_stock_name(canonical, allow_realtime=allow_realtime)
    finally:
        if hasattr(manager, "close"):
            manager.close()

    provider_name = (provider_name or "").strip()
    resolved = bool(provider_name)

    return StockIdentity(
        raw_input=raw,
        normalized_code=normalized,
        canonical_code=canonical,
        display_code=display_code,
        market=market,
        exchange=exchange,
        name=provider_name,
        name_source="data_provider" if resolved else "unresolved",
        resolved=resolved,
        allow_realtime=allow_realtime,
    )


def batch_resolve_stock_identity(
    raw_codes: Iterable[str],
    *,
    allow_realtime: bool = False,
) -> List[StockIdentity]:
    """
    Batch resolve stock identities.

    This keeps the interface simple and stable. For high-throughput scenarios,
    later versions can reuse a single DataFetcherManager instance.
    """
    return [
        resolve_stock_identity(code, allow_realtime=allow_realtime)
        for code in raw_codes
    ]


def main() -> int:
    if len(sys.argv) < 2:
        print(
            "Usage:\n"
            "  python extracted_core/stock_identity_service.py 600519\n"
            "  python extracted_core/stock_identity_service.py SH600519 600519.SH hk00700 AAPL\n"
            "  python extracted_core/stock_identity_service.py --realtime 600519"
        )
        return 1

    args = sys.argv[1:]
    allow_realtime = False
    if "--realtime" in args:
        allow_realtime = True
        args.remove("--realtime")

    results = batch_resolve_stock_identity(args, allow_realtime=allow_realtime)
    print(json.dumps([asdict(x) for x in results], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())