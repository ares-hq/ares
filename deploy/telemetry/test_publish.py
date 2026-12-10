import os
import json
import tempfile
from types import SimpleNamespace
from pathlib import Path
import unittest
from unittest.mock import patch

import publish


def svc(state, start, end, result="success"):
    return {"ActiveState": state, "Result": result,
            "ExecMainStartTimestampMonotonic": str(start * 1_000_000),
            "ExecMainExitTimestampMonotonic": str(end * 1_000_000)}


class TelemetryTest(unittest.TestCase):
    now, mono = 1796922000, 1000
    timer = {"NextElapseUSecRealtime": "Fri 2026-12-11 04:04:49 UTC"}

    def test_success_writes_history_once_then_reuses_for_active_run(self):
        cache = {}
        for _ in range(3):
            result = publish.job_row("full", svc("inactive", 600, 674), self.timer, [], cache,
                                     self.now, self.mono)
        self.assertEqual(cache["durations"], [74])
        self.assertEqual(result["expected_seconds"], 74)
        self.assertEqual(result["next_run_at"], "2026-12-11T04:04:49+00:00")
        self.assertEqual(result["last_result"], "success")
        current = publish.job_row("full", svc("activating", 980, 0), {}, ["full"], cache,
                                  self.now, self.mono)
        self.assertEqual(current["state"], "running")
        self.assertEqual(current["expected_seconds"], 74)
        self.assertIsNotNone(current["started_at"])
        self.assertEqual(current["finished_at"], result["finished_at"])

    def test_queued_and_failed_are_not_running_and_failures_dont_seed_eta(self):
        cache = {}
        waiting = publish.job_row("recent", svc("activating", 900, 0), {}, ["full", "recent"], cache,
                                  self.now, self.mono)
        failed = publish.job_row("recent", svc("failed", 900, 955, "exit-code"), {},
                                 [], cache, self.now, self.mono)
        self.assertIsNone(waiting["started_at"])
        self.assertEqual(waiting["state"], "waiting")
        self.assertEqual(failed["state"], "failed")
        self.assertEqual(failed["last_result"], "failed")
        self.assertIsNone(failed["expected_seconds"])

    def test_missing_timer_and_release_do_not_invent_values(self):
        self.assertIsNone(publish.next_stamp("n/a"))
        self.assertIsNone(publish.monotonic_stamp("0", self.now, self.mono))
        with patch.object(publish, "RELEASE", Path("/nonexistent/ares/release")):
            self.assertEqual(publish.release_info({}, self.now), (None, None, None))

    def test_publish_is_narrow_and_requires_https(self):
        with patch.dict(os.environ, {"SUPABASE_URL": "http://example.com", "SUPABASE_KEY": "not-a-secret"}):
            with self.assertRaises(ValueError):
                publish.send([])
        with patch.dict(os.environ, {"SUPABASE_URL": "https://example.com", "SUPABASE_KEY": "test-server-key"}), \
             patch.object(publish.subprocess, "run", return_value=SimpleNamespace(stdout="201")) as transport:
            publish.send([{"job": "recent"}])
        args, kwargs = transport.call_args
        self.assertEqual(args[0][0], "/usr/bin/curl")
        self.assertEqual(args[0][-1], "https://example.com/rest/v1/oracle_pipeline_status?on_conflict=job")
        self.assertNotIn("--location", args[0])
        self.assertFalse(any("test-server-key" in arg for arg in args[0]))
        self.assertIn("Authorization: Bearer test-server-key", kwargs["input"])
        self.assertIn("data-binary", kwargs["input"])

    def test_reads_only_the_current_invocation_and_public_counts(self):
        active = svc("activating", 980, 0)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "progress.json"
            with patch.object(publish, "PROGRESS_FILES", {"full": path}):
                sample = dict(phase="solving", started_at=publish.iso(self.now - 19),
                              attempted=127, total=638, solved=122, skipped=5,
                              event_id="ignore-this-private-value")
                path.write_text(json.dumps(sample))
                result = publish.progress_columns("full", active, self.now, self.mono)
                self.assertEqual(result, dict(progress_phase="solving", events_attempted=127,
                                              events_total=638, events_solved=122, events_skipped=5))
                path.write_text(json.dumps(dict(sample, started_at=publish.iso(self.now - 60))))
                self.assertIsNone(publish.progress_columns("full", active, self.now, self.mono)["progress_phase"])
                path.write_text(json.dumps(dict(sample, attempted=10)))
                self.assertIsNone(publish.progress_columns("full", active, self.now, self.mono)["progress_phase"])
                path.unlink()
                path.symlink_to(Path(__file__).resolve())
                self.assertIsNone(publish.progress_columns("full", active, self.now, self.mono)["progress_phase"])

    def test_idle_heartbeat_is_coalesced(self):
        cache = {}
        timer_props = lambda unit, _: self.timer if unit.endswith(".timer") else svc("inactive", 0, 0)
        with patch.object(publish, "load_cache", return_value=cache), patch.object(publish, "write_cache"), \
             patch.object(publish, "release_info", return_value=("build-8", "a"*40, None)), \
             patch.object(publish, "props", side_effect=timer_props), \
             patch.object(publish.time, "time", side_effect=[self.now, self.now+15, self.now+60]), \
             patch.object(publish, "send") as send:
            for _ in range(3):
                publish.main()
            self.assertEqual(send.call_count, 2)
            self.assertEqual({row["job"] for row in send.call_args.args[0]}, {"recent", "full"})
            self.assertNotIn("hostname", send.call_args.args[0][0])


if __name__ == "__main__":
    unittest.main()
