"""Which tasks of a stage must run one after the other. `task_conflict` is the one rule for two tasks that touch the same file: the plan check and the
scheduler both ask it. `needless-edge:` (an error) names a `depends` edge with no reason a script can verify; `drop_needless` removes such edges."""

import fnmatch
import os
import re

from . import gitx, worktree_base
from . import plan_files as pf
from .configuration import AFFECTED_TEST_CMD_KEY, NEEDS_SEP, project
from .file_commands import is_test_file
from .plan_rows import entries_to_write
from .plan_wave_chain import depends_closure
from .shared_lists import is_shared_list
from .stagedir import workspace_of
from .task_text import done_block, field, field_block
from .util import only_docs, read_text

NEEDLESS_PREFIX = "needless-edge: "
READ_FIELDS = ("Inputs", "Needs")  # a file named here is read as the earlier task leaves it: made or changed
_WORD_SEP = re.compile(r"[\s,;:`'\"()\[\]{}<>|=]+")
_CODE_SPAN = re.compile(r"`([^`\s]+)`")
_CODE_NAME = re.compile(r"\b[^\W\d]\w*(?:_\w+|[a-z0-9][A-Z]\w*)\b")  # snake_case or camelCase: no word of prose
_MIN_NAME = 3  # a shorter code span (`-m`, `id`) names no symbol


def test_commands(workspace):
    """-> the project's test command setting: its patterns help to tell a test file (file_commands.is_test_file)."""
    return project(workspace).get(AFFECTED_TEST_CMD_KEY)


def task_conflict(m1, m2, test_cmd) -> tuple[str, str] | None:
    """-> the first overlapping path pair of two path_modes lists that orders their two tasks, else None: plan_files.wave_conflict, where a test file or
    a docs file orders nothing unless a side marks it `(mass)`. Tasks that both edit one meet at the merge. TEST_CMD: `test_commands` of the project."""
    return pf.wave_conflict(m1, m2, lambda path: is_test_file(test_cmd, path) or only_docs([path]))


def _words(text) -> set[str]:
    return {w.rstrip(".").removeprefix("./") for w in _WORD_SEP.split(text)} - {""}


def _names_path(words, path) -> bool:
    """True when one of WORDS names the repo path PATH: the path, its end (a bare file name, or a path from a folder the command changed into), the path
    under an absolute folder, a file below it when it is a folder, or a glob that matches it."""
    path = path.rstrip("/")
    for w in words:
        if w == path or w.startswith(path + "/") or (w.startswith("/") and w.endswith("/" + path)):
            return True
        if any(c in w for c in "./") and (path.endswith("/" + w) or ("*" in w and (fnmatch.fnmatch(path, w) or fnmatch.fnmatch(path, "*/" + w)))):
            return True
    return False


def _symbols(text) -> set[str]:
    """-> the code names in TEXT: a backticked word, a snake_case or a camelCase name."""
    return {s for s in (x.removesuffix("()") for x in [*_CODE_SPAN.findall(text), *_CODE_NAME.findall(text)]) if len(s) >= _MIN_NAME and "/" not in s}


class StageEdges:
    """The tasks of stage folder D and what each one writes and names. REPO is the checkout the plan starts from: a path or a symbol it lacks, and that a
    task names as its own work, is made by that task."""

    def __init__(self, d, ents, repo):
        self.ents, self.repo = ents, repo
        self.texts = {e["id"]: read_text(os.path.join(d, e["id"] + ".md")) for e in ents}
        self.modes = {e["id"]: pf.task_path_modes(d, e["id"]) for e in ents}
        self.writes = {t: [p for p, _ in self.modes[t]] + pf.task_outputs(text) for t, text in self.texts.items()}
        self.started = pf.started_tasks(d)
        self.test_cmd = test_commands(workspace_of(d))
        self._repos: list[str] = []
        self._on_base: dict[str, bool] = {}

    def _makes(self, path) -> bool:
        return not is_shared_list(path) and not os.path.exists(os.path.join(self.repo, path))

    def _makes_symbol(self, name) -> bool:
        if name not in self._on_base:
            self._repos = self._repos or [self.repo, *(os.path.join(self.repo, r) for r in worktree_base.nested_repos(self.repo))]
            self._on_base[name] = any(gitx.try_text(r, "grep", "-l", "-w", "-F", "-e", name) for r in self._repos)
        return not self._on_base[name]

    def has_reason(self, dep, later) -> bool:
        """True when a script can see why LATER waits for DEP: their paths conflict (task_conflict), an Inputs or Needs line of LATER names a file DEP
        writes, or its Pattern, Test or Done names a file or a symbol DEP makes."""
        if task_conflict(self.modes[dep], self.modes[later], self.test_cmd):
            return True
        text = self.texts[later]
        read = " ".join(v.partition(NEEDS_SEP)[0] for name in READ_FIELDS for v in field(text, name))
        named = " ".join([read, *field(text, "Needs"), *field(text, "Pattern"), *field_block(text, "Test"), *done_block(text)])
        read_words, words = _words(read), _words(named)
        if any(_names_path(read_words, p) or (self._makes(p) and _names_path(words, p)) for p in self.writes[dep] if not is_shared_list(p)):
            return True
        own_work = " ".join([self.texts[dep].partition("\n")[0], *field_block(self.texts[dep], "Goal"), *done_block(self.texts[dep])])
        shared = {s for s in _symbols(own_work) if re.search(rf"(?<![\w-]){re.escape(s)}(?![\w-])", named)}
        return any(self._makes_symbol(s) for s in sorted(shared))

    def is_judged(self, dep, later) -> bool:
        """True when the edge LATER -> DEP can be judged: two tasks of the stage that list what they write, neither of them started (a started task keeps
        its order, and what it made may be in the checkout by now). A manual step and a missing task are not judged."""
        return all(self.writes.get(t) and t not in self.started for t in (dep, later))

    def needless(self) -> list[tuple[str, str]]:
        """-> the (dependency, dependent) edges with no reason, in task order."""
        return [(dep, e["id"]) for e in self.ents for dep in e["depends"] if self.is_judged(dep, e["id"]) and not self.has_reason(dep, e["id"])]


def needless_edge_problems(d, ents, repo) -> list[str]:
    """-> one `needless-edge:` error per `depends` edge of ENTS that has no reason (StageEdges.has_reason)."""
    return [
        f"{NEEDLESS_PREFIX}{later} depends on {dep}, but they share no source file and {later} names no file or symbol {dep} makes: if it needs that work, "
        f"name the file on its `Inputs:` line (`cs-plan edit-task --id {later[5:]} --field inputs --value PATH`), else drop the edge (`cs-plan check --fix`)"
        for dep, later in StageEdges(d, ents, repo).needless()
    ]


def drop_needless(d, repo) -> list[str]:
    """Remove the needless edges of stage folder D. A task that so loses the way to an earlier task it has a reason to wait for depends on that task itself,
    so only orders without a reason go. -> one line per edge removed and added."""
    edges = StageEdges(d, pf.read_entries(d), repo)
    gone = edges.needless()
    before = depends_closure(edges.ents)
    if not gone or any(t in held for t, held in before.items()):  # a cycle has its own finding
        return []
    ents = entries_to_write(d)
    by = {e["id"]: e for e in ents}
    for dep, later in gone:
        _set_depends(by[later], [x for x in by[later]["depends"] if x != dep])
    kept = _keep_orders(edges, before, ents)
    pf.write_tasks(d, ents)
    return [f"dropped: {later} no longer depends on {dep} (no shared source file, nothing of it named)" for dep, later in gone] + kept


def _keep_orders(edges, before, ents) -> list[str]:
    """Give each task of ENTS an edge to every task it waited for (BEFORE), still has a reason to wait for, and no longer reaches. -> a line per edge."""
    order = sorted(ents, key=lambda e: (len(before[e["id"]]), int(e["id"][5:])))  # a task comes after everything it waits for
    notes = []
    for later in order:
        for dep in (e["id"] for e in reversed(order)):  # the nearest first: it may bring the others along
            lost = dep in before[later["id"]] and dep not in depends_closure(ents)[later["id"]]
            if lost and edges.is_judged(dep, later["id"]) and edges.has_reason(dep, later["id"]):
                _set_depends(later, [*later["depends"], dep])
                notes.append(f"depends: {later['id']} now depends on {dep} (it did through a dropped edge)")
    return notes


def _set_depends(entry, ids) -> None:
    entry["depends"] = entry["depends_written"] = ids
