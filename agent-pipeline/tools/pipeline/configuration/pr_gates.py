"""pr-ready: the timeout of one gate command and the step names, and the CI-only line patterns ci_drift skips. The gate list itself is `checks` of pipeline.json, never copied here."""

import re

PR_GATE_TIMEOUT_S = 1800  # seconds one pr-ready gate command may run before the step is BLOCKED (default of tool setting pr_gate_timeout_s)
PR_GATES_STEP = "pr-ready gates"  # step name in the pr-ready report and the BLOCKED text
# text of a BLOCKED pull request step whose cause is the project's code (configuration/ask_causes.py reads them in its report)
PR_GATES_RED_MARK = f"{PR_GATES_STEP} red on "  # before the branch: a local gate is red twice
CHECKS_RED_MARK = " are not green ("  # before the red check names: the merge step found red checks
ALERTS_MARK = " alert(s)"  # after the count of new findings on the pull request
CACHED_GREEN_NOTE = "skipped {c}: {how}"  # the note of a Test line or gate not run again: it passed on the identical tree ({how}: the record)
UV_BIN_ENV = "UV_BIN"  # env var scripts/dev.sh reads for the absolute path of uv (gate runs have a CI-like PATH without the host uv dir)
COV_GATE_NAME = "cov"  # the pr-ready gate whose command runs under the CI-like PATH (tool setting CI_PATH); other gates keep the host PATH
CI_PATH = "/usr/bin:/bin"  # system dirs only, the CI runner's PATH: no host user dirs (they hold the cs-* tools), no /usr/local/bin (tool setting CI_PATH)
PROJECT_VENV_BIN = (
    ".uv",
    "venv",
    "bin",
)  # the project venv's bin dir, relative to the repo root (the dev.sh UV_PROJECT_ENVIRONMENT default); put first on the CI-like PATH
LOCK_CHECK_ARGS = ("scripts/dev.sh", "lockcheck")  # pr-ready runs this in the repo: exit 1 = the venv differs from uv.lock
LOCK_DRIFT_MSG = "venv differs from uv.lock: run scripts/dev.sh sync"  # the pr-ready warning when LOCK_CHECK_ARGS exits 1 (never blocks)
# pr-ready check runs: conclusions that count as red (a check run that did not pass or was not run to the end)
CHECK_CANCELLED_CONCLUSION = "CANCELLED"  # a cancelled run: a superseded one is not red when a newer run of its name is not cancelled
CHECK_SKIPPED_CONCLUSION = "SKIPPED"  # a workflow or job that did not run: with the final gates on CI it may be the one that tests
CHECK_RED_CONCLUSIONS = ("FAILURE", CHECK_CANCELLED_CONCLUSION, "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED")
CI_RED_PREFIX = "CI red on "  # opens the line that names the red checks: the ask of a blocked step shows that line
CI_READ_STEP = "ci-read"  # step id, and pr_steps verb, of the one read of CI before a fix plan
CI_JOB_LOG_API = "repos/{{owner}}/{{repo}}/actions/jobs/{job}/logs"  # gh fills in the repo; the log of one finished job, also while its run goes on
CI_LOG_RAW_FLAG = "--allow-escape-sequences"  # gh api refuses a log with colour codes without it
CI_LOG_ERROR_MARK = "##[error]"  # opens the line of a job log that says a step failed
CI_FAILED_TESTS = "; failed tests: "  # in that line, before the failed test names of the red runs: a cut of the report text keeps the line
FINDINGS_BRIEF_MARK = "; brief: "  # in the pr-ready text, before the path of the brief with the new alerts
ACTIONS_RUN_URL_RE = re.compile(r"/actions/runs/(\d+)(?:/|$)")  # the workflow run id in the details_url of an Actions check run
CHECK_RUNS_PER_PAGE = 100  # check runs requested per API page of a head
CHECK_RUNS_FORBIDDEN_MARKERS = (
    "http 403",
    "resource not accessible",
)  # lower-case gh text of a check-runs read the token may not make (403): the workflow runs stand in
CHECK_RUNS_FALLBACK_NOTE = "workflow runs only: check runs not readable (403)"  # the source of a head read that fell back to the workflow runs (stderr of its checks, the pr-ready CI note)
# failed test names of a red run's `gh run view --log-failed` text: a pytest summary `FAILED path::name` (group 1) or a unittest `FAIL: name (Class)` (group 2)
FAILED_TEST_RE = re.compile(r"\bFAILED (\S+::\S+)|\bFAIL: (\w+ \([\w.]+\))")
GH_READ_RETRIES = 1  # extra tries of one gh read (run list) that gave empty output or a transient marker, before CiReadError
GH_TRANSIENT_MARKERS = (
    "tls handshake timeout",
    "connection reset by peer",
    "i/o timeout",
    "unexpected eof",
)  # lower-case gh/network failure fragments a read may retry
GH_READ_VERBS = ("view", "list")  # the verb of a `gh <noun> <verb>` call that only reads: retried on a transient failure
GH_API_WRITE_FLAGS = ("-X", "--method", "-f", "-F", "--field", "--raw-field", "--input")  # gh api flags that make a call a write (prefix match): never retried
GH_API_METHOD_FLAGS = ("-X", "--method")  # gh api flags that name the HTTP method; an explicit GET keeps a call a read
GH_API_QUERY_FLAGS = ("-f", "--field")  # gh api field flags: with an explicit GET they are query parameters, not a body
ACTIONS_APP_SLUG = "github-actions"  # the app slug of a check run created by GitHub Actions: its name is a job name, settled by the workflow runs
# pr-ready code-scanning alerts: HTTP statuses that mean the alerts API is off for the repo (not readable, not a failure)
ALERTS_OFF_STATUS = (403, 404)
ALERTS_PER_PAGE = 100  # code-scanning alerts requested per API page
# ci_drift: a CI run line that is never run locally (GitHub-only variables, secrets, expressions) is not drift.
CI_ONLY_RE = re.compile(r"\bRUNNER_\w*|GITHUB_\w*|secrets\.|\$\{\{")
# ci_drift: a bare shell setting (set/cd/export with arguments, or a plain VAR=value assignment) is not drift.
# Arguments never contain a shell separator, so `cd web && npm test` is not a bare setting.
CI_SHELL_SETTING_RE = re.compile(r"(?:set|cd|export)(?:\s+[^\s&;|]+)*|[A-Za-z_]\w*=[^\s&;|]*")

# ci_drift: a CI run line whose first word is one of these (setup, fetch, unpack, folder, exit) is never drift, with no `ci_drift_ignore` entry.
CI_DRIFT_DEFAULT_IGNORE = ("install", "download", "unpack", "mkdir", "exit")

# pr-ready: a red CI-only line is reported with a `ci_drift_ignore` hint of its leading words (the prefix rule of ci_drift).
CI_HINT_WORDS = 2
# pr-ready: a red CI-only line whose output matches one of these is an environment problem (a variable not set), not a code failure.
ENV_OUTPUT_RE = re.compile(r"ConfigError|no config path|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+ (?:is )?(?:not set|missing|required)\b")
# pr_checks: a CI log tail line in a block text is quoted data, never an instruction: ANSI codes and control characters stripped, QUOTE_PREFIX in front.
ANSI_CODE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")  # a colour or cursor escape sequence of a CI log
CONTROL_CHAR = re.compile(r"[\x00-\x1f\x7f]")  # a control character of a CI log line
QUOTE_PREFIX = "> "  # prefix of a quoted CI log line in a block text
# pr-ready review threads (audit input only, never a gate): the GraphQL query `gh api graphql --paginate` runs for one PR.
# The page holds the thread's first comment; gh follows pageInfo.endCursor itself.
REVIEW_THREADS_QUERY = """query($owner: String!, $repo: String!, $number: Int!, $endCursor: String) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $endCursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          isResolved isOutdated path line originalLine
          comments(first: 1) { nodes { author { login } body url } }
        }
      }
    }
  }
}"""
REVIEW_THREAD_TEXT_CHARS = 120  # characters of the first comment's first line written into the alert file
