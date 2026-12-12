"""LeetCode auto-sync engine, 3-mode recommender, and standalone CLI script."""

from __future__ import annotations

import argparse
import random
import threading
import time
from typing import Any

import core
import db
import leetcode_client

_SYNC_LOCK = threading.Lock()

CORE_TOPIC_SLUGS = core.CORE_TOPIC_SLUGS
CORE_TOPIC_LABELS = core.CORE_TOPIC_LABELS


def ensure_problem_metadata(title_slug: str) -> dict[str, Any] | None:
    """Return cached problem metadata or fetch it live from LeetCode."""
    cached = db.get_cached_problem(title_slug)
    if cached:
        return cached
    detail = leetcode_client.fetch_question_detail(title_slug)
    if detail:
        db.upsert_problems([detail])
        return db.get_cached_problem(title_slug)
    return None


def seed_initial_catalog() -> int:
    """Fetch initial 200 problems into SQLite cache if catalog is empty."""
    total = 0
    for skip in (0, 100):
        res = leetcode_client.fetch_question_list(limit=100, skip=skip)
        batch = res.get("questions") or []
        if batch:
            db.upsert_problems(batch)
            total += len(batch)
    return total


def run_sync(force_backfill: bool = False) -> dict[str, Any]:
    """Poll LeetCode for user stats and newly Accepted submissions."""
    if not _SYNC_LOCK.acquire(blocking=False):
        return {"skipped": True, "reason": "Sync already in progress"}

    db.init_db()
    settings = db.get_settings()
    username = settings["username"].strip()
    if not username:
        _SYNC_LOCK.release()
        return {"skipped": True, "reason": "No LeetCode username configured"}

    try:
        profile = leetcode_client.fetch_user_profile(username)
        db.save_user_profile(
            username=profile["username"],
            summary=profile["summary"],
            topic_stats=profile["topicStats"],
        )

        new_solved: list[dict[str, Any]] = []
        completed_suggestion: str | None = None
        existing_solved = db.get_solved_slugs()

        for sub in reversed(profile["recentAc"]):
            slug = sub["titleSlug"]
            meta = db.get_cached_problem(slug)
            if not meta and slug not in existing_solved:
                try:
                    meta = ensure_problem_metadata(slug)
                except leetcode_client.LeetCodeError:
                    meta = None

            added = db.upsert_solved_problem(
                title_slug=slug,
                title=(meta or {}).get("title") or sub["title"],
                frontend_id=(meta or {}).get("frontendId") or "",
                difficulty=(meta or {}).get("difficulty") or "",
                topic_tags=(meta or {}).get("topicTags") or [],
                solved_at=int(sub.get("timestamp") or time.time()),
                source="auto_sync",
                submission_id=str(sub.get("id") or ""),
            )
            if added:
                item = {
                    "titleSlug": slug,
                    "title": (meta or {}).get("title") or sub["title"],
                    "difficulty": (meta or {}).get("difficulty") or "",
                }
                new_solved.append(item)
                db.add_sync_event(
                    "auto_sync",
                    f"Auto-synced solved problem: {item['title']}",
                    slug,
                )

            if db.mark_active_suggestion_completed(slug):
                completed_suggestion = slug
                db.add_sync_event(
                    "completed_suggestion",
                    f"Completed suggested challenge: {(meta or {}).get('title') or sub['title']}",
                    slug,
                )

        backfilled_count = 0
        cookie = settings.get("session_cookie", "").strip()
        if force_backfill and cookie:
            all_ac = leetcode_client.fetch_all_solved_with_cookie(cookie)
            db.upsert_problems(all_ac)
            for q in all_ac:
                added = db.upsert_solved_problem(
                    title_slug=q["titleSlug"],
                    title=q["title"],
                    frontend_id=str(q.get("questionFrontendId") or ""),
                    difficulty=q.get("difficulty") or "",
                    topic_tags=q.get("topicTags") or [],
                    solved_at=int(time.time()),
                    source="cookie_backfill",
                )
                if added:
                    backfilled_count += 1
                db.mark_active_suggestion_completed(q["titleSlug"])
            if backfilled_count:
                db.add_sync_event(
                    "backfill",
                    f"Backfilled {backfilled_count} solved problems via session cookie",
                )

        # Also check if active suggestion is already in solved_problems
        active = db.get_active_suggestion()
        if active and active["status"] == "pending":
            if active["titleSlug"] in db.get_solved_slugs():
                db.mark_active_suggestion_completed(active["titleSlug"])
                completed_suggestion = active["titleSlug"]

        now = int(time.time())
        db.update_settings(
            {
                "last_sync_at": str(now),
                "last_sync_status": "ok",
                "last_sync_error": "",
            }
        )
        return {
            "ok": True,
            "username": profile["username"],
            "newSolved": new_solved,
            "backfilledCount": backfilled_count,
            "completedSuggestion": completed_suggestion,
            "lastSyncAt": now,
        }
    except Exception as exc:
        now = int(time.time())
        err_msg = str(exc)
        db.update_settings(
            {
                "last_sync_at": str(now),
                "last_sync_status": "error",
                "last_sync_error": err_msg,
            }
        )
        db.add_sync_event("sync_error", f"Sync failed: {err_msg}")
        return {"ok": False, "error": err_msg, "lastSyncAt": now}
    finally:
        _SYNC_LOCK.release()


def _pick_weakest_topics(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Rank core topics by lowest solved count for the user."""
    by_slug = {t["tagSlug"]: t for t in state.get("topicStats") or []}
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
    # Sort ascending by problemsSolved, with light shuffle among ties so suggestions stay fresh
    ranked.sort(key=lambda item: (item["problemsSolved"], item["tagName"]))
    return ranked


def _fetch_candidates_live(
    *,
    topic_slug: str | None = None,
    difficulty: str | None = None,
    random_offset: bool = False,
) -> list[dict[str, Any]]:
    """Fetch unsolved-candidate pool from LeetCode and cache them."""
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

    if questions:
        db.upsert_problems(questions)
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


def suggest_problem(
    *,
    mode: str = "weak",
    topic_slug: str | None = None,
    difficulty: str | None = None,
    exclude_slugs: list[str] | None = None,
) -> dict[str, Any]:
    """Suggest a new unsolved LeetCode problem using Weak Focus, Topic, or Random mode."""
    db.init_db()
    clean_mode = mode if mode in {"weak", "topic", "random"} else "weak"
    diff = (
        difficulty.upper()
        if difficulty and difficulty.upper() in {"EASY", "MEDIUM", "HARD"}
        else None
    )
    solved_slugs = db.get_solved_slugs()
    excluded = solved_slugs | set(exclude_slugs or [])
    state = db.get_dashboard_state()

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
        if not candidates:
            candidates = filter_candidates(
                db.search_cached_problems(topic_slug=target_slug, difficulty=diff, limit=100)
            )
        if not candidates:
            raise ValueError(f"No unsolved free problems found for topic '{target_slug}' with that filter.")
        chosen = random.choice(candidates[:35] if len(candidates) > 35 else candidates)
        topic_name = CORE_TOPIC_LABELS.get(target_slug, target_slug.replace("-", " ").title())
        for t in chosen.get("topicTags") or []:
            if t.get("slug") == target_slug:
                topic_name = t.get("name") or topic_name
                break
        diff_label = chosen.get("difficulty", "Medium")
        reason = f"Topic match: {topic_name} ({diff_label}, {chosen.get('acRate', 0):.1f}% acceptance)"

    elif clean_mode == "random":
        candidates = filter_candidates(
            _fetch_candidates_live(difficulty=diff, random_offset=True)
        )
        if not candidates:
            candidates = filter_candidates(db.search_cached_problems(difficulty=diff, limit=100))
        if not candidates:
            raise ValueError("No unsolved free problems found matching that difficulty.")
        chosen = random.choice(candidates)
        reason = f"Random unsolved pick ({chosen.get('difficulty', 'Medium')}, {chosen.get('acRate', 0):.1f}% acceptance)"

    else:  # weak focus
        ranked_topics = _pick_weakest_topics(state)
        # Try top 4 weakest topics (shuffled slightly among lowest tier so Skip gives variety)
        top_weak = ranked_topics[:4]
        random.shuffle(top_weak)
        for weak_topic in top_weak:
            slug = weak_topic["tagSlug"]
            solved_in_topic = weak_topic["problemsSolved"]
            target_diff = diff
            if not target_diff:
                target_diff = "EASY" if solved_in_topic < 3 else "MEDIUM"
            candidates = filter_candidates(
                _fetch_candidates_live(topic_slug=slug, difficulty=target_diff, random_offset=False)
            )
            if not candidates and not diff:
                # Fallback to any difficulty in this weak topic
                candidates = filter_candidates(
                    _fetch_candidates_live(topic_slug=slug, difficulty=None, random_offset=False)
                )
            if candidates:
                # Prefer higher acceptance rate / approachable problems near top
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
            raise ValueError("Could not find an unsolved problem for your weakest topics right now.")

    suggestion = db.set_active_suggestion(problem=chosen, mode=clean_mode, reason=reason)
    db.add_sync_event(
        "suggest",
        f"Suggested [{clean_mode.upper()}]: #{suggestion['frontendId']} {suggestion['title']}",
        suggestion["titleSlug"],
    )
    return suggestion


def main() -> None:
    parser = argparse.ArgumentParser(description="LeetSync CLI sync & recommender")
    parser.add_argument("--username", help="Set/override LeetCode username")
    parser.add_argument("--once", action="store_true", help="Run one sync cycle and exit")
    parser.add_argument(
        "--watch",
        type=int,
        metavar="SECONDS",
        help="Continuously poll LeetCode every N seconds",
    )
    parser.add_argument(
        "--backfill",
        action="store_true",
        help="Also backfill all solved problems using saved session cookie",
    )
    parser.add_argument(
        "--suggest",
        choices=["weak", "topic", "random"],
        help="Suggest a new problem using the specified mode",
    )
    parser.add_argument("--topic", help="Topic slug for --suggest topic (e.g. dynamic-programming)")
    parser.add_argument(
        "--difficulty",
        choices=["EASY", "MEDIUM", "HARD", "ALL"],
        default="ALL",
        help="Optional difficulty filter for --suggest",
    )
    args = parser.parse_args()

    db.init_db()
    if args.username:
        db.update_settings({"username": args.username.strip()})

    if args.once or args.backfill:
        res = run_sync(force_backfill=args.backfill)
        print("Sync result:", res)

    if args.suggest:
        s = suggest_problem(
            mode=args.suggest,
            topic_slug=args.topic,
            difficulty=None if args.difficulty == "ALL" else args.difficulty,
        )
        print(
            f"Suggested [{s['mode']}]: #{s['frontendId']} {s['title']} "
            f"({s['difficulty']}) -> https://leetcode.com/problems/{s['titleSlug']}/\n"
            f"Reason: {s['reason']}"
        )

    if args.watch:
        interval = max(10, args.watch)
        print(f"Watching LeetCode every {interval}s (Ctrl+C to stop)...")
        try:
            while True:
                res = run_sync()
                print(time.strftime("%H:%M:%S"), res)
                time.sleep(interval)
        except KeyboardInterrupt:
            print("\nStopped.")

    if not any([args.once, args.backfill, args.suggest, args.watch]):
        parser.print_help()


if __name__ == "__main__":
    main()
