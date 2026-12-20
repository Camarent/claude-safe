"""plan_check rule: a Goal, Done or Scope line that says a check symbol is hooked, called, wired or invoked in a named pipeline file must match a call of that symbol in that file. Otherwise the claim is false: `hook-site:` warning, naming the pipeline files that do call the symbol (the later-clear-23 task-9 SPEC-CONFLICT case)."""

import os
import re

from . import task_text
from .configuration import HOOK_SITE_CLAIM_RE, HOOK_SITE_FIELDS, HOOK_SITE_PREFIX, HOOK_SITE_SUBDIR, TOOLS_DIR
from .util import read_text


def _pipeline_texts(root) -> dict[str, str]:
    """-> {rel: text} for every .py file under ROOT; REL is the path below ROOT. `__pycache__` folders are skipped."""
    out: dict[str, str] = {}
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != "__pycache__"]
        for f in files:
            if f.endswith(".py"):
                full = os.path.join(dirpath, f)
                out[os.path.relpath(full, root)] = read_text(full)
    return out


def _calls(text, sym) -> bool:
    """-> True when TEXT calls SYM. A `def SYM(` line is the definition, not a call."""
    return re.search(rf"(?<!def )\b{re.escape(sym)}\(", text) is not None


def _claims(text) -> set[tuple[str, str]]:
    """-> the (symbol, file) pairs that the Goal, Done and Scope lines of task TEXT claim as hook sites."""
    return {(m["sym"], m["file"]) for field in HOOK_SITE_FIELDS for line in task_text.field(text, field) for m in re.finditer(HOOK_SITE_CLAIM_RE, line)}


def check_hook_site(d, tid, root=None) -> list[str]:
    """`hook-site:` warnings for task TID: each claimed (symbol, file) whose matching pipeline file never calls the symbol. ROOT defaults to the pipeline folder of the tools."""
    claims = sorted(_claims(read_text(os.path.join(d, tid + ".md"))))
    if not claims:
        return []  # no claim: skip the pipeline read
    texts = _pipeline_texts(os.path.join(TOOLS_DIR, HOOK_SITE_SUBDIR) if root is None else root)
    probs: list[str] = []
    for sym, name in claims:
        for rel in sorted(r for r in texts if r == name or r.endswith("/" + name)):
            if _calls(texts[rel], sym):
                continue
            callers = [r for r in sorted(texts) if _calls(texts[r], sym)]
            probs.append(
                f"{HOOK_SITE_PREFIX} {tid}: claims {sym} is hooked in {rel}, which never calls it; "
                f"pipeline files that call {sym}: {', '.join(callers) or 'none'}"
            )
    return probs
