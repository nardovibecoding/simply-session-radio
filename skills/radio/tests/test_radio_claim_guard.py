#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
CLAIMS = ROOT / "scripts" / "radio_claims.py"
RUNNER = REPO / "hooks" / "p0" / "radio_claim_guard.py"


class RadioClaimGuardTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "radio"
        self.file = Path(self.tmp.name) / "target.txt"
        self.file.write_text("x")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def env(self, sid: str, pid: int | str | None = None) -> dict[str, str]:
        env = os.environ.copy()
        env["RADIO_ROOT"] = str(self.root)
        env["RADIO_FORCE_SID"] = sid
        env["RADIO_FORCE_PID"] = str(os.getpid() if pid is None else pid)
        env["RADIO_SCRIPTS_DIR"] = str(ROOT / "scripts")
        return env

    def claim(self, sid: str, pid: int | str | None = None) -> None:
        proc = subprocess.run(
            ["python3", str(CLAIMS), "claim", str(self.file)],
            env=self.env(sid, pid),
            text=True,
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def guard(self, sid: str, bypass: bool = False, tool: str = "Edit", file: Path | None = None):
        target = file or self.file
        input_key = "notebook_path" if tool == "NotebookEdit" else "file_path"
        payload = {
            "session_id": sid,
            "tool_name": tool,
            "tool_input": {input_key: str(target)},
        }
        env = self.env(sid)
        if bypass:
            env["RADIO_CLAIM_BYPASS"] = "1"
        proc = subprocess.run(
            ["python3", str(RUNNER), "radio_claim_guard.py"],
            input=json.dumps(payload),
            env=env,
            text=True,
            capture_output=True,
        )
        return proc

    def test_blocks_live_foreign_claim(self) -> None:
        self.claim("sid-a", os.getpid())
        proc = self.guard("sid-b")
        self.assertEqual(proc.returncode, 0)
        out = json.loads(proc.stdout)
        self.assertEqual(out["decision"], "block")
        self.assertIn("Path claimed by", out["reason"])
        list_proc = subprocess.run(
            ["python3", str(CLAIMS), "claims"],
            env=self.env("sid-b"),
            text=True,
            capture_output=True,
        )
        events = json.loads(list_proc.stdout)["events"]
        self.assertTrue(any(event["kind"] == "block" for event in events))

    def test_auto_claims_unclaimed_structured_write(self) -> None:
        proc = self.guard("sid-a")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "")
        list_proc = subprocess.run(
            ["python3", str(CLAIMS), "claims"],
            env=self.env("sid-a"),
            text=True,
            capture_output=True,
        )
        out = json.loads(list_proc.stdout)
        self.assertEqual([claim["session_id"] for claim in out["claims"]], ["sid-a"])
        self.assertTrue(any(event["kind"] == "auto_claim" for event in out["events"]))

    def test_auto_claims_all_structured_write_tools(self) -> None:
        for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            with self.subTest(tool=tool):
                file = Path(self.tmp.name) / f"{tool}.txt"
                file.write_text("x")
                proc = self.guard(f"sid-{tool}", tool=tool, file=file)
                self.assertEqual(proc.returncode, 0)
                self.assertEqual(proc.stdout.strip(), "")
                list_proc = subprocess.run(
                    ["python3", str(CLAIMS), "claims", "--events", "50"],
                    env=self.env(f"sid-{tool}"),
                    text=True,
                    capture_output=True,
                )
                out = json.loads(list_proc.stdout)
                claims_by_path = {claim["path"]: claim["session_id"] for claim in out["claims"]}
                self.assertEqual(claims_by_path[str(file.resolve())], f"sid-{tool}")

    def test_allows_own_claim(self) -> None:
        self.claim("sid-a", os.getpid())
        proc = self.guard("sid-a")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "")

    def test_sweeps_dead_foreign_claim(self) -> None:
        self.claim("old", 999999)
        proc = self.guard("new")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "")
        list_proc = subprocess.run(
            ["python3", str(CLAIMS), "claims"],
            env=self.env("new"),
            text=True,
            capture_output=True,
        )
        out = json.loads(list_proc.stdout)
        self.assertEqual([claim["session_id"] for claim in out["claims"]], ["new"])
        self.assertTrue(any(event["kind"] == "auto_claim_after_stale_sweep" for event in out["events"]))

    def test_bypass_allows_foreign_claim(self) -> None:
        self.claim("sid-a", os.getpid())
        proc = self.guard("sid-b", bypass=True)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "")
        list_proc = subprocess.run(
            ["python3", str(CLAIMS), "claims"],
            env=self.env("sid-b"),
            text=True,
            capture_output=True,
        )
        events = json.loads(list_proc.stdout)["events"]
        self.assertTrue(any(event["kind"] == "bypass" for event in events))

    def test_ignores_unwatched_tool(self) -> None:
        self.claim("sid-a", os.getpid())
        proc = self.guard("sid-b", tool="Read")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "")

    def test_unwatched_tool_does_not_auto_claim(self) -> None:
        proc = self.guard("sid-a", tool="Read")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "")
        list_proc = subprocess.run(
            ["python3", str(CLAIMS), "claims"],
            env=self.env("sid-a"),
            text=True,
            capture_output=True,
        )
        out = json.loads(list_proc.stdout)
        self.assertEqual(out["claims"], [])


if __name__ == "__main__":
    unittest.main()
