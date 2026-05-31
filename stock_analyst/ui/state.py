"""Streamlit session state helpers."""

from __future__ import annotations

from typing import Any


SESSION_DEFAULTS: dict[str, Any] = {
    "analysis": None,
    "conversation": None,
    "messages": [],
    "ticker": "",
    "external_market_summary": None,
    "external_market_context": None,
    "external_market_code": "",
    "decision_assessment": None,
    "decision_context": None,
    "decision_code": "",
    "market_index_state": None,
    "market_index_code": "",
}


def init_session_state(session_state) -> None:
    """Initialize Streamlit session_state keys used by the app."""
    for key, default in SESSION_DEFAULTS.items():
        if key not in session_state:
            session_state[key] = default.copy() if isinstance(default, list) else default
