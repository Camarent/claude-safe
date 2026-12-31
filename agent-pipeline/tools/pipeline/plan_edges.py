"""Which tasks of a stage must run one after the other. `task_conflict` is the one rule for two tasks that touch the same file: the plan check and the
scheduler both ask it. `needless-edge:` (an error) names a `depends` edge with no reason a script can verify; `drop_needless` removes such edges. Both hold
only for a plan whose planner was asked for the reasons (`record_asked`); in an older plan the finding is a warning and no edge is dropped."""

import fnmatch
import os
import re

from . import gitx, worktree_base
from . import plan_files as pf
from .configuration import AFFECTED_TEST_CMD_KEY, METRICS_LOG, NEEDS_SEP, project
from .configuration.event_causes import EVENT_EDGE_REASONS_KEY
from .file_commands import is_test_file
from .plan_rows import entries_to_write
from .plan_wave_chain import depends_closure
from .shared_lists import is_shared_list
from .stagedir import workspace_of
from .task_text import done_block, field, field_block
from .util import append_jsonl, now, only_docs, read_jsonl, read_text

NEEDLESS_PREFIX = "needless-edge: "
OLD_PREFIX = "needless-edge-old: "  # the same finding in a plan whose planner was not asked for reasons
EV_PLAN_ASK = "plan-ask"  # metrics.jsonl event: what the planner of this stage folder was asked for
EDGE_RULE = (  # in every brief that asks for a plan; `record_asked` goes with it
    "Every `--depends` edge needs a reason the check can see: the two tasks share a Predicted source file, or the later task names a file or symbol of the "
    "earlier one (`Inputs:`, `Pattern:`, `Test:`, `Done:`; a file the earlier task only changes: `Inputs:`). Any other edge fails the check (`needless-edge:`)."
)
DROP_HINT = "Only when there is no need, drop the edge: `cs-plan check --fix` drops every edge still listed here, so state the real needs first"
OLD_HINT = "This plan is older than the rule: the edge stays and nothing fails"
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


def record_asked(d) -> None:
    """Note in stage folder D that the planner started now is asked for a reason per edge (EDGE_RULE is in its brief)."""
    append_jsonl(os.path.join(d, METRICS_LOG), {"ev": EV_PLAN_ASK, "ts": now(), EVENT_EDGE_REASONS_KEY: True})


def reasons_asked(d) -> bool:
    """True when the plan of stage folder D comes from a planner that was asked for the edge reasons. A plan of an older version has no such record."""
    return any(r.get(EVENT_EDGE_REASONS_KEY) for r in read_jsonl(os.path.join(d, METRICS_LOG), quiet=True))


def needless_edge_problems(d, ents, repo) -> list[str]:
    """-> one line per `depends` edge of ENTS that has no reason (StageEdges.has_reason): a `needless-edge:` error, or a warning in a plan whose planner was
    not asked for reasons."""
    asked = reasons_asked(d)
    prefix, drop = (NEEDLESS_PREFIX, DROP_HINT) if asked else (OLD_PREFIX, OLD_HINT)
    return [
        f"{prefix}{later} depends on {dep}, but they share no source file and {later} names no file or symbol {dep} makes. If the need is real, "
        f"state it: name the file on the `Inputs:` line (`cs-plan edit-task --id {later[5:]} --field inputs --value PATH`). {drop}"
        for dep, later in StageEdges(d, ents, repo).needless()
    ]


def drop_needless(d, repo) -> list[str]:
    """Remove the needless edges of stage folder D. A task that so loses the way to an earlier task it has a reason to wait for depends on that task itself,
    so only orders without a reason go. -> one line per edge removed and added."""
    if not reasons_asked(d):  # a need nobody was asked to write down must not go
        return []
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
