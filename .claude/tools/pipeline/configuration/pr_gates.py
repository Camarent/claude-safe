"""pr-ready: the timeout of one gate command and the step names, and the CI-only line patterns ci_drift skips. The gate list itself is pipeline.json `gates` (+ `gates_merge`, `gates_final`), never copied here."""

import re

PR_GATE_TIMEOUT_S = 1800  # seconds one pr-ready gate command may run before the step is BLOCKED
PR_GATES_STEP = "pr-ready gates"  # step name in the pr-ready report and the BLOCKED text
COV_GATE_NAME = "cov"  # the pr-ready gate whose command runs under the CI-like PATH (tool setting CI_LIKE_PATH); other gates keep the host PATH
CI_LIKE_PATH = "/usr/local/bin:/usr/bin:/bin"  # default PATH of that gate: the CI runner's (system dirs, where uv and coverage live), not the host's user dirs that hold the cs-* tools (tool setting CI_LIKE_PATH)
# pr-ready check runs: conclusions that count as red (a check run that did not pass or was not run to the end)
CHECK_RED_CONCLUSIONS = ("FAILURE", "CANCELLED", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED")
CHECK_RUNS_PER_PAGE = 100  # check runs requested per API page of a head
# pr-ready code-scanning alerts: HTTP statuses that mean the alerts API is off for the repo (not readable, not a failure)
ALERTS_OFF_STATUS = (403, 404)
ALERTS_PER_PAGE = 100  # code-scanning alerts requested per API page
REVIEW_BOT_LOGIN = "github-advanced-security"  # the user whose PR review comments are code-scanning findings
REVIEW_BOT_SUFFIX = "[bot]"  # the REST API may show a GitHub App login with this suffix; it is the same user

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
