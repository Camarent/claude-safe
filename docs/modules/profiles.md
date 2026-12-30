---
paths: [profiles/]
summary: optional toolchain layers for the container image, one Dockerfile per profile, each stacked on the previous image
---
# profiles

## Purpose
Heavy toolchains kept out of the base image. Each `profiles/<name>.Dockerfile` adds one layer on top of a base image.
[run.sh](../../run.sh) builds them as a chain and caches each result under the profile names.

## Public surface
Three profiles, by file name (`profiles/<name>.Dockerfile`):
- `cpp` - [cpp.Dockerfile](../../profiles/cpp.Dockerfile): g++, clang, clangd (language server), clang-tidy, cppcheck, cmake, make, ninja, bear (compile_commands.json).
- `rust` - [rust.Dockerfile](../../profiles/rust.Dockerfile): rustup (stable), clippy, rust-analyzer, wasm32 target, wasm-pack, cargo-audit, cargo-deny, cargo-machete, cargo-llvm-cov, cargo-bloat, ruff, gcc.
- `go` - [go.Dockerfile](../../profiles/go.Dockerfile): Go, gopls (language server), golangci-lint, deadcode, govulncheck, gcc.

Contract for a new profile: the file starts with `ARG BASE=claude-safe:latest` and `FROM ${BASE}`, then has a `# desc: ...` line. `run.sh` reads that line and prints it in the profile list.

## Key files
- [Dockerfile](../../Dockerfile) - the base image. Its comment points here.

## Invariants and gotchas
- Stacking order matters: `run.sh` passes `--build-arg BASE=<previous image>` to each layer. A profile can only assume what the earlier layers provide.

## Why
- Each toolchain sits in its own layer, so a base image rebuild does not need the heavy toolchains and a profile can be added without touching the others.

## Depends on / used by
- Depends on: [Dockerfile](../../Dockerfile) (base image), `claude-safe:latest` (the `BASE` default), docker.
- Used by: [run.sh](../../run.sh) (builds the chain; `--rebuild` rebuilds all), [README.md](../../README.md) (profile contract).
