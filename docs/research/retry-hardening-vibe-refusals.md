# Vibe refusals for dev sessions (client-cloud phase 2)

Source: the `provider_fallback` rows of the phase 02-server-cleanup `orch.jsonl` in the client-cloud project-x checkout. The per-call refused-call log (`vibe-blocked.jsonl`, the state dir of a vibe session) is not kept for these dispatches, so the logged `error` text is the only record of the refused commands. That text is cut at about 400 characters, so only the first refused command of each dispatch is visible; the other refused calls of the same dispatch are unknown.

Rules named below are in `vibe_confine.py` (`_cd_reason`, `_recursive_reason`, `_bash_reason`) and `vibe_confine_rules.py` (`RECURSIVE_GREPS`, `CD_SEGMENT_RE`).

## C1: blocked dispatches (5 tool calls refused, fallback to claude)

| Dispatch | Task | Visible first refused command | Refusing rule (inferred; log names none) | Candidate rule (unverified) | Dev needs it |
|---|---|---|---|---|---|
| a155 | task-12 | `cd <project-x main checkout> && git -C . log --oneline -8 ...; git branch -a \| head; git log ...` | inferred: `_cd_reason`: the `cd` leaves the job worktree | none | No. The same git queries run in the worktree, which shares the refs. |
| a249 | task-26 | `cd <worktree>/task-26/project-x && grep -rn "KATA_TARGETS\|build_router\|\[targets\]" worker/ --include=* ...` | Not named: the logged text is cut before the refusing segment | `_recursive_reason` (a `cd` before a pipe makes the grep cwd unknown) | Yes: a symbol search inside the worktree. Allowed form: a recursive grep with relative operands and no `cd` before a pipe, or the Grep tool. |
| a266 | task-26 | `cd <worktree>/task-26/project-x && grep -rn "model_error" core/ worker/ 2>/dev/null \| grep -v ".venv" \| hea...` | Not named: the logged text is cut before the refusing segment | `_recursive_reason`, same as a249 | Yes: same as a249. |
| a378 | final-docs | `cd <project-x main checkout> && grep -rn '"links"...' tools/*.py tools/*.json scripts/ ... \| head -20; echo ===; head -50 script...` | inferred: `_cd_reason`: the `cd` leaves the job worktree. | none | No. The docs step reads files in the worktree only. |

Claude fallback cost for these four: a155 $0.140, a249 $0.581, a266 $0.200, a378 $0.057 (sum $0.98, as the phase retro digest states).

## C2: no-VERDICT dispatches (vibe report had no VERDICT line)

| Dispatch | Task | Vibe error (orch row) | Vibe seconds | Claude fallback result |
|---|---|---|---|---|
| a51 | task-7 | `vibe report has no VERDICT line: no report file` | 105.7 | DONE, $0.123 |
| a70 | task-8 | `vibe report has no VERDICT line: no report file` | 45.1 | DONE, $0.063 |
| a255 | task-26 | `vibe report has no VERDICT line: no report file` | 55.1 | DONE, $0.061 |

Session tail: not recoverable. The orch rows record only "no report file". Checked on this machine: no session dir under `~/.vibe/logs/session/unified` has an mtime after epoch 1796790000 (2026-12-09 04:20 UTC), which is before the first of these dispatches (a51 at 05:28 UTC). So the vibe session that ran for each of these three dispatches is not on this machine. The other machines that ran the stage were not checked: the stage files name no host for a51, a70 or a255, and this run had no way to reach other machines. Gap open: the session tails of a51, a70 and a255 are not in this note and need the lead's acceptance or a lookup on the machines that ran phase 02.

## Open

- The rule for a249 and a266 is not pinned: the logged text is cut before the segment that refused.
- The pipeline should keep the full refused-call text per dispatch (not 400 characters) so the next note can name each rule.
