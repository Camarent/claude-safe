"""Settings of pipeline/overload_wait.py: when a timeout is the host's fault and how long to wait."""

# overload_wait: a gate timeout is the host's fault above this 5-minute load per CPU (a hung test adds about one process, so it stays below)
OVERLOAD_LOAD_PER_CPU = 1.5
OVERLOAD_WAITS_S = (1800, 3600)  # overload_wait: the waits before each rerun of an overload timeout; after the last one the run stops
OVERLOAD_GAVE_UP = "wave: host overloaded: still timed out after every wait; free the host, then retry"  # the line after the BLOCKED verdict
OVERLOAD_POLL_S = 5.0  # overload_wait: a wait sleeps in slices of this many seconds, so a driver stop ends it
# overload_wait: the exact lines a producer prints for a run stopped at its time limit, never a quote of them in test output
# whole outputs: the driver's limit (step, acceptance step), review_checks related tests, acceptance_step (BLOCKED only with no real red)
OVERLOAD_OUTPUT_RES = (
    r"\AVERDICT: FAIL\nwave: script timed out after \d+s: ",
    r"\AVERDICT: BLOCKED\nwave: timed out, not verified: \d+s limit: ",
    r"\AVERDICT: FAIL\nrelated tests [^\n]* did not finish in `[^\n]*`: `[^\n]*` ran past \d+ s and was stopped(?:\n|\Z)",
    r"\AVERDICT: BLOCKED\n(?:[^\n]*\n)*?- timed out, not verified exit -?\d+: `",
)
OVERLOAD_REPORT_COUNT_RE = r"(?m)^(\d+) of (\d+) commands passed$"  # final_check.report: its count line
OVERLOAD_REPORT_RED_RE = r"(?m)^(?:gate [^\n]+: FAILED|FAIL) \(\d+s\) [^\n]*$"  # final_check.report: the header of one red command
# the line right under a red header of a timed-out command (qrun's summary, or the backstop of final_check)
OVERLOAD_REPORT_TIMEOUT_RE = r"(?m)\n  (?:FAIL exit 124 \(log: [^\n]*\)|timed out after [\d.]+s \(ORCH_SCRIPT_TIMEOUT\))$"
OVERLOAD_LINE_RED_RE = r"(?m)^`[^\n]*` (?:exited \d+|could not run|cannot run)[^\n]*$"  # testrun: the header of a red Test line
OVERLOAD_LINE_TIMEOUT_RE = r"` (?:exited 124:|could not run: Command [^\n]* timed out after [\d.]+ seconds)$"  # that header for a timeout
