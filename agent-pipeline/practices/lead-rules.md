# Lead rules for the pipeline

Read this when you change the pipeline from a project session, plan a fix for a pipeline problem, or sync installed pipeline config.

1. Pipeline changes only in the source repo, on a `stage/<feature>` branch from `master`, merged by PR. Reapply to the installed config with the repo sync script. Never edit the installed copy by hand: edits are lost and unreviewed. Use a worktree when the checkout sits on another branch.
2. A permanent fix for any pipeline problem seen in any project goes into the claude-safe plan as a task or phase (`cs-plan phase --after P` or `cs-plan task`), not only into a lessons note or a lead workaround. Check the live `Plan.md` first.
3. claude-safe drivers run through the auto-mode wrapper by default (permission mode auto), because acceptEdits blocks a task's test command with another prefix in headless sessions. Never use the wrapper for other projects without asking. The addendum documents the wrapper.
4. Sync from a working stage branch is allowed when a phase just finished green and no driver is mid-step. Use a detached worktree of the branch, run the provision script with `--only claude-config`, run `rehost.py`, then remove the worktree. Never run `host_agents.py --apply`. Tell the owner which branch was synced.
5. Keep pipeline changes portable to the Docker image: no VM-only paths or assumptions in code or agent prompts. Do not list rebuild steps afterwards. Never run or list the Docker image test suite as pending.
6. Stale docs and tests are fixed in the same pass. After each stage, compare docs, decisions, module notes and tests with what the run measured. Add a new decision entry instead of rewriting old text. Gates for this are planned as a follow-up.
7. In the lead session run `lp find` or `lp nav` before Grep, Glob or grep through Bash, as the agent files do. Run `lp` in its own call: never chain lp after cd or ';' (one call each).
8. Run every driver plainly, never piped: `cs-wave run`, `cs-plan run` and `scripts/pipeline_auto.py` print live output to the owner's terminal bottom line. A pipe through tail, head, grep or cut hides that output until the driver exits; a piped `cs-plan` once exited 0 with no output and no plan. Start the driver in the background (item 15) and read the result afterwards from the task output file.
9. Use `git -C <dir> <args>`, never `cd <dir> && git ...`: the Bash hook denies the `cd` form.
10. A named test file that matches no file fails the ptest run: see `unmatched_patterns` in `agent-pipeline/tools/ptest.py`.
11. Each `each` entry in the gate config needs a non-empty `glob` and `cmd`: see `each_of` in `agent-pipeline/tools/pipeline/configuration/project.py`.
12. The feature retro shows failed `nav` calls as one language server line: see `lsp_health_line` in `agent-pipeline/tools/retro/feature_retro.py`.
13. The fix-plan test brief names the newest final-test report (the last one in the event log): see `agent-pipeline/tools/pipeline/phases.py`.
14. A planner run stays a background job after `cs-plan run` returns. Read `cs-plan check` only after `GAPS.md` settles (the plan-review pass has finished); a check run earlier reads a gaps file that is still changing.
15. Launch the driver (`scripts/pipeline_auto.py`, `cs-wave`) through the Bash tool with `run_in_background`, never a plain `&`: with no terminal the launcher prints its launch note (`NO_TERMINAL_NOTE`) and a plain `&` ends the stage with its session.
