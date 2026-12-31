#!/usr/bin/env bash
# Sync ~/.claude from one git ref of this repo, without touching the checkout you run it from.
#   scripts/sync-claude-config.sh [REF]           dry run (default, REF defaults to HEAD): lists the ~/.claude files
#                                                 that would be overwritten; nothing is written
#   scripts/sync-claude-config.sh --apply [REF]   writes ~/.claude (replaced files are saved in
#                                                 ~/.claude/.provision-backup/<UTC time>/)
#   scripts/sync-claude-config.sh --compare [REF] writes nothing; exit 0 when ~/.claude matches REF, 10 when a file
#                                                 would be overwritten (the driver's pipeline_install_check)
#   scripts/sync-claude-config.sh --list-stale [REF] writes nothing; prints the stale files (see below), exit 10 when
#                                                 there are some, 0 otherwise
# Stale files: the ~/.claude files the last --apply installed (listed in ~/.claude/.provision-manifest) that REF no
# longer has. --apply moves them into ~/.claude/.provision-backup/<UTC time>/, never deletes them. Files not in the
# manifest (user files) are never stale, with one exception: the generated agents/pl-<role>.md copies that older versions
# wrote (generated_agent_copies knows them by their text; a user's own pl-* file stays). Stale links: symlinks in ~/.local/bin into ~/.claude/bin
# whose target is missing or no longer in REF; --apply removes those links (the targets are never touched).
# Steps: refuse while a wave driver runs (.work/<stage>/wave.lock held), make a detached worktree of REF,
# run its scripts/install-claude-config.sh (with --dry-run unless --apply), remove the worktree, print the commit.
# --compare skips the driver guard (the driver itself runs it).
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Same name as DEFAULT_BRANCH_CANDIDATES in the pipeline configuration gitbranch module (the Python source).
MAIN_BRANCH=master
ref="HEAD"
ref_named=0
apply=0
compare=0
list_stale=0

# --compare blocks (exit 10) only when a file of these groups differs from REF; other groups (code: tools, bin,
# skills, ...) are compared to MAIN_BRANCH and reported without blocking.
CLAUDE_BLOCKING_GROUPS=(agents practices)
# The manifest of the files the last --apply installed, and the folder stale files are moved to (both in ~/.claude).
MANIFEST_NAME=.provision-manifest
PIPELINE_PROJECT_NAME=.pipeline-project # PIPELINE_PROJECT_FILE of pipeline/configuration/backlog.py
PROVISION_BACKUP_DIR=.provision-backup
# Top-level names install-claude-config.sh never copies (same list as CLAUDE_CONFIG_SKIP there).
CLAUDE_SKIP_TOP=(.work logs parked projects bin-host settings.json)
# The repo dir a ref installs from: PIPELINE_SRC_DIR when the ref tracks files under it, else the legacy LEGACY_SRC_DIR.
PIPELINE_SRC_DIR=agent-pipeline
LEGACY_SRC_DIR=.claude
# Bytecode caches under the tools tree: --apply deletes them so a stale .pyc never outlives its source (ptest home guard).
PYCACHE_NAME=__pycache__
TOOLS_DIR_NAME=tools
# Symlinks in BIN_LINK_DIR (under $HOME) that point into ~/.claude/CLAUDE_BIN are pipeline links: stale when the target is
# missing or the ref no longer ships it.
BIN_LINK_DIR=.local/bin
CLAUDE_BIN=bin
# The generated agent copies of older versions: agents/<prefix><role>.md for these roles, with one of these texts in it.
# The navigation line replaced the `lp` line of the agent; the fixer had no such line and is known by its description.
AGENTS_DIR_NAME=agents
GENERATED_PREFIX=pl-
GENERATED_ROLES=(arch-auditor architect dev docs-writer examiner fixer freshness-auditor merger ops plan-reviewer publisher
  researcher reviewer scout sec-auditor tester ux-reviewer web-tester)
# shellcheck disable=SC2016 # the backticks are text
GENERATED_NAV_LINE='Code navigation: use Grep and Glob, then Read only the slice you need. (`lp` is a container tool and is not installed on this host.)'
GENERATED_FIXER_START='description: Clears a paused pipeline driver. Runs once when the driver exits blocked (exit 4) with open asks;'

say() { printf '%s\n' "$*"; }
usage() {
  say "usage: scripts/sync-claude-config.sh [--apply|--compare] [REF]"
  say "  default: dry run, lists the ~/.claude files that would be overwritten and the stale ones; nothing is written"
  say "  --apply: write ~/.claude from REF; replaced files are saved in ~/.claude/.provision-backup/<UTC time>/; stale files moved there too"
  say "  --compare: nothing written; exit 0 when ~/.claude matches REF, 10 when it differs"
  say "  --list-stale: print the stale files only; exit 10 when there are some (wins over --apply)"
  say "  --ref REF: sync REF (same as the positional REF); --apply needs it unless this checkout is on $MAIN_BRANCH"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --apply) apply=1 ;;
    --compare) compare=1 ;;
    --list-stale) list_stale=1 ;;
    -h|--help) usage; exit 0 ;;
    --ref)
      [ $# -ge 2 ] || { usage >&2; exit 2; }
      ref="$2"; ref_named=1; shift ;;
    -*) usage >&2; exit 2 ;;
    *) ref="$1"; ref_named=1 ;;
  esac
  shift
done

# --apply without a named REF writes ~/.claude from the checkout you run in: refuse unless it is MAIN_BRANCH.
# A named REF (positional or --ref) is synced from its own commit, so it is allowed from any branch.
if [ "$apply" = 1 ] && [ "$ref_named" = 0 ]; then
  current="$(git -C "$root" symbolic-ref --quiet --short HEAD || true)"
  if [ "$current" != "$MAIN_BRANCH" ]; then
    say "refused: --apply needs $MAIN_BRANCH checked out (now ${current:-detached HEAD}); name the commit with --ref REF"
    exit 1
  fi
fi

# driver_running: succeeds when a wave driver holds a stage lock (flock -n fails on a held lock).
driver_running() {
  local f
  for f in "$root"/.work/*/wave.lock; do
    [ -e "$f" ] || continue
    if ! flock -n "$f" true; then
      say "blocked: a wave driver is mid-step ($f); sync when it stops"
      return 0
    fi
  done
  return 1
}

# pick_src_dir TREE: the repo dir TREE installs from: PIPELINE_SRC_DIR when TREE tracks files under it, else LEGACY_SRC_DIR.
pick_src_dir() {
  if [ -n "$(git -C "$1" ls-files -- "$PIPELINE_SRC_DIR")" ]; then echo "$PIPELINE_SRC_DIR"; else echo "$LEGACY_SRC_DIR"; fi
}
# ref_claude_files TREE: the ~/.claude-relative files that TREE's source dir (pick_src_dir) installs (no skipped top name, no bytecode).
ref_claude_files() {
  local f top s skip src
  src="$(pick_src_dir "$1")"
  while IFS= read -r f; do
    f="${f#"$src"/}"
    top="${f%%/*}"
    skip=0
    case "$f" in *.pyc|*__pycache__/*) skip=1 ;; esac
    for s in "${CLAUDE_SKIP_TOP[@]}"; do
      if [ "$top" = "$s" ]; then skip=1; fi
    done
    if [ "$skip" = 0 ]; then echo "$f"; fi
  done < <(git -C "$1" ls-files -- "$src")
}
# generated_agent_copies: the ~/.claude-relative generated agent copies that are still installed. A file counts only when it is
# a regular file with the name of a generated copy, that same name in its `name:` line and a text only the generator wrote.
generated_agent_copies() {
  local role name f
  for role in "${GENERATED_ROLES[@]}"; do
    name="$GENERATED_PREFIX$role"
    f="$HOME/.claude/$AGENTS_DIR_NAME/$name.md"
    if [ ! -f "$f" ] || [ -L "$f" ]; then continue; fi
    grep -qxF "name: $name" "$f" || continue
    if grep -qxF "$GENERATED_NAV_LINE" "$f" || { [ "$role" = fixer ] && grep -qF "$GENERATED_FIXER_START" "$f"; }; then
      echo "$AGENTS_DIR_NAME/$name.md"
    fi
  done
}
# stale_claude_files TREE: files the last --apply installed (manifest) that TREE no longer has and ~/.claude still holds, and
# the generated agent copies. No manifest yet (first sync): only the generated copies are stale.
stale_claude_files() {
  local manifest="$HOME/.claude/$MANIFEST_NAME" current f
  current="$(ref_claude_files "$1")"
  # A ref with no source files (pick_src_dir) is not a pipeline checkout: every manifest file would look stale, the cs-*-guard hooks among them.
  [ -n "$current" ] || return 0
  generated_agent_copies
  [ -f "$manifest" ] || return 0
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    case "$f" in CLAUDE.md) continue ;; esac # the root rules file of the pipeline source: the ref ships it, never pruned
    if grep -qxF "$f" <<<"$current"; then continue; fi
    if [ -e "$HOME/.claude/$f" ]; then echo "$f"; fi
  done <"$manifest"
}
# prune_stale TREE DST: move the stale files into DST (kept, never deleted); DST is the provision backup dir of this run.
prune_stale() {
  local stale f dst="$2"
  stale="$(stale_claude_files "$1")"
  [ -n "$stale" ] || return 0
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    mkdir -p "$(dirname "$dst/$f")"
    mv "$HOME/.claude/$f" "$dst/$f"
    say "pruned $f (no longer in the ref; kept in $dst)"
  done <<<"$stale"
}
# stale_bin_links TREE: symlinks in $HOME/BIN_LINK_DIR that point into ~/.claude/CLAUDE_BIN whose target is missing or
# no longer in TREE. Links to other paths, and links to a live file TREE ships, are never listed. Empty ref: nothing is stale.
stale_bin_links() {
  local link t rel current
  current="$(ref_claude_files "$1")"
  [ -n "$current" ] || return 0
  for link in "$HOME/$BIN_LINK_DIR"/*; do
    [ -L "$link" ] || continue
    t="$(readlink "$link")"
    case "$t" in "$HOME/.claude/$CLAUDE_BIN"/*) ;; *) continue ;; esac
    rel="$CLAUDE_BIN/${t#"$HOME/.claude/$CLAUDE_BIN"/}"
    if [ -e "$t" ] && grep -qxF "$rel" <<<"$current"; then continue; fi
    echo "$link"
  done
  return 0
}
# remove_bin_links LINKS: remove the listed links (only the links; their targets are never touched).
remove_bin_links() {
  local l
  [ -n "$1" ] || return 0
  while IFS= read -r l; do
    rm -f "$l"
    say "removed link $l (target missing or no longer in the ref)"
  done <<<"$1"
}
# prune_pycache: delete the PYCACHE_NAME dirs under ~/.claude/TOOLS_DIR_NAME (regenerated by Python on next run).
prune_pycache() {
  local tools="$HOME/.claude/$TOOLS_DIR_NAME"
  [ -d "$tools" ] || return 0
  find "$tools" -type d -name "$PYCACHE_NAME" -prune -exec rm -rf {} +
}
# write_manifest TREE: record what TREE installs, so the next sync knows which files it owns, and the checkout it came from (cs-backlog --pipeline).
write_manifest() {
  mkdir -p "$HOME/.claude"
  ref_claude_files "$1" >"$HOME/.claude/$MANIFEST_NAME"
  dirname "$(git -C "$root" rev-parse --path-format=absolute --git-common-dir)" >"$HOME/.claude/$PIPELINE_PROJECT_NAME"
}

if [ "$compare" = 0 ] && [ "$list_stale" = 0 ] && driver_running; then
  exit 1
fi

wt="$(mktemp -d)"
cleanup() {
  git -C "$root" worktree remove --force "$wt/tree" 2>/dev/null || true
  git -C "$root" worktree remove --force "$wt/main" 2>/dev/null || true
  rm -rf "$wt"
}
trap cleanup EXIT

tree="$wt/tree"
git -C "$root" worktree add --detach "$tree" "$ref" >/dev/null
commit="$(git -C "$tree" rev-parse --short HEAD)"
if [ "$list_stale" = 1 ]; then
  stale="$(stale_claude_files "$tree")"
  links="$(stale_bin_links "$tree")"
  if [ -z "$stale$links" ]; then say "none: no stale file"; exit 0; fi
  if [ -n "$stale" ]; then say "$stale"; fi
  if [ -n "$links" ]; then say "$links"; fi
  exit 10
fi
if [ "$compare" = 1 ]; then
  out="$(bash "$tree/scripts/install-claude-config.sh" --dry-run)"
  say "$out"
  # "already done" = the install check passed (checksums match), the same as "none: no file would be overwritten"
  if grep -qE 'none: no file would be overwritten|skip claude-config: already done' <<<"$out"; then
    say "compare: ~/.claude matches commit $commit"
    exit 0
  fi
  # Listing lines are "  <path>" (rsync -i); keep the ones of a blocking group.
  pattern="$(IFS='|'; echo "${CLAUDE_BLOCKING_GROUPS[*]}")"
  if grep -qE "^  ($pattern)/" <<<"$out"; then
    say "compare: ~/.claude differs from commit $commit in ${CLAUDE_BLOCKING_GROUPS[*]}: run scripts/sync-claude-config.sh --apply"
    exit 10
  fi
  # Only code differs: compare it to MAIN_BRANCH (the stage branch may hold code not on master yet). Report, never block.
  base="$MAIN_BRANCH"
  git -C "$root" rev-parse --verify -q "$base" >/dev/null || base="$ref"
  mtree="$wt/main"
  git -C "$root" worktree add --detach "$mtree" "$base" >/dev/null
  mcommit="$(git -C "$mtree" rev-parse --short HEAD)"
  mout="$(bash "$mtree/scripts/install-claude-config.sh" --dry-run)"
  if grep -qE 'none: no file would be overwritten|skip claude-config: already done' <<<"$mout"; then
    say "compare: ${CLAUDE_BLOCKING_GROUPS[*]} match commit $commit; code matches $base ($mcommit)"
  else
    say "compare: code in ~/.claude differs from $base ($mcommit); not blocking"
  fi
  exit 0
fi

say "syncing ~/.claude from $ref ($commit)"

if [ "$apply" = 1 ]; then
  backup_dir="$HOME/.claude/$PROVISION_BACKUP_DIR/$(date -u +%Y%m%dT%H%M%SZ)"
  say "provision backup base: $backup_dir (made only when a file is moved or replaced)"
  bin_links="$(stale_bin_links "$tree")" # before the install: the same links the dry run lists
  bash "$tree/scripts/install-claude-config.sh"
  prune_pycache
  prune_stale "$tree" "$backup_dir"
  remove_bin_links "$bin_links"
  write_manifest "$tree"
else
  bash "$tree/scripts/install-claude-config.sh" --dry-run
  stale="$(stale_claude_files "$tree")"
  if [ -n "$stale" ]; then
    say "stale: the ref no longer has these ~/.claude files (--apply moves them to $PROVISION_BACKUP_DIR, nothing written now):"
    while IFS= read -r f; do say "  $f"; done <<<"$stale"
  fi
  links="$(stale_bin_links "$tree")"
  if [ -n "$links" ]; then
    say "stale: these links in $BIN_LINK_DIR point into ~/.claude/$CLAUDE_BIN with a missing target or one the ref no longer ships (--apply removes the links only, nothing written now):"
    while IFS= read -r f; do say "  $f"; done <<<"$links"
  fi
fi

if [ "$apply" = 1 ]; then
  say "synced ~/.claude from commit $commit"
  say "reminder: restart Claude Code to pick up the new config"
else
  say "dry run of ~/.claude from commit $commit: nothing written; rerun with --apply to write"
fi
