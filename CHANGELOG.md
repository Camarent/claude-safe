# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.2.3] - 2026-12-02

### Added

- fail a webtest task whose Predicted path is missing

### Fixed

- the pr-ready check wait uses _poll: pause rule, attempt log, QUEUED stop
- re-export _say from pr_ops __all__ to clear F401
- recount Sonnet/Opus dispatches by provider after each wave
- drop unused noqa on TASK_TYPES import in agent docs test
- add strict=True to zip in test_subprocess_env_home.py
- ignore session-written home files, keep ptest tests off the live HOME
- headless grep note uses vibe_prompt wording; test runs by name
- a sleep overrun inside CI_POLL_MARGIN_S is jitter, not a pause
- drop unused noqa, move other-provider count out of status_line
- sort imports in test_coverage_env.py for ruff I001
- keep creates parent dirs for nested stage
- sort routed_session imports for ruff I001

### Changed

- dev and reviewer docs rule allows gate-forced docs files

## [0.2.0] - 2026-12-02

### Added

- Opt-in release step in the finish phase, driven by the `release` section of `pipeline.json`: version bump, `vX.Y.Z` tag and GitHub release (`docs/release.md`).
- Mistral provider for the routed pipeline roles, with a guard that confines its commands to the job worktree.
- The merge gate reads check runs and PR findings and fixes them in a bounded round.

### Changed

- Docs hold intent only; the docs-impact, shared and cite checks and the docs index are gone.
- `scripts/release.sh` is now `scripts/pr-gate.sh`.
- Auditor size caps have 3 percent room.

### Fixed

- PR body Gates section named every gate `None`.
- Install saves replaced `~/.claude` files by copy, so a guard is never missing.
- Many pipeline blockers: sync guard, retry rebuild, plan re-review, job-time doc cites.

## [0.1.0]

First public release.

- Docker container that runs Claude Code in a throwaway session.
- Pipeline agents, tools and practices kept in `.claude/`.
- Test runner and quality gates through `scripts/dev.sh`.
- MIT license, security policy, contributing guide and code of conduct.
