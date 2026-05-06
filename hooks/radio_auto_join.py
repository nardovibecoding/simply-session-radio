#!/usr/bin/env python3
"""Codex hook: auto-join /radio for new tabs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


CODEX_HOME = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()
RADIO_DAEMON = Path(
    os.environ.get("RADIO_DAEMON", str(CODEX_HOME / "skills" / "radio" / "scripts" / "radio_daemon.py"))
).expanduser()
LOG_PATH = Path(
    os.environ.get("RADIO_AUTO_JOIN_LOG", str(Path.home() / ".nardo" / "radio" / "logs" / "radio-auto-join-hook.log"))
).expanduser()


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        payload = {}
    if payload.get("hook_event_name") not in {None, "", "SessionStart", "UserPromptSubmit"}:
        print("{}")
        return 0
    if not RADIO_DAEMON.exists():
        print("{}")
        return 0

    env = os.environ.copy()
    env.setdefault("RADIO_NAME", "codex-auto")
    session_id = str(payload.get("session_id") or "").strip()
    if session_id:
        env["RADIO_FORCE_SID"] = session_id
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a") as log:
            subprocess.Popen(
                [
                    sys.executable,
                    str(RADIO_DAEMON),
                    "start",
                    "--name",
                    env["RADIO_NAME"],
                    "--interval",
                    "20",
                ],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
                env=env,
            )
    except OSError:
        pass
    print("{}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
