# claude-safe

[![CI](https://github.com/Camarent/claude-safe/actions/workflows/ci.yml/badge.svg)](https://github.com/Camarent/claude-safe/actions/workflows/ci.yml) [![coverage](https://codecov.io/gh/Camarent/claude-safe/branch/master/graph/badge.svg)](https://codecov.io/gh/Camarent/claude-safe) [![release](https://img.shields.io/github/v/release/Camarent/claude-safe)](https://github.com/Camarent/claude-safe/releases) [![license](https://img.shields.io/github/license/Camarent/claude-safe)](https://github.com/Camarent/claude-safe/blob/master/LICENSE)

## What it is

Claude Code in a throwaway Docker container. Nothing on the host is reachable
except the folder you explicitly mount.

It also holds an agent pipeline (`agent-pipeline/`) that plans and runs coding tasks
with Claude Code, one task per job, each job in its own git worktree. The
pipeline is optional: the container works without it.

Who it is for: developers who want Claude Code to run commands and edit files
without touching the rest of their machine.

## Requirements

- Supported: a Linux host with Docker and bash 4 or later (the launcher uses `declare -A` and `mapfile`).
  Untested: macOS (its stock bash 3.2 lacks `declare -A` and `mapfile`, so the launcher fails) and
  Windows with WSL.
- Docker (the host runs the images; `claude-safe` needs it).
- bash and git.
- An Anthropic account to log in to Claude Code.
- Disk: enough for the Docker image layers. The size is not measured here; check
  with `docker system df` after `claude-safe --rebuild`.

## Quick start

One install path. Clone into your home folder, then add an alias that points at the
clone's `run.sh`. Use an alias, not a symlink: `run.sh` finds its files from its own path.

    git clone https://github.com/Camarent/claude-safe ~/claude-safe
    echo "alias claude-safe='$HOME/claude-safe/run.sh'" >> ~/.bashrc
    source ~/.bashrc

The first run builds the image, which takes a few minutes. All later examples use `claude-safe`.

    claude-safe                  # mount an empty scratch folder (default)
    claude-safe --here           # mount the folder you run it from
    claude-safe --rebuild        # rebuild the base image and all profile images first

Options (`claude-safe --help` lists them all):

| option | what it does |
|---|---|
| `--cmd STRING` | run STRING with bash instead of the agent TUI |
| `--with a,b` | add toolchain profiles (see Profiles below) |
| `--with gpu` | pass all NVIDIA GPUs into the container (needs nvidia-container-toolkit) |
| `--publish PORT` | publish container port PORT on 127.0.0.1 only; repeatable |
| `--ponytail` | enable the ponytail plugin (minimal-code bias); off by default |
| `--firewall` | restrict outbound network to the hosts in `firewall-allow.txt`; off by default. The proxy allows CONNECT to port 443 only |
| `--here` | mount the folder you run it from instead of the empty scratch folder |
| `--rebuild` | rebuild the base image and all profile images first |
| `--compact N` | hard auto-compact window, e.g. `150k` or `200000` (100k-1M; default: auto) |
| `--no-snip` | disable snip output filtering (see Token filtering) |
| `--no-secrets` | pass no GH, Cloudflare or pipeline tokens and mount no browser profile |
| `--with-gh-token` | forward the host's `GH_TOKEN` (or `GITHUB_TOKEN`, or `gh auth token`) and git name and email into the session; off by default, on if `~/.config/claude-safe/forward-gh` exists |
| `--with-cloudflare-token` | forward the host's `CLOUDFLARE_API_TOKEN` into the session; off by default |
| `-h`, `--help` | show the full help and exit |

Log in to your Anthropic account when Claude Code asks on first run.

## Browsing

The container ships its own Chrome, driven through Google's `chrome-devtools-mcp`.
Claude can navigate, click, fill forms, screenshot and read the DOM *after* JS has
run — which is what makes dynamically rendered pages (Maps reviews, SPAs) readable.

Chrome runs **headful on a virtual display (Xvfb)**, not `--headless`: headless is
the loudest bot-detection signal there is. Verified in-container: `navigator.webdriver`
is false, no "Headless" in the UA, plugins present.

The profile lives in `browser-profile/` on the host and is mounted into the
container, so cookies and logins survive `--rm`. Two consequences worth knowing:

- **Consent walls are a one-time cost.** Google shows an interstitial before Maps.
  Ask Claude to click "Accept all" once; the `SOCS` cookie persists and every later
  session goes straight through.
- **Let the browser close cleanly.** Chrome flushes its cookie DB on shutdown. If a
  session is killed hard, the last cookies are lost — and the profile keeps a stale
  `SingletonLock`. The entrypoint clears those locks on start, so this self-heals.

Delete `browser-profile/` to start from a clean browser.

Scope: the container browses from your host's IP with a fresh profile. It is not a
way around hard bot walls — if a site refuses it, open that page in your own Chrome.

## Token filtering

[snip](https://github.com/edouard-claude/snip) (MIT, Go) installs as a PreToolUse
hook on Bash. It runs each shell command itself, passes the output through a
declarative YAML filter, and hands Claude the condensed result. 132 filters ship
with it — git, gh, grep, rg, find, ls, curl, docker, make and the usual test
runners. Measured in this image:

| command | raw | filtered | saved |
|---|---|---|---|
| `grep -rn chrome .` | 390 KB | 5.3 KB | 99% |
| `find . -type f` | 128 KB | 1.9 KB | 99% |
| `git diff HEAD~1` | 7.4 KB | 369 B | 96% |
| `git log` | 1.5 KB | 173 B | 89% |
| `curl example.com` | 559 B | 121 B | 79% |

Commands with no matching filter, or whose output is already small, pass through
untouched. A non-zero exit keeps its real stderr and exit code, so failures stay
readable; raw output is also saved under `~/.local/share/snip/tee/` in the
container and its path is printed to stderr.

Two things to know:

- **It rewrites commands.** `git status` is run as `git status --porcelain`,
  `go test` as `go test -json`. A summary line names any injected flags.
- **A clean `git status` comes back empty** rather than "nothing to commit". The
  filter has no `on_empty` case for it, so silence means clean.

`claude-safe --no-snip` takes it out of the loop entirely.

## Profiles (optional toolchains)

The base image holds what every session needs: node, git, gh, Chrome, python/uv with the
QA tools (coverage, pip-audit, bandit, vulture, lizard, ruff, pytest + pytest-cov), JS audit tools in `/opt/jstools`
(knip, jscpd, madge, eslint), ctags, pyright and tsc --lsp (TypeScript 7), snip,
gitleaks, claude-code. Heavier toolchains are separate layers in `profiles/`
(`claude-safe --help` lists them with their `# desc:` lines):

| profile | contents |
|---|---|
| `cpp`    | g++, clang, clangd (language server), clang-tidy, cppcheck, cmake, make, ninja, bear (compile_commands.json) |
| `rust`   | rustup (stable), clippy, rust-analyzer, wasm32 target, wasm-pack, cargo-audit, cargo-deny, cargo-machete, cargo-llvm-cov, cargo-bloat, ruff, gcc |
| `go`     | Go, gopls (language server), golangci-lint, deadcode, govulncheck, gcc |
| `gpu`    | feature, no image: pass all NVIDIA GPUs into the container (needs nvidia-container-toolkit) |

    claude-safe --with rust
    claude-safe --here --with rust,cpp
    claude-safe --with gpu

Each combination is built once and cached as `claude-safe:<profiles>` (sorted, e.g.
`claude-safe:cpp-rust`); shared prefix layers are reused. `--rebuild` rebuilds the
base image, every available profile, and any combination image built earlier, so remove
combinations you no longer use (`docker rmi claude-safe:<tag>`) first. Add a profile by dropping
`profiles/<name>.Dockerfile` that starts with `ARG BASE=claude-safe:latest` / `FROM ${BASE}` plus a `# desc: ...` line.

Rust lives in `/opt/rustup` + `/opt/cargo`; pin wasm-pack with
`--build-arg WASM_PACK_VERSION=x.y.z`. Chrome and Node are in the base, so
`wasm-pack test --headless --chrome` works with the `rust` profile.

Extra tools beyond the image are listed, vetted and pinned in `agent-pipeline/EXTRA-TOOLS.md`.
When you bump a baked-in tool there, bump its `ARG` in the Dockerfile too.

## Sandbox

Modes: `claude-safe` mounts only `scratch/`; `--here` mounts the folder you run it
from; `--rebuild` rebuilds the images. Mounts are read-write. Network access is on.

### Users and ownership

The container starts as root only long enough to update Claude Code to the latest version at every start (the version pinned in the Dockerfile is the offline fallback), install vetted `apt`
rows from `EXTRA-TOOLS.md` and re-own leftovers, then drops to the unprivileged `node` user
mapped to your host uid/gid (`HOME` stays `/root`, owned by that user). Files created in the
mounted folders belong to you on the host. Chrome runs with `--no-sandbox` because the
container does not allow user namespaces.

### Risks

The container starts as root and drops to the node user, and it has network access. Host GitHub and Cloudflare tokens are not forwarded by default: pass `--with-gh-token` to forward the host's GH_TOKEN (or GITHUB_TOKEN), and `--with-cloudflare-token` to forward CLOUDFLARE_API_TOKEN. Each flag forwards only its own token, for the session only. The forward-gh marker file (`~/.config/claude-safe/forward-gh`) turns GitHub forwarding on without the flag. `PIPELINE_CLAUDE_TOKEN` is forwarded without a flag when it is set in the environment or in the `~/.config/claude-safe/pipeline-claude-token` file; `--no-secrets` drops it.

## Safety

Read this before you run the pipeline unattended.

- Default mode: tool calls outside the allowlist ask for permission.
- Auto mode (opt-in): `python3 -I scripts/pipeline_auto.py feature --feature F` or
  `python3 -I scripts/pipeline_auto.py run <name>` starts a stage in auto permission mode.
  Claude decides each action; the allowlist prompt is gone. The script keeps the other
  default flags and then runs `cs-wave`. Use it only on a stage you have read.
  This repo sets `launcher` in `pipeline.json`, so a bare `cs-wave run` (without the auto
  flags) is refused with exit 2 and names the launcher to use instead.
  claude-safe stages need it: the default `acceptEdits` mode lets edits through but blocks a task's test command with another prefix in headless sessions.
  The lead never widens the allowlist to get past a prompt.
- Container: it starts as root only for the setup steps (see Users and ownership above),
  then runs as the `node` user. It has network access.
- Mounts: the folders you mount are read-write, including `./agent-pipeline` when you mount the
  project. A session can change pipeline files there.
  If you mount this checkout itself, the next start runs its `entrypoint.sh` and tools as root,
  and you run its `run.sh` on the host. Review the changes before you start it again.
- Tokens: the session gets no host GitHub or Cloudflare token by default. `--with-gh-token` forwards `GH_TOKEN`
  or `GITHUB_TOKEN` (also on when the forward-gh marker file exists); `--with-cloudflare-token` forwards
  `CLOUDFLARE_API_TOKEN`. `PIPELINE_CLAUDE_TOKEN` is forwarded without a flag, unless `--no-secrets` is given.
  A forwarded token can be read and used by anything in the session, including auto mode. Pass a flag
  only when the stage needs it, and use a token with the smallest scope you can.
- Sync: `scripts/sync-claude-config.sh` is a dry run by default. It lists what it would
  overwrite in `~/.claude`. Add `--apply` only after you read the list.
  `--apply` waits until no pipeline driver is mid-step.
- Images: the base image pins its Node base by digest (`FROM ...@sha256:`). Extra tools are
  pinned in `agent-pipeline/EXTRA-TOOLS.md`.

## Pipeline

The pipeline in `agent-pipeline/` plans and runs coding tasks with Claude Code. It is
optional. Start with [agent-pipeline/README.md](agent-pipeline/README.md) for the five-minute
guide.

`python3 -I scripts/pipeline_auto.py run <name>` (auto mode, see Safety) is for this repo only.
In another project, run a planned stage with `/run-feature <name>`. A stage runs many headless
agents, and each one costs tokens. The [pipeline readme](agent-pipeline/README.md) covers the rest.

Invented names, in plain words:

- `cs-*` wrappers: the command-line entry points, one per tool, in `agent-pipeline/bin`.
- `codenames.py`: a helper in `agent-pipeline/tools` that pulls identifiers and file paths out of `lp` hit lines.
- retro (`agent-pipeline/tools/retro`): the modules that record what a run cost and what it taught (`cs-numbers`, `cs-retro`, `cs-ledger`, `cs-lead-cost`, `cs-agent-cost`).
- strata: the local model the pipeline asks for cheap reads (summaries, related files). When it is down, the step is skipped and logged, not failed.

### Development workflow

`master` is the only long-lived branch. Work happens on a short-lived branch, goes through a pull request, and is
squash-merged once the GitHub `ci` workflow (`.github/workflows/ci.yml`) is green. Its `checks` job runs, in order:
`scripts/dev.sh sync`, `lockcheck`, the installs for the binary-dependent tests, `scripts/dev.sh check`, `dead`, `sec`, `ccn`,
`ruffbase`, `nolit`, `links`, shellcheck over the runner scripts, hadolint over the Dockerfile, the node test for the
UX shots helper, `itest`, and the combined coverage of the `cov-shard` jobs (`scripts/dev.sh cov` in five shards) with its upload. Its `secrets` job runs gitleaks over the full
history, and its `privacy` job runs the personal-address blocklist. Before opening the PR run the same
checks locally: `scripts/dev.sh gate --ext` (`check`, `dead`, `sec`, `ccn`, `ruffbase`, `nolit`, `lockcheck`), then
`scripts/dev.sh cov`. `check` also runs shellcheck and hadolint through `shlint`. `scripts/pr-gate.sh` (`cs-pr-gate`)
adds the container suite, which CI does not run (it needs the `claude-safe:rust` image).

### Setting up a new machine

1. Clone the repo, then `scripts/dev.sh sync` (needs `uv` and a system Python 3.11+).
2. Docker host: `claude-safe --rebuild`.
3. Install `agent-pipeline` into `~/.claude` with `scripts/sync-claude-config.sh --apply` (run it without `--apply` first to see what would be overwritten).
4. Per-machine values stay out of git: host paths come from `~` or `$HOME` in `agent-pipeline/paths.json`, tokens from the
   environment or an untracked `~/.config/secrets.env` (`chmod 600`), never from the repo.
5. Privacy blocklist: copy `agent-pipeline/git/privacy.gitconfig.example` to `agent-pipeline/git/privacy.gitconfig` (untracked) and set
   your own regex; optionally add the same regex as repo secret `PRIVACY_BLOCKLIST` for the CI `privacy` job.

### Browser checks: chrome-devtools MCP on the host

`web-tester` and `ux-reviewer` drive Chrome through the `chrome-devtools` MCP server. The MCP server runs as root, and Chrome must not run as root, so the server starts Chrome through a wrapper that switches to the unprivileged `browser` user.

1. Create the `browser` user, then the wrapper `/usr/local/bin/chrome-nonroot`. Its text comes from `wrapper_text` in `agent-pipeline/tools/pipeline/extra_tools.py`: it runs `runuser -u browser -- env HOME=<home> ... google-chrome` with `"$@"`.
2. Register the server with the wrapper as Chrome binary and `--no-sandbox`:
   `claude mcp add chrome-devtools -- npx -y chrome-devtools-mcp@latest --executablePath /usr/local/bin/chrome-nonroot --no-sandbox`
3. Check with `claude mcp list`: the `chrome-devtools:` line says `Connected` and contains `--no-sandbox` and `chrome-nonroot`. `browser_ok()` in `extra_tools.py` reads that same line.

## License

MIT. See `LICENSE` (Copyright (c) 2026 Camarent).
