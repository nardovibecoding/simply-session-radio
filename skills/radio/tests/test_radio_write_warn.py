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
RUNNER = REPO / "hooks" / "p0" / "radio_write_warn.py"


class RadioWriteWarnTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "radio"
        self.file = Path(self.tmp.name) / "target.txt"
        self.file.write_text("x")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def env(self, sid: str) -> dict[str, str]:
        env = os.environ.copy()
        env["RADIO_ROOT"] = str(self.root)
        env["RADIO_FORCE_SID"] = sid
        env["RADIO_FORCE_PID"] = str(os.getpid())
        env["RADIO_SCRIPTS_DIR"] = str(ROOT / "scripts")
        return env

    def claim(self) -> None:
        proc = subprocess.run(
            ["python3", str(CLAIMS), "claim", str(self.file)],
            env=self.env("owner"),
            text=True,
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def warn(self, payload: dict, sid: str = "other"):
        proc = subprocess.run(
            ["python3", str(RUNNER), "radio_write_warn.py"],
            input=json.dumps(payload),
            env=self.env(sid),
            text=True,
            capture_output=True,
        )
        return proc

    def test_warns_for_bash_tee_claimed_path_without_deny(self) -> None:
        self.claim()
        proc = self.warn({"tool_name": "Bash", "tool_input": {"command": f"echo x | tee {self.file}"}})
        self.assertEqual(proc.returncode, 0)
        out = json.loads(proc.stdout)
        self.assertIn("additionalContext", out["hookSpecificOutput"])
        self.assertNotIn("permissionDecision", out["hookSpecificOutput"])

        list_proc = subprocess.run(
            ["python3", str(CLAIMS), "claims"],
            env=self.env("other"),
            text=True,
            capture_output=True,
        )
        events = json.loads(list_proc.stdout)["events"]
        self.assertTrue(any(event["kind"] == "warn" for event in events))

    def test_warns_for_apply_patch_payload(self) -> None:
        self.claim()
        payload = {
            "tool_name": "apply_patch",
            "tool_input": {"patch": f"*** Begin Patch\n*** Update File: {self.file}\n@@\n x\n*** End Patch\n"},
        }
        proc = self.warn(payload)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Radio warn-only", json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"])

    def test_allows_unclaimed_bash(self) -> None:
        proc = self.warn({"tool_name": "Bash", "tool_input": {"command": "echo x | tee /tmp/unclaimed-radio-test"}})
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "")

    def test_allows_own_claim(self) -> None:
        self.claim()
        proc = self.warn({"tool_name": "Bash", "tool_input": {"command": f"cat > {self.file}"}}, sid="owner")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
