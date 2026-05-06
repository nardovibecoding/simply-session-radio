#!/usr/bin/env python3
"""Codex PreToolUse guard for /radio file claims."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


CODEX_HOME = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()
SCRIPTS_DIR = Path(
    os.environ.get("RADIO_SCRIPTS_DIR", str(CODEX_HOME / "skills" / "radio" / "scripts"))
).expanduser()
sys.path.insert(0, str(SCRIPTS_DIR))

import radio_claims  # noqa: E402


WATCHED_TOOLS = {"Edit", "Write", "NotebookEdit", "MultiEdit"}
TOOL_PATH_KEYS = {
    "Edit": ["file_path"],
    "Write": ["file_path"],
    "NotebookEdit": ["notebook_path"],
    "MultiEdit": ["file_path"],
}


def read_payload() -> dict:
    try:
        return json.load(sys.stdin)
    except Exception:
        return {}


def target_path(payload: dict) -> str:
    tool = payload.get("tool_name", "")
    tool_input = payload.get("tool_input") or {}
    for key in TOOL_PATH_KEYS.get(tool, ["file_path"]):
        value = tool_input.get(key)
        if value:
            return str(value)
    return ""


def block(reason: str) -> None:
    print(json.dumps({"decision": "block", "reason": reason}))


def claim_for_current_session(abs_path: Path, tool: str, own_sid: str, prior_claim: dict | None = None) -> None:
    name = os.environ.get("RADIO_NAME") or os.environ.get("BUS_NAME") or "codex"
    record = radio_claims.write_claim(abs_path, own_sid, name)
    event = "auto_claim_after_stale_sweep" if prior_claim else "auto_claim"
    fields = {
        "path": str(abs_path),
        "sha": record["sha"],
        "tool": tool,
    }
    if prior_claim:
        fields.update(
            {
                "prior_session_id": prior_claim.get("session_id"),
                "prior_owner_pid": prior_claim.get("owner_pid"),
            }
        )
    radio_claims.append_event(event, **fields)


def main() -> int:
    payload = read_payload()
    tool = payload.get("tool_name", "")
    if tool not in WATCHED_TOOLS:
        return 0

    raw_path = target_path(payload)
    if not raw_path:
        return 0

    if os.environ.get("RADIO_CLAIM_BYPASS") == "1":
        radio_claims.append_event("bypass", path=raw_path, tool=tool)
        print(f"[radio-claim] BYPASS active for {raw_path}", file=sys.stderr)
        return 0

    try:
        abs_path = radio_claims.clean_path(raw_path)
    except ValueError:
        return 0

    radio_claims.claims_dir().mkdir(parents=True, exist_ok=True)
    own_sid = radio_claims.owner_session_id(payload)
    claim_path = radio_claims.claim_file_for(abs_path)
    try:
        with radio_claims.claim_lock():
            claim = radio_claims.read_claim(claim_path)
            if not claim:
                claim_for_current_session(abs_path, tool, own_sid)
                return 0

            claim_sid = str(claim.get("session_id", ""))
            if claim_sid == own_sid:
                claim["updated_epoch"] = radio_claims.time.time()
                claim["ts"] = radio_claims.now_iso()
                claim_path.write_text(json.dumps(claim, separators=(",", ":")))
                radio_claims.append_event("auto_claim_refresh", path=str(abs_path), sha=radio_claims.path_sha(abs_path), tool=tool)
                return 0

            if not radio_claims.claim_is_live(claim):
                try:
                    claim_path.unlink(missing_ok=True)
                    radio_claims.append_event(
                        "stale_sweep",
                        path=str(abs_path),
                        sha=radio_claims.path_sha(abs_path),
                        prior_session_id=claim_sid,
                        prior_owner_pid=claim.get("owner_pid"),
                        tool=tool,
                    )
                    claim_for_current_session(abs_path, tool, own_sid, prior_claim=claim)
                    print(f"[radio-claim] swept stale claim and auto-claimed {abs_path}", file=sys.stderr)
                except OSError:
                    pass
                return 0
    except TimeoutError:
        # Do not block edits just because the coordination lock is temporarily busy.
        radio_claims.append_event("auto_claim_lock_timeout", path=str(abs_path), sha=radio_claims.path_sha(abs_path), tool=tool)
        return 0

    reason = (
        f"Path claimed by {claim.get('name', '?')} "
        f"(session {claim_sid}, pid {claim.get('owner_pid', '?')}) at {claim.get('ts', '?')}. "
        "Coordinate via /radio claim/release or set RADIO_CLAIM_BYPASS=1 for an emergency."
    )
    print(f"[radio-claim] BLOCKED {tool} on {abs_path}: {reason}", file=sys.stderr)
    radio_claims.append_event(
        "block",
        path=str(abs_path),
        sha=radio_claims.path_sha(abs_path),
        tool=tool,
        foreign_session_id=claim_sid,
        foreign_owner_pid=claim.get("owner_pid"),
        foreign_name=claim.get("name", "?"),
    )
    block(reason)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
