"""plan_context's local-model naming: the files the model names per request section, and their cache (split from plan_context, task-17).

sections, naming_key and the batch and section namers ask the local model; model_files is the entry point plan_context uses. Callers import every name from localmodel.plan_context_parts.
"""

import fnmatch
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from pipeline import gitx
from pipeline.configuration import CONTEXT_SECTION_MIN_WORDS
from pipeline.prompt_move import is_prompt_note_path
from pipeline.util import swallowed
from search.strata import strata_model


def sections(text):
    """Lines of at least CONTEXT_SECTION_MIN_WORDS words; the whole text when there are none."""
    return [line.strip() for line in text.splitlines() if len(line.split()) >= CONTEXT_SECTION_MIN_WORDS] or [text.strip()]


NAMING_HEAD = "Files of a repo:\n"
NAMING_ASK = (
    "\n\nA planner must write a task plan for this goal and will NOT explore the code. Name up to {n} EXISTING files from the list above that he must read "
    'or that will change (code, config, tests, contracts, locks, data schemas). ONE json object only: {{"files": ["path", ...]}}\n\nGOAL:\n'
)


def naming_key(listing_hash, cfg, part):
    """Cache key of one naming answer: everything that can change it (local model id, prompt text, list size, file list, the request line)."""
    ident = "|".join([strata_model(), NAMING_HEAD, NAMING_ASK, str(cfg["per_section"]), listing_hash, part])
    return hashlib.sha1(ident.encode(), usedforsecurity=False).hexdigest()


BATCH_ASK = (
    "\n\nA planner must write a task plan for the numbered request lines below and will NOT explore the code. Name up to {n} EXISTING files from the list above "
    "that he must read or that will change (code, config, tests, contracts, locks, data schemas). Order them by importance for the whole request, most important first. "
    'For each file give the numbers of the request lines it serves. If this repo has nothing to do with the request lines, answer {{"files": []}}. ONE json object only: {{"files": [{{"path": "path", "lines": [1, 2]}}, ...]}}\n\nREQUEST LINES:\n'
)


BATCH_THINKING = True  # False: the batch naming call sends thinking disabled


def _name_batch(strata, fs, cfg, parts):
    """[(path, [line numbers])] most important first, from ONE model call over all request lines; None when the answer holds no usable json."""
    body = "\n".join(f"{i}. {p[:600]}" for i, p in enumerate(parts, 1))
    ans = strata.strata_call(
        NAMING_HEAD + "\n".join(fs) + BATCH_ASK.format(n=min(cfg["per_section"] * 2, 60)) + body[:12000], max_tokens=16000, thinking=BATCH_THINKING
    )
    try:
        items = json.JSONDecoder().raw_decode(ans[ans.index("{") :])[0].get("files", [])
        return [(i["path"], [n for n in i.get("lines", []) if isinstance(n, int)]) for i in items if isinstance(i, dict) and isinstance(i.get("path"), str)]
    except (ValueError, AttributeError, TypeError):  # KEEP: no usable json is the documented None answer
        return None


def listed_files(root, cfg):
    """Files of the repo the naming step may offer (git list minus the index folder and `ignore` globs); None when git cannot run."""
    try:
        fs = gitx.run(root, "ls-files", "-z", "-co", "--exclude-standard").stdout.split("\0")
    except (OSError, subprocess.SubprocessError):  # KEEP: git cannot run is the documented None answer
        return None
    return [f for f in fs if f and not f.startswith(".code-index/") and not is_prompt_note_path(f) and not any(fnmatch.fnmatch(f, g) for g in cfg["ignore"])]


def _path_of(item):
    """A named file from one model answer item: a path string, or a dict with a string `path`; None for anything else."""
    p = item.get("path") if isinstance(item, dict) else item
    return p if isinstance(p, str) else None


def _name_section(strata, fs, cfg, part):
    """The files the model names for one request section; None when its answer holds no json object."""
    ans = strata.strata_call(NAMING_HEAD + "\n".join(fs) + NAMING_ASK.format(n=cfg["per_section"]) + part[:6000], max_tokens=1500)
    try:
        return json.JSONDecoder().raw_decode(ans[ans.index("{") :])[0].get("files", [])
    except (ValueError, AttributeError):  # KEEP: no usable json is the documented None answer
        return None


def save_cache(cache_file, cache):
    try:
        os.makedirs(os.path.dirname(cache_file), exist_ok=True)
        with open(cache_file + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(cache, fh)
        os.replace(cache_file + ".tmp", cache_file)
    except OSError as ex:
        swallowed("plan_context_parts.save_cache", ex)  # the cache is an optimisation: a write failure only costs a rebuild


def _load_cache(cache_file, use_cache):
    try:
        return json.loads(Path(cache_file).read_text(encoding="utf-8")) if use_cache else {}
    except (OSError, ValueError):
        return {}


def _batch_files(strata, fs, cfg, parts, listing, cache, per):
    """Ranked files from one batched model call (cached), or None when the batch gave nothing."""
    known = set(fs)
    key = naming_key(listing, cfg, "BATCH\n" + "\n".join(parts))
    got = cache.get(key)
    hit = got is not None
    if got is None:
        got = _name_batch(strata, fs, cfg, parts)
        if got is not None:
            cache[key] = got
    if got is None:
        return None
    got = [(p, ns) for p, ns in got if p in known]
    if per is not None:
        per += [(part, [p for p, ns in got if i in ns], hit) for i, part in enumerate(parts, 1)]
    return list(dict.fromkeys(p for p, _ in got))  # the model's order is the ranking


FALLBACK_BUDGET_S = (
    300  # wall clock for the one-call-per-section fallback of one repo: past it the remaining sections are skipped (each call may wait for a localq slot)
)


def _section_votes(strata, fs, cfg, parts, listing, cache, per):
    """One model call per section (cached); votes per existing file. Stops asking after FALLBACK_BUDGET_S (cached sections still count)."""
    known = set(fs)
    votes: dict = {}
    t0 = time.time()
    for part in parts:
        key = naming_key(listing, cfg, part)
        names = cache.get(key)
        hit = names is not None
        if names is None and time.time() - t0 > FALLBACK_BUDGET_S:
            print(f"plan_context: fallback budget {FALLBACK_BUDGET_S}s spent, skipping the remaining sections", file=sys.stderr, flush=True)
            break
        if names is None:
            names = _name_section(strata, fs, cfg, part)
            if names is not None:
                cache[key] = names
        names = [n for n in dict.fromkeys(_path_of(x) for x in names or []) if n in known]
        if per is not None:
            per.append((part, names, hit))
        for f in names:
            votes[f] = votes.get(f, 0) + 1
    return votes


def model_files(root, text, cfg, use_cache=True, per=None):
    """Existing files the local model names, section by section, most-named first. [] when Strata is down or answers nothing.
    use_cache=False asks the model for every section and leaves the cache file alone. PER, a list, receives (section, names, from_cache) per section."""
    from search import strata
    from search.strata import strata_up

    if not cfg.get("model") or not strata_up():
        return []
    fs = listed_files(root, cfg)
    if fs is None:
        return []
    cache_file = os.path.join(root, ".code-index", "ctx-cache.json")
    cache = _load_cache(cache_file, use_cache)
    listing = hashlib.sha1("\n".join(fs).encode(), usedforsecurity=False).hexdigest()
    parts = sections(text)
    ranked = None
    if cfg.get("batch", True) and len(parts) > 1:
        ranked = _batch_files(strata, fs, cfg, parts, listing, cache, per)
    if ranked is None:
        votes = _section_votes(strata, fs, cfg, parts, listing, cache, per)
        ranked = sorted(votes, key=lambda f: -votes[f])  # most-named first, ties in first-named order
    if use_cache:
        save_cache(cache_file, cache)
    return ranked
