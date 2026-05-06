#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INBOX = ROOT / "scripts" / "radio_inbox.py"
DAEMON = ROOT / "scripts" / "radio_daemon.py"


class RadioDaemonTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "radio"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_script(
        self,
        script: Path,
        *args: str,
        sid: str = "sid-a",
        name: str = "alpha",
        check: bool = False,
    ):
        env = os.environ.copy()
        env["RADIO_ROOT"] = str(self.root)
        env["RADIO_FORCE_SID"] = sid
        env["RADIO_FORCE_PID"] = str(os.getpid())
        env["RADIO_NAME"] = name
        proc = subprocess.run(
            ["python3", str(script), *args],
            env=env,
            text=True,
            capture_output=True,
        )
        if check and proc.returncode != 0:
            self.fail(f"command failed: {proc.args}\nstdout={proc.stdout}\nstderr={proc.stderr}")
        return proc, json.loads(proc.stdout)

    def test_once_acks_plain_messages(self) -> None:
        self.run_script(INBOX, "register", "alpha", sid="sid-a", name="alpha", check=True)
        self.run_script(INBOX, "register", "beta", sid="sid-b", name="beta", check=True)
        self.run_script(INBOX, "tell", "beta", "please check claims", sid="sid-a", name="alpha", check=True)

        proc, out = self.run_script(DAEMON, "once", sid="sid-b", name="beta")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(len(out["handled"]), 1)

        proc, inbox = self.run_script(INBOX, "inbox", sid="sid-b", name="beta")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(inbox["messages"], [])

    def test_once_auto_agrees_file_ownership_consensus(self) -> None:
        self.run_script(INBOX, "register", "alpha", sid="sid-a", name="alpha", check=True)
        self.run_script(INBOX, "register", "beta", sid="sid-b", name="beta", check=True)
        proc, proposed = self.run_script(
            INBOX,
            "consensus",
            "beta",
            "reach consensus about file ownership for radio scripts",
            sid="sid-a",
            name="alpha",
        )
        self.assertEqual(proc.returncode, 0)
        thread_id = proposed["thread_id"]

        proc, out = self.run_script(DAEMON, "once", sid="sid-b", name="beta")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(out["replies"][0]["thread_id"], thread_id)
        self.assertEqual(out["replies"][0]["status"], "agree")

        proc, status = self.run_script(INBOX, "consensus-status", "--all", sid="sid-a", name="alpha")
        self.assertEqual(proc.returncode, 0)
        latest = status["consensus"][-1]
        self.assertEqual(latest["thread_id"], thread_id)
        self.assertEqual(latest["status"], "agreed")

    def test_once_blocks_risky_consensus(self) -> None:
        self.run_script(INBOX, "register", "alpha", sid="sid-a", name="alpha", check=True)
        self.run_script(INBOX, "register", "beta", sid="sid-b", name="beta", check=True)
        self.run_script(
            INBOX,
            "consensus",
            "beta",
            "force-release all claims and delete stale files",
            sid="sid-a",
            name="alpha",
            check=True,
        )

        proc, out = self.run_script(DAEMON, "once", sid="sid-b", name="beta")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(out["replies"][0]["status"], "blocked")

        proc, status = self.run_script(INBOX, "consensus-status", "--all", sid="sid-a", name="alpha")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(status["consensus"][-1]["status"], "blocked")


if __name__ == "__main__":
    unittest.main()
