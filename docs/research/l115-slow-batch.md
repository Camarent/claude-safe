# L115: the two gate stalls and the dependency chains of batch 020024

Question: why did batch `backlog-auto-20261226-020024` stall twice on task gates, and which depends chains made its phases long.

Result: both stalls are inferred to be a wait for a host-wide gate slot in the task-gate step (`taskgates.py`, `gate_slots.held`), from the heartbeat lines and the slot caps. The logs do not name the slot holder, so the holder is `not recoverable`. The longest chains are 11 tasks (02-cleanup), 15 tasks (03-names-lines) and 8 tasks (01-checks-review); the chain links that share only a doc or test file are listed per phase below.

## Inspected

Batch folder `.work/backlog-auto-20261226-020024` (main checkout work folder): `loop.log`, `driver.log`, `phases/*/orch.jsonl`, `phases/*/TASKS.md`, `phases/*/task-N.md`. `phases/*/gate.jsonl` and `metrics.jsonl` (batch and phase): not used; the stall times come from `loop.log` and `orch.jsonl`.

## C1: the two stalls

Both stalls are the task-gate step `tools/audit/taskgates.py --stage` (`script start: step task-N ... taskgates.py`). The step waits in `gate_slots.held` before its gate commands run; its only log line while it waits is `script heartbeat: <n>s of 3600s, still running`.

| Stall | Phase | Dispatched (UTC) | Last report (UTC) | Length | Waiting step | Cause |
|---|---|---|---|---|---|---|
| 1 | 01-checks-review | 02:59:43 (`orch.jsonl` ids a14-a19; `loop.log`: `script start: step task-1 at 02:59:43`) | 03:19:33 (`orch.jsonl` reports a14-a19) | 1190 s (19 min 50 s) | `taskgates.py` task gates for task-1, task-10, task-13, task-15, task-16, task-17 | six task gates started together; they queue for the host-wide heavy gate slot |
| 2 | 02-cleanup | 06:30:40 (`orch.jsonl` ids a14-a19; `loop.log`: `script start: step task-1 at 06:30:17` testrun) | 06:47:34 (`orch.jsonl` report of task-3 / task-4 / task-5 / task-1 script rows) | 1014 s (16 min 54 s) | `taskgates.py` task gates for task-1 to task-6 | same: six task gates of one batch queue for the slots |

Evidence for the cause:
- `loop.log` lines after the first progress line (batch 1 of 8, none of 20 tasks done, six scripts): six `taskgates.py` starts at 02:59:43, then heartbeats up to `300s of 3600s`. The `testrun.py` steps of the same tasks finished in 25 s to 100 s (`script result: DONE in ... testrun.py`), so the gate commands were not the slow part.
- `loop.log` lines 1450-1455 show the same pattern for 02-cleanup at 06:30: `testrun.py` starts for task-1, task-2, task-3, task-6, task-4 and task-5 at 06:30:17, then the task-gate steps wait. (`driver.log` has no 06:30 lines.)
- The slot caps are in `tools/pipeline/configuration/defaults.py`: `GATE_SLOTS_DEFAULT = 3` (`gate_slots`, all gate commands on the host) and `GATE_HEAVY_SLOTS_DEFAULT = 1` (`gate_heavy_slots`, heavy gate commands). `taskgates.py` takes `gate_slots.held(n, heavy_n=...)`, so a heavy task gate waits until the one heavy slot is free.
- No log line records which holder took the heavy slot or when the wait started. The holder is `not recoverable` from these logs. The wait is inferred as the cause, not seen in a log line; the wait start is the dispatch time above.

## C2: dependency chains per phase

Method: parse each phase's `TASKS.md` task lines for `depends:` and each task file for `Predicted paths:`. The chain is the longest path in the depends graph. A link on docs or tests only is a depends link whose two tasks have shared Predicted paths, all of them docs (`docs/` or `.md`) or tests (`tests/` or `test_*`). A small task has at most 2 Predicted paths; a small-chain link is a depends link between two small tasks that share a file.

Names without code formatting are files of the batch's tree that this repo does not track.

Results (tasks parsed in brackets):

- 01-checks-review [20]: longest chain 8: task-1 > task-2 > task-3 > task-4 > task-5 > task-6 > task-7 > task-9.
  - Links on docs or tests only: task-2 <- task-1 (`agent-pipeline/tools/tests/test_sec_audit_gate.py`); task-3 <- task-2 (`agent-pipeline/agents/reviewer.md`); task-9 <- task-7 (`agent-pipeline/tools/tests/test_nits_store.py`); task-11 <- task-10 (`docs/modules/fixer.md`); task-14 <- task-2 (`agent-pipeline/tools/tests/test_agent_model_tables.py`).
  - Small-task chains: none.
- 02-cleanup [35]: longest chain 11: task-1 > task-9 > task-15 > task-16 > task-17 > task-18 > task-19 > task-20 > task-21 > task-22 > task-23.
  - Links on docs or tests only: task-10 <- task-3 (`agent-pipeline/tools/tests/test_claude_run.py`); task-13 <- task-12 and task-24 <- task-13 (`docs/modules/pipeline.md`); task-18 <- task-17, task-19 <- task-18, task-21 <- task-20, task-22 <- task-21, task-23 <- task-22 (agent-pipeline/tools/tests/test_shell_parser_table.py); task-25 <- task-24 (`docs/modules/tests.md`); task-25 <- task-11, task-26 <- task-25, task-27 <- task-26 (the decision log).
  - Small-task chains on one file: task-17 -> task-18 and task-20 -> task-21 (both on agent-pipeline/tools/tests/test_shell_parser_table.py); the chain task-17 -> task-18 -> task-19 -> ... -> task-23 is the same test file from task-17 on.
- 03-names-lines [24]: longest chain 15: task-1 > task-2 > ... > task-15 (every task of the chain depends on the one before).
  - Links on docs or tests only: task-15 <- task-14 (agent-pipeline/tools/tests/private_imports_baseline.txt, `agent-pipeline/tools/tests/test_private_imports.py`).
  - Small-task chains: none.
- 04-public-docs [22]: longest chain 9: task-4 > task-5 > task-9 > task-10 > task-12 > task-14 > task-15 > task-17 > task-18.
  - Links on docs or tests only: task-5 <- task-4 (`agent-pipeline/practices/pipeline-dev.md`); task-9 <- task-5 (`agent-pipeline/ORCHESTRATOR.md`); task-10 <- task-9 (`agent-pipeline/tools/tests/test_doc_size.py`); task-12 <- task-10 (`docs/ARCHITECTURE.md`); task-14 <- task-10 (`README.md`); task-15 <- task-14 (`README.md`, `agent-pipeline/tools/tests/test_readme_options.py`); task-8 <- task-7 (`docs/ARCHITECTURE.md`); task-18 <- task-17 (`agent-pipeline/README.md`, `agent-pipeline/tools/tests/test_quickstart.py`).
  - Small-task chains: none.
- 05-sandbox [6]: longest chain 6: task-1 > task-2 > task-3 > task-4 > task-5 > task-6.
  - Links on docs or tests only: task-3 <- task-2 (agent-pipeline/tools/tests/test_sandbox_settings.py, `agent-pipeline/tools/tests/test_subprocess_env_home.py`); task-4 <- task-3 (`agent-pipeline/tools/tests/test_subprocess_env_home.py`).
  - Small-task chains: none.
- 06-finish [7]: longest chain 3: task-3 > task-4 > task-7.
  - Links on docs or tests only: none. Small-task chains: none.

Commands used (run in the `.work` batch folder; output is the list above):

```
cd .work/backlog-auto-20261226-020024/phases
jq -r 'select(.ev=="report" and ((.t|tonumber) >= 1798266640) and ((.t|tonumber) <= 1798267700)) | [input_filename, .task, .role, .verdict] | @tsv' */orch.jsonl
jq -c 'select(.id=="a14" or .id=="a16" or .id=="a17" or .id=="a18")|[.ev,.id,.task,(.t|tostring),(.verdict//"")]' 02*/orch.jsonl
python3 -I - <<'EOF'
import re, os, glob
from functools import lru_cache
def is_doc(p): return p.startswith("docs/") or p.endswith(".md")
def is_test(p): return "tests/" in p or os.path.basename(p).startswith("test_")
for ph in sorted(glob.glob("0*")):
    dep = {}
    for line in open(os.path.join(ph, "TASKS.md"), encoding="utf-8").read().splitlines():
        m = re.match(r"- (task-\d+) .*", line)
        if not m: continue
        d = re.search(r"depends: ([\w,\- ]+)", line)
        dep[m.group(1)] = [x.strip() for x in d.group(1).split(",") if x.strip()] if d else []
    paths = {}
    for t in dep:
        f = os.path.join(ph, t + ".md")
        if os.path.exists(f):
            m = re.search(r"^Predicted paths: (.*)$", open(f, encoding="utf-8").read(), re.M)
            paths[t] = [p.strip() for p in m.group(1).split(",") if p.strip()] if m else []
    memo = {}
    def L(t):
        if t not in memo:
            ds = [d for d in dep.get(t, []) if d in dep]
            memo[t] = (1 + max([L(d)[0] for d in ds] or [0]), [t] + (max([L(d)[1] for d in ds], key=len) if ds else []))
        return memo[t]
    best = max(dep, key=lambda t: L(t)[0])
    print(ph, "chain", L(best)[0], " > ".join(reversed(L(best)[1])))
    for t, ds in sorted(dep.items()):
        for d in ds:
            if d not in paths or t not in paths: continue
            shared = set(paths[t]) & set(paths[d])
            if shared and all(is_doc(p) or is_test(p) for p in shared):
                print("  docs-or-tests link", t, "<-", d, sorted(shared))
    small = {t for t in paths if 0 < len(paths[t]) <= 2}
    for t in sorted(small):
        for d in dep.get(t, []):
            if d in small and set(paths[t]) & set(paths[d]):
                print("  small chain", d, "->", t, sorted(set(paths[t]) & set(paths[d])))
EOF
```

## C3

No home directory path is in this document. Batch paths are relative to the main checkout.

## Chain advice on the batch phase plans

Method: the chain advice of that time (merge advice, dropped docs links, longest chain; the last two were removed later) run on each phase folder's TASKS.md entries (read_entries) and task files. Longest chain counts tasks on one depends path. "After" counts each advised merge once and removes each dropped docs or test link.

| Phase | Tasks | Longest chain before | Advised merges | Dropped links | Longest chain after |
|---|---|---|---|---|---|
| 01-checks-review | 20 | 8 | none | 5 | 5 |
| 02-cleanup | 35 | 11 | none | 12 | 6 |
| 03-names-lines | 24 | 24 | none | none | 24 |
| 04-public-docs | 22 | 10 | none | 8 | 3 |
| 05-sandbox | 6 | 6 | none | 2 | 3 |
| 06-finish | 7 | 3 | none | none | 3 |

Notes:
- No small straight chain shares a code file, so no merge is advised. The small chains of 02-cleanup share only agent-pipeline/tools/tests/test_shell_parser_table.py (since deleted), a test file: they are dropped links, not merges.
- The C2 section above gives 15 for 03-names-lines and 9 for 04-public-docs. The recount from TASKS.md depends gives 24 and 10: 03-names-lines depends runs task-1 to task-24 in one line, and the earlier count stopped at task-15. The figures in this table are the recount.
