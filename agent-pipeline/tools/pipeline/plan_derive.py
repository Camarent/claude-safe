"""Derived task fields of `cs-plan task`: the Predicted paths and the `Affected tests:` value, computed by script from the task's own arguments.

The files a task names are taken from --paths, --also, --outputs, and the words of --done and --test that name a file. A word names a file when it is a tracked path, the one tracked file with that basename, or an untracked path with a slash and a file extension that git does not ignore. Only test files (`test_*`) count in --test.
"""

import os
import re

from . import gitx, plan_affected_set, plan_marks
from . import plan_files as pf
from .configuration import is_ui_path
from .plan_check_repo import tracked_files
from .plan_covers import covers_text

PUNCT = "`'\"()[],;:"  # wrapped around a file name in prose and in a command
EXT_RE = re.compile(r"\.[A-Za-z0-9]+$")
TEST_PREFIX = "test_"  # a file that counts as a test in --test


def _words(text) -> list[str]:
    """The whitespace words of TEXT, with the punctuation around them removed."""
    return [w.split("::")[0].strip(PUNCT).rstrip(".") for w in str(text or "").split()]


def _tracked(repo) -> list[str]:
    return [path for _, path in tracked_files(repo) or []]


def _resolve(words, tracked, repo) -> list[str]:
    """-> the paths WORDS name, in order: a tracked path, the one tracked file with a basename, or an untracked path with a slash and an extension that git does not ignore. A basename of two tracked files is a PlanError."""
    found, untracked = [], []
    for w in words:
        if not w or w.startswith(("/", f"{pf.WORK_DIR}/")) or "://" in w:
            continue  # absolute paths, URL routes and work-folder paths never count
        if w in tracked:
            found.append(w)
        elif "/" not in w:
            hits = [p for p in tracked if os.path.basename(p) == w]
            if len(hits) > 1:
                raise pf.PlanError(f"{w} names {len(hits)} tracked files ({', '.join(hits)}): write the path")
            found.extend(hits)
        elif EXT_RE.search(w):
            untracked.append(w)
    ignored = set(gitx.ignored(repo, untracked))
    return found + [w for w in untracked if w not in ignored]


def task_paths(a, repo) -> list[str]:
    """-> the Predicted paths of task A in repo REPO: --paths, --also, --outputs, then the files --done and --test name, each once. A PlanError when there are none."""
    tracked = _tracked(repo)
    given = [*pf.csv(a.paths), *pf.csv(a.also), *pf.csv(a.outputs)]
    named = _resolve(_words(a.done), tracked, repo)
    named += [p for p in _resolve(_words(a.test), tracked, repo) if os.path.basename(p).startswith(TEST_PREFIX)]
    out = plan_marks.dedup_marked([*given, *named])
    if not out:
        raise pf.PlanError("the task names no file: give --paths or --also, or name a file in --done or --test")
    return out


def _field_values(txt, head) -> list[str]:
    """-> the text after HEAD on each line of TXT that starts with HEAD (before any ADDENDUM: a retry note is never a field)."""
    return re.findall(rf"(?m)^{re.escape(head)}(.*)$", txt.split("## ADDENDUM")[0])


def text_paths(txt, repo) -> list[str]:
    """-> the paths the task file text TXT names: its Also and Outputs lines, the files its Done line names and the test files of its Test lines, each once (the same rule as task_paths)."""
    tracked = _tracked(repo)
    given = [p for line in (*_field_values(txt, "Also: "), *_field_values(txt, "Outputs: ")) for p in pf.csv(line)]
    named = _resolve(_words("".join(_field_values(txt, "Done: "))), tracked, repo)
    for line in _field_values(txt, "Test: "):
        named += [p for p in _resolve(_words(line), tracked, repo) if os.path.basename(p).startswith(TEST_PREFIX)]
    return plan_marks.dedup_marked([*given, *named])


def recomputed_paths(old, new, repo) -> list[str]:
    """-> the Predicted paths after an edit: the paths the new text NEW names, then the old Predicted paths the old text OLD did not name (hand-given), each once. A path the old text marked `(rows)` or `(mass)` keeps the mark while the text still names it. A PlanError when there are none."""
    named_new = text_paths(new, repo)
    new_set = {plan_marks.split_mark(p)[0] for p in named_new}
    named_old = {plan_marks.split_mark(p)[0] for p in text_paths(old, repo)}
    kept = [m for m in pf.predicted_items(old) if plan_marks.split_mark(m)[0] in new_set or plan_marks.split_mark(m)[0] not in named_old]
    out = plan_marks.dedup_marked([*named_new, *kept])
    if not out:
        raise pf.PlanError("the task names no file: name a file in --done or --test, or give --field paths")
    return out


def recomputed_affected(old, paths, repo) -> str:
    """-> the Affected tests value after an edit that gives PATHS: the entries the old text gave by hand (those its old Predicted paths did not compute), then the computed tests of PATHS."""
    old_paths = pf.paths_in(old)
    computed = set(pf.csv(plan_affected_set.with_computed("none", repo, old_paths)))
    value = next(iter(pf.AFFECTED_RE.findall(old)), "")
    hand = [w for w in pf.csv(value) if w.lower().rstrip(".") != "none" and w not in computed]
    return plan_affected_set.with_computed(",".join(hand) or "none", repo, paths)


def affected_value(a, paths) -> str:
    """The `Affected tests:` value: the --affected entries (`none` adds nothing), then every test file that imports PATHS (expected_tests) not already listed by path or bare name; `none` when both are empty."""
    return plan_affected_set.with_computed(a.affected, a.dir, paths)


def render_task(e, a, paths, cfg=None, new_form=False) -> str:
    """-> the text of task-N.md: the header lines, the Predicted paths (PATHS, derived), the Affected tests line, and the reply line written by script.
    A new-form stage (`new_form`) gets no Wave line: its order is the depends."""
    wave = "" if new_form else f"Wave: W{e['wave']}\n"
    cmd = pf.with_qrun(a.test)
    ui = "yes" if any(is_ui_path(p, cfg) for p in paths) else "no"  # the UI line agrees with the Predicted paths (plan_check_publish.ui_flag_problems)
    pat = a.pattern or (paths[0] + ":1" if paths else "")
    aff = f"Affected tests: {a.affected}\n" if getattr(a, "affected", "") else ""
    also = f"Also: {a.also}\n" if getattr(a, "also", "") else ""  # the files the task names nowhere else (cs-plan task --also)
    kind = f"Type: {a.type}\n" if getattr(a, "type", "") else ""  # headers only when given: an absent Type: reads as `code`
    outs = f"Outputs: {a.outputs}\n" if getattr(a, "outputs", "") else ""
    ins = f"Inputs: {a.inputs}\n" if getattr(a, "inputs", "") else ""
    modes = "".join(pf.mode_line(m)[1] + "\n" for m in getattr(a, "mode", None) or [])  # one Mode line per --mode value; none when absent
    return (
        f"# {e['id']}: {e['title']}\nUI: {ui}\n{wave}{pf.depends_line(e.get('depends', []))}{kind}{outs}{ins}{modes}\n"  # no Goal line: it would repeat the title
        f"Predicted paths: {', '.join(paths)}\n{also}{covers_text(getattr(a, 'covers', ''))}Pattern: {pat}\n{aff}\n"
        f"Test: {cmd}\nDone: {a.done}\nturns <= {a.turns}\nReply in 3 lines: files changed, test result, ESCALATE.\n"
    )
