"""SQLite persistence layer for LeetSync."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "leetsync.db")

_WRITE_LOCK = threading.Lock()

DEFAULT_SETTINGS = {
    "username": "",
    "poll_interval_sec": "30",
    "difficulty_pref": "ALL",
    "session_cookie": "",
    "last_sync_at": "0",
    "last_sync_status": "idle",
    "last_sync_error": "",
}


@contextmanager
def get_conn(write: bool = False) -> Iterator[sqlite3.Connection]:
    """Yield a configured SQLite connection with optional write locking."""
    os.makedirs(DATA_DIR, exist_ok=True)
    if write:
        _WRITE_LOCK.acquire()
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn
        if write:
            conn.commit()
    finally:
        conn.close()
        if write:
            _WRITE_LOCK.release()


def init_db() -> None:
    """Create tables and seed default settings if missing."""
    with get_conn(write=True) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS problems (
                title_slug TEXT PRIMARY KEY,
                frontend_id TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL,
                difficulty TEXT NOT NULL,
                ac_rate REAL NOT NULL DEFAULT 0.0,
                paid_only INTEGER NOT NULL DEFAULT 0,
                topic_tags_json TEXT NOT NULL DEFAULT '[]',
                updated_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS solved_problems (
                title_slug TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                frontend_id TEXT NOT NULL DEFAULT '',
                difficulty TEXT NOT NULL DEFAULT '',
                topic_tags_json TEXT NOT NULL DEFAULT '[]',
                solved_at INTEGER NOT NULL,
                synced_at INTEGER NOT NULL,
                source TEXT NOT NULL DEFAULT 'auto_sync',
                submission_id TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS user_topic_stats (
                tag_slug TEXT PRIMARY KEY,
                tag_name TEXT NOT NULL,
                level TEXT NOT NULL,
                problems_solved INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS user_summary (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                username TEXT NOT NULL DEFAULT '',
                total_solved INTEGER NOT NULL DEFAULT 0,
                easy_solved INTEGER NOT NULL DEFAULT 0,
                medium_solved INTEGER NOT NULL DEFAULT 0,
                hard_solved INTEGER NOT NULL DEFAULT 0,
                streak INTEGER NOT NULL DEFAULT 0,
                total_active_days INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS active_suggestion (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                title_slug TEXT NOT NULL,
                title TEXT NOT NULL,
                frontend_id TEXT NOT NULL DEFAULT '',
                difficulty TEXT NOT NULL DEFAULT '',
                ac_rate REAL NOT NULL DEFAULT 0.0,
                topic_tags_json TEXT NOT NULL DEFAULT '[]',
                mode TEXT NOT NULL,
                reason TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                suggested_at INTEGER NOT NULL,
                completed_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS sync_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                message TEXT NOT NULL,
                title_slug TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL
            );
            """
        )
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )


def get_settings() -> dict[str, str]:
    """Return all settings merged with defaults."""
    init_db()
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    result = dict(DEFAULT_SETTINGS)
    for row in rows:
        result[row["key"]] = row["value"]
    return result


def update_settings(updates: dict[str, str]) -> dict[str, str]:
    """Persist provided setting key/value pairs and return updated settings."""
    init_db()
    with get_conn(write=True) as conn:
        for key, value in updates.items():
            if key in DEFAULT_SETTINGS:
                conn.execute(
                    """
                    INSERT INTO settings (key, value) VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (key, str(value)),
                )
    return get_settings()


def upsert_problems(problems: list[dict[str, Any]]) -> None:
    """Cache LeetCode problems metadata in SQLite."""
    if not problems:
        return
    now = int(time.time())
    with get_conn(write=True) as conn:
        conn.executemany(
            """
            INSERT INTO problems (
                title_slug, frontend_id, title, difficulty, ac_rate, paid_only, topic_tags_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(title_slug) DO UPDATE SET
                frontend_id = excluded.frontend_id,
                title = excluded.title,
                difficulty = excluded.difficulty,
                ac_rate = excluded.ac_rate,
                paid_only = excluded.paid_only,
                topic_tags_json = excluded.topic_tags_json,
                updated_at = excluded.updated_at
            """,
            [
                (
                    p["titleSlug"],
                    str(p.get("questionFrontendId") or p.get("frontendId") or ""),
                    p["title"],
                    p.get("difficulty") or "Medium",
                    float(p.get("acRate") or 0.0),
                    1 if p.get("isPaidOnly") or p.get("paidOnly") else 0,
                    json.dumps(p.get("topicTags") or []),
                    now,
                )
                for p in problems
                if p.get("titleSlug") and p.get("title")
            ],
        )


def get_cached_problem(title_slug: str) -> dict[str, Any] | None:
    """Look up a single problem from cache."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM problems WHERE title_slug = ?", (title_slug,)
        ).fetchone()
    if not row:
        return None
    return _row_to_problem(row)


def search_cached_problems(
    query: str = "",
    topic_slug: str | None = None,
    difficulty: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Search cached problems by title/slug/id, topic, and difficulty."""
    clauses = ["paid_only = 0"]
    params: list[Any] = []
    if difficulty and difficulty.upper() in {"EASY", "MEDIUM", "HARD"}:
        clauses.append("UPPER(difficulty) = ?")
        params.append(difficulty.upper())
    if topic_slug:
        clauses.append("topic_tags_json LIKE ?")
        params.append(f'%"{topic_slug}"%')
    if query:
        q = f"%{query.strip()}%"
        clauses.append("(title LIKE ? OR title_slug LIKE ? OR frontend_id LIKE ?)")
        params.extend([q, q, q])
    sql = f"SELECT * FROM problems WHERE {' AND '.join(clauses)} ORDER BY CAST(frontend_id AS INTEGER) ASC, title ASC LIMIT ?"
    params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_problem(r) for r in rows]


def get_solved_slugs() -> set[str]:
    """Return set of all solved problem title slugs."""
    with get_conn() as conn:
        rows = conn.execute("SELECT title_slug FROM solved_problems").fetchall()
    return {r["title_slug"] for r in rows}


def upsert_solved_problem(
    *,
    title_slug: str,
    title: str,
    frontend_id: str = "",
    difficulty: str = "",
    topic_tags: list[dict[str, str]] | None = None,
    solved_at: int | None = None,
    source: str = "auto_sync",
    submission_id: str = "",
) -> bool:
    """Insert a solved problem if new, or enrich missing metadata. Returns True if newly added."""
    now = int(time.time())
    solved_ts = solved_at or now
    tags_json = json.dumps(topic_tags or [])
    with get_conn(write=True) as conn:
        existing = conn.execute(
            "SELECT title_slug, frontend_id, difficulty, topic_tags_json FROM solved_problems WHERE title_slug = ?",
            (title_slug,),
        ).fetchone()
        if existing is None:
            conn.execute(
                """
                INSERT INTO solved_problems (
                    title_slug, title, frontend_id, difficulty, topic_tags_json,
                    solved_at, synced_at, source, submission_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    title_slug,
                    title,
                    frontend_id,
                    difficulty,
                    tags_json,
                    solved_ts,
                    now,
                    source,
                    str(submission_id),
                ),
            )
            return True

        # Enrich metadata if previously missing
        if (not existing["difficulty"] and difficulty) or (
            existing["topic_tags_json"] == "[]" and topic_tags
        ):
            conn.execute(
                """
                UPDATE solved_problems
                SET frontend_id = COALESCE(NULLIF(?, ''), frontend_id),
                    difficulty = COALESCE(NULLIF(?, ''), difficulty),
                    topic_tags_json = CASE WHEN ? != '[]' THEN ? ELSE topic_tags_json END
                WHERE title_slug = ?
                """,
                (frontend_id, difficulty, tags_json, tags_json, title_slug),
            )
        return False


def delete_solved_problem(title_slug: str) -> bool:
    """Remove a problem from solved_problems."""
    with get_conn(write=True) as conn:
        cur = conn.execute(
            "DELETE FROM solved_problems WHERE title_slug = ?", (title_slug,)
        )
        return cur.rowcount > 0


def reset_user_data() -> None:
    """Clear user-specific stats/solved history when switching LeetCode accounts."""
    with get_conn(write=True) as conn:
        conn.execute("DELETE FROM solved_problems")
        conn.execute("DELETE FROM user_topic_stats")
        conn.execute("DELETE FROM user_summary")
        conn.execute("DELETE FROM active_suggestion")
        conn.execute("DELETE FROM sync_events")


def save_user_profile(
    *,
    username: str,
    summary: dict[str, int],
    topic_stats: list[dict[str, Any]],
) -> None:
    """Save user summary and per-topic solved counts."""
    now = int(time.time())
    with get_conn(write=True) as conn:
        conn.execute(
            """
            INSERT INTO user_summary (
                id, username, total_solved, easy_solved, medium_solved, hard_solved,
                streak, total_active_days, updated_at
            ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                username = excluded.username,
                total_solved = excluded.total_solved,
                easy_solved = excluded.easy_solved,
                medium_solved = excluded.medium_solved,
                hard_solved = excluded.hard_solved,
                streak = excluded.streak,
                total_active_days = excluded.total_active_days,
                updated_at = excluded.updated_at
            """,
            (
                username,
                summary.get("All", 0),
                summary.get("Easy", 0),
                summary.get("Medium", 0),
                summary.get("Hard", 0),
                summary.get("streak", 0),
                summary.get("totalActiveDays", 0),
                now,
            ),
        )
        conn.execute("DELETE FROM user_topic_stats")
        conn.executemany(
            """
            INSERT INTO user_topic_stats (tag_slug, tag_name, level, problems_solved, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    t["tagSlug"],
                    t["tagName"],
                    t["level"],
                    int(t.get("problemsSolved", 0)),
                    now,
                )
                for t in topic_stats
            ],
        )


def set_active_suggestion(
    *,
    problem: dict[str, Any],
    mode: str,
    reason: str,
) -> dict[str, Any]:
    """Persist the currently suggested problem."""
    now = int(time.time())
    tags_json = json.dumps(problem.get("topicTags") or [])
    with get_conn(write=True) as conn:
        conn.execute(
            """
            INSERT INTO active_suggestion (
                id, title_slug, title, frontend_id, difficulty, ac_rate,
                topic_tags_json, mode, reason, status, suggested_at, completed_at
            ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, 0)
            ON CONFLICT(id) DO UPDATE SET
                title_slug = excluded.title_slug,
                title = excluded.title,
                frontend_id = excluded.frontend_id,
                difficulty = excluded.difficulty,
                ac_rate = excluded.ac_rate,
                topic_tags_json = excluded.topic_tags_json,
                mode = excluded.mode,
                reason = excluded.reason,
                status = 'pending',
                suggested_at = excluded.suggested_at,
                completed_at = 0
            """,
            (
                problem["titleSlug"],
                problem["title"],
                str(problem.get("frontendId") or problem.get("questionFrontendId") or ""),
                problem.get("difficulty") or "Medium",
                float(problem.get("acRate") or 0.0),
                tags_json,
                mode,
                reason,
                now,
            ),
        )
    return get_active_suggestion()  # type: ignore[return-value]


def mark_active_suggestion_completed(title_slug: str) -> bool:
    """Mark active suggestion completed if its slug matches."""
    now = int(time.time())
    with get_conn(write=True) as conn:
        cur = conn.execute(
            """
            UPDATE active_suggestion
            SET status = 'completed', completed_at = ?
            WHERE id = 1 AND title_slug = ? AND status = 'pending'
            """,
            (now, title_slug),
        )
        return cur.rowcount > 0


def get_active_suggestion() -> dict[str, Any] | None:
    """Fetch the active suggested problem."""
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM active_suggestion WHERE id = 1").fetchone()
    if not row:
        return None
    return {
        "titleSlug": row["title_slug"],
        "title": row["title"],
        "frontendId": row["frontend_id"],
        "difficulty": row["difficulty"],
        "acRate": row["ac_rate"],
        "topicTags": json.loads(row["topic_tags_json"] or "[]"),
        "mode": row["mode"],
        "reason": row["reason"],
        "status": row["status"],
        "suggestedAt": row["suggested_at"],
        "completedAt": row["completed_at"],
    }


def add_sync_event(event_type: str, message: str, title_slug: str = "") -> None:
    """Log a sync or suggestion event (keeping the latest 100 entries)."""
    now = int(time.time())
    with get_conn(write=True) as conn:
        conn.execute(
            "INSERT INTO sync_events (event_type, message, title_slug, created_at) VALUES (?, ?, ?, ?)",
            (event_type, message, title_slug, now),
        )
        conn.execute(
            """
            DELETE FROM sync_events
            WHERE id NOT IN (SELECT id FROM sync_events ORDER BY id DESC LIMIT 100)
            """
        )


def get_dashboard_state() -> dict[str, Any]:
    """Assemble full dashboard state for the frontend."""
    settings = get_settings()
    with get_conn() as conn:
        summary_row = conn.execute("SELECT * FROM user_summary WHERE id = 1").fetchone()
        topic_rows = conn.execute(
            "SELECT * FROM user_topic_stats ORDER BY problems_solved ASC, tag_name ASC"
        ).fetchall()
        solved_rows = conn.execute(
            "SELECT * FROM solved_problems ORDER BY solved_at DESC, synced_at DESC LIMIT 300"
        ).fetchall()
        total_tracked = conn.execute("SELECT COUNT(*) FROM solved_problems").fetchone()[0]
        cached_count = conn.execute("SELECT COUNT(*) FROM problems").fetchone()[0]
        event_rows = conn.execute(
            "SELECT * FROM sync_events ORDER BY id DESC LIMIT 25"
        ).fetchall()

    summary = (
        {
            "username": summary_row["username"],
            "totalSolved": summary_row["total_solved"],
            "easySolved": summary_row["easy_solved"],
            "mediumSolved": summary_row["medium_solved"],
            "hardSolved": summary_row["hard_solved"],
            "streak": summary_row["streak"],
            "totalActiveDays": summary_row["total_active_days"],
            "updatedAt": summary_row["updated_at"],
        }
        if summary_row
        else None
    )

    topic_stats = [
        {
            "tagSlug": r["tag_slug"],
            "tagName": r["tag_name"],
            "level": r["level"],
            "problemsSolved": r["problems_solved"],
        }
        for r in topic_rows
    ]

    solved_problems = [
        {
            "titleSlug": r["title_slug"],
            "title": r["title"],
            "frontendId": r["frontend_id"],
            "difficulty": r["difficulty"],
            "topicTags": json.loads(r["topic_tags_json"] or "[]"),
            "solvedAt": r["solved_at"],
            "syncedAt": r["synced_at"],
            "source": r["source"],
        }
        for r in solved_rows
    ]

    events = [
        {
            "id": r["id"],
            "eventType": r["event_type"],
            "message": r["message"],
            "titleSlug": r["title_slug"],
            "createdAt": r["created_at"],
        }
        for r in event_rows
    ]

    return {
        "settings": {
            "username": settings["username"],
            "pollIntervalSec": int(settings["poll_interval_sec"] or 30),
            "difficultyPref": settings["difficulty_pref"],
            "hasSessionCookie": bool(settings["session_cookie"].strip()),
            "lastSyncAt": int(settings["last_sync_at"] or 0),
            "lastSyncStatus": settings["last_sync_status"],
            "lastSyncError": settings["last_sync_error"],
        },
        "summary": summary,
        "topicStats": topic_stats,
        "solvedProblems": solved_problems,
        "totalTracked": total_tracked,
        "cachedProblemsCount": cached_count,
        "activeSuggestion": get_active_suggestion(),
        "events": events,
    }


def _row_to_problem(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "titleSlug": row["title_slug"],
        "frontendId": row["frontend_id"],
        "title": row["title"],
        "difficulty": row["difficulty"],
        "acRate": row["ac_rate"],
        "isPaidOnly": bool(row["paid_only"]),
        "topicTags": json.loads(row["topic_tags_json"] or "[]"),
    }
