"""cs-qrun `--postgres`: the flag name and the pipeline.json keys that tell qrun how to start its own Postgres instance."""

QRUN_NO_MUTANT_MSG = "qrun: mutation gate is green on {tree}, which has no uncommitted change: no mutant was tested"  # first output line when a mutation run is green on a clean tree; {tree} is the git top level
