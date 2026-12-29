"""Local developer pack mode: a context pack for a planner or auditor, built from search hits the model judges.

Callers import these names from this module; it never imports localdev, so there is no cycle.
"""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from pipeline.configuration import (
    LOCAL_GOAL_CHARS,
    LOCAL_GOAL_SHORT_CHARS,
    LOCAL_MAX_TOKENS,
    PACK_IDENT_MIN_CHARS,
    PACK_SENTENCE_MIN_WORDS,
    WORK_DIR,
)
from pipeline.util import first_json_obj, swallowed, text_arg

from localmodel.prompts import JSON_ONLY


def log_run(root, rec):
    d = os.path.join(root, WORK_DIR, "localdev")
    os.makedirs(d, exist_ok=True)
    line = json.dumps(dict(rec, ts=time.strftime("%Y-%m-%dT%H:%M:%S"))) + "\n"
    fd = os.open(os.path.join(d, "runs.jsonl"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)


def cite_check(text, root):
    """Fraction of `path:line[-line]` cites that point at an existing file and a line inside it."""
    cites = set(re.findall(r"`?((?:[\w.\-]+/)*[\w.\-]+\.\w+):(\d+)(?:-(\d+))?`?", text))
    ok = bad = 0
    bad_list = []
    for path, a, b in cites:
        fp = os.path.join(root, path)
        if not os.path.isfile(fp):
            fp = os.path.join(root, path.lstrip("/"))
        try:
            with open(fp, encoding="utf-8", errors="replace") as fh:
                n = sum(1 for _ in fh)
            good = int(a) <= n and int(b or a) <= n
        except OSError:
            good = False
        ok, bad = (ok + 1, bad) if good else (ok, bad + 1)
        if not good:
            bad_list.append(f"{path}:{a}")
    return ok, bad, bad_list[:5]


ID_RE = re.compile(r"`?([A-Za-z_$][\w$]*)`?")


DEF_RE = re.compile(r"\b(def|class|function|fn|struct|enum|interface|type|const|let|var|func)\b|=>|=\s*function")


def goal_identifiers(goal):
    """Identifiers a goal names on purpose: camelCase, snake_case, `backticked`, or name(). Plain English words are not."""
    out = []
    for m in re.finditer(r"`([^`\s]+)`|([A-Za-z_$][\w$]*)\(\)?|\b([A-Za-z_$][\w$]*)\b", goal):
        w = m.group(1) or m.group(2) or m.group(3)
        w = (w or "").strip("`()")
        if len(w) < PACK_IDENT_MIN_CHARS or not re.fullmatch(r"[A-Za-z_$][\w$]*", w):
            continue
        if (m.group(1) or m.group(2) or re.search(r"[a-z][A-Z]|_|[A-Z]{2}", w) or re.search(r"\d", w)) and w not in out:
            out.append(w)
    return out[:8]


def rg_globs():
    """rg exclusion globs generated from ask_index.SKIP_DIRS, plus minified JS."""
    from search import ask_index

    return [f"--glob=!{d}" for d in sorted(ask_index.SKIP_DIRS)] + ["--glob=!*.min.js"]


def parse_json_obj(text):
    """First JSON object in TEXT (raw_decode from the first `{`); None when there is none."""
    return first_json_obj(text)


def identifier_hits(root, goal, per_ident=6):
    """Exact word hits (rg) for identifiers in the goal: definition-looking lines first. Never dropped by the judge."""
    hits = []
    for ident in goal_identifiers(goal):
        try:
            r = subprocess.run(["rg", "-nw", "--no-heading", *rg_globs(), "-m", "20", ident, root], capture_output=True, text=True, timeout=20, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            swallowed("localdev.identifier_hits rg", e)  # this identifier gets no hits; the others still run
            continue
        rows = []
        for line in r.stdout.splitlines():
            f, lineno, txt = ([*line.split(":", 2), "", ""])[:3]
            if lineno.isdigit():
                rows.append((0 if DEF_RE.search(txt) else 1, os.path.relpath(f, root), int(lineno)))
        for _, f, row_no in sorted(rows)[:per_ident]:
            try:
                with open(os.path.join(root, f), encoding="utf-8", errors="replace") as fh:
                    lines = fh.read().splitlines()
            except OSError as e:
                swallowed("localdev.identifier_hits read", e)  # one unreadable hit file: skip that hit only
                continue
            first, last = max(1, row_no - 2), min(len(lines), row_no + 12)
            hits.append({"file": f, "start": first, "end": last, "text": "\n".join(lines[first - 1 : last]), "exact": ident})
    return hits


def _pack_queries(strata, goal):
    """The model's search queries for GOAL (at most 8); when it gives nothing usable, the goal's own sentences."""
    ans = strata.strata_call(
        "A planner must write a task plan for the goal below and will NOT explore the code himself. List up to 8 short plain-words "
        "descriptions of the code or documents he must see, one behaviour or topic each (no file names). "
        + JSON_ONLY
        + '{"queries": ["..."]}\n\nGOAL:\n'
        + goal[:LOCAL_GOAL_CHARS]
    )
    try:
        queries = [str(x) for x in parse_json_obj(ans)["queries"]][:8]
    except (AttributeError, KeyError, TypeError, ValueError):  # no usable queries: the goal's own sentences follow
        queries = []
    if not queries:  # model gave nothing usable: fall back to the goal's own sentences
        queries = [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n", goal) if len(x.split()) >= PACK_SENTENCE_MIN_WORDS][:8]
    return queries


def _pack_hits(ask_code, root, goal, queries):
    """Exact identifier hits first, then the search hits that do not overlap them; sorted by file and line."""
    from search import ask_index

    hits = identifier_hits(root, goal)  # exact identifier hits first: never dropped
    for q in queries:
        for c in ask_code.query(root, q, k=2):
            if not any(h["file"] == c["file"] and abs(h["start"] - c["start"]) < ask_index.CHUNK for h in hits):
                hits.append(c)
    hits.sort(key=lambda c: (c["file"], c["start"]))
    return hits


def _merge_windows(hits):
    """Touching windows of one file become one excerpt."""
    merged: list = []
    for c in hits:
        if merged and merged[-1]["file"] == c["file"] and c["start"] <= merged[-1]["end"] + 1:
            if c.get("exact"):
                merged[-1]["exact"] = c["exact"]
            prev = merged[-1]
            lines = prev["text"].splitlines() + c["text"].splitlines()[max(0, prev["end"] - c["start"] + 1) :]
            prev.update(end=c["end"], text="\n".join(lines))
        else:
            merged.append(dict(c))
    return merged


def _pack_judge(strata, goal, merged):
    """-> (summary, why): the model's goal summary and one-line reason per excerpt index; ("", {}) when it answers nothing usable."""
    listing = "\n".join(f"[{i}] {c['file']}:{c['start']}-{c['end']}  " + " ".join(c["text"].split())[:160] for i, c in enumerate(merged))
    ans = strata.strata_call(
        "Goal:\n"
        + goal[:LOCAL_GOAL_SHORT_CHARS]
        + "\n\nExcerpts a planner will get:\n"
        + listing
        + "\n\n"
        + JSON_ONLY
        + '{"summary": "the goal and its constraints in at most 5 short lines", '
        '"why": {"0": "max 12 words: why excerpt 0 matters", ...}}',
        max_tokens=LOCAL_MAX_TOKENS,
    )
    try:
        j = parse_json_obj(ans)
        return str(j.get("summary", "")), {str(k): str(v) for k, v in (j.get("why") or {}).items()}
    except (AttributeError, KeyError, TypeError, ValueError):
        return "", {}


def _pack_body(merged, why, max_words):
    """Exact hits first (they survive the word cap), then cap. -> (merged in new order, why re-keyed to it, body blocks, words)."""
    order = sorted(range(len(merged)), key=lambda i: (not merged[i].get("exact"), i))
    merged = [merged[i] for i in order]
    why = {str(order.index(int(k))): v for k, v in why.items() if k.isdigit() and int(k) in order}
    body, words = [], 0
    for i, c in enumerate(merged):
        txt = "\n".join(c["text"].splitlines()[:60])
        w = len(txt.split())
        if words + w > max_words * 2 and not c.get("exact"):  # the cap counts excerpts at double weight: they are what costs the reader
            break
        words += w
        body.append(f"### {c['file']}:{c['start']}-{c['end']}" + (f" - {why[str(i)]}" if str(i) in why else "") + f"\n```\n{txt}\n```")
    return merged, why, body, words


def _pack_log(root, out, t0, ok, words):
    log_run(root, {"mode": "pack", "out": out, "ok": ok, "words": words, "turns": 0, "secs": round(time.time() - t0, 1), "profiles": ["search"], "stray": []})


def pack_task(a):
    """Search-driven context pack: the model proposes queries and judges relevance; CODE retrieves and copies the excerpts verbatim,
    so every cite is valid by construction and the run takes a minute, not thirty wandering turns."""
    sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.dirname(os.path.abspath(__file__))]
    from search import ask_code, ask_index, strata

    root = os.getcwd()
    out = os.path.relpath(os.path.abspath(a.out), root)
    if out.startswith(".."):
        sys.exit("localdev: --out must be inside the current directory")
    t0 = time.time()
    goal = text_arg(a.goal)
    ask_index.refresh(root, embed=0)  # incremental, keyword index only: no embedding model needed
    queries = _pack_queries(strata, goal)
    merged = _merge_windows(_pack_hits(ask_code, root, goal, queries))
    if not merged:
        print(f"LOCALDEV pack NOT FOUND: no identifier hit and no search hit for the goal (queries={len(queries)}). Use grep/nav directly.")
        _pack_log(root, out, t0, False, 0)
        return 1
    summary, why = _pack_judge(strata, goal, merged)
    merged, why, body, words = _pack_body(merged, why, a.max_words)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    index = "\n".join(f"- {c['file']}:{c['start']}-{c['end']}" + (f" - {why[str(i)]}" if str(i) in why else "") for i, c in enumerate(merged[: len(body)]))
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write(
            f"Starting points, not exhaustive; verify with grep/nav.\n# Context pack (built by the local model; excerpts are verbatim)\n\n## Goal\n{summary or goal[:600]}\n\n"
            f"## Where to look\n{index}\n\n## Excerpts\n" + "\n\n".join(body) + "\n"
        )
    good, bad, _ = cite_check(Path(a.out).read_text(encoding="utf-8"), root)
    print(
        f"LOCALDEV pack OK out={out} queries={len(queries)} excerpts={len(body)}/{len(merged)} words={words} cites={good}/{good + bad} valid secs={round(time.time() - t0, 1)}"
    )
    _pack_log(root, out, t0, True, words)
    return 0


def read_only_prompt(a, kind, out):
    if kind == "pack":
        goal = text_arg(a.goal)
        return (
            f"Build a context pack for a planner who will NOT explore the repo himself. Goal:\n{goal}\n\n"
            f"Read what you need with Read/Grep/Glob, then write ONE file {out} (max {a.max_words} words) with: "
            f"(1) goal and constraints in 5 lines; (2) the files that matter, each as path:line-range plus one line on why; "
            f"(3) at most 8 verbatim excerpts of 15 lines or less that the planner must see, each headed by its path:line-range; "
            f"(4) risks and open questions. Every claim carries a path:line cite you actually saw. No filler, no speculation. Reply with one line."
        )
    inputs = ", ".join(a.inputs)
    return (
        f"Task:\n{text_arg(a.instruction)}\n\nInput files (read them): {inputs}\n"
        f"Write the result to ONE file {out}. Be exact; quote, do not paraphrase numbers or names. You have {a.max_turns} turns: write the file by turn "
        f"{a.max_turns // 2} (even if incomplete), then complete it. Reply with one line."
    )


def read_only_line(a, kind, out, root, res):
    """-> (ok, words, status line without the stray suffix)."""
    ok = os.path.isfile(out) and os.path.getsize(out) > 0
    words = 0
    if ok:
        with open(out, encoding="utf-8", errors="replace") as fh:
            words = len(fh.read().split())
    line = f"LOCALDEV {kind} {'OK' if ok else 'FAILED'} out={out} words={words} turns={res['turns']} secs={res['secs']}"
    if not ok:
        line += f" stop={res.get('subtype')} rc={res['rc']} reply={res['reply'][:120]!r}"
    if ok and kind == "pack":
        with open(out, encoding="utf-8", errors="replace") as fh:
            good, bad, bl = cite_check(fh.read(), root)
        line += f" cites={good}/{good + bad} valid" + (f" bad={bl}" if bad else "")
        if words > a.max_words * 1.3:
            line += " OVERSIZE"
    return ok, words, line
