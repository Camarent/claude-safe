"""Merge and gate step names, merge keys, the merge gate report marks and the report event of a closed ladder
of the batch merge (merge_wave, graph_merge_steps)."""

MERGE_CONFLICT_MARK = "merge conflict"  # merge_wave.py report text for a git conflict

MERGE_FIX_TRIES = 2  # the setting `merge_fix_tries`: automatic merger rounds after a merge FAIL before the lead is asked (0 = ask at once, 1 = one round)

MERGE_RED_MARK = (
    "tests are red after the merge"  # merge_wave.py report line for a red gate (not a conflict): graph.py dispatches a fix-gate dev, not the merger
)

GATE_NOT_START_RC = 127  # final_check result rc of a gate that did not start (shell "cannot run" code): with GATE_NOT_START_MARK at the start of its text

CANNOT_RUN_RCS = (126, GATE_NOT_START_RC)  # exit codes of a shell for a command it cannot start: the check did not run, so it is not red

GATE_NOT_START_MARK = "gate could not start"  # final_check result text of a gate whose pipeline script is missing or cannot be spawned: an infrastructure block, never "tests are red" (merge_wave._gate_step)

BATCH_KEY_PREFIX = "b"  # merge key of a batch: b<k>, k = 1 + the highest batch number in the log (graph_merge_steps.next_batch_key)

MERGE_KEY_STEP_PREFIX = "merge-"  # prefix of a merge ladder step id under its merge key b<k>: merge-<key>[<tag>]

# prefix of the step that resolves a conflict: merge-fix-<key>[<tag>], and for the rebase of a retried task merge-fix-<task>[<tag>]
MERGE_FIX_STEP_PREFIX = MERGE_KEY_STEP_PREFIX + "fix-"

MERGE_FIX_TASK_RE = rf"{MERGE_FIX_STEP_PREFIX}(task-\d+)(-\d+)?"  # the whole id of the second form; group 1: the task

FIX_GATE_KEY_STEP_PREFIX = "fix-gate-"  # prefix of a fix-gate step id under its merge key b<k>: fix-gate-<key>[<tag>]

MERGE_BATCH_STEP_PREFIX = MERGE_KEY_STEP_PREFIX + BATCH_KEY_PREFIX  # merge step id of a batch key: merge-b<k>, the first step of the batch's ladder

FIX_GATE_BATCH_STEP_PREFIX = FIX_GATE_KEY_STEP_PREFIX + BATCH_KEY_PREFIX  # fix-gate step id of a batch key: fix-gate-b<k>[<tag>]

MERGE_REPEAT_SUFFIX = r"(?:-\d+|-g\d+)*"  # repeat merge ids after the first step: -<k> (merger re-merge) or -g<k> (fix-gate dev), any number, repeated

CLOSE_WHY_REPAIR = "repair"  # why of the report event that merge_wave --close-batch records after a committed repair

CLOSE_ID_PREFIX = "close-"  # id prefix of that report event: close-merge-b<k>-<n>
