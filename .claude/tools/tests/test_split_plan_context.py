"""Split pin for localmodel.plan_context (task-17, part A).

The local-model naming group (_name_section, _save_cache, _load_cache, _batch_files, FALLBACK_BUDGET_S, _section_votes, model_files) moved to localmodel.plan_context_parts. plan_context re-exports every name it had, so callers and tests keep working.

Pins: every current name importable from plan_context; the moved functions are defined in plan_context_parts and re-exported by identity; both files stay under 500 lines.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import plan_context as pc
from localmodel import plan_context_parts as parts

GROUP_FUNCS = ("_name_section", "_save_cache", "_load_cache", "_batch_files", "_section_votes", "model_files")
GROUP = (*GROUP_FUNCS, "FALLBACK_BUDGET_S")
NAMES = (
    *GROUP,
    "DESCRIBED",
    "_read",
    "all_recall",
    "code_files",
    "context_paths",
    "covered",
    "doc_mentions",
    "find_context_file",
    "group_of",
    "indexed_repos",
    "live_recall",
    "modified_files",
    "named_count",
    "pack_paths",
    "pack_sections",
    "pick_root",
    "task_info",
    "top_line",
    "sections",
    "NAMING_HEAD",
    "NAMING_ASK",
    "naming_key",
    "BATCH_ASK",
    "BATCH_THINKING",
    "_name_batch",
    "_listed_files",
    "_path_of",
    "OUTLINED",
    "_test_leads",
    "_unique_hit_files",
    "_lead_sections",
    "_goal_one",
    "_why_lines",
    "_explore_one",
    "_write_explore_log",
    "SEED_DEADLINE_S",
    "SEED_FIND",
    "SEED_LOG",
    "SEED_COMMITS",
    "REQUEST_PATH_RE",
    "_co_changed",
    "seed_leads",
    "explore_context",
    "goal_context",
    "_repo_header",
    "_explore_digest",
    "_model_digest",
    "_phase_digest",
    "PHASE_CACHE",
    "DEGRADED_MARKERS",
    "_phase_key",
    "phase_context",
    "main",
    "CTX_DEFAULTS",
    "ctx_config",
    "ensure_index",
    "pick_roots",
    "stage_context",
    "lp",
    "gitx",
    "time",
    "hit_file",
    "swallowed",
)
HERE = os.path.dirname(os.path.abspath(__file__))
LOCALMODEL = os.path.join(os.path.dirname(HERE), "localmodel")


def _lines(name: str) -> int:
    with open(os.path.join(LOCALMODEL, name), encoding="utf-8") as fh:
        return sum(1 for _ in fh)


class PlanContextSplitTest(unittest.TestCase):
    def test_every_current_name_importable_from_plan_context(self):
        self.assertEqual([n for n in NAMES if not hasattr(pc, n)], [])

    def test_moved_functions_are_defined_in_parts(self):
        for name in GROUP_FUNCS:
            with self.subTest(name=name):
                self.assertEqual(getattr(parts, name).__module__, parts.__name__)

    def test_plan_context_reexports_the_moved_group_by_identity(self):
        for name in GROUP:
            with self.subTest(name=name):
                self.assertIs(getattr(pc, name), getattr(parts, name))

    def test_both_files_under_500_lines(self):
        self.assertLess(_lines("plan_context.py"), 500)
        self.assertLess(_lines("plan_context_parts.py"), 500)


if __name__ == "__main__":
    unittest.main()
