"""cs-qrun: the limits and texts of its short result."""

QRUN_MIN_LINES = 2  # the least `--max-lines` takes: the verdict line and where the rest is

QRUN_NO_MUTANT_MSG = "qrun: mutation gate is green on {tree}, which has no uncommitted change: no mutant was tested"  # first output line when a mutation run is green on a clean tree; {tree} is the git top level
