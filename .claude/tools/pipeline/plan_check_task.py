"""plan.py check, per-task part: the lint of one task file, its Predicted paths, Test lines, anchors and refs. pipeline.plan_check re-exports these names."""

import fnmatch
import glob
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import gitx, task_text
from .cite_check import _bare_hits, _cite_msg, _resolve_bare, cites, named_msg
from .configuration import (
    CITE_BACKTICK_FILE_RE,
    CITE_PATTERN_SYMBOL_RE,
    CITE_SYMBOL_BEFORE_RE,
    PLAN_TEST_SCAN_SKIP_DIRS,
    SCOPE_TEST_RE,
    TASKS_FILE,
    WORK_DIR,
    project,
    repo_dir,
    tool_setting,
)
from .plan_commands import command_findings
from .plan_files import (
    PATH_DIRS,
    PATH_NAME,
    paths_in,
    task_affected_tests,
    task_outputs,
)
from .plan_rules import (
    _transitive_deps,
    nested_repo,
)
from .shellwords import split_commands
from .stagedir import workspace_of
from .util import TOOLS, read_text
from .worktree import nested_repos


def _lint(text, repo=None, git=None):
    sys.path.insert(0, TOOLS)
    import brieflint

    return brieflint.lint(text, repo, git)


ANCHOR_RE = re.compile(rf"(?<![\w./-])({PATH_DIRS}+{PATH_NAME}\.\w+):(\d+)")


def _workspace(d):
    """The dir holding .work (where pipeline.json lives)."""
    return workspace_of(d)


def _work_root(d):
    """The main-tree `.work` dir of the workspace that holds task file dir D."""
    return os.path.join(_workspace(d), WORK_DIR)


def _in_work_root(d, p):
    """True when path P is absolute and lies under the workspace `.work` dir (scratch output, outside git)."""
    if not os.path.isabs(p):
        return False
    root = os.path.normpath(_work_root(d))
    full = os.path.normpath(p)
    return full == root or full.startswith(root + os.sep)


def repo_of(d) -> str:
    """Public name of _repo_root (plan.py dryrun)."""
    return _repo_root(d)


def _repo_root(d):
    """Repo the stage works in: pipeline.json `repo` next to .work, else the dir holding .work."""
    top = _workspace(d)
    return repo_dir(top, project(top))


TEST_FILE_RE = re.compile(SCOPE_TEST_RE)
SYMBOL_RE = re.compile(r"`([A-Za-z_][\w]{3,})`")
SKIP_DIRS = PLAN_TEST_SCAN_SKIP_DIRS  # kept as a name: plan_check re-exports it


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


def check_test_refs(d, tid, repo) -> list[str]:
    """Problems for one task file: a test file outside Predicted paths that mentions a `symbol` of the task's Goal/Done, so the dev may have to update it and would stop (BLOCKED)."""
    text = read_text(os.path.join(d, tid + ".md"))
    predicted = [p.rstrip("/") for p in paths_in(text)]
    syms = _task_symbols(text)
    if not syms or not predicted:
        return []
    rx = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(syms))) + r")\b")
    probs = []
    for path, rel in _unplanned_test_files(repo, predicted, text):
        try:
            hit = rx.search(Path(path).read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
        if hit:
            probs.append(f"{tid}: test {rel} mentions `{hit[0]}` but is not in Predicted paths (add it, or say why it stays)")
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
        for tok in cmd.replace("`", " ").split():
            if tok.startswith(("-", "/")) or "/" not in tok or not re.search(r"[*?]|\.\w+$", tok):
                continue  # an option, an absolute tool path, a bare word or a directory
            if not glob.glob(os.path.join(repo, tok)) and not any(fnmatch.fnmatch(x, tok) for x in made):
                probs.append(f"{tid}: Test path {tok} matches no file and no Predicted path creates one (check the extension and directory)")
    return probs


AFFECTED_PATH_RE = re.compile(r"[\w.-]+(?:/[\w.-]+)*\.\w+")


def _basename_in_repo(repo, name) -> bool:
    """True when a file called `name` exists anywhere under the repo (affected.py prints bare names relative to its tests dir)."""
    for _, dirs, files in os.walk(repo):
        dirs[:] = [x for x in dirs if x != ".git"]
        if name in files:
            return True
    return False


def check_affected_missing(d, tid, repo) -> list[str]:
    """Problems for one task file: an `Affected tests:` path that is not a file in the repo and not under the task's Predicted paths (a Predicted path is created by the task, so it is no miss). A bare name (no `/`, as affected.py prints it) counts as found when a file of that name exists under the repo. A word without a file extension (`none`, prose) is not a path and gives nothing."""
    text = read_text(os.path.join(d, tid + ".md"))
    predicted = [p.rstrip("/") for p in paths_in(text)]
    probs = []
    for item in task_affected_tests(text).split(","):
        words = item.replace("`", " ").split()
        if not words or not AFFECTED_PATH_RE.fullmatch(words[0]):
            continue
        tok = words[0]
        if any(tok == p or tok.startswith(p + "/") for p in predicted):
            continue
        if "/" not in tok and _basename_in_repo(repo, tok):
            continue
        if not os.path.exists(os.path.join(repo, tok)):
            probs.append(
                f"{tid}: Affected tests path {tok} is not in the repo and not in Predicted paths (fix the path, or list the test file in Predicted paths)"
            )
    return probs


AFFECTED_PIN_CAP = 5  # most `affected-pin:` warnings one task gets
CLI_ADD_RE = re.compile(r"\b(?:add|new)\b[^.;\n]*?(--[a-z][\w-]*)", re.IGNORECASE)


def _test_files(repo):
    """Yield (path, rel) of each test file under REPO (the SCOPE_TEST_RE names), the plan's skip dirs left out."""
    for root, dirs, files in os.walk(repo):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), repo)
            if TEST_FILE_RE.search(rel):
                yield os.path.join(root, f), rel


def _runs_test(rel, tokens) -> bool:
    """True when a Test:/Affected tests: word TOKENS runs the file REL: its path, its bare name, or a glob that matches it."""
    base = os.path.basename(rel)
    return any(t in (rel, base) or ("*" in t and (fnmatch.fnmatch(rel, t) or fnmatch.fnmatch(base, t))) for t in tokens)


def _pin_names(text) -> set[str]:
    """Names a task adds: Outputs basenames plus new plain names (no `/`, no extension) its Goal:/Done: lines create."""
    names = {os.path.basename(p) for p in task_outputs(text)}
    return names | {n for n in _created_names(text) if "/" not in n and "." not in n}


def _test_pin_warnings(repo, names, tokens, tid) -> list[str]:
    """`affected-pin:` warnings for each test file that pins a NAME but is run by no Test:/Affected tests: TOKEN."""
    probs = []
    rx = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(names))) + r")\b")
    for path, rel in _test_files(repo):
        if _runs_test(rel, tokens):
            continue
        try:
            hit = rx.search(Path(path).read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
        if hit:
            probs.append(
                f"affected-pin: {tid}: test {rel} pins `{hit[0]}` but no Test: or Affected tests: line runs it (run it, or name it under Affected tests)"
            )
        if len(probs) >= AFFECTED_PIN_CAP:
            break
    return probs


def _cli_pin_warning(text, affected, tid) -> list[str]:
    """The `affected-pin:` warning when Goal:/Done: adds a `--flag` and Affected tests: names no test file that builds the args namespace."""
    goal = " ".join(value for _, value in task_text.lines(text, "Goal", "Done"))
    flag = CLI_ADD_RE.search(goal)
    if flag and not any(TEST_FILE_RE.search(w) for w in affected):
        return [f"affected-pin: {tid}: adds CLI argument {flag[1]} but names no test under Affected tests: that builds its args namespace"]
    return []


def check_affected_pins(d, tid, repo) -> list[str]:
    """`affected-pin:` warnings (never fail a check): a test file names an Outputs path or a name the task adds, and no Test: or Affected tests: word runs that file; or the task adds a `--flag` and names no test file under Affected tests: that builds its args namespace."""
    text = read_text(os.path.join(d, tid + ".md"))
    affected = task_affected_tests(text).replace("`", " ").replace(",", " ").split()
    tokens = [w.strip("\"'()") for w in " ".join(task_text.field(text, "Test")).split() + affected]
    names = _pin_names(text)
    probs = _test_pin_warnings(repo, names, tokens, tid) if names else []
    return probs + _cli_pin_warning(text, affected, tid)


CREATE_RE = re.compile(r"\b(?:add|new|create)\s+(?:(?:a|an|the)\s+)?(`[^`]+`|[\w./-]+)", re.IGNORECASE)


def _created_names(text):
    """Names the Goal:/Done: lines ask to add: a backticked word, or a path-like word (with `/` or an extension)."""
    names = set()
    for _, value in task_text.lines(text, "Goal", "Done"):
        for m in CREATE_RE.finditer(value):
            raw = m.group(1)
            name = raw.strip("`")
            if raw.startswith("`") or "/" in name or re.search(r"\.\w+$", name):
                names.add(name)
    return names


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
    for name in sorted(_created_names(text)):
        hit = _exists_hit(repo, predicted, name)
        if hit:
            probs.append(f"{tid}: `{name}` already exists at {hit} (the Goal asks to add it; change the task or name a new one)")
    return probs


CITE_LINE_FIELDS = ("Goal", "Done", "Pattern")  # the task fields whose cites must exist (or be predicted by this task or a task it depends on)


def _in_tree(repo, path):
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
    for dep in _transitive_deps(ents, tid):
        allowed |= set(paths_in(read_text(os.path.join(d, dep + ".md"))))
    probs = []
    for name, value in task_text.lines(text, *CITE_LINE_FIELDS):
        for path, line, end, before in _field_cites(name, value):
            short = _short_msg(repo, path)
            if short:
                probs.append(f"{tid}: {short}")
            elif _in_tree(repo, path):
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
        if _in_work_root(d, p):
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


PATH_FIELD_RE = re.compile(r"(?im)^(?:Predicted paths|Pattern|Test):\s*(.*)$")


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
    if not name or os.path.normpath(repo) == os.path.normpath(_workspace(d)):
        return []
    text = read_text(os.path.join(d, tid + ".md"))
    hits = [h for line in PATH_FIELD_RE.findall(text) for h in [_repo_prefixed(line, name)] if h]
    return [f"{tid}: path starts with `{name}/` ({hits[0]}...): the dev runs in the {name} root, use repo-relative paths without that prefix"] if hits else []


WORK_OUTPUT_RE = re.compile(r"(?im)^(?:Predicted paths|Done):\s*(.*)$")
RELATIVE_WORK_RE = re.compile(r"(?<![\w./-])\.work/[\w./-]+")


def check_work_paths(d, tid) -> list[str]:
    """Problems for one task file: a relative `.work/` output path in Predicted paths / Done. A scout or dev task runs in a job worktree that is deleted afterwards, so such an output is lost; the absolute main-tree path is required."""
    text = read_text(os.path.join(d, tid + ".md"))
    hits = [m[0] for line in WORK_OUTPUT_RE.findall(text) for m in [RELATIVE_WORK_RE.search(line)] if m]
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
