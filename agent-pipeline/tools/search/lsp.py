#!/usr/bin/env python3
"""IDE-style code navigation for agents: one-shot client for the language servers in the image.

  lsp.py def|refs|hover FILE LINE[:COL] | FILE SYMBOL     where is it defined / who uses it / type+doc
  lsp.py outline FILE                                     symbols in one file
  lsp.py symbols NAME [--lang py|js|ts|cpp|rs|go]     where is NAME defined, project-wide (search index, else ctags: exact, prefix, substring)
  lsp.py diag FILE                                        type/compile errors in one file

Positions are 1-based. Give a SYMBOL name instead of LINE:COL and the first whole-word match in FILE is used.
Servers: pyright (py), tsc --lsp (TypeScript 7 native, js/ts), clangd (c/cpp, needs compile_commands.json), rust-analyzer (rs), gopls (go).
Output is `path:line:col  text`, paths relative to the project root (nearest .git / config file above FILE, else cwd).
Exit 0 = no server for that file type (def/refs/hover/outline: a hint to use Grep or Read), 3 = server failed. diag: never a false clean: NOT CHECKED (exit 3) if nothing was checked; falls back to py_compile / node --check. `lp nav` runs these ops on the warm pool (lsp_pool.py); this file is the per-call fallback and the path for `symbols`."""

import contextlib
import difflib
import os
import re
import sqlite3
import subprocess
import sys

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
# lsp.py also runs as a script (python -I search/lsp.py): the tools root is not on sys.path before the insert above
from pipeline.configuration import IMPORTED_KIND, NAV_SKIP_DIRS, OUTLINE_IN, VALUE_KINDS, tool_setting  # the tools root is on sys.path (inserted above)
from pipeline.util import swallowed

from search import ask_code, ask_index, checkouts, ctags
from search.lsp_client import EXT, NAV_TREE_SKIP, Client, path, poll, root_of, uri

KIND = {
    5: "class",
    6: "method",
    9: "ctor",
    10: "enum",
    11: "interface",
    12: "function",
    13: "variable",
    14: "const",
    22: "member",
    23: "struct",
    2: "module",
    8: "field",
    7: "property",
}


def locs(res):
    out = []
    for r in res if isinstance(res, list) else [res] if res else []:
        u, rg = (r["targetUri"], r.get("targetSelectionRange") or r["targetRange"]) if "targetUri" in r else (r["uri"], r["range"])
        out.append((path(u), rg["start"]["line"] + 1, rg["start"]["character"] + 1))
    return sorted(set(out))


def show(items, root):
    for f, lineno, c in items:
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                text = fh.read().split("\n")[lineno - 1].strip()[:110]
        except OSError:
            text = ""
        print(f"{os.path.relpath(f, root)}:{lineno}:{c}  {text}")
    if not items:
        print("(none)")


def position(f, spec):
    if re.fullmatch(r"\d+(:\d+)?", spec):
        lineno, _, c = spec.partition(":")
        return int(lineno), int(c or 1)
    with open(f, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    for i, line in enumerate(text.split("\n"), 1):
        m = re.search(r"(?<![\w$])" + re.escape(spec) + r"(?![\w$])", line)
        if m:
            return i, m.start() + 1
    names = file_symbols(text)
    shown = f"; symbols in the file: {', '.join(names)}" if names else "; no declarations found in the file"
    sys.exit(f"symbol '{spec}' not found in {f}{shown}")


DECL = re.compile(r"^\s*(?:(?:export|pub|async|static)\s+)*(?:def|class|function|fn|struct|enum|trait|impl|const|let|var|type)\s+([A-Za-z_$][\w$]*)")


def file_symbols(text, limit=5):
    """First LIMIT distinct declared names in TEXT (a regex over common declaration keywords, not a parser)."""
    names = []
    for line in text.split("\n"):
        m = DECL.match(line)
        if m and m.group(1) not in names:
            names.append(m.group(1))
            if len(names) == limit:
                break
    return names


def missing_file_hint(f):
    """Message for a path that does not exist: the nearest existing name in its folder, else how to search."""
    d = os.path.dirname(f) or "."
    near = difflib.get_close_matches(os.path.basename(f), os.listdir(d), n=1) if os.path.isdir(d) else []
    if near:
        return f"{f}: no such file; nearest existing path: {os.path.join(os.path.dirname(f), near[0])}"
    return f'{f}: no such file; search for it with lp find "<question>"'


CTAGS_LANG = {"py": "Python", "js": "JavaScript", "ts": "TypeScript", "cpp": "C,C++", "rs": "Rust", "go": "Go"}


def below_skipped(f, root):
    """True when F sits in a NAV_SKIP_DIRS folder below ROOT. Judged by the path relative to ROOT, so a ROOT inside such a folder is searched."""
    return any(part in NAV_SKIP_DIRS for part in os.path.relpath(f, root).split(os.sep)[:-1])


def _enters(name) -> bool:
    """False for a folder no symbol or text search reads."""
    return name not in NAV_TREE_SKIP and name not in NAV_SKIP_DIRS


SYMBOL_PATIENCE_S = 0.3  # wait for another process that updates the index; a full scan takes about a second


def _index_hits(q, root, lang) -> list:
    """Symbols that match Q from the project's search index, brought up to date first (only changed files are parsed again). [] when the project has no
    index yet (building one takes longer than one scan), when another process is updating it, when it cannot be read, or when it knows no such name."""
    top = ask_code.find_root(root)
    if not ask_index.has_index(top):
        return []
    exts = tuple(e for e, language in EXT.items() if lang in (None, language))
    try:
        ask_index.refresh(top, patience=SYMBOL_PATIENCE_S)
        if ask_index.LAST["busy"]:
            return []
        with contextlib.closing(ask_index.connect(top)) as con:
            found = ctags.indexed(con, q, exts)
    except (OSError, sqlite3.Error) as ex:
        swallowed("lsp.index_hits", ex)  # a read-only checkout or a broken index: the scan answers
        return []
    hits = [(rank, os.path.join(top, f), line, kind, name) for rank, f, line, kind, name in found]
    return [h for h in hits if h[1].startswith(os.path.join(os.path.abspath(root), "")) and not below_skipped(h[1], root)]


def _scan_hits(q, root, lang) -> list:
    """Symbols that match Q from a ctags run over every file below ROOT."""
    langs = CTAGS_LANG[lang] if lang else ",".join(CTAGS_LANG.values())
    files = [os.path.join(d, n) for d, _, ns in checkouts.walk(root, _enters) for n in ns if not n.endswith(".min.js")]
    hits = []
    for t in ctags.tags(files, root, langs):
        n = t.get("name", "")
        rank = ctags.name_rank(n, q)
        if rank is not None:
            hits.append((rank, t["path"], t["line"], t.get("kind", "sym"), f"{t['scope']}::{n}" if t.get("scope") else n))
    return hits


def symbols(q, root, lang):
    """Project-wide name lookup: exact matches first, then prefix, then substring.
    The search index answers; a name it does not know is looked for with a full scan."""
    hits = _index_hits(q, root, lang) or _scan_hits(q, root, lang)
    for _rank, f, lineno, k, n in sorted(hits)[:40]:
        print(f"{os.path.relpath(f, root)}:{lineno}  {k} {n}")
    if not hits:
        print("(none)")


def word_at(f, line, col):
    with open(f, encoding="utf-8", errors="replace") as fh:
        text = fh.read().split("\n")[line - 1]
    return next((m.group(0) for m in re.finditer(r"[\w$]+", text) if m.start() < col <= m.end()), "")


GLOB_SPECIAL = re.compile(r"[][*?{}!\\]")  # characters rg reads as a pattern


def textrefs(word, root, lang, seen):
    """Word-match hits the server missed (CommonJS destructuring, globals). Marked as text, not verified."""
    if not word:  # no symbol under the cursor: rg -nw "" would match every line
        return
    globs = ["--glob=*.js", "--glob=*.mjs", "--glob=*.cjs", "--glob=*.jsx", "--glob=*.ts", "--glob=*.tsx"]
    r = subprocess.run(
        [
            "rg",
            "-nw",
            "--no-heading",
            "--column",
            *globs,
            "--glob=!node_modules",
            "--glob=!target",
            "--glob=!dist",
            *[f"--glob=!{d}" for d in sorted(NAV_SKIP_DIRS)],
            *["--glob=!/" + GLOB_SPECIAL.sub(r"\\\g<0>", d) for d in checkouts.nested(root, _enters)],
            word,
            root,
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    extra = []
    for line in r.stdout.splitlines()[:200]:
        f, lineno, c, _ = line.split(":", 3)
        if not below_skipped(f, root) and (os.path.abspath(f), int(lineno), int(c)) not in seen:
            extra.append((os.path.abspath(f), int(lineno), int(c)))
    if extra:
        print(f"# {len(extra)} more word-match hits (text search, not verified as the same symbol):")
        show(extra[:40], root)


def not_checked(f, lang, why):
    """Last resort when no language server answered: syntax-only check, or an explicit NOT CHECKED (exit 3), never a false clean."""
    cmd = [sys.executable, "-m", "py_compile", f] if lang == "py" else ["node", "--check", f] if lang == "js" else None
    if cmd:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=tool_setting("LSP_RUN_TIMEOUT_S"), check=False)
            msg = r.stderr.strip().splitlines() or [""]
            if r.returncode:
                print(f"{f}  syntax error ({'node --check' if lang == 'js' else 'py_compile'}; {why}; type errors NOT CHECKED): {msg[-1][:150]}")
                return 1
            print(f"syntax OK only ({why}); type/semantic errors NOT CHECKED")
            return 3
        except (OSError, subprocess.TimeoutExpired):  # KEEP: checker missing or hung; the NOT CHECKED line below reports it
            pass
    print(f"NOT CHECKED: {why}")
    return 3


def _cmd_symbols(a):
    i = a.index("--lang") if "--lang" in a else -1
    lang = a[i + 1] if 0 <= i < len(a) - 1 else None
    q = a[1]
    symbols(q, os.getcwd(), lang if lang in CTAGS_LANG else None)
    return 0


def _no_server(op, f):
    if op == "diag":
        print(f"NOT CHECKED: no language server for {f}")
        return 3
    print(f"no language server for {f}: use Grep or Read for this file type")
    return 0


RUST_LOAD_WAIT = 22  # seconds added to the poll budget; poll() returns as soon as the answer arrives


def _open_for(c, op, f, lang, root):
    """Open F (and, for refs, the project's other sources); return extra seconds to poll."""
    c.open(f, ts_check=(op == "diag" and lang == "js"))  # JS: in-memory // @ts-check, so no tsconfig is needed
    if op == "refs" and lang in ("js", "ts", "cpp"):  # tsc --lsp and clangd (no background index) only search files they have opened
        c.ensure_open_all(root, lang, skip=(os.path.abspath(f),))  # stat shortcut: unchanged files are not resent
        return 4 if lang == "cpp" else 0  # clangd indexes opened files in the background: poll longer instead of sleeping
    return RUST_LOAD_WAIT if lang == "rust" else 0  # rust-analyzer needs several seconds to load a crate ("content modified" until then)


def _ask_req(c, method, params, parse, enough, budget):
    """Request METHOD and parse the answer; servers answer early while the project loads, so retry until enough or the budget passes."""

    def go():  # one request per poll step: rust-analyzer answers "content modified" while it loads, poll() retries inside the budget
        try:
            return parse(c.req(method, params))
        except RuntimeError as e:
            if "content modified" not in str(e).lower():
                raise
            return []

    return poll(go, enough, budget)


def _ask_locs(c, op, f, pos, method, wait_extra, extra=None):
    """Request locations; servers answer early while the project loads, so retry until enough or the timeout."""
    params = {"textDocument": {"uri": uri(f)}, "position": pos, **(extra or {})}
    return _ask_req(c, method, params, locs, lambda r: len(r) >= (2 if op == "refs" else 1), 2.5 + wait_extra)


def _target(f, spec):
    line, col = position(f, spec)
    return line, col, {"line": line - 1, "character": col - 1}


def _cmd_def(c, a, f, lang, root):
    wait_extra = _open_for(c, "def", f, lang, root)
    _line, _col, pos = _target(f, a[2])
    show(_ask_locs(c, "def", f, pos, "textDocument/definition", wait_extra), root)
    return 0


def _cmd_refs(c, a, f, lang, root):
    wait_extra = _open_for(c, "refs", f, lang, root)
    line, col, pos = _target(f, a[2])
    r = _ask_locs(c, "refs", f, pos, "textDocument/references", wait_extra, {"context": {"includeDeclaration": True}})
    show(r, root)
    if lang in ("js", "ts"):
        textrefs(word_at(f, line, col), root, lang, set(r))
    return 0


def _hover_text(v):
    if isinstance(v, dict):
        return v.get("value", "")
    if isinstance(v, list):
        return "\n".join(x.get("value", x) if isinstance(x, dict) else x for x in v)
    return v


def _cmd_hover(c, a, f, lang, root):
    _open_for(c, "hover", f, lang, root)
    _line, _col, pos = _target(f, a[2])
    h = c.req("textDocument/hover", {"textDocument": {"uri": uri(f)}, "position": pos})
    print(_hover_text((h or {}).get("contents", "")).strip() or "(none)")
    return 0


IMPORT_HEAD = re.compile(r"\s*(import|from|use)\b|\s*export\s*(type\s*)?[{*]")  # the first line of a statement that names what other files define


def _import_lines(c, f) -> set[int]:
    """-> the lines of F (from 0) that belong to an import or a re-export: a line that opens one, a folding range that starts on such a line, and each range
    the server itself calls "imports". A server without folding ranges gives the opening lines only."""
    with open(f, encoding="utf-8", errors="replace") as source:
        heads = {n for n, line in enumerate(source) if IMPORT_HEAD.match(line)}
    try:
        folds = c.req("textDocument/foldingRange", {"textDocument": {"uri": uri(f)}}) or []
    except RuntimeError:  # the server has no folding ranges
        folds = []
    inside = (range(x["startLine"], x["endLine"] + 1) for x in folds if x.get("kind") == "imports" or x["startLine"] in heads)
    return heads.union(*inside)


def _cmd_outline(c, a, f, lang, root):
    # A file with no symbols (empty file) waits the whole budget (2.5 s + wait_extra) before rc 0: an empty answer cannot be told from "still loading".
    wait_extra = _open_for(c, "outline", f, lang, root)
    syms = _ask_req(c, "textDocument/documentSymbol", {"textDocument": {"uri": uri(f)}}, lambda r: r or [], lambda r: len(r) > 0, 2.5 + wait_extra)
    imported = _import_lines(c, f) if any(KIND.get(s["kind"]) in VALUE_KINDS for s in syms) else set()
    for s in syms:
        rg = s.get("selectionRange") or s["location"]["range"]
        kind = KIND.get(s["kind"], "sym")
        if kind in VALUE_KINDS and rg["start"]["line"] in imported:
            kind = IMPORTED_KIND  # some servers list an imported name as a variable
        inside = f"{OUTLINE_IN}{s['containerName']}" if s.get("containerName") else ""
        print(f"{rg['start']['line'] + 1}:{rg['start']['character'] + 1}  {kind} {s['name']}{inside}")
    return 0


def _print_diag(d, f, lang, root):
    if lang == "js":
        d["range"]["start"]["line"] -= 1  # undo the in-memory prefix line
    print(
        f"{os.path.relpath(f, root)}:{d['range']['start']['line'] + 1}:{d['range']['start']['character'] + 1}  {['', 'error', 'warning', 'info', 'hint'][d.get('severity', 3)]}: {d['message'].splitlines()[0][:120]}"
    )


def _pull_diags(c, f, lang):
    """Pull model first (pyright publishes nothing for a clean file): store the items in c.diags. Optional: a failure falls through to settle."""
    try:
        pulled = c.req("textDocument/diagnostic", {"textDocument": {"uri": uri(f)}}, 20) if lang in ("py", "js", "ts") else None
        if pulled and "items" in pulled:
            c.diags[uri(f)] = pulled["items"]
    except (RuntimeError, TimeoutError):  # KEEP: pull diagnostics is optional; the push settle below covers servers without it
        pass


def _cmd_diag(c, a, f, lang, root):
    _open_for(c, "diag", f, lang, root)
    _pull_diags(c, f, lang)
    if (lang not in ("py", "js", "ts") or uri(f) not in c.diags) and not c.settle(15 if lang != "rs" else 60, uri(f)):
        return not_checked(f, lang, "language server sent no diagnostics")
    ds = c.diags.get(uri(f), [])
    if lang == "js":
        ds = [d for d in ds if d["range"]["start"]["line"] >= 1]
    for d in sorted(ds, key=lambda d: d["range"]["start"]["line"]):
        _print_diag(d, f, lang, root)
    if not ds:
        print("(no diagnostics)")
    return 0


# sub-commands that talk to a language server: op -> handler(client, args, file, lang, root) -> exit code
COMMANDS = {"def": _cmd_def, "refs": _cmd_refs, "hover": _cmd_hover, "outline": _cmd_outline, "diag": _cmd_diag}


def run_op(op, a, f, lang, root, client):
    """Run one server op on CLIENT (any lifetime); return the exit code. Never reads the process cwd."""
    client.drain()
    try:
        return COMMANDS[op](client, a, f, lang, root)
    except (RuntimeError, TimeoutError, EOFError) as e:
        if op == "diag":
            return not_checked(f, lang, f"lsp error: {e}")
        print(f"lsp error: {e}")
        return 3


def main(a):
    if not a[1:] or a[0] not in (*COMMANDS, "symbols"):
        sys.exit(__doc__)
    op = a[0]
    if op == "symbols":
        return _cmd_symbols(a)
    f = a[1]
    lang = EXT.get(os.path.splitext(f)[1].lower())
    if not os.path.exists(f):
        sys.exit(missing_file_hint(f))
    if not lang:
        return _no_server(op, f)
    root = root_of(f, os.getcwd())
    try:
        c = Client(lang, root)
    except (OSError, EOFError, RuntimeError) as e:
        if op == "diag":
            return not_checked(f, lang, f"server failed to start: {e}")
        print(f"server failed to start: {e}")
        return 3
    try:
        return run_op(op, a, f, lang, root, c)
    finally:
        c.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
