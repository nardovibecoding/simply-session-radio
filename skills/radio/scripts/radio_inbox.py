#!/usr/bin/env python3
"""File-backed Codex-to-Codex inbox for /radio.

This is deliberately local and durable. It does not depend on Claude Channels.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import radio_claims


def sessions_file() -> Path:
    return Path(
        os.environ.get("RADIO_SESSIONS_FILE", str(radio_claims.radio_root() / "sessions.jsonl"))
    ).expanduser()


def inbox_dir() -> Path:
    return Path(os.environ.get("RADIO_INBOX_DIR", str(radio_claims.radio_root() / "inbox"))).expanduser()


def ack_dir() -> Path:
    return Path(os.environ.get("RADIO_ACK_DIR", str(radio_claims.radio_root() / "acks"))).expanduser()


def consensus_file() -> Path:
    return Path(
        os.environ.get("RADIO_CONSENSUS_FILE", str(radio_claims.radio_root() / "consensus.jsonl"))
    ).expanduser()


def inbox_lock_dir() -> Path:
    return Path(
        os.environ.get("RADIO_INBOX_LOCK", str(radio_claims.radio_root() / "inbox.lock"))
    ).expanduser()


@contextmanager
def inbox_lock(timeout_s: float = 5.0):
    radio_claims.radio_root().mkdir(parents=True, exist_ok=True)
    lock = inbox_lock_dir()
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
                raise TimeoutError("lock_timeout")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            lock.rmdir()
        except OSError:
            pass


def emit(data: dict[str, Any], code: int = 0) -> int:
    print(json.dumps(data, separators=(",", ":")))
    return code


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(errors="ignore").splitlines():
        try:
            row = json.loads(line)
        except Exception:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:
        fh.write(json.dumps(row, separators=(",", ":")) + "\n")


def _session_alias() -> str:
    return (
        os.environ.get("RADIO_NAME")
        or os.environ.get("BUS_NAME")
        or os.environ.get("USER")
        or "codex"
    )


def _session_id() -> str:
    return radio_claims.owner_session_id()


def _inbox_path(session_id: str) -> Path:
    safe = session_id.replace("/", "_").replace(":", "_")
    return inbox_dir() / f"{safe}.jsonl"


def _ack_path(session_id: str) -> Path:
    safe = session_id.replace("/", "_").replace(":", "_")
    return ack_dir() / f"{safe}.jsonl"


def _alive(row: dict[str, Any]) -> bool:
    pid = row.get("owner_pid")
    if pid not in (None, ""):
        try:
            pid_int = int(pid)
        except (TypeError, ValueError):
            pid_int = 0
        if pid_int > 1:
            return radio_claims.pid_alive(pid_int)
    ttl = int(os.environ.get("RADIO_SESSION_TTL_S", "43200"))
    try:
        seen = float(row.get("updated_epoch") or row.get("created_epoch") or 0)
    except (TypeError, ValueError):
        seen = 0
    return bool(seen and time.time() - seen <= ttl)


def _sessions_latest(include_dead: bool = False) -> list[dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for row in _load_jsonl(sessions_file()):
        sid = str(row.get("session_id") or "")
        if sid:
            latest[sid] = row
    rows = list(latest.values())
    for row in rows:
        row["live"] = _alive(row)
    if not include_dead:
        rows = [row for row in rows if row["live"]]
    return sorted(rows, key=lambda r: str(r.get("alias") or r.get("session_id")))


def _resolve_session(target: str) -> str | None:
    rows = _sessions_latest(include_dead=True)
    live = [row for row in rows if row.get("live")]
    candidates = live or rows
    target_norm = target.lower().strip()
    if target_norm in {"other", "the-other-session", "other-session", "the-other"}:
        own = _session_id()
        others = [row for row in live if str(row.get("session_id")) != own]
        if len(others) == 1:
            return str(others[0].get("session_id"))
        return None
    for row in candidates:
        if target in {str(row.get("session_id")), str(row.get("alias"))}:
            return str(row.get("session_id"))
    matches = [
        str(row.get("session_id"))
        for row in candidates
        if target and target.lower() in str(row.get("alias", "")).lower()
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def cmd_register(args: argparse.Namespace) -> int:
    epoch = time.time()
    row = {
        "schema_version": 1,
        "session_id": _session_id(),
        "alias": args.name or _session_alias(),
        "runtime": "codex",
        "host": socket.gethostname().split(".")[0],
        "owner_pid": radio_claims.codex_ancestor_pid(),
        "cwd": os.getcwd(),
        "created_epoch": epoch,
        "updated_epoch": epoch,
        "ts": radio_claims.now_iso(),
    }
    try:
        with inbox_lock():
            _append_jsonl(sessions_file(), row)
    except TimeoutError as exc:
        return emit({"ok": False, "reason": str(exc)}, 1)
    radio_claims.append_event("session_register", target_session_id=row["session_id"])
    return emit({"ok": True, "session": row})


def cmd_sessions(args: argparse.Namespace) -> int:
    return emit({"ok": True, "sessions": _sessions_latest(include_dead=args.all)})


def _message_row(
    to_sid: str,
    body: str,
    topic: str = "",
    priority: str = "normal",
    kind: str = "message",
    thread_id: str = "",
    reply_to: str = "",
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "id": uuid.uuid4().hex,
        "ts": radio_claims.now_iso(),
        "epoch": time.time(),
        "from_session_id": _session_id(),
        "from_alias": _session_alias(),
        "to_session_id": to_sid,
        "kind": kind,
        "thread_id": thread_id,
        "reply_to": reply_to,
        "topic": topic,
        "priority": priority,
        "body": body,
        "acked": False,
    }


def cmd_tell(args: argparse.Namespace) -> int:
    to_sid = _resolve_session(args.target)
    if not to_sid:
        return emit({"ok": False, "reason": "unknown_session", "target": args.target}, 1)
    row = _message_row(to_sid, args.message, args.topic, args.priority)
    try:
        with inbox_lock():
            _append_jsonl(_inbox_path(to_sid), row)
    except TimeoutError as exc:
        return emit({"ok": False, "reason": str(exc)}, 1)
    radio_claims.append_event("message_send", message_id=row["id"], to_session_id=to_sid)
    return emit({"ok": True, "message": row})


def cmd_broadcast(args: argparse.Namespace) -> int:
    own = _session_id()
    targets = [
        str(row["session_id"])
        for row in _sessions_latest(include_dead=False)
        if str(row.get("session_id")) != own
    ]
    sent: list[str] = []
    try:
        with inbox_lock():
            for to_sid in targets:
                row = _message_row(to_sid, args.message, args.topic, args.priority)
                _append_jsonl(_inbox_path(to_sid), row)
                sent.append(row["id"])
    except TimeoutError as exc:
        return emit({"ok": False, "reason": str(exc)}, 1)
    radio_claims.append_event("message_broadcast", count=len(sent))
    return emit({"ok": True, "sent": sent, "target_count": len(targets)})


def _acked_ids(session_id: str) -> set[str]:
    return {str(row.get("message_id")) for row in _load_jsonl(_ack_path(session_id))}


def cmd_inbox(args: argparse.Namespace) -> int:
    sid = _session_id()
    messages = _load_jsonl(_inbox_path(sid))
    acked = _acked_ids(sid)
    if not args.all:
        messages = [row for row in messages if str(row.get("id")) not in acked]
    messages = messages[-args.limit :]
    return emit({"ok": True, "session_id": sid, "messages": messages})


def cmd_ack(args: argparse.Namespace) -> int:
    sid = _session_id()
    messages = _load_jsonl(_inbox_path(sid))
    ids = {str(row.get("id")) for row in messages}
    if args.message_id not in ids:
        return emit({"ok": False, "reason": "message_not_found"}, 1)
    row = {
        "message_id": args.message_id,
        "session_id": sid,
        "acked_epoch": time.time(),
        "ts": radio_claims.now_iso(),
    }
    try:
        with inbox_lock():
            _append_jsonl(_ack_path(sid), row)
    except TimeoutError as exc:
        return emit({"ok": False, "reason": str(exc)}, 1)
    radio_claims.append_event("message_ack", message_id=args.message_id)
    return emit({"ok": True, "acked": args.message_id})


def _all_messages_for_thread(thread_id: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not inbox_dir().exists():
        return rows
    for path in inbox_dir().glob("*.jsonl"):
        for row in _load_jsonl(path):
            if str(row.get("thread_id")) == thread_id:
                rows.append(row)
    return sorted(rows, key=lambda row: float(row.get("epoch") or 0))


def _latest_consensus(thread_id: str) -> dict[str, Any] | None:
    rows = [
        row for row in _load_jsonl(consensus_file())
        if str(row.get("thread_id")) == thread_id
    ]
    return rows[-1] if rows else None


def _consensus_record(
    thread_id: str,
    status: str,
    goal: str,
    behavior_rule: str,
    participants: list[str],
    reason: str = "",
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "id": uuid.uuid4().hex,
        "thread_id": thread_id,
        "status": status,
        "goal": goal,
        "behavior_rule": behavior_rule,
        "participants": participants,
        "reason": reason,
        "created_epoch": time.time(),
        "ts": radio_claims.now_iso(),
    }


def _infer_behavior_rule(goal: str) -> str:
    low = goal.lower()
    if "file" in low and ("owner" in low or "ownership" in low or "claim" in low):
        return (
            "Before editing files in this topic, run /radio claims, respect live "
            "foreign claims, and record agreed ownership in radio consensus."
        )
    return f"Future Codex sessions should follow this agreed decision: {goal}"


def cmd_consensus(args: argparse.Namespace) -> int:
    to_sid = _resolve_session(args.target)
    if not to_sid:
        return emit({"ok": False, "reason": "unknown_session", "target": args.target}, 1)
    thread_id = uuid.uuid4().hex
    body = (
        "Consensus proposal\n"
        f"Goal: {args.goal}\n"
        "Reply with: agree, disagree, blocked, or counterproposal."
    )
    row = _message_row(
        to_sid,
        body,
        topic=args.topic or "consensus",
        priority=args.priority,
        kind="consensus_proposal",
        thread_id=thread_id,
    )
    record = _consensus_record(
        thread_id=thread_id,
        status="proposed",
        goal=args.goal,
        behavior_rule=_infer_behavior_rule(args.goal),
        participants=[_session_id(), to_sid],
    )
    try:
        with inbox_lock():
            _append_jsonl(_inbox_path(to_sid), row)
            _append_jsonl(consensus_file(), record)
    except TimeoutError as exc:
        return emit({"ok": False, "reason": str(exc)}, 1)
    radio_claims.append_event("consensus_proposed", thread_id=thread_id, to_session_id=to_sid)
    return emit({"ok": True, "thread_id": thread_id, "message": row, "consensus": record})


def cmd_consensus_reply(args: argparse.Namespace) -> int:
    messages = _all_messages_for_thread(args.thread_id)
    if not messages:
        return emit({"ok": False, "reason": "thread_not_found"}, 1)
    latest = messages[-1]
    to_sid = str(latest.get("from_session_id"))
    status = args.status.lower().strip()
    if status not in {"agree", "disagree", "blocked", "counter"}:
        return emit({"ok": False, "reason": "bad_status"}, 1)

    row = _message_row(
        to_sid,
        args.message or status,
        topic=str(latest.get("topic") or "consensus"),
        priority=str(latest.get("priority") or "normal"),
        kind=f"consensus_{status}",
        thread_id=args.thread_id,
        reply_to=str(latest.get("id") or ""),
    )
    current = _latest_consensus(args.thread_id) or {}
    final_status = {
        "agree": "agreed",
        "disagree": "disagreed",
        "blocked": "blocked",
        "counter": "countered",
    }[status]
    participants = list(dict.fromkeys([
        *[str(x) for x in current.get("participants", [])],
        _session_id(),
        to_sid,
    ]))
    record = _consensus_record(
        thread_id=args.thread_id,
        status=final_status,
        goal=str(current.get("goal") or ""),
        behavior_rule=str(current.get("behavior_rule") or args.message or status),
        participants=participants,
        reason=args.message or status,
    )
    try:
        with inbox_lock():
            _append_jsonl(_inbox_path(to_sid), row)
            _append_jsonl(consensus_file(), record)
    except TimeoutError as exc:
        return emit({"ok": False, "reason": str(exc)}, 1)
    radio_claims.append_event("consensus_reply", thread_id=args.thread_id, status=final_status)
    return emit({"ok": True, "message": row, "consensus": record})


def cmd_consensus_status(args: argparse.Namespace) -> int:
    rows = _load_jsonl(consensus_file())
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        thread_id = str(row.get("thread_id") or "")
        if thread_id:
            latest[thread_id] = row
    records = list(latest.values())
    if args.agreed:
        records = [row for row in records if str(row.get("status")) == "agreed"]
    if not args.all and not args.agreed:
        records = [
            row for row in records
            if str(row.get("status")) not in {"agreed", "blocked", "disagreed"}
        ]
    records = sorted(records, key=lambda row: float(row.get("created_epoch") or 0))
    return emit({"ok": True, "consensus": records[-args.limit:]})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    register = sub.add_parser("register")
    register.add_argument("name", nargs="?")
    register.set_defaults(func=cmd_register)
    sessions = sub.add_parser("sessions")
    sessions.add_argument("--all", action="store_true")
    sessions.set_defaults(func=cmd_sessions)
    tell = sub.add_parser("tell")
    tell.add_argument("target")
    tell.add_argument("message")
    tell.add_argument("--topic", default="")
    tell.add_argument("--priority", default="normal")
    tell.set_defaults(func=cmd_tell)
    broadcast = sub.add_parser("broadcast")
    broadcast.add_argument("message")
    broadcast.add_argument("--topic", default="")
    broadcast.add_argument("--priority", default="normal")
    broadcast.set_defaults(func=cmd_broadcast)
    inbox = sub.add_parser("inbox")
    inbox.add_argument("--all", action="store_true")
    inbox.add_argument("--limit", type=int, default=20)
    inbox.set_defaults(func=cmd_inbox)
    ack = sub.add_parser("ack")
    ack.add_argument("message_id")
    ack.set_defaults(func=cmd_ack)
    consensus = sub.add_parser("consensus")
    consensus.add_argument("target")
    consensus.add_argument("goal")
    consensus.add_argument("--topic", default="")
    consensus.add_argument("--priority", default="high")
    consensus.set_defaults(func=cmd_consensus)
    reply = sub.add_parser("reply")
    reply.add_argument("thread_id")
    reply.add_argument("status")
    reply.add_argument("message", nargs="?", default="")
    reply.set_defaults(func=cmd_consensus_reply)
    status = sub.add_parser("consensus-status")
    status.add_argument("--all", action="store_true")
    status.add_argument("--agreed", action="store_true")
    status.add_argument("--limit", type=int, default=20)
    status.set_defaults(func=cmd_consensus_status)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
