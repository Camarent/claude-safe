## Files
| path | bytes | loader | trigger |
|---|---|---|---|
| .claude/agents/ops.md | 4629 | harness on dispatch by subagent name (model_guard.py:47 reads subagent_type) | on dispatch |
| .claude/agents/researcher.md | 4840 | same; also named by plan plan_research.py:32 | on dispatch |
| .claude/agents/publisher.md | 2483 | same | on dispatch |
| .claude/agents/plan-reviewer.md | 2830 | same | on dispatch |
| .claude/agents/architect.md | 28829 | same | on dispatch |
| .claude/agents/architect/rare-rules.md | 8108 | architect.md:55 | on trigger: republish, UI flows, CI parity, content tasks, long tools, hand edits, shared data, raw extractions, release, UI: yes, flags, Plan.md, phase size, owner load |
| .claude/agents/arch-auditor.md | 10776 | same | on dispatch |
| .claude/agents/merger.md | 8963 | same | on dispatch |
| .claude/agents/freshness-auditor.md | 2492 | same | on dispatch |
| .claude/agents/sec-auditor.md | 11447 | same; severity words cited by verdicts.py:78 | on dispatch |
| .claude/agents/dev.md | 16722 | same | on dispatch |
| .claude/agents/dev/rare-rules.md | 3590 | dev.md:24 | on trigger: generated files, regex, wall-clock tests, docs, invisible characters, temp paths, quality run (dev.md:19 public-repo rule) |
| .claude/agents/tester.md | 6361 | harness on dispatch | on dispatch |
| .claude/agents/ux-reviewer.md | 9372 | harness on dispatch | on dispatch |
| .claude/agents/docs-writer.md | 4466 | harness on dispatch | on dispatch |
| .claude/agents/web-tester.md | 8211 | harness on dispatch | on dispatch |
| .claude/agents/scout.md | 5094 | harness on dispatch | on dispatch |
| .claude/agents/reviewer/rare-rules.md | 1197 | reviewer.md:19 | on trigger: regex, fixed-depth paths, docs review, docs, efficiency |
| .claude/agents/reviewer.md | 14164 | harness on dispatch; escalation_gate.py:61 cites it | on dispatch |

Total of 19 repo files: 154574 bytes (wc -c).
Note: ~/.claude/agents holds 12 generated `pl-*.md` files plus copies; they are outside the repo, not listed above.
Not found: no brief code in .claude/tools/pipeline/briefs.py names any agent file (grep for agent names and rare-rules: no hit in briefs.py). The loader is the harness dispatch only, as far as the tree shows.

## Load map (partial)
Partial: I did not read agent bodies in full (budget). Triggers are verified only for architect.md:55, dev.md:19/24, reviewer.md:19. Other "when" conditions are not verified.

- Referenced practices (grep of .claude/agents, file:line):
  - arch-auditor.md:14,18,19,29,30,41,46: code-nav.md, coverage.md, audits.md, CLAUDE.md
  - architect.md:11,20,23,46,47,60,74: code-nav.md, audits.md, planning.md, bash.md, gate-selection.md, coverage.md
  - dev.md:11,47,114: code-nav.md, bash.md
  - reviewer.md:11,35,119: code-nav.md, bash.md
  - scout.md:11,76: code-nav.md, bash.md
  - sec-auditor.md:16,21,38,43: code-nav.md, audits.md
  - tester.md:11,18: code-nav.md, bash.md
  - freshness-auditor.md:11, plan-reviewer.md:11: code-nav.md
  - reviewer/rare-rules.md:11: bash.md
- Loaded on trigger: rare-rules files as in the Files table above.
- Referenced but never loaded: no verified case. Not checked: coverage.md, planning.md, gate-selection.md, audits.md against the bodies.

ESCALATE: none. Load map trigger column is partial, as stated above. No files edited.
