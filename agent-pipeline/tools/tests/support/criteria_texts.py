"""The entry, the two Done texts and the task file of a real plan-gap round: a reviewer called two right criteria a contradiction with the code."""

ENTRY = (
    "- L430 2026-12-31 [bug] metrics cap_hit compares num_turns (tool results) with the turn cap, so it reports cap hits that did not happen | done: cap_hit "
    "uses the answer count, as the warning does, with a test | src: review-unchecked | from: demo"
)
FIRST = (
    "C1: tools/metrics.py _add_optional sets cap_hit true only when the session's answer count (turn_warning.turns_of over session_totals.transcript_paths of "
    "its sid, the count the warning hook and turn_caps.reached_limit use) is at least turn_cap, or when claude itself reports cap_hit. C2: answers at the cap "
    "gives true; usage cap_hit true with no transcript gives true; no transcript and no cap_hit gives false; when turn_cap is unset, only a claude-reported "
    "cap_hit sets the field. C3: the answer count stands in one function in session_totals.py that both turn_caps.reached_limit and metrics use; "
    "test_turn_caps.py stays green. Mutation check: compare turns with the cap again, the C1 test goes red. Scope: only metrics.py changes."
)
REWRITTEN = (
    "C1: tools/metrics.py _add_optional sets cap_hit true only when the session answer count is above turn_caps.warn_turn(cap) - the same comparison the "
    "warning rule turn_caps.reached_limit makes - or when claude itself reports cap_hit. C2: a session whose answers cannot be counted (no transcript, answer "
    "count 0) with a cap set and no claude-reported cap_hit gives cap_hit true, the same rule as turn_caps.reached_limit; answers above warn_turn(cap) gives "
    "true; usage cap_hit true with no transcript gives true; when turn_cap is unset, only a claude-reported cap_hit sets the field. C3: the answer count "
    "stands in one function in session_totals.py that both turn_caps.reached_limit and metrics use; turn_caps.py reached_limit is rewired to that function "
    "(turn_caps.py is in this task paths) and test_turn_caps.py stays green. Scope: only metrics.py and turn_caps.py change."
)


def task(done, title="L430 cap_hit uses the answer count"):
    return f"# task-4: {title}\nPredicted paths: tools/metrics.py\n\nTest: x\nDone: {done}\nturns <= 25\n"
