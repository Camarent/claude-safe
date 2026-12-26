"""plan.py check, per-task part: the lint of one task file, its Predicted paths, Test lines, anchors and refs. pipeline.plan_check re-exports these names."""

import fnmatch
import glob
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

from . import gitx, task_text
from .cite_check import _bare_hits, _cite_msg, _resolve_bare, cites, named_msg
from .configuration import (
    CITE_BACKTICK_FILE_RE,
    CITE_PATTERN_SYMBOL_RE,
    CITE_SYMBOL_BEFORE_RE,
    MAX_TEST_REF_FILES,
    TASKS_FILE,
    WORK_DIR,
    project,
    repo_dir,
    tool_setting,
)
from .plan_check_doc_links import check_doc_links
from .plan_check_network import check_network_need
from .plan_check_ops_record import check_ops_record
from .plan_check_scope import check_cleanup_test, check_done_scope
from .plan_check_task_rules import (  # the affected-pin group; re-exported, plan_check imports it from here
    AFFECTED_PIN_CAP as AFFECTED_PIN_CAP,
)
from .plan_check_task_rules import (
    CLI_ADD_RE as CLI_ADD_RE,
)
from .plan_check_task_rules import (
    CREATE_RE as CREATE_RE,
)
from .plan_check_task_rules import (
    SKIP_DIRS,
    TEST_FILE_RE,
    created_names,
)
from .plan_check_task_rules import (
    check_affected_pins as check_affected_pins,
)
from .plan_check_task_rules import (
    cli_pin_warning as cli_pin_warning,
)
from .plan_check_task_rules import (
    pin_names as pin_names,
)
from .plan_check_task_rules import (
    runs_test as runs_test,
)
from .plan_check_task_rules import (
    test_files as test_files,
)
from .plan_check_task_rules import (
    test_pin_warnings as test_pin_warnings,
)
from .plan_check_test_lines import check_test_lines
from .plan_commands import command_findings
from .plan_entry_paths import AFFECTED_PATH_RE as AFFECTED_PATH_RE
from .plan_entry_paths import _basename_in_repo as _basename_in_repo
from .plan_entry_paths import check_affected_entries
from .plan_files import (
    PATH_DIRS,
    PATH_NAME,
    paths_in,
)
from .plan_finding_fmt import mentions_msg
from .plan_rules import nested_repo
from .plan_rules_gates import transitive_deps
from .shellwords import split_commands
from .stagedir import workspace_of
from .util import TOOLS, read_text
from .worktree import nested_repos


def lint(text, repo=None, git=None) -> list[str]:
    sys.path.insert(0, TOOLS)
    import brieflint

    return brieflint.lint(text, repo, git)


ANCHOR_RE = re.compile(rf"(?<![\w./-])({PATH_DIRS}+{PATH_NAME}\.\w+):(\d+)")


def workspace(d) -> str:
    """The dir holding .work (where pipeline.json lives)."""
    return workspace_of(d)


def _work_root(d):
    """The main-tree `.work` dir of the workspace that holds task file dir D."""
    return os.path.join(workspace(d), WORK_DIR)


def in_work_root(d, p) -> bool:
    """True when path P is absolute and lies under the workspace `.work` dir (scratch output, outside git)."""
    if not os.path.isabs(p):
        return False
    root = os.path.normpath(_work_root(d))
    full = os.path.normpath(p)
    return full == root or full.startswith(root + os.sep)


def repo_of(d) -> str:
    """Public name of repo_root (plan.py dryrun)."""
    return repo_root(d)


def repo_root(d) -> str:
    """Repo the stage works in: pipeline.json `repo` next to .work, else the dir holding .work."""
    top = workspace(d)
    return repo_dir(top, project(top))


SYMBOL_RE = re.compile(r"`([A-Za-z_][\w]{3,})`")


def _task_symbols(text):
    """The `symbols` named on the Goal:/Done: lines of a task file."""
    heads = [line for line in text.splitlines() if line.startswith("# ")]
    return {m for line in heads + [v for _, v in task_text.lines(text, "Goal", "Done")] for m in SYMBOL_RE.findall(line)}


def _unplanned_test_files(repo, predicted, text):
    """Yield (path, rel) of each test file under REPO outside the Predicted paths and not named in the task text."""
    for root, dirs, files in os.walk(repo):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), repo)
            if not TEST_FILE_RE.search(rel) or any(rel == p or rel.startswith(p + "/") for p in predicted) or rel in text:
                continue  # `rel in text`: the brief names the test file (e.g. "stays unchanged because ..."), so the planner already decided
            yield os.path.join(root, f), rel


DEFINED_NAME_RE = re.compile(r"^(?:(?:def|class)\s+(\w+)|(\w+)\s*=(?!=))", re.M)  # a name defined at line start: def, class or NAME =


def _defined_symbols(repo, predicted):
    """Names the task defines: def/class/NAME = lines of its Predicted source files (not tests), plus each Predicted path's file stem."""
    names = {os.path.splitext(os.path.basename(p))[0] for p in predicted}
    for p in predicted:
        full = os.path.join(repo, p)
        if os.path.isfile(full) and not TEST_FILE_RE.search(p):
            names.update(a or b for a, b in DEFINED_NAME_RE.findall(read_text(full)))
    return names


def check_test_refs(d, tid, repo) -> list[str]:
    """Problems for one task file: a test file outside Predicted paths that mentions a symbol the task defines (or a Predicted file stem) in its Goal/Done, so the dev may have to update it and would stop (BLOCKED). A symbol in more than MAX_TEST_REF_FILES test files is generic and skipped; 0 turns that skip off."""
    text = read_text(os.path.join(d, tid + ".md"))
    predicted = [p.rstrip("/") for p in paths_in(text)]
    syms = _task_symbols(text) & _defined_symbols(repo, predicted)
    if not syms or not predicted:
        return []
    rx = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(syms))) + r")\b")
    seen = []  # (rel, symbols of the task that the test file mentions)
    for path, rel in _unplanned_test_files(repo, predicted, text):
        try:
            seen.append((rel, set(rx.findall(Path(path).read_text(encoding="utf-8", errors="ignore")))))
        except OSError:
            continue
    files_per_sym = Counter(s for _, found in seen for s in found)
    generic = {s for s, n in files_per_sym.items() if MAX_TEST_REF_FILES and n > MAX_TEST_REF_FILES}
    probs = []
    for rel, found in seen:
        kept = sorted(found - generic)
        if kept:
            probs.append(mentions_msg(tid, rel, kept[0]))
    return probs[:5]


def check_test_globs(d, tid, repo) -> list[str]:
    """Problems for one task file: a `Test:` path or glob that matches no file in the repo and that no Predicted path would create (the run is empty, qrun exits 3 and the dev stops BLOCKED)."""
    text = read_text(os.path.join(d, tid + ".md"))
    tests = task_text.field(text, "Test")
    if not tests:
        return []
    made = paths_in(text)
    from .tasks import parse_tasks  # local: keeps the import graph as it was

    deps = {t["id"]: t.get("depends", []) for t in parse_tasks(os.path.join(d, TASKS_FILE))}
    todo, seen = list(deps.get(tid, [])), set()
    while todo:  # a path that a task this one depends on creates counts as created (transitive)
        dep = todo.pop()
        if dep in seen:
            continue
        seen.add(dep)
        made = made + paths_in(read_text(os.path.join(d, dep + ".md")))
        todo += deps.get(dep, [])
    probs = []
    for cmd in tests:
        # a `$(...)` substitution runs a helper (`$(scripts/dev/pg.sh env)`): its words are not test paths
        for word in re.sub(r"\$\([^)]*\)", " ", cmd.replace("`", " ")).split():
            tok = word.strip("'\"")  # a quoted path (`bash -c '... tests/x.py'`) names the same file
            if tok.startswith(("-", "/")) or "/" not in tok or not re.search(r"[*?]|\.\w+$", tok):
                continue  # an option, an absolute tool path, a bare word or a directory
            if not glob.glob(os.path.join(repo, tok)) and not any(fnmatch.fnmatch(x, tok) for x in made):
                probs.append(f"{tid}: Test path {tok} matches no file and no Predicted path creates one (check the extension and directory)")
    return probs


def check_affected_missing(d, tid, repo) -> list[str]:
    """`affected-entry:` problems of task TID's `Affected tests:` entries, judged against the task's own Predicted paths alone (plan_entry_paths.check_affected_entries; check_stage judges them against every task's)."""
    return check_affected_entries(d, tid, repo, paths_in(read_text(os.path.join(d, tid + ".md"))))


def _exists_hit(repo, predicted, name):
    """`file:line` where NAME already exists: a file at that repo path, or a def/class of NAME in a Predicted path."""
    if "/" in name or re.search(r"\.\w+$", name):
        return f"{name}:1" if os.path.isfile(os.path.join(repo, name)) else None
    rx = re.compile(rf"^\s*(?:def|class)\s+{re.escape(name)}\b", re.MULTILINE)
    for p in predicted:
        full = os.path.join(repo, p)
        if not os.path.isfile(full):
            continue
        if shutil.which("lp"):  # the code index is the first choice when it is installed
            r = subprocess.run(["lp", "nav", "def", p, name], cwd=repo, capture_output=True, text=True, check=False, timeout=tool_setting("LP_NAV_TIMEOUT_S"))
            hit = re.search(r"^(\S+?):(\d+)", r.stdout, re.MULTILINE)
            if r.returncode == 0 and hit:
                return f"{hit[1]}:{hit[2]}"
        try:
            text = Path(full).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        m = rx.search(text)
        if m:
            line = text.count("\n", 0, m.start()) + 1
            return f"{p}:{line}"
    return None


def check_exists(d, tid, repo) -> list[str]:
    """Problems for one task file: a name its Goal/Done asks to add (file, def or class) that already exists, so the dev would redo finished work."""
    text = read_text(os.path.join(d, tid + ".md"))
    predicted = [p.rstrip("/") for p in paths_in(text)]
    probs = []
    for name in sorted(created_names(text)):
        hit = _exists_hit(repo, predicted, name)
        if hit:
            probs.append(f"{tid}: `{name}` already exists at {hit} (the Goal asks to add it; change the task or name a new one)")
    return probs


CITE_LINE_FIELDS = ("Goal", "Done", "Pattern")  # the task fields whose cites must exist (or be predicted by this task or a task it depends on)


def in_tree(repo, path) -> bool:
    """True when path is a file of the tree (a bare file name is looked up in the tree as cite_check does)."""
    return os.path.isfile(os.path.join(repo, _resolve_bare(repo, path)))


def _short_msg(repo, path):
    """-> the `cite-short:` message when a bare file name (no directory) resolves to a file in a subdirectory or to 2+ files of the tree; None when it names the one root file or no file."""
    hits = _bare_hits(repo, path)
    if not hits or hits == [path]:
        return None
    return f"cite-short: {path} has no directory and the tree has {', '.join(hits)}; cite the full path"


def _field_cites(name, value) -> list[tuple]:
    """The (path, line, end, before) cites of one task field: its `path:line` cites and backticked files; a `Pattern: path symbol` adds its file with the symbol as `before` and no line."""
    found = list(cites(value))
    sym = CITE_PATTERN_SYMBOL_RE.match(value) if name == "Pattern" else None  # `Pattern: path symbol`: a file and a symbol, no line
    if sym:
        found.append((sym[1], None, None, f"`{sym[2]}` "))
    found += [(m[1], None, None, "") for m in CITE_BACKTICK_FILE_RE.finditer(value) if not sym or m[1] != sym[1]]
    return found


def _in_tree_msg(repo, tid, name, path, line, end, before) -> str | None:
    """-> the problem of a cite whose file is in the tree, or None. A cite that names a symbol is checked by the symbol; a Done cite is checked by it even with a line (its line is no finding); a bare cite with no line and no symbol is not checked."""
    named = CITE_SYMBOL_BEFORE_RE.search(before)
    if named and (line is None or name == "Done"):
        return named_msg(repo, f"{tid} cites {path}", path, named[1])
    if line is None:
        return None
    return _cite_msg(repo, f"{tid} cites {path}:{line}", path, line, end, before)


def check_cite_exists(d, tid, repo, ents) -> list[str]:
    """Problems for one task file: a `path:line` cite or backticked file in its Goal/Done/Pattern lines whose file is not in the tree and is not a Predicted path of this task or of a task it depends on (an earlier wave); a bare file name that is not at the tree root (`cite-short`); a cite of an existing file must hold the backticked symbol before it (cite_check._cite_msg); a `Pattern: path symbol` must name a symbol that file holds, and a Done cite that names a symbol is checked by the symbol, not its line (cite_check.named_msg)."""
    text = read_text(os.path.join(d, tid + ".md"))
    allowed = set(paths_in(text))
    for dep in transitive_deps(ents, tid):
        allowed |= set(paths_in(read_text(os.path.join(d, dep + ".md"))))
    probs = []
    for name, value in task_text.lines(text, *CITE_LINE_FIELDS):
        for path, line, end, before in _field_cites(name, value):
            short = _short_msg(repo, path)
            if short:
                probs.append(f"{tid}: {short}")
            elif in_tree(repo, path):
                msg = _in_tree_msg(repo, tid, name, path, line, end, before)
                if msg:
                    probs.append(f"{tid}: {msg}")
            elif path not in allowed:
                shown = f"{name}: {value}"[:120]
                probs.append(f"{tid}: cite-missing: {path} is not in the tree and no task of this task's dependencies lists it in Predicted paths: {shown}")
    return probs


def check_test_commands(d, tid, repo, produced) -> list[str]:
    """Problems and `cmd:` warnings for one task file's `Test:` command: its executable and path arguments must exist (in the repo or the nested repo the task edits) or be made by the plan. See plan_commands.command_findings."""
    text = read_text(os.path.join(d, tid + ".md"))
    tests = task_text.field(text, "Test")
    if not tests:
        return []
    repos = nested_repos(repo)
    nested = sorted({os.path.join(repo, n) for n in (nested_repo(repo, p, repos) for p in paths_in(text)) if n})
    probs = []
    for cmd in tests:
        probs += command_findings(f"{tid} Test", cmd.replace("`", " "), repo, produced, nested)
    return probs


LEAD_MARK = "lead-verified"  # a Done: or Test: line with this word (outside a code span) is run by the driver after the dev, never by the dev
_CODE_SPAN = re.compile(r"`[^`]*`")


def _marked(value) -> bool:
    """True when the field VALUE holds the lead-verified marker word outside backtick code spans."""
    return LEAD_MARK in _CODE_SPAN.sub("", value)


def is_lead_verified(line) -> bool:
    """True for a `Done:` or `Test:` line whose marker word sits outside backtick code spans (a marker quoted in a code span is not a marker)."""
    return any(_marked(value) for _, value in task_text.lines(line, "Done", "Test"))


def lead_verified_lines(text) -> list[str]:
    """The `Done:` and `Test:` lines of a task file marked lead-verified."""
    return [ln for ln in text.splitlines() if is_lead_verified(ln)]


def check_test_quoting(d, tid) -> list[str]:
    """Problems for one task file: a `Test:` line whose `-e`/`-c` expression is not quoted (bash parses its parentheses and the run dies before the code starts)."""
    probs = []
    for cmd in task_text.field(read_text(os.path.join(d, tid + ".md")), "Test"):
        hit = re.search(r"\s-[ec]\s+([^\s\"'][^\s]*\()", cmd)
        if hit:
            probs.append(f"{tid}: Test line has an unquoted -e/-c expression `{hit[1]}` (put it in double quotes)")
    return probs


def check_git_paths(d, tid, repo) -> list[str]:
    """Problems for one task file: a Predicted path whose nearest existing parent is in no git work tree (the dev cannot commit there and stops with BLOCKED "no git repo")."""
    probs = []
    for p in paths_in(read_text(os.path.join(d, tid + ".md"))):
        if in_work_root(d, p):
            continue  # the stage's scratch output under <workspace>/.work: never in git, no commit needed
        anc = os.path.normpath(os.path.join(repo, p))
        while not os.path.isdir(anc) and os.path.dirname(anc) != anc:
            anc = os.path.dirname(anc)
        try:
            r = gitx.run(anc, "rev-parse", "--is-inside-work-tree")
            ok = r.returncode == 0
        except (OSError, subprocess.TimeoutExpired):  # git missing or hung: report the path, do not crash the check
            ok = False
        if not ok:
            probs.append(f"{tid}: Predicted path {p} is in no git repo (the dev cannot commit it): drop it or move that work out of the task")
    return probs


def check_denied_commands(d, tid, denied) -> list[str]:
    """Problems for one task file: a `Test:` command that starts with one of the sandbox-denied prefixes (pipeline.json `preflight_denied`, e.g. "rustup", "chmod", "./tool build"); the dev would be denied and stop BLOCKED. [] when the list is unset."""
    if not denied:
        return []
    probs = []
    for cmd in task_text.field(read_text(os.path.join(d, tid + ".md")), "Test"):
        for part in split_commands(cmd.replace("`", " "), amp=False, newline=False):
            words = part.strip()
            hit = next((x for x in denied if words == str(x) or words.startswith(str(x) + " ")), None)
            if hit:
                probs.append(f"{tid}: Test runs `{hit}`, which the sandbox denies: move it to a script the driver runs or drop it")
    return probs


MAX_WARNINGS = 25
WARN_COUNT_RE = re.compile(r"(?i)\b(\d+)\s+(?:\w+\s+){0,2}warnings?\b")


def check_warning_count(d, tid) -> list[str]:
    """`size:` warning (never fails a check): the Goal names more than MAX_WARNINGS warnings to fix, so the dev may run out of budget; split by file."""
    text = read_text(os.path.join(d, tid + ".md"))
    lines = text.splitlines()
    # the heading (title) stands in when there is no Goal line
    goals = task_text.field(text, "Goal")
    goal = goals[0] if goals else next((line for line in lines if line.startswith("# ")), "")
    n = max((int(m[1]) for m in WARN_COUNT_RE.finditer(goal)), default=0)
    return [f"size: {tid}: Goal names {n} warnings (> {MAX_WARNINGS}): split the task by file or module"] if n > MAX_WARNINGS else []


PATH_FIELD_RE = re.compile(r"(?im)^(?:Pattern|Test):\s*(.*)$")


def _repo_prefixed(line, name):
    """The first `name/x` (x a path character) in `line` that does not continue a longer path, else ''."""
    head = name + "/"
    i = line.find(head)
    while i != -1:
        before = line[i - 1] if i else ""
        after = line[i + len(head) : i + len(head) + 1]
        if not (before.isalnum() or before in ("_", ".", "/", "-")) and (after.isalnum() or after in ("_", ".", "-")) and after:
            return head + after
        i = line.find(head, i + 1)
    return ""


def check_repo_prefix(d, tid, repo) -> list[str]:
    """Problems for one task file: a path in Predicted paths / Pattern / Test starting with the repo directory name (`myrepo/...`). The dev runs in a worktree rooted at the repo, so such a path does not exist there."""
    name = os.path.basename(os.path.normpath(repo))
    if not name or os.path.normpath(repo) == os.path.normpath(workspace(d)):
        return []
    text = read_text(os.path.join(d, tid + ".md"))
    hits = [h for line in [", ".join(paths_in(text)), *PATH_FIELD_RE.findall(text)] for h in [_repo_prefixed(line, name)] if h]
    return [f"{tid}: path starts with `{name}/` ({hits[0]}...): the dev runs in the {name} root, use repo-relative paths without that prefix"] if hits else []


WORK_OUTPUT_RE = re.compile(r"(?im)^Done:\s*(.*)$")
RELATIVE_WORK_RE = re.compile(r"(?<![\w./-])\.work/[\w./-]+")


def check_work_paths(d, tid) -> list[str]:
    """Problems for one task file: a relative `.work/` output path in Predicted paths / Done. A scout or dev task runs in a job worktree that is deleted afterwards, so such an output is lost; the absolute main-tree path is required."""
    text = read_text(os.path.join(d, tid + ".md"))
    hits = [m[0] for line in [", ".join(paths_in(text)), *WORK_OUTPUT_RE.findall(text)] for m in [RELATIVE_WORK_RE.search(line)] if m]
    if not hits:
        return []
    stage = os.path.basename(os.path.normpath(d))
    main = os.path.join(_work_root(d), stage)
    return [f"{tid}: output `{hits[0]}` is a relative .work path: the task worktree is deleted afterwards, so use the absolute main-tree path {main}/..."]


def _suffix_matches(repo, short):
    """-> the tracked files of REPO that end with `/short`; [] when REPO is no git work tree."""
    try:
        r = gitx.run(repo, "ls-files", "-z")
    except (OSError, subprocess.TimeoutExpired):
        return []
    if r.returncode:
        return []
    return [f for f in r.stdout.split("\0") if f.endswith("/" + short)]


def _resolve_short(repo, f, tid, line):
    """-> the repo-relative path for a short anchor path F when exactly one tracked file ends with it (prints a `warn:` naming the full path), else ''."""
    hits = _suffix_matches(repo, f)
    if len(hits) != 1:
        return ""
    print(f"warn: {tid}: anchor {f}:{line} is not repo-relative; use {hits[0]}:{line}", file=sys.stderr)
    return hits[0]


def check_refs(d, tid, repo) -> list[str]:
    """Problems for one task file: an anchor `path/file.ext:N` whose file is missing or shorter than N lines (stale since the plan was written). New files in Predicted paths are fine."""
    text = read_text(os.path.join(d, tid + ".md"))
    probs = []
    for f, line in sorted(set(ANCHOR_RE.findall(text))):
        full = os.path.join(repo, f)
        if not os.path.isfile(full):
            if any(f == p.rstrip("/") or f.startswith(p.rstrip("/") + "/") for p in paths_in(text)):
                continue  # the task creates it
            short = _resolve_short(repo, f, tid, line)
            if not short:
                probs.append(f"{tid}: anchor {f}:{line}: file not found in {repo}")
                continue
            full = os.path.join(repo, short)
        try:
            with open(full, encoding="utf-8", errors="replace") as fh:
                n = sum(1 for _ in fh)
        except OSError:
            continue
        if int(line) > n:
            probs.append(f"{tid}: anchor {f}:{line}: file has only {n} lines")
    return probs


def check_new_rules(d, tid, repo) -> list[str]:
    """Problems of one task from the plan-check rules added by the pipeline-hardening stage: docs links, Test grep brackets, lead-only ops records, network need, contradictory test scope."""
    return (
        check_doc_links(d, tid, repo)
        + check_test_lines(d, tid, repo)
        + check_ops_record(d, tid, repo)
        + check_network_need(d, tid, repo)
        + check_done_scope(d, tid)
        + check_cleanup_test(d, tid, repo, is_lead_verified)
    )
