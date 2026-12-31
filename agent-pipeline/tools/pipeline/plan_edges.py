"""Which tasks of a stage must run one after the other. `task_conflict` is the one rule for two tasks that touch the same file: the plan check and the
scheduler both ask it. `needless-edge:` (an error) names the `depends` edges of a task for which a script sees no reason; the planner states the need or
removes the edge, no script does. It is an error only for a plan whose planner was asked for the reasons (`record_asked`), a warning for an older one."""

import fnmatch
import os
import re
from pathlib import Path, PurePath

from . import gitx, worktree_base
from . import plan_files as pf
from .configuration import AFFECTED_TEST_CMD_KEY, ENV_EDGE_REASONS, METRICS_LOG, NEEDS_SEP, project
from .configuration.event_causes import EVENT_EDGE_REASONS_KEY
from .file_commands import is_test_file
from .plan_wave_chain import depends_closure
from .shared_lists import is_shared_list
from .stagedir import workspace_of
from .task_text import done_block, field, field_block
from .util import append_jsonl, now, only_docs, read_jsonl, read_text, write_text

NEEDLESS_PREFIX = "needless-edge: "
OLD_PREFIX = "needless-edge-old: "  # the same finding in a plan whose planner was not asked for reasons
EV_PLAN_ASK = "plan-ask"  # metrics.jsonl event: what the planner of this stage folder was asked for
EDGE_RULE = (  # in every brief that asks for a plan; `record_asked` goes with it
    "Every `--depends` edge needs a reason the check can see: the two tasks share a Predicted source file, or the later task names a file or symbol of the "
    "earlier one (name it on `Inputs:`). For any other edge the check fails (`needless-edge:`): state the need, or remove the edge when there is none."
)
OLD_HINT = "This plan is older than the rule: nothing fails."
ASKED_ENV = {ENV_EDGE_REASONS: "1"}  # the env of a planner session with EDGE_RULE in its brief
READ_FIELDS = ("Inputs", "Needs")  # any file named here is a stated need: also a test file, a docs file or a shared list
_NOT_NAMED = re.compile(r"(?i)^(?:Predicted paths|Affected tests|Scope|Depends)\s*:")  # lines that list files without a need for them
_MIN_STEM = 5  # a shorter file stem (`main`, `api`) in a source file names too many things
_WORD_SEP = re.compile(r"[\s,;:`'\"()\[\]{}<>|=]+")
_CODE_SPAN = re.compile(r"`([^`\s]+)`")
_CODE_NAME = re.compile(r"\b[^\W\d]\w*(?:_\w+|[a-z0-9][A-Z]\w*)\b")  # snake_case or camelCase: no word of prose
_MIN_NAME = 3  # a shorter code span (`-m`, `id`) names no symbol


def test_commands(workspace):
    """-> the project's test command setting: its patterns help to tell a test file (file_commands.is_test_file)."""
    return project(workspace).get(AFFECTED_TEST_CMD_KEY)


def task_conflict(m1, m2, test_cmd) -> tuple[str, str] | None:
    """-> the first overlapping path pair of two path_modes lists that orders their two tasks, else None: plan_files.wave_conflict, where a test file or
    a docs file orders nothing unless a side marks it `(mass)`. Tasks that both edit one meet at the merge. TEST_CMD: `test_commands` of the
    project; without its patterns the file name alone would say what a test is (`openapi.spec.yaml`), so a test file then orders like any other."""
    return pf.wave_conflict(m1, m2, lambda path: (isinstance(test_cmd, dict) and is_test_file(test_cmd, path)) or only_docs([path]))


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
        self._texts: dict[str, str] = {}

    def _makes_symbol(self, name) -> bool:
        if name not in self._on_base:
            self._repos = self._repos or [self.repo, *(os.path.join(self.repo, r) for r in worktree_base.nested_repos(self.repo))]
            self._on_base[name] = any(gitx.try_text(r, "grep", "-l", "-w", "-F", "-e", name) for r in self._repos)
        return not self._on_base[name]

    def _source(self, tid) -> list[str]:
        """-> the files TID writes that are neither tests nor docs nor shared lists."""
        return [p for p in self.writes[tid] if not (is_test_file(self.test_cmd, p) or only_docs([p]) or is_shared_list(p))]

    def has_reason(self, dep, later) -> bool:
        """True when a script can see why LATER waits for DEP: their paths conflict (task_conflict), LATER names a file or symbol of DEP, LATER writes only
        tests or docs and DEP writes source, or a source file LATER edits already mentions a source file of DEP."""
        return (
            task_conflict(self.modes[dep], self.modes[later], self.test_cmd) is not None
            or self._names_file(dep, later)
            or (bool(self._source(dep)) and not self._source(later))
            or self._names_symbol(dep, later)
            or self._code_mentions(dep, later)
        )

    def _names_file(self, dep, later) -> bool:
        """True when an Inputs or Needs line of LATER names a file DEP writes, any other line a source file DEP writes, or Pattern, Test or Done a file DEP
        makes. A shared list named outside Inputs and Needs is no reason: every task rewrites it, and plan_depends asks for no edge either."""
        text = self.texts[later]
        read = _words(" ".join(v.partition(NEEDS_SEP)[0] for name in READ_FIELDS for v in field(text, name)))
        named = _words("\n".join(x for x in text.splitlines() if not _NOT_NAMED.match(x)))
        checked = _words(self._checked_text(text))
        makes = [p for p in self.writes[dep] if not is_shared_list(p) and not os.path.exists(os.path.join(self.repo, p))]
        return any(_names_path(words, p) for words, paths in ((read, self.writes[dep]), (named, self._source(dep)), (checked, makes)) for p in paths)

    @staticmethod
    def _checked_text(text) -> str:
        """-> the Pattern, Test and Done values of a task file: what its work is checked against."""
        return " ".join([*field(text, "Pattern"), *field_block(text, "Test"), *done_block(text)])

    def _names_symbol(self, dep, later) -> bool:
        """True when Inputs, Needs, Pattern, Test or Done of LATER names a symbol DEP makes: one its title, Goal or Done names and the checkout lacks."""
        text, own = self.texts[later], self.texts[dep]
        named = " ".join([*(v for name in READ_FIELDS for v in field(text, name)), self._checked_text(text)])
        work = " ".join([own.partition("\n")[0], *field_block(own, "Goal"), *done_block(own)])
        shared = {s for s in _symbols(work) if re.search(rf"(?<![\w-]){re.escape(s)}(?![\w-])", named)}
        return any(self._makes_symbol(s) for s in sorted(shared))

    def _code_mentions(self, dep, later) -> bool:
        """True when a source file LATER edits, as it is in the checkout, mentions the name (without its extension) of a source file DEP writes: an import."""
        stems = {s for p in self._source(dep) if len(s := PurePath(p).stem) >= _MIN_STEM}
        if not stems:
            return False
        mention = re.compile(rf"(?<=[/.\"'\s])(?:{'|'.join(map(re.escape, sorted(stems)))})(?=[\"'.;,)\s])")
        return any(mention.search(self._code(p)) for p in self._source(later))

    def _code(self, path) -> str:
        """-> the text of PATH in the checkout, "" for a folder, a new file or a file that is no text."""
        if path not in self._texts:
            file = Path(self.repo, path)
            self._texts[path] = file.read_text(encoding="utf-8", errors="replace") if file.is_file() else ""
        return self._texts[path]

    def is_judged(self, dep, later) -> bool:
        """True when the edge LATER -> DEP can be judged: two tasks of the stage that list what they write, neither of them started (a started task keeps
        its order, and what it made may be in the checkout by now). A manual step and a missing task are not judged."""
        return all(self.writes.get(t) and t not in self.started for t in (dep, later))

    def needless(self) -> dict[str, list[str]]:
        """-> {task: its dependencies with no reason}, in task order."""
        found = {e["id"]: [dep for dep in e["depends"] if self.is_judged(dep, e["id"]) and not self.has_reason(dep, e["id"])] for e in self.ents}
        return {tid: deps for tid, deps in found.items() if deps}

    def without(self, tid, gone) -> list[str]:
        """-> the depends of TID once the edges to GONE are removed: the others, and each task it waited for only through GONE and has a reason to wait for."""
        deps = {e["id"]: e["depends"] for e in self.ents}
        before = depends_closure(self.ents)
        kept = [x for x in deps[tid] if x not in gone]
        held = set(kept).union(*(before.get(x, ()) for x in kept))
        for dep in sorted(before[tid], key=lambda t: (-len(before.get(t, ())), t)):  # the last in the chain first: it brings the others along
            if dep not in held and dep not in (*gone, tid) and self.is_judged(dep, tid) and self.has_reason(dep, tid):
                kept.append(dep)
                held |= {dep, *before.get(dep, ())}
        return kept


def record_asked(d) -> None:
    """Note in stage folder D that its plan comes from a planner that was asked for a reason per edge (EDGE_RULE was in its brief). Called when the planner
    has reported: a session that died leaves an older plan an older plan."""
    append_jsonl(os.path.join(d, METRICS_LOG), {"ev": EV_PLAN_ASK, "ts": now(), EVENT_EDGE_REASONS_KEY: True})


def reasons_asked(d) -> bool:
    """True when the plan of stage folder D comes from a planner that was asked for the edge reasons, or this is a command of that planner's own session."""
    return bool(os.environ.get(ENV_EDGE_REASONS)) or any(r.get(EVENT_EDGE_REASONS_KEY) for r in read_jsonl(os.path.join(d, METRICS_LOG), quiet=True))


def with_inputs(text, paths) -> str:
    """-> the `Inputs:` value of task file TEXT with PATHS added to what it holds."""
    return ", ".join(dict.fromkeys([*(x for v in field(text, "Inputs") for x in pf.csv(v)), *paths]))


def state_need(d, ents, dep, later, repo) -> bool:
    """Name the files DEP writes on the `Inputs:` line of LATER when nothing else says why it waits for DEP. -> True when the line was written."""
    edges = StageEdges(d, ents, repo)
    if not edges.is_judged(dep, later) or edges.has_reason(dep, later):
        return False
    text = edges.texts[later]
    write_text(os.path.join(d, later + ".md"), pf.set_task_field(text, later, "inputs", with_inputs(text, edges.writes[dep])))
    return True


def needless_edge_problems(d, ents, repo) -> list[str]:
    """-> one line per task of ENTS with `depends` edges that have no reason (StageEdges.has_reason): a `needless-edge:` error, or a warning in a plan whose
    planner was not asked for reasons."""
    asked = reasons_asked(d)
    edges = StageEdges(d, ents, repo)
    return [
        f"{NEEDLESS_PREFIX if asked else OLD_PREFIX}{tid}: no reason seen for its edge to "
        + "; to ".join(f"{x} (writes {', '.join(edges.writes[x])})" if len(deps) > 1 or not asked else x for x in deps)
        + f". {_advice(edges, tid, deps) if asked else OLD_HINT}"
        for tid, deps in edges.needless().items()
    ]


def _advice(edges, tid, deps) -> str:
    """-> what the planner does about the edges of TID to DEPS: one command that states all needs, and the ones that remove the edges."""
    edit = f"cs-plan edit-task --id {tid[5:]}"
    files = with_inputs(edges.texts[tid], dict.fromkeys(p for x in deps for p in edges.writes[x]))
    kept = ",".join(x.removeprefix("task-") for x in edges.without(tid, deps))
    return (
        f'Decide edge by edge. {tid} needs that work: state it, `{edit} --field inputs --value "{files}"` (this replaces the line: leave out the files it does '
        f'not need). It does not: remove the edge, `{edit} --depends ""`' + (f", then set the others again, `{edit} --depends {kept}`" if kept else "")
    )
