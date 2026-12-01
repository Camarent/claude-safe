## Files
Scope: 12 `.md` under `.claude/skills` and `.claude/commands`, plus 3 CLAUDE/ORCHESTRATOR files, plus 1 `@`-include target outside the repo. 16 rows, complete, nothing partial. Bytes from `wc -c`.

| path | bytes | loader | trigger |
|---|---|---|---|
| .claude/skills/caveman/SKILL.md | 4409 | skill, frontmatter `name`/`description` | description match; also `@` include in .claude/CLAUDE.md:17 |
| .claude/skills/caveman/PROVENANCE.md | 443 | none (reference file in skill dir) | read only if a reader opens it |
| .claude/skills/docx-convert/SKILL.md | 4707 | skill | description match |
| .claude/skills/google-reviews/SKILL.md | 5434 | skill | description match |
| .claude/skills/md-to-pdf/SKILL.md | 4495 | skill | description match |
| .claude/skills/pdf-extract/SKILL.md | 4205 | skill | description match |
| .claude/skills/youtube-transcript/SKILL.md | 3831 | skill | description match |
| .claude/skills/project-index/SKILL.md | 1408 | skill | description match; `/project-index` |
| .claude/skills/frontend-design/SKILL.md | 9390 | skill | description match |
| .claude/skills/frontend-design/PROVENANCE.md | 461 | none (reference file) | read only if opened |
| .claude/skills/prepare-repo/SKILL.md | 6114 | skill | description match |
| .claude/commands/run-feature.md | 2314 | command | explicit `/run-feature` |
| .claude/CLAUDE.md | 3155 | project CLAUDE.md, loaded at session start | always |
| .claude/ORCHESTRATOR.md | 38869 | not loaded by CLAUDE.md; read on demand (pipeline mode, per CLAUDE rule) | explicit read |
| /home/cam/.claude/CLAUDE.md | 3155 | user CLAUDE.md, loaded at session start | always; `@` include at line 17 |
| /home/cam/.claude/skills/caveman/SKILL.md | 4409 | `@` include target of /home/cam/.claude/CLAUDE.md line 17 | always (expanded) |

- Repo-root `/home/cam/claude-safe/CLAUDE.md`: exists; grep finds no `@` include in it. Not a row.
- Not in scope: `/home/cam/.claude/ORCHESTRATOR.md` (38869 bytes, same size as repo copy; not compared).
- Loader/trigger wording is from the frontmatter and file names only. I did not read the other parts' conventions, so "as in the other parts" is not verified.

## Global sync
- Installer: `scripts/install-claude-config.sh`. Copy step is `step_claude_config` (line 64): per item runs `claude_config_sync` (line 23, `rsync -a` from checkout `.claude/` into `~/.claude/`), with `--backup --backup-dir=` into `.provision-backup/<UTC stamp>` (lines 71-73).
- Item list: `claude_config_items` (line 38) walks every top-level entry of `.claude/`; skip list at line 19 is `.work logs parked projects bin-host settings.json`. `CLAUDE.md` is not skipped, so it syncs.
- Drift check: `claude_config_drift` (line 30) uses rsync dry run `-n -i -c`; `dry_run_claude_config` (line 88) lists would-be changes.
- `settings.json` is special: `jq` merge (lines 78-81), not a plain copy.
- Direction: one-way, checkout → `~/.claude`. I did not check who calls `step_claude_config`, so I cannot say how often it runs.
- Difference: `cmp` shows `.claude/CLAUDE.md` and `/home/cam/.claude/CLAUDE.md` identical (0 diff lines, both 3155 bytes). The two `caveman/SKILL.md` copies have equal size (4409); content not compared.

Counts: 16 table rows; 14 repo files read or sized, 0 contents dumped; 0 files changed.

ESCALATE: none.
