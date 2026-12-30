"""Final-test FAIL triage by script, no model: rerun the failing test files alone; green -> flaky (no fix plan);
red alone -> rerun them on the preflight head in a temp worktree; red there too -> FAIL, the reason says red on base too and names the files (the fix plan); red only on the stage head -> the fix plan.

    python3 -I /root/.claude/tools/pipeline/steps_finaltest.py --dir WORKSPACE --stage S --report FILE [--base-head SHA]

Prints `VERDICT: DONE|FAIL` and one reason line. `final_files_cmd` (pipeline.json) runs the files: `{files}` is replaced by them."""

import argparse
import os
import re
import shlex
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # -I drops the script dir
from audit import final_check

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
from pipeline.gate_timing import GROWTH_LINE
from pipeline.scratch import run_tmpdir

RED_GATE_RE = re.compile(r"(?:gate [^:]+: FAILED|FAIL) \(")  # the head line of a red command in a final_check report
GATE_LINE_START = "gate "  # line prefix of a final_check base_red_lines line: `gate <name>: red on base (...)`


def test_files(text: str) -> list[str]:
    """-> the test file paths a failed final-test report names, in order, unique."""
    return list(dict.fromkeys(re.findall(TEST_FILE_RE, text)))


def rerun_cmd(cfg: dict, files: list[str]) -> str:
    """-> the `final_files_cmd` line with the FILES quoted in, '' when the project sets none or no file is named."""
    tmpl = cfg.get(FINAL_FILES_CMD_KEY) or ""
    if not tmpl or not files:
        return ""
    return tmpl.replace("{files}", " ".join(shlex.quote(f) for f in files))


def _red(cmd, repo, env, runner):
    """-> (red, output tail) of CMD run once in REPO."""
    res = final_check.run_all([cmd], repo, env, runner=runner)[0]
    return res[1] != 0, res[3]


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


def _gate_without_tests(report_text: str) -> str:
    """-> the head line of the first red gate block of the report (RED_GATE_RE, then its indented output) that names no test file; "" when there is none."""
    head, block = "", ""
    for line in [*report_text.splitlines(), ""]:
        if head and line.startswith(" "):
            block += line + "\n"
            continue
        if head and not test_files(block):
            return head
        head, block = (line, line + "\n") if RED_GATE_RE.match(line) else ("", "")
    return ""


def _gate_reason(report_text: str) -> str:
    """-> why no rerun can clear a red gate of the report, '' when every red gate names a test file."""
    gate = _gate_without_tests(report_text)
    return f"{gate}: this red gate names no test file, no rerun can clear it: the fix plan" if gate else ""


def triage(cfg: dict, repo: str, env: dict, report_text: str, base_head: str = "", runner=final_check.run_group) -> tuple[str, str]:
    """-> (verdict, reason line). DONE flaky; FAIL the fix plan (red on the stage head only, red on base too, nothing to rerun, or a growth-red or base-red report: never a rerun)."""
    if no_rerun := _no_rerun_reason(report_text) or _gate_reason(report_text):
        return FAIL, no_rerun
    files = test_files(report_text)
    cmd = rerun_cmd(cfg, files)
    if not cmd:
        return FAIL, "no failing test file named or no `final_files_cmd` in pipeline.json: the fix plan"
    red, _ = _red(cmd, repo, env, runner)
    if not red:
        record_flake(repo, cmd)
        return DONE, f"{FLAKY_LINE} ({', '.join(files)})"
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
