"""
Automatic broadcast state persistence and report retention.

This module records a compact latest-run state for UI/status inspection and
keeps the report directory bounded during long-running local scheduler usage.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def save_latest_run_state(state_file: Path, state: dict[str, Any]) -> None:
    """Atomically save the latest bot run state as JSON."""
    state_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = state_file.with_name(f"{state_file.name}.tmp")
    tmp_path.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    tmp_path.replace(state_file)


def load_latest_run_state(state_file: Path) -> dict[str, Any] | None:
    """Load latest bot run state if it exists and is valid JSON."""
    if not state_file.exists():
        return None

    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed to load bot state file: path=%s error=%s", state_file, exc)
        return None

    return data if isinstance(data, dict) else None


def prune_report_files(report_dir: Path, keep_latest: int) -> list[Path]:
    """
    Keep only the latest N full report groups in BOT_REPORT_DIR.

    Each run writes `bot_report_<timestamp>.md` and
    `bot_report_<timestamp>_short.md`; pruning is grouped by timestamp.
    A keep_latest value <= 0 disables pruning.
    """
    if keep_latest <= 0 or not report_dir.exists():
        return []

    groups: dict[str, list[Path]] = {}
    for path in report_dir.glob("bot_report_*.md"):
        timestamp = _extract_report_timestamp(path)
        if timestamp:
            groups.setdefault(timestamp, []).append(path)

    timestamps = sorted(groups.keys(), reverse=True)
    stale_timestamps = timestamps[keep_latest:]

    removed: list[Path] = []
    for timestamp in stale_timestamps:
        for path in groups.get(timestamp, []):
            try:
                path.unlink()
                removed.append(path)
            except FileNotFoundError:
                continue
            except OSError as exc:
                logger.warning("Failed to prune bot report: path=%s error=%s", path, exc)

    if removed:
        logger.info("Pruned %d stale bot report files", len(removed))

    return removed


def _extract_report_timestamp(path: Path) -> str | None:
    stem = path.stem
    prefix = "bot_report_"
    if not stem.startswith(prefix):
        return None

    timestamp = stem[len(prefix):]
    if timestamp.endswith("_short"):
        timestamp = timestamp[:-6]

    return timestamp or None
