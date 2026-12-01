## Prepare-repo gaps

Report a6. Read: `prepare()` at `.claude/tools/pipeline/prepare_repo.py:159` (with helpers `:84-134`, `report()` `:174-181`, `main` `:202-206`), `.claude/skills/prepare-repo/SKILL.md`, `.notes/later.md` (keyword grep), `.notes/incidents/*` (keyword grep, 0 hits), `configuration/limits.py:36-62`, `configuration/defaults.py`, `configuration/project.py`, `prepare_checks.py:116-140`. Edits: none. Tests: not run.

Status legend: present / partial (config key exists, prepare neither writes nor reports it) / not needed (optional, default is safe) / missing.

| Cand | Status | Evidence | Note |
|---|---|---|---|
| (a) test runner probe | present | `prepare_checks.py:116` `_probe`, `:128` `toolchain_problems` (pytest module probe) | reports only gate tools off PATH and unimportable modules |
| (b) dev_format_cmd, gate names | partial | `defaults.py:136` `dev_format_cmd` (default None); gates read in `project.py:70` | prepare never writes or reports either |
| (c) gates, gates_merge, gates_final | partial | `project.py:25`, `:27` keys; readers `:60`, `:65`, `:70`; `SKILL.md` step 4 says write `gates` | `report()` does not flag empty or missing `gates` |
| (d) ci_drift_ignore | not needed | read in `ci_drift.py:110`; default `configuration/pr_gates.py:21` | optional key, prepare writes nothing |
| (e) launcher, wrapper note | not needed | `defaults.py:138` `launcher` default `""` = no guard; `.notes/run-with-wrapper.md` exists | prepare does not set it |
| (f) .gitignore caches by language | partial | `limits.py:48-53` `LANG_IGNORES` (Python, Node, Rust only); `prepare_repo.py:93-97`, `:163` | no entries for other languages |
| (g) .gitattributes merge=union, linguist-vendored | missing | no hit in `.claude/tools`, `.claude/skills`, `scripts`; no `.gitattributes` in repo root (`ls -a`) | |
| (h) docs link gate, docs layout | partial | link gate: `defaults.py:92` `docs_links_cmd`, `:150` key; layout: `limits.py:58-59`, `prepare_repo.py:184-190` | `## Docs` written only when docs folder exists (`:186-188`); no folder created |
| (i) guidelines not in CLAUDE.md | present | `prepare_repo.py:111-118`, `:121-134` (new CLAUDE.md only); `:193-199` reports existing one | existing CLAUDE.md never edited |
| (j) protected_gates, webtest_tools_available | not needed | `plan_rules.py:313-316` (`or []`); `defaults.py:88` default True | prepare neither writes nor reports |
| (k) later.md and retro keys | missing | `.notes/later.md` exists; no retro key in `prepare_repo.py`, `prepare_checks.py`, `defaults.py` (one hit at `defaults.py:88`, comment text not read) | |
| (l) pipeline.json, AUDIT.md, .notes, .work untracked | present | `limits.py:36-45` `PIPELINE_EXCLUDES`; written by `prepare_repo.py:161`, `:84-91` to info/exclude and .gitignore | |
| (m) --check command | missing | argparse at `prepare_repo.py:204-206`: only `--dir`, `--dry-run`, `--add-worktrees` | `report()` at `:174` exists, no flag exposes it alone |

Extra rows from notes:
- X1 docs link tool: lychee not installed, fallback `.claude/tools/docs_links.py` (`.notes/later.md:13`). Missing: prepare does not check it. Status missing.
- X2 `.coverage.dev.pid*` left in main checkout (`.notes/later.md:37`). `LANG_IGNORES` has only `.coverage` (`limits.py:50`), which does not match suffixed names. Status missing.

Counts: 13 candidates: present 3 (a, i, l), partial 4 (b, c, f, h), not needed 3 (d, e, j), missing 3 (g, k, m). Extras: 2 missing. Incident notes: no prepare-related hit.

DOCS-STALE: `.claude/skills/prepare-repo/SKILL.md` line 16 names the `/run-stage` wrapper; `.claude/CLAUDE.md` names `/run-feature` for running a planned stage. Which one is current was not verified beyond these two files.

Could not verify: whether `main()` always prints `report()` lines (not read past `:216`); `plan.py`/`wave.py` names in SKILL steps 7-8 (not checked against the tree).
