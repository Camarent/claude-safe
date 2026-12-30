"""plan_done_exist.check: a Done or Test path must exist at the task's wave (`done-missing:`), and a DB test needs its DB env field (`db-env:`)."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_done_exist, plan_problem
from pipeline.configuration import DB_ENV_WARN_PREFIX, DONE_MISSING_PREFIX, DONE_SYMBOL_PREFIX
from tests.support.tmpdirs import tracked_mkdtemp

ME = "task-2"  # the task under check; asserts use these names, not literals
DEP = "task-3"  # a same-wave task that ME depends on
SAME = "task-4"  # a same-wave task that ME does not depend on
EARLIER = "task-1"  # a task of an earlier wave


def ent(tid, wave, depends=()):
    return {"id": tid, "wave": wave, "depends": list(depends)}


class DoneExist(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        self.put("src/engine.py", "x = 1\n")
        self.put("scripts/dev.sh", "#!/bin/sh\n")  # the runner every Test line names
        self.ents = [ent(EARLIER, 1), ent(ME, 2, [DEP]), ent(DEP, 2), ent(SAME, 2, [EARLIER])]  # SAME: same depth as ME, not a dependency of it
        self.task(EARLIER, "Predicted paths: src/early.py\n")
        self.task(DEP, "Predicted paths: src/dep.py\n")
        self.task(SAME, "Predicted paths: src/same.py\n")

    def put(self, rel, text):
        p = Path(self.repo, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def task(self, tid, text):
        Path(self.d, tid + ".md").write_text(text, encoding="utf-8")

    def check(self, text, tid=ME):
        self.task(tid, text)
        return plan_done_exist.check(self.d, tid, self.repo, self.ents)

    def test_a_done_path_missing_everywhere_is_an_error(self):
        out = self.check("Predicted paths: src/engine.py\nDone: src/nowhere.py holds the fix\n")
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(DONE_MISSING_PREFIX + " " + ME + ":"))
        self.assertIn("src/nowhere.py", out[0])

    def test_a_done_line_about_a_text_no_listed_file_holds_is_a_warning(self):
        self.put("src/engine.py", 'def run():\n    """Run one round."""\n')
        head = "Predicted paths: src/engine.py, src/new.py\nDone: "
        for done in ("C1 remove `old_cost`", "C1 the engine renames the helper `old_cost(x)` to `cost`", 'C1 the help text "Run all rounds" stays'):
            with self.subTest(done=done):
                out = self.check(head + done + "\n")
                self.assertEqual(len(out), 1, out)
                self.assertTrue(out[0].startswith(f"{DONE_SYMBOL_PREFIX} {ME}:"), out)
        self.assertEqual(plan_problem.KIND_LEVELS["done-symbol"], plan_problem.WARN)

    def test_a_done_line_about_a_text_that_exists_or_is_new_passes(self):
        self.put("src/engine.py", 'def run():\n    """Run one round."""\n')
        for done in ("C1 remove `run()`", 'C1 "Run one round" is unchanged', "C1 `new_cost` returns the cost"):
            with self.subTest(done=done):
                self.assertEqual(self.check(f"Predicted paths: src/engine.py\nDone: {done}\n"), [])
        self.assertEqual(self.check("Predicted paths: src/new.py\nDone: C1 remove `old_cost`\n"), [])  # nothing to read yet
        self.task(DEP, "Predicted paths: src/engine.py\nDone: C1 add `dep_made`\n")
        self.assertEqual(self.check("Predicted paths: src/engine.py\nDone: C1 replace `dep_made` by a table\n"), [])

    def test_a_test_path_missing_everywhere_is_an_error(self):
        out = self.check("Predicted paths: src/engine.py\nTest: pytest tests/test_gone.py\n")
        self.assertEqual(len(out), 1)
        self.assertIn("tests/test_gone.py", out[0])

    def test_a_path_in_the_repo_passes(self):
        self.assertEqual(self.check("Predicted paths: src/engine.py\nDone: src/engine.py has x\n"), [])

    def test_a_repo_path_not_predicted_by_this_task_passes(self):
        # the repo-exists branch alone: src/engine.py is in the repo, and not in any Predicted path
        self.assertEqual(self.check("Predicted paths: src/new.py\nDone: src/engine.py has x\n"), [])

    def test_a_missing_bare_lowercase_file_is_an_error(self):
        out = self.check("Predicted paths: src/engine.py\nDone: plan_gone.py holds the hook\n")
        self.assertEqual(len(out), 1)
        self.assertIn("plan_gone.py", out[0])
        self.assertEqual(plan_problem.KIND_LEVELS["done-missing"], plan_problem.ERROR)

    def test_a_capitalised_name_with_a_js_ext_is_not_a_path(self):
        self.assertEqual(self.check("Predicted paths: src/engine.py\nDone: Node.js and Chart.js load\n"), [])

    def test_a_new_test_file_named_by_bare_name_passes(self):
        self.assertEqual(self.check("Predicted paths: tests/test_new_x.py\nTest: scripts/dev.sh test test_new_x.py\n"), [])

    def test_a_new_test_file_named_by_quoted_glob_passes(self):
        self.assertEqual(self.check("Predicted paths: tests/test_new_x.py\nTest: scripts/dev.sh test '*test_new_x*.py'\n"), [])

    def test_a_new_test_file_named_by_quoted_name_glob_passes(self):
        # `*test_new_x*` has no extension, so _is_path rejects it: a bare name glob is never a done target,
        # so this form passes without consulting names_predicted
        text = "Predicted paths: tests/test_new_x.py\nTest: scripts/dev.sh test '*test_new_x*'\n"
        self.assertNotIn("*test_new_x*", plan_done_exist._targets(text))
        self.assertEqual(self.check(text), [])

    def test_a_new_test_file_named_by_full_path_passes(self):
        self.assertEqual(self.check("Predicted paths: tests/test_new_x.py\nTest: scripts/dev.sh test tests/test_new_x.py\n"), [])

    def test_a_test_name_matching_no_predicted_path_is_an_error(self):
        out = self.check("Predicted paths: tests/test_new_x.py\nTest: scripts/dev.sh test test_ghost.py\n")
        self.assertEqual(len(out), 1)
        self.assertIn("test_ghost.py", out[0])

    def test_a_path_in_this_tasks_predicted_paths_passes(self):
        self.assertEqual(self.check("Predicted paths: src/new.py\nDone: src/new.py exists\n"), [])

    def test_a_path_predicted_by_a_dependency_in_the_same_wave_passes(self):
        self.assertEqual(self.check("Predicted paths: src/engine.py\nDone: src/dep.py exists\n"), [])

    def test_a_path_predicted_by_an_earlier_wave_task_passes(self):
        self.assertEqual(self.check("Predicted paths: src/engine.py\nDone: src/early.py exists\n"), [])

    def test_a_path_predicted_by_a_same_wave_non_dependency_is_an_error(self):
        out = self.check("Predicted paths: src/engine.py\nDone: src/same.py exists\n")
        self.assertEqual(len(out), 1)
        self.assertIn("src/same.py", out[0])

    def test_a_symbol_with_a_dot_is_not_a_path(self):
        self.assertEqual(self.check("Predicted paths: src/engine.py\nDone: plan_done_exist.check errors\n"), [])

    def test_prose_with_a_slash_is_not_a_path(self):
        self.assertEqual(self.check("Predicted paths: src/engine.py\nDone: the input/output contract holds\n"), [])

    def test_a_db_test_without_a_db_env_field_gets_a_warning(self):
        out = self.check("Predicted paths: src/engine.py\nTest: cs-qrun -- pytest -k postgres\n")
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(DB_ENV_WARN_PREFIX + " " + ME + ":"))
        self.assertEqual(plan_problem.KIND_LEVELS["db-env"], plan_problem.WARN)

    def test_a_db_test_with_a_db_env_field_passes(self):
        text = "Predicted paths: src/engine.py\nTest: pytest -k postgres\nDB env: pg.sh env\n"
        self.assertEqual(self.check(text), [])

    def test_a_non_db_test_gets_no_db_warning(self):
        self.assertEqual(self.check("Predicted paths: src/engine.py\nTest: pytest -k plain\n"), [])
