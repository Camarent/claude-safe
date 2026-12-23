import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import merge_wave
from pipeline.configuration import DONE, EV_SKIP
from pipeline.util import append_event, read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp

T1, T2, T3 = "task-1", "task-2", "task-3"
SUBJ = "fix(pipeline): repair the merge"


def sh(*cmd):
    subprocess.run(["git", *cmd], check=True, capture_output=True)


class MergeWaveMainTest(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/s")
        self.log = f"{self.t}/.work/s/orch.jsonl"
        with open(f"{self.t}/pipeline.json", "w") as f:
            json.dump({"repo": "main", "branch_work": "dev", "worktrees": True, "gates": [{"name": "t", "cmd": "true"}]}, f)
        with open(f"{self.t}/.work/s/TASKS.md", "w") as f:
            f.write(f"- {T1} first\n- {T2} second\n\n## Graph\nwave 1: {T1} {T2}\n")
        sh("-C", self.m, "init", "-q", "-b", "dev")
        with open(f"{self.m}/f", "w") as f:
            f.write("x")
        sh("-C", self.m, "add", "f")
        sh("-C", self.m, "commit", "-qm", "i")
        for t in (T1, T2):
            merge_wave._record_merged(self.t, "s", t)
        rep = f"{self.t}/.work/s/merge-w1-2.md"
        with open(rep, "w") as f:
            f.write("tests are red after the merge\n")
        append_event(self.log, {"ev": "report", "id": "m1", "task": "merge-w1-2", "role": "script", "verdict": "FAIL", "file": rep})

    def _main(self, *extra):
        """Run main() on the stage of this test; -> (exit code, captured stdout)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = merge_wave.main(["--dir", self.t, "--stage", "s", *extra])
        return code, out.getvalue()

    def test_close_wave_args_reach_close_wave_split_and_ordered(self):
        with unittest.mock.patch.object(merge_wave, "close_wave", return_value=(DONE, "ok")) as close:
            code, text = self._main("--close-wave", "1", "--subject", SUBJ, "--files", "a,b")
        close.assert_called_once_with(self.t, "s", 1, SUBJ, ["a", "b"])
        self.assertEqual(code, 0)
        self.assertIn("VERDICT: DONE", text)

    def test_close_wave_empty_files_is_an_empty_list(self):
        with unittest.mock.patch.object(merge_wave, "close_wave", return_value=(DONE, "ok")) as close:
            self._main("--close-wave", "2", "--subject", SUBJ)
        close.assert_called_once_with(self.t, "s", 2, SUBJ, [])

    def test_red_test_line_on_two_merged_briefs_fails_and_records_no_done(self):
        for t, cmd in ((T1, "true"), (T2, "false")):
            with open(f"{self.t}/.work/s/{t}.md", "w") as f:
                f.write(f"Predicted paths: f\nTest: {cmd}\n")
        with open(f"{self.m}/repair.txt", "w") as f:
            f.write("fixed\n")
        _, text = self._main("--close-wave", "1", "--subject", SUBJ, "--files", "repair.txt")
        self.assertIn("VERDICT: FAIL", text)
        done = [e for e in read_jsonl(self.log) if e.get("ev") == "report" and e.get("task") == "merge-w1" and e.get("verdict") == DONE]
        self.assertEqual(done, [])

    def test_wave_members_drop_skipped_and_manual_rows(self):
        with open(f"{self.t}/.work/s/TASKS.md", "w") as f:
            f.write(f"- {T1} first\n- {T2} second\n- {T3} third\n- ops-1 manual: restart the box\n\n## Graph\nwave 1: {T1} {T2} {T3} ops-1\n")
        evs = [{"ev": EV_SKIP, "task": T2}]
        members = merge_wave._wave_members(self.t, "s", 1, evs)
        self.assertEqual(members, [T1, T3])


if __name__ == "__main__":
    unittest.main()
