"""Gate and test-run settings: the empty-test, gate-run, gate-slot, gate-artifact, dev-gate, PR-gate and test-run constants and keys,
with their PROJECT_DEFAULTS entries (GATE_RUNS_PROJECT_DEFAULTS; defaults.py merges them in)."""

import re

from .layout import PREFLIGHT_SOLO_DEFAULT

EMPTY_TEST_MARKER_DEFAULT = "# noassert:"  # a test with no assertion carries this marker and a reason on its def line or the line above
EMPTY_TEST_FILE_RE = r"(?:^|/)(?:test_[^/]*|[^/]*_test)\.py$"  # test files: test_*.py and *_test.py, matched on the repo path
TEST_EXT_CLASS = {
    "py": "python",
    "ts": "javascript",
    "tsx": "javascript",
    "js": "javascript",
    "jsx": "javascript",
    "mjs": "javascript",
    "cjs": "javascript",
}  # extension -> runner class of a test file (testrun._changed_tests): a test file goes to the Test line runner only when its class matches the class of the file that runner's Test line names; an extension not listed is its own class
TEST_CLASS_DEFAULT = "python"  # the class of a related-test command that holds none of the words below (pytest, ptest, a project script)
TEST_RUNNER_CLASS = dict.fromkeys(
    ("node", "npm", "npx", "pnpm", "yarn", "bun", "deno", "jest", "vitest", "mocha", "playwright", "tsx"), "javascript"
)  # word of a test command -> the class (TEST_EXT_CLASS) of the test files it can run
GATE_TIME_WARN_DEFAULT = {"unit": 120, "merge": 300, "full": 540}  # seconds per gate kind; the `gate_time_warn_s` default
GATE_TIME_GROWTH_DEFAULT = {
    "baseline_s": {},
    "max_pct": 25,
}  # the `gate_time_growth` default: baseline_s {gate name: seconds} (empty = no check); max_pct = most a gate may grow over its baseline, in percent
MERGE_ONLY_TESTS_DEFAULT: list[str] = []  # the `merge_only_tests` default: test files only the merge gate runs
DB_FIXTURE_NOTICE_DEFAULT = "ptest: {count} db-fixture test(s) not run by ptest, e.g. {names}; run them with: scripts/dev.sh pytest {files}"  # the `db_fixture_notice` default: ptest's notice line; {count}, {names} (first ones shown), {files} (their test files) are filled in
DEV_GATE_FULL_CMDS_DEFAULT = ["scripts/dev.sh cov", "scripts/dev.sh gate"]  # the `dev_gate_full_cmds` default: the dev gate's full commands
DEV_GATE_REPEAT_MAX_DEFAULT = 1  # the `dev_gate_repeat_max` default: a red dev gate run repeats no more than this many times
GATE_SLOTS_DEFAULT = 3  # the `gate_slots` default: gate commands running at once on this host; 0 = no cap
GATE_HEAVY_SLOTS_DEFAULT = 1  # the `gate_heavy_slots` default: heavy gate commands running at once on this host (gate_slots.held heavy_n)
GATE_TEST_WORKERS_MIN = 4  # fewest test workers of a Test line in a gate slot; with the step share of 1 a full suite overruns GATE_TIMEOUT_S
TEST_LINE_WARN_SHARE = 0.8  # testrun: a green Test line part that took this share of GATE_TIMEOUT_S or more gets TEST_LINE_SLOW_NOTE
TEST_LINE_SLOW_NOTE = "WARN slow Test line: `{c}` took {seconds:.0f} s of the {limit:.0f} s gate limit: split it, or it times out on the merged tree"
GATE_ARTIFACT_GLOBS_DEFAULT = [
    "test-results/**",
    "playwright-report/**",
    "screenshots/**",
    "page-dumps/**",
    "logs/**",
]  # the `gate_artifact_globs` default: worktree-relative globs of the screenshot, page-dump and log folders a red task gate keeps (gate_artifacts.py)
GATE_ARTIFACT_MAX_FILES = 200  # most files one red task gate run keeps as artifacts (gate_artifacts.py)
GATE_ARTIFACT_MAX_BYTES = 50 * 1024 * 1024  # most bytes one red task gate run keeps as artifacts (gate_artifacts.py)
GATE_ARTIFACT_MAX_VISITED = 10000  # most folder entries one artifact glob's walk lists in a worktree (gate_artifacts.py)
GATE_ARTIFACT_MTIME_SLACK_S = 0.05  # seconds a file mtime may lag the gate start (coarse kernel clock)
GATE_ARTIFACT_GLOBS_KEY = "gate_artifact_globs"  # the PROJECT_DEFAULTS key below
GATE_ARTIFACT_KEEP_DEFAULT = 5  # the `gate_artifact_keep` default: run folders kept per task, the newest ones (gate_artifacts.py)
GATE_ARTIFACT_KEEP_KEY = "gate_artifact_keep"  # the PROJECT_DEFAULTS key below
GATE_SLOT_WAIT_MAX_S = (
    600.0  # most seconds all gate runs of one step together wait for a slot before they run without one: a third of SCRIPT_TIMEOUT_S, the step's limit
)
MERGE_SLOT_WAIT_MAX_S = GATE_SLOT_WAIT_MAX_S / 2  # the same for each of the two parts of a merge step: its gate and the Test lines of the merged tasks
GATE_SLOT_POLL_S = 0.2  # seconds a gate waits between two tries for a free slot (gate_slots.py)
# the pool of test workers that all test runs of one user share (worker_pool.py)
WORKER_POOL_DIR = "cs-test-workers"  # its folder of worker files, with the user id behind it
TEST_WORKER_MB = 512  # free memory one test worker needs before it may start, in MB; tool setting test_worker_mb, 0 = no shared pool
WORKER_WAIT_MAX_S = 120.0  # most seconds a test run waits for enough workers before it starts with fewer; the time limit of a qrun covers this wait too
WORKER_POLL_S = 1.0  # seconds between two tries
WORKER_START_S = 20.0  # a run this young has not filled its memory yet: its workers count as memory in use
# how a test runner takes its worker count (worker_limits.py); a runner that is not here still gets the env names, and the run says that it may not keep to them
WORKER_BY_ENV = (  # env names that lower the parallel tests of a run; each is a plain count
    "GOMAXPROCS",
    "CARGO_BUILD_JOBS",
    "RUST_TEST_THREADS",
    "NEXTEST_TEST_THREADS",
    "VITEST_MAX_WORKERS",
    "VITEST_MAX_THREADS",
    "VITEST_MAX_FORKS",
)
_VITEST_PIN = (
    (":(glob)**/vitest.*", ":(glob)**/vite.config.*"),
    r"fileParallelism|maxWorkers|maxThreads|maxForks|singleThread|singleFork",
)
WORKER_ENV_PINS = {  # env name -> (git pathspecs, regex): a repo whose config file sets this count itself keeps it, because the env name would replace it
    "RUST_TEST_THREADS": ((":(glob)**/.cargo/config*",), r"RUST_TEST_THREADS"),
    "NEXTEST_TEST_THREADS": ((":(glob)**/.config/nextest.toml",), r"test-threads"),
    "VITEST_MAX_WORKERS": _VITEST_PIN,
    "VITEST_MAX_THREADS": _VITEST_PIN,
    "VITEST_MAX_FORKS": _VITEST_PIN,
}
_PM_WORDS = (  # what may stand between a package manager and its script or runner: `exec`, `run`, and options with an optional value
    r"(?:(?:exec|run|dlx|x)\s+|-\S+\s+(?:(?!(?:exec|run|dlx|x|test|jest|vitest|playwright)(?:[\s:]|$))[\w.@/]\S*\s+)?)*"
)
_JS_RUN = r"(?:\S*/)?(?:(?:npx|bunx|pnpm|yarn|npm|bun)\s+" + _PM_WORDS + r")?(?:\S*/)?"
_PY_RUN = r"(?:(?:uv|poetry|pdm|pipenv|hatch)\s+run\s+(?:-\S+\s+)*)?(?:\S*/)?"
WORKER_RUNNERS = (  # (regex of the command head, how it takes the count): an option to add behind the head, or the names it reads (env names, or `serial`)
    (_JS_RUN + r"jest(?=\s|$)", "--maxWorkers={count}"),
    (_JS_RUN + r"playwright\s+test(?=\s|$)", "--workers={count}"),
    (r"(?:\S*/)?node\s+--test(?=\s|$)", "--test-concurrency={count}"),
    (_JS_RUN + r"vitest(?=\s|$)", "VITEST_MAX_WORKERS"),
    (r"(?:\S*/)?cargo\s+(?:\+\S+\s+)?nextest(?=\s|$)", "NEXTEST_TEST_THREADS"),
    (r"(?:\S*/)?cargo\s+(?:\+\S+\s+)?test(?=\s|$)", "RUST_TEST_THREADS"),
    (r"(?:\S*/)?(?:go\s+(?:-C\s+\S+\s+)?test|gotestsum)(?=\s|$)", "GOMAXPROCS"),
    (_PY_RUN + r"(?:python3?\s+(?:-\w+\s+)*-m\s+)?(?:pytest|unittest)(?=\s|$)", "serial"),
    (_PY_RUN + r"python3?\s+(?:-\w+\s+)*\S*ptest\.py(?=\s|$)", "PIPELINE_TEST_WORKERS"),
    (r"(?:\S*/)?ctest(?=\s|$)", "serial"),
)
MORE_TEST_RUNNERS = (  # command heads that qrun takes for a test run besides the project's `test_runners`; the guard does not read them
    *(pattern for pattern, _ in WORKER_RUNNERS),
    r"(?:\S*/)?(?:npm|pnpm|yarn|bun|deno|dotnet|swift|mix)\s+" + _PM_WORDS + "test",
    r"(?:\S*/)?(?:mvnw?|gradlew?)\s+(?:\S+\s+)*?\S*test",
)
OWN_COUNT_RE = re.compile(  # an option by which a command sets its worker count itself
    r"(?:^|\s)(?:-j\s*\d+|--jobs[ =]\d|--parallel[ =]\d|-n\s*\d+|--numprocesses[ =]\d|-p[ =]\d|-parallel[ =]\d"
    r"|--max-?[wW]orkers[ =]|--workers[ =]|--test-(?:concurrency|threads)[ =])"
)
ENV_WORKERS_HELD = "PIPELINE_WORKERS_HELD"  # set for the command of a run that holds its workers (and its memory limit): a test run inside it takes none
GATE_SLOT_DIR = "cs-gate-slots"  # the folder under the system temp dir that holds the slot files of gate_slots.py
GATE_SLOT_HOLDER_UNKNOWN = "unknown"  # the holder text a waiter logs for a slot whose holder text is empty or unreadable (gate_slots.py)
GATE_SLOT_HOLDER_FORMAT = (
    "pid {pid} cwd {cwd} started {started}"  # the holder text a gate writes into its slot file once it holds the flock (gate_slots.py _write_holder)
)
GATE_SLOT_TIME_FORMAT = "%Y-%m-%dT%H:%M:%S"  # the time format of the start time in the holder text (gate_slots.py _write_holder)
PR_GATE_TAIL_LINES_DEFAULT = 20  # the `pr_gate_tail_lines` default: last lines of each red pr-ready gate run the Blocked text names
PR_FAILED_NAMES_DEFAULT = 10  # the `pr_failed_names` default: failed test names a red CI run names to the fixer (from its log); 0 = none
GATE_FLAKE_RERUN_KEY = "gate_flake_rerun"  # the PROJECT_DEFAULTS key above
GATE_BASE_CHECK_KEY = "gate_base_check"  # the PROJECT_DEFAULTS key above
GATE_COLLISION_RERUNS_KEY = "gate_collision_reruns"  # the PROJECT_DEFAULTS key above
GATE_TIME_WARN_KEY = "gate_time_warn_s"  # the PROJECT_DEFAULTS key above: seconds per gate kind before a gate run is noted as slow
GATE_TIME_GROWTH_KEY = "gate_time_growth"  # the PROJECT_DEFAULTS key above: per-gate baseline seconds and the most growth over it
MERGE_ONLY_TESTS_KEY = "merge_only_tests"  # the PROJECT_DEFAULTS key above: test files only the merge gate runs
DB_FIXTURE_NOTICE_KEY = "db_fixture_notice"  # the PROJECT_DEFAULTS key above: ptest's notice line for db-fixture tests
DEV_GATE_FULL_CMDS_KEY = "dev_gate_full_cmds"  # the PROJECT_DEFAULTS key above: the dev gate's full commands
DEV_GATE_REPEAT_MAX_KEY = "dev_gate_repeat_max"  # the PROJECT_DEFAULTS key above: most repeats of a red dev gate run
GATE_SLOTS_KEY = "gate_slots"  # the PROJECT_DEFAULTS key above: gate commands running at once on this host
GATE_HEAVY_SLOTS_KEY = "gate_heavy_slots"  # the PROJECT_DEFAULTS key above: heavy gate commands running at once on this host
GATE_HEAVY_KEY = "gate_heavy"  # the PROJECT_DEFAULTS key above: true = the stage declares every gate heavy
PR_GATE_TAIL_LINES_KEY = "pr_gate_tail_lines"  # the PROJECT_DEFAULTS key above: tail lines a red pr-ready gate names
PR_FAILED_NAMES_KEY = "pr_failed_names"  # the PROJECT_DEFAULTS key above: failed test names a red pr-ready CI run names
EMPTY_TEST_KEY = "empty_test_gate"  # the PROJECT_DEFAULTS key (empty_tests.py gate switch)
EMPTY_TEST_DEFAULT = True  # the key when pipeline.json does not set it
EMPTY_TEST_MARKER_KEY = "empty_test_marker"  # the PROJECT_DEFAULTS key
EMPTY_TEST_FILE_KEY = "empty_test_file_re"  # the PROJECT_DEFAULTS key


GATE_RUNS_PROJECT_DEFAULTS: dict = {  # the PROJECT_DEFAULTS entries of the gate and test-run settings; a project value replaces the entry
    "empty_test_gate": True,  # empty-test check (pipeline/empty_tests.py, after the docs impact check): a changed test function with no assert, raises check or mock assertion is FAIL; false = off
    "empty_test_marker": EMPTY_TEST_MARKER_DEFAULT,  # comment on the def line or the line above that skips a test with no assertion; it must give a reason after the colon
    "empty_test_file_re": EMPTY_TEST_FILE_RE,  # regex over the repo path: the changed files the empty-test check reads as test files
    "gate_reuse": True,  # a gate or job check already green on the identical tree is not rerun; false always reruns (database state)
    "gate_flake_rerun": True,  # a task gate run that is red reruns its red commands once, unchanged, in the job worktree; a command green on the rerun is a flake, not the task's failure (the report names it `base-flake: <test ids>`); False = every red counts
    "gate_collision_reruns": 0,  # a red task gate whose output names one test file reruns that file alone this many times; green on a rerun is a collision, not the task's failure
    "gate_base_check": False,  # a task gate run that is red also runs its red commands on the stage base (the main checkout); a command red there too is not counted against the task (the report names it); False = every red counts
    "gate_artifact_globs": GATE_ARTIFACT_GLOBS_DEFAULT,  # worktree-relative globs of files a red task gate run keeps (gate_artifacts.py): screenshots, page dumps, logs modified during the run; [] = keep none
    "gate_artifact_keep": GATE_ARTIFACT_KEEP_DEFAULT,  # run folders of one task a red task gate run keeps as artifacts, the newest ones (gate_artifacts.py); older ones are removed
    "gate_watch": [],  # folders below the main checkout (e.g. ["workspace/progress"]) a task gate must not change: the gate report warns, naming the changed paths and the tests that mention them; [] = off
    "gate_time_warn_s": GATE_TIME_WARN_DEFAULT,  # seconds per gate kind {"unit", "merge", "full"} above which a gate run is slow
    "gate_time_growth": GATE_TIME_GROWTH_DEFAULT,  # {"baseline_s": {gate name: seconds}, "max_pct": percent}: a gate over its baseline by more than max_pct is flagged; empty baseline_s = no check
    "merge_only_tests": MERGE_ONLY_TESTS_DEFAULT,  # test files run only by the merge gate (gates_merge), never by a task's Test line or the unit gates
    "db_fixture_notice": DB_FIXTURE_NOTICE_DEFAULT,  # ptest's notice line for test functions that take the db fixture and that ptest does not run
    "dev_gate_full_cmds": DEV_GATE_FULL_CMDS_DEFAULT,  # commands the dev gate runs in full (dev_gate_audit); [] = none
    "dev_gate_repeat_max": DEV_GATE_REPEAT_MAX_DEFAULT,  # most times the dev gate repeats a red run; 1 = no repeat
    "pr_gate_tail_lines": PR_GATE_TAIL_LINES_DEFAULT,  # last lines of each output (first run, retry) a red pr-ready gate names in its Blocked text; 0 = no tail
    "pr_failed_names": PR_FAILED_NAMES_DEFAULT,  # failed test names a red pr-ready CI run names from its failed log (`gh run view --log-failed`); 0 = none; needs pr_gate_tail_lines above 0
    "gate_slots": None,  # None: GATE_SLOTS_DEFAULT cut to the CPUs of the host (gate_slots.fit_cpus); a project count is kept as it is. Gate commands that may run at once across every driver on this host (gate_slots.py); 0 = no cap. Caps the load so a step's gate runs fit the 540 s budget
    "gate_heavy_slots": GATE_HEAVY_SLOTS_DEFAULT,  # heavy gate commands that may run at once on this host (gate_slots.py heavy_n); 0 = no heavy cap
    "gate_heavy": False,  # true = the stage declares every gate heavy, so each gate takes a heavy slot first
}

# test-run, preflight and secret-scan settings
TEST_ENV_KEY = "test_env"  # the PROJECT_DEFAULTS key: env vars the test commands need; the gate-run record keys on them
PREFLIGHT_KEY = "preflight_gates"  # the PROJECT_DEFAULTS key
PREFLIGHT_SOLO_KEY = "preflight_solo_rerun"  # the PROJECT_DEFAULTS key
SECRET_SCAN_CONFIG_KEY = "secret_scan_config"  # noqa: S105  # a JSON key name, not a secret  # nosec B105  # KEEP: a JSON key name, not a secret; pipeline.json key, not a PROJECT_DEFAULTS key: a gitleaks config path (relative to the repo); unset = gitleaks' own rules
GITLEAKS_TOOL = "gitleaks"  # the secret scanner binary (gate_secrets.scan_diff)
GITLEAKS_CLEAN_RC = 0  # gitleaks exit code: no leak found
GITLEAKS_LEAKS_RC = 1  # gitleaks exit code: at least one leak found
SECRET_SCAN_TIMEOUT_S = 120  # seconds for one gitleaks run over the task diff

GATE_REUSE_KEY = "gate_reuse"  # the PROJECT_DEFAULTS key above
EMPTY_TEST_MARKER_MIN_LINE = 2  # first 1-based def line that has a line above it for the marker

# the test-run and preflight entries of PROJECT_DEFAULTS; defaults.py merges this dict in
__project_defaults__: dict = {
    "test_env": {},  # env vars the test commands need, e.g. {"SOME_ROOT": "."}
    "preflight_gates": True,  # plan.py run / wave.py run / wave.py feature run the gates on the base first and refuse a red base; false = no check
    "preflight_solo_rerun": PREFLIGHT_SOLO_DEFAULT,  # command the red-base preflight runs once with only its failed test ids ({ids} = shell-quoted ids): a id green there is a load flake, red there a real red; "" = no rerun
}
