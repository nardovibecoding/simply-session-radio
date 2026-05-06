#!/usr/bin/env python3
"""Read-only event analyzer for Codex /radio coordination."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import radio_claims  # noqa: E402


def load_events(limit: int) -> list[dict[str, Any]]:
    target = radio_claims.events_file()
    if not target.exists():
        return []
    try:
        lines = target.read_text(errors="ignore").splitlines()
    except OSError:
        return []
    if limit > 0:
        lines = lines[-limit:]
    rows: list[dict[str, Any]] = []
    for line in lines:
        try:
            row = json.loads(line)
        except Exception:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def warn_pattern(event: dict[str, Any]) -> str:
    tool = str(event.get("tool") or "?")
    return f"{tool}:claimed-path"


def analyze(events: list[dict[str, Any]], min_promote: int) -> dict[str, Any]:
    kind_counts = Counter(str(event.get("kind") or "?") for event in events)
    warn_events = [event for event in events if event.get("kind") == "warn"]
    warn_by_pattern: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for event in warn_events:
        warn_by_pattern[warn_pattern(event)].append(event)

    patterns = []
    promotion_candidates = []
    for pattern, rows in sorted(warn_by_pattern.items()):
        paths = sorted({str(row.get("path") or "") for row in rows if row.get("path")})
        sessions = sorted({str(row.get("foreign_session_id") or "") for row in rows if row.get("foreign_session_id")})
        item = {
            "pattern": pattern,
            "warn_count": len(rows),
            "paths": paths,
            "foreign_sessions": sessions,
            "classification": "unreviewed",
            "reason": "warn-only events do not prove false_positive or real_collision without review/outcome evidence",
        }
        patterns.append(item)
        if len(rows) >= min_promote:
            promotion_candidates.append(
                {
                    "pattern": pattern,
                    "warn_count": len(rows),
                    "eligible": False,
                    "reason": "threshold met, but still requires human false-positive review before blocking",
                }
            )

    return {
        "ok": True,
        "events_file": str(radio_claims.events_file()),
        "event_count": len(events),
        "kind_counts": dict(sorted(kind_counts.items())),
        "warn_count": len(warn_events),
        "patterns": patterns,
        "promotion_candidates": promotion_candidates,
        "promotion_status": "insufficient_data" if not warn_events else "review_required",
        "claims_source_of_truth": str(radio_claims.claims_dir()),
        "events_disposable": True,
        "live_chat_or_mcp": "not_built",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=int(os.environ.get("RADIO_EVENTS_ANALYZE_LIMIT", "500")))
    parser.add_argument("--min-promote", type=int, default=int(os.environ.get("RADIO_EVENTS_MIN_PROMOTE", "5")))
    return parser


def main() -> int:
    args = build_parser().parse_args()
    print(json.dumps(analyze(load_events(args.limit), args.min_promote), separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
