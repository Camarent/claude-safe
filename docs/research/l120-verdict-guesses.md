# L120: how often each verdict guess is used, and what to drop

Question: how often does each verdict guess of the pipeline verdict reader decide a report verdict, per role and per batch, and which guesses should go.

Result: the guesses that fire are the ESCALATE line heuristic (9 uses) and the dev DONE heuristic (28 uses). The final status line guess, the zero-count downgrade and the status block word override show 0 uses in the logs. The logs cannot separate the status block from the report line, nor a mark taken from the block from one taken from the text. Proposal in C3, follow-up in C4.

## Source and method

- Source: every `orch.jsonl` under the main checkout's `.work` folder: 184 files, 105 batches (batch = first path part under `.work`, counted over batches with a report event). Only `ev == "report"` events count: 34869 events in one pass.
- The logs grow while the pipeline runs. The earlier snapshot (176 files, 29378 events) no longer reproduces from the logs. Every number below comes from the one pass above, so the rows add up to the total.
- Each report event carries `role`, `verdict` and `reason`. `reason` is the second element of the reason pair that the verdict reader returns (`verdicts.verdict`). The reason strings are the constants of `configuration/step_texts.py` and `configuration/status_marks.py`, plus the free texts of `_unlabelled_verdict`, `_findings_verdict`, `_with_block` and `_explicit_verdict`.
- The count is per event. A task that retries writes one event per report, so one task can count more than once.

## C1: counts per verdict path

### Per role

| Path (verdict reader) | Logged reason | Events | Roles (count) |
|---|---|---|---|
| report line: `VERDICT:` line decides | `report line` | 34547 | script 25873, dev 4693, reviewer 3059, arch-auditor 244, architect 211, ops 169, sec-auditor 165, docs-writer 44, merger 35, freshness-auditor 33, scout 16, web-tester 5 |
| ESCALATE line heuristic (`_unlabelled_verdict`) | `heuristic`, verdict ESCALATE | 9 | dev 9 |
| dev DONE heuristic (`_dev_heuristic_done`) | `heuristic`, verdict DONE | 28 | dev 28 |
| final status line (`_final_word`) | `final status line` | 0 | none |
| no clear verdict: the role's safe verdict | `no clear verdict` | 169 | script 98, dev 59, reviewer 9, ops 2, merger 1 |
| status block override: nit-only PASS over FAIL (`_findings_verdict`) | `nit-only review FAIL ...` | 15 | reviewer 15 |
| status block override: malformed or wrong/risky findings (`_findings_verdict`) | `findings: ...` | 2 | reviewer 2 (1 malformed, 1 wrong or risky) |
| status block override: block word stricter (`_with_block`) | `status block X vs report line Y` | 0 | none |
| zero-count downgrade (`_zero_wrong_downgrade`) | `escalate_downgraded: ...` | 0 | none |
| stub FAIL: reviewer FAIL without finding (`_reviewer_stub`) | `reviewer FAIL without findings` | 3 | reviewer 3 |
| allowed-set safe verdict (`_explicit_verdict`) | `verdict X not valid for role` | 13 | dev 6, reviewer 7 |
| no report file | `no report file written` | 7 | script 7 |
| other: no path row (multi-line reason texts: retry hints, rebase conflict notes, the repair text of the close command, `report line and status block agree`, one `x`) | reason text not matched by any row | 76 | dev 69, script 5, arch-auditor 1, reviewer 1 |

The `heuristic` reason is shared by two paths: ESCALATE line (verdict ESCALATE) and dev DONE (verdict DONE). The verdict field tells them apart.

Row sum: 34547 + 9 + 28 + 0 + 169 + 15 + 2 + 0 + 0 + 3 + 13 + 7 + 76 = 34869, the total above; every event sits in one row.

The earlier table left 47 events in no row (29378 minus its row sum 29331). Those 47 cannot be named now: the logs grew, and the old per-event reasons are not kept. The `other` row is new. It shows the reason-text bucket that the C2 command counts and the earlier table did not show.

### Per batch (batches with at least one guess or other event)

Columns: ESC = ESCALATE line heuristic; DONE = dev DONE heuristic; NCV = no clear verdict; NIT = nit-only PASS override; FND = findings override; STUB = stub FAIL; NRF = no report file; OTH = other (no path row).

| Batch | ESC | DONE | NCV | NIT | FND | STUB | NRF | OTH |
|---|---|---|---|---|---|---|---|---|
| auto-fixer | 1 | 3 | 0 | 0 | 0 | 2 | 0 | 0 |
| backlog-auto-20261225-144248 | 0 | 0 | 0 | 3 | 0 | 0 | 0 | 1 |
| backlog-auto-20261226-020024 | 0 | 0 | 87 | 4 | 1 | 1 | 0 | 0 |
| backlog-auto-20261227-043626 | 0 | 0 | 0 | 0 | 1 | 0 | 1 | 1 |
| backlog-auto-20261227-194836 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 2 |
| backlog-auto-20261228-015606 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 11 |
| backlog-auto-20261228-184133 | 0 | 0 | 3 | 0 | 0 | 0 | 3 | 21 |
| clean-code-tools | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| docs-redesign | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| later-batch-1 | 2 | 9 | 1 | 0 | 0 | 0 | 0 | 0 |
| later-batch-12 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 3 |
| later-batch-13 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| later-batch-2 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 1 |
| later-batch-3 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 |
| later-batch-6 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| later-batch-8 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 |
| later-batch-9 | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 3 |
| later-clear | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 4 |
| later-clear-12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| later-clear-14 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| later-clear-16 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 2 |
| later-clear-19 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| later-clear-2 | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| later-clear-26 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| later-clear-27 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| later-clear-28 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| later-clear-29 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 5 |
| later-clear-39 | 0 | 1 | 0 | 1 | 0 | 0 | 0 | 0 |
| later-clear-40 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| later-clear-8 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 1 |
| later-loop | 0 | 0 | 0 | 4 | 0 | 0 | 0 | 1 |
| mistral-provider | 0 | 0 | 2 | 0 | 0 | 0 | 1 | 0 |
| parallel-graph | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| pipeline-addendum | 0 | 0 | 5 | 0 | 0 | 0 | 0 | 0 |
| pipeline-backlog-3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| pipeline-backlog-4 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| pipeline-efficiency | 0 | 0 | 48 | 0 | 0 | 0 | 0 | 2 |
| pipeline-hardening | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| pipeline-tuning | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| plan-check-hardening | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 |
| plan-lint-fix | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| planner-rules | 0 | 3 | 1 | 0 | 0 | 0 | 1 | 5 |
| public-image | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| public-ready | 0 | 0 | 1 | 0 | 0 | 0 | 1 | 0 |
| retro-m25 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| retro-m25-followup | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 1 |
| retro-m25-followup2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 |
| test-pass | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 |
| Total (all batches) | 9 | 28 | 169 | 15 | 2 | 3 | 7 | 76 |

The report line total per batch is not listed here: the command in C2 gives it.

### Status block and the marks source

- The marks source (block, text, or not recorded) is not in the logs. No event names where its marks came from.
- The `why` field carries a `wrong N, risky N, nit N` text in 3029 report events. That text does not say whether the status block or the report text gave the counts.
- Not recoverable from the logs: which report line verdicts had a status block that agreed with them, and which had none. Both carry reason `report line`.

## C2: commands used, and what the logs cannot tell apart

Commands, run from the main checkout's `.work` folder (`<main>/.work`), verbatim:

```
find . -name orch.jsonl | wc -l
find . -name orch.jsonl -print0 | xargs -0 jq -r 'select(.ev=="report") | .reason' 2>/dev/null | sort | uniq -c | sort -rn
find . -name orch.jsonl -print0 | xargs -0 jq -rn '[inputs | select(.ev=="report") | {b: (input_filename | sub("^\\./";"") | split("/")[0]), role, verdict, reason}] | map(. + {cat: (if .reason=="report line" then "report line" elif .reason=="heuristic" then (if .verdict=="ESCALATE" then "ESCALATE heuristic" elif .verdict=="DONE" then "dev DONE heuristic" else "heuristic other" end) elif .reason=="final status line" then "final status line" elif .reason=="no clear verdict" then "no clear verdict" elif (.reason|test("^nit-only")) then "block override: nit-only PASS" elif (.reason|test("^findings:")) then "block override: findings" elif (.reason|test("^status block")) then "block override: block word" elif (.reason|test("escalate_downgraded")) then "zero-count downgrade" elif (.reason|test("not valid for")) then "allowed-set safe verdict" elif (.reason|test("without findings|no finding")) then "stub FAIL" elif (.reason|test("no report file")) then "no report file" else "other" end)}) | group_by([.cat,.role]) | map({cat: .[0].cat, role: .[0].role, n: length}) | sort_by(.cat) | .[] | [.cat, .role, .n] | @tsv'
find . -name orch.jsonl -print0 | xargs -0 jq -rn '[inputs | select(.ev=="report") | {b: (input_filename | sub("^\\./";"") | split("/")[0]), role, verdict, reason}] | map(select(.reason=="heuristic" or .reason=="no clear verdict" or .reason=="final status line" or (.reason|test("^nit-only|^findings:|^status block|escalate_downgraded|without findings|no report file")))) | map(. + {cat: (if .reason=="heuristic" then (if .verdict=="ESCALATE" then "ESCALATE heuristic" else "dev DONE heuristic" end) elif .reason=="no clear verdict" then "no clear verdict" elif .reason=="final status line" then "final status line" elif (.reason|test("^nit-only")) then "block nit-only PASS" elif (.reason|test("^findings:")) then "block findings" elif (.reason|test("^status block")) then "block word" elif (.reason|test("without findings")) then "stub FAIL" elif (.reason|test("no report file")) then "no report file" else "zero-count downgrade" end)}) | group_by([.b,.cat]) | map([.[0].b, .[0].cat, length]) | .[] | @tsv'
```

The first command is the per-role and per-batch count of the C1 table; the second is the per-batch count of the guess paths. The `cat` labels are the C1 path names.

Paths the logs cannot tell apart, with the cause:

1. Report line with a status block that agrees, and report line with no status block: both log `report line`. Cause: `_with_block` returns the line result unchanged when the block word equals the line word, and the reason is not rewritten.
2. Status block word override that kept the line result: same as 1. Only a change of verdict writes `status block X vs report line Y`, and that text appears 0 times. A change may have happened without a trace, or never happened. Not recoverable.
3. Findings override where the line word is not FAIL: reason stays `report line`. Cause: `_findings_verdict` only rewrites the reason when it changes or blocks a success word.
4. Marks source (block, text, not recorded): not logged. Cause: the event has no field for it. Recovering it needs the report file (`file` field) and a replay of `verdicts.verdict` on it, which is not in these logs.
5. Zero-count downgrade and final status line: 0 events each. Cause: the reason text is written only when the path fires; the logs carry no code version, so "never fired" and "older code without this path" look the same.
6. Retries: one task can log several report events. Cause: the logs count events, not distinct tasks.

## C3: proposal (owner decision)

Require the status block for any verdict that is not an explicit `VERDICT:` line or a block-backed override. A report without `VERDICT:` and without a status block goes to the role's safe verdict (unclear, retry).

Drop:
- dev DONE heuristic (`_dev_heuristic_done`): 28 uses, all dev, across 11 batches (largest: later-batch-1 9, later-batch-9 4). The text alone decides DONE; the block would be the only check.
- ESCALATE line heuristic (`_unlabelled_verdict` ESCALATE branch): 9 uses, all dev. Keep only when the block says ESCALATE. Dropping it is the choice here; keeping it is the alternative.
- final status line (`_final_word`): 0 uses. Drop.
- zero-count downgrade (`_zero_wrong_downgrade`): 0 uses logged. It loosens ESCALATE to PASS. Drop, unless the owner confirms the current code still writes its reason.

Keep:
- report line (34547): the explicit verdict.
- nit-only PASS over FAIL (15) and findings override (2): both need the status block findings list.
- stub FAIL (3) and CHECK-ERROR path (0 logged): unclear verdicts that only retry; keep.
- allowed-set safe verdict (13) and no clear verdict (169): safe fallbacks, not guesses; keep.
- status block word override (0 logged): it only makes a verdict stricter; keep.

Net effect of the drops if accepted: 37 verdicts (9 ESCALATE, 28 DONE) would turn unclear and retry. Zero-count downgrade and final status line: no change in the logs.

## C4: follow-up

Filed with `cs-backlog add` as entry L271. After the owner accepts C3, the entry removes the dropped guesses with these counts: dev DONE heuristic 28, ESCALATE line heuristic 9, final status line 0, zero-count downgrade 0.

Done 2026-12-30: the owner accepted C3 and the dropped guesses are removed (entry L271).
