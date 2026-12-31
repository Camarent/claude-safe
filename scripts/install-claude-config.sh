#!/usr/bin/env bash
# Install ~/.claude from the pipeline dir of this checkout (agent-pipeline/, else .claude/): the claude-config step, on its own.
# Running it is the whole step; it has no other provision steps.
# Rerunnable: a run that finds nothing to change prints "skip claude-config: already done".
#   scripts/install-claude-config.sh
#   scripts/install-claude-config.sh --dry-run   lists the files it would overwrite in ~/.claude, writes nothing
set -euo pipefail

say() { printf '%s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 2; }

# claude-config: source is the pipeline dir of this checkout, the one place the pipeline is changed. Every run
# re-syncs it: a file that differs from the checkout is replaced (the old copy goes to
# ~/.claude/.provision-backup/<UTC time>/), so a pipeline update reaches the VM by rerunning this step.
# Nothing is deleted: files that exist only on the VM (credentials, own skills, memory) stay, and so does a
# file the checkout removed or renamed (delete those by hand). One exception: the generated agents/pl-<role>.md copies of
# older versions move to that backup folder, edited ones too (generated_agents.sh). settings.json is merged with existing keys
# winning. The files name the installed home `~/.claude`, so the same copy works on every host.
# The pipeline dir of this checkout: PIPELINE_SRC_DIR when it exists, else LEGACY_SRC_DIR (same names as pick_src_dir
# in sync-claude-config.sh).
PIPELINE_SRC_DIR=agent-pipeline
LEGACY_SRC_DIR=.claude
CHECKOUT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/generated_agents.sh
. "$CHECKOUT/scripts/generated_agents.sh"
SRC_CLAUDE="$CHECKOUT/$(if [ -d "$CHECKOUT/$PIPELINE_SRC_DIR" ]; then echo "$PIPELINE_SRC_DIR"; else echo "$LEGACY_SRC_DIR"; fi)"
CLAUDE_CONFIG_SKIP=(.work logs parked projects bin-host settings.json)
CLAUDE_CONFIG_EXCLUDE=(--exclude=__pycache__ --exclude='*.pyc')
CLAUDE_CONFIG_BACKUP_DIR=".provision-backup"
# Per-PC overlay (untracked, under the claude-safe config dir of this home): git identity and autoMode.allow entries.
LOCAL_SETTINGS_OVERLAY="$HOME/.config/claude-safe/settings-overlay"
LOCAL_GITCONFIG="$HOME/.config/claude-safe/gitconfig"
# claude_config_sync ITEM [rsync option...]: one item of the checkout into ~/.claude (extra options: -n -i for a dry run).
claude_config_sync() {
  local n="$1"
  shift
  rsync -a "${CLAUDE_CONFIG_EXCLUDE[@]}" "$@" "$SRC_CLAUDE/$n" "$HOME/.claude/"
}
# claude_config_drift: succeeds when some file of the checkout is missing or different in ~/.claude (`>f` = file to send).
# A failing rsync dies here: it must not read as "no drift" and print "already done".
# claude_config_save_replaced ITEM BACKUP: copies the files rsync would replace into BACKUP. A copy, not rsync --backup: that
# renames the old file away before the new one lands, and a hook (cs-*-guard in bin) that fires in the gap blocks every tool call.
claude_config_save_replaced() {
  local out line
  out="$(claude_config_sync "$1" -n -i -c)" || die "rsync dry run failed for $1: nothing saved, nothing changed"
  while IFS= read -r line; do
    case "$line" in
      '>f+++++++++'*) ;;
      '>f'*) mkdir -p "$2"; (cd "$HOME/.claude" && cp --parents -p -- "${line:12}" "$2/") ;;
    esac
  done <<<"$out"
}
claude_config_drift() {
  local n out
  for n in $(claude_config_items); do
    out="$(claude_config_sync "$n" -n -i -c)" || die "rsync dry run failed for $n: nothing checked, nothing changed"
    grep -q '^>f' <<<"$out" && return 0
  done
  return 1
}
claude_config_items() {
  local f n s
  for f in "$SRC_CLAUDE"/* "$SRC_CLAUDE"/.[!.]*; do
    [ -e "$f" ] || continue
    n="$(basename "$f")"
    for s in "${CLAUDE_CONFIG_SKIP[@]}"; do [ "$n" = "$s" ] && continue 2; done
    echo "$n"
  done
}
check_claude_config() {
  local n b
  [ -d "$SRC_CLAUDE" ] || return 1
  for n in $(claude_config_items); do [ -e "$HOME/.claude/$n" ] || return 1; done
  ! claude_config_drift || return 1
  [ -z "$(generated_agent_copies)" ] || return 1
  for b in "$SRC_CLAUDE"/bin/*; do [ -e "$HOME/.local/bin/$(basename "$b")" ] || return 1; done
  [ -f "$HOME/.claude/settings.json" ] && jq -e '.hooks' "$HOME/.claude/settings.json" >/dev/null 2>&1 \
    && ! grep -qE '(^|[^/])cs-[a-z]+-guard' "$HOME/.claude/settings.json"
}
# Hooks call cs-*-guard by bare name and end in "|| exit 2", which blocks every tool call when ~/.local/bin is
# not on PATH (fresh VM before re-login). Rewrite them to absolute paths; idempotent (lookbehind skips done ones).
absolutize_hooks() {
  local f="$1" tmp
  tmp="$(mktemp)"
  jq '(.. | strings) |= gsub("(?<![/])(?<n>cs-[a-z]+-guard)"; "$HOME/.claude/bin/\(.n)")' "$f" >"$tmp" && cat "$tmp" >"$f"
  rm -f "$tmp"
}
# move_generated_copies BACKUP: move the generated agent copies of older versions into BACKUP (kept, never deleted).
move_generated_copies() {
  local f
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    mkdir -p "$1/$AGENTS_DIR_NAME"
    mv "$HOME/.claude/$f" "$1/$f"
    say "moved $f to $1 ($GENERATED_NOTE)"
  done <<<"$(generated_agent_copies)"
}
step_claude_config() {
  local n b dst="$HOME/.claude"
  [ -d "$SRC_CLAUDE" ] || { say "error: $SRC_CLAUDE not found" >&2; return 1; }
  mkdir -p "$dst" "$HOME/.local/bin"
  if ! grep -qF "install-claude-config: local-bin" "$HOME/.profile" 2>/dev/null; then
    printf '%s\n' 'case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) PATH="$HOME/.local/bin:$PATH" ;; esac  # install-claude-config: local-bin' >>"$HOME/.profile"
  fi
  local backup
  backup="$dst/$CLAUDE_CONFIG_BACKUP_DIR/$(date -u +%Y%m%dT%H%M%SZ)"
  say "replaced files, if any, go to $backup"
  move_generated_copies "$backup"
  for n in $(claude_config_items); do
    claude_config_save_replaced "$n" "$backup"
    claude_config_sync "$n"
  done
  [ ! -d "$backup" ] || say "replaced files were saved in $backup"
  for b in "$SRC_CLAUDE"/bin/*; do ln -sfn "$dst/bin/$(basename "$b")" "$HOME/.local/bin/$(basename "$b")"; done
  if [ ! -f "$dst/settings.json" ]; then
    cp "$SRC_CLAUDE/settings.json" "$dst/settings.json"
  else
    cp "$dst/settings.json" "$dst/settings.json.bak"
    jq -s '.[0] * .[1]' "$SRC_CLAUDE/settings.json" "$dst/settings.json.bak" >"$dst/settings.json"
  fi
  absolutize_hooks "$dst/settings.json"
  # The per-PC overlay (untracked, not in the checkout) adds its autoMode.allow entries after the merge; no overlay, no change.
  if [ -f "$SRC_CLAUDE/tools/local_settings.py" ]; then
    python3 -I "$SRC_CLAUDE/tools/local_settings.py" --overlay "$LOCAL_SETTINGS_OVERLAY" --settings "$dst/settings.json" \
      || die "settings overlay failed: fix $LOCAL_SETTINGS_OVERLAY or $dst/settings.json (see the error above) and rerun"
  else
    say "no tools/local_settings.py in $SRC_CLAUDE: settings overlay not applied (older pipeline dir)"
  fi
  say "reminder: hooks in settings.json need snip (step snip) and ~/.local/bin on PATH; restart Claude Code to pick them up"
}

# provision_code_search: the embedding library and model of `lp find`, in the folder pipeline.configuration names (ASK_HOME). A second run finds
# them and does nothing. Never fails the install: without them `lp find` searches by keyword, and the script says what is missing.
provision_code_search() {
  local installer="$SRC_CLAUDE/tools/search/ask_env.py"
  [ -f "$installer" ] || return 0   # older pipeline dir
  [ -z "${SYNC_PROVISIONS_CODE_SEARCH:-}" ] || return 0   # sync-claude-config.sh runs it itself, once its own work is done and the drivers go on
  python3 -I "$installer" || say "code search: continuing without the embedding model; rerun scripts/install-claude-config.sh to try again"
}

# dry_run_claude_config: print the checkout files that a real run would overwrite or add in ~/.claude (rsync -n -i, `>f` lines); writes nothing.
dry_run_claude_config() {
  local n line out count=0
  say "dry run: files that would change in $HOME/.claude (nothing written):"
  for n in $(claude_config_items); do
    out="$(claude_config_sync "$n" -n -i -c)" || die "rsync dry run failed for $n: nothing listed, nothing changed"
    while IFS= read -r line; do
      case "$line" in '>f'*) say "  ${line:12}"; count=$((count + 1)) ;; esac
    done <<<"$out"
  done
  if [ "$count" = 0 ]; then say "  none: no file would be overwritten; the changes below may still apply"; fi
  # never as a "  <path>" line: sync --compare reads those as files that differ from the ref and blocks the driver
  while IFS= read -r line; do
    [ -z "$line" ] || say "a real run moves $line to $CLAUDE_CONFIG_BACKUP_DIR ($GENERATED_NOTE)"
  done <<<"$(generated_agent_copies)"
  say "not listed here, a real run also changes: settings.json (merged; old copy kept as settings.json.bak), ~/.local/bin symlinks, ~/.profile PATH line"
  return 0
}
# Identity guard: the sync replaces ~/.claude/git/gitconfig with the checkout's copy. When the installed copy has a user.email
# and the checkout's has none, a sync would erase this PC's identity, unless the local gitconfig carries its own name and
# email. Succeeds when nothing is at risk or the local identity is set. A dry run only warns: identity_guard prints the
# steps and returns 1 for a real run.
identity_guard() {
  local dry_run="$1" installed="$HOME/.claude/git/gitconfig" checkout_git="$SRC_CLAUDE/git/gitconfig"
  git config -f "$installed" user.email >/dev/null 2>&1 || return 0
  git config -f "$checkout_git" user.email >/dev/null 2>&1 && return 0
  if git config -f "$LOCAL_GITCONFIG" user.name >/dev/null 2>&1 && git config -f "$LOCAL_GITCONFIG" user.email >/dev/null 2>&1; then
    return 0
  fi
  if [ "$dry_run" = 1 ]; then
    say "warning: a real run would replace the git identity in $installed with the checkout's (none); set it first, see the steps a real run prints"
    return 0
  fi
  say "refused: the git identity in $installed would be erased by this sync. Nothing was written. Set this PC's identity, then rerun:"
  say "  git config -f ~/.config/claude-safe/gitconfig user.name \"<your name>\""
  say "  git config -f ~/.config/claude-safe/gitconfig user.email \"<your email>\""
  say "  write ~/.config/claude-safe/settings-overlay (optional, this PC's auto-mode rules): {\"autoMode\": {\"allow\": [\"<rule>\"]}}"
  say "then rerun scripts/install-claude-config.sh"
  return 1
}
main() {
  [ "$(id -u)" != 0 ] || die "run as a normal user, not as root"
  local dry_run=0
  case "${1:-}" in
    "") ;;
    --dry-run) dry_run=1 ;;
    *) die "usage: scripts/install-claude-config.sh [--dry-run]" ;;
  esac
  if check_claude_config; then
    say "skip claude-config: already done"
    [ "$dry_run" = 1 ] || provision_code_search
    return 0
  fi
  identity_guard "$dry_run" || return 2
  if [ "$dry_run" = 1 ]; then dry_run_claude_config; return 0; fi
  say "start claude-config"
  local rc
  set +e
  ( set -e; step_claude_config )
  rc=$?
  set -e
  if [ "$rc" = 0 ]; then say "done claude-config"; provision_code_search
  else say "FAIL claude-config (exit $rc)"; return "$rc"; fi
}

main "$@"
