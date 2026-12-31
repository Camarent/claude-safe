"""The claim map of a dev report: which test proves each claim (C1, C2, ...) of the task's Done line. Texts and files only: no test runs here and no
language is read, a test name must stand in its file as the dev wrote it."""

import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from .changed_select import argv_selectors, has_test_name, split
from .configuration import CHAIN_AND, MARKER_NODE_SEP, REPO_PATH_SEP
from .configuration.review_ready import CLAIM_FORM, CLAIM_LABEL_PATTERN, CLAIM_NO_TEST_PATTERN, CLAIM_TEST_SEP, CLAIMS_DEV_NOTE, CLAIMS_KEY, CLAIMS_REVIEW_NOTE
from .plan_check_task import is_lead_verified
from .plan_files import task_affected_tests
from .task_text import done_block, field
from .util import read_text
from .verdicts import status_block

Answers = Mapping[str, str | list[str]]


@dataclass(frozen=True, slots=True)
class RunCover:
    """What the task's test run covers: the job checkout, the files its change touches (repo paths) and the task file's text."""

    root: str
    changed: Sequence[str]
    task_text: str

    def covers(self, path: str) -> bool:
        """-> True when the driver runs the test file PATH for this task: the change touches it, the `Affected tests:` line or a Test line names it, or a Test
        line names no test file at all (a folder or the whole suite). A line that runs only some tests of the file counts too."""
        if (path in self.changed and has_test_name(path)) or path in task_affected_tests(self.task_text).replace("`", " ").replace(",", " ").split():
            return True
        named = [argv_selectors(part) for line in field(self.task_text, "Test") for part in _parts(line)]
        files = {os.path.normpath(name.split(MARKER_NODE_SEP)[0]) for names in named for name in names}
        return not all(named) or any(path == file or path.endswith(REPO_PATH_SEP + file) for file in files)


def _parts(line: str) -> list[list[str]]:
    """-> the argv of each command of the Test line LINE."""
    parts: list[list[str]] = [[]]
    for word in split(line.strip().strip("`")):
        if word == CHAIN_AND:
            parts.append([])
        else:
            parts[-1].append(word)
    return [part for part in parts if part]


def labels(task_text: str) -> list[str]:
    """-> the claims of the Done blocks of TASK_TEXT, each once, in order; the lead-verified lines are not the dev's."""
    own = "\n".join(line for line in task_text.splitlines() if not is_lead_verified(line))
    return list(dict.fromkeys(re.findall(CLAIM_LABEL_PATTERN, "\n".join(done_block(own)))))


def merged(texts: Iterable[str], key: str = CLAIMS_KEY) -> dict[str, str | list[str]]:
    """-> the status block field KEY of the dev reports TEXTS, oldest first; a later answer replaces an earlier one."""
    out: dict[str, str | list[str]] = {}
    for text in texts:
        out.update((status_block(text) or {}).get(key) or {})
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
        return "" if none[1].strip() else "`no test:` needs its reason"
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
    text = read_text(full)
    if lost := [part for part in name.split(CLAIM_TEST_SEP) if part.strip() not in text and re.sub(r"\[.*\]$", "", part.strip()) not in text]:
        return f'{path} holds no "{lost[0].strip()}"; give the test name as the file spells it'
    if not runs.covers(path):
        return f"no test run of this task covers {path}: name a test in a file the change touches or a Test line runs, or say `no test: <reason>`"
    return ""


def dev_note(task_text: str) -> str:
    """-> the dev brief sentence that asks for the claim map, "" when the Done line has no claims."""
    found = labels(task_text)
    return CLAIMS_DEV_NOTE.format(labels=", ".join(found)) if found else ""


def review_note(task_text: str, answers: Answers) -> str:
    """-> the reviewer brief sentence with the claim map, "" when there is none."""
    rows = [f"{label}: {given if isinstance(given, str) else ' and '.join(given)}" for label in labels(task_text) if (given := answers.get(label))]
    return CLAIMS_REVIEW_NOTE.format(rows="; ".join(rows)) if rows else ""
