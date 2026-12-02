# Mistral Vibe refusals: which layer refused three harmless calls

Replayed three bash calls of a Vibe session through the guard in the job worktree (replay root = worktree path). Scratch and state dirs: `.work/mistral-hardening/tmp/replay/scratch` and `.work/mistral-hardening/tmp/replay/state`.

Replay calls (Python, `sys.path` = `.claude/tools`, `from pipeline import vibe_confine as vc`):
- `vc.hook_main(["start", W, S, ST])`, then `os.makedirs(ST)` (start mode makes only the scratch dir).
- Per call: `data = {"tool_name": "file_system.bash", "tool_input": {"command": CMD}}` (the Vibe tool name; `BASH_TOOLS` lists it), then `vc.hook_main(["pre-tool", W, S, ST])` with `data` on stdin. Output saved as `callN.hook.out`.
- `vc.check(data, W, S)` and `vc.rewrite_command(CMD, W)` for the same command.
- `cs-plan` calls: `cs-plan check --stage mistral-hardening` run in the worktree (saved as `call2.cs-plan.out`), and the same with `--dir /home/cam/claude-safe` (saved as `call2.cs-plan-maindir.out`).

## Findings per call

1. `cd <worktree> && grep -rn needle docs` (leading cd, then recursive grep).
   Refusing layer: `vibe_confine._bash_reason`, through its `_recursive_reason` rule. The cd segment is allowed; the grep segment is refused.
   Evidence: `hook_main` printed `deny`, reason "`grep` with a recursive option needs an approval that this run cannot give, so it is refused. Do not retry it in another form. ..." (`call1.hook.out`). `check` returned the same text. `rewrite_command` returned None (no change).

2. `cs-plan check --stage mistral-hardening` (stage option).
   Refusing layer: none of the guard layers. `check` returned "" and `hook_main` printed nothing (`call2.hook.out` holds no deny), so the hook allows the call.
   Real cause: `cs-plan` resolves `--stage S` under `--dir` (default `.`) through `stage_dir` in `plan_files.py`, which calls `resolve_stage(a.dir, a.stage, strict=False, phases=True)`. In the worktree the command prints "`<worktree>/.work/mistral-hardening/TASKS.md` missing" and exits 2 (`call2.cs-plan.out`). With `--dir /home/cam/claude-safe` it prints "OK 6 tasks" and exits 0 (`call2.cs-plan-maindir.out`).

3. `grep -rn needle <abs worktree path>/docs` (recursive grep on an absolute path inside the worktree).
   Refusing layer: `vibe_confine._bash_reason` through `_recursive_reason`, the same rule as call 1. The rule looks at the recursive option, not at the path.
   Evidence: `hook_main` printed the same deny as call 1 (`call3.hook.out`). `check` returned it. `rewrite_command` returned None.

## Existing evidence of refusals

- `/tmp/vibe-probe-*/scratch/vibe-home-*/vibe-blocked.jsonl` (from earlier guard probes, not this stage): six refusals. Five are `git push` denials. One is `grep -rn needle docs`, refused with the `_recursive_reason` text.
- Vibe journals under `/home/cam/.vibe/logs/session` show `approvalType: always` for the bash calls of the mistral-provider stage. No journal names `mistral-hardening`.

## Journal of the phase-5 run

No journal found. No `mistral-hardening` phase directory or Vibe journal exists, so the phase-5 run has no role in this finding.

## Fix

Calls 1 and 3: the refusal is the intended `_recursive_reason` rule. Task-2 and task-3 change this path (leading cd strip, in-worktree absolute grep), not the rule itself.

Call 2: not guard. The hook allows the call. The failure is `resolve_stage` (called from `stage_dir` in `plan_files.py`) resolving the stage under `--dir` (default `.`), which is the worktree. Fix belongs in the caller or the default for `--dir`, not in `vibe_confine`. Do not widen write or reach outside the worktree to fix it.
