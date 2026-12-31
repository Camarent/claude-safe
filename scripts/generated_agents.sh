# shellcheck shell=bash
# The generated agent copies (~/.claude/agents/pl-<role>.md) that older versions wrote. Sourced by install-claude-config.sh and
# sync-claude-config.sh, which move them into the backup folder; a copy the user has edited moves too.
AGENTS_DIR_NAME=agents
GENERATED_PREFIX=pl-
GENERATED_ROLES=(arch-auditor architect dev docs-writer examiner fixer freshness-auditor merger ops plan-reviewer publisher
  researcher reviewer scout sec-auditor tester ux-reviewer web-tester)
# The navigation line replaced the `lp` line of the agent; the fixer had no such line and is known by its description.
# shellcheck disable=SC2016 # the backticks are text
GENERATED_NAV_LINE='Code navigation: use Grep and Glob, then Read only the slice you need. (`lp` is a container tool and is not installed on this host.)'
GENERATED_FIXER_START='description: Clears a paused pipeline driver. Runs once when the driver exits blocked (exit 4) with open asks;'
# shellcheck disable=SC2034 # read by the scripts that source this file
GENERATED_NOTE='a generated copy of an older version; if you edited it, your edits move with it'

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
