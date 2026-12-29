"""plan_check rule: a `Test:` line that runs bare pytest where the project names its own test command."""

import functools
import os
import re
import subprocess

from . import task_text
from .configuration import (
    BARE_OP_SCAN_RE,
    BARE_RUNNER_RE,
    CHAIN_AND,
    CHAIN_MIN_PARTS,
    CHAIN_PREFIX,
    COV_TEST_PREFIX,
    COV_TEST_RE,
    COV_TEST_RUNNER_RE,
    GATE_USAGE_PREFIX,
    GREP_CASE_OPTS,
    GREP_CASE_PREFIX,
    GREP_QUIET_OPTS,
    ISOLATED_PYTEST_PREFIX,
    ISOLATED_PYTEST_RE,
    ISOLATED_PYTEST_USE,
    QRUN_CHAIN_READ_ONLY,
    QRUN_GLOB_ARGS_RE,
    QRUN_GLOB_CHARS_RE,
    QRUN_GLOB_DEV_SCRIPT,
    QRUN_GLOB_PATH_RE,
    QRUN_GLOB_PREFIX,
    QRUN_GLOB_SHELLS,
    QRUN_GLOB_TEST_SUFFIX,
    QRUN_GLOB_USE,
    QRUN_OP_PREFIX,
    QRUN_OP_RE,
    QRUN_OPS,
    TEST_BAN_KEY,
    TEST_BAN_PREFIX,
    TEST_COMMENT_PREFIX,
    TEST_COMMENT_RE,
    TESTCMD_HINT_KEY,
    TESTCMD_WARN_PREFIX,
    TESTRUNNER_PREFIX,
    TESTRUNNER_PROBE,
    TESTRUNNER_PROBE_TIMEOUT_S,
    TESTRUNNER_WORKING_FORM,
    TIMING_GUARD_PREFIX,
    TIMING_GUARD_RE,
    UNITTEST_PATH_PREFIX,
    UNITTEST_PATH_RE,
    UNITTEST_PATH_USE,
    gate_usage_of,
    gates_of,
    project,
)
from .plan_commands import strip_wrappers
from .plan_files import task_outputs
from .plan_rules_done import glob_matches
from .qrun_chain import SUBSTITUTION, command_head, is_qrun, read_only_tail
from .shellwords import split_commands
from .util import read_text

TEST_LINE_RE = re.compile(r"(?m)^Test:\s*(.*)$")
PYTEST_RE = re.compile(r"\bpytest\b")


def test_values(text) -> list[str]:
    """-> the value of every `Test:` line of TEXT, in file order (a task may carry several Test lines); [] when there is none. Fenced code blocks are skipped, the same as every other Test field reader."""
    return task_text.field(text, "Test")


def _is_bare(cmd):
    return bool(re.match(BARE_RUNNER_RE, cmd.strip()))


def test_command_hint(cfg) -> str | None:
    """-> the project's named test command: setting `test_command_hint`, else the first gate command that runs pytest behind a wrapper; None when there is none."""
    hint = cfg.get(TESTCMD_HINT_KEY)
    if isinstance(hint, str) and hint.strip():
        return hint.strip()
    try:
        gates = gates_of(cfg)
    except ValueError:
        return None
    for g in gates:
        for part in split_commands(g["cmd"], amp=False, newline=False):
            if PYTEST_RE.search(part) and not _is_bare(part):
                return part.strip()
    return None


@functools.cache
def pytest_importable() -> bool:
    """-> True when the TESTRUNNER_PROBE exits 0 (pytest imports here). Cached: one check run spawns it once."""
    try:
        done = subprocess.run(TESTRUNNER_PROBE, capture_output=True, check=False, timeout=TESTRUNNER_PROBE_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def check_bare_test_runner(d, tid, workspace, probe=pytest_importable) -> list[str]:
    """`testcmd:` error for one task: its `Test:` line runs bare `pytest` / `python -m pytest` while the project names another test command (it needs an environment the job worktree lacks).
    With no test command named, a bare runner is still a `testrunner:` error: it needs the `uv run` wrapper in the job worktree, even when PROBE (a callable -> bool) says pytest imports with python3 (the probe only picks the reason)."""
    values = test_values(read_text(os.path.join(d, tid + ".md")))
    bare = next((part for value in values for part in split_commands(value.replace("`", " "), amp=False, newline=False) if _is_bare(part)), None)
    if bare is None:
        return []
    hint = test_command_hint(project(workspace))
    if hint:
        return [
            f"{TESTCMD_WARN_PREFIX} {tid}: Test runs bare `{bare.strip()}` but the project's test command is `{hint}`: use that, or the runner the project notes name"
        ]
    reason = "pytest imports with python3 here, but the job worktree may not" if probe() else "pytest does not import with python3 here"
    return [f"{TESTRUNNER_PREFIX} {tid}: Test runs bare `{bare.strip()}` with no `uv run` and {reason}: use `{TESTRUNNER_WORKING_FORM}`"]


def _test_bans(cfg):
    """-> [(compiled pattern, use text)] from cfg `test_ban`; a malformed entry (not a list, not a dict, no text fields, a bad regex) is ignored."""
    raw = cfg.get(TEST_BAN_KEY)
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("pattern"), str) or not isinstance(item.get("use"), str):
            continue
        try:
            out.append((re.compile(item["pattern"]), item["use"]))
        except re.error:
            continue
    return out


def check_test_ban(d, tid, workspace) -> list[str]:
    """`testban:` error for one task: a `Test:` command part (wrapper words stripped) matches a `test_ban` pattern of the project; the error names the `use` text."""
    values = test_values(read_text(os.path.join(d, tid + ".md")))
    bans = _test_bans(project(workspace))
    if not bans:
        return []
    for value in values:
        for part in split_commands(value.replace("`", " "), amp=False, newline=False):
            cmd = " ".join(strip_wrappers(part.split()))
            for pat, use in bans:
                if pat.search(cmd):
                    return [f"{TEST_BAN_PREFIX} {tid}: Test runs `{part.strip()}`, which the project bans (pipeline.json `test_ban`): use {use}"]
    return []


def check_qrun_operator(d, tid) -> list[str]:
    """`qrun-op:` error for one task: a `Test:` line gives a shell operator (`!`, `&&`, `||`, `|`, `;`) as the first word after `cs-qrun --`; cs-qrun runs a program, not a shell, so it exits 127."""
    for value in test_values(read_text(os.path.join(d, tid + ".md"))):
        for hit in re.finditer(QRUN_OP_RE, value.replace("`", " ")):
            if hit[1] in QRUN_OPS:
                return [
                    f"{QRUN_OP_PREFIX} {tid}: Test runs `cs-qrun -- {hit[1]} ...`, a shell operator cs-qrun cannot run (it runs a program, exit 127): wrap the shell part as cs-qrun -- bash -c '...'"
                ]
    return []


def check_qrun_glob(d, tid) -> list[str]:
    """`qrun-glob:` error for one task, at most one: a `Test:` part runs `cs-qrun --` with a glob character in an argument or a bare `.py` test path as the program. cs-qrun runs no shell, so the glob is never expanded. A shell program (`bash -c`) or the dev script takes its own globs and passes."""
    for value in test_values(read_text(os.path.join(d, tid + ".md"))):
        for part in split_commands(value.replace("`", " "), amp=False, newline=False):
            hit = re.search(QRUN_GLOB_ARGS_RE, part)
            if hit is None:
                continue
            args = hit[1].split()
            if not args:
                continue
            program = args[0].strip("\"'")
            if program in QRUN_GLOB_SHELLS or any(arg.strip("\"'").endswith(QRUN_GLOB_DEV_SCRIPT) for arg in args):
                continue
            globbed = any(re.search(QRUN_GLOB_CHARS_RE, arg) for arg in args if re.search(QRUN_GLOB_PATH_RE, arg))
            if program.endswith(QRUN_GLOB_TEST_SUFFIX) or globbed:
                return [
                    f"{QRUN_GLOB_PREFIX} {tid}: Test runs `{part.strip()}`, which passes a glob or a bare test path to cs-qrun: cs-qrun runs no shell, so the glob is not expanded: use {QRUN_GLOB_USE}"
                ]
    return []


def _chain_parts(text) -> list[str]:
    """-> the parts of TEXT split at `&&` outside quotes and not backslash-escaped: a quoted `bash -c 'a && b'` stays one part. Scanned with BARE_OP_SCAN_RE, the same tokens `bare_part` reads. A `||` or `;` never gets here: `bare_part` rejects it first."""
    parts, last = [], 0
    for hit in re.finditer(BARE_OP_SCAN_RE, text):
        if hit[0] == CHAIN_AND:
            parts.append(text[last : hit.start()])
            last = hit.end()
    parts.append(text[last:])
    return parts


def bare_part(value) -> str | None:
    """-> the part of VALUE that holds a shell operator testrun cannot run (`||`, `|`, `;`, `&`, `<`, `>`) or starts with the word `!`, else None. Parts split at `&&`, `||`, `|`, `;`, `&` outside quotes and not backslash-escaped; testrun runs each part without a shell."""
    text = value.replace("`", " ")
    pieces, start, bad = [], 0, False
    for hit in re.finditer(BARE_OP_SCAN_RE, text):
        tok = hit[0]
        if tok[0] in "'\"\\":  # quoted text or an escaped character
            continue
        if tok in ("<", ">"):
            bad = True
            continue
        pieces.append((text[start : hit.start()], bad or tok != CHAIN_AND))
        start, bad = hit.end(), False
    pieces.append((text[start:], bad))
    for part, is_bad in pieces:
        if is_bad or part.split()[:1] == ["!"]:
            return part.strip()
    return None


def _bad_link(parts) -> str | None:
    """-> the first part of PARTS (from `_chain_parts`) that the qrun hook denies, else None.
    Each later part after a cs-qrun part is another cs-qrun call (no substitution) or a read-only command (no redirect, no substitution)."""
    seen_qrun = False
    for part in parts:
        if not part.strip():
            continue
        text = command_head(part)  # an empty head (`FOO=1`, `env`) is not skipped: the hook denies it
        if is_qrun(text):
            if seen_qrun and SUBSTITUTION.search(part):
                return part
            seen_qrun = True
            continue
        if read_only_tail(text, part):
            continue
        return part
    return None


def check_test_chain(d, tid) -> list[str]:
    """`test-chain:` errors for one task, at most one per `Test:` line. A shell operator testrun cannot run (`bare_part`) gives that error. Otherwise a `&&` chain gets one when a part breaks the qrun hook rule (`_bad_link`)."""
    probs = []
    for value in test_values(read_text(os.path.join(d, tid + ".md"))):
        bare = bare_part(value)
        if bare is not None:
            probs.append(
                f"{CHAIN_PREFIX} {tid}: Test has `{bare}`, a shell operator or `!` testrun cannot run (it runs each part without a shell): wrap the line as cs-qrun -- bash -c '...'"
            )
            continue
        parts = _chain_parts(value.replace("`", " "))
        if len(parts) < CHAIN_MIN_PARTS:
            continue
        bad = _bad_link(parts)
        if bad is not None:
            probs.append(
                f"{CHAIN_PREFIX} {tid}: Test chains `{bad.strip()}` in a way the qrun hook denies: after `cs-qrun --` only `&&`, then only another `cs-qrun --` or a read-only command ({', '.join(QRUN_CHAIN_READ_ONLY)}) with no redirect or substitution: run each command as its own Test line, or wrap the chain as cs-qrun -- bash -c '...'"
            )
    return probs


def check_unittest_path(d, tid) -> list[str]:
    """`unittest-path:` error for one task: a `Test:` part runs `python3 -m unittest <file>.py`. That runs one file outside the project runner (its options and env), so the error names the runner to use."""
    for value in test_values(read_text(os.path.join(d, tid + ".md"))):
        hit = re.search(UNITTEST_PATH_RE, value.replace("`", " "))
        if hit:
            use = UNITTEST_PATH_USE.format(name=os.path.basename(hit[1]))
            return [f"{UNITTEST_PATH_PREFIX} {tid}: Test runs `python3 -m unittest {hit[1]}`, outside the project runner: use {use}"]
    return []


def check_test_comment(d, tid) -> list[str]:
    """`test-comment:` error for one task: a `Test:` line ends with a trailing ` #` comment outside quotes. The gate reads the comment as an argument and the dev ends BLOCKED; the error names the line. Quoted `#` (`"a #b"`, `foo#bar`) is no comment."""
    for value in test_values(read_text(os.path.join(d, tid + ".md"))):
        if any(hit[1] for hit in re.finditer(TEST_COMMENT_RE, value.replace("`", " "))):
            return [
                f"{TEST_COMMENT_PREFIX} {tid}: Test line `{value.strip()}` has a trailing `#` comment: the gate passes it as an argument and the dev ends BLOCKED: remove the comment"
            ]
    return []


def check_cov_test(d, tid) -> list[str]:
    """`cov-test:` error for one task: the task text outside its Test: lines asks for a coverage flag (`--cov`, `--cov-xml`), but no Test: line runs `scripts/dev.sh pytest`, the only runner that takes them."""
    text = read_text(os.path.join(d, tid + ".md"))
    if not re.search(COV_TEST_RE, TEST_LINE_RE.sub("", text)):
        return []
    if any(re.search(COV_TEST_RUNNER_RE, value.replace("`", " ")) for value in test_values(text)):
        return []
    return [f"{COV_TEST_PREFIX} {tid}: the task asks for a coverage flag, but no Test: line runs scripts/dev.sh pytest: run the coverage Test: line through it"]


def _test_files(line) -> list[str]:
    """-> the `.py` words of the Test: command LINE (backticks dropped), first-seen order: the test files it names."""
    words = [w for part in split_commands(line.replace("`", " "), amp=False, newline=False) for w in part.split()]
    return list(dict.fromkeys(w for w in words if w.endswith(".py")))


def check_timing_guard(d, tid, repo) -> list[str]:
    """`timing-guard:` error for one task: a test file its `Test:` line names carries opt-in timing guards (`timing_sensitive`, TIMING_TESTS). Those tests are skipped unless TIMING_TESTS is set, so the gate would pass without running them."""
    probs: list[str] = []
    for value in test_values(read_text(os.path.join(d, tid + ".md"))):
        for name in _test_files(value):
            probs.extend(
                f"{TIMING_GUARD_PREFIX} {tid}: Test names {rel}, which holds opt-in timing tests (skipped unless TIMING_TESTS is set): name a test file that runs by default"
                for rel in glob_matches(repo, name)
                if re.search(TIMING_GUARD_RE, read_text(os.path.join(repo, rel)))
            )
    return probs


def check_isolated_pytest(d, tid) -> list[str]:
    """`isolated-pytest:` error for one task: a `Test:` part runs `python -I -m pytest`. `-I` drops PYTHONPATH and the venv, so the run breaks or tests the wrong install; the error names the runner to use."""
    for value in test_values(read_text(os.path.join(d, tid + ".md"))):
        if re.search(ISOLATED_PYTEST_RE, value.replace("`", " ")):
            return [f"{ISOLATED_PYTEST_PREFIX} {tid}: Test runs `python3 -I -m pytest`: -I drops PYTHONPATH and the venv: use {ISOLATED_PYTEST_USE}"]
    return []


def _grep_flag(opts, names) -> bool:
    """True when one grep option word of OPTS sets one of NAMES: a long option by name, or a short letter (grouped allowed)."""
    return any(w in names or (not w.startswith("--") and any(c in names for c in w[1:])) for w in opts)


def _grep_quiet_files(part) -> list[str]:
    """-> the file operands of PART when it is a `grep` with a quiet option and no case-insensitive option; [] for any other part."""
    words = [w for w in strip_wrappers(part.split()) if w != "!"]
    if not words or words[0] != "grep":
        return []
    opts = [w for w in words[1:] if w.startswith("-")]
    operands = [w for w in words[1:] if not w.startswith("-")]
    if not _grep_flag(opts, GREP_QUIET_OPTS) or _grep_flag(opts, GREP_CASE_OPTS):
        return []
    return operands[1:]


def _takes_path(word) -> bool:
    """True when one Test: argument WORD reads as a file path: a `.py` name or a word with a folder separator, not a flag."""
    return not word.startswith("-") and ("/" in word or word.endswith(".py"))


def _script_index(words, script) -> int:
    """Index of the word of WORDS that calls SCRIPT: the bare name, a quoted one, or a path ending in it (`./scripts/gate.sh`, `"$root/scripts/gate.sh"`); -1 when none does."""
    for i, word in enumerate(words):
        bare = word.strip("\"'")
        if bare == script or bare.endswith("/" + script):
            return i
    return -1


def _gate_usage_problems(tid, part, usage) -> list[str]:
    """-> the `gate-usage:` errors of one Test: command PART against the gate USAGE map: a script that takes no paths gets one, a script with tiers gets one it names."""
    words = part.split()
    probs = []
    for script, rule in usage.items():
        at = _script_index(words, script)
        if at < 0:
            continue
        args = words[at + 1 :]
        if rule.get("paths") is False and any(_takes_path(a) for a in args):
            probs.append(f"{GATE_USAGE_PREFIX} {tid}: Test passes a file path to {script}, which takes none: drop the path")
        tiers = rule.get("tiers") or []
        if tiers and not any(a in tiers for a in args):
            probs.append(f"{GATE_USAGE_PREFIX} {tid}: Test runs {script} without a tier it takes ({', '.join(tiers)}): name one")
        flags = rule.get("path_flags")
        if flags is not None and any(_takes_path(a) and prev not in flags for prev, a in zip(words[at:-1], args, strict=True)):
            probs.append(
                f"{GATE_USAGE_PREFIX} {tid}: Test passes a file path to {script} that no path flag introduces ({', '.join(flags)}): put each path right after one of them"
            )
    return probs


def check_gate_usage(d, tid, workspace) -> list[str]:
    """`gate-usage:` error for one task: a `Test:` line calls a gate script whose `gate_usage` entry says it takes no file path and passes one, or lists tiers and names none. A script with no entry is not checked."""
    usage = gate_usage_of(project(workspace))
    if not usage:
        return []
    probs = []
    for value in test_values(read_text(os.path.join(d, tid + ".md"))):
        for part in split_commands(value.replace("`", " "), amp=False, newline=False):
            probs += _gate_usage_problems(tid, part, usage)
    return probs


def check_grep_case(d, tid) -> list[str]:
    """`grep-case:` warning for one task: a `Test:` line runs `grep -q` without -i on one of its own Outputs files. A model wrote that file, so its case may not match the pattern and the quiet grep fails for no reason of the code."""
    text = read_text(os.path.join(d, tid + ".md"))
    values = test_values(text)
    if not values:
        return []
    outs = task_outputs(text)
    probs: list[str] = []
    for value in values:
        for part in split_commands(value.replace("`", " "), amp=False, newline=False):
            probs.extend(
                f"{GREP_CASE_PREFIX} {tid}: Test greps {name} with grep -q and no -i: the file is model-written, so its case may differ from the pattern: add -i (grep -qi)"
                for name in _grep_quiet_files(part)
                if name in outs
            )
    return probs
