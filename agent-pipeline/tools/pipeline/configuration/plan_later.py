"""Plan-size settings: how many files a task may list (plan_rules_gates.predicted_weight)."""

import re

from .languages import CODE_EXTS

PIN_TESTS_NOT_SIZED = True  # a test file that plan_pins requires for a data or setting file a task edits is not counted toward TASK_FILES_FAIL

# fnmatch globs of generated-list paths (API exports, knip baseline, pinned lists): a gate rewrites them, so a Done that names one needs it in Predicted paths (plan_done_generated.check)
GENERATED_LIST_GLOBS = ("*api-exports*", "*knip*baseline*.json", "*pinned*.txt")

# lowercase phrases that mark a Goal or Done line as a container registry digest pin (plan_entry_paths.digest_pin_problems): a pin is an ops step
DIGEST_PIN_WORDS = ("@sha256:", "image digest", "digest pin", "pin the digest", "digest-pinned")

# Done and Test targets (plan_done_exist.check): a token ending in one of these file extensions is a path when it has a `/` or a lowercase bare name; a Done that names a missing one errors `done-missing:`
DONE_PATH_EXTS = (*CODE_EXTS, "md", "sh", "json", "toml", "txt", "yml", "yaml", "cfg", "ini", "sql", "html", "css")
DONE_MISSING_PREFIX = "done-missing:"  # error prefix: a Done or Test path is neither in the repo nor a Predicted path visible to the task

# a Test: line that matches DB_TEST_RE is a DB test; its task then needs a `DB env:` line (plan_done_exist.check), or the warning `db-env:` follows
DB_TEST_RE = r"pg\.sh|postgres|\bdb[-_ ]?tests?\b"
DB_ENV_FIELD = "DB env"  # the task-file field that names the DB env command (for example `DB env: pg.sh env`)
# output of a test that lacks the project's test_env: group 1 is what is missing (plan_testrun.missing_env_problem). An unset variable, named by the
# lookup that failed or by the test's own message, or a database server that the default address does not reach
MISSING_ENV_RES = (
    re.compile(r"environ\b[^\n]*(?:\n[^\n]*){0,12}?\nKeyError: '([A-Z][A-Z0-9_]*)'"),
    re.compile(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\b[`'\"]? (?:(?:environment|env) variable )?(?:is )?(?:not set|unset)\b"),
    re.compile(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\b[`'\"]? (?:must be set|(?:is )?not defined|is required|is missing)\b"),
    re.compile(r"(?i:environment|env) variable [`'\"]?([A-Z][A-Z0-9_]+)[`'\"]? (?:is )?(?:not set|unset|missing|required)\b"),
    re.compile(r"\b([A-Z][A-Z0-9_]+)\b[`'\"]? (?i:environment|env) variable (?:is )?(?:missing|required)\b"),
    re.compile(r"(could not connect to (?:the )?(?:database )?server)\b"),
    re.compile(r"(connection to server (?:at|on socket) [^\n]{1,160}? failed)"),
)
# a line that compares two texts (an assertion call or its report) quotes what a test looks for, so MISSING_ENV_RES does not read it
ASSERTION_LINE_RE = re.compile(
    r"\b(?:assert\w*!?|expect)\s*\(|\bassert ['\"]|\b(?:not|unexpectedly) found in\b|!=|\bto (?:equal|contain|match|be)\b"
    r"|^\s*which is:|\b(?:lists|tuples|sets|dicts|sequences) differ\b|^FAILED\b.*\.\.\.$"
    r"|^\W*(?:expected|received|actual|left|right)\b.*:|\bgot\b.*\bwant\b|\bwant\b.*\bgot\b",
    re.IGNORECASE,
)
# the values such a report prints below its first line: the diff lines, and the lines up to the next blank one
COMPARE_HEAD_RE = re.compile(
    r"\bassert\w*\b.*(?:!=|==|\bdiffer\b)|\bassertion\b.*\bfailed\b|\bexpected (?:values|equality|inputs?)\b|^\s*first differing element\b|\bto (?:equal|be)\b",
    re.IGNORECASE,
)
DIFF_LINE_RE = re.compile(r"^\s*(?:E\s+)?[-+]\s*\S")
REPORT_SPLIT_RE = re.compile(r"^\s*(?:[-=_*]{3,}|Traceback\b|FAIL|ERROR|---)")  # a line where another report starts
COMPARE_LOOKBACK = 40  # lines above a diff line in which the first line of its report is looked for
DONE_SYMBOL_PREFIX = "done-symbol:"  # warning prefix: a Done line removes, renames or keeps a quoted text that no listed file holds
DB_ENV_WARN_PREFIX = "db-env:"  # warning prefix of a DB test with no DB env field

# hook-site check (plan_hook_site.check_hook_site): the task fields whose lines may claim a hook, the claim regex (group sym: the check symbol, group file: the pipeline file that should call it), the warning prefix, and the pipeline subfolder the call sites are searched in
HOOK_SITE_FIELDS = ("Goal", "Done", "Scope")
HOOK_SITE_CLAIM_RE = r"`(?P<sym>[A-Za-z_]\w*)\(?\)?`[^`]*?\b(?:hooked|called|wired|invoked)\b[^`]*?\b(?:in|into)\s+`?(?P<file>[\w./-]+\.py)`?"
HOOK_SITE_PREFIX = "hook-site:"  # warning prefix: a claimed hook site that never calls the symbol
HOOK_SITE_SUBDIR = "pipeline"  # the tools subfolder the claimed files and their call sites are read from
