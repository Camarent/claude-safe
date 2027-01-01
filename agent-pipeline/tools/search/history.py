"""Earlier tasks as a search signal: the title of every planned task in the stage folders under .work, with the files the task really edited
(the `scope` events in metrics.jsonl). A project without such records has empty tables and the signal is silent."""

import contextlib
import glob
import json
import os
import re
from collections import Counter
from pathlib import Path

from pipeline.configuration import METRICS_LOG, TASKS_FILE, WORK_DIR

TITLE_RE = re.compile(r"^\s*- (?:\[[ xX]\] )?(task-\d+\w*) (.+?)(?= - (?:owner|review|type|depends)\b|$)", re.M)
TIME_RE = re.compile(r'"ts": ?(\d+(?:\.\d+)?)')
ALWAYS = float("inf")
SIMILAR_TASKS = 20  # earlier tasks whose files count for one question
FILES_KEPT = 60  # files one history list holds
WIDE_TASK_FILES = 12  # a task that edited more files than this says nothing about which files belong together
SEEDS = 8  # best files so far whose earlier companions are looked up

TABLES = """create table if not exists past_sources(path text primary key, stamp text);
    create table if not exists past_tasks(id integer primary key, source text, title text, at real);
    create table if not exists past_files(task int, path text);
    create index if not exists past_file_path on past_files(path);
    create index if not exists past_file_task on past_files(task);
    create virtual table if not exists past_words using fts5(body, tokenize='porter unicode61');"""


def _main_checkout(root) -> str:
    """The checkout that the linked git worktree ROOT belongs to (its .git is a file: `gitdir: CHECKOUT/.git/worktrees/NAME`); ROOT itself when it is none."""
    try:
        gitdir = Path(root, ".git").read_text(encoding="utf-8").strip().removeprefix("gitdir: ")
    except OSError:  # a folder (the repo itself), or no git at all
        return root
    store, _, name = gitdir.rpartition("/.git/worktrees/")
    return store if name else root


def records_dir(root) -> str | None:
    """The WORK_DIR folder of the repo ROOT; a job worktree has none of its own and uses the one of its checkout. Never the one of a project around the repo."""
    top = os.path.abspath(root)
    for place in (top, _main_checkout(top)):
        if os.path.isdir(os.path.join(place, WORK_DIR)):
            return os.path.join(place, WORK_DIR)
    return None


def _stamp(metrics) -> str:
    """Changes when METRICS or the task list beside it changes."""
    out = []
    for f in (metrics, os.path.join(os.path.dirname(metrics), TASKS_FILE)):
        with contextlib.suppress(OSError):  # a stage without a task list
            st = os.stat(f)
            out.append(f"{st.st_mtime_ns}:{st.st_size}")
    return " ".join(out)


def _edited_files(metrics) -> dict[str, tuple[set[str], float | None]]:
    """{task id: (files it edited, when)} from the scope events of one METRICS file. An event without a time has the one of the last event that has one."""
    out: dict[str, tuple[set[str], float | None]] = {}
    at = None
    with open(metrics, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if found := TIME_RE.search(line):
                at = float(found[1])
            if '"scope"' not in line:
                continue
            with contextlib.suppress(ValueError, TypeError, AttributeError):  # a half-written line of a running stage
                e = json.loads(line)
                if e.get("ev") == "scope" and e.get("edited"):
                    before, _ = out.get(str(e.get("task")), (set(), None))
                    out[str(e.get("task"))] = before | set(map(str, e["edited"])), at
    return out


def _forget(con, source) -> None:
    ids = [(i,) for (i,) in con.execute("select id from past_tasks where source=?", (source,))]
    con.executemany("delete from past_files where task=?", ids)
    con.executemany("delete from past_words where rowid=?", ids)
    con.execute("delete from past_tasks where source=?", (source,))
    con.execute("delete from past_sources where path=?", (source,))


def _learn(con, source, words) -> None:
    """Store the titled tasks of the stage whose metrics file is SOURCE."""
    try:
        edited = _edited_files(source)
        titles = dict(TITLE_RE.findall(Path(os.path.dirname(source), TASKS_FILE).read_text(encoding="utf-8", errors="replace")))
    except OSError:  # no task list, or a folder removed meanwhile: nothing to learn from it
        return
    for task, (files, at) in edited.items():
        if task in titles:
            tid = con.execute("insert into past_tasks(source, title, at) values (?,?,?)", (source, titles[task], at)).lastrowid
            con.execute("insert into past_words(rowid, body) values (?,?)", (tid, " ".join(words(titles[task]))))
            con.executemany("insert into past_files values (?,?)", [(tid, f) for f in sorted(files)])


def refresh(con, root, words) -> None:
    """Bring the task tables of index CON up to date with the records of ROOT's project. Only changed stages are read again. WORDS(text) -> search words."""
    folder = records_dir(root)
    found = [f for g in ("*", os.path.join("*", "phases", "*")) for f in glob.glob(os.path.join(glob.escape(folder), g, METRICS_LOG))] if folder else []
    known = dict(con.execute("select path, stamp from past_sources"))
    for gone in known.keys() - set(found):
        _forget(con, gone)
    for source in found:
        stamp = _stamp(source)
        if known.get(source) != stamp:
            _forget(con, source)
            _learn(con, source, words)
            con.execute("insert into past_sources values (?,?)", (source, stamp))


def _known_at(con, before) -> set[int]:
    """The tasks that were done before the time BEFORE; one whose time is not known counts only without a limit."""
    return {t for (t,) in con.execute("select id from past_tasks where ? or at < ?", (before == ALWAYS, before))}


def files_of_similar_tasks(con, match, before=ALWAYS) -> list[str]:
    """Files that the tasks done BEFORE, whose titles match the full-text query MATCH, edited, best first.
    A task that edited many files says less about each."""
    score: Counter[str] = Counter()
    known = _known_at(con, before)
    hits = con.execute("select rowid, -bm25(past_words) from past_words where past_words match ? order by 2 desc", (match,)).fetchall()
    for task, weight in [h for h in hits if h[0] in known][:SIMILAR_TASKS]:
        files = [p for (p,) in con.execute("select path from past_files where task=?", (task,))]
        for p in files:
            score[p] += weight / len(files) ** 0.5
    return [p for p, _ in score.most_common(FILES_KEPT)]


def edited_together(con, files, before=ALWAYS) -> list[str]:
    """Files that the tasks done BEFORE edited together with the first SEEDS of FILES, best first. A file that is edited all the time counts less."""
    times: dict[str, int] = {}
    known = _known_at(con, before)

    def tasks_of(path):
        return [t for (t,) in con.execute("select task from past_files where path=?", (path,)).fetchall() if t in known]

    def often(path):
        if path not in times:
            times[path] = len(tasks_of(path))
        return (times[path] + 1) ** 0.5

    score: Counter[str] = Counter()
    for rank, seed in enumerate(files[:SEEDS], 1):
        for task in tasks_of(seed):
            company = [p for (p,) in con.execute("select path from past_files where task=?", (task,))]
            if len(company) <= WIDE_TASK_FILES:
                for p in company:
                    if p != seed:
                        score[p] += 1 / len(company) ** 0.5 / often(seed) / often(p) / rank
    return [p for p, _ in score.most_common(FILES_KEPT)]
