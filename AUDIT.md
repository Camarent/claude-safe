# AUDIT.md: the pipeline repo itself

Scope: `agent-pipeline/tools/` (Python, stdlib only at runtime). Norms: `agent-pipeline/practices/audits.md`. Dev setup and commands: `agent-pipeline/practices/pipeline-dev.md`.

Design rule to check: the pipeline is project agnostic (`agent-pipeline/practices/pipeline-dev.md`, Rules). Code or agent text that assumes one language, layout or toolchain is a finding.

## Tools

Quiet run (container, tools on PATH): `python3 -I agent-pipeline/tools/audit/audit_run.py .`
On the host put the repo-local venv first: `PATH=$PWD/.uv/venv/bin:$PATH python3 -I agent-pipeline/tools/audit/audit_run.py .`

```audit-tools
vulture | . | vulture agent-pipeline/tools --min-confidence 80 | vulture
bandit | . | bandit -q -r agent-pipeline/tools -x agent-pipeline/tools/tests -s B404,B603,B606,B607 -f json | bandit
lizard | . | lizard agent-pipeline/tools -l python -C 15 -x "*/tests/*" -w | lizard
```

Not parsed by `audit_run` (run them with `scripts/dev.sh`): `check` (ruff lint + format, mypy), `cov` (pytest with branch coverage), `itest` (real-project settings; opt in through `PIPELINE_PROJECT_DIR`, and run as a `gates_final` gate and a CI step). Secrets: `gitleaks detect --source . --no-banner --redact` (container image).

## Thresholds and exclusions

- ruff: rules E4 E7 E9 F B UP SIM I C4 RUF100 RUF005 ISC PLE RUF059 RUF001 PLW2901 PLW1510, line length 160 (see `pyproject.toml`); zero findings. Widen one rule family per commit.
- line length: gated by `ruffbase` rule E501 (ruff_baseline, shrink-only baseline `.ruff-baseline/E501.txt`): a new hit fails and a gone hit fails too, so the baseline only shrinks. Tests are excluded.
- mypy: lenient (untyped bodies unchecked), zero errors.
- bandit: B404, B603, B606, B607 are skipped on purpose (the tools drive git, node and lp); every other finding is fixed or carries `# nosec Bxxx  # reason`.
- vulture: zero at confidence 80.
- Coverage baseline (2026-10-30): host 91% branch with subprocesses (`scripts/dev.sh cov`, floor `fail_under = 90` in pyproject.toml); container 91% (`coverage` per test file, no subprocess patch, nothing skipped). Entry wrappers such as plan.py and wave.py are 0% by design (6 lines). Raise the floor when coverage rises.
- Complexity: `scripts/dev.sh ccn` (lizard -C 15) fails on any function over CCN 15 and lists it; run by pr-gate.sh. Fix the function; there is no baseline.
- Licences: runtime has no third-party dependencies; dev tools are listed in `pyproject.toml` and locked in `uv.lock`.
- Shell and Dockerfile lint (`scripts/dev.sh shlint`, run by `check`): shellcheck v0.11.0 (release archive, sha256 `b7af85e41cc99489dcc21d66c6d5f3685138f06d34651e6d34b42ec6d54fe6f6`) and hadolint v2.12.0 (binary, sha256 `56de6d5e5ec427e17b74fa48d51271c7fc0d61244bf5c90e828aab8362d55010`, the same pin as the CI workflow). Both are GPL-3.0, run as dev tools only, fetched into `.uv/tools` and not shipped.
