## Docs

Start with `README.md`. The entry points are `docs/ARCHITECTURE.md` (architecture and module map) and `docs/modules/flow.md` (the flow); per-module contracts live in `docs/modules/`. The pipeline lives in `agent-pipeline/` (tools, agents, practices).

## Checks and tests

`scripts/dev.sh check` is the check command and the gate. Tests run through `scripts/dev.sh` (`scripts/dev.sh test`, or `scripts/dev.sh pytest` for a single test).

## Guidelines

python: read ~/.claude/practices/guidelines/python.md before editing python files
all: ~/.claude/practices/guidelines/base.md
