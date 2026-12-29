"""The generated body of a stage PR: a summary, the user-visible effects from the CHANGELOG and the follow-ups.

Read from the stage folder (TASKS.md, the feature Plan.md of a phase stage, orch.jsonl, the browser-check reports) and from the
repo CHANGELOG. A missing record reads `not recorded`. No task id, phase folder name, work folder path or item number is written,
and no machine path (no absolute path of the checkout or the worktree).
"""

import glob
import os
import re

from . import early_plan_state, gitx, webskip
from .configuration.env import DEFAULT_WORKSPACE
from .configuration.gitbranch import release_branch
from .configuration.layout import ORCH_LOG, PHASES_DIR, PLAN_FILE, TASKS_FILE, WORK_DIR
from .configuration.limits import CHANGELOG_DIFF_FLAG, EV_SKIP
from .configuration.literals import tool_setting
from .configuration.project import project, repo_dir
from .configuration.public import PUBLIC_HOME_PREFIX
from .configuration.reviewer_output import REVIEWER_LINE_MARKUP, REVIEWER_LINES
from .release_changelog import SECTION_HEADING
from .stagedir import stage_root
from .tasks import row_lines
from .util import read_jsonl, read_text

NOT_RECORDED = "not recorded"
PHASE_SEPARATOR = "/phases/"  # a phase stage is `<feature>/phases/<phase>`
PLAN_GOAL_HEADING = "## Goal"
WORK_PATH = re.compile(r"(?:\.work/|\bphases/)\S*")  # a work folder or phase folder path
ITEM_NUMBER = re.compile(  # a parenthesised item tag with all its text, else a bare `item 2`, `items 18 and 11`, `items 1-8, 37`
    r"\(\s*items?\s+\d[^()]*\)|\bitems?\s+\d+(?:(?:\s*[,-]\s*|\s+(?:and|to)\s+)\d+)*\b", re.IGNORECASE
)
TASK_ID = re.compile(r"\btask-[\w-]+")
WORKSPACE_PATH = re.compile(re.escape(DEFAULT_WORKSPACE) + r"\S*")  # a workspace path, with the rest of its token


def _home_path():
    """-> the home-folder path pattern: the current home dir and the public home-folder prefix, each with the rest of its token. No home-dir alternative
    when HOME resolves to "/" (root container, where "/" + rest would eat every path) or does not resolve ("~")."""
    home = os.path.expanduser("~").rstrip("/")
    alts = [re.escape(PUBLIC_HOME_PREFIX) + r"\S*"]
    if home and home != "~":
        alts.insert(0, re.escape(home) + r"\S*")
    return re.compile("|".join(alts))


def _phase_names(root, stage):
    """-> the phase folder names of the feature of a phase stage, sorted; [] for a plain stage."""
    if PHASE_SEPARATOR not in stage:
        return []
    feature_dir = os.path.join(root, WORK_DIR, stage.partition(PHASE_SEPARATOR)[0])
    return sorted(os.path.basename(p) for p in glob.glob(os.path.join(feature_dir, PHASES_DIR, "*")) if os.path.isdir(p))


def _scrub(text, phase_names=()):
    """-> TEXT without task ids, the given phase folder names, work folder paths, home and workspace paths and item numbers; the blanks collapsed."""
    patterns = [WORK_PATH, _home_path(), WORKSPACE_PATH, ITEM_NUMBER, TASK_ID]
    if phase_names:  # a whole folder name only: `03-fixer-pr` yes, `30-day` never
        patterns.append(re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(n) for n in phase_names) + r")(?![\w-])"))
    for pattern in patterns:
        text = pattern.sub("", text)
    return re.sub(r"\s+", " ", text).strip(" ,:;-")


def _goal_and_tasks(w):
    """-> (goal, [(task id, title)]) from the stage TASKS.md; ('', []) when the file is missing."""
    goal, tasks = "", []
    text = read_text(os.path.join(w, TASKS_FILE))
    for line in text.splitlines():
        if line.strip().startswith("Goal:"):
            goal = line.strip()[len("Goal:") :].strip()
            break
    for line in row_lines(text):
        s = line.strip()
        if s.startswith("- task-"):
            tid, _, title = s[2:].partition(" ")
            tasks.append((tid, title.partition(" - ")[0].strip()))
    return goal, tasks


def _plan_goal(text):
    """-> the text under the `## Goal` heading of a feature Plan.md; '' when the heading is missing."""
    lines, inside = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            if inside:
                break
            inside = line.strip() == PLAN_GOAL_HEADING
        elif inside:
            lines.append(line)
    return " ".join(lines)


def _record_text(text):
    """-> TEXT without the lines a reviewer wrote (REVIEWER_LINES), also when wrapped in list, quote or emphasis markup: a worker record that copied reviewer output never publishes it. Kept lines are returned unchanged."""
    kept = []
    for line in text.splitlines():
        bare = REVIEWER_LINE_MARKUP.sub("", line).strip()
        if not any(p.match(bare) for p in REVIEWER_LINES):
            kept.append(line)
    return "\n".join(kept)


def _summary_source(root, stage):
    """-> (goal, [(task id, title)]) of STAGE. A phase stage takes the goal of its feature Plan.md and the task list of every phase of the feature."""
    if PHASE_SEPARATOR not in stage:
        return _goal_and_tasks(os.path.join(root, WORK_DIR, stage))
    feature_dir = os.path.join(root, WORK_DIR, stage.partition(PHASE_SEPARATOR)[0])
    tasks = []
    for tasks_file in sorted(glob.glob(os.path.join(feature_dir, PHASES_DIR, "*", TASKS_FILE))):
        phase_folder = os.path.dirname(tasks_file)
        if early_plan_state.holds_record(phase_folder):
            continue
        tasks += _goal_and_tasks(phase_folder)[1]
    return _plan_goal(_record_text(read_text(os.path.join(feature_dir, PLAN_FILE)))), tasks


def _summary(root, stage, phase_names):
    """-> the Goal text, then one bullet per task title (scrubbed); [] when neither is recorded."""
    goal, tasks = _summary_source(root, stage)
    lines = [_scrub(goal, phase_names)] if _scrub(goal, phase_names) else []
    lines += [f"- {title}" for title in (_scrub(t, phase_names) for _, t in tasks) if title]
    return lines


def _newest_section(text):
    """-> the lines of the Unreleased CHANGELOG section, else of the first (newest) version section; [] when there is none."""
    sections: list[list[str]] = []
    for line in text.splitlines():
        if line.startswith(SECTION_HEADING):
            sections.append([line])
        elif sections:
            sections[-1].append(line)
    for section in sections:
        if "unreleased" in section[0].lower():
            return section
    return sections[0] if sections else []


def _effects(root, phase_names):
    """-> the `- ` lines of the newest CHANGELOG section that the current branch adds, against the release branch of the repo; [] when none.

    `changelog_file` is contained in the repo by `git diff`: it fails for a path outside the repo, and the file is read only after that diff adds lines."""
    cfg = project(root)
    repo = repo_dir(root, cfg)
    rel = release_branch(repo, cfg)
    remote, changelog = tool_setting("GIT_REMOTE"), cfg["changelog_file"]
    base = f"{remote}/{rel}" if gitx.run(repo, "rev-parse", "--verify", "-q", f"refs/remotes/{remote}/{rel}").returncode == 0 else rel
    diff = gitx.run(repo, "diff", CHANGELOG_DIFF_FLAG, f"{base}...HEAD", "--", changelog)
    if diff.returncode:
        return []
    added = {line[1:].strip() for line in diff.stdout.splitlines() if line.startswith("+") and not line.startswith("+++")}
    lines = _newest_section(_record_text(read_text(os.path.join(repo, changelog)))) if added else []
    return [f"- {_scrub(line.strip()[2:], phase_names)}" for line in lines if line.strip() in added and line.strip().startswith("- ")]


def _follow_ups(root, stage, rows, phase_names):
    """-> the UNVERIFIED-WEB lines and the timed-out skips with their notes, scrubbed, one line each."""
    lines = [_scrub(_record_text(x), phase_names) for x in webskip.skips(root, stage)]
    notes = [_scrub(_record_text(e["note"]), phase_names) for e in rows if e.get("ev") == EV_SKIP and e.get("timed_out") and e.get("note")]
    lines += [f"SKIPPED: {note}" for note in notes if note]
    return [line for line in lines if line]


def _section(title, lines):
    return f"## {title}\n" + ("\n".join(lines) if lines else NOT_RECORDED)


def build(a_dir, stage) -> str:
    """-> the markdown body of the PR of STAGE under A_DIR; every section says `not recorded` when its record is missing."""
    root = stage_root(a_dir, stage) or a_dir
    orch = read_jsonl(os.path.join(root, WORK_DIR, stage, ORCH_LOG))
    phase_names = _phase_names(root, stage)
    return "\n\n".join(
        [
            _section("Summary", _summary(root, stage, phase_names)),
            _section("User-visible effects", _effects(root, phase_names)),
            _section("Follow-ups", _follow_ups(root, stage, orch, phase_names)),
        ]
    )
