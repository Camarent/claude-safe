#!/usr/bin/env python3
"""cs-report: write a report file the driver reads, from fields it checks first.

    cs-report write [PATH | --report PATH]     PATH.in (one JSON object with the fields, then the report text) -> the report file PATH

The agent writes PATH.in (report_input_path) with its file tool; the tool removes it once the report is written.
PATH defaults to the session's own report file (ENV_REPORT_FILE); a session that has one may name no other. Without one, PATH is a file of a
stage's reports folder, a fix report, or a plan review. Exit 1 with the reason and no file written when a field is unknown, missing or wrong."""

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops the script dir
from pipeline import exam_proof, excused, handoff
from pipeline.backlog_file import unknown_task
from pipeline.configuration import (
    BLOCKED,
    DEV,
    DONE,
    ENV_AGENT_KIND,
    ENV_REPORT_FILE,
    ENV_REPORT_STEP,
    FIX_ROOT_CAUSE_KEY,
    PLAN_REVIEW_REPORT_FILE,
    REPORT_INPUT_SUFFIX,
    WORK_DIR,
    ConfigError,
    report_input_path,
)
from pipeline.configuration.entry_flow import EXAM_SCRIPT_SHA_KEY
from pipeline.configuration.exam_batches import EXAM_ENTRY_FIELD
from pipeline.configuration.status_marks import FINDING_ID_KEY, MARK_EXAMINATION
from pipeline.configuration.verdicts import EXAMINER, FIXES, ROLES
from pipeline.exam_blocks import block_path, look_of, reported, session_report
from pipeline.exam_scripts import prove, sandbox_note
from pipeline.examiner import blocking_findings
from pipeline.feature_entries import entry_of_step
from pipeline.fixer_report import report_root_cause
from pipeline.open_findings import asked_by, dispatch_of, looks_of
from pipeline.report_preflight import missing_in
from pipeline.report_write import ReportError, fix_report, split_input, task_report
from pipeline.util import read_text, write_text
from pipeline.verdicts import verdict
from review_guard_rules import is_fix_report, is_report


def _named(path: str | None, option: str | None) -> str | None:
    """-> the report file the call names, by PATH or by the --report OPTION, without the suffix of its input file; None when it names none."""
    names = {name.removesuffix(REPORT_INPUT_SUFFIX) for name in (path, option) if name}
    if len(names) > 1:
        raise ReportError(f"name one report file, not {' and '.join(sorted(names))}")
    return names.pop() if names else None


def _target(named: str | None, environ: Mapping[str, str], cwd: Path) -> str:
    """-> the real path of the report file this session may write. ReportError when it may write none, or not the NAMED one."""
    role = environ.get(ENV_AGENT_KIND, "")
    own = environ.get(ENV_REPORT_FILE, "")
    if role and not own:
        raise ReportError(f"this {role} session has no report file: give the report as your reply")
    if not (named or own):
        raise ReportError("name the report file: --report PATH")
    path = os.path.realpath(cwd / (named or own))
    if own:
        if path != os.path.realpath(own):
            raise ReportError(f"this session writes its own report only: {own}")
        return path
    plan_review = os.path.basename(path) == PLAN_REVIEW_REPORT_FILE and WORK_DIR in Path(path).parts
    if not (is_report(path) or is_fix_report(path) or plan_review):
        raise ReportError(f"{path} is no report file of a stage")
    return path


def _input(source: Path) -> str:
    """-> the text of the input file SOURCE."""
    try:
        return source.read_text(encoding="utf-8")
    except FileNotFoundError as err:
        raise ReportError(f"write the fields and the text to {source} first, with your file tool") from err
    except UnicodeDecodeError as err:
        raise ReportError(f"the input is not UTF-8: {err}") from err
    except OSError as err:
        raise ReportError(f"the input file cannot be read: {err}") from err


def _fix_text(raw: str, path: str, environ: Mapping[str, str], cwd: Path) -> str:
    """-> the fix report from RAW. ReportError when its root cause names a task that is in no backlog:
    that of CWD, of the project that holds PATH, or of the pipeline."""
    text = fix_report(raw)
    reason = unknown_task(report_root_cause(text), (cwd, os.path.dirname(path)), environ)
    if reason:
        raise ReportError(f"{FIX_ROOT_CAUSE_KEY}: {reason}")
    return text


def _proved_text(raw: str, path: str, step: str, text: str, asked: list[dict]) -> str:
    """-> the FIXES report TEXT of examiner STEP, made from RAW for the findings ASKED, with the hash of the script that proved each blocking finding and,
    where they ran without a whole sandbox, a line that says so. ReportError when one of them has
    no script that shows its fault now."""
    hashes, fault = prove(path, step, blocking_findings(text))
    if fault:
        raise ReportError(fault)
    fields, body = split_input(raw)
    for finding in fields[MARK_EXAMINATION]["findings"]:
        if sha := hashes.get(finding.get(FINDING_ID_KEY)):
            finding[EXAM_SCRIPT_SHA_KEY] = sha
    note = sandbox_note()
    return task_report("\n".join([json.dumps(fields, ensure_ascii=False), body, *(["", note] if note else [])]), EXAMINER, step, asked)


def _look_text(raw: str, path: str, looks: Mapping[str, list[dict]]) -> tuple[str, str]:
    """-> (the look of LOOKS that the report RAW of an examiner session is about, the report of that look). ReportError when RAW names no entry of the
    session, when the examination proves no verdict, when a clean one shows no scenario that went through what the entry changed, and when it says FIXES
    without a script that shows each fault now."""
    fields, body = split_input(raw)
    entry = fields.pop(EXAM_ENTRY_FIELD, None)
    look = look_of(looks, entry)
    if not look:
        named = ", ".join(map(entry_of_step, looks))
        raise ReportError(f'the field "{EXAM_ENTRY_FIELD}" is {json.dumps(entry)}: name the one entry this report is about, of {named}')
    plain = "\n".join([json.dumps(fields, ensure_ascii=False), body])
    text = task_report(plain, EXAMINER, look, looks[look])
    if fault := exam_proof.fault(os.path.dirname(os.path.dirname(path)), look, looks, text):
        raise ReportError(fault)
    return look, _proved_text(plain, path, look, text, looks[look]) if verdict(EXAMINER, text)[0] == FIXES else text


def _write_look(raw: str, path: str, looks: Mapping[str, list[dict]]) -> str:
    """Write the block of one look of the examiner session of report PATH, and with the last one the report of the session: the driver closes a session soon
    after its report says a verdict, so that one may not stand there earlier. A second report on a look may not be milder than the
    first. -> what to tell the session."""
    look, text = _look_text(raw, path, looks)
    stage_dir, rid = os.path.dirname(os.path.dirname(path)), dispatch_of(path)["id"]
    block = block_path(stage_dir, rid, look)
    if os.path.isfile(block) and (fault := exam_proof.softer(read_text(block), text)):
        raise ReportError(fault)
    write_text(block, text)
    done = reported(stage_dir, rid, looks)
    if left := [entry_of_step(name) for name in looks if name not in done]:
        return f"written: the report on {entry_of_step(look)}. Left in this session: {', '.join(left)}"
    write_text(path, session_report(stage_dir, rid, looks))
    return f"written: {path}"


def _task_text(raw: str, path: str, environ: Mapping[str, str]) -> str:
    """-> the task report from RAW. ReportError when a dev says DONE and the text lacks a line the task's Done criteria ask for, and when a dev or a
    reviewer excused a behaviour that goes against the task or its entry. An examiner session that an older version started is one look itself: its FIXES needs
    its scripts too."""
    role, step = environ.get(ENV_AGENT_KIND, ""), environ.get(ENV_REPORT_STEP, "")
    text = task_report(raw, role, step, asked_by(path))
    word = verdict(role, text)[0] if role in ROLES else ""
    if role == EXAMINER and entry_of_step(step) and word == FIXES:
        return _proved_text(raw, path, step, text, asked_by(path) or [])
    if fault := excused.fault(path, step, role, word, text):
        raise ReportError(fault)
    if role != DEV or word != DONE:
        return text
    try:
        missing = missing_in(path, step, text)
    except (ConfigError, RuntimeError) as err:
        raise ReportError(f"the project's pipeline files are broken, so a DONE cannot be checked: {err}. Report {BLOCKED} with this reason") from err
    if note := handoff.missing(path, step, text):
        missing.append(note)
    if missing:
        raise ReportError("; ".join(missing))
    return text


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None, cwd: Path | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cs-report", description="Write a report file from checked fields.", allow_abbrev=False)
    write = parser.add_subparsers(dest="command", required=True).add_parser(
        "write", help="read PATH.in (one JSON object with the fields, then the report text), write PATH", allow_abbrev=False
    )
    write.add_argument("path", nargs="?", metavar="PATH", help="the report file, or its PATH.in (default: the session's own)")
    write.add_argument("--report", metavar="PATH", help="the same as an option")
    args = parser.parse_args(argv)
    environ = os.environ if environ is None else environ
    try:
        path = _target(_named(args.path, args.report), environ, cwd or Path.cwd())
        source = Path(report_input_path(path))
        raw = _input(source)
        if looks := looks_of(path):
            said = _write_look(raw, path, looks)
        else:
            write_text(path, _fix_text(raw, path, environ, cwd or Path.cwd()) if is_fix_report(path) else _task_text(raw, path, environ))
            said = f"written: {path}"
    except ReportError as err:
        print(f"report not written: {err}", file=sys.stderr)
        return 1
    source.unlink(missing_ok=True)
    print(said)
    return 0


if __name__ == "__main__":
    sys.exit(main())
