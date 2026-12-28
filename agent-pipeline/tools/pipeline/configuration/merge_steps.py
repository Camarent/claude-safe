"""Merge and gate step names, merge keys, the merge gate report marks and the close-wave report event
of the wave merge ladder (merge_wave, graph_merge_steps)."""

MERGE_CONFLICT_MARK = (
    "merge conflict"  # merge_wave.py report text for a git conflict; with pipeline.json `merge_fix_conflict_only` only a report holding it gets a merger
)

MERGE_FIX_TRIES = 2  # pipeline.json `merge_fix_tries`: automatic merger rounds after a merge FAIL before the lead is asked (0 = ask at once, 1 = one round)

MERGE_RED_MARK = (
    "tests are red after the merge"  # merge_wave.py report line for a red gate (not a conflict): graph.py dispatches a fix-gate dev, not the merger
)

GATE_NOT_START_RC = 127  # final_check result rc of a gate that did not start (shell "cannot run" code): with GATE_NOT_START_MARK at the start of its text

GATE_NOT_START_MARK = "gate could not start"  # final_check result text of a gate whose pipeline script is missing or cannot be spawned: an infrastructure block, never "tests are red" (merge_wave._gate_step)

WAVE_KEY_PREFIX = "w"  # merge key of wave N: w<N>; its ladder ids are merge-w<N>, fix-gate-w<N> (the old ids)

BATCH_KEY_PREFIX = "b"  # merge key of a late batch: b<k>, k = 1 + the highest batch number in the log (graph_merge_steps.next_batch_key)

MERGE_STEP_PREFIX = (
    "merge-w"  # wave merge step id: merge-w<N>, the first step of the wave's merge ladder (the ladder of merge key w<N>; batch keys b<k> give merge-b<k>)
)

FIX_GATE_STEP_PREFIX = "fix-gate-w"  # fix-gate dev step id: fix-gate-w<N>[<tag>], the fix of a red merge gate of wave N

MERGE_KEY_STEP_PREFIX = "merge-"  # prefix of a merge ladder step id under any merge key: merge-<key>[<tag>], key w<N> (wave) or b<k> (late batch)

FIX_GATE_KEY_STEP_PREFIX = "fix-gate-"  # prefix of a fix-gate step id under any merge key: fix-gate-<key>[<tag>]

MERGE_BATCH_STEP_PREFIX = MERGE_KEY_STEP_PREFIX + BATCH_KEY_PREFIX  # merge step id of a batch key: merge-b<k>, the first step of the batch's ladder

FIX_GATE_BATCH_STEP_PREFIX = FIX_GATE_KEY_STEP_PREFIX + BATCH_KEY_PREFIX  # fix-gate step id of a batch key: fix-gate-b<k>[<tag>]

MERGE_REPEAT_SUFFIX = r"(?:-\d+|-g\d+)*"  # repeat merge ids after the first step: -<k> (merger re-merge) or -g<k> (fix-gate dev), any number, repeated; -p<k> and -late<k> never match

CLOSE_WHY_REPAIR = "repair"  # why of the report event that merge_wave --close-wave records after a committed repair

CLOSE_ID_PREFIX = "close-"  # id prefix of that report event: close-merge-w<N>-<k>
