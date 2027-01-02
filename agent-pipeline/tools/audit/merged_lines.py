"""The Test lines of every merged task of a stage, run by final_check at the final test and before the stage lands. Not the lines that run a proof script of
an examiner: exam_last.late_steps judges those, as a fault that came back ends its entry as not met and opens no fix plan."""

import time

import testrun
from pipeline import merged_tests
from pipeline.configuration import TEST_ENV_KEY
from pipeline.configuration.exam_fixes import PROOF_LINE_MARK


def run(a_dir, stage, cfg, repo) -> tuple[list[tuple], list[str]]:
    """-> (results as run_all gives them, notes) of the Test lines of all merged tasks of the stage, run once on the merged tree. Nothing for fewer than
    UNION_MIN_TASKS tasks. An unreadable merged-task record raises RuntimeError."""
    merged = merged_tests.merged_set(a_dir, stage) if stage else []
    if len(merged) < merged_tests.UNION_MIN_TASKS:
        return [], []
    if merged_tests.full_is_current(a_dir, stage, repo):
        return [], [f"Test lines of {len(merged)} merged tasks: nothing changed since they were all green"]
    texts = merged_tests.briefs(a_dir, stage, merged)
    cmds = list(dict.fromkeys(c for text in texts for c in testrun.test_lines(text) if PROOF_LINE_MARK not in c))
    started, tested = time.monotonic(), merged_tests.heads(repo)
    results, notes = testrun.run_every_merged_line(repo, cmds, testrun.slots_of("\n".join(texts), cfg), cfg.get(TEST_ENV_KEY) or {})
    if not any(rc for _c, rc, _s, _t in results):
        merged_tests.mark_full(a_dir, stage, tested)
    return results, [*notes, f"Test lines of {len(merged)} merged tasks: {time.monotonic() - started:.1f}s"]
