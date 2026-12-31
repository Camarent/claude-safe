"""The claim map of a dev report: which test proves each claim (C1, C2, ...) of the task's Done line. Texts and files only: no test runs here and no
language is read, a test name must stand in its file as the dev wrote it."""

import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from .changed_select import argv_selectors, has_test_name, split
from .configuration import MARKER_NODE_SEP, REPO_PATH_SEP
from .configuration.review_ready import (
    CLAIM_FORM,
    CLAIM_LABEL_PATTERN,
    CLAIM_NO_REASONS,
    CLAIM_NO_TEST_PATTERN,
    CLAIM_SHARED_MARK,
    CLAIM_TEST_SEP,
    CLAIMS_COVERED,
    CLAIMS_DEV_NOTE,
    CLAIMS_KEY,
    CLAIMS_NOT_COVERED,
    CLAIMS_REVIEW_NOTE,
)
from .plan_check_task import is_lead_verified
from .plan_files import task_affected_tests
from .task_text import done_block, field
from .util import read_text
from .verdicts import status_block

SHELL_MARKS_PATTERN = r"[;&|()<>]"  # what ends a word of a shell command without a blank
UP_FOLDERS_PATTERN = r"^(?:\.\./)+"  # a file named from a sub folder
CASE_ID_PATTERN = r"\[.*\]$"  # `test_x[case]`
TEST_NAME_SEPS_PATTERN = r"::|[>/]"  # between the parts of a full test name
PLACEHOLDER_PATTERN = r"%[a-zA-Z#%]|\$\{[^}]*\}|\$[\w.]+|\{[^{}]*\}"  # what a runner fills in a title: `%s`, `$name`, `${x}`, `{x}`
QUOTED_RE = re.compile(r"\"([^\"\n]+)\"|'([^'\n]+)'|`([^`\n]+)`")

Answers = Mapping[str, str | list[str]]


@dataclass(frozen=True, slots=True)
class RunCover:
    """What the task's test run covers: the job checkout, the files its change touches (repo paths) and the task file's text."""

    root: str
    changed: Sequence[str]
    task_text: str

    def misses(self, path: str) -> bool:
        """-> True when no run of this task takes the test file PATH: the change leaves it alone, the `Affected tests:` line does not name it, and the Test
        lines name other files. False too when no Test line names a file (a folder, the whole suite): what such a line runs is not known here."""
        if (path in self.changed and has_test_name(path)) or path in task_affected_tests(self.task_text).replace("`", " ").replace(",", " ").split():
            return False
        files = _run_files(self.task_text)
        return bool(files) and not any(path == file or path.endswith(REPO_PATH_SEP + file) for file in files)


def _run_files(task_text: str) -> set[str]:
    """-> the test files the Test lines of TASK_TEXT name, as they name them."""
    names = [name for line in field(task_text, "Test") for name in _selectors(line.strip().strip("`"))]
    return {re.sub(UP_FOLDERS_PATTERN, "", os.path.normpath(name.split(MARKER_NODE_SEP)[0])) for name in names}


def _selectors(command: str) -> list[str]:
    """-> the test-file arguments of COMMAND, those inside a shell string (`bash -c '...'`) too."""
    words = split(re.sub(SHELL_MARKS_PATTERN, " ", command))
    inner = [word for word in words if re.search(r"\s", word)]
    return [name for name in argv_selectors(words) if name not in inner] + [name for word in inner for name in _selectors(word)]


def _claims_in(text: str) -> list[str]:
    """-> the claim labels of TEXT in order; the range `C1-C4` stands for each claim from C1 to C4."""
    out: list[str] = []
    for first, last in re.findall(CLAIM_LABEL_PATTERN, text):
        out += [f"C{n}" for n in range(int(first), int(last) + 1)] if last else [f"C{first}"]
    return out


def labels(task_text: str) -> list[str]:
    """-> the claims of the Done blocks of TASK_TEXT, each once, in order; the lead-verified lines are not the dev's."""
    own = "\n".join(line for line in task_text.splitlines() if not is_lead_verified(line))
    return list(dict.fromkeys(_claims_in("\n".join(done_block(own)))))


def merged(texts: Iterable[str], key: str = CLAIMS_KEY) -> dict[str, str | list[str]]:
    """-> the status block field KEY of the dev reports TEXTS, oldest first; a later answer replaces an earlier one."""
    out: dict[str, str | list[str]] = {}
    for text in texts:
        for name, answer in ((status_block(text) or {}).get(key) or {}).items():
            out.update(dict.fromkeys((_claims_in(name) if key == CLAIMS_KEY else []) or [name], answer))
    return out


def problems(wanted: Sequence[str], answers: Answers, runs: RunCover | None) -> list[str]:
    """-> one message per claim of WANTED that ANSWERS leaves open or answers with a test that is not there. RUNS None: no checkout to look in."""
    missing = [label for label in wanted if not answers.get(label)]
    out = [f"no answer for claim {', '.join(missing)}: the field `{CLAIMS_KEY}` takes {{{CLAIM_FORM}}}"] if missing else []
    given = [(label, answer) for label in wanted for answer in _listed(answers.get(label))]
    return out + [f"claim {label}: {fault}" for label, answer in given if (fault := _fault(answer.strip(), runs))]


def _listed(given: str | list[str] | None) -> list[str]:
    return [given] if isinstance(given, str) else given or []


def _fault(answer: str, runs: RunCover | None) -> str:
    """-> why ANSWER proves no claim, "" when it stands."""
    if none := re.fullmatch(CLAIM_NO_TEST_PATTERN, answer, re.I | re.S):
        return "`no test:` needs its reason" if re.sub(r"\W", "", none[1]).lower() in CLAIM_NO_REASONS else ""
    named, _, name = answer.partition(CLAIM_TEST_SEP)
    path, name = os.path.normpath(named.strip()), name.strip()
    if not (named.strip() and name):
        return f"`{answer}` names no test; write {CLAIM_FORM}"
    return _test_fault(path, name, runs) if runs else ""


def _test_fault(path: str, name: str, runs: RunCover) -> str:
    """-> why the test NAME of the file PATH proves nothing: no such file, no such name in it, or no run that covers it; "" when it stands."""
    full = os.path.join(runs.root, path)
    if os.path.isabs(path) or path.startswith(os.pardir) or not os.path.isfile(full):
        return f"there is no test file {path} in the job checkout"
    if not _holds(read_text(full), name):
        return f'{path} holds no "{name}"; give the test name as the file spells it'
    if runs.misses(path):
        return f"no test run of this task covers {path}: name a test in a file the change touches or a Test line runs, or say `no test: <reason>`"
    return ""


def _holds(text: str, name: str) -> bool:
    """-> True when the test file TEXT holds the test NAME: all of it or its innermost part (`Rows::test_x`, `describe > it`, `TestSum/two_items`), without
    the id of a case. A title with placeholders holds each name made from it."""
    plain = re.sub(CASE_ID_PATTERN, "", name).strip()
    inner = {part for whole in (name, plain) if (part := re.split(TEST_NAME_SEPS_PATTERN, whole)[-1].strip())}
    wanted = {name, plain, *inner, *(part.replace("_", " ") for part in inner)} - {""}
    if any(re.search(rf"(?<!\w){re.escape(want)}(?!\w)", text) for want in wanted):
        return True
    titles = [title for title in (next(filter(None, groups)) for groups in QUOTED_RE.findall(text)) if re.search(PLACEHOLDER_PATTERN, title)]
    return any(re.fullmatch(form, want) for form in filter(None, map(_title_form, titles)) for want in wanted)


def _title_form(title: str) -> str:
    """-> the pattern of the names the test TITLE gives (`adds %i to $b`), "" when it has no word of its own to know it by."""
    own = re.split(PLACEHOLDER_PATTERN, title)
    return ".+".join(map(re.escape, own)) if any(re.search(r"[^\W\d_]{3}", part) for part in own) else ""


def dev_note(task_text: str) -> str:
    """-> the dev brief sentence that asks for the claim map, "" when the Done line has no claims."""
    found = labels(task_text)
    return CLAIMS_DEV_NOTE.format(labels=", ".join(found)) if found else ""


def review_note(task_text: str, answers: Answers) -> str:
    """-> the reviewer brief sentence with the claim map, "" when there is none. A test that stands for several claims is marked, and so is a task whose Test
    lines name no file: then nothing checked that a run covers a test outside the change."""
    given = {label: found for label in labels(task_text) if (found := _listed(answers.get(label)))}
    if not given:
        return ""
    rows = "; ".join(f"{label}: {' and '.join(answer + _shared(label, answer, given) for answer in found)}" for label, found in given.items())
    return CLAIMS_REVIEW_NOTE.format(rows=rows, cover=CLAIMS_COVERED if _run_files(task_text) else CLAIMS_NOT_COVERED)


def _shared(label: str, answer: str, given: Mapping[str, list[str]]) -> str:
    """-> the mark of a test that other claims of GIVEN name too, "" for a test of one claim and for a `no test` answer."""
    others = [other for other, found in given.items() if other != label and answer in found]
    return CLAIM_SHARED_MARK.format(others=", ".join(others)) if others and not re.match(CLAIM_NO_TEST_PATTERN, answer, re.I) else ""
