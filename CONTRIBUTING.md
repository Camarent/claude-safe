# Contributing

Thanks for helping. This page covers how to set up, check and submit a change.

## Dev setup

Run `scripts/dev.sh sync` once. It installs the Python environment the tools need.

## Checks

Run `scripts/dev.sh check` first. It runs every check that the `checks` job of CI runs: the steps stand in one list, `check_steps` in `scripts/dev.sh`. Each step is also a command of its own (`scripts/dev.sh ruffbase`), so you can repeat a red one alone. The check needs Node.js and Chrome or Chromium for the test of the UX shots helper.

To add a check, write it as a subcommand of `scripts/dev.sh` and put its name into `check_steps`. Do not add it to the workflow: a test fails when the `checks` job runs a check of its own.

Then run `scripts/dev.sh cov` for the tests and their coverage before you open a pull request.

Run a single test file with `scripts/dev.sh test <file>`.

## Test entry points

Each command runs one part of the suite. Pick the row for the step you are on.

| Command | What it runs | When |
| --- | --- | --- |
| `scripts/dev.sh check` | every check of CI: ruff lint, format and baselines, mypy, the public-words gate, shellcheck and hadolint, the docs links and names, the tests that scan the whole tree, dead code, security, complexity, pipeline literals, the lock file, the integration tests and the node test of the UX shots helper | First, and before every pull request |
| `scripts/dev.sh test [FILE...]` | the unit suite, one file per process; all files, or the given ones | While you work; the whole suite before a pull request |
| `scripts/dev.sh pytest <file>` | the unit suite on one process, for `-k` and single tests | When you debug one test |
| `scripts/dev.sh cov` | the unit suite with coverage | Before a pull request, for the coverage report |
| `scripts/dev.sh itest` | the integration tests against the real project settings, read-only | When your change touches a real seam (settings, files, processes) |
| `scripts/dev.sh dead` | dead-code scan (vulture) | To repeat this step of `check` |
| `scripts/dev.sh sec` | security scan (bandit) | To repeat this step of `check` |
| `scripts/dev.sh ccn` | complexity gate: fails on any function over the limit | To repeat this step of `check` |
| `scripts/dev.sh links` | relative links and anchors in the docs | When you change docs |
| `scripts/dev.sh gate` | `check`, then the unit suite | Once, to check the whole tree |
| `scripts/image_test.sh [IMAGE]` | the pipeline suite inside the container image, with the folder mounted read-only | Before a pull request, when you change the container or its tools |
| `scripts/image_test.sh --firewall-case [IMAGE]` | the firewall proxy filter, with two stub hosts (one allowed, one refused) | When you change the firewall |
| `scripts/pr-gate.sh` | every check on the current branch, host and container, then a verdict | Last, before you open a pull request |
| `scripts/dev.sh uxshots` | the node tests of the UX shots helper | When you change the UX shots helper |

`scripts/pr-gate.sh` needs Docker and the `claude-safe:rust` image (or `GATE_IMAGE`). It refuses to run with uncommitted changes. It never merges and never pushes.

## Opening a change

1. Branch from `master` and commit as described in Branches and commits.
2. Run the checks in the Checks section and the Test entry points table that match your change.
3. Run `scripts/dev.sh check`, then `scripts/pr-gate.sh`. Fix what fails before you push.
4. Push the branch and open a pull request. Fill in the pull request template: the Summary and the Checks.
5. The `ci` workflow runs these jobs on the pull request:
   - `cov-shard` and `checks`: the unit suite with coverage in shards, then `scripts/dev.sh check` and the combined coverage.
   - `secrets`: gitleaks over the full history.
   - `privacy`: the personal-address blocklist.
6. When CI is green, land the pull request with a squash merge, so `master` keeps one commit per change.

## Branches and commits

Work on a short-lived branch. Only `master` is long-lived. Land a branch with a
squash merge, so `master` keeps one commit per change. Write each commit subject
as a single line: a type, an area and what changed.

## Docs and tests

Docs and tests must stay in step with the code. A change that alters behaviour
updates the matching doc and test in the same pull request. Tests clean up after
themselves: every temp file, directory, process and environment change is removed
when the test ends.

## Privacy

Do not put personal paths, names or tokens into commits, docs or tests. The privacy
check in CI rejects them. Use placeholders instead.

## License of contributions

By contributing, you agree that your change is released under the MIT license in
`LICENSE`.
