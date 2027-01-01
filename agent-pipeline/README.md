# Agent pipeline

The agent pipeline turns a goal into planned work and runs it. A planner splits the goal into stages of small tasks. A driver runs each task as a fresh headless agent: a dev builds it in its own job worktree, a reviewer checks it, a merge batch lands it, and the stage then passes its gates, audits and landing steps. You start the work and answer the stops; the driver runs the loop.

## Quickstart on a fresh project

Use these steps on a git repo that has no pipeline yet. They follow the prepare-repo skill. Step 3 writes local files and step 4 adds pipeline.json by hand; the plan run in step 7 and the driver run in step 8 call models and cost tokens.

1. Install the pipeline into `~/.claude` from your clone of this repo: `scripts/sync-claude-config.sh --apply` (see the install steps in the root README).
2. Check the repo. This lists what is missing, exits 1 and changes nothing:

   ```
   cs-prepare-repo --check --dir <repo>
   ```

3. Write the local files. Read every `report:` line the write run prints and fix the named item by hand:

   ```
   cs-prepare-repo --dir <repo>
   ```

4. Put a minimal settings block in `<repo>/pipeline.json`. The file is git-excluded. The one gate is a placeholder: set `cmd` to your own test command. The placeholder runs `python3 -m pytest`, so the check exits 1 with `No module named pytest` unless python3 can import pytest; install pytest for python3, or set `cmd` to a command that needs only the standard library. Then check that the JSON parses, and run the check again; it must exit 0:

   ```json
   {
     "worktrees": true,
     "gates": [
       {"name": "test", "cmd": "python3 -m pytest -q"}
     ]
   }
   ```

   `worktrees` lets parallel tasks each work in their own checkout.

   ```
   python3 -c 'import json;json.load(open("pipeline.json"))'
   cs-prepare-repo --check --dir <repo>
   ```

5. Commit the ignore file, so the tree is clean for the plan run. Only `.gitignore` changes; the pipeline files stay local:

   ```
   git add .gitignore
   git commit -m "chore: prepare repo for the pipeline"
   ```

6. Write the goal to `.work/F/prompt.md` (F = the feature name) by [practices/feature-prompt.md](practices/feature-prompt.md), with the test command in the goal (the gate cmd of `pipeline.json`), so the planner writes a Test line that can run.
7. Plan it. The planner calls a model and writes the stage:

   ```
   cs-plan run --feature F --prompt-file .work/F/prompt.md
   cs-plan check --stage F
   ```

   The plan run writes one stage folder `.work/F`, which has no `Plan.md`; `--feature` checks a multi-stage plan and fails here with `Plan.md missing`.

8. Run it from the project root, in the session you keep as lead: `/run-feature F`. It starts `cs-wave run F` in the background. With no lead session, run `cs-wave run F` from the project root.
9. Read a stop in `.work/<stage>/BLOCKED.md`. Answer the ask, then start the run again.

Cost: a plan run and a driver run spend model tokens, one headless agent per task and review. Read the stage's `TASKS.md` before step 8, and keep the first stage small.

## The pipeline in five minutes

1. Write the goal to `.work/F/prompt.md` (F = the feature name): the goal, the decisions already made, and what is out of scope ([template and checklist](practices/feature-prompt.md)).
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

The auto-mode script `scripts/pipeline_auto.py` exists in this repo only. Here, `python3 -I scripts/pipeline_auto.py run NAME` starts the driver in auto permission mode. Use it for stages you run without a prompt for each command. The default permission mode blocks a task's test command with another prefix in headless sessions.

Aliases kept for one release: `cs-wave feature --feature F` and `cs-wave run --stage S` mean the same as `cs-wave run F`. Use `cs-wave run NAME` in new notes.

## Glossary

**Stage**: one planned unit of work. Its folder `.work/<stage>/` keeps `TASKS.md`, the run log `orch.jsonl`, the reports and any `BLOCKED.md`. A stage runs on one short-lived branch and lands by a squash merge.

**Plan form**: a plan's `TASKS.md` with the header line `Graph: depends` names each task's `Depends:` list; the driver runs the tasks in that dependency graph. A task starts once the tasks it depends on are merged.

**Merge batch**: the tasks one merge step lands together, under a key `b<k>`. A merge batch is not a start barrier: it does not hold back a task whose dependencies are merged.

**Lead**: the main session that starts the driver, answers its stops and retries or skips steps. The lead does not write the task code and does not run the loop by hand.

**Ask**: a stop the driver cannot pass alone. The driver exits blocked with the open ask. The auto-fixer may try one fix first; the lead decides when the fix report says it needs the lead.

**Gate**: a command whose result decides without opinion, such as a test, `scripts/dev.sh check`, a count or a diff. A green gate and a reviewer PASS mean the task is done.

**Strata**: the optional local model for token-heavy work. It runs beside the normal session, and the steps that use it are skipped when it is down. See the local development practice in `practices/localdev.md`.

**BLOCKED**: the verdict of a step that cannot finish. The agent replies `BLOCKED: <reason>`. The driver stops at once and writes `BLOCKED.md`; the lead acts on the reason and retries the step.

**E1**: the rule that decides when a dev or a reviewer moves from Haiku to Sonnet. A task moves only on one of four events: a gate stayed red after the Haiku tries, a dev escalated, a reviewer escalated, or a merge fix ended BLOCKED or its re-merge failed. Without one of these events the task runs on Haiku. The rule is in `tools/pipeline/e1.py`.

**Escalation ladder**: the order in which work moves up. Haiku runs first, then Sonnet on an E1 event, then the lead. Rules E1 to E4 say when each step applies, and each escalation runs once per task and step.

## Installed files

The installed pipeline lives under `~/.claude`: agents in `~/.claude/agents`, practices in `~/.claude/practices`, and the pipeline tools in `~/.claude/tools`.
