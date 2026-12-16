"""Plan check done contract (warnings, mounted from check_stage): `dep-contract:` a Done cites a file that a dependency predicts but does not create yet, with a symbol the dependency's Goal and Done never name; `lead-claim:` a Done claims a step only the lead can make; `report-fix-size:` a code task's Done names more screenshot files or Major rows than the limits. Reads only the Goal, Done and Type fields of each task file; the cite check (plan_check_task.check_cite_exists) is unchanged."""

import os
import re

from .cite_check import cites
from .configuration import (
    CITE_BACKTICK_FILE_RE,
    CITE_SYMBOL_BEFORE_RE,
    CODE_SPAN_RE,
    DEP_CONTRACT_PREFIX,
    LEAD_CLAIM_PREFIX,
    LEAD_CLAIM_RE,
    MAJOR_ROW_LIMIT,
    MAJOR_ROW_RE,
    REPORT_FIX_SIZE_PREFIX,
    SCREENSHOT_FILE_LIMIT,
    SCREENSHOT_FILE_RE,
)
from .plan_check_task import _in_tree, is_lead_verified
from .plan_files import paths_in, task_type
from .plan_rules_gates import _transitive_deps
from .task_text import lines
from .util import read_text

_LEAD_RE = re.compile(LEAD_CLAIM_RE)
_CODE_SPAN_RE = re.compile(CODE_SPAN_RE)
_SCREENSHOT_RE = re.compile(SCREENSHOT_FILE_RE)
_MAJOR_RE = re.compile(MAJOR_ROW_RE)


def _done_values(text) -> list[str]:
    """-> the value of each Done line of TEXT, in file order."""
    return [value for _, value in lines(text, "Done")]


def _cite_targets(value) -> list[tuple[str, str]]:
    """-> (path, text before the cite) of each `path:line` cite and each backticked file of one Done VALUE."""
    found = [(path, before) for path, _, _, before in cites(value)]
    found += [(m[1], value[: m.start()]) for m in CITE_BACKTICK_FILE_RE.finditer(value)]
    return found


def _names_symbol(text, symbol) -> bool:
    """True when SYMBOL is a whole word of the Goal or Done text of a task file TEXT."""
    body = " ".join(value for _, value in lines(text, "Goal", "Done"))
    return re.search(rf"\b{re.escape(symbol)}\b", body) is not None


def dep_contract_problems(d, ents, repo) -> list[str]:
    """-> one `dep-contract:` warning per Done cite of a file that is not in REPO, that a dependency of the task (transitive) predicts, when a symbol named just before the cite is in no such dependency's Goal or Done. A file no dependency predicts is the cite check's job."""
    texts = {e["id"]: read_text(os.path.join(d, e["id"] + ".md")) for e in ents}
    predicted = {tid: set(paths_in(text)) for tid, text in texts.items()}
    probs = []
    for e in ents:
        tid = e["id"]
        deps = [x for x in _transitive_deps(ents, tid) if x in texts]
        for value in _done_values(texts[tid]):
            for path, before in _cite_targets(value):
                named = CITE_SYMBOL_BEFORE_RE.search(before)
                if not named or _in_tree(repo, path):
                    continue
                owners = [x for x in deps if path in predicted[x]]
                if not owners or any(_names_symbol(texts[x], named[1]) for x in owners):
                    continue
                probs.append(
                    f"{DEP_CONTRACT_PREFIX} {tid} Done cites {path} and `{named[1]}`: {', '.join(owners)} creates {path}, but its Goal and Done never name `{named[1]}`"
                )
    return probs


def lead_claim_problems(d, ents) -> list[str]:
    """-> one `lead-claim:` warning per Done line that claims a step only the lead can make (LEAD_CLAIM_RE, outside code spans) and carries no lead-verified mark."""
    probs = []
    for e in ents:
        for value in _done_values(read_text(os.path.join(d, e["id"] + ".md"))):
            if is_lead_verified(f"Done: {value}"):
                continue
            hit = _LEAD_RE.search(_CODE_SPAN_RE.sub(" ", value))
            if hit:
                probs.append(
                    f"{LEAD_CLAIM_PREFIX} {e['id']} Done claims `{hit[0]}`, a step only the lead can make: mark the line lead-verified or name a check the dev runs"
                )
    return probs


def report_fix_size_problems(d, ents) -> list[str]:
    """-> one `report-fix-size:` warning per code task whose Done names more distinct screenshot files than SCREENSHOT_FILE_LIMIT or more Major rows than MAJOR_ROW_LIMIT. Other task types are not checked."""
    probs = []
    for e in ents:
        text = read_text(os.path.join(d, e["id"] + ".md"))
        if task_type(text) != "code":
            continue
        done = " ".join(_done_values(text))
        shots = {m[0].lower() for m in _SCREENSHOT_RE.finditer(done)}
        majors = len(_MAJOR_RE.findall(done))
        reasons = []
        if len(shots) > SCREENSHOT_FILE_LIMIT:
            reasons.append(f"{len(shots)} screenshot files (limit {SCREENSHOT_FILE_LIMIT})")
        if majors > MAJOR_ROW_LIMIT:
            reasons.append(f"{majors} Major rows (limit {MAJOR_ROW_LIMIT})")
        if reasons:
            probs.append(f"{REPORT_FIX_SIZE_PREFIX} {e['id']} Done names {' and '.join(reasons)}: split the fix or cut the named rows")
    return probs


def done_contract_problems(d, ents, repo) -> list[str]:
    """-> the three done-contract warnings of stage D's entries ENTS (dep-contract, lead-claim, report-fix-size)."""
    return dep_contract_problems(d, ents, repo) + lead_claim_problems(d, ents) + report_fix_size_problems(d, ents)
