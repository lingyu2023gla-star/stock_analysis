"""
storage/database.py
SQLite 持久化层。所有 SQL 必须集中在此模块，其他模块不得直接执行 SQL。
"""

from __future__ import annotations

import logging
import sqlite3
import uuid
from pathlib import Path

from stock_analyst.storage.models import DecisionAssessment, StockAnalysis

logger = logging.getLogger(__name__)


# ── 路径与初始化 ────────────────────────────────────────────

def get_db_path() -> str:
    """返回数据库文件的绝对路径（~/.stock_analyst/stock_history.db）。"""
    return str(Path.home() / ".stock_analyst" / "stock_history.db")


def init_db() -> None:
    """创建数据库目录、表和索引。幂等，可重复调用。"""
    db_path = get_db_path()
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS stock_analyses (
                id          TEXT PRIMARY KEY,
                ticker      TEXT NOT NULL,
                analyzed_at TEXT NOT NULL,
                direction   TEXT NOT NULL,
                confidence  REAL NOT NULL,
                reasoning   TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_ticker_date
            ON stock_analyses(ticker, analyzed_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS decision_assessments (
                id          TEXT PRIMARY KEY,
                ticker      TEXT NOT NULL,
                assessed_at TEXT NOT NULL,
                rule_version TEXT NOT NULL,
                final_stance TEXT NOT NULL,
                confidence  REAL NOT NULL,
                summary     TEXT NOT NULL,
                payload     TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_decision_ticker_date
            ON decision_assessments(ticker, assessed_at DESC)
            """
        )
        conn.commit()


# ── CRUD ────────────────────────────────────────────────────

def save_analysis(analysis: StockAnalysis) -> None:
    """
    将一次分析结果持久化到数据库。

    - reasoning 截断到 100 字，避免长文本撑大库
    - analyzed_at 以 ISO8601 字符串存储，便于按字符串比较排序
    - 使用 INSERT OR REPLACE，同 id 重复写入时更新记录
    """
    init_db()

    reasoning = analysis.forecast.reasoning[:100]
    analyzed_at = analysis.analyzed_at.isoformat()

    with sqlite3.connect(get_db_path()) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO stock_analyses
                (id, ticker, analyzed_at, direction, confidence, reasoning)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                analysis.id,
                analysis.ticker,
                analyzed_at,
                analysis.forecast.direction.value,
                float(analysis.forecast.confidence),
                reasoning,
            ),
        )
        conn.commit()

    logger.info("saved analysis id=%s ticker=%s", analysis.id, analysis.ticker)


def get_recent_analyses(ticker: str, last_n: int = 5) -> list[dict]:
    """
    查询指定 ticker 最近 last_n 条分析记录，按 analyzed_at 倒序返回。

    无数据时返回空列表 []，不抛异常。
    """
    init_db()
    ticker_upper = ticker.strip().upper()

    with sqlite3.connect(get_db_path()) as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.execute(
            """
            SELECT id, ticker, analyzed_at, direction, confidence, reasoning
            FROM stock_analyses
            WHERE ticker = ?
            ORDER BY analyzed_at DESC
            LIMIT ?
            """,
            (ticker_upper, last_n),
        )
        rows = cursor.fetchall()

    return [dict(row) for row in rows]


def save_decision_assessment(assessment: DecisionAssessment) -> str:
    """Persist one structured position decision assessment for later review."""
    init_db()

    assessment_id = str(uuid.uuid4())
    assessed_at = assessment.assessed_at.isoformat()
    payload = assessment.model_dump_json()

    with sqlite3.connect(get_db_path()) as conn:
        conn.execute(
            """
            INSERT INTO decision_assessments
                (id, ticker, assessed_at, rule_version, final_stance, confidence, summary, payload)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                assessment_id,
                assessment.ticker,
                assessed_at,
                assessment.rule_version,
                assessment.final_stance.value,
                float(assessment.confidence),
                assessment.summary[:200],
                payload,
            ),
        )
        conn.commit()

    logger.info("saved decision assessment id=%s ticker=%s", assessment_id, assessment.ticker)
    return assessment_id


def get_recent_decision_assessments(ticker: str, last_n: int = 5) -> list[dict]:
    """Return recent structured position decision history for one ticker."""
    init_db()
    ticker_upper = ticker.strip().upper()

    with sqlite3.connect(get_db_path()) as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.execute(
            """
            SELECT id, ticker, assessed_at, rule_version, final_stance, confidence, summary, payload
            FROM decision_assessments
            WHERE ticker = ?
            ORDER BY assessed_at DESC
            LIMIT ?
            """,
            (ticker_upper, last_n),
        )
        rows = cursor.fetchall()

    return [dict(row) for row in rows]
