"""Settings of the bubblewrap sandbox around a Mistral Vibe session (pipeline/vibe_sandbox.py): the program, and the folders it mounts.
Every list names what the session may see. What no list names does not exist inside."""

SANDBOX_CMD = "bwrap"  # the bubblewrap program, looked up on PATH
SANDBOX_ARG = "sandbox=1"  # the pre-tool hook's named argument of a session that runs inside the sandbox
SANDBOX_PROBE_TIMEOUT_S = 10  # seconds the one try of the sandbox may take before it counts as not usable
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
SANDBOX_RESOLV_CONF = "/etc/resolv.conf"  # often a link out of /etc: the file it names is mounted too, or no host name resolves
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
SANDBOX_TEST_WORKERS = 2  # test workers of a test run in a session; they come on top of the shared pool
SANDBOX_END_WAIT_S = 30  # most seconds the end of a session waits for the last process inside it
SESSION_MARK = "sandboxed-session"  # file in the git folder of a job worktree a Vibe session worked in
SESSION_GIT_ARGS = (
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "safe.bareRepository=explicit",
)  # git options for such a worktree: no program or git folder of the session's files runs or counts
SANDBOX_FIND_RUNS = ("-exec", "-execdir", "-ok", "-okdir")  # find actions that run the words behind them as a command
SANDBOX_OUTSIDE_POLICY = "ask"  # vibe's own rule for a path outside its workdir: "ask" runs the call under auto-approve, the mounts bound it
CONFINED_OUTSIDE_POLICY = "deny"  # the same without a sandbox: vibe refuses the call
