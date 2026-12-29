"""Return annotations on the public defs of the typing groups (merged from test_typing_g1, g3..g7): every def not starting with `_` in a module or class body names its return type."""

import ast
import os
import unittest

PIPELINE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline")
MODULES = (
    # group 1
    "worktree.py",
    "worktree_base.py",
    "worktree_marks.py",
    "worktree_merge.py",
    # group 3 and 4
    "plan_files.py",
    # group 5
    "plan_rules.py",
    "plan_rules_done.py",
    "plan_rules_gates.py",
    "plan_lint.py",
    # group 6
    "briefs.py",
    "briefs_leads.py",
    "briefs_notes.py",
    "pr_ops.py",
    "pr_checks.py",
    "pr_land.py",
    "pr_release.py",
    # group 7
    "steps.py",
    "steps_history.py",
    "steps_docfix.py",
    "steps_verify.py",
    "steps_finaltest.py",
    "steps_env.py",
    "steps_dispatch.py",
    "steps_gate.py",
    "steps_review.py",
    "steps_phase.py",
)


def unannotated_public(source):
    """-> names of the module-level and method defs in SOURCE, not starting with `_`, that have no return annotation."""
    tree = ast.parse(source)
    found: list[str] = []
    for parent in ast.walk(tree):
        if isinstance(parent, (ast.Module, ast.ClassDef)):
            found.extend(
                node.name
                for node in parent.body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_") and node.returns is None
            )
    return found


class ReturnAnnotations(unittest.TestCase):
    def test_public_defs_have_return_annotation(self):
        for name in MODULES:
            with self.subTest(module=name), open(os.path.join(PIPELINE, name), encoding="utf-8") as fh:
                self.assertEqual(unannotated_public(fh.read()), [], f"{name}: public def without a return annotation")

    def test_checker_flags_missing_annotation(self):
        src = "def f(x) -> int:\n    return x\n\ndef g(x):\n    return x\n\ndef _h(x):\n    return x\n\nclass C:\n    def m(self):\n        return 1\n"
        self.assertEqual(unannotated_public(src), ["g", "m"])


if __name__ == "__main__":
    unittest.main()
