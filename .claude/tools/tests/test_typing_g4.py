"""Return annotations, group 4: the remaining public defs of pipeline/plan_files.py (after the first 24 of group 3) declare a return type; none is left unannotated."""

import ast
import os
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLAN_FILES = os.path.join(TOOLS, "pipeline", "plan_files.py")

GROUP = [
    "started_tasks",
    "tasks_path",
    "read_entries",
    "bullet",
    "graph_line",
    "write_tasks",
    "declared_ui",
    "title_says_ui",
    "mark_ui",
    "init_stage",
    "path_modes",
    "paths_in",
    "is_line_based",
    "wave_conflict",
    "task_affected_tests",
    "task_type",
    "task_type_of",
    "task_inputs",
    "task_outputs",
    "task_paths",
    "task_path_modes",
    "with_qrun",
    "set_task_field",
    "add_test_line",
    "depends_line",
    "set_depends_line",
    "render_task",
]


def _tree():
    with open(PLAN_FILES, encoding="utf-8") as fh:
        return ast.parse(fh.read(), PLAN_FILES)


def _public_defs(tree):
    return [n for n in tree.body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")]


class TypingGroup4Test(unittest.TestCase):
    def test_group_is_the_public_defs_after_the_first_24(self):
        public = [n.name for n in _public_defs(_tree())]
        self.assertEqual(public[-len(GROUP) :], GROUP)  # phase_ref and its siblings moved to plan_phases.py

    def test_every_group_def_has_return_annotation(self):
        defs = {n.name: n for n in _public_defs(_tree())}
        missing = [name for name in GROUP if defs[name].returns is None]
        self.assertEqual(missing, [])

    def test_no_public_def_lacks_return_annotation(self):
        missing = [n.name for n in _public_defs(_tree()) if n.returns is None]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
