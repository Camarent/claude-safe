"""Final-test FAIL triage by script, no model: rerun the failing test files alone; green -> flaky (no fix plan);
red alone -> rerun them on the preflight head in a temp worktree; red there too -> FAIL, the reason says red on base too and names the files (the fix plan); red only on the stage head -> the fix plan.

    python3 -I /root/.claude/tools/pipeline/steps_finaltest.py --dir WORKSPACE --stage S --report FILE [--base-head SHA]

Prints `VERDICT: DONE|FAIL` and one reason line. `final_files_cmd` (pipeline.json) runs them: `{files}` is replaced by the
failing test files, or by the packages or targets of a runner that takes those (`go test`, `cargo test`)."""

import argparse
import os
import re
import shutil
import sys
import tempfile
import textwrap

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # -I drops the script dir
from audit import final_check, gate_failures

from pipeline import gate_record, gitx
from pipeline.configuration import (
    DONE,
    FAIL,
    FINAL_FILES_CMD_KEY,
    FLAKY_LINE,
    GATE_KIND_FLAKE,
    QRUN_TMP_BASE,
    SCRATCH_ENV,
    TEST_FILE_RE,
    project,
    repo_dir,
    test_env,
)
from pipeline.configuration.languages import FILELESS_FORMATS
from pipeline.gate_timing import GROWTH_LINE
from pipeline.lang_failures import Failure, failures, incomplete, ran_no_test
from pipeline.lang_tests import fill_targets
from pipeline.scratch import run_tmpdir

RED_GATE_RE = re.compile(r"(?:gate [^:]+: FAILED|FAIL) \(")  # the head line of a red command in a final_check report
HEAD_CMD_RE = re.compile(r"^.*? \(\d+(?:\.\d+)?s\) ")  # what stands before the command in that line
GATE_LINE_START = "gate "  # line prefix of a final_check base_red_lines line: `gate <name>: red on base (...)`


def test_files(text: str) -> list[str]:
    """-> the test file paths a failed final-test report names, in order, unique."""
    return list(dict.fromkeys(re.findall(TEST_FILE_RE, text)))


def _red_blocks(report_text: str) -> list[tuple[str, str]]:
    """-> (head line, output without its indent) of each red gate of the report (RED_GATE_RE); the output is the full log that qrun's head line names, when
    readable."""
    blocks: list[tuple[str, list[str]]] = []
    inside = False
    for line in report_text.splitlines():
        if inside and line.startswith(" "):
            blocks[-1][1].append(line)
        elif inside := RED_GATE_RE.match(line) is not None:
            blocks.append((line, []))
    return [(head, textwrap.dedent("\n".join(lines))) for head, lines in blocks]


def _runner_failures(text: str, limit: int = final_check.REPORT_LINES) -> tuple[list[Failure], str]:
    """-> (the failures that the output TEXT of a gate names, why it cannot name all: "" when it can). The log that qrun's head line names is read in place
    of the shown part;
    without one, a TEXT of LIMIT lines may be cut (0 = TEXT is whole)."""
    whole = gate_failures.full_text(text)
    logged = whole is not None and whole != text
    full = whole if whole is not None else text
    if why := incomplete(full):
        return failures(full), f"ended early, {why}"
    cut = not logged and (whole is None or 0 < limit <= len(text.splitlines()))
    return failures(full), "is cut in the report" if cut else ""


def failed_targets(text: str) -> list[tuple[str, ...]]:
    """-> what runs the failed tests of a final-test report again: the test files it names, then the files, packages or targets that the output of any other
    runner names; unique, in order."""
    files = [(f,) for f in test_files(text)]
    named = [f.target for block in [b for _, b in _red_blocks(text)] or [text] for f in _runner_failures(block)[0] if f.target]
    return list(dict.fromkeys([*files, *(t for t in named if not any(path.endswith(t[0]) for (path,) in files))]))


def rerun_cmd(cfg: dict, targets: list[tuple[str, ...]]) -> str:
    """-> the `final_files_cmd` line with the words of TARGETS quoted in, '' when the project sets none or nothing is named."""
    tmpl = cfg.get(FINAL_FILES_CMD_KEY) or ""
    return fill_targets(tmpl, targets) if tmpl and targets else ""


def _red(cmd, repo, env, runner):
    """-> (red, output tail) of CMD run once in REPO. A green run that says it held no test shows nothing: it counts as red."""
    res = final_check.run_all([cmd], repo, env, runner=runner)[0]
    return res[1] != 0 or bool(ran_no_test(res[3])), res[3]


def record_flake(repo: str, cmd: str) -> None:
    """Log CMD, red once and green on the alone rerun, as a flake (gate record kind GATE_KIND_FLAKE): counted in the gate log, never a pass."""
    gate_record.record(repo, ["sh", "-c", cmd], gate_record.PASSED_RC, kind=GATE_KIND_FLAKE)


class _BaseTree:
    """A temp worktree at HEAD of REPO, removed on exit (also when the run fails)."""

    def __init__(self, repo, head):
        self.repo, self.head, self.path = repo, head, ""

    def __enter__(self):
        self.path = tempfile.mkdtemp(prefix="finaltest-base-")
        os.rmdir(self.path)  # git worktree add wants a missing folder
        gitx.out(self.repo, "worktree", "add", "--detach", self.path, self.head)
        return self.path

    def __exit__(self, *exc):
        try:
            gitx.out(self.repo, "worktree", "remove", "--force", self.path, check=False)
        finally:
            shutil.rmtree(self.path, ignore_errors=True)
            gitx.out(self.repo, "worktree", "prune", check=False)
        return False


def _base_red_in(report_text: str) -> bool:
    """-> True when a report line is a `gate <name>: red on base` line (final_check.base_red_lines)."""
    return any(line.strip().startswith(GATE_LINE_START) and f": {final_check.BASE_RED_MARK}" in line for line in report_text.splitlines())


def _no_rerun_reason(report_text: str) -> str:
    """-> the FAIL reason when the report holds a growth-red or base-red gate line (no rerun can clear it), '' otherwise."""
    if any(line.strip().startswith(GROWTH_LINE) for line in report_text.splitlines()):  # report() indents gate output lines
        return "gate time growth over the baseline: the fix plan, no rerun can clear it"
    if _base_red_in(report_text):  # red on base in the report: no rerun can clear it
        return "gate red on base in the report: the fix plan, no rerun can clear it"
    return ""


def _unplaced(block: str, limit: int = final_check.REPORT_LINES) -> str:
    """-> why the output BLOCK of one red gate does not say what to run again; "" when it does. A run that ended early, or a failed test whose file is not
    named, may hide a failure that no rerun would show. A cut output is taken only from a runner of Python tests, which prints its failed files first."""
    python = test_files(block)
    found, unsure = _runner_failures(block, limit)
    if not python and not any(f.target for f in found):
        return "names no test file, package or target that failed"
    if unsure and not (python and unsure.startswith("is cut")):
        return unsure
    lost = [f.id for f in found if not f.target and not (f.runner in FILELESS_FORMATS and python)]
    return f"does not say where {lost[0]} lies" if lost else ""


def alone_cmd(cfg: dict, out: str) -> str:
    """-> the `final_files_cmd` line that runs the failed tests of the whole gate output OUT alone; "" when none is set or OUT does not say what to run
    (_unplaced)."""
    return "" if _unplaced(out, 0) else rerun_cmd(cfg, failed_targets(out))


def _gate_without_tests(report_text: str) -> str:
    """-> the head line of the first red gate of the report that no rerun can clear, with the reason (_unplaced); "" when there is none."""
    return next((f"{head}: this red gate {why}" for head, block in _red_blocks(report_text) if (why := _unplaced(block))), "")


def _gate_reason(report_text: str) -> str:
    """-> why no rerun can clear a red gate of the report, '' when every red gate says what to run again."""
    gate = _gate_without_tests(report_text)
    return f"{gate}, no rerun can clear it: the fix plan" if gate else ""


def _unexplained(report_text: str) -> dict[str, str]:
    """-> {command: what its output says besides its failed tests} of the red gates of the report: a green rerun of those tests does not clear it."""
    out = {}
    for head, block in _red_blocks(report_text):
        what = "its output is cut" if _runner_failures(block)[1].startswith("is cut") else gate_failures.unexplained(block)
        if what:
            out[HEAD_CMD_RE.sub("", head)] = what
    return out


def triage(cfg: dict, repo: str, env: dict, report_text: str, base_head: str = "", runner=final_check.run_group) -> tuple[str, str]:
    """-> (verdict, reason line). DONE flaky; FAIL the fix plan (red on the stage head only, red on base too, nothing to rerun, or a growth-red or base-red report: never a rerun)."""
    if no_rerun := _no_rerun_reason(report_text) or _gate_reason(report_text):
        return FAIL, no_rerun
    targets = failed_targets(report_text.replace(repo.rstrip("/") + "/", ""))
    files = [" ".join(t) for t in targets]
    cmd = rerun_cmd(cfg, targets)
    if not cmd:
        return FAIL, "no failing test file, package or target named or no `final_files_cmd` in pipeline.json: the fix plan"
    red, _ = _red(cmd, repo, env, runner)
    if not red:
        still = next(((gate, what) for gate, what in _unexplained(report_text).items() if _red(gate, repo, env, runner)[0]), None)
        if not still:
            record_flake(repo, cmd)
        return (
            (FAIL, f"the failed tests are green alone ({', '.join(files)}), but `{still[0]}` is still red and also says `{still[1]}`: the fix plan")
            if still
            else (DONE, f"{FLAKY_LINE} ({', '.join(files)})")
        )
    if not base_head:
        return FAIL, f"red alone on the stage head ({', '.join(files)}); no preflight head to compare: the fix plan"
    with _BaseTree(repo, base_head) as base:
        base_red, _ = _red(cmd, base, env, runner)
        if base_red and not _red(cmd, base, env, runner)[0]:  # red once, green alone on the base: a base flake, not pre-existing
            record_flake(repo, cmd)
            base_red = False
    if base_red:
        return FAIL, f"{final_check.BASE_RED_MARK} too on the preflight head {base_head[:12]} ({', '.join(files)}): the fix plan"
    return FAIL, f"red on the stage head only ({', '.join(files)}): the fix plan"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--stage", default="")
    ap.add_argument("--report", default="")
    ap.add_argument("--base-head", default="")
    a = ap.parse_args(argv)
    cfg = project(a.dir)
    if not a.report:
        ap.error("--report is required")
    with open(a.report, encoding="utf-8") as f:
        text = f.read()
    tenv = test_env(cfg, a.dir)
    with run_tmpdir(QRUN_TMP_BASE) as tmp:  # the gate runs' TMPDIR: removed whole when the triage ends
        env = {**os.environ, **({} if SCRATCH_ENV in tenv else {SCRATCH_ENV: tmp}), **tenv}
        verdict, reason = triage(cfg, repo_dir(a.dir, cfg), env, text, a.base_head)
    print(f"VERDICT: {verdict}\n{reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
