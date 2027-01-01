"""The answer pack of `lp find` for a text of the pipeline: a feature request, a phase goal, the reports of an audit. No model and no tokens."""

import os
import time

from search.lpcall import lp

from .configuration import SEARCH_TEXT_CHARS, SEARCH_TIMEOUT_S
from .util import swallowed

PACK_HEAD = (
    "## where this request points in the code (lp find, by script, best first; on past features such a list named about 40 % of the files the plan ended with, "
    "and about one listed file in three was right: search each part of the request yourself too)"
)


def code_pack(repo, text, *options) -> str:
    """The definitions, files, tests and docs of REPO that fit TEXT, as `lp find OPTIONS` prints them; "" when it finds nothing, cannot run
    or takes longer than SEARCH_TIMEOUT_S. Never raises."""
    try:
        question = text[:SEARCH_TEXT_CHARS].lstrip("-@ \n")  # a leading - or @ would read as an option or a file
        return lp(repo, "find", question, "--no-model", *options, t=SEARCH_TIMEOUT_S).strip()
    except Exception as ex:  # noqa: BLE001  # KEEP: a search aid of any failure never stops the plan or the brief that asked for it
        swallowed("code_pack", ex)
        return ""


def pack_or_reason(repo, text) -> list[str]:
    """The section of `pack_section`, else one line that says why there is none."""
    began = time.monotonic()
    found = pack_section(repo, text)
    if found:
        return found
    ended = time.monotonic() - began >= SEARCH_TIMEOUT_S
    why = f"was ended after {SEARCH_TIMEOUT_S} s without an answer" if ended else "gave nothing"
    return ["", f"(`lp find` {why} for {os.path.basename(repo)}: ask it yourself, one point at a time)"]


def pack_section(repo, text) -> list[str]:
    """The pack under its heading, as lines of a context file; [] when there is none."""
    found = code_pack(repo, text)
    return ["", PACK_HEAD, *found.splitlines()] if found else []
