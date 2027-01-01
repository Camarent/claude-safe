#!/usr/bin/env python3
"""audit_context: exact context for the auditors: what the stage changed and who uses it, plus (local model, optional) unchanged files it can break.

    python3 -I /root/.claude/tools/audit/audit_context.py <repo> --base master --head dev --out .work/S/audits/audit-context.md [--verdict] [--workspace W] [--no-model]

--workspace W: refresh the code index of the project in W first. --no-model: leave out "Related, unchanged".

For each changed code file: its `lp nav outline`. For each symbol defined on an added line: `lp nav refs` (callers, other files first).
Never fails the stage: a missing language server only leaves a line out."""

import argparse
import functools
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # -I drops the script dir
from pipeline.configuration import AUDIT_FOOTER_LIST_MAX, CONTEXT_FALLBACK_MODEL, CONTEXT_FALLBACK_TURNS, METRICS_LOG
from pipeline.tool_entry import exit_code
from pipeline.util import swallowed
from search.leadparts import definitions, is_test, uses_of
from search.lpcall import added_ranges, lp
from search.pack import listed_files

from audit.diff_slices import Slices, slice_settings, write_slices

MAX_FILES, MAX_SYMS, MAX_DEFS, MAX_REFS, BUDGET_S, MAX_CHARS = (
    40,
    30,
    12,
    4,
    280,
    6000,
)  # 6000 for the mechanical part; the model section adds at most ~1700 (see related_files)
RELATED_DOWN = "(related files: skipped, local model down)"  # packed: the auditors read it first, so it stays small
AUDIT_CONTEXT_AGENT = "audit-context"  # agent name of the metrics row of the fallback session
FALLBACK_LINES = 10  # file names the fallback session may list (the section's own cap)
FALLBACK_FIND_CHARS = 300  # chars kept of the files one `lp find` answer names, in the fallback prompt
FALLBACK_ASK = (
    "\n\nThe local model is down. Name up to {n} existing files outside the diff that this change can break: callers, tests, contracts. "
    "Use only the facts below, do not read the repo. ONE json object only: " + '{{"files": ["path", ...]}}\n\nCHANGED:\n'
)


def _changed_defs(defs, added):
    """[(line, name)] of definitions whose span (up to the next definition) holds an added line: the nearest definition at or before each added line."""
    out = []
    defs = sorted(defs)  # spans need line order; the outline is not always sorted
    for i, (ln, name) in enumerate(defs):
        nxt = defs[i + 1][0] if i + 1 < len(defs) else float("inf")
        if any(x < nxt and y >= ln for x, y in added):
            out.append((ln, name))
    return out


def _defs_text(defs):
    return " ".join(f"{n}@{ln}" for ln, n in defs[:MAX_DEFS])


def _file_line(f, added, new, changed):
    """`path +ranges  new: name@line ...  changed: name@line ...` for one changed file; tests only get a `(test)` mark."""
    ranges = ",".join(f"{x}-{y}" if x != y else str(x) for x, y in added[:6]) or "none"
    if is_test(f):
        return f"{f} +{ranges}  (test)"
    return f"{f} +{ranges}" + (f"  new: {_defs_text(new)}" if new else "") + (f"  changed: {_defs_text(changed)}" if changed else "")


def _sym_line(repo, f, sym):
    used, text = uses_of(repo, f, sym)
    used = sorted(used)  # lp nav refs order is not stable between runs
    if not used:
        return f"  {'~' if text else ''}{sym}: 0 files (no other use: possibly unused)"
    tail = ": " + ", ".join(used[:MAX_REFS]) + (f" +{len(used) - MAX_REFS}" if len(used) > MAX_REFS else "")
    return f"  {'~' if text else ''}{sym}: {len(used)} files" + tail


def _file_section(repo, f, added, nsym, syms=None):
    """-> (lines, nsym) for one file, or (None, nsym) when `lp nav` has no outline for it. SYMS, a dict, receives {file: [new names]}."""
    outline = lp(repo, "nav", "outline", f).splitlines()
    if not outline:
        return None, nsym
    new = definitions(outline, lambda ln: any(x <= ln <= y for x, y in added))  # definitions that start on an added line
    new_names = {n for _ln, n in new}
    changed = (
        [] if is_test(f) else [d for d in _changed_defs(definitions(outline), added) if d[1] not in new_names]
    )  # existing definitions with an added line in their body
    lines = [_file_line(f, added, new, changed)]
    if syms is not None:
        syms[f] = [n for _ln, n in new]
    for _ln, sym in [*new, *changed]:
        if nsym >= MAX_SYMS or is_test(f):
            break
        nsym += 1
        lines.append(_sym_line(repo, f, sym))
    return lines, nsym


def block_rows(pvc_text, block_paths):
    """The title line of plan-vs-changes.md plus only its rows that name one of BLOCK_PATHS (a whole path token, so `a/b.py` never matches `xa/b.py`); other paths drop out."""
    lines = pvc_text.splitlines()
    if not lines or not block_paths:
        return lines[:1]
    wanted = set(block_paths)
    keep = [lines[0]]
    keep.extend(x for x in lines[1:] if any(tok.strip(":-,`*()") in wanted for tok in x.split()))
    return keep


def _block_section(pvc_path, block_paths):
    """Inlined rows for the block's changed paths, or [] when the plan-vs-changes file is missing."""
    if not pvc_path or not os.path.isfile(pvc_path):
        return []
    text = Path(pvc_path).read_text(encoding="utf-8", errors="replace")
    return ["", f"## Plan vs changes, rows of this block's changed paths (full file: {pvc_path})", *block_rows(text, block_paths)[1:]]


def _footer(code, noout, cut):
    lines = []
    if noout:
        lines.append(
            "Changed files with no outline from `lp nav` (docs, data, assets, or a language it has no server for; read the diff): "
            + ", ".join(noout[:AUDIT_FOOTER_LIST_MAX])
            + (f" (+{len(noout) - AUDIT_FOOTER_LIST_MAX})" if len(noout) > AUDIT_FOOTER_LIST_MAX else "")
        )
    if cut:
        lines.append(f"(stopped after {BUDGET_S}s: remaining files not listed)")
    if len(code) > MAX_FILES:
        lines.append(f"(+{len(code) - MAX_FILES} more changed code files not listed)")
    return lines


def _refresh_index(workspace):
    """Same refresh as `plan.py run` (search.ctx_config.ensure_index) so the lookups see the merged code; never raises, Strata is not needed."""
    if not workspace:
        return
    try:
        from search.ctx_config import ensure_index

        ensure_index(workspace)
    except Exception as ex:  # noqa: BLE001  # KEEP: best effort: a missing module, bad pipeline.json or failing lp only costs the refresh
        swallowed("audit_context.ensure_index", ex)


def _log_event(out, **fields):
    """The `context-audit` stat line in the stage's metrics.jsonl (next to the audit-context.md file); never raises."""
    try:
        from pipeline.util import append_jsonl

        d = os.path.dirname(os.path.abspath(out))
        append_jsonl(os.path.join(d, METRICS_LOG), {"ev": "context-audit", "ts": time.time(), "stage": os.path.basename(d), **fields})
    except Exception as ex:  # noqa: BLE001  # KEEP: fail open on purpose
        swallowed("audit_context.metrics", ex)


def _names(text):
    """The `files` list of the json object in TEXT, [] when there is none or it is not a list of strings."""
    try:
        files = json.JSONDecoder().raw_decode(text[text.index("{") :])[0].get("files", [])
    except (ValueError, AttributeError):
        return []
    return [x for x in files if isinstance(x, str)] if isinstance(files, list) else []


def _fallback_prompt(repo, changed, syms):
    """The fallback session's prompt: the `lp nav` refs and the files `lp find` names for each changed symbol (at most MAX_SYMS), then the changed paths."""
    rows, n = [], 0
    for f, names in sorted(syms.items()):
        for sym in names:
            if n >= MAX_SYMS:
                break
            n += 1
            rows.append(_sym_line(repo, f, sym))
            rows.append("  find: " + ", ".join(listed_files(lp(repo, "find", f"who uses {sym}")))[:FALLBACK_FIND_CHARS])
    return FALLBACK_ASK.format(n=FALLBACK_LINES) + "\n".join(changed) + "\nLP:\n" + "\n".join(rows)


def _run_session(args, repo):
    """One headless claude session in REPO -> its usage dict (see pipeline.session.session)."""
    from pipeline import session

    return session.session(args, repo)


def _meter_session(out, u):
    """The fallback session's usage as one metrics row (agent audit-context) in the stage's metrics.jsonl; never raises."""
    try:
        from pipeline import metrics

        d = os.path.dirname(os.path.abspath(out))
        c = SimpleNamespace(stage=os.path.basename(d), wave="", metrics=os.path.join(d, METRICS_LOG), cost=0.0, sess=[])
        metrics.session_line(c, AUDIT_CONTEXT_AGENT, AUDIT_CONTEXT_AGENT, CONTEXT_FALLBACK_MODEL, u, task=AUDIT_CONTEXT_AGENT)
    except Exception as ex:  # noqa: BLE001  # KEEP: fail open on purpose: a metrics error never fails the audit
        swallowed("audit_context.meter", ex)


def _fallback_related(repo, changed, syms, run=None, meter=lambda u: None):
    """-> the "Related, unchanged" file lines from one headless Haiku session, or None when the session fails (the caller keeps RELATED_DOWN). METER gets the session usage."""
    try:
        from pipeline import claude

        args = claude.claude_args(None, CONTEXT_FALLBACK_MODEL, None, _fallback_prompt(repo, changed, syms), run_dir=repo, max_turns=CONTEXT_FALLBACK_TURNS)
        u = (run or _run_session)(args, repo)
        meter(u)
        if u.get("error"):
            return None
        names = _names(u.get("result") or "")
    except Exception as ex:  # noqa: BLE001  # KEEP: best effort: a runner failure or timeout only costs the section
        swallowed("audit_context.fallback", ex)
        return None
    seen = [n for n in dict.fromkeys(names) if n not in changed and os.path.isfile(os.path.join(repo, n))]
    return [f"- {n}" for n in seen[:FALLBACK_LINES]]


def _related(repo, changed, syms, workspace, run=None, meter=lambda u: None):
    """-> (lines, status): the "Related, unchanged" section from the local model, lazily imported; status is ok|none, or fallback when the local model is down and the Haiku session answered, down when it failed too."""
    try:
        from localmodel import related_files
        from search.ctx_config import ctx_config

        cfg = ctx_config(workspace) if workspace else None
        found = related_files.related_unchanged(repo, changed, syms, cfg)
    except Exception as ex:  # noqa: BLE001  # KEEP: best effort: no Strata, no module, a bad answer
        swallowed("audit_context.related", ex)
        found = None
    if found is None:
        found = _fallback_related(repo, changed, syms, run, meter)
        if found is None:
            return [RELATED_DOWN], "down"
        return ["", "## Related, unchanged (files outside the diff a change can break; each checked by a file-exists hit)"] + (
            found or ["(none verified)"]
        ), "fallback" if found else "none"
    return ["", "## Related, unchanged (files outside the diff a change can break; local model, each checked by a symbol or module-name hit)"] + (
        found or ["(none verified)"]
    ), "ok" if found else "none"


def _slice_lines(slices: Slices) -> list[str]:
    """The diff slice files beside this file, each with the paths it holds, and the paths left out; [] when there are none."""
    if not slices.parts and not slices.left_out:
        return []
    lines = ["Diff slices, beside this file (the whole stage diff, code files first, test files last; read these instead of git diff):"]
    lines += [f"- {name}: {', '.join(paths)}" for name, paths in slices.parts]
    if slices.left_out:
        lines.append("Left out of the slices (past the total size; read them with git diff): " + ", ".join(slices.left_out))
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--verdict", action="store_true")
    ap.add_argument("--workspace", default=None, help="folder of pipeline.json: refresh the index of its repos before the lookups (best effort)")
    ap.add_argument("--no-model", action="store_true", help="skip the local-model 'Related, unchanged' section")
    ap.add_argument("--plan-vs-changes", default=None, help="plan-vs-changes.md: its path is named, and only its rows for the --block paths are inlined")
    ap.add_argument("--block", default="", help="comma-separated changed paths of the audited block (with --plan-vs-changes)")
    a = ap.parse_args(argv)
    _refresh_index(a.workspace)
    ch = added_ranges(a.repo, a.base, a.head)
    part_chars, max_chars = slice_settings(a.workspace)
    slices = write_slices(a.repo, a.base, a.head, os.path.dirname(os.path.abspath(a.out)), part_chars, max_chars)
    code, noout = sorted(ch), []
    lines = [
        f"# Audit context ({a.base}..{a.head}): {len(ch)} changed files",
        "Exact `lp nav` answers, no model. new = definitions on added lines (name@line); `sym`: refs in other files; `~` = word search, not verified as the same symbol.",
    ]
    lines += _slice_lines(slices)
    syms: dict = {}
    nsym, t0, cut = 0, time.time(), False
    for f in code[:MAX_FILES]:
        if time.time() - t0 > BUDGET_S or sum(map(len, lines)) > MAX_CHARS:
            cut = True
            break
        section, nsym = _file_section(a.repo, f, ch[f], nsym, syms)
        if section is None:
            noout.append(f)  # no section for a file `lp nav` knows nothing about
            continue
        lines += section
    lines += _footer(code, noout, cut)
    lines += _block_section(a.plan_vs_changes, [p for p in a.block.split(",") if p])
    if not a.no_model:
        rel, status = _related(a.repo, sorted(ch), syms, a.workspace, meter=functools.partial(_meter_session, a.out))
        lines += rel
        _log_event(a.out, chars=sum(map(len, lines)), files=len(ch), related=max(len(rel) - 2, 0) if status in ("ok", "fallback") else 0, related_status=status)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    Path(a.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(("VERDICT: DONE\n" if a.verdict else "") + f"audit-context: {len(code) - len(noout)} of {len(ch)} files with outline, {nsym} symbols -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(exit_code("audit_context", main))
