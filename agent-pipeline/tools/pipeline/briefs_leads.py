"""Code places for the briefs. The code map of a first dev brief: the definitions of its predicted files and of the names its task text marks. The leads of a
fix-plan or audit brief and of `cs-orch leads`: a code search on free text, the code slices it points at, their related docs and tests."""

import hashlib
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path

from .configuration import (
    ENV_NO_LEADS,
    LEAD_SLICE_CHARS,
    LOCAL_FIND_TIMEOUT_S,
    WORK_DIR,
)
from .configuration.handoff import CODE_MAP_CHARS, CODE_MAP_FILE_NAMES, CODE_MAP_HEAD, CODE_MAP_MARKED_NAMES
from .context_fallback import context_fallback
from .ctx import Ctx
from .plan_files import paths_in
from .run import Run
from .util import TOOLS, run_py, swallowed, work_path, write_text


def extra_leads(d, text) -> str:
    """Exact, no-model parts for a brief: where the names marked with backticks are defined, and the outline of each file under Predicted paths. "" when lp has nothing."""
    try:
        sys.path.insert(0, TOOLS)
        from search.leadparts import outline_lines, symbol_lines

        parts = symbol_lines(d, text, 6) + outline_lines(d, paths_in(text)[:4], 12)
        return "\n" + "\n".join(parts)[:1500] if parts else ""
    except Exception as ex:  # noqa: BLE001  # KEEP: best-effort lead text; swallowed() logs it and the brief goes on without leads
        swallowed("steps.extra_leads", ex)
        return ""


def code_map(d, text) -> str:
    """-> the brief text with the definitions of every predicted file of task TEXT and the place of each name it marks with backticks, as far as it fits;
    no model and no free-text search. "" when there is none. Never raises."""
    if os.environ.get(ENV_NO_LEADS):  # tests
        return ""
    try:
        sys.path.insert(0, TOOLS)
        from search.leadparts import definition_lines, outline_lines

        rows = definition_lines(d, text, CODE_MAP_MARKED_NAMES) + outline_lines(d, paths_in(text), CODE_MAP_FILE_NAMES, values=True)
    except Exception as ex:  # noqa: BLE001  # KEEP: best-effort map; swallowed() logs it and the brief goes on without it
        swallowed("steps.code_map", ex)
        return ""
    kept: list[str] = []
    for row in rows:
        if sum(map(len, kept)) + len(row) <= CODE_MAP_CHARS:
            kept.append(row)
    return "\n".join(["", CODE_MAP_HEAD, *kept, ""]) if kept else ""


LEAD_RE = re.compile(r"^\s*(\S+?):(\d+)(?:-(\d+))?(?=\s|$)")


def lead_lines(root, path, start, end, cap) -> list | None:
    """Numbered source lines START..END (capped) of `path` under `root`; None when not a file inside root."""
    full = os.path.realpath(os.path.join(root, path))
    if os.path.commonpath([root, full]) != root or not os.path.isfile(full):
        return None
    lines = Path(full).read_text(encoding="utf-8", errors="replace").splitlines()
    hi = min(end, start + cap - 1, len(lines))
    if start < 1 or start > hi:
        return None
    return [f"{n}: {lines[n - 1]}" for n in range(start, hi + 1)]


def unique_leads(leads_text) -> Iterator[tuple[str, int, int]]:
    """-> (path, start, end) of each `path:START-END` lead, in order, without repeats or reversed ranges."""
    seen: set = set()
    for line in leads_text.splitlines():
        m = LEAD_RE.match(line)
        if not m:
            continue
        path, start = m.group(1), int(m.group(2))
        end = int(m.group(3) or start)
        if end < start or (path, start, end) in seen:
            continue
        seen.add((path, start, end))
        yield path, start, end


def lead_body(root, path, start, end, cap) -> list | None:
    """The code lines of one lead, or None when the file cannot be read."""
    try:
        return lead_lines(root, path, start, end, cap)
    except (OSError, ValueError):
        return None


def fit_block(block, out, max_chars) -> tuple:
    """-> (the block cut to the room left after `out`, or None when no room; True when the block was cut)."""
    room = max_chars - len("\n".join(out)) - (1 if out else 0)
    if room <= 0:
        return None, True
    if len(block) <= room:
        return block, False
    cut = block[:room].rsplit("\n", 1)[0]
    return (cut, True) if "\n" in cut else (None, True)


def lead_slices(d, leads_text, max_slices=4, cap=40, max_chars=LEAD_SLICE_CHARS) -> str:
    """Real code lines under the `path:START-END` leads. Read fresh on every call (no cache). "" when nothing. Never raises."""
    try:
        root = os.path.realpath(d)
        out: list = []
        for path, start, end in unique_leads(leads_text):
            if len(out) >= max_slices:
                break
            body = lead_body(root, path, start, end, cap)
            if not body:
                continue
            block, cut = fit_block("\n".join([f"{path}:{start}-{end}", *body]), out, max_chars)
            if block is not None:
                out.append(block)
            if cut:
                break
        return "\n".join(out)
    except Exception as ex:  # noqa: BLE001  # KEEP: best-effort lead slices; swallowed() logs it and the brief goes on without them
        swallowed("steps.lead_slices", ex)
        return ""


def led_files(root, leads_text, text) -> list[str]:
    """The existing files the leads and the task text name, first six, without repeats."""
    led = [m[1] for m in (LEAD_RE.match(line) for line in leads_text.splitlines()) if m]
    cands = [*led, *paths_in(text)[:4]]
    files: list[str] = []
    for p in cands:
        if p not in files and os.path.isfile(os.path.join(root, p)):
            files.append(p)
    return files[:6]


def related_files(d, leads_text, text) -> str:
    """One line naming the docs and tests of the led files (names only, no model). "" when none. Never raises."""
    try:
        sys.path.insert(0, TOOLS)
        from search.leads_docs import with_docs, with_tests

        root = os.path.realpath(d)
        files = led_files(root, leads_text, text)
        if not files:
            return ""
        extra = [p for p in with_tests(root, with_docs(root, files)) if p not in files][:8]
        if not extra:
            return ""
        return f" Related docs and tests of these files (names only; open only if needed): {', '.join(extra)}.\n"
    except Exception as ex:  # noqa: BLE001  # KEEP: best-effort related-docs line; swallowed() logs it and the brief goes on without it
        swallowed("steps.related_files", ex)
        return ""


def drop_stale_leads(cache, stamp, digest) -> None:
    """Delete the cached leads and their -rel file when the stamp holds another text digest."""
    if os.path.exists(cache) and os.path.exists(stamp) and Path(stamp).read_text(encoding="utf-8").strip() != digest:
        # the text changed (a retry edited task-N.md): the cached leads are for the old text
        for stale in (cache, f"{cache[: -len('.md')]}-rel.md"):
            if os.path.exists(stale):
                os.remove(stale)


def search_leads(d, text, fallback=None) -> str:
    """Output of `local.py find` on TEXT (first 300 chars, 1500 kept) plus extra leads; empty when the search fails. When the local search itself raises (model down) and FALLBACK is given, FALLBACK(text) (one metered Haiku session) answers instead."""
    try:
        q = " ".join(text.split())[:300]
        r = run_py("search/local.py", "find", q, cwd=d, timeout=LOCAL_FIND_TIMEOUT_S)
        out = r.stdout.strip()[:1500] if r.returncode == 0 else ""
    except Exception as ex:  # noqa: BLE001  # KEEP: the local model down falls back to one metered Haiku session; any other failure leaves the leads without it
        swallowed("steps.leads_for", ex)
        out = fallback(text) if fallback is not None else ""
    return (out + extra_leads(d, text)).strip()


def leads_for(a, key, text) -> str:
    """Mandatory first code search: local.py find on `text`, cached in .work/<stage>/leads/leads-<key>.md and put in the brief. Never blocks."""
    if os.environ.get(ENV_NO_LEADS):  # tests
        return ""
    d = getattr(a, "dir", ".")
    cache = work_path(os.path.join(d, WORK_DIR, a.stage), f"leads-{key}.md", create=True)
    stamp = work_path(os.path.join(d, WORK_DIR, a.stage), f"leads-{key}.hash", create=True)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    drop_stale_leads(cache, stamp, digest)
    if os.path.exists(cache):
        out = Path(cache).read_text(encoding="utf-8").strip()
    else:
        out = search_leads(
            d,
            text,
            fallback=lambda t: context_fallback(a, Ctx(Run(stage=a.stage, dir=d, session=getattr(a, "session", None))), d, t),
        )
        if out:  # an empty result (search failed, model down) is not cached: the next call searches again
            write_text(cache, out)
            write_text(stamp, digest)
    if not out or "IDK" in out[:20]:
        return ""
    text_out = f" Code leads from `local.py find` (start here, then read only what you need):\n{out}\n"
    slices = lead_slices(d, out)
    if slices:
        text_out += f" Code of the leads (read it here, open the file only for more):\n{slices}\n"
    rel_cache = work_path(os.path.join(d, WORK_DIR, a.stage), f"leads-{key}-rel.md", create=True)
    if os.path.exists(rel_cache):
        rel = Path(rel_cache).read_text(encoding="utf-8").strip()
    else:
        rel = related_files(d, out, text).strip()
        if rel:  # no empty files: a missing -rel file reads as empty, so an empty result is not written
            write_text(rel_cache, rel)
    if rel:
        text_out += f" {rel}\n"
    return text_out


PATTERN_RE = re.compile(r"(?m)^Pattern:[ \t]*([^\s,:]+)")
