"""LeetSync web server and background auto-sync daemon."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

import db
import leetcode_client
import sync

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "public")

_STOP_EVENT = threading.Event()


def _extract_slug(raw: str) -> str:
    text = raw.strip().lower()
    m = re.search(r"leetcode\.com/problems/([a-z0-9-]+)", text)
    if m:
        return m.group(1)
    return re.sub(r"[^a-z0-9-]", "-", text).strip("-")


def _background_sync_worker() -> None:
    """Continuously poll LeetCode at the configured interval."""
    # Seed catalog in background on first startup if empty
    try:
        state = db.get_dashboard_state()
        if state["cachedProblemsCount"] < 100:
            sync.seed_initial_catalog()
    except Exception:
        pass

    last_run = 0.0
    while not _STOP_EVENT.is_set():
        try:
            settings = db.get_settings()
            username = settings["username"].strip()
            interval = max(15, min(3600, int(settings["poll_interval_sec"] or 30)))
            now = time.monotonic()
            if username and (now - last_run >= interval):
                sync.run_sync()
                last_run = time.monotonic()
        except Exception:
            last_run = time.monotonic()
        _STOP_EVENT.wait(2.0)


class LeetSyncHandler(BaseHTTPRequestHandler):
    """Serve static frontend assets and JSON API endpoints."""

    server_version = "LeetSync/1.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Keep terminal output clean and readable
        pass

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > 1_000_000:
            raise ValueError("Request payload too large")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Expected JSON object")
        return data

    def _serve_static(self, rel_path: str) -> None:
        safe_path = os.path.normpath(rel_path).lstrip("/")
        if safe_path in ("", "."):
            safe_path = "index.html"
        full_path = os.path.abspath(os.path.join(STATIC_DIR, safe_path))
        if not full_path.startswith(os.path.abspath(STATIC_DIR) + os.sep) and full_path != os.path.abspath(os.path.join(STATIC_DIR, "index.html")):
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        if not os.path.isfile(full_path):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        mime, _ = mimetypes.guess_type(full_path)
        with open(full_path, "rb") as fh:
            data = fh.read()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/state":
            state = db.get_dashboard_state()
            state["mode"] = "local"
            self._send_json(state)
            return

        if path == "/api/topics":
            state = db.get_dashboard_state()
            by_slug: dict[str, dict[str, Any]] = {}
            for slug, name in sync.CORE_TOPIC_LABELS.items():
                by_slug[slug] = {
                    "tagSlug": slug,
                    "tagName": name,
                    "problemsSolved": 0,
                }
            for item in state["topicStats"]:
                by_slug[item["tagSlug"]] = {
                    "tagSlug": item["tagSlug"],
                    "tagName": item["tagName"],
                    "problemsSolved": item["problemsSolved"],
                }
            topics = sorted(by_slug.values(), key=lambda t: t["tagName"].lower())
            self._send_json({"topics": topics})
            return

        if path == "/api/problems/search":
            qs = parse_qs(parsed.query)
            q = (qs.get("q") or [""])[0].strip()
            results = db.search_cached_problems(query=q, limit=25)
            solved = db.get_solved_slugs()
            for item in results:
                item["solved"] = item["titleSlug"] in solved
            self._send_json({"problems": results})
            return

        if path.startswith("/api/"):
            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
            return

        self._serve_static(path)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json_body()
        except Exception as exc:
            self._send_json({"error": f"Invalid JSON: {exc}"}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/settings":
            self._handle_save_settings(body)
            return

        if path == "/api/sync":
            force_backfill = bool(body.get("forceBackfill"))
            res = sync.run_sync(force_backfill=force_backfill)
            self._send_json({"sync": res, "state": db.get_dashboard_state()})
            return

        if path == "/api/suggest":
            mode = str(body.get("mode") or "weak")
            topic_slug = body.get("topicSlug")
            difficulty = body.get("difficulty")
            exclude_slugs = body.get("excludeSlugs") or []
            try:
                suggestion = sync.suggest_problem(
                    mode=mode,
                    topic_slug=str(topic_slug) if topic_slug else None,
                    difficulty=str(difficulty) if difficulty else None,
                    exclude_slugs=[str(s) for s in exclude_slugs],
                )
                self._send_json({"suggestion": suggestion, "state": db.get_dashboard_state()})
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/solved/manual":
            self._handle_manual_solved(body)
            return

        self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

    def _handle_save_settings(self, body: dict[str, Any]) -> None:
        current = db.get_settings()
        username = str(body.get("username") if "username" in body else current["username"]).strip()
        if not username:
            self._send_json({"error": "LeetCode username is required."}, status=HTTPStatus.BAD_REQUEST)
            return

        try:
            poll_interval = int(body.get("pollIntervalSec", current["poll_interval_sec"] or 30))
        except (ValueError, TypeError):
            poll_interval = 30
        poll_interval = max(15, min(3600, poll_interval))

        diff_pref = str(body.get("difficultyPref", current["difficulty_pref"] or "ALL")).upper()
        if diff_pref not in {"ALL", "EASY", "MEDIUM", "HARD"}:
            diff_pref = "ALL"

        updates = {
            "username": username,
            "poll_interval_sec": str(poll_interval),
            "difficulty_pref": diff_pref,
        }
        if body.get("clearCookie"):
            updates["session_cookie"] = ""
        elif isinstance(body.get("sessionCookie"), str) and body["sessionCookie"].strip():
            updates["session_cookie"] = body["sessionCookie"].strip()

        switched_user = current["username"].strip().lower() != username.lower()
        if switched_user and current["username"].strip():
            db.reset_user_data()

        db.update_settings(updates)
        sync_res = sync.run_sync(force_backfill=bool(updates.get("session_cookie")))
        if not sync_res.get("ok") and switched_user:
            # Revert username if validation failed on new handle
            db.update_settings({"username": current["username"]})
            self._send_json(
                {"error": sync_res.get("error") or "Failed to verify LeetCode username."},
                status=HTTPStatus.BAD_REQUEST,
            )
            return

        self._send_json({"sync": sync_res, "state": db.get_dashboard_state()})

    def _handle_manual_solved(self, body: dict[str, Any]) -> None:
        action = str(body.get("action") or "add")
        if action == "remove":
            slug = _extract_slug(str(body.get("titleSlug") or ""))
            removed = db.delete_solved_problem(slug)
            if removed:
                db.add_sync_event("manual", f"Removed {slug} from local solved tracker", slug)
            self._send_json({"removed": removed, "state": db.get_dashboard_state()})
            return

        raw_items: list[str] = []
        if body.get("titleSlug"):
            raw_items.append(str(body["titleSlug"]))
        if body.get("slugsText"):
            raw_items.extend(re.split(r"[\n,;]+", str(body["slugsText"])))

        added_items: list[str] = []
        errors: list[str] = []
        for raw in raw_items:
            slug = _extract_slug(raw)
            if not slug:
                continue
            try:
                meta = sync.ensure_problem_metadata(slug)
                if not meta:
                    errors.append(slug)
                    continue
                is_new = db.upsert_solved_problem(
                    title_slug=meta["titleSlug"],
                    title=meta["title"],
                    frontend_id=meta.get("frontendId") or "",
                    difficulty=meta.get("difficulty") or "",
                    topic_tags=meta.get("topicTags") or [],
                    source="manual",
                )
                db.mark_active_suggestion_completed(meta["titleSlug"])
                if is_new:
                    added_items.append(meta["title"])
                    db.add_sync_event(
                        "manual", f"Marked as solved: {meta['title']}", meta["titleSlug"]
                    )
            except leetcode_client.LeetCodeError:
                errors.append(slug)

        self._send_json(
            {
                "added": added_items,
                "notFound": errors,
                "state": db.get_dashboard_state(),
            }
        )


def run_server(host: str = "127.0.0.1", port: int = 8765) -> None:
    db.init_db()
    worker = threading.Thread(target=_background_sync_worker, daemon=True)
    worker.start()
    server = ThreadingHTTPServer((host, port), LeetSyncHandler)
    print(f"LeetSync running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down LeetSync...")
    finally:
        _STOP_EVENT.set()
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Start LeetSync web app & auto-sync daemon")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    run_server(host=args.host, port=args.port)
