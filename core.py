"""Stateless LeetCode sync and 3-mode recommendation logic (works on both Vercel and local SQLite)."""

from __future__ import annotations

import random
import re
import time
from typing import Any

import leetcode_client

CORE_TOPIC_SLUGS = [
    "array",
    "hash-table",
    "two-pointers",
    "sliding-window",
    "binary-search",
    "stack",
    "linked-list",
    "tree",
    "depth-first-search",
    "breadth-first-search",
    "graph",
    "dynamic-programming",
    "backtracking",
    "heap-priority-queue",
    "greedy",
    "trie",
    "union-find",
    "monotonic-stack",
    "bit-manipulation",
    "intervals",
    "prefix-sum",
]

CORE_TOPIC_LABELS = {
    "array": "Array",
    "hash-table": "Hash Table",
    "two-pointers": "Two Pointers",
    "sliding-window": "Sliding Window",
    "binary-search": "Binary Search",
    "stack": "Stack",
    "linked-list": "Linked List",
    "tree": "Tree",
    "depth-first-search": "Depth-First Search",
    "breadth-first-search": "Breadth-First Search",
    "graph": "Graph",
    "dynamic-programming": "Dynamic Programming",
    "backtracking": "Backtracking",
    "heap-priority-queue": "Heap (Priority Queue)",
    "greedy": "Greedy",
    "trie": "Trie",
    "union-find": "Union Find",
    "monotonic-stack": "Monotonic Stack",
    "bit-manipulation": "Bit Manipulation",
    "intervals": "Intervals",
    "prefix-sum": "Prefix Sum",
}


def extract_slug(raw: str) -> str:
    """Extract a LeetCode problem slug from a URL or raw string."""
    text = raw.strip().lower()
    match = re.search(r"leetcode\.com/problems/([a-z0-9-]+)", text)
    if match:
        return match.group(1)
    return re.sub(r"[^a-z0-9-]", "-", text).strip("-")


def build_topics_list(topic_stats: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Merge core interview topics with the user's per-topic solved counts."""
    by_slug: dict[str, dict[str, Any]] = {
        slug: {"tagSlug": slug, "tagName": name, "problemsSolved": 0}
        for slug, name in CORE_TOPIC_LABELS.items()
    }
    for item in topic_stats or []:
        slug = item.get("tagSlug")
        if slug:
            by_slug[slug] = {
                "tagSlug": slug,
                "tagName": item.get("tagName") or slug,
                "problemsSolved": int(item.get("problemsSolved") or 0),
            }
    return sorted(by_slug.values(), key=lambda t: t["tagName"].lower())


def pick_weakest_topics(topic_stats: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Rank core topics by lowest solved count."""
    by_slug = {t["tagSlug"]: t for t in (topic_stats or []) if t.get("tagSlug")}
    ranked: list[dict[str, Any]] = []
    for slug in CORE_TOPIC_SLUGS:
        entry = by_slug.get(slug)
        if entry:
            ranked.append(entry)
        else:
            ranked.append(
                {
                    "tagSlug": slug,
                    "tagName": CORE_TOPIC_LABELS.get(slug, slug.replace("-", " ").title()),
                    "level": "core",
                    "problemsSolved": 0,
                }
            )
    ranked.sort(key=lambda item: (int(item.get("problemsSolved") or 0), item["tagName"]))
    return ranked


def stateless_sync(
    *,
    username: str,
    known_solved_slugs: set[str] | None = None,
    session_cookie: str = "",
    force_backfill: bool = False,
    active_suggestion_slug: str | None = None,
    cached_lookup: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Fetch user profile & recent ACs without requiring a local database."""
    clean_user = username.strip()
    if not clean_user:
        raise leetcode_client.LeetCodeError("LeetCode username is required.")

    known = set(known_solved_slugs or set())
    cache = cached_lookup or {}

    profile = leetcode_client.fetch_user_profile(clean_user)
    new_solved_items: list[dict[str, Any]] = []
    completed_suggestion: str | None = None
    now = int(time.time())

    for sub in reversed(profile["recentAc"]):
        slug = sub["titleSlug"]
        is_new = slug not in known
        if active_suggestion_slug and slug == active_suggestion_slug:
            completed_suggestion = slug

        if not is_new:
            continue

        meta = cache.get(slug)
        if not meta:
            try:
                meta = leetcode_client.fetch_question_detail(slug)
            except leetcode_client.LeetCodeError:
                meta = None

        item = {
            "titleSlug": slug,
            "title": (meta or {}).get("title") or sub["title"],
            "frontendId": str((meta or {}).get("questionFrontendId") or (meta or {}).get("frontendId") or ""),
            "difficulty": (meta or {}).get("difficulty") or "",
            "acRate": float((meta or {}).get("acRate") or 0.0),
            "topicTags": (meta or {}).get("topicTags") or [],
            "solvedAt": int(sub.get("timestamp") or now),
            "syncedAt": now,
            "source": "auto_sync",
            "submissionId": str(sub.get("id") or ""),
        }
        new_solved_items.append(item)
        known.add(slug)

    backfilled_items: list[dict[str, Any]] = []
    if force_backfill and session_cookie.strip():
        all_ac = leetcode_client.fetch_all_solved_with_cookie(session_cookie.strip())
        for q in all_ac:
            slug = q["titleSlug"]
            if active_suggestion_slug and slug == active_suggestion_slug:
                completed_suggestion = slug
            if slug in known:
                continue
            item = {
                "titleSlug": slug,
                "title": q["title"],
                "frontendId": str(q.get("questionFrontendId") or ""),
                "difficulty": q.get("difficulty") or "",
                "acRate": float(q.get("acRate") or 0.0),
                "topicTags": q.get("topicTags") or [],
                "solvedAt": now,
                "syncedAt": now,
                "source": "cookie_backfill",
                "submissionId": "",
            }
            backfilled_items.append(item)
            known.add(slug)

    summary_raw = profile["summary"]
    summary = {
        "username": profile["username"],
        "totalSolved": summary_raw.get("All", 0),
        "easySolved": summary_raw.get("Easy", 0),
        "mediumSolved": summary_raw.get("Medium", 0),
        "hardSolved": summary_raw.get("Hard", 0),
        "streak": summary_raw.get("streak", 0),
        "totalActiveDays": summary_raw.get("totalActiveDays", 0),
        "updatedAt": now,
    }

    return {
        "ok": True,
        "username": profile["username"],
        "summary": summary,
        "topicStats": profile["topicStats"],
        "topics": build_topics_list(profile["topicStats"]),
        "newSolved": new_solved_items,
        "backfilled": backfilled_items,
        "completedSuggestion": completed_suggestion,
        "lastSyncAt": now,
    }


def _fetch_candidates_live(
    *,
    topic_slug: str | None = None,
    difficulty: str | None = None,
    random_offset: bool = False,
) -> list[dict[str, Any]]:
    tags = [topic_slug] if topic_slug else None
    diff = difficulty.upper() if difficulty and difficulty.upper() in {"EASY", "MEDIUM", "HARD"} else None

    first = leetcode_client.fetch_question_list(
        limit=100, skip=0, tags=tags, difficulty=diff
    )
    total_num = first["totalNum"]
    questions = first["questions"]

    if random_offset and total_num > 100:
        max_skip = max(0, total_num - 100)
        rand_skip = random.randint(0, max_skip)
        if rand_skip > 0:
            page = leetcode_client.fetch_question_list(
                limit=100, skip=rand_skip, tags=tags, difficulty=diff
            )
            if page["questions"]:
                questions = page["questions"]

    return [
        {
            "titleSlug": q["titleSlug"],
            "frontendId": str(q.get("questionFrontendId") or ""),
            "title": q["title"],
            "difficulty": q.get("difficulty") or "Medium",
            "acRate": float(q.get("acRate") or 0.0),
            "isPaidOnly": bool(q.get("isPaidOnly")),
            "topicTags": q.get("topicTags") or [],
        }
        for q in questions
    ]


def stateless_suggest(
    *,
    mode: str = "weak",
    topic_slug: str | None = None,
    difficulty: str | None = None,
    solved_slugs: set[str] | None = None,
    exclude_slugs: list[str] | None = None,
    topic_stats: list[dict[str, Any]] | None = None,
    fallback_candidates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Recommend a new unsolved problem in Weak Focus, Topic, or Random mode."""
    clean_mode = mode if mode in {"weak", "topic", "random"} else "weak"
    diff = (
        difficulty.upper()
        if difficulty and difficulty.upper() in {"EASY", "MEDIUM", "HARD"}
        else None
    )
    excluded = set(solved_slugs or set()) | set(exclude_slugs or [])

    def filter_candidates(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            p
            for p in items
            if not p.get("isPaidOnly")
            and p.get("titleSlug") not in excluded
            and (not diff or (p.get("difficulty") or "").upper() == diff)
        ]

    chosen: dict[str, Any] | None = None
    reason = ""

    if clean_mode == "topic":
        target_slug = (topic_slug or "").strip()
        if not target_slug:
            raise ValueError("Please choose a topic for Topic mode.")
        candidates = filter_candidates(
            _fetch_candidates_live(topic_slug=target_slug, difficulty=diff, random_offset=True)
        )
        if not candidates and fallback_candidates:
            candidates = filter_candidates(fallback_candidates)
        if not candidates:
            raise ValueError(
                f"No unsolved free problems found for topic '{target_slug}' with that filter."
            )
        chosen = random.choice(candidates[:35] if len(candidates) > 35 else candidates)
        topic_name = CORE_TOPIC_LABELS.get(target_slug, target_slug.replace("-", " ").title())
        for t in chosen.get("topicTags") or []:
            if t.get("slug") == target_slug:
                topic_name = t.get("name") or topic_name
                break
        reason = (
            f"Topic match: {topic_name} "
            f"({chosen.get('difficulty', 'Medium')}, {chosen.get('acRate', 0):.1f}% acceptance)"
        )

    elif clean_mode == "random":
        candidates = filter_candidates(
            _fetch_candidates_live(difficulty=diff, random_offset=True)
        )
        if not candidates and fallback_candidates:
            candidates = filter_candidates(fallback_candidates)
        if not candidates:
            raise ValueError("No unsolved free problems found matching that difficulty.")
        chosen = random.choice(candidates)
        reason = (
            f"Random unsolved pick "
            f"({chosen.get('difficulty', 'Medium')}, {chosen.get('acRate', 0):.1f}% acceptance)"
        )

    else:
        ranked_topics = pick_weakest_topics(topic_stats)
        top_weak = ranked_topics[:4]
        random.shuffle(top_weak)
        for weak_topic in top_weak:
            slug = weak_topic["tagSlug"]
            solved_in_topic = int(weak_topic.get("problemsSolved") or 0)
            target_diff = diff or ("EASY" if solved_in_topic < 3 else "MEDIUM")
            candidates = filter_candidates(
                _fetch_candidates_live(topic_slug=slug, difficulty=target_diff, random_offset=False)
            )
            if not candidates and not diff:
                candidates = filter_candidates(
                    _fetch_candidates_live(topic_slug=slug, difficulty=None, random_offset=False)
                )
            if candidates:
                candidates.sort(key=lambda p: p.get("acRate", 0), reverse=True)
                pool = candidates[:20] if len(candidates) > 20 else candidates
                chosen = random.choice(pool)
                reason = (
                    f"Weakest area focus: {weak_topic['tagName']} "
                    f"({solved_in_topic} solved) • {chosen.get('difficulty')} "
                    f"({chosen.get('acRate', 0):.1f}% acceptance)"
                )
                break

        if not chosen:
            raise ValueError(
                "Could not find an unsolved problem for your weakest topics right now."
            )

    now = int(time.time())
    return {
        "titleSlug": chosen["titleSlug"],
        "title": chosen["title"],
        "frontendId": str(chosen.get("frontendId") or ""),
        "difficulty": chosen.get("difficulty") or "Medium",
        "acRate": float(chosen.get("acRate") or 0.0),
        "topicTags": chosen.get("topicTags") or [],
        "mode": clean_mode,
        "reason": reason,
        "status": "pending",
        "suggestedAt": now,
        "completedAt": 0,
    }
