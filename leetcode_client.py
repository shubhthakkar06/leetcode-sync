"""Lightweight LeetCode GraphQL client using Python stdlib."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any

GRAPHQL_URL = "https://leetcode.com/graphql"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class LeetCodeError(RuntimeError):
    """Raised when LeetCode GraphQL returns an error or network fails."""


def _build_cookie_header(session_cookie: str | None) -> str | None:
    if not session_cookie:
        return None
    raw = session_cookie.strip()
    if not raw:
        return None
    if "LEETCODE_SESSION=" in raw:
        return raw
    return f"LEETCODE_SESSION={raw}"


def graphql(
    query: str,
    variables: dict[str, Any] | None = None,
    session_cookie: str | None = None,
    timeout: int = 15,
) -> dict[str, Any]:
    """Execute a LeetCode GraphQL query and return the `data` dictionary."""
    headers = {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        "Referer": "https://leetcode.com/",
        "Origin": "https://leetcode.com",
    }
    cookie_header = _build_cookie_header(session_cookie)
    if cookie_header:
        headers["Cookie"] = cookie_header

    payload = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    req = urllib.request.Request(GRAPHQL_URL, data=payload, headers=headers, method="POST")

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise LeetCodeError(f"LeetCode HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise LeetCodeError(f"Network error contacting LeetCode: {exc.reason}") from exc
    except TimeoutError as exc:
        raise LeetCodeError("Timed out contacting LeetCode.") from exc

    if body.get("errors"):
        msg = "; ".join(e.get("message", "Unknown GraphQL error") for e in body["errors"])
        raise LeetCodeError(f"LeetCode GraphQL error: {msg}")
    return body.get("data") or {}


def normalize_username(raw: str) -> str:
    """Normalize a LeetCode username from a handle, @mention, or profile URL."""
    clean = raw.strip()
    m = re.search(r"leetcode\.com/(?:u/)?([A-Za-z0-9_-]+)/?", clean)
    if m:
        return m.group(1)
    return clean.lstrip("@").strip()


def fetch_user_profile(username: str) -> dict[str, Any]:
    """Fetch public profile stats, topic counts, streak, and recent 20 AC submissions."""
    clean_user = normalize_username(username)
    if not clean_user:
        raise LeetCodeError("LeetCode username cannot be empty.")

    query = """
    query getUserSyncData($username: String!) {
      matchedUser(username: $username) {
        username
        userCalendar {
          streak
          totalActiveDays
        }
        submitStatsGlobal {
          acSubmissionNum {
            difficulty
            count
          }
        }
        tagProblemCounts {
          fundamental {
            tagName
            tagSlug
            problemsSolved
          }
          intermediate {
            tagName
            tagSlug
            problemsSolved
          }
          advanced {
            tagName
            tagSlug
            problemsSolved
          }
        }
      }
      recentAcSubmissionList(username: $username, limit: 20) {
        id
        title
        titleSlug
        timestamp
      }
    }
    """
    data = graphql(query, {"username": clean_user})
    matched = data.get("matchedUser")
    if not matched:
        raise LeetCodeError(f"LeetCode user '{clean_user}' was not found.")

    summary: dict[str, int] = {"All": 0, "Easy": 0, "Medium": 0, "Hard": 0}
    for row in (matched.get("submitStatsGlobal") or {}).get("acSubmissionNum") or []:
        diff = row.get("difficulty")
        if diff in summary:
            summary[diff] = int(row.get("count") or 0)

    calendar = matched.get("userCalendar") or {}
    summary["streak"] = int(calendar.get("streak") or 0)
    summary["totalActiveDays"] = int(calendar.get("totalActiveDays") or 0)

    topic_stats: list[dict[str, Any]] = []
    tpc = matched.get("tagProblemCounts") or {}
    for level in ("fundamental", "intermediate", "advanced"):
        for item in tpc.get(level) or []:
            topic_stats.append(
                {
                    "tagSlug": item["tagSlug"],
                    "tagName": item["tagName"],
                    "level": level,
                    "problemsSolved": int(item.get("problemsSolved") or 0),
                }
            )

    recent_ac = data.get("recentAcSubmissionList") or []
    return {
        "username": matched["username"],
        "summary": summary,
        "topicStats": topic_stats,
        "recentAc": recent_ac,
    }


def fetch_question_list(
    *,
    limit: int = 100,
    skip: int = 0,
    tags: list[str] | None = None,
    difficulty: str | None = None,
    status: str | None = None,
    session_cookie: str | None = None,
) -> dict[str, Any]:
    """Fetch up to 100 LeetCode problems matching filters."""
    filters: dict[str, Any] = {}
    if tags:
        filters["tags"] = tags
    if difficulty and difficulty.upper() in {"EASY", "MEDIUM", "HARD"}:
        filters["difficulty"] = difficulty.upper()
    if status:
        filters["status"] = status

    query = """
    query problemsetQuestionList($limit: Int, $skip: Int, $filters: QuestionListFilterInput) {
      questionList(categorySlug: "", limit: $limit, skip: $skip, filters: $filters) {
        totalNum
        data {
          questionFrontendId
          title
          titleSlug
          difficulty
          acRate
          isPaidOnly
          status
          topicTags {
            name
            slug
          }
        }
      }
    }
    """
    data = graphql(
        query,
        {"limit": min(limit, 100), "skip": max(skip, 0), "filters": filters},
        session_cookie=session_cookie,
    )
    ql = data.get("questionList") or {}
    return {
        "totalNum": int(ql.get("totalNum") or 0),
        "questions": ql.get("data") or [],
    }


def fetch_question_detail(title_slug: str) -> dict[str, Any] | None:
    """Fetch metadata for a single problem by slug."""
    query = """
    query questionDetail($titleSlug: String!) {
      question(titleSlug: $titleSlug) {
        questionFrontendId
        title
        titleSlug
        difficulty
        isPaidOnly
        stats
        topicTags {
          name
          slug
        }
      }
    }
    """
    data = graphql(query, {"titleSlug": title_slug})
    q = data.get("question")
    if not q:
        return None
    ac_rate = 0.0
    try:
        stats = json.loads(q.get("stats") or "{}")
        ac_rate = float(str(stats.get("acRate", "0")).replace("%", "") or 0.0)
    except (ValueError, TypeError):
        ac_rate = 0.0
    return {
        "questionFrontendId": q.get("questionFrontendId") or "",
        "title": q.get("title") or title_slug,
        "titleSlug": q.get("titleSlug") or title_slug,
        "difficulty": q.get("difficulty") or "Medium",
        "isPaidOnly": bool(q.get("isPaidOnly")),
        "acRate": ac_rate,
        "topicTags": q.get("topicTags") or [],
    }


def fetch_all_solved_with_cookie(session_cookie: str, max_pages: int = 50) -> list[dict[str, Any]]:
    """Backfill all AC problems when user provides a valid LEETCODE_SESSION cookie."""
    solved: list[dict[str, Any]] = []
    skip = 0
    for _ in range(max_pages):
        res = fetch_question_list(
            limit=100, skip=skip, status="AC", session_cookie=session_cookie
        )
        batch = res["questions"]
        if not batch:
            break
        # Verify cookie actually authenticated the query
        if skip == 0 and all(q.get("status") is None for q in batch):
            raise LeetCodeError(
                "Session cookie did not return solved status. Check that LEETCODE_SESSION is valid and current."
            )
        solved.extend(q for q in batch if (q.get("status") or "").lower() == "ac")
        skip += len(batch)
        if skip >= res["totalNum"]:
            break
    return solved
