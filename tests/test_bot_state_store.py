"""
tests/test_bot_state_store.py

覆盖自动播报最近运行状态落盘与报告保留策略。
"""

from __future__ import annotations

from stock_analyst.bot.state_store import (
    load_latest_run_state,
    prune_report_files,
    save_latest_run_state,
)


def test_save_and_load_latest_run_state(tmp_path):
    """保存状态后可原样读回。"""
    state_file = tmp_path / "data" / "bot_state.json"
    payload = {
        "success": True,
        "success_count": 2,
        "error_count": 1,
        "report_path": "reports/bot/bot_report_20260530_093500.md",
    }

    save_latest_run_state(state_file, payload)

    assert state_file.exists()
    assert load_latest_run_state(state_file) == payload


def test_load_latest_run_state_returns_none_for_invalid_json(tmp_path):
    """状态文件损坏时返回 None，避免 UI/状态读取链路抛异常。"""
    state_file = tmp_path / "bot_state.json"
    state_file.write_text("{invalid", encoding="utf-8")

    assert load_latest_run_state(state_file) is None


def test_prune_report_files_keeps_latest_report_groups(tmp_path):
    """按完整报告时间戳分组清理旧报告，保留完整/短版成对文件。"""
    report_dir = tmp_path / "reports"
    report_dir.mkdir()

    timestamps = ["20260530_093500", "20260530_113500", "20260530_145500"]
    for timestamp in timestamps:
        (report_dir / f"bot_report_{timestamp}.md").write_text("full", encoding="utf-8")
        (report_dir / f"bot_report_{timestamp}_short.md").write_text("short", encoding="utf-8")

    removed = prune_report_files(report_dir, keep_latest=2)

    assert sorted(path.name for path in removed) == [
        "bot_report_20260530_093500.md",
        "bot_report_20260530_093500_short.md",
    ]
    assert not (report_dir / "bot_report_20260530_093500.md").exists()
    assert not (report_dir / "bot_report_20260530_093500_short.md").exists()
    assert (report_dir / "bot_report_20260530_113500.md").exists()
    assert (report_dir / "bot_report_20260530_113500_short.md").exists()
    assert (report_dir / "bot_report_20260530_145500.md").exists()
    assert (report_dir / "bot_report_20260530_145500_short.md").exists()


def test_prune_report_files_disabled_when_keep_latest_zero(tmp_path):
    """keep_latest=0 表示不清理，适合需要完整留档的本地环境。"""
    report_dir = tmp_path / "reports"
    report_dir.mkdir()
    report_path = report_dir / "bot_report_20260530_093500.md"
    report_path.write_text("full", encoding="utf-8")

    assert prune_report_files(report_dir, keep_latest=0) == []
    assert report_path.exists()
