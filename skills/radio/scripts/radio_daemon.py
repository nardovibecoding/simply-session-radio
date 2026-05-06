#!/usr/bin/env python3
"""Shared auto worker for Codex /radio.

The daemon is deliberately conservative. It keeps one Codex session registered,
polls file-backed inboxes, acknowledges handled messages, and auto-replies to
simple consensus proposals so cross-session coordination can progress without
manual inbox checks. One shared local worker is enough because the inbox store is
file-backed under ~/.nardo/radio/.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import radio_claims
import radio_inbox


SHARED_DAEMON_ID = "codex-user"
DEFAULT_INTERVAL = 20.0


def daemon_dir() -> Path:
    return Path(os.environ.get("RADIO_DAEMON_DIR", str(radio_claims.radio_root() / "daemons"))).expanduser()


def log_dir() -> Path:
    return Path(os.environ.get("RADIO_LOG_DIR", str(radio_claims.radio_root() / "logs"))).expanduser()


def _safe_sid(sid: str) -> str:
    return sid.replace("/", "_").replace(":", "_")


def pid_file(sid: str | None = None) -> Path:
    return daemon_dir() / f"{_safe_sid(sid or SHARED_DAEMON_ID)}.pid"


def state_file(sid: str | None = None) -> Path:
    return daemon_dir() / f"{_safe_sid(sid or SHARED_DAEMON_ID)}.state.json"


def lock_dir() -> Path:
    return daemon_dir() / f"{SHARED_DAEMON_ID}.lock"


@contextmanager
def daemon_lock(timeout_s: float = 3.0):
    daemon_dir().mkdir(parents=True, exist_ok=True)
    lock = lock_dir()
    deadline = time.time() + timeout_s
    while True:
        try:
            lock.mkdir()
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > 30:
                    lock.rmdir()
                    continue
            except FileNotFoundError:
                continue
            except OSError:
                pass
            if time.time() >= deadline:
                raise TimeoutError("daemon_lock_timeout")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            lock.rmdir()
        except OSError:
            pass


@contextmanager
def session_context(sid: str):
    old = os.environ.get("RADIO_FORCE_SID")
    os.environ["RADIO_FORCE_SID"] = sid
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("RADIO_FORCE_SID", None)
        else:
            os.environ["RADIO_FORCE_SID"] = old


def emit(data: dict[str, Any], code: int = 0) -> int:
    print(json.dumps(data, separators=(",", ":")))
    return code


def _write_state(**fields: Any) -> None:
    owner_pid = radio_claims.codex_ancestor_pid()
    target = state_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "schema_version": 1,
        "session_id": SHARED_DAEMON_ID,
        "alias": os.environ.get("RADIO_NAME") or os.environ.get("BUS_NAME") or "codex",
        "daemon_pid": os.getpid(),
        "owner_pid": owner_pid if owner_pid > 1 else None,
        "ts": radio_claims.now_iso(),
        "epoch": time.time(),
        **fields,
    }
    target.write_text(json.dumps(row, separators=(",", ":")))


def _register_session(alias: str | None = None) -> None:
    epoch = time.time()
    owner_pid = radio_claims.codex_ancestor_pid()
    row = {
        "schema_version": 1,
        "session_id": radio_claims.owner_session_id(),
        "alias": alias or os.environ.get("RADIO_NAME") or os.environ.get("BUS_NAME") or "codex",
        "runtime": "codex",
        "host": socket.gethostname().split(".")[0],
        "owner_pid": owner_pid if owner_pid > 1 else None,
        "cwd": os.getcwd(),
        "created_epoch": epoch,
        "updated_epoch": epoch,
        "ts": radio_claims.now_iso(),
    }
    with radio_inbox.inbox_lock():
        radio_inbox._append_jsonl(radio_inbox.sessions_file(), row)
    radio_claims.append_event("session_register", target_session_id=row["session_id"])


def _ack_message(message_id: str) -> None:
    sid = radio_claims.owner_session_id()
    row = {
        "message_id": message_id,
        "session_id": sid,
        "acked_epoch": time.time(),
        "ts": radio_claims.now_iso(),
        "by": "radio_daemon",
    }
    with radio_inbox.inbox_lock():
        radio_inbox._append_jsonl(radio_inbox._ack_path(sid), row)
    radio_claims.append_event("daemon_message_ack", message_id=message_id, target_session_id=sid)


def _handled_ids() -> set[str]:
    return radio_inbox._acked_ids(radio_claims.owner_session_id())


def _unread_messages(limit: int = 100) -> list[dict[str, Any]]:
    sid = radio_claims.owner_session_id()
    messages = radio_inbox._load_jsonl(radio_inbox._inbox_path(sid))
    acked = _handled_ids()
    return [row for row in messages[-limit:] if str(row.get("id")) not in acked]


def _known_live_sessions() -> list[str]:
    rows = radio_inbox._sessions_latest(include_dead=False)
    return [str(row.get("session_id")) for row in rows if row.get("session_id")]


def _reply_consensus(message: dict[str, Any], status: str, body: str) -> None:
    args = argparse.Namespace(
        thread_id=str(message.get("thread_id") or ""),
        status=status,
        message=body,
    )
    with contextlib.redirect_stdout(io.StringIO()):
        radio_inbox.cmd_consensus_reply(args)


def _consensus_goal(message: dict[str, Any]) -> str:
    body = str(message.get("body") or "")
    for line in body.splitlines():
        if line.lower().startswith("goal:"):
            return line.split(":", 1)[1].strip()
    return body


def _auto_verdict(message: dict[str, Any]) -> tuple[str, str]:
    goal = _consensus_goal(message)
    low = goal.lower()
    if any(word in low for word in ("delete", "force-release", "bypass", "credential", "secret")):
        return "blocked", "Blocked for manual review: risky consensus proposal."
    if "file" in low and any(word in low for word in ("owner", "ownership", "claim", "release")):
        return "agree", "Agreed: respect live radio claims and record ownership before edits."
    if any(word in low for word in ("routing", "behavior", "rule", "inbox", "radio")):
        return "agree", "Agreed: follow the proposed radio behavior rule."
    return "counter", "Needs manual Codex review before this session can agree."


def process_once(auto_ack: bool = True, auto_consensus: bool = True) -> dict[str, Any]:
    messages = _unread_messages()
    handled: list[str] = []
    replies: list[dict[str, str]] = []
    for message in messages:
        msg_id = str(message.get("id") or "")
        kind = str(message.get("kind") or "message")
        if auto_consensus and kind == "consensus_proposal":
            status, body = _auto_verdict(message)
            _reply_consensus(message, status, body)
            replies.append({"thread_id": str(message.get("thread_id") or ""), "status": status})
            if msg_id:
                _ack_message(msg_id)
                handled.append(msg_id)
        elif kind.startswith("consensus_"):
            radio_claims.append_event("daemon_consensus_seen", message_id=msg_id, kind=kind)
            if msg_id:
                _ack_message(msg_id)
                handled.append(msg_id)
        elif auto_ack and kind == "message":
            radio_claims.append_event("daemon_message_seen", message_id=msg_id)
            if msg_id:
                _ack_message(msg_id)
                handled.append(msg_id)
        else:
            radio_claims.append_event("daemon_message_pending", message_id=msg_id, kind=kind)
    _write_state(status="ok", unread=len(messages), handled=len(handled), replies=len(replies))
    return {"ok": True, "unread": len(messages), "handled": handled, "replies": replies}


def process_all_sessions(auto_ack: bool = True, auto_consensus: bool = True) -> dict[str, Any]:
    sessions = _known_live_sessions()
    handled: list[str] = []
    replies: list[dict[str, str]] = []
    totals: dict[str, Any] = {"ok": True, "sessions": len(sessions), "unread": 0, "handled": handled, "replies": replies}
    for sid in sessions:
        with session_context(sid):
            result = process_once(auto_ack=auto_ack, auto_consensus=auto_consensus)
        totals["unread"] += int(result.get("unread") or 0)
        handled.extend(result.get("handled") or [])
        replies.extend(result.get("replies") or [])
    _write_state(
        status="ok",
        sessions=totals["sessions"],
        unread=totals["unread"],
        handled=len(handled),
        replies=len(replies),
    )
    return totals


def cmd_run(args: argparse.Namespace) -> int:
    target_pid = radio_claims.codex_ancestor_pid()
    daemon_dir().mkdir(parents=True, exist_ok=True)
    pid_file().write_text(str(os.getpid()))
    radio_claims.append_event("daemon_start", daemon_pid=os.getpid(), scope="user")
    try:
        while True:
            if args.stop_with_owner and target_pid > 1 and not radio_claims.pid_alive(target_pid):
                radio_claims.append_event("daemon_owner_dead", owner_pid=target_pid)
                _write_state(status="owner_dead")
                break
            process_all_sessions(auto_ack=args.auto_ack, auto_consensus=args.auto_consensus)
            time.sleep(args.interval)
    finally:
        try:
            if pid_file().read_text().strip() == str(os.getpid()):
                pid_file().unlink()
        except OSError:
            pass
        radio_claims.append_event("daemon_stop", daemon_pid=os.getpid())
    return 0


def cmd_once(args: argparse.Namespace) -> int:
    return emit(process_all_sessions(auto_ack=args.auto_ack, auto_consensus=args.auto_consensus))


def cmd_start(args: argparse.Namespace) -> int:
    sid = radio_claims.owner_session_id()
    _register_session(args.name)
    existing = pid_file()
    try:
        lock = daemon_lock()
        lock.__enter__()
    except TimeoutError as exc:
        return emit({"ok": False, "reason": str(exc)}, 1)
    try:
        if existing.exists():
            try:
                old_pid = int(existing.read_text().strip())
            except ValueError:
                old_pid = 0
            if old_pid and radio_claims.pid_alive(old_pid):
                return emit({
                    "ok": True,
                    "already_running": True,
                    "pid": old_pid,
                    "session_id": sid,
                    "scope": "user",
                })
            existing.unlink(missing_ok=True)

        daemon_dir().mkdir(parents=True, exist_ok=True)
        log_dir().mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env.pop("RADIO_FORCE_SID", None)
        owner_pid = radio_claims.codex_ancestor_pid()
        if owner_pid > 1:
            env["RADIO_FORCE_PID"] = str(owner_pid)
        if args.name:
            env["RADIO_NAME"] = args.name
        log_path = log_dir() / f"radio-daemon-{SHARED_DAEMON_ID}.log"
        with log_path.open("a") as log:
            proc = subprocess.Popen(
                [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "run",
                    "--interval",
                    str(args.interval),
                    "--no-stop-with-owner",
                    *(["--name", args.name] if args.name else []),
                ],
                stdout=log,
                stderr=log,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                env=env,
            )
        existing.write_text(str(proc.pid))
        radio_claims.append_event("daemon_spawn", daemon_pid=proc.pid, scope="user")
        return emit({
            "ok": True,
            "started": True,
            "pid": proc.pid,
            "session_id": sid,
            "scope": "user",
            "log": str(log_path),
        })
    finally:
        lock.__exit__(None, None, None)


def cmd_stop(args: argparse.Namespace) -> int:
    target = pid_file()
    if not target.exists():
        return emit({"ok": True, "stopped": False, "reason": "not_running"})
    try:
        pid = int(target.read_text().strip())
    except ValueError:
        target.unlink(missing_ok=True)
        return emit({"ok": True, "stopped": False, "reason": "bad_pid_file"})
    if radio_claims.pid_alive(pid):
        os.kill(pid, 15)
        for _ in range(20):
            if not radio_claims.pid_alive(pid):
                break
            time.sleep(0.05)
    target.unlink(missing_ok=True)
    radio_claims.append_event("daemon_stop_request", daemon_pid=pid)
    return emit({"ok": True, "stopped": True, "pid": pid})


def cmd_status(args: argparse.Namespace) -> int:
    target = pid_file()
    pid = 0
    if target.exists():
        try:
            pid = int(target.read_text().strip())
        except ValueError:
            pid = 0
    state: dict[str, Any] = {}
    if state_file().exists():
        try:
            state = json.loads(state_file().read_text())
        except Exception:
            state = {}
    return emit({"ok": True, "running": bool(pid and radio_claims.pid_alive(pid)), "pid": pid, "scope": "user", "state": state})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--name", default=None)
        p.add_argument("--auto-ack", action=argparse.BooleanOptionalAction, default=True)
        p.add_argument("--auto-consensus", action=argparse.BooleanOptionalAction, default=True)

    start = sub.add_parser("start")
    start.add_argument("--name", default=None)
    start.add_argument("--interval", type=float, default=DEFAULT_INTERVAL)
    start.set_defaults(func=cmd_start)

    run = sub.add_parser("run")
    common(run)
    run.add_argument("--interval", type=float, default=DEFAULT_INTERVAL)
    run.add_argument("--stop-with-owner", action=argparse.BooleanOptionalAction, default=True)
    run.set_defaults(func=cmd_run)

    once = sub.add_parser("once")
    common(once)
    once.set_defaults(func=cmd_once)

    stop = sub.add_parser("stop")
    stop.set_defaults(func=cmd_stop)

    status = sub.add_parser("status")
    status.set_defaults(func=cmd_status)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
