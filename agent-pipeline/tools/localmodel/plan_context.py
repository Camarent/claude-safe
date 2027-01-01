#!/usr/bin/env python3
"""plan_context: exact, no-model context for the planner and the auditors. Best effort: whatever `lp` cannot answer is left out.

  plan_context.py goal  <repo> --text-file GOAL.md --out FILE        code leads for a request, before the architect starts
  plan_context.py index --workspace W                                 refresh the index of the repos W/pipeline.json `context.index` names
  plan_context.py stage <repo> --stage-dir .work/S --base B --head H --out FILE [--verdict]
                                                                     what the plan said vs what changed, before the auditors

`goal`: the answer pack of `lp find` for the whole request (definitions, files, tests, docs); when the local model (Strata) answers, it also names the files a
planner must see, one pass per request section over the repo's file list (`context` in pipeline.json: ignore, per_section, model).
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
from pipeline import gitx
from pipeline import phase_context as _phase
from pipeline.code_pack import pack_or_reason, pack_section
from pipeline.configuration import LOCAL_MODEL_DOWN_MARKER, WORK_DIR
from pipeline.phase_context import plan_rows
from pipeline.plan_files import PATH_FILE
from pipeline.prompt_move import is_prompt_note_path
from pipeline.stage_recall import stage_context
from pipeline.util import swallowed
from search.ctx_config import CTX_DEFAULTS, ctx_config, ensure_index, pick_roots
from search.leadparts import outline_lines
from search.leads_docs import digest, with_docs, with_tests
from search.lpcall import git_text, lp
from search.pack import listed_files
from search.strata import strata_up

from localmodel import plan_context_parts

OUTLINED = 6  # code files whose symbols are listed


def _named_section(repo, text, cfg):
    """-> (the lines of the files the local model names for the request in one repo, True when it named one)."""
    named = plan_context_parts.model_files(repo, text, cfg)
    lines = ["", f"## files the local model names for each request section (repo {os.path.basename(repo)}; exist, read the ones you need)"]
    lines += digest(repo, with_tests(repo, with_docs(repo, named))) or ["(none)"]
    out = outline_lines(repo, [f for f in named if f.endswith((".py", ".js", ".rs", ".go", ".ts"))][:OUTLINED])
    if out:
        lines += ["", "## outline of the first named files", *out]
    return lines, bool(named)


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
    out = outline_lines(root, [f for f in files if f.endswith((".py", ".js", ".rs", ".go", ".ts"))][:OUTLINED])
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
        found = listed_files(lp(root, "find", q, "--no-model", t=min(60, left)))[:SEED_FIND]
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
    """The part of the plan context that comes from the local model's exploration; None when it fails (caller falls back to batch naming)."""
    from localmodel import explore as ex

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
    lines = ["Found by a local model that explored the repos; unverified leads: confirm in code."]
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
    return "\n".join(lines) + "\n"


def _model_part(repo, roots, text, cfg, explore_log) -> str:
    """What the local model adds to the packs: the files it found by exploring, else the ones it names for each request section."""
    if cfg.get("mode", "explore") == "explore":
        got = explore_context(repo, text, cfg, explore_log)
        if got:
            return got
    lines, any_named = [], False
    for r in roots:  # paths are relative to their repo: say which one
        section, named = _named_section(r, text, cfg)
        any_named = any_named or named
        lines += ([_repo_header(r, repo)] if len(roots) > 1 else []) + section
    if not any_named:
        lines.append(f"({LOCAL_MODEL_DOWN_MARKER}: no picked repo named a file)")
    return "\n".join(lines) + "\n"


def goal_context(repo, text, cfg=None, explore_log=None):
    """The plan context of a request: the answer pack of every picked repo, then what the local model finds (nothing when it is off or fails)."""
    cfg = cfg or CTX_DEFAULTS
    roots = pick_roots(repo, text, cfg)
    t0 = time.time()
    lines = ["# Code context for this request"]
    for r in roots:
        lines += (["", _repo_header(r, repo)] if len(roots) > 1 else []) + pack_or_reason(r, text)
    t1 = time.time()
    if os.environ.get("STRATA") != "0":  # STRATA=0: model off
        try:
            lines += ["", _model_part(repo, roots, text, cfg, explore_log)]
        except Exception as ex:  # noqa: BLE001  # KEEP: a local model that raises is down: the packs stand without it
            swallowed("plan_context.local_model", ex)
            lines += ["", f"({LOCAL_MODEL_DOWN_MARKER}: {str(ex)[:80]})"]
    lines.append(f"\n(built in {round(time.time() - t0)} s: index {round(t1 - t0)} s, local model {round(time.time() - t1)} s)")
    return "\n".join(lines) + "\n"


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
            named = plan_context_parts.model_files(root, text, cfg)
        except Exception as e:  # noqa: BLE001  # KEEP: Strata or index trouble of any type never fails the planner
            lines.append(f"({LOCAL_MODEL_DOWN_MARKER}: {str(e)[:80]})")
            continue
        got = digest(root, with_tests(root, with_docs(root, named)))
        if got and len(roots) > 1:
            lines.append(_repo_header(root, repo))
        lines += got
    return lines or [f"({LOCAL_MODEL_DOWN_MARKER}: no files named)"]


def _pack_digest(repo, roots, text):
    """The digest without a local model: the answer pack of every picked repo; the down line when `lp find` has no answer either."""
    lines = []
    for root in roots:
        found = pack_section(root, text)
        if found and len(roots) > 1:
            lines.append(_repo_header(root, repo))
        lines += found
    return [_phase.PACK_LINE, *lines] if lines else [f"({LOCAL_MODEL_DOWN_MARKER}: no file digest)"]


def _phase_digest(repo, text, cfg):
    """Lines of the phase file digest, from the local model; from the code search when that is down."""
    roots = pick_roots(repo, text, cfg)
    if not strata_up():  # preflight set STRATA=0: no explore or section call
        return _pack_digest(repo, roots, text)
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
    return _pack_digest(repo, roots, text) if any(ln.startswith(DEGRADED_MARKERS) for ln in lines) else lines


PHASE_CACHE = "plan-context.cache.json"  # in the phase folder: the key and the text of the last build
DEGRADED_MARKERS = (f"({LOCAL_MODEL_DOWN_MARKER}",)  # lines _phase_digest writes when the model failed: such a build is never cached


def _phase_key(repo, phase):
    """-> the cache key: the phase row (goal, paths, done_when) hashed, and git HEAD. A new goal or a new commit makes a new key."""
    head = gitx.run(repo, "rev-parse", "HEAD").stdout.strip()
    return {"goal": hashlib.sha256(json.dumps(phase, sort_keys=True).encode()).hexdigest(), "head": head}


def phase_context(repo, feature_dir, phase, cfg=None):
    """pipeline.phase_context.phase_context with the local-model file digest. Cached by (goal hash, git HEAD): a retry or an escalation of the same phase reuses the text."""
    cache = os.path.join(feature_dir, "phases", phase["dir"], PHASE_CACHE)
    key = _phase_key(repo, phase)
    try:
        with open(cache, encoding="utf-8") as fh:
            saved = json.load(fh)
        if saved.get("key") == key and isinstance(saved.get("text"), str):
            return saved["text"]
    except (OSError, ValueError, AttributeError):
        pass  # no cache or a damaged one: build again
    text = _phase.phase_context(repo, feature_dir, phase, cfg, _phase_digest)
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
        row = next((p for p in plan_rows(fdir) if p["dir"] == a.phase), None)
        if row is None:
            print(f"plan_context phase: no phase {a.phase} in {fdir}/Plan.md")
            return 2
        body = phase_context(a.repo, fdir, row, ctx_config(a.workspace))
        a.out = a.out or os.path.join(fdir, "phases", a.phase, "plan-context.md")
    elif a.cmd == "goal":
        with open(a.text_file, encoding="utf-8", errors="replace") as fh:
            goal_text = fh.read()
        body = goal_context(a.repo, goal_text, ctx_config(a.workspace) if a.workspace else None, a.out + ".explore.log")
    else:
        body = stage_context(a.repo, a.stage_dir, a.base, a.head, ctx_config(a.workspace) if a.workspace else None)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    Path(a.out).write_text(body, encoding="utf-8")
    print(("VERDICT: DONE\n" if getattr(a, "verdict", False) else "") + f"plan_context {a.cmd}: {len(body.splitlines())} lines -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
