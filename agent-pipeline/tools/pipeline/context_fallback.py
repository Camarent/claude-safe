"""Haiku plan-context fill: when the local model is down, one headless Haiku session writes the code leads of a request (lp outlines and symbol definitions) into the plan context. Its failure returns "" and the plan runs without the file."""

import os

from haiku import CONTEXT_TAG as CONTEXT_FALLBACK_TAG
from haiku import haiku_answer

from .util import swallowed

CONTEXT_FALLBACK_FILES = 8  # files the request names whose lp outline the fill gets
CONTEXT_FALLBACK_CHARS = 6000  # size cap of the fill's prompt
CONTEXT_FALLBACK_ASK = (
    "The local model is down. From the REQUEST and the lp outlines and symbol definitions below, list the files and symbols the request touches, one line each with why. "
    "Only names that appear in the LP text; say so when unsure. Reply with the list only."
)


def context_fallback(a, c, repo, goal) -> str:
    """plan-context text from one headless Haiku session over the lp outlines and symbol definitions of the request; "" when it fails (the plan runs without the file). Its usage is one metrics row."""
    try:
        from localmodel import plan_context
        from search.leadparts import outline_lines, symbol_lines

        named = [f for f in dict.fromkeys(plan_context.REQUEST_PATH_RE.findall(goal)) if os.path.isfile(os.path.join(repo, f))]
        lp_text = "\n".join([*outline_lines(repo, named[:CONTEXT_FALLBACK_FILES]), *symbol_lines(repo, goal)])
        prompt = f"{CONTEXT_FALLBACK_ASK}\n\nREQUEST:\n{goal}\n\nLP:\n{lp_text}"[:CONTEXT_FALLBACK_CHARS]
        out = haiku_answer(a, c, repo, prompt, tag=CONTEXT_FALLBACK_TAG)
        if not out:
            return ""
        return f"# Code context for this request (Haiku, from lp outlines and symbols: the local model was down; unverified leads)\n\n{out}\n"
    except Exception as ex:  # noqa: BLE001  # KEEP: the fill is optional; logged, the plan runs without the file
        swallowed("plan_run.context_fallback", ex)
        return ""
