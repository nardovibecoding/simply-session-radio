#!/usr/bin/env python3
"""Codex coordination-core file claims for /radio.

This is deliberately smaller than Claude Channels: it only coordinates file
editing ownership. Storage defaults to ~/.nardo/radio/claims so a future Claude
or MCP bridge can share it without making ~/.claude or ~/.codex the owner.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any


def radio_root() -> Path:
    return Path(os.environ.get("RADIO_ROOT", "~/.nardo/radio")).expanduser()


def claims_dir() -> Path:
    return Path(os.environ.get("RADIO_CLAIMS_DIR", str(radio_root() / "claims"))).expanduser()


def lock_dir() -> Path:
    return Path(os.environ.get("RADIO_CLAIMS_LOCK", str(radio_root() / "claims.lock"))).expanduser()


def events_file() -> Path:
    return Path(os.environ.get("RADIO_EVENTS_FILE", str(radio_root() / "events.jsonl"))).expanduser()


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def emit(data: dict[str, Any], code: int = 0) -> int:
    print(json.dumps(data, separators=(",", ":")))
    return code


def clean_path(raw: str) -> Path:
    if not raw:
        raise ValueError("missing_path")
    if "\n" in raw or "\x00" in raw:
        raise ValueError("illegal_chars_in_path")
    return Path(raw).expanduser().resolve(strict=False)


def path_sha(path: Path | str) -> str:
    return hashlib.sha256(str(path).encode()).hexdigest()


def claim_file_for(path: Path | str) -> Path:
    return claims_dir() / path_sha(path)


def append_event(kind: str, **fields: Any) -> None:
    """Append a disposable coordination event.

    Events are diagnostic only. The claims directory remains the source of truth.
    """
    if os.environ.get("RADIO_EVENTS_DISABLE") == "1":
        return
    target = events_file()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        max_bytes = int(os.environ.get("RADIO_EVENTS_MAX_BYTES", "1048576"))
        if target.exists() and target.stat().st_size > max_bytes:
            rotated = target.with_suffix(target.suffix + ".1")
            rotated.unlink(missing_ok=True)
            target.rename(rotated)
        row = {
            "ts": now_iso(),
            "epoch": time.time(),
            "kind": kind,
            "runtime": "codex",
            "session_id": owner_session_id(),
            "owner_pid": codex_ancestor_pid(),
            "host": socket.gethostname().split(".")[0],
            **fields,
        }
        with target.open("a") as fh:
            fh.write(json.dumps(row, separators=(",", ":")) + "\n")
    except Exception:
        return


def recent_events(limit: int = 20) -> list[dict[str, Any]]:
    target = events_file()
    if limit <= 0 or not target.exists():
        return []
    try:
        lines = target.read_text(errors="ignore").splitlines()[-limit:]
    except OSError:
        return []
    rows: list[dict[str, Any]] = []
    for line in lines:
        try:
            row = json.loads(line)
        except Exception:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _ps_line(pid: int) -> tuple[int, str] | None:
    try:
        proc = subprocess.run(
            ["ps", "-p", str(pid), "-o", "ppid=,command="],
            capture_output=True,
            text=True,
            timeout=2,
        )
    except Exception:
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    parts = proc.stdout.strip().split(None, 1)
    if not parts:
        return None
    try:
        ppid = int(parts[0])
    except ValueError:
        return None
    return ppid, parts[1] if len(parts) > 1 else ""


def codex_ancestor_pid() -> int:
    forced = os.environ.get("RADIO_FORCE_PID")
    if forced:
        try:
            return int(forced)
        except ValueError:
            return os.getppid()

    pid = os.getppid()
    for _ in range(20):
        line = _ps_line(pid)
        if not line:
            break
        ppid, cmd = line
        argv0 = (cmd.split() or [""])[0]
        base = os.path.basename(argv0)
        if base == "codex" or "/codex" in cmd:
            return pid
        if ppid <= 1:
            break
        pid = ppid
    return os.getppid()


def owner_session_id(payload: dict[str, Any] | None = None) -> str:
    if os.environ.get("RADIO_FORCE_SID"):
        return os.environ["RADIO_FORCE_SID"]
    if os.environ.get("BUS_FORCE_SID"):
        return os.environ["BUS_FORCE_SID"]
    if payload and payload.get("session_id"):
        return str(payload["session_id"])
    for key in ("CODEX_THREAD_ID", "CODEX_SESSION_ID", "CLAUDE_SESSION_ID"):
        if os.environ.get(key):
            return os.environ[key]
    return f"pid:{codex_ancestor_pid()}"


def pid_alive(pid: Any) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (TypeError, ValueError, ProcessLookupError):
        return False
    except PermissionError:
        return True


def claim_is_live(claim: dict[str, Any]) -> bool:
    pid = claim.get("owner_pid")
    if pid not in (None, ""):
        return pid_alive(pid)
    ttl = int(os.environ.get("RADIO_CLAIM_NO_PID_TTL_S", "43200"))
    try:
        created = float(claim.get("created_epoch") or claim.get("updated_epoch") or 0)
    except (TypeError, ValueError):
        created = 0
    return bool(created and time.time() - created <= ttl)


@contextmanager
def claim_lock(timeout_s: float = 5.0):
    root = radio_root()
    root.mkdir(parents=True, exist_ok=True)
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
                raise TimeoutError("lock_timeout")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            lock.rmdir()
        except OSError:
            pass


def read_claim(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except Exception:
        return {}


def write_claim(abs_path: Path, sid: str, name: str) -> dict[str, Any]:
    epoch = time.time()
    record = {
        "path": str(abs_path),
        "sha": path_sha(abs_path),
        "session_id": sid,
        "owner_pid": codex_ancestor_pid(),
        "name": name,
        "host": socket.gethostname().split(".")[0],
        "runtime": "codex",
        "created_epoch": epoch,
        "updated_epoch": epoch,
        "ts": now_iso(),
    }
    claim_file_for(abs_path).write_text(json.dumps(record, separators=(",", ":")))
    return record


def cmd_claim(args: argparse.Namespace) -> int:
    try:
        abs_path = clean_path(args.path)
    except ValueError as exc:
        return emit({"ok": False, "reason": str(exc), "path": args.path}, 1)

    claims_dir().mkdir(parents=True, exist_ok=True)
    sid = owner_session_id()
    name = os.environ.get("RADIO_NAME") or os.environ.get("BUS_NAME") or "codex"
    target = claim_file_for(abs_path)

    try:
        with claim_lock():
            existing = read_claim(target)
            if existing:
                existing_sid = str(existing.get("session_id", ""))
                if existing_sid == sid:
                    existing["updated_epoch"] = time.time()
                    existing["ts"] = now_iso()
                    target.write_text(json.dumps(existing, separators=(",", ":")))
                    append_event("claim_refresh", path=str(abs_path), sha=path_sha(abs_path))
                    return emit({"ok": True, "sha": path_sha(abs_path), "path": str(abs_path), "refreshed": True})
                if claim_is_live(existing):
                    append_event(
                        "claim_denied",
                        path=str(abs_path),
                        sha=path_sha(abs_path),
                        foreign_session_id=existing_sid,
                        foreign_owner_pid=existing.get("owner_pid"),
                        foreign_name=existing.get("name", "?"),
                    )
                    return emit(
                        {
                            "ok": False,
                            "reason": "already_claimed",
                            "by": existing.get("name", "?"),
                            "sid": existing_sid,
                            "owner_pid": existing.get("owner_pid"),
                            "at": existing.get("ts", "?"),
                        },
                        1,
                    )
            record = write_claim(abs_path, sid, name)
            if existing:
                append_event(
                    "stale_claim_takeover",
                    path=str(abs_path),
                    sha=record["sha"],
                    prior_session_id=existing.get("session_id"),
                    prior_owner_pid=existing.get("owner_pid"),
                )
            else:
                append_event("claim", path=str(abs_path), sha=record["sha"])
    except TimeoutError as exc:
        return emit({"ok": False, "reason": str(exc)}, 1)

    out = {"ok": True, "sha": record["sha"], "path": record["path"]}
    if existing:
        out["note"] = "expired_prior_claim"
    return emit(out)


def cmd_release(args: argparse.Namespace) -> int:
    claims_dir().mkdir(parents=True, exist_ok=True)
    sid = owner_session_id()
    released: list[str] = []

    try:
        with claim_lock():
            if args.all:
                for target in claims_dir().iterdir():
                    if not target.is_file():
                        continue
                    claim = read_claim(target) or {}
                    if args.force or str(claim.get("session_id", "")) == sid:
                        released.append(str(claim.get("path", "")))
                        target.unlink(missing_ok=True)
                        append_event(
                            "release",
                            path=str(claim.get("path", "")),
                            sha=claim.get("sha"),
                            force=args.force,
                        )
            else:
                try:
                    abs_path = clean_path(args.path or "")
                except ValueError as exc:
                    return emit({"ok": False, "reason": str(exc), "path": args.path}, 1)
                target = claim_file_for(abs_path)
                claim = read_claim(target)
                if not claim:
                    return emit({"ok": True, "released": [], "note": "no_claim_found"})
                if not args.force and str(claim.get("session_id", "")) != sid:
                    append_event(
                        "release_denied",
                        path=str(abs_path),
                        sha=path_sha(abs_path),
                        foreign_session_id=claim.get("session_id"),
                        foreign_owner_pid=claim.get("owner_pid"),
                        foreign_name=claim.get("name", "?"),
                    )
                    return emit({"ok": False, "reason": "not_own_claim", "by": claim.get("name", "?")}, 1)
                released.append(str(claim.get("path", abs_path)))
                target.unlink(missing_ok=True)
                append_event("release", path=str(claim.get("path", abs_path)), sha=claim.get("sha"), force=args.force)
    except TimeoutError as exc:
        return emit({"ok": False, "reason": str(exc)}, 1)

    return emit({"ok": True, "released": [p for p in released if p]})


def cmd_list(args: argparse.Namespace) -> int:
    claims_dir().mkdir(parents=True, exist_ok=True)
    claims: list[dict[str, Any]] = []
    swept: list[str] = []
    try:
        with claim_lock():
            for target in claims_dir().iterdir():
                if not target.is_file():
                    continue
                claim = read_claim(target)
                if not claim:
                    target.unlink(missing_ok=True)
                    continue
                claim["live"] = claim_is_live(claim)
                if not claim["live"] and os.environ.get("RADIO_SWEEP_ON_LIST", "1") == "1":
                    swept.append(str(claim.get("path", target.name)))
                    target.unlink(missing_ok=True)
                    append_event(
                        "stale_sweep",
                        path=str(claim.get("path", target.name)),
                        sha=claim.get("sha"),
                        prior_session_id=claim.get("session_id"),
                        prior_owner_pid=claim.get("owner_pid"),
                    )
                    continue
                claims.append(claim)
    except TimeoutError as exc:
        return emit({"ok": False, "reason": str(exc)}, 1)
    return emit({"ok": True, "claims": claims, "swept": swept, "events": recent_events(args.events)})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    claim = sub.add_parser("claim")
    claim.add_argument("path")
    claim.set_defaults(func=cmd_claim)
    release = sub.add_parser("release")
    release.add_argument("path", nargs="?")
    release.add_argument("--all", action="store_true")
    release.add_argument("--force", action="store_true")
    release.set_defaults(func=cmd_release)
    list_cmd = sub.add_parser("claims")
    list_cmd.add_argument("--events", type=int, default=20)
    list_cmd.set_defaults(func=cmd_list)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
