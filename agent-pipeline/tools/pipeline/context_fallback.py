"""Haiku plan-context fill: when the local model is down, one headless Haiku session writes the code leads of a request (lp find hits, lp outlines and symbol definitions) into the plan context. Its failure returns "" and the plan runs without the file."""

import os

from haiku import CONTEXT_TAG as CONTEXT_FALLBACK_TAG
from haiku import haiku_answer

from .configuration import CONTEXT_FALLBACK_CHARS, CONTEXT_FALLBACK_FILES, CONTEXT_FALLBACK_FIND_CHARS, CONTEXT_FALLBACK_FIND_S
from .prompt_move import is_prompt_note_path
from .util import swallowed

CONTEXT_FALLBACK_ASK = (
    "The local model is down. From the REQUEST and the lp outlines and symbol definitions below, list the files and symbols the request touches, one line each with why. "
    "Only names that appear in the LP text; say so when unsure. Reply with the list only."
)


def _find_hits(repo, goal):
    """-> (`lp find` hit lines for the request, the files those lines name, each once). ([], []) when the search fails: the named files still go in."""
    from codenames import hit_file
    from search.lpcall import lp

    try:
        found = [
            x
            for x in lp(repo, "find", " ".join(goal.split())[:CONTEXT_FALLBACK_FIND_CHARS], t=CONTEXT_FALLBACK_FIND_S).splitlines()
            if x.strip() and not is_prompt_note_path(hit_file(x))
        ]
    except Exception as ex:  # noqa: BLE001  # KEEP: the search is optional; logged, the named files still go in
        swallowed("plan_run.context_fallback.find", ex)
        return [], []
    return found, list(dict.fromkeys(f for f in (hit_file(x) for x in found) if f))


def _prompt(goal, lp_text):
    """The fill prompt: the ask, the request (at most a third of the cap), then the LP text in the rest of the cap, so a long request never cuts the LP text out."""
    head = f"{CONTEXT_FALLBACK_ASK}\n\nREQUEST:\n"
    req = goal[: CONTEXT_FALLBACK_CHARS // 3]
    mid = "\n\nLP:\n"
    return head + req + mid + lp_text[: max(0, CONTEXT_FALLBACK_CHARS - len(head) - len(req) - len(mid))]


def context_fallback(a, c, repo, goal) -> str:
    """plan-context text from one headless Haiku session over the lp leads of the request; "" when it fails (the plan runs without the file). Its usage is one metrics row."""
    try:
        from localmodel import plan_context
        from search.leadparts import outline_lines, symbol_lines

        named = [f for f in dict.fromkeys(plan_context.REQUEST_PATH_RE.findall(goal)) if os.path.isfile(os.path.join(repo, f)) and not is_prompt_note_path(f)]
        found, hit_files = _find_hits(repo, goal)
        files = [*named[:CONTEXT_FALLBACK_FILES], *[f for f in hit_files if f not in named][:CONTEXT_FALLBACK_FILES]]
        lp_text = "\n".join([*found, *outline_lines(repo, files), *symbol_lines(repo, goal)])
        out = haiku_answer(a, c, repo, _prompt(goal, lp_text), tag=CONTEXT_FALLBACK_TAG)
        if not out:
            return ""
        return f"# Code context for this request (Haiku, from lp find, outlines and symbols: the local model was down; unverified leads)\n\n{out}\n"
    except Exception as ex:  # noqa: BLE001  # KEEP: the fill is optional; logged, the plan runs without the file
        swallowed("plan_run.context_fallback", ex)
        return ""
