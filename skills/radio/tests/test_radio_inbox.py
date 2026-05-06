#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "radio_inbox.py"


class RadioInboxTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "radio"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_radio(
        self,
        *args: str,
        sid: str = "sid-a",
        name: str = "alpha",
        pid: int | str | None = None,
        check: bool = False,
    ):
        env = os.environ.copy()
        env["RADIO_ROOT"] = str(self.root)
        env["RADIO_FORCE_SID"] = sid
        env["RADIO_FORCE_PID"] = str(os.getpid() if pid is None else pid)
        env["RADIO_NAME"] = name
        proc = subprocess.run(
            ["python3", str(SCRIPT), *args],
            env=env,
            text=True,
            capture_output=True,
        )
        if check and proc.returncode != 0:
            self.fail(
                f"command failed: {proc.args}\nstdout={proc.stdout}\nstderr={proc.stderr}"
            )
        return proc, json.loads(proc.stdout)

    def test_register_and_sessions_by_name(self) -> None:
        self.run_radio("register", "alpha", sid="sid-a", check=True)
        self.run_radio("register", "beta", sid="sid-b", check=True)
        proc, out = self.run_radio("sessions", sid="reader")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual([row["alias"] for row in out["sessions"]], ["alpha", "beta"])

    def test_pid_one_uses_ttl_liveness_fallback(self) -> None:
        self.run_radio("register", "alpha", sid="sid-a", pid=1, check=True)
        proc, out = self.run_radio("sessions", "--all", sid="reader")
        self.assertEqual(proc.returncode, 0)
        self.assertTrue(out["sessions"][0]["live"])

    def test_tell_inbox_and_ack(self) -> None:
        self.run_radio("register", "alpha", sid="sid-a", check=True)
        self.run_radio("register", "beta", sid="sid-b", check=True)
        proc, sent = self.run_radio(
            "tell", "beta", "please check file ownership",
            sid="sid-a",
            name="alpha",
        )
        self.assertEqual(proc.returncode, 0)
        msg_id = sent["message"]["id"]

        proc, inbox = self.run_radio("inbox", sid="sid-b", name="beta")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(len(inbox["messages"]), 1)
        self.assertEqual(inbox["messages"][0]["body"], "please check file ownership")

        proc, acked = self.run_radio("ack", msg_id, sid="sid-b", name="beta")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(acked["acked"], msg_id)

        proc, inbox = self.run_radio("inbox", sid="sid-b", name="beta")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(inbox["messages"], [])

        proc, inbox_all = self.run_radio("inbox", "--all", sid="sid-b", name="beta")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(len(inbox_all["messages"]), 1)

    def test_broadcast_skips_sender(self) -> None:
        self.run_radio("register", "alpha", sid="sid-a", check=True)
        self.run_radio("register", "beta", sid="sid-b", check=True)
        self.run_radio("register", "gamma", sid="sid-c", check=True)
        proc, out = self.run_radio("broadcast", "hello all", sid="sid-a", name="alpha")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(out["target_count"], 2)

        _, own_inbox = self.run_radio("inbox", sid="sid-a", name="alpha")
        _, beta_inbox = self.run_radio("inbox", sid="sid-b", name="beta")
        _, gamma_inbox = self.run_radio("inbox", sid="sid-c", name="gamma")
        self.assertEqual(own_inbox["messages"], [])
        self.assertEqual(beta_inbox["messages"][0]["body"], "hello all")
        self.assertEqual(gamma_inbox["messages"][0]["body"], "hello all")

    def test_unknown_target_fails(self) -> None:
        self.run_radio("register", "alpha", sid="sid-a", check=True)
        proc, out = self.run_radio("tell", "missing", "hello", sid="sid-a")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(out["reason"], "unknown_session")

    def test_other_target_resolves_when_exactly_one_other_live_session(self) -> None:
        self.run_radio("register", "alpha", sid="sid-a", check=True)
        self.run_radio("register", "beta", sid="sid-b", check=True)
        proc, sent = self.run_radio("tell", "other", "use the radio scripts", sid="sid-a", name="alpha")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(sent["message"]["to_session_id"], "sid-b")

        proc, inbox = self.run_radio("inbox", sid="sid-b", name="beta")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(inbox["messages"][0]["body"], "use the radio scripts")

    def test_other_target_fails_when_multiple_other_sessions_exist(self) -> None:
        self.run_radio("register", "alpha", sid="sid-a", check=True)
        self.run_radio("register", "beta", sid="sid-b", check=True)
        self.run_radio("register", "gamma", sid="sid-c", check=True)
        proc, out = self.run_radio("tell", "other", "ambiguous", sid="sid-a", name="alpha")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(out["reason"], "unknown_session")

    def test_consensus_reply_writes_decision_record(self) -> None:
        self.run_radio("register", "alpha", sid="sid-a", check=True)
        self.run_radio("register", "beta", sid="sid-b", check=True)
        proc, proposed = self.run_radio(
            "consensus",
            "beta",
            "reach consensus about file ownership for radio scripts",
            sid="sid-a",
            name="alpha",
        )
        self.assertEqual(proc.returncode, 0)
        thread_id = proposed["thread_id"]

        proc, inbox = self.run_radio("inbox", sid="sid-b", name="beta")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(inbox["messages"][0]["kind"], "consensus_proposal")
        self.assertEqual(inbox["messages"][0]["thread_id"], thread_id)

        proc, reply = self.run_radio(
            "reply",
            thread_id,
            "agree",
            "alpha owns radio scripts until released",
            sid="sid-b",
            name="beta",
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(reply["consensus"]["status"], "agreed")

        proc, status = self.run_radio("consensus-status", "--all", sid="sid-a")
        self.assertEqual(proc.returncode, 0)
        latest = status["consensus"][-1]
        self.assertEqual(latest["thread_id"], thread_id)
        self.assertEqual(latest["status"], "agreed")
        self.assertIn("Before editing files", latest["behavior_rule"])

        proc, agreed = self.run_radio("consensus-status", "--agreed", sid="sid-a")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(len(agreed["consensus"]), 1)
        self.assertEqual(agreed["consensus"][0]["status"], "agreed")


if __name__ == "__main__":
    unittest.main()
