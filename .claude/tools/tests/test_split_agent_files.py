"""Split pin for localmodel.agent_files (task-17, part B).

The tool implementations of the explorer loop (_lp, _repo_rel, _Final, _NAV_ARGS, _tool_bash, _tool_git, _tool_read, _tool_out, run_tool) moved to localmodel.agent_files_rules. agent_files re-exports every name it had, so callers and tests keep working.

Pins: every current name importable from agent_files; the moved functions are defined in agent_files_rules and re-exported by identity; both files stay under 500 lines.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import agent_files as af
from localmodel import agent_files_rules as rules

GROUP_FUNCS = ("_lp", "_repo_rel", "_tool_bash", "_tool_git", "_tool_read", "_tool_out", "run_tool")
GROUP = (*GROUP_FUNCS, "_Final", "_NAV_ARGS")
NAMES = (
    *GROUP,
    "HERE",
    "MAX_TURNS",
    "BUDGET_S",
    "MAX_TOOL_ERRORS",
    "MAX_PER_CATEGORY",
    "KEEP_RESULTS",
    "HEAD_CHARS",
    "LEDGER_MAX",
    "PATH_RE",
    "STATS",
    "CALL_TIMEOUT_S",
    "MAX_RESULT",
    "READ_LINES",
    "THINKING",
    "TOOLS",
    "GIT_OK",
    "BOXES",
    "LSP",
    "_ORDER",
    "PROMPT",
    "_post",
    "_category_items",
    "_json_items",
    "_known_entry",
    "parse_files",
    "arch_map",
    "describe",
    "note_files",
    "ledger_files",
    "_end_state",
    "with_ledger",
    "_call_descriptions",
    "_is_result_turn",
    "trim_results",
    "_head",
    "_timed",
    "_text_of",
    "_final_answer",
    "_run_calls",
    "_is_last",
    "_log_said",
    "agent_files",
    "gitx",
    "swallowed",
    "short_flag",
)
HERE = os.path.dirname(os.path.abspath(__file__))
LOCALMODEL = os.path.join(os.path.dirname(HERE), "localmodel")


def _lines(name: str) -> int:
    with open(os.path.join(LOCALMODEL, name), encoding="utf-8") as fh:
        return sum(1 for _ in fh)


class AgentFilesSplitTest(unittest.TestCase):
    def test_every_current_name_importable_from_agent_files(self):
        self.assertEqual([n for n in NAMES if not hasattr(af, n)], [])

    def test_moved_functions_are_defined_in_rules(self):
        for name in GROUP_FUNCS:
            with self.subTest(name=name):
                self.assertEqual(getattr(rules, name).__module__, rules.__name__)

    def test_agent_files_reexports_the_moved_group_by_identity(self):
        for name in GROUP:
            with self.subTest(name=name):
                self.assertIs(getattr(af, name), getattr(rules, name))

    def test_both_files_under_500_lines(self):
        self.assertLess(_lines("agent_files.py"), 500)
        self.assertLess(_lines("agent_files_rules.py"), 500)


if __name__ == "__main__":
    unittest.main()
