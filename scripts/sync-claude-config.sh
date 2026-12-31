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
# wrote (generated_agent_copies in generated_agents.sh knows them by their text). Such a copy moves even when the user
# has edited it; a pl-* file that the generator did not write stays. Stale links: symlinks in ~/.local/bin into ~/.claude/bin
# whose target is missing or no longer in REF; --apply removes those links (the targets are never touched).
# Live drivers: --apply waits until no driver of any project is mid-step (wait_for_drivers), writes, then lets them go on with the new
# tools. It asks the drivers to pause for at most 30 minutes, then waits for a moment when no step runs, or for the end of a driver older
# than the gate: run it in the background. A sync started by a step of a running driver is refused; a fixer session may sync.
# Steps: with --apply wait for the drivers, make a detached worktree of REF, run its scripts/install-claude-config.sh
# (with --dry-run unless --apply), remove the worktree, print the commit.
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
# The lock files in ~/.claude shared with the drivers: INSTALL_GATE_LOCK and INSTALL_REQUEST_LOCK of pipeline/configuration/install_locks.py.
GATE_LOCK=.install-gate.lock
REQUEST_LOCK=.install-request.lock
# The lock files a driver or plan run holds in its project's .work: STAGE_LOCK, FEATURE_LOCK and PLAN_RUN_LOCK of the pipeline configuration.
DRIVER_LOCKS=(/wave.lock /feature.lock /plan_run.lock)
WAIT_POLL_S=1
# Seconds a waiting sync may keep the paused drivers of other projects idle (env CLAUDE_SYNC_ASK_MAX_S): the default time limit of one session.
ASK_MAX_S="${CLAUDE_SYNC_ASK_MAX_S:-1800}"
# shellcheck source=scripts/generated_agents.sh
. "$root/scripts/generated_agents.sh"

say() { printf '%s\n' "$*"; }
usage() {
  say "usage: scripts/sync-claude-config.sh [--apply|--compare] [REF]"
  say "  default: dry run, lists the ~/.claude files that would be overwritten and the stale ones; nothing is written"
  say "  --apply: write ~/.claude from REF; replaced files are saved in ~/.claude/.provision-backup/<UTC time>/; stale files moved there too; waits while a driver is mid-step"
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
  ref="$MAIN_BRANCH" # not HEAD: the checkout may switch branches while the sync waits for drivers
fi

# is_ancestor PID OF: succeeds when PID is OF or started it, directly or not.
is_ancestor() {
  local p="$2"
  while [ "${p:-0}" -gt 1 ]; do
    if [ "$p" = "$1" ]; then return 0; fi
    p="$(awk '/^PPid:/ { print $2 }' "/proc/$p/status" 2>/dev/null || true)"
  done
  return 1
}
# holds_lock PID NAME...: succeeds when PID holds a file lock on an open file whose path ends in one of NAMES.
holds_lock() {
  local pid="$1" name fd args=()
  shift
  for name in "$@"; do args+=(-o -lname "*$name"); done
  while IFS= read -r fd; do
    if grep -q '^lock:' "/proc/$pid/fdinfo/$fd" 2>/dev/null; then return 0; fi
  done < <(find "/proc/$pid/fd" -maxdepth 1 \( "${args[@]:1}" \) -printf '%f\n' 2>/dev/null)
  return 1
}
# pids_with FILE: the processes that have FILE open.
pids_with() {
  find /proc/[0-9]*/fd -maxdepth 1 -lname "$(realpath -m "$1")" -printf '%h\n' 2>/dev/null | sort -u | sed 's|/proc/||; s|/fd$||' || true
}
# mid_step_ancestor: prints the driver that started this script from a step it still runs: a sync would wait for that step, and the step
# for the sync. A driver between two steps (its own sync) holds no stage lock and has opened its gate; the parent of a fixer session holds the gate only.
mid_step_ancestor() {
  local p=$$
  while [ "${p:-0}" -gt 1 ]; do
    if holds_lock "$p" /wave.lock /plan_run.lock || { holds_lock "$p" "/$GATE_LOCK" && holds_lock "$p" /feature.lock; }; then
      say "$p"
      return 0
    fi
    p="$(awk '/^PPid:/ { print $2 }' "/proc/$p/status" 2>/dev/null || true)"
  done
  return 1
}
# gate_free: succeeds when no step uses ~/.claude: this script now has the gate (fd 9), or each process that holds it only waits for a sync
# below it, this one or another (a fixer session that syncs).
gate_free() {
  local pid sync waiting found=0 holders=() syncs=()
  if flock -n 9; then return 0; fi
  for pid in $(pids_with "$HOME/.claude/$GATE_LOCK"); do
    if holds_lock "$pid" "/$GATE_LOCK"; then holders+=("$pid"); fi
  done
  for pid in $(pids_with "$HOME/.claude/$REQUEST_LOCK"); do
    # a gate holder that opens the request file only looks whether a sync waits
    case " ${holders[*]} " in *" $pid "*) ;; *) syncs+=("$pid") ;; esac
  done
  for pid in "${holders[@]}"; do
    waiting=0
    for sync in "${syncs[@]}"; do
      if is_ancestor "$pid" "$sync"; then waiting=1; break; fi
    done
    if [ "$waiting" = 0 ]; then return 1; fi
    found=1
  done
  [ "$found" = 1 ] # a holder that is not visible here counts as busy
}
# ungated_driver: prints a driver or plan run, of any project, that uses this HOME but not the gate file: one started from tools older than
# the gate, or from a checkout. It cannot be asked to stop at a safe point, so a sync waits for its end. Fails when there is none.
ungated_driver() {
  local gate line pid lock name args=()
  gate="$(realpath -m "$HOME/.claude/$GATE_LOCK")"
  for name in "${DRIVER_LOCKS[@]}"; do args+=(-o -lname "*/.work*$name"); done
  while IFS= read -r line; do
    pid="${line%% *}"; pid="${pid#/proc/}"; pid="${pid%%/*}"
    lock="${line#* }"
    grep -qzxF "HOME=$HOME" "/proc/$pid/environ" 2>/dev/null || continue
    if is_ancestor "$pid" $$; then continue; fi
    if [ -n "$(find "/proc/$pid/fd" -lname "$gate" 2>/dev/null)" ]; then continue; fi
    say "pid $pid ($lock)"
    return 0
  done < <(find /proc/[0-9]*/fd -maxdepth 1 \( "${args[@]:1}" \) -printf '%p %l\n' 2>/dev/null)
  return 1
}
# wait_for_drivers: returns once no step of any project uses ~/.claude, and keeps new drivers out until this script ends (fds 8 and 9).
# First the drivers without the gate end on their own; only then the request lock stops the others at their next safe point, so they never
# idle behind a driver that cannot stop. A step can last hours (a usage limit), so the request ends after ASK_MAX_S and is not made again: the
# paused drivers go on, and this script waits for a moment when no step runs. Nothing is written to ~/.claude but the two empty lock files; no
# process gets a signal.
wait_for_drivers() {
  local who told="" claude="$HOME/.claude" asked_at="" asking=1
  if who="$(mid_step_ancestor)"; then
    say "refused: a step of a running driver (pid $who) started this sync, which waits for that step to end. Nothing was written. Run it outside the driver, or leave it to the driver's own sync"
    exit 1
  fi
  mkdir -p "$claude"
  exec 8>>"$claude/$REQUEST_LOCK" 9>>"$claude/$GATE_LOCK"
  while :; do
    if who="$(ungated_driver)"; then
      who="waiting for the end of a driver that cannot pause: $who"
      flock -u 8
    elif [ "$asking" = 0 ] && ! gate_free; then
      who="waiting until no step runs; the other projects go on, since their steps took longer than ${ASK_MAX_S}s"
    elif ! flock -n 8; then
      who="waiting for another sync"
    elif gate_free; then
      # the request keeps gated drivers out from here; a driver without the gate may have started meanwhile
      if ! ungated_driver >/dev/null; then return 0; fi
      flock -u 8
      continue
    else
      asked_at="${asked_at:-$SECONDS}"
      if [ "$asking" = 0 ] || [ $((SECONDS - asked_at)) -ge "$ASK_MAX_S" ]; then
        asking=0
        flock -u 8
        continue
      fi
      who="waiting for the running steps of the drivers to end; they go on after the sync"
    fi
    flock -u 9
    if [ "$told" != "$who" ]; then say "$who (nothing is written yet, stop this script to cancel)"; told="$who"; fi
    sleep "$WAIT_POLL_S" 8>&- 9>&-
  done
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
  local stale f why dst="$2"
  stale="$(stale_claude_files "$1")"
  [ -n "$stale" ] || return 0
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    mkdir -p "$(dirname "$dst/$f")"
    mv "$HOME/.claude/$f" "$dst/$f"
    why="no longer in the ref"
    case "$f" in "$AGENTS_DIR_NAME/$GENERATED_PREFIX"*) why="$GENERATED_NOTE" ;; esac
    say "pruned $f ($why; kept in $dst)"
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

if [ "$apply" = 1 ] && [ "$compare" = 0 ] && [ "$list_stale" = 0 ]; then
  wait_for_drivers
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
  SYNC_PROVISIONS_CODE_SEARCH=1 bash "$tree/scripts/install-claude-config.sh"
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
    if grep -q "^$AGENTS_DIR_NAME/$GENERATED_PREFIX" <<<"$stale"; then say "each $AGENTS_DIR_NAME/$GENERATED_PREFIX* file above is $GENERATED_NOTE"; fi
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
  # last, and after the locks are free: a download must not hold up a driver that waits for this sync
  { flock -u 8; flock -u 9; } 2>/dev/null || true
  code_search="$HOME/.claude/tools/search/ask_env.py"
  if [ -f "$code_search" ]; then
    python3 -I "$code_search" 8>&- 9>&- || say "code search: ~/.claude is synced; only the embedding model is missing, the next sync tries again"
  fi
else
  say "dry run of ~/.claude from commit $commit: nothing written; rerun with --apply to write"
fi
