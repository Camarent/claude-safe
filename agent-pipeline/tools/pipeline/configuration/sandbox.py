"""Settings of the bubblewrap sandbox around an agent session, whatever agent program runs in it (pipeline/agent_sandbox.py):
the program, and the folders it mounts.
Every list names what the session may see. What no list names does not exist inside."""

import os

from .layout import FEATURE_HANDOFF_FILE, PLAN_FILE, TASK_FILE_RE, TASKS_FILE, WORK_DIR, WT_DIR
from .limits import PLAN_NOTES_FILE
from .verdicts import DEV, DOCS_WRITER

SANDBOX_CMD = "bwrap"  # the bubblewrap program, looked up on PATH
SANDBOX_PROBE_TIMEOUT_S = 10  # seconds one try of the sandbox may take before it counts as not usable
SANDBOX_WHY_MAX = 200  # most characters of the sandbox program's error text kept in a note
SANDBOX_NOTE_KEY = "sandbox_note"  # key of a session result and of its metrics.jsonl row: why the session ran with no sandbox, or on claude for want of one
UNBOXED_NOTE = "{provider} sessions run without a sandbox on this host ({why}): files and network are open to them, only the text guard bounds them"
OPEN_NETWORK_NOTE = "no {provider} session runs on this host, its steps run on claude: the sandbox cannot close the network ({why})"
SANDBOX_SYSTEM_DIRS = (
    "/usr",
    "/bin",
    "/sbin",
    "/lib",
    "/lib32",
    "/lib64",
    "/etc",
    "/opt",
    "/sys",
)  # read-only: the programs, libraries and settings of the host
SANDBOX_TMP_DIR = "/tmp"  # noqa: S108  # nosec B108  # KEEP: an empty folder of the session's own is mounted there
SANDBOX_TOOL_DIRS = (
    ".local/bin",
    ".local/lib",
    ".local/go*",
    ".local/share/uv",
    ".cargo/bin",
    ".rustup",
    ".nvm",
    ".pyenv",
    ".sdkman",
    ".bun",
    ".deno",
)  # home-relative patterns, read-only: where language toolchains live
SANDBOX_CACHE_DIRS = (
    "go",
    ".cargo/registry",
    ".cargo/git",
    ".cache/go-build",
    ".cache/golangci-lint",
    ".cache/uv",
    ".cache/pip",
    ".cache/ms-playwright",
    ".cache/{project}*",
)  # home-relative patterns of the build caches ({project}: the name of the project folder): readable, and what the session writes there is dropped when it ends
SANDBOX_EMPTY_DIRS = (
    ".cache",
    ".config",
    ".local/share",
    ".local/state",
    ".npm",
)  # home-relative: empty folders of the session's own, where tools keep state; the rest of home is read-only
SANDBOX_PIPELINE_PARTS = ("bin", "tools", "practices", "paths.json")  # what the cs-* commands need of the pipeline home they run from
SANDBOX_GIT_KEYS = ("user.name", "user.email", "core.hooksPath")  # the user's git settings a commit needs; the rest of the file (credential helpers) stays out
SANDBOX_GIT_COPIED = ("HEAD", "config", "config.worktree", "shallow", "info/exclude", "info/attributes")  # files the private git folder starts with
SANDBOX_GITDIR_COPIED = ("HEAD", "index", "config.worktree", "MERGE_HEAD", "MERGE_MODE", "MERGE_MSG")  # the same for the git folder of one worktree
SANDBOX_GIT_REF_MAX_BYTES = 64 * 1024 * 1024  # most bytes of a ref file the session left that are read
SANDBOX_OBJECTS_DIR = "/run/job-objects"  # inside: the real object folders, read-only
SANDBOX_MAIN_READ_ONLY = (WORK_DIR, WT_DIR)  # folders of the main checkout that also a session that commits there only reads
SANDBOX_IGNORED_MAX = 40  # most git-ignored folders of a read-only worktree whose writes are dropped and do not fail: each is a mount
SANDBOX_HOOK_WRAPPERS = ("_",)  # names of a hooks folder whose files only start the real hooks in the folder above it (husky)
SANDBOX_LINKS_MAX = 40  # most links followed on the way to one hook file, as the kernel does
SANDBOX_COMMIT_AGENTS = (DOCS_WRITER,)  # agents whose brief has them commit in the main checkout; a dev does so only without `worktrees`
SANDBOX_IN_PLACE_AGENTS = (DEV,)  # agents that commit in the main checkout when the project has no job worktrees
SANDBOX_PLAN_FILES = (TASKS_FILE, PLAN_FILE, PLAN_NOTES_FILE, FEATURE_HANDOFF_FILE)  # what an architect session may leave in its plan folder
SANDBOX_PLAN_FILE_RE = TASK_FILE_RE  # the same, by name pattern
SANDBOX_TEST_WORKERS = 2  # test workers of a test run in a session; they come on top of the shared pool
SANDBOX_END_WAIT_S = 30  # most seconds the end of a session waits for the last process inside it
SESSION_MARK = "sandboxed-session"  # file in the git folder of a job worktree a sandboxed session worked in: the folders it could write, one a line
RUNNING_MARK = (
    "running-session"  # file `running-session-<name>` in the git folder of each checkout while a session runs: JSON list of [`.git` path it keeps, identity]
)
SESSION_GIT_ARGS = (
    "-c",
    "core.fsmonitor=false",
    "-c",
    "safe.bareRepository=explicit",
    "-c",
    "submodule.recurse=false",
    "-c",
    "fetch.recurseSubmodules=false",
    "-c",
    "status.submoduleSummary=false",
    "-c",
    "diff.submodule=short",
)  # git options for such a worktree: no monitor program runs, no bare repo in the tree counts, and no command changes or fetches a submodule
REFUSE_SUBMODULES_ARGS = (
    "-c",
    "status.showUntrackedFiles=refused: a sandboxed session planted a git folder in a submodule folder",
)  # git options that make a command that looks into submodules fail: git starts `git status` there, which stops at this value before it reads a file. No
# setting turns that look off for every command (`git add` ignores `submodule.<name>.ignore` and `diff.ignoreSubmodules`)
PLAIN_REPO_KEYS_RE = (
    r"core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|symlinks)|user\.(name|email)"
    r"|remote\..*\.(url|fetch)|branch\..*\.(remote|merge)"
)  # the settings of a git folder that `git init`, `git clone` and an identity leave; none can name a program
GITLINK_MODE = b"160000 "  # `git ls-files -s` mode prefix of a submodule entry in the index
UNTRUSTED_TREE_GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_COUNT": "2",
    "GIT_CONFIG_KEY_0": "core.fsmonitor",
    "GIT_CONFIG_VALUE_0": "false",
    "GIT_CONFIG_KEY_1": "safe.bareRepository",
    "GIT_CONFIG_VALUE_1": "explicit",
}  # environment of a shell whose home is a job worktree: git reads no settings file of that tree
