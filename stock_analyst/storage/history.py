"""
storage/history.py
历史分析聚合层：把数据库记录转为 prompt 可用的文本片段。
"""

from __future__ import annotations

from stock_analyst.storage.database import get_recent_analyses


def get_history_snippets(ticker: str, last_n: int = 3) -> list[str]:
    """
    查询指定股票最近 last_n 条历史分析，转换为可直接拼接到 prompt 的文本行。

    默认只取最近 3 条，减少首轮分析 prompt 长度，并降低同一截图反复测试造成的历史自反馈。
    无历史数据时返回 []，调用方可据此决定是否添加上下文段落。
    返回顺序与数据库一致：最新的在前。
    """
    rows = get_recent_analyses(ticker, last_n)
    if not rows:
        return []

    snippets: list[str] = []
    for row in rows:
        date_str = row["analyzed_at"][:10]
        direction = row["direction"]
        confidence = float(row["confidence"])
        reasoning = row["reasoning"]
        snippets.append(
            f"[{date_str}] 趋势={direction}"
            f"（置信度{confidence:.0%}），判断依据：{reasoning}"
        )
    return snippets