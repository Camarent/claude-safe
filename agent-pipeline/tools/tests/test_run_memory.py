"""The memory limit of one qrun command: a run over it fails alone with a clear message, qrun and its caller go on; a run under it is untouched."""

import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import qrun
from audit import final_check
from pipeline import review_checks, run_memory

HOG = "import subprocess, sys, time\nprint('started', flush=True)\np = subprocess.Popen([sys.executable, '-c', 'x = bytearray(80 << 20); import time; time.sleep(60)'])\np.wait()\n"
SMALL_MB = 60.0


class RunMemoryTest(unittest.TestCase):
    def run_cmd(self, code, limit):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(run_memory, "limit_mb", return_value=limit):
            return qrun._run([sys.executable, "-c", code], os.path.join(d, "log"))

    def test_a_worker_over_the_limit_ends_the_run_with_a_message(self):
        lines, rc = self.run_cmd(HOG, SMALL_MB)
        self.assertEqual((rc, lines[0]), (137, "started"))
        self.assertIn("over its limit of 60 MB (tool setting run_memory_share)", lines[-1])
        self.assertIn("run_memory_share", str(qrun._report_fail(lines, None, rc, "log", 10)))
        self.assertEqual(self.run_cmd("print('next')", SMALL_MB), (["next"], 0))  # the caller goes on

    def test_the_limit_is_a_share_of_the_host_memory_and_a_zero_share_is_the_default(self):
        full = run_memory._kb_field("/proc/meminfo", "MemTotal") / run_memory.KB_PER_MB
        with mock.patch.dict(os.environ, {"CS_RUN_MEMORY_SHARE": "0.5"}), mock.patch.object(run_memory, "RUN_MEMORY_FREE_SHARE", 0.0):
            self.assertAlmostEqual(run_memory.limit_mb(), full / 2)
        with mock.patch.dict(os.environ, {"CS_RUN_MEMORY_SHARE": "0"}), mock.patch.object(run_memory, "RUN_MEMORY_FREE_SHARE", 0.0):
            self.assertAlmostEqual(run_memory.limit_mb(), full * run_memory.tool_setting("RUN_MEMORY_SHARE"))
            self.assertGreater(run_memory.limit_mb(), 0)

    def test_a_nearly_full_host_divides_the_limit_among_the_gate_slots(self):
        fields = {"MemTotal": 1000 * run_memory.KB_PER_MB, "MemAvailable": 900 * run_memory.KB_PER_MB}
        with mock.patch.object(run_memory, "_kb_field", side_effect=lambda _path, field: fields[field]):
            alone = run_memory.limit_mb()
            fields["MemAvailable"] = 20 * run_memory.KB_PER_MB
            self.assertAlmostEqual(run_memory.limit_mb(), alone / run_memory.GATE_SLOTS_DEFAULT)

    def test_shared_memory_counts_once_for_a_group(self):
        held = {("1", "RssAnon"): 1024, ("2", "RssAnon"): 1024, ("1", "RssShmem"): 5120, ("2", "RssShmem"): 5120}
        with mock.patch.object(run_memory, "_kb_field", side_effect=lambda path, field: held[path.split("/")[2], field]):
            self.assertAlmostEqual(run_memory.used_mb([1, 2]), 7.0)

    def test_a_pre_review_test_run_over_the_limit_is_unfinished_not_red_and_its_own_session_child_dies(self):
        code = HOG.replace("time.sleep(60)'])", "time.sleep(60)'], start_new_session=True)\nprint(p.pid, file=open('pid', 'w'), flush=True)")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(run_memory, "limit_mb", return_value=SMALL_MB):
            with open(os.path.join(d, "hog.py"), "w", encoding="utf-8") as f:
                f.write(code)
            red, unfinished, why = review_checks._run_files(d, f"{sys.executable} hog.py", ["test_a.py"], review_checks._run_test, ())
            self.assertEqual((red, why), ("", ""))
            self.assertIn("did not finish", unfinished)
            self.assertIn("run_memory_share", unfinished)
            with open(os.path.join(d, "pid"), encoding="utf-8") as f:
                pid = f.read().strip()
            self.assertNotIn(run_memory._kb_field(f"/proc/{pid}/status", "RssAnon"), range(1, 1 << 40))

    def test_a_killed_command_is_never_rerun(self):
        for rc in (137, -9):
            red = [("t", rc, 1.0, "FAILED x")]
            self.assertEqual(final_check.rerun_red(red, "/repo", {}, "", runner=mock.Mock(side_effect=AssertionError("rerun"))), (red, []))

    def test_a_timeout_is_still_a_timeout(self):
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdout=subprocess.PIPE) as p:
            self.addCleanup(p.kill)
            with self.assertRaises(subprocess.TimeoutExpired):
                run_memory.communicate(p, 0.7, lambda: [p.pid], lambda: SMALL_MB)
            p.kill()


if __name__ == "__main__":
    unittest.main()
