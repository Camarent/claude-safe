# Agent pipeline

The agent pipeline turns a goal into planned work and runs it. A planner splits the goal into stages of small tasks. A driver runs each task as a fresh headless agent: a dev builds it in its own job worktree, a reviewer checks it, the wave merges, and the stage then passes its gates, audits and landing steps. You start the work and answer the stops; the driver runs the loop.

## The pipeline in five minutes

1. Write the goal to `.work/F/prompt.md` (F = the feature name): the goal, the decisions already made, and what is out of scope.
2. Plan it:

   ```
   cs-plan run --feature F --prompt-file .work/F/prompt.md
   ```

   The planner writes the stage (`TASKS.md`) or a phased `Plan.md`. Check the options with `cs-plan run --help`.
3. Run it, from the project root, in the session you keep as lead:

   ```
   /run-feature F
   ```

   This starts `cs-wave run F`. The driver runs in the background and the lead does not run its loop by hand. `cs-wave run NAME` is the same command in its plain form.
4. Read the stop when the driver exits blocked. It writes `BLOCKED.md` in the stage folder `.work/<stage>/`. Answer the ask, then start the driver again.
5. Use `cs-orch` for the state and for each step by hand:

   ```
   cs-orch retry --step STEP --note "what I changed"
   cs-orch skip --step STEP --note "why"
   ```

   A retry note names the file and what to change; the driver ignores a note that only states an intent. Every skip gets a backlog entry through `cs-backlog add` in the same pass, with the step, the reason and the evidence.

In this repo, `python3 -I scripts/pipeline_auto.py run NAME` starts the driver in auto permission mode. Use it for stages you run without a prompt for each command. The default permission mode blocks a task's test command with another prefix in headless sessions.

Aliases kept for one release: `cs-wave feature --feature F` and `cs-wave run --stage S` mean the same as `cs-wave run F`. Use `cs-wave run NAME` in new notes.

## Glossary

**Stage**: one planned unit of work. Its folder `.work/<stage>/` keeps `TASKS.md`, the run log `orch.jsonl`, the reports and any `BLOCKED.md`. A stage runs on one short-lived branch and lands by a squash merge.

**Wave**: a group of tasks that the review and the merge treat as one unit. A task starts once the tasks it depends on are merged. A wave is not a start barrier.

**Lead**: the main session that starts the driver, answers its stops and retries or skips steps. The lead does not write the task code and does not run the loop by hand.

**Ask**: a stop the driver cannot pass alone. The driver exits blocked with the open ask. The auto-fixer may try one fix first; the lead decides when the fix report says it needs the lead.

**Gate**: a command whose result decides without opinion, such as a test, `scripts/dev.sh check`, a count or a diff. A green gate and a reviewer PASS mean the task is done.

**Strata**: the optional local model for token-heavy work. It runs beside the normal session, and the steps that use it are skipped when it is down. See the local development practice in `practices/localdev.md`.

**BLOCKED**: the verdict of a step that cannot finish. The agent replies `BLOCKED: <reason>`. The driver stops at once and writes `BLOCKED.md`; the lead acts on the reason and retries the step.

**E1**: the rule that decides when a dev or a reviewer moves from Haiku to Sonnet. A task moves only on one of four events: a gate stayed red after the Haiku tries, a dev escalated, a reviewer escalated, or a merge fix ended BLOCKED or its re-merge failed. Without one of these events the task runs on Haiku. The rule is in `tools/pipeline/e1.py`.

**Escalation ladder**: the order in which work moves up. Haiku runs first, then Sonnet on an E1 event, then the lead. Rules E1 to E4 say when each step applies, and each escalation runs once per task and step.

## Installed files

The installed pipeline lives under `~/.claude`: agents in `~/.claude/agents`, practices in `~/.claude/practices`, and the pipeline tools in `~/.claude/tools`.
