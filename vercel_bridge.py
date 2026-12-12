"""Shared Vercel HTTP helpers for file-based Python serverless routes."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from typing import Any

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import core  # noqa: E402
import leetcode_client  # noqa: E402


class BaseVercelHandler(BaseHTTPRequestHandler):
    """Base handler with JSON request/response helpers."""

    def send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > 1_000_000:
            raise ValueError("Payload too large")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Expected JSON object")
        return data


def handle_sync_post(h: BaseVercelHandler) -> None:
    try:
        body = h.read_json()
        username = str(body.get("username") or "").strip()
        if not username:
            h.send_json({"error": "LeetCode username is required."}, status=HTTPStatus.BAD_REQUEST)
            return
        res = core.stateless_sync(
            username=username,
            known_solved_slugs=set(body.get("knownSlugs") or []),
            session_cookie=str(body.get("sessionCookie") or ""),
            force_backfill=bool(body.get("forceBackfill") or body.get("sessionCookie")),
            active_suggestion_slug=body.get("activeSuggestionSlug"),
        )
        h.send_json({"mode": "stateless", "sync": res})
    except Exception as exc:
        h.send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)


def handle_suggest_post(h: BaseVercelHandler) -> None:
    try:
        body = h.read_json()
        sug = core.stateless_suggest(
            mode=str(body.get("mode") or "weak"),
            topic_slug=body.get("topicSlug"),
            difficulty=body.get("difficulty"),
            solved_slugs=set(body.get("solvedSlugs") or []),
            exclude_slugs=[str(s) for s in (body.get("excludeSlugs") or [])],
            topic_stats=body.get("topicStats") or [],
        )
        h.send_json({"mode": "stateless", "suggestion": sug})
    except Exception as exc:
        h.send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)


def handle_manual_post(h: BaseVercelHandler) -> None:
    try:
        body = h.read_json()
    except Exception as exc:
        h.send_json({"error": f"Invalid JSON: {exc}"}, status=HTTPStatus.BAD_REQUEST)
        return

    if body.get("action") == "remove":
        h.send_json({"mode": "stateless", "removed": True})
        return

    raw_items: list[str] = []
    if body.get("titleSlug"):
        raw_items.append(str(body["titleSlug"]))
    if body.get("slugsText"):
        raw_items.extend(re.split(r"[\n,;]+", str(body["slugsText"])))

    added_items: list[dict[str, Any]] = []
    not_found: list[str] = []
    now = int(time.time())
    for raw in raw_items:
        slug = core.extract_slug(raw)
        if not slug:
            continue
        try:
            meta = leetcode_client.fetch_question_detail(slug)
        except leetcode_client.LeetCodeError:
            meta = None
        if not meta:
            not_found.append(slug)
            continue
        added_items.append(
            {
                "titleSlug": meta["titleSlug"],
                "title": meta["title"],
                "frontendId": str(meta.get("questionFrontendId") or ""),
                "difficulty": meta.get("difficulty") or "",
                "acRate": float(meta.get("acRate") or 0.0),
                "topicTags": meta.get("topicTags") or [],
                "solvedAt": now,
                "syncedAt": now,
                "source": "manual",
            }
        )
    h.send_json(
        {
            "mode": "stateless",
            "addedItems": added_items,
            "added": [x["title"] for x in added_items],
            "notFound": not_found,
        }
    )
