# Research task trial

Trial of one research task, end to end, through `cs-plan`. It shows how a `Type: research` task
is planned, what the checker accepts, and which gaps the trial found. The fixes for the gaps are
in the stage tasks that follow this trial.

## Plan shape

- Task A (research): `Type: research`, one tracked output `Outputs: docs/research-findings.md`.
  It collects facts from the repo; it writes no code.
- Task B (consumer): depends on task A and names the output in its inputs:
  `Inputs: after:task-A:docs/research-findings.md`.

## cs-plan commands used

```
cs-plan task --type research --outputs docs/research-findings.md ...   # task A
cs-plan task --inputs after:task-A:docs/research-findings.md ...       # task B, depends on A
cs-plan check                                                          # validate the stage
```

`cs-plan task` takes `--type`, `--outputs` and `--inputs` since task-1 of this stage. Before that
the flags did not exist.

## Gaps found

1. `cs-plan task` could not write `Type:`, `Outputs:` or `Inputs:` headers, so `cs-plan check`
   said OK without validating a research task. Fixed by task-1 (`--type`, `--outputs`, `--inputs`).
2. The research trigger table lived only in `.claude/agents/architect.md`. Moved to
   `.claude/practices/planning.md` by task-3 and named by the architect by task-4.
3. No `cs-plan` command writes the `Carried` section of a stage's `TASKS.md`; it is written by hand.
   Left open: not in this stage's scope.

## Checker

The trial found no gap in the one-output and consumer rules of `check_research` in
`.claude/tools/pipeline/plan_research.py`: a research task with one tracked output and a consumer
that names it passes. A later change added one rule: `check_research` reports a research task
whose Goal needs web access (`RESEARCH_WEB_RE`), because scout has none; such a step belongs in
an ops-N task where the lead runs the researcher agent. `check_research` also reports a research
task whose Predicted paths name any file besides its `Outputs:` path: a research task that writes
files is a dev task.

Research briefs cite upstream files by full repo-relative path and the word `line`, as in
`upstream/pkg/file.go line 87`. Never write the path, a colon and the line number: the docs cite
check fails on that form when the upstream file is not in the repo.
