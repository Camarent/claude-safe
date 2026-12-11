# Container runtime: writes under the container home and egress hosts

Scope: what the container writes at runtime under its home (`/root`, the `/root/.claude` mount and the `/root/.claude.json` file), and which hosts each image profile needs. Source: `entrypoint.sh`, `Dockerfile`, `profiles/*.Dockerfile`, `run.sh` (mounts), and the pipeline tools under `.claude/` (tools, bin, hook config). Method: reading. Items marked "not verified" were not confirmed by a run.

The container home is `/root` (HOME stays `/root`, owned by the `node` user after remap). `/root/.claude` is a bind mount of the host state dir; `/root/.claude.json` is a bind mount of a file in the same state dir.

## Writes under the container home

"Keep in state dir: yes" means the file is host-specific or written by a running session and must survive container restarts; "no" means it is a cache or can be recreated.

### Claude Code and the home json file

| Path | Writer | Keep in state dir |
| --- | --- | --- |
| `/root/.claude.json` | Claude Code (account, project state); entrypoint `chown`s it; `run.sh` seeds it from the newest `backups/` file or `{}` | yes |
| `/root/.claude/settings.json` | Claude Code reads it; `snip init` writes its PreToolUse hook; `install-claude-config.sh` merges it | yes |
| `/root/.claude/settings.json.bak` | install script, before a merge | yes |
| `/root/.claude/projects/` | Claude Code session transcripts (`<cwd>/<id>.jsonl`); read by retro tools | yes |
| `/root/.claude/history.jsonl` | Claude Code prompt history | yes |
| `/root/.claude/sessions/` | Claude Code session state | yes |
| `/root/.claude/todos/` | Claude Code todo lists | yes |
| `/root/.claude/statsig/` | Claude Code feature-flag cache | no |
| `/root/.claude/cache/` | Claude Code cache | no |
| `/root/.claude/backups/` | Claude Code config backups; `run.sh` reads the newest one | yes |
| `/root/.claude/shell-snapshots/` | Claude Code shell snapshot | no |
| `/root/.claude/file-history/` | Claude Code edit history | yes |
| `/root/.claude/session-env/` | Claude Code per-session env | no |
| `/root/.claude/telemetry/` | Claude Code telemetry queue | no |
| `/root/.claude/paste-cache/` | Claude Code paste cache | no |
| `/root/.claude/logs/` | Claude Code logs | no |
| `/root/.claude/.credentials.json` | Claude Code login (secret) | yes |
| `/root/.claude/.last-cleanup`, `/root/.claude/.last-update-result.json` | Claude Code update and cleanup bookkeeping | no |

### snip

| Path | Writer | Keep in state dir |
| --- | --- | --- |
| `/root/.config/snip/` | `snip init` unpacks its filter library on every start (entrypoint comment) | no |
| `/root/.claude/settings.json` (hook entry) | `snip init`, idempotent | yes |

### ponytail (opt-in plugin)

| Path | Writer | Keep in state dir |
| --- | --- | --- |
| `/root/.claude/plugins/` | `claude plugin marketplace add` and `install` of ponytail; entrypoint disables it unless `PONYTAIL=1` | yes |
| `/root/.claude/settings.json` (plugin enable flag) | `claude plugin disable` or `enable` | yes |

### Pipeline tools (`agent-pipeline/tools`, `agent-pipeline/bin`)

| Path | Writer | Keep in state dir |
| --- | --- | --- |
| `/root/.claude/lp-usage.jsonl` | `lp` (`search/local.py`), one line per call; default path, overridable by `LP_USAGE_LOG` | yes |
| `/root/.claude/.provision-backup/` | `install-claude-config.sh`, copies of files a pipeline update replaces | yes |
| `/root/.claude/.provision-manifest` | `install-claude-config.sh`, list of files it installed | yes |
| `/root/.claude/projects/<cwd>/` | Claude Code transcript folder; pipeline tools only read it (`denial`, cost and retro readers) | yes |

Pipeline tools write `denials.jsonl` into the stage scratch dir (`ENV_SCRATCH_DIR`), not into the home, so it is not in this table.

### Chrome (base image browser stack)

| Path | Writer | Keep in state dir |
| --- | --- | --- |
| `/root/.cache/chrome-devtools-mcp/chrome-profile/` | Chrome via chrome-devtools-mcp; entrypoint creates it and removes the `Singleton*` locks; `run.sh` bind-mounts a host browser profile here | yes |

### Root phase (entrypoint, runs before the remap)

The entrypoint `chown`s `/root`, `/root/.claude`, the chrome profile, `/data`, `/opt/jstools`, `/opt/cargo`, `/opt/rustup`, `/workspace` and `/root/.claude.json` to the host uid. It also writes `/tmp` logs (`claude-update.log`, `xtools-apt.log`, `xvfb.log`), which are not in the home.

### Install items

Top-level items of the pipeline source dir (the `.claude/` directory of the checkout) that the launcher can mount read-only. These are the items that come from git and are not per-host state. Excluded by name: `bin-host`, `settings.json`, `work`, `logs`, `parked`, `projects` (the same skip list the install and sync scripts use, with `.work` for `work`).

- Directories: `agents`, `bin`, `commands`, `git`, `practices`, `skills`, `tools`
- Files: `CLAUDE.md`, `EXTRA-TOOLS.md`, `ORCHESTRATOR.md`, `paths.json`

`git` holds shared git config and hooks; it is mounted read-only with the rest.

## Egress hosts per profile

Hosts are the ones the build or a tool contacts. Build-time hosts are needed only when the image is built, runtime hosts when the container runs.

### Base image (`Dockerfile`)

- `api.anthropic.com`: Anthropic API (Claude Code).
- `claude.ai`, `console.anthropic.com`: Claude Code login.
- `registry.npmjs.org`: npm installs (claude-code, chrome-devtools-mcp, pyright, typescript, knip, eslint, web-ext, vsce, esbuild).
- `pypi.org`, `files.pythonhosted.org`: uv tools (coverage, pip-audit, bandit, vulture, lizard, ruff, pytest, mypy, huggingface_hub) and fastembed.
- `github.com`, `objects.githubusercontent.com`: uv installer, snip and gitleaks release tarballs, the `gh` release data.
- `cli.github.com`: GitHub CLI apt repository key and packages.
- `dl.google.com`: Chrome apt repository (amd64); arm64 uses Debian Chromium.
- `deb.debian.org`, `security.debian.org`: apt packages (base image build).
- `huggingface.co`: fastembed model `BAAI/bge-small-en-v1.5`, fetched once at build time (`HF_HUB_OFFLINE=0`); offline at runtime.

Runtime: the Anthropic and login hosts above, plus `registry.npmjs.org` for the entrypoint's Claude Code update check (fails offline and falls back to the installed version).

### Profile `rust` (`profiles/rust.Dockerfile`)

- `static.rust-lang.org`: rustup-init, the stable toolchain, clippy, rust-analyzer, `wasm32-unknown-unknown`, `llvm-tools-preview`.
- `index.crates.io`, `static.crates.io`, `github.com`: `cargo install` of wasm-pack (non-amd64 only), cargo-audit, cargo-deny, cargo-machete, cargo-llvm-cov, cargo-bloat.
- `github.com` (wasm-pack release tarball, amd64).
- `deb.debian.org`, `security.debian.org`: `gcc`, `libc6-dev`.
- Runtime: `cargo audit` and `cargo deny` fetch the RustSec advisory database from GitHub (`github.com`) on each run; not verified against the crate versions pinned here.

### Profile `cpp` (`profiles/cpp.Dockerfile`)

- `deb.debian.org`, `security.debian.org`: apt packages (g++, clang, clangd, clang-tidy, cppcheck, bear, cmake, make, ninja-build, libclang-rt-dev).
- No other build or runtime hosts.

## Open points

- Whether `/root/.claude/backups/` is written by Claude Code or by the launcher is not verified.
- The `retro` ledger and metrics writers were not traced in full; only the read paths and the default log paths above were confirmed.
