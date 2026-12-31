"""Home-guard settings: the user paths a test run must not change, the files it ignores and the launcher relink map,
with their PROJECT_DEFAULTS entries (HOME_GUARD_PROJECT_DEFAULTS; defaults.py merges them in)."""

from .public import PUBLIC_ROOT_CLAUDE_DIR

HOME_GUARD_PATHS_DEFAULT: list[str] = [
    ".claude",
    ".local/bin",
    ".profile",
]  # the `home_guard_paths` default: the user's config paths a test run must not change
HOME_GUARD_IGNORE_DEFAULT = [
    ".claude/projects/*",
    ".claude/backups/*",
    ".claude/plugins/*",
    ".claude/shell-snapshots/*",
    ".claude/todos/*",
    ".claude/statsig/*",
    ".claude/sessions/*",
    ".claude/cache/*",
    ".claude/file-history/*",
    ".claude/logs/*",
    ".claude/paste-cache/*",
    ".claude/rm-guard/*",  # per-session `rm` stand-ins Claude Code writes for its own shell commands
    ".claude/session-env/*",
    ".claude/telemetry/*",
    ".claude/history.jsonl",
    ".claude/lp-usage.jsonl",
    ".claude/.last-cleanup",
    ".claude/.last-update-result.json",
    ".claude/.credentials.json",
    f"{PUBLIC_ROOT_CLAUDE_DIR}/settings.json.bak",
    f"{PUBLIC_ROOT_CLAUDE_DIR}/paths.json",
    ".claude/.provision-backup",
    ".claude/.provision-manifest",
    ".claude/.install-*.lock",  # the lock files of install_gate.py: the first driver or sync creates them
    ".claude/*/__pycache__/*.pyc",  # bytecode caches: any process running the installed tools rebuilds them (a sync prunes them first)
    f"{PUBLIC_ROOT_CLAUDE_DIR}/skills/synced/*/.last-complete-round",  # the running session's sync marker, rewritten per synced skill
]  # the `home_guard_ignore` default: fnmatch globs (relative to $HOME) of files the running Claude session itself writes (fnmatch `*` crosses `/`, so a folder glob covers its whole tree)
HOME_GUARD_IGNORE_KEY = "home_guard_ignore"  # the PROJECT_DEFAULTS key below
HOME_GUARD_RELINK_DEFAULT = {
    ".local/bin/claude": ".local/share/claude/versions/*",
}  # the `home_guard_relink` default: a launcher path below $HOME -> fnmatch glob (relative to $HOME) of the link targets an updater may relink it to; any other change to it still fails the run
HOME_GUARD_RELINK_KEY = "home_guard_relink"  # the PROJECT_DEFAULTS key below
HOME_GUARD_PATHS_KEY = "home_guard_paths"  # the PROJECT_DEFAULTS key above: paths below $HOME that ptest proves unchanged


HOME_GUARD_PROJECT_DEFAULTS: dict = {  # the PROJECT_DEFAULTS entries of the home-guard settings; a project value replaces the entry
    "home_guard_paths": HOME_GUARD_PATHS_DEFAULT,  # paths below $HOME that ptest hashes before and after a run (a changed one fails the run); a missing path hashes as absent
    "home_guard_ignore": HOME_GUARD_IGNORE_DEFAULT,  # globs of home files ptest leaves out of the home hash (session-written state)
    "home_guard_relink": HOME_GUARD_RELINK_DEFAULT,  # launcher path below $HOME -> glob of link targets an updater may relink it to; a project setting replaces it
}
