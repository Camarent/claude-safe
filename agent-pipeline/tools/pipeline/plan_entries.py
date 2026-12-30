"""Plan checks of a feature made from backlog entries: a research entry gets its facts first, and a Done line of an
entry with a card states what must be true, not how to build it."""

import glob
import os
import re
from dataclasses import dataclass

from .backlog_file import Entry, render_line
from .configuration import PHASES_DIR, TASK_FILE_RE, project
from .configuration.entry_flow import (
    DONE_DESIGN_PREFIX,
    ENTRY_RESEARCH_PREFIX,
    ENTRY_SESSION_KEY,
    ENTRY_SPLIT_PREFIX,
    SUGGESTION_FIELD,
)
from .entry_cards import entries_of_text, feature_of_stage_dir, folder_entries, is_research, probed, read_card
from .plan_check_task import workspace
from .plan_files import task_type
from .plan_rules_gates import transitive_deps
from .task_text import done_block
from .util import read_text

CODE, RESEARCH = "code", "research"
_PATH_RE = re.compile(r"[\w.*-]*/[\w./*-]+|\b[\w*-]+\.[A-Za-z]\w{0,4}\b")  # a path or a file name: a Done line may name files
_OPERATOR_RE = re.compile(r"==|!=|<=|>=|=~|&&|\|\||(?<=\s)[<>](?=\s*[\w\"'])")
_LITERAL = r"(?:[\"'(\[{]|[-.]?\d|(?:true|false|null|none|nil|undefined|nullptr)\b|[A-Z][A-Z0-9_]+\b|\w+[.(_]\w*)"  # right of `=` in code
_VALUE_RE = re.compile(rf"\b[A-Za-z_]\w*\s*:?=\s*(?:{_LITERAL})[\w\"'(\[{{.-]*|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b")  # `name = value` (or `:=`), or a constant's name
_HELPER_RE = re.compile(
    r"\b[A-Za-z_]\w*(?=\(\))|\b_?[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b|\b_[a-z][a-z0-9]*\b|\b[a-z]{2,}(?:[A-Z][a-z0-9]+)+\b"
)  # name(), snake_case, _private, camelCase
_SPAN = r"`(?:(?!==)[^`<>!])+`"  # a backticked text without an operator
_NAMED = r"(?:settings?|options?|flags?|environment variables?|env(?:ironment)? vars?)"
_TEST_STYLE = r"\w*(?:_|(?-i:[a-z](?=[A-Z])))\w+(?!\w|\(\)|[.=])"  # the name of a test in any language: `rejects_empty_input`, `rejectsEmptyInput`
_STATED_RE = re.compile(  # what a Done line must be able to say: the name of a setting, an environment variable or a test, an input, a result the user sees
    rf"\b{_NAMED}\s+(?:named\s+|called\s+)?(?:`\w+`|\w*_\w+)|(?:`\w+`|\b\w*_\w+)\s+{_NAMED}\b|\$\w+"
    rf"|\btests?:?\s+(?:named\s+|called\s+)?{_SPAN}|\b(?:tests?\s+(?:named|called)|test:?)\s+{_TEST_STYLE}|(?:`\w+`|\b{_TEST_STYLE})\s+tests?\b"
    rf"|\binputs?\s+(?:{_SPAN}|\w+=[\w\"']+)|\b(?:given|gives?|returns?|prints?|says?|shows?|reports?|answers?|ends with)\s+{_SPAN}",
    re.I,
)
_TEST_NAME_RE = re.compile(r"_?tests?(?:_|[A-Z])\w*|\w+_tests?", re.ASCII)  # test_x, testX, x_test; another style is written as test `x`
_DESIGN_KINDS = (("the operator", _OPERATOR_RE), ("the constant or value", _VALUE_RE), ("the name", _HELPER_RE))


@dataclass(frozen=True)
class _Stage:
    """What the checks read of one stage: its folder, its feature folder, the project settings, the task rows, and per task its text and its entries."""

    folder: str
    feature: str
    cfg: dict
    ents: list[dict]
    texts: dict[str, str]
    owners: dict[str, list[Entry]]


def _design_tokens(line: str, known: str) -> list[tuple[str, str]]:
    """-> (kind, token) of each design detail in Done LINE that the text KNOWN does not hold. A path, a file name, a test name, and what
    _STATED_RE names are no design detail."""
    text = _STATED_RE.sub(" ", _PATH_RE.sub(" ", line))
    found = []
    for kind, pattern in _DESIGN_KINDS:
        for m in pattern.finditer(text):
            token = m[0].strip()
            if not _TEST_NAME_RE.fullmatch(token) and token not in known:
                found.append((kind, token))
        text = pattern.sub(" ", text)  # one token is one finding: a constant's name is no helper name too
    return found


def done_design_problems(tid: str, text: str, known: str) -> list[str]:
    """-> one `done-design:` error per design detail in the Done lines of task TID. KNOWN: the entry lines, the cards and the
    setting names, which a Done line may quote."""
    return [
        f"{DONE_DESIGN_PREFIX} {tid}: Done names {kind} `{token}`, which is on no card: say what must be true for which input, and move the design idea to a "
        f"`{SUGGESTION_FIELD}:` line; a test is written: test `name`"
        for kind, token in dict.fromkeys(t for line in done_block(text) for t in _design_tokens(line, known))
    ]


def _split_problems(entry: Entry, tasks: list[str], ents: list[dict]) -> list[str]:
    """-> the `entry-split:` warning of ENTRY when two of its code TASKS can run side by side."""
    loose = [(a, b) for i, a in enumerate(tasks) for b in tasks[i + 1 :] if a not in transitive_deps(ents, b) and b not in transitive_deps(ents, a)]
    if not loose:
        return []
    a, b = loose[0]
    return [
        (
            f"{ENTRY_SPLIT_PREFIX} {entry.id} is split over {', '.join(tasks)}, and {a} and {b} can run side by side: make them one task, or chain them with "
            "--depends"
        )
    ]


def _researched_elsewhere(stage: _Stage, entry: Entry) -> bool:
    """-> True when another phase of the feature holds a research task of ENTRY."""
    entries = folder_entries(stage.feature)
    for path in glob.glob(os.path.join(glob.escape(stage.feature), PHASES_DIR, "*", "*.md")):
        if os.path.dirname(path) != stage.folder and re.fullmatch(TASK_FILE_RE, os.path.basename(path)):
            text = read_text(path)
            if task_type(text) == RESEARCH and entry in entries_of_text(entries, text):
                return True
    return False


def _research_problems(entry: Entry, code: list[str], research: list[str], ents: list[dict]) -> list[str]:
    """-> the `entry-research:` errors of a research ENTRY: no research task, or a code task that does not wait for one."""
    if not research:
        return [
            f"{ENTRY_RESEARCH_PREFIX} {entry.id}: its card asks for facts first: add a `Type: research` task for it and let its other tasks depend on that task"
        ]
    return [
        f"{ENTRY_RESEARCH_PREFIX} {tid} designs {entry.id} without its facts: it must depend on {research[0]}"
        for tid in code
        if not transitive_deps(ents, tid) & set(research)
    ]


def _problems_of(entry: Entry, stage: _Stage) -> list[str]:
    """-> the split warning and the research errors of ENTRY."""
    mine = [tid for tid, owned in stage.owners.items() if entry in owned]
    code = [tid for tid in mine if task_type(stage.texts[tid]) == CODE]
    probs = _split_problems(entry, code, stage.ents) if stage.cfg.get(ENTRY_SESSION_KEY) else []
    if code and is_research(read_card(stage.feature, entry.id)) and not _researched_elsewhere(stage, entry):
        probs += _research_problems(entry, code, [tid for tid in mine if task_type(stage.texts[tid]) == RESEARCH], stage.ents)
    return probs


def _done_problems(tid: str, stage: _Stage) -> list[str]:
    """-> the `done-design:` errors of code task TID, when an entry it closes has a card (one that holds spec findings alone is none)."""
    owned = stage.owners[tid]
    cards = [card for e in owned if probed(card := read_card(stage.feature, e.id))]
    if not cards or task_type(stage.texts[tid]) != CODE:
        return []
    return done_design_problems(tid, stage.texts[tid], "\n".join([*stage.cfg, *map(render_line, owned), *cards]))


def entry_problems(d: str, ents: list[dict]) -> list[str]:
    """-> the entry problems of stage folder D with task entries ENTS; [] for a feature that was not made from backlog entries."""
    feature = feature_of_stage_dir(d)
    entries = folder_entries(feature)
    if not entries:
        return []
    texts = {e["id"]: read_text(os.path.join(d, f"{e['id']}.md")) for e in ents}
    owners = {tid: entries_of_text(entries, text) for tid, text in texts.items()}
    stage = _Stage(os.path.abspath(d), feature, project(workspace(d)), ents, texts, owners)
    return [p for entry in entries for p in _problems_of(entry, stage)] + [p for tid in texts for p in _done_problems(tid, stage)]


CARD_RULES = (
    "This request is a set of backlog entries. {folder} holds a card per entry: what a probe saw when it ran the code. Read the cards first; plan from them, "
    "not from a guess.\n"
    "- One entry is one task, unless its files force a split.\n"
    "- Done holds the card's scenarios as input and expected result, plus constraints: the "
    "files, a named setting (write ``setting `name` ``), an input (``input `a=1` ``), a test (``test `name` ``), a result the user sees (``prints `x` ``), "
    "`no permission widened`. "
    "This rule wins over the general one that a Done line names symbols: no operators, constant values or helper names that are "
    "not on the card, and no mutation. A design idea goes to a `{suggestion}:` line; the dev may choose another one.\n"
    "- A card with the line `{research}`: a `Type: research` task for the entry comes first, and its other tasks depend on it.\n"
    "- A card line marked {unchecked} is a guess: keep it out of Done, or let the task check it.\n"
)
