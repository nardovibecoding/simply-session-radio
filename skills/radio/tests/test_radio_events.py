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
SCRIPT = ROOT / "scripts" / "radio_events.py"
CLAIMS = ROOT / "scripts" / "radio_claims.py"
RUNNER = REPO / "hooks" / "p0" / "radio_write_warn.py"


class RadioEventsTest(unittest.TestCase):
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

    def analyze(self, *args: str):
        proc = subprocess.run(
            ["python3", str(SCRIPT), *args],
            env=self.env("reader"),
            text=True,
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def test_missing_event_log_is_insufficient_data(self) -> None:
        out = self.analyze()
        self.assertEqual(out["event_count"], 0)
        self.assertEqual(out["warn_count"], 0)
        self.assertEqual(out["promotion_status"], "insufficient_data")
        self.assertTrue(out["events_disposable"])

    def test_warn_events_are_unreviewed_not_auto_promoted(self) -> None:
        claim = subprocess.run(
            ["python3", str(CLAIMS), "claim", str(self.file)],
            env=self.env("owner"),
            text=True,
            capture_output=True,
        )
        self.assertEqual(claim.returncode, 0, claim.stdout + claim.stderr)

        payload = {"tool_name": "Bash", "tool_input": {"command": f"echo x | tee {self.file}"}}
        warn = subprocess.run(
            ["python3", str(RUNNER), "radio_write_warn.py"],
            input=json.dumps(payload),
            env=self.env("other"),
            text=True,
            capture_output=True,
        )
        self.assertEqual(warn.returncode, 0, warn.stdout + warn.stderr)

        out = self.analyze("--min-promote", "1")
        self.assertEqual(out["warn_count"], 1)
        self.assertEqual(out["promotion_status"], "review_required")
        self.assertEqual(out["patterns"][0]["classification"], "unreviewed")
        self.assertEqual(out["promotion_candidates"][0]["eligible"], False)


if __name__ == "__main__":
    unittest.main()
