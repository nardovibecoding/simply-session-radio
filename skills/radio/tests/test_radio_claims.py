#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "radio_claims.py"


class RadioClaimsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "radio"
        self.file = Path(self.tmp.name) / "target.txt"
        self.file.write_text("x")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_claims(self, *args: str, sid: str = "sid-a", pid: int | str | None = None, check: bool = False):
        env = os.environ.copy()
        env["RADIO_ROOT"] = str(self.root)
        env["RADIO_FORCE_SID"] = sid
        env["RADIO_FORCE_PID"] = str(os.getpid() if pid is None else pid)
        proc = subprocess.run(
            ["python3", str(SCRIPT), *args],
            env=env,
            text=True,
            capture_output=True,
        )
        if check and proc.returncode != 0:
            self.fail(f"command failed: {proc.args}\nstdout={proc.stdout}\nstderr={proc.stderr}")
        return proc, json.loads(proc.stdout)

    def test_claim_and_refresh_own_claim(self) -> None:
        _, first = self.run_claims("claim", str(self.file), check=True)
        proc, second = self.run_claims("claim", str(self.file), check=True)
        self.assertEqual(proc.returncode, 0)
        self.assertTrue(first["ok"])
        self.assertTrue(second["ok"])
        self.assertTrue(second["refreshed"])

    def test_live_foreign_claim_blocks(self) -> None:
        self.run_claims("claim", str(self.file), sid="sid-a", pid=os.getpid(), check=True)
        proc, out = self.run_claims("claim", str(self.file), sid="sid-b", pid=os.getpid())
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(out["ok"])
        self.assertEqual(out["reason"], "already_claimed")
        self.assertEqual(out["sid"], "sid-a")

    def test_dead_foreign_claim_is_expired(self) -> None:
        self.run_claims("claim", str(self.file), sid="old", pid=999999, check=True)
        proc, out = self.run_claims("claim", str(self.file), sid="new", pid=os.getpid())
        self.assertEqual(proc.returncode, 0)
        self.assertTrue(out["ok"])
        self.assertEqual(out["note"], "expired_prior_claim")

    def test_release_own_and_deny_foreign_release(self) -> None:
        self.run_claims("claim", str(self.file), sid="sid-a", check=True)
        proc, out = self.run_claims("release", str(self.file), sid="sid-b")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(out["reason"], "not_own_claim")

        proc, out = self.run_claims("release", str(self.file), sid="sid-a")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(out["released"], [str(self.file.resolve())])

    def test_force_release_foreign(self) -> None:
        self.run_claims("claim", str(self.file), sid="sid-a", check=True)
        proc, out = self.run_claims("release", str(self.file), "--force", sid="sid-b")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(out["released"], [str(self.file.resolve())])

    def test_claims_list_sweeps_dead_claim(self) -> None:
        self.run_claims("claim", str(self.file), sid="old", pid=999999, check=True)
        proc, out = self.run_claims("claims", sid="reader")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(out["claims"], [])
        self.assertEqual(out["swept"], [str(self.file.resolve())])
        self.assertTrue(any(e["kind"] == "stale_sweep" for e in out["events"]))

    def test_events_log_claim_and_release(self) -> None:
        self.run_claims("claim", str(self.file), sid="sid-a", check=True)
        self.run_claims("release", str(self.file), sid="sid-a", check=True)
        proc, out = self.run_claims("claims", "--events", "10", sid="reader")
        self.assertEqual(proc.returncode, 0)
        kinds = [event["kind"] for event in out["events"]]
        self.assertIn("claim", kinds)
        self.assertIn("release", kinds)


if __name__ == "__main__":
    unittest.main()
