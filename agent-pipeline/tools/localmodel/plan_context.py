#!/usr/bin/env python3
"""plan_context: exact, no-model context for the planner and the auditors. Best effort: whatever `lp` cannot answer is left out.

  plan_context.py goal  <repo> --text-file GOAL.md --out FILE        code leads for a request, before the architect starts
  plan_context.py index --workspace W                                 refresh the index of the repos W/pipeline.json `context.index` names
  plan_context.py stage <repo> --stage-dir .work/S --base B --head H --out FILE [--verdict]
                                                                     what the plan said vs what changed, before the auditors

`goal`: `lp find` on the request, `nav symbols` for names it marks as code, the outline of the top files, tests that mention them; when the local model (Strata)
answers, it also names the files a planner must see, one pass per request section over the repo's file list (`context` in pipeline.json: ignore, per_section, model).
The repo is the nested git repo (a private repo inside the project) when the request names a path inside one.
`stage`: per task its goal, Predicted paths and Done line; changed files no task covers; predicted paths nothing changed."""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.dirname(os.path.abspath(__file__))]  # -I drops the script dir
from codenames import hit_file
from pipeline import gitx
from pipeline import phase_context as _phase
from pipeline.configuration import LOCAL_MODEL_DOWN_MARKER, WORK_DIR
from pipeline.context_fallback import context_fallback
from pipeline.ctx import Ctx
from pipeline.phase_context import _plan_rows, _read
from pipeline.plan_files import PATH_FILE
from pipeline.prompt_move import is_prompt_note_path
from pipeline.run import Run
from pipeline.stage_recall import (
    all_recall,
    context_paths,
    covered,
    find_context_file,
    live_recall,
    modified_files,
    named_count,
    pack_paths,
    pack_sections,
    stage_context,
    task_info,
)
from pipeline.util import swallowed
from search.ctx_config import CTX_DEFAULTS, ctx_config, ensure_index, indexed_repos, pick_root, pick_roots
from search.leadparts import outline_lines, symbol_lines
from search.leads_docs import (
    DESCRIBED,
    code_files,
    digest,
    doc_mentions,
    group_of,
    top_line,
    with_docs,
    with_tests,
)
from search.lpcall import git_text, lp
from search.strata import strata_up

from localmodel.plan_context_parts import (
    BATCH_ASK,
    BATCH_THINKING,
    FALLBACK_BUDGET_S,
    NAMING_ASK,
    NAMING_HEAD,
    _batch_files,
    _listed_files,
    _load_cache,
    _name_batch,
    _name_section,
    _path_of,
    _save_cache,
    _section_votes,
    model_files,
    naming_key,
    sections,
)

# Re-exports: callers and tests reach these names through plan_context; the module itself does not use them.
__all__ = [
    "DESCRIBED",
    "_read",
    "all_recall",
    "code_files",
    "context_paths",
    "covered",
    "doc_mentions",
    "find_context_file",
    "group_of",
    "indexed_repos",
    "live_recall",
    "modified_files",
    "named_count",
    "pack_paths",
    "pack_sections",
    "pick_root",
    "task_info",
    "top_line",
    # re-exports of localmodel.plan_context_parts: the naming group
    "BATCH_ASK",
    "BATCH_THINKING",
    "FALLBACK_BUDGET_S",
    "NAMING_ASK",
    "NAMING_HEAD",
    "_batch_files",
    "_listed_files",
    "_load_cache",
    "_name_batch",
    "_name_section",
    "_path_of",
    "_save_cache",
    "_section_votes",
    "model_files",
    "naming_key",
    "sections",
]


OUTLINED = 6  # code files whose symbols are listed


def _test_leads(repo, files):
    """Test-looking files `lp find` returns for the first three FILES."""
    tests = []
    for f in files[:3]:
        stem = os.path.splitext(os.path.basename(f))[0]
        for x in lp(repo, "find", f"tests for {stem}", "--no-model").splitlines():
            hf = hit_file(x)
            if hf and ("test" in hf.lower() or "spec" in hf.lower()) and hf not in tests:
                tests.append(hf)
    return tests


def _unique_hit_files(hits):
    """The files of the `lp find` hit lines HITS, each once, in hit order."""
    files = []
    for h in hits:
        f = hit_file(h)
        if f not in files:
            files.append(f)
    return files


def _lead_sections(repo, text, t0):
    """Sections from `lp`: find, symbols, outline of the top files, tests. -> (lines, t_index)."""
    lines = ["# Code context for this request (by script, lp)", "", "Unverified leads: confirm in code. `keyword` hits are a word search, not proof."]
    lp(repo, "index", t=1200)  # incremental; a nested private repo has no index until this runs
    t_index = round(time.time() - t0)
    q = " ".join(text.split())[:400]
    found = [x for x in lp(repo, "find", q, t=90).splitlines() if x.strip()]
    hits = [x for x in found if hit_file(x)]
    lines += ["", "## lp find"] + (["    " + x for x in found[:15]] or ["    (no answer)"])
    sym = symbol_lines(repo, text)
    if sym:
        lines += ["", "## symbols named in the request (nav symbols)", *sym]
    files = _unique_hit_files(hits)
    out = outline_lines(repo, files[:5])
    if out:
        lines += ["", "## outline of the top files", *out]
    tests = _test_leads(repo, files)
    if tests:
        lines += ["", "## tests that mention those files (lp find, keyword)"] + ["- " + t for t in tests[:10]]
    return lines, t_index


def _goal_one(repo, text, cfg):
    """-> (the lines of one repo's goal section, True when the local model named a file in it)."""
    t0 = time.time()
    lines, t_index = _lead_sections(repo, text, t0)
    t1 = time.time()
    named = model_files(repo, text, cfg)
    lines += ["", f"## files the local model names for each request section (repo {os.path.basename(repo)}; exist, read the ones you need)"]
    lines += digest(repo, with_tests(repo, with_docs(repo, named))) or ["(none)"]
    out = outline_lines(repo, [f for f in named if f.endswith((".py", ".js", ".rs", ".ts"))][:OUTLINED])
    if out:
        lines += ["", "## outline of the first named files", *out]
    lines.append(f"\n(built in {round(time.time() - t0)} s: index {t_index} s, local model {round(time.time() - t1)} s)")
    return lines, bool(named)


def _no_file_mark(any_named):
    """The DEGRADED line written when no picked repo got a named file: the Haiku fill of code_context then runs. [] when a file was named."""
    return [] if any_named else [f"({LOCAL_MODEL_DOWN_MARKER}: no picked repo named a file)"]


def _why_lines(whys):
    """The 'why each file was picked' section: the model's reasons, grouped by its category, in its order. [] when none."""
    if not whys:
        return []
    lines = ["", "## why each file was picked"]
    for cat in dict.fromkeys(c for _, _, c in whys):  # grouped by the model's category, in its order
        got = [f"- {p}: {w}" for p, w, c in whys if w and c == cat]
        if got:
            lines += ([f"### {cat}"] if cat else []) + got[:30]
    return lines


def _explore_one(root, files, whys):
    lines = ["", f"## files the local model found by exploring (repo {os.path.basename(root)}; exist, read the ones you need)"]
    named = list(with_tests(root, with_docs(root, files)))
    lines += digest(root, named) or ["(none)"]
    lines += _why_lines(whys)
    out = outline_lines(root, [f for f in files if f.endswith((".py", ".js", ".rs", ".ts"))][:OUTLINED])
    if out:
        lines += ["", "## outline of the first named files", *out]
    return lines


def _write_explore_log(log, got, path):
    """Best effort: the explorer's log, its final answer and its stats as text at PATH (turns, tool calls, results)."""
    if not path:
        return
    try:
        from localmodel import explore as ex

        body = [
            *log,
            "",
            "answer: " + ("none" if got is None else "\n".join(f"  {c}: {r}/{p} - {w}" for r, p, w, c in got)),
            "",
            "stats: " + json.dumps(ex.agent_files.STATS, default=str),
        ]
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        Path(path).write_text("\n".join(body) + "\n", encoding="utf-8")
    except Exception as err:  # noqa: BLE001  # KEEP: a log of any error never fails the planner
        swallowed("plan_context.log", err)


SEED_DEADLINE_S = 60  # all of seed_leads (every repo, every call) stops after this
SEED_FIND = 12  # files of `lp find` kept per repo as explorer leads
SEED_LOG = 10  # co-changed files (git log of the paths the request names) kept per repo
SEED_COMMITS = 40  # commits of the one `git log` over the named paths
REQUEST_PATH_RE = re.compile(rf"(?<![\w./-])({PATH_FILE})(?![\w/])")


def _co_changed(root, mine, end):
    """Files that changed in the last SEED_COMMITS commits touching the paths MINE (most often first), within the deadline END (monotonic)."""
    if not mine:
        return []
    # the pathspec of `git log` also filters --name-only: commits first, then their files in one `git show`
    hashes = git_text(["log", f"-n{SEED_COMMITS}", "--format=%H", "--", *mine], root, max(1, min(20, end - time.monotonic()))).split()
    files = git_text(["show", "--name-only", "--format=", *hashes], root, max(1, min(20, end - time.monotonic()))) if hashes else ""
    co: dict = {}
    for f in files.splitlines():
        if f and f not in mine and os.path.exists(os.path.join(root, f)):
            co[f] = co.get(f, 0) + 1
    return sorted(co, key=lambda f: -co[f])[:SEED_LOG]


def _without_prompts(got):
    """The explorer answer with its prompt-note files dropped; None stays None."""
    return None if got is None else [g for g in got if not is_prompt_note_path(g[1])]


def seed_leads(repos, text):
    """Text for the explorer's `leads` slot, no model: per repo the files `lp find --no-model` returns for the request, and the files that changed in the last commits together with the paths the request names (`git log`). The explorer then checks files instead of searching blind. "" when there is nothing."""
    q = " ".join(text.split())[:400].lstrip("-")  # a leading '-' would read as an option of `lp find`
    named = list(dict.fromkeys(REQUEST_PATH_RE.findall(text)))
    out, end = [], time.monotonic() + SEED_DEADLINE_S
    for name, root in repos.items():
        left = end - time.monotonic()
        if left <= 0:
            break
        found = list(dict.fromkeys(f for f in (hit_file(x) for x in lp(root, "find", q, "--no-model", t=min(60, left)).splitlines()) if f))[:SEED_FIND]
        mine = [n for n in named if os.path.exists(os.path.join(root, n)) and not is_prompt_note_path(n)][:8]
        co_files = [f for f in _co_changed(root, mine, end) if not is_prompt_note_path(f)]
        if found or mine or co_files:
            out += [
                f"## repo {name}",
                "lp find: " + ", ".join(found),
                "named in the request: " + ", ".join(mine),
                "changed together with them (git log): " + ", ".join(co_files),
            ]
    return "\n".join(out)


def explore_context(repo, text, cfg, explore_log=None):
    """plan-context text from the local model's exploration of every picked repo; None when it fails (caller falls back to batch naming)."""
    from localmodel import explore as ex

    t0 = time.time()
    roots = pick_roots(repo, text, cfg)
    repos = {os.path.basename(r.rstrip("/")): r for r in roots}
    log: list = []
    got = ex.explore(repos, text, log=log, leads=seed_leads(repos, text))
    _write_explore_log(log, got, explore_log)
    got = _without_prompts(got)
    st = ex.agent_files.STATS
    if not got:  # None (failed) or [] (answered with nothing): the caller runs the fallback
        if got is not None:
            st["ended"] = "empty"
        return None
    lines = ["# Code context for this request (by script and a local model that explored the repos)", "", "Unverified leads: confirm in code."]
    if st.get("ended") not in (None, "answer"):  # the loop was cut off: what it had found so far
        lines.append(
            f"PARTIAL: the explorer stopped on its limit ({st['ended']}); this is its best attempt, not a complete list. Search for what is missing yourself."
        )
    for name, root in repos.items():
        mine = [(p, w, c) for r, p, w, c in got if r == name]
        if not mine:
            continue  # a repo the explorer left alone (out of scope)
        head = f"# === repo {name} ({'root' if root == repo else 'nested, paths relative to it'}) ==="
        lines += [head, *_explore_one(root, [m[0] for m in mine], mine), ""]
    lines.append(f"\n(built in {round(time.time() - t0)} s: index 0 s, local model {round(time.time() - t0)} s)")
    return "\n".join(lines) + "\n"


def goal_context(repo, text, cfg=None, explore_log=None):
    cfg = cfg or CTX_DEFAULTS
    if cfg.get("mode", "explore") == "explore" and os.environ.get("STRATA") != "0":  # STRATA=0: model off, no explorer call
        got = explore_context(repo, text, cfg, explore_log)
        if got:
            return got
    roots = pick_roots(repo, text, cfg)
    if len(roots) == 1:
        lines, named = _goal_one(roots[0], text, cfg)
        return "\n".join([*lines, *_no_file_mark(named)]) + "\n"
    lines, any_named = [], False
    for r in roots:  # paths in the packs are relative to their repo: say which one
        section, named = _goal_one(r, text, cfg)
        any_named = any_named or named
        lines += [f"# === repo {os.path.basename(r)} ({'root' if r == repo else 'nested, paths relative to it'}) ===", *section, ""]
    return "\n".join([*lines, *_no_file_mark(any_named)]) + "\n"


def _repo_header(root, repo):
    return f"### repo {os.path.basename(root)}" + ("" if root == repo else " (nested: paths relative to it)")


def _explore_digest(repo, roots, text):
    """Lines from the explorer, or None when it gave no answer: it raised, it answered no file, or no file lies in a picked repo."""
    from localmodel import explore as ex

    try:
        got = _without_prompts(ex.explore({os.path.basename(r.rstrip("/")): r for r in roots}, text))
    except Exception as err:  # noqa: BLE001  # KEEP: an explorer that raises is down: the section digest and the Haiku fill cover it
        swallowed("plan_context.explore_digest", err)
        return None
    if not got:
        return None
    lines = []
    for root in roots:
        mine = [(p, w, c) for r, p, w, c in got if r == os.path.basename(root.rstrip("/"))]
        if mine:
            lines += [_repo_header(root, repo), *_explore_one(root, [m[0] for m in mine], mine)]
    return lines or None


def _model_digest(repo, roots, text, cfg):
    lines = []
    for root in roots:
        try:
            named = model_files(root, text, cfg)
        except Exception as e:  # noqa: BLE001  # KEEP: Strata or index trouble of any type never fails the planner
            lines.append(f"({LOCAL_MODEL_DOWN_MARKER}: {str(e)[:80]})")
            continue
        got = digest(root, with_tests(root, with_docs(root, named)))
        if got and len(roots) > 1:
            lines.append(_repo_header(root, repo))
        lines += got
    return lines or [f"({LOCAL_MODEL_DOWN_MARKER}: no files named)"]


def _down_digest(text, fallback):
    """Lines for a local model that is down (STRATA=0): the Haiku fill answers; "" from it keeps the down line, so the build is not cached."""
    filled = fallback(text) if fallback is not None else ""
    if filled:
        return [_phase.HAIKU_FILL_LINE, *filled.splitlines()]
    return [f"({LOCAL_MODEL_DOWN_MARKER}: local model off, no file digest)"]


def _phase_digest(repo, text, cfg, fallback=None):
    """Lines of the phase file digest. When the section digest also reports the local model down, FALLBACK(text) (the metered Haiku fill) answers instead; "" from it keeps the down lines."""
    if not strata_up():  # preflight set STRATA=0: no explore or section call, straight to the Haiku fill
        return _down_digest(text, fallback)
    roots = pick_roots(repo, text, cfg)
    if cfg.get("mode", "explore") == "explore":
        t = time.time()
        got = _explore_digest(repo, roots, text)
        print(
            f"plan_context: explore {time.time() - t:.0f}s, {'no answer: falling back to the section digest' if got is None else 'answered'}",
            file=sys.stderr,
            flush=True,
        )
        if got is not None:
            return got
    t = time.time()
    lines = _model_digest(repo, roots, text, cfg)
    print(f"plan_context: section digest {time.time() - t:.0f}s", file=sys.stderr, flush=True)
    if fallback is not None and any(ln.startswith(DEGRADED_MARKERS) for ln in lines):
        filled = fallback(text)
        if filled:
            return [_phase.HAIKU_FILL_LINE, *filled.splitlines()]
    return lines


PHASE_CACHE = "plan-context.cache.json"  # in the phase folder: the key and the text of the last build
DEGRADED_MARKERS = (f"({LOCAL_MODEL_DOWN_MARKER}",)  # lines _phase_digest writes when the model failed: such a build is never cached


def _phase_key(repo, phase):
    """-> the cache key: the phase row (goal, paths, done_when) hashed, and git HEAD. A new goal or a new commit makes a new key."""
    head = gitx.run(repo, "rev-parse", "HEAD").stdout.strip()
    return {"goal": hashlib.sha256(json.dumps(phase, sort_keys=True).encode()).hexdigest(), "head": head}


def phase_context(repo, feature_dir, phase, cfg=None, fallback=None):
    """pipeline.phase_context.phase_context with the local-model file digest. FALLBACK(text) is the Haiku fill used when the local model is down. Cached by (goal hash, git HEAD): a retry or an escalation of the same phase reuses the text."""
    cache = os.path.join(feature_dir, "phases", phase["dir"], PHASE_CACHE)
    key = _phase_key(repo, phase)
    try:
        with open(cache, encoding="utf-8") as fh:
            saved = json.load(fh)
        if saved.get("key") == key and isinstance(saved.get("text"), str):
            return saved["text"]
    except (OSError, ValueError, AttributeError):
        pass  # no cache or a damaged one: build again
    text = _phase.phase_context(repo, feature_dir, phase, cfg, lambda r, t, k: _phase_digest(r, t, k, fallback=fallback))
    if any(m in text for m in DEGRADED_MARKERS):  # the local model was down: the pack is poor, so a retry must build again
        return text
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    with open(cache, "w", encoding="utf-8") as fh:
        json.dump({"key": key, "text": text}, fh)
    return text


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("goal")
    g.add_argument("repo")
    g.add_argument("--text-file", required=True)
    g.add_argument("--out", required=True)
    s = sub.add_parser("stage")
    s.add_argument("repo")
    s.add_argument("--stage-dir", required=True)
    s.add_argument("--base", required=True)
    s.add_argument("--head", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--verdict", action="store_true")
    s.add_argument("--workspace", default=None, help="folder of pipeline.json (its `context.ignore` decides which modified files count for the recall)")
    ph = sub.add_parser("phase")
    ph.add_argument("repo")
    ph.add_argument("--feature", required=True)
    ph.add_argument("--phase", required=True)
    ph.add_argument("--out", default=None)
    ph.add_argument("--workspace", default=".")
    i = sub.add_parser("index")
    i.add_argument("--workspace", default=".")
    g.add_argument("--workspace", default=None, help="folder of pipeline.json (its `context` object tunes the run)")
    a = ap.parse_args(argv)
    if a.cmd == "index":
        for r, t in ensure_index(a.workspace):
            print(f"index {r}: {t} s")
        return 0
    if a.cmd == "phase":
        fdir = os.path.join(a.workspace, WORK_DIR, a.feature)
        row = next((p for p in _plan_rows(fdir) if p["dir"] == a.phase), None)
        if row is None:
            print(f"plan_context phase: no phase {a.phase} in {fdir}/Plan.md")
            return 2
        c = Ctx(Run(stage=a.feature, dir=getattr(a, "dir", None) or a.workspace or "."))
        body = phase_context(a.repo, fdir, row, ctx_config(a.workspace), fallback=lambda t: context_fallback(a, c, a.repo, t))
        a.out = a.out or os.path.join(fdir, "phases", a.phase, "plan-context.md")
    elif a.cmd == "goal":
        with open(a.text_file, encoding="utf-8", errors="replace") as fh:
            goal_text = fh.read()
        body = goal_context(a.repo, goal_text, ctx_config(a.workspace) if a.workspace else None, a.out + ".explore.log")
    else:
        c = Ctx(Run(stage=os.path.basename(os.path.normpath(a.stage_dir.rstrip("/"))), dir=a.workspace or "."))
        body = stage_context(
            a.repo,
            a.stage_dir,
            a.base,
            a.head,
            ctx_config(a.workspace) if a.workspace else None,
            fallback=lambda t: context_fallback(a, c, a.repo, t),
        )
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    Path(a.out).write_text(body, encoding="utf-8")
    print(("VERDICT: DONE\n" if getattr(a, "verdict", False) else "") + f"plan_context {a.cmd}: {len(body.splitlines())} lines -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
