#!/usr/bin/env python3
"""Warn-only detector for Bash/apply_patch writes against claimed paths."""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path


CODEX_HOME = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()
SCRIPTS_DIR = Path(
    os.environ.get("RADIO_SCRIPTS_DIR", str(CODEX_HOME / "skills" / "radio" / "scripts"))
).expanduser()
sys.path.insert(0, str(SCRIPTS_DIR))

import radio_claims  # noqa: E402


PATCH_FILE_RE = re.compile(r"^\*\*\* (?:Update|Add|Delete) File: (.+)$", re.MULTILINE)
REDIRECT_RE = re.compile(r"(?:^|[\s;|&])(?:cat|printf|echo)\b[^;\n]*(?:>|>>)\s*([^\s;&|]+)")
PY_OPEN_RE = re.compile(r"open\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"][^'\"]*[wax+][^'\"]*['\"]")


def read_payload() -> dict:
    try:
        return json.load(sys.stdin)
    except Exception:
        return {}


def _shlex(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return []


def _strip_token(token: str) -> str:
    return token.strip().strip("'\"")


def bash_targets(command: str) -> list[str]:
    targets: list[str] = []

    for match in REDIRECT_RE.finditer(command):
        targets.append(_strip_token(match.group(1)))
    for match in PY_OPEN_RE.finditer(command):
        targets.append(_strip_token(match.group(1)))

    parts = _shlex(command)
    for i, part in enumerate(parts):
        base = Path(part).name
        if base == "tee":
            for candidate in parts[i + 1 :]:
                if candidate.startswith("-"):
                    continue
                targets.append(candidate)
        elif base == "mv" and len(parts) > i + 2:
            targets.append(parts[-1])
        elif base == "cp" and len(parts) > i + 2:
            targets.append(parts[-1])
        elif base in {"sed", "perl"} and any(p == "-i" or p.startswith("-i") for p in parts[i + 1 :]):
            for candidate in reversed(parts[i + 1 :]):
                if candidate.startswith("-"):
                    continue
                targets.append(candidate)
                break

    return targets


def patch_targets(text: str) -> list[str]:
    return [_strip_token(match.group(1)) for match in PATCH_FILE_RE.finditer(text)]


def payload_targets(payload: dict) -> list[str]:
    tool = str(payload.get("tool_name", ""))
    tool_input = payload.get("tool_input") or {}
    if tool == "Bash":
        command = str(tool_input.get("command") or tool_input.get("cmd") or "")
        return bash_targets(command)
    if tool in {"apply_patch", "ApplyPatch", "functions.apply_patch"}:
        patch = str(tool_input.get("patch") or tool_input.get("input") or tool_input.get("text") or "")
        return patch_targets(patch)
    return []


def live_foreign_claim(path: Path, own_sid: str) -> dict | None:
    claim = radio_claims.read_claim(radio_claims.claim_file_for(path))
    if not claim:
        return None
    if str(claim.get("session_id", "")) == own_sid:
        return None
    if not radio_claims.claim_is_live(claim):
        return None
    return claim


def main() -> int:
    payload = read_payload()
    if not radio_claims.claims_dir().is_dir():
        return 0

    own_sid = radio_claims.owner_session_id(payload)
    warnings = []
    seen: set[str] = set()
    for raw in payload_targets(payload):
        try:
            path = radio_claims.clean_path(raw)
        except ValueError:
            continue
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        claim = live_foreign_claim(path, own_sid)
        if not claim:
            continue
        warning = (
            f"Radio warn-only: command may write claimed path {path} "
            f"(claimed by {claim.get('name', '?')} session {claim.get('session_id', '?')})."
        )
        warnings.append(warning)
        radio_claims.append_event(
            "warn",
            path=str(path),
            sha=radio_claims.path_sha(path),
            tool=payload.get("tool_name", ""),
            foreign_session_id=claim.get("session_id"),
            foreign_owner_pid=claim.get("owner_pid"),
            foreign_name=claim.get("name", "?"),
        )

    if warnings:
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "additionalContext": "\n".join(warnings),
                    }
                }
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
