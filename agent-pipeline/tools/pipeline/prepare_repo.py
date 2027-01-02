"""prepare-repo: add the pipeline's local files to `.git/info/exclude` and the tracked `.gitignore` of the repo (`nested_repo_excludes` to every nested repo), the `.gitignore` lines of the detected languages, and a git-excluded CLAUDE.md with `## Docs` and `## Conventions` sections (repo has a docs folder). Only appends: an existing line is never changed or moved. Idempotent.
It also REPORTS (writes nothing): malformed AUDIT.md audit-tools lines, gate tools missing from PATH.
`--dry-run` prints what would be added and changes nothing. `--check` prints the same adds as `missing:` lines plus the report lines, writes nothing, and exits 1 when anything is missing or reported (an `optional:` line changes nothing; 0 and `ok` when the repo is prepared).

python3 -I /root/.claude/tools/pipeline/prepare_repo.py [--dir D] [--dry-run | --check]
"""

import argparse
import glob
import json
import os
import re
import sys

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # -I drops the script dir
from pipeline import gitx, worktree_base
from pipeline.audit_size import is_audit_document
from pipeline.configuration import (
    AGENT_FILE_NAMES,
    AGENT_FILES_SHOWN,
    AGENT_FRONT_MATTER_RE,
    CLAUDE_FILE,
    CONVENTIONS_HEADING,
    CONVENTIONS_SECTION_TEMPLATE,
    DEV_SCRIPT,
    DEV_SCRIPT_FMT_CASE,
    DEV_SCRIPT_FMT_SUBCOMMAND,
    DOCS_HEADING,
    DOCS_SECTION_TEMPLATE,
    EXCLUDE_FILE,
    FRONT_MATTER_MAX_CHARS,
    GITATTRIBUTES_FILE,
    GITATTRIBUTES_LINES,
    GITIGNORE_FILE,
    LANG_IGNORES,
    PIPELINE_EXCLUDES,
    PIPELINE_JSON,
    QRUN_PREFIX,
    RUFF_BIN,
    RUFF_FORMAT_ARGS,
    project,
)
from pipeline.configuration.errors import ConfigError
from pipeline.configuration.project_file import FORMAT_KEY, parse
from pipeline.prepare_checks import (
    ci_drift_findings,
    docs_links_missing,
    gates_missing,
    malformed_audit_lines,
    release_problems,
    toolchain_problems,
)
from pipeline.tool_entry import WRONG_SETTINGS_EXIT
from pipeline.util import read_text


def _raw(path):
    """-> the file's text exactly as stored (no newline translation), "" when missing."""
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            return fh.read()
    except FileNotFoundError:
        return ""


def _eol(text):
    """-> the line ending the file already uses (CRLF when it has any, else LF)."""
    return "\r\n" if "\r\n" in text else "\n"


def _norm(line):
    """A .gitignore line without leading and trailing slashes: `node_modules` and `/node_modules/` name the same directory."""
    return line.strip().strip("/")


def _missing(entries, text):
    """-> the ENTRIES the .gitignore-style TEXT lacks: an entry counts as present when a line names the same path (slashes ignored) and as refused when a `!` line negates it (`!/build/` negates `build/`)."""
    lines = [ln.strip() for ln in text.splitlines()]
    seen = {_norm(ln) for ln in lines if not ln.startswith("!")} | {_norm(ln[1:]) for ln in lines if ln.startswith("!")}
    return [e for e in entries if _norm(e) not in seen]


def _append(path, entries, blank_line=False, dry=False):
    """Append the entries that the file lacks; -> the entries added (`dry`: only listed, nothing written). `blank_line`: a blank line separates the block from old text. The file's own line ending is kept, an entry that differs only by slashes counts as present and an entry the file negates (`!entry`) is not added."""
    text = _raw(path)
    eol = _eol(text)
    new = _missing(entries, text)
    if new and not dry:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not text:
            lead = ""
        elif blank_line:
            lead = "" if text.endswith(eol * 2) else (eol if text.endswith(eol) else eol * 2)
        else:
            lead = "" if text.endswith("\n") else eol
        with open(path, "a", encoding="utf-8", newline="") as fh:
            fh.write(lead + eol.join(new) + eol)
    return new


def _entries_in(repo, entries, rel, dry=False):
    """Add entries to the exclude file and the tracked .gitignore of `repo`; -> 'file: entry' strings. `rel` is the repo's path under the root."""
    exclude = gitx.out(repo, "rev-parse", "--git-path", EXCLUDE_FILE)
    exclude = exclude if os.path.isabs(exclude) else os.path.join(repo, exclude)
    added = [os.path.join(rel, ".git", EXCLUDE_FILE) + ": " + e for e in _append(exclude, entries, dry=dry)]
    added += [os.path.join(rel, GITIGNORE_FILE) + ": " + e for e in _append(os.path.join(repo, GITIGNORE_FILE), entries, blank_line=True, dry=dry)]
    return added


def _lang_ignores(repo):
    """-> the .gitignore lines of every language whose marker file (a name or a `*` glob) is in the repo root."""
    found = [e for marks, entries in LANG_IGNORES if any(glob.glob(os.path.join(glob.escape(repo), m)) for m in marks) for e in entries]
    return [e for e in found if not (e.endswith("/") and gitx.try_out(repo, "ls-files", "--", e))]  # a folder the repo tracks is not ignored


def _is_tracked(repo, name):
    return gitx.run(repo, "ls-files", "--error-unmatch", name).returncode == 0


def _docs_text(repo):
    """-> the `## Docs` section text, "" when the repo has no docs folder."""
    docs = str(project(repo).get("docs_dir") or "")
    if not docs or not os.path.isdir(os.path.join(repo, docs)):
        return ""
    return DOCS_SECTION_TEMPLATE.format(heading=DOCS_HEADING, dir=docs.strip("/"))


def _conventions_text(repo):
    """-> the `## Conventions` section text (written after `## Docs`), "" when the repo has no docs folder."""
    docs = str(project(repo).get("docs_dir") or "")
    if not docs or not os.path.isdir(os.path.join(repo, docs)):
        return ""
    return "\n" + CONVENTIONS_SECTION_TEMPLATE.format(heading=CONVENTIONS_HEADING, dir=docs.strip("/"))


def _claude_sections(repo, dry):
    """-> 'file: line' strings for a new CLAUDE.md (`## Docs`, `## Conventions`) and its exclude line; [] unless there is a section to write, no CLAUDE.md, and it is not tracked."""
    path = os.path.join(repo, CLAUDE_FILE)
    text = _docs_text(repo)
    if not text or os.path.lexists(path) or _is_tracked(repo, CLAUDE_FILE):
        return []  # an existing (or tracked) CLAUDE.md is the owner's: `report` names the missing section
    text += _conventions_text(repo)
    added = [f"{CLAUDE_FILE}: {ln}" for ln in text.splitlines() if ln]
    if not dry:
        with open(path, "x", encoding="utf-8") as fh:  # never clobbers a file that appeared meanwhile
            fh.write(text)
    exclude = gitx.out(repo, "rev-parse", "--git-path", EXCLUDE_FILE)
    exclude = exclude if os.path.isabs(exclude) else os.path.join(repo, exclude)
    return added + [os.path.join(".git", EXCLUDE_FILE) + ": " + e for e in _append(exclude, [CLAUDE_FILE], dry=dry)]


def _gitattributes(repo, dry):
    """-> the GITATTRIBUTES_LINES to append to the repo's .gitattributes, the changelog named by the changelog_file setting: none unless the repo has one of their files (`.notes/backlog.md`, the changelog). A path that already has a line (with any attribute) is left as the owner wrote it."""
    lines = [ln.format(changelog=project(repo)["changelog_file"]) for ln in GITATTRIBUTES_LINES]
    if not any(os.path.exists(os.path.join(repo, ln.split()[0])) for ln in lines):
        return []
    path = os.path.join(repo, GITATTRIBUTES_FILE)
    have = {ln.split()[0] for ln in _raw(path).splitlines() if ln.split()}
    return _append(path, [ln for ln in lines if ln.split()[0] not in have], blank_line=True, dry=dry)


def _format_cmd(repo):
    """-> the formatter command the repo has: its dev script's `fmt` case, else the project venv's ruff; None when it has neither."""
    if re.search(DEV_SCRIPT_FMT_CASE, _raw(os.path.join(repo, DEV_SCRIPT)), re.M):
        return QRUN_PREFIX + f"{DEV_SCRIPT} {DEV_SCRIPT_FMT_SUBCOMMAND}"
    if os.path.isfile(os.path.join(repo, RUFF_BIN)):
        return QRUN_PREFIX + f"{RUFF_BIN} {RUFF_FORMAT_ARGS}"
    return None


def _dev_format(repo, dry):
    """-> ['pipeline.json: "format": ...'] when the repo has a formatter and pipeline.json lacks the key; the file is rewritten as JSON with every other key kept. [] when the key is set (even null), the file is not a JSON object, or the repo has no formatter."""
    cmd = _format_cmd(repo)
    if cmd is None:
        return []
    path = os.path.join(repo, PIPELINE_JSON)
    text = _raw(path)
    try:
        settings = parse(text) if text.strip() else {}
    except ValueError:
        return []  # never rewrite a file that does not parse: the owner fixes it
    if not isinstance(settings, dict) or FORMAT_KEY in settings:
        return []
    settings[FORMAT_KEY] = cmd
    if not dry:
        eol = _eol(text)  # json.dumps escapes newlines inside strings, so every "\n" here is a line break
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(json.dumps(settings, indent=2, ensure_ascii=False).replace("\n", eol) + eol)
    return [f"{PIPELINE_JSON}: {json.dumps(FORMAT_KEY)}: {json.dumps(cmd)}"]


def prepare(repo: str, dry_run: bool = False) -> list[str]:
    """-> what was added, or with `dry_run` what would be (empty when everything was in place). RuntimeError when `repo` is no git repo."""
    added = _entries_in(repo, PIPELINE_EXCLUDES, "", dry_run)
    langs = _lang_ignores(repo)
    added += [GITIGNORE_FILE + ": " + e for e in _append(os.path.join(repo, GITIGNORE_FILE), langs, blank_line=True, dry=dry_run)]
    added += _claude_sections(repo, dry_run)
    added += [GITATTRIBUTES_FILE + ": " + e for e in _gitattributes(repo, dry_run)]
    added += _dev_format(repo, dry_run)
    excludes = tuple(project(repo).get("nested_repo_excludes") or ())  # pipeline.json: [] = no entries in nested repos
    if excludes:
        for rel in worktree_base.nested_repos(repo):
            added += _entries_in(os.path.join(repo, rel), excludes, rel, dry_run)
    return added


def report(repo: str) -> list[str]:
    """-> problem lines nothing is written for: malformed audit-tools lines, gate tools missing, no gates, CI commands no gate covers, docs-links tool missing."""
    return (
        malformed_audit_lines(repo)
        + _docs_section_missing(repo)
        + _conventions_section_missing(repo)
        + toolchain_problems(repo)
        + gates_missing(repo)
        + ci_drift_findings(repo)
        + docs_links_missing(repo)
        + release_problems(repo)
    )


def _conventions_section_missing(repo):
    """-> a report line when the repo has a docs folder and an existing CLAUDE.md without a `## Conventions` section (never edited here, like `_docs_section_missing`)."""
    docs = str(project(repo).get("docs_dir") or "")
    text = read_text(os.path.join(repo, CLAUDE_FILE))
    if not docs or not os.path.isdir(os.path.join(repo, docs)) or not text or re.search(r"^" + re.escape(CONVENTIONS_HEADING) + r"\b", text, re.M):
        return []
    return [
        f"{CLAUDE_FILE}: no `{CONVENTIONS_HEADING}` section: add one with the rules of this repo's docs ({docs.strip('/')}/) (this file is not edited here)"
    ]


def _docs_section_missing(repo):
    """-> a report line when the repo has a docs folder and an existing CLAUDE.md without a `## Docs` section (it is never edited here: final-docs needs the section or a `docs:` line)."""
    docs = str(project(repo).get("docs_dir") or "")
    text = read_text(os.path.join(repo, CLAUDE_FILE))
    if not docs or not os.path.isdir(os.path.join(repo, docs)) or not text or re.search(r"^" + re.escape(DOCS_HEADING) + r"\b", text, re.M):
        return []
    return [f"{CLAUDE_FILE}: no `{DOCS_HEADING}` section: add one naming `{docs.strip('/')}/` so final-docs has a target (this file is not edited here)"]


def _unnamed_instructions(repo: str) -> list[str]:
    """-> the tracked documents that look like instructions for an agent and that `instruction_files` does not name: a file agents read by its name, or one
    whose front matter has a name and a description, as agent and skill files have."""
    cfg = project(repo)
    docs = [name for name in gitx.try_text(repo, "ls-files", "-z").split("\0") if name and is_audit_document(cfg, name)]
    return [n for n in docs if os.path.basename(n) in AGENT_FILE_NAMES or re.match(AGENT_FRONT_MATTER_RE, _head(os.path.join(repo, n)))]


def _head(path: str) -> str:
    """-> the front matter block of the file PATH, "" when it has none or cannot be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read(FRONT_MATTER_MAX_CHARS)
    except OSError:
        return ""


def _optional(repo: str) -> list[str]:
    """-> what the project may state and need not: no reason for an exit code."""
    found = _unnamed_instructions(repo)
    if not found:
        return []
    return [
        f"{PIPELINE_JSON}: `instruction_files` may name the files that instruct an agent or a tool, so that the audits judge them as code; these look like "
        f"some: {', '.join(found[:AGENT_FILES_SHOWN])}" + (f" and {len(found) - AGENT_FILES_SHOWN} more" if len(found) > AGENT_FILES_SHOWN else "")
    ]


def _check(repo: str) -> int:
    """Print the planned adds as `missing:` lines, the report lines and the `optional:` ones; write nothing.

    -> 1 when anything is missing or reported, else 0 after printing `ok`."""
    missing = prepare(repo, True)
    problems = report(repo)
    for x in missing:
        print("missing: " + x)
    for line in problems:
        print("report: " + line)
    for line in _optional(repo):
        print("optional: " + line)
    if not missing and not problems:
        print("ok")
    return 1 if missing or problems else 0


def _write(repo: str, dry_run: bool) -> None:
    """Print the planned adds, then write them unless `dry_run`; prints `already prepared` when nothing is planned."""
    planned = prepare(repo, True)  # the list is printed before anything is written
    if planned:
        print(("would add:\n" if dry_run else "will add:\n") + "\n".join("  " + x for x in planned))
    if not dry_run:
        prepare(repo)
        print("added: " + ", ".join(planned) if planned else "already prepared")
    elif not planned:
        print("already prepared")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print what would be added; change nothing")
    mode.add_argument("--check", action="store_true", help="report what is missing and exit 1, or 2 when pipeline.json is wrong; change nothing")
    a = ap.parse_args(argv)
    try:
        if a.check:
            return _check(a.dir)
        _write(a.dir, a.dry_run)
        for line in report(a.dir):
            print("report: " + line)
    except ConfigError as e:
        print(f"prepare-repo: {e}", file=sys.stderr)
        return WRONG_SETTINGS_EXIT
    return 0


if __name__ == "__main__":
    sys.exit(main())
