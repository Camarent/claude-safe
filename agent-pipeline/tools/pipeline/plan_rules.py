"""Plan-size and gate rules for plan_check: task size cap, protected gates a task touches, untracked Predicted files, `done_when` files, release flag."""

import fnmatch
import glob
import os
import re
import subprocess

from . import gitx, task_text
from .configuration import (
    AFFECTED_CODE_EXTS,
    AFFECTED_MAX_TESTS,
    AFFECTED_MIN_STEM,
    AFFECTED_SHOWN,
    AFFECTED_TEST_NAME_RE,
    AFFECTED_WARN_PREFIX,
    BARE_TAG_RE,
    COVERS_PER_FILE,
    DRYRUN_FIELD,
    DRYRUN_FLAGS,
    GENERATED_WARN_PREFIX,
    NEG_GREP_RE,
    NEG_WARN_PREFIX,
    NEW_TEST_GLOB,
    NEW_TEST_RUN_PREFIX,
    OUTPUTS_FIELD,
    PER_FILE_CHECK_PHRASES,
    PER_FILE_PHRASES,
    SCRIPT_EXTS,
    SKIP_GATE_MSG,
    SKIP_GATE_RE,
    SKIP_GATE_WARN_PREFIX,
    TOOL_FIELD,
    WEBTEST_WARN_PREFIX,
)
from .generated import generated_among, marker
from .plan_files import paths_in, task_type
from .plan_pins import _is_test_path, _referencing_tests, check_pinned_tests
from .plan_rules_done import (  # noqa: F401 re-export: pre-split names of pipeline.plan_rules
    ABS_PATH_RE,
    ACCEPT_CD_RE,
    ACCEPT_ENV_RE,
    FILE_TOKEN_RE,
    GLOB_WORD_RE,
    MAIN_CHECKOUT_MSG,
    MODULE_ARG_RE,
    PATH_GREP_FLAGS,
    PATH_ONLY_PREDICATES,
    PATH_TEST_FLAGS,
    QUOTED_RE,
    TEE_APPEND,
    _accept_cmd_problems,
    _is_file_token,
    _is_path_grep,
    _is_path_ls,
    _is_path_test,
    _only_tests_path,
    _path_only_segment,
    _same,
    _split_words,
    _target,
    _under,
    acceptance_problems,
    done_when_problems,
    glob_hits,
    glob_matches,
    glob_problems,
    glob_words,
    main_checkout_problems,
    manual_tag,
    reads_as_prose,
    release_flag_problems,
    subprocess_guard_problems,
    written_files,
)
from .plan_rules_gates import (  # noqa: F401 re-export: pre-split names of pipeline.plan_rules
    BULK_MIN,
    BULK_RE,
    DOCS_LINE_RE,
    OTHER_SCOPE_RE,
    PROTECTED_AUDIT_RE,
    TASK_MENTION_RE,
    _bulk_warning,
    _by_repo,
    _covers,
    _is_docs_path,
    _repo_paths,
    _repo_state,
    check_docs_target,
    check_docs_wave,
    check_gate_mentions,
    check_task_size,
    check_unlisted_prereq,
    check_untracked,
    git_state,
    protected_gates,
    transitive_deps,
    untracked_problems,
)
from .stagedir import workspace_of
from .util import read_text
from .worktree import nested_repo_of, nested_repos

LEAD_OWNER_RE = re.compile(r"(?im)^owner:\s*ops\b")  # a lead step: the lead runs it, a job worktree never does


def nested_repo(repo, path, repos=None) -> str:
    """-> the relative dir of the longest ancestor of PATH (below REPO, REPO itself excluded) that is a nested git repo, else "". One definition of a nested repo: worktree.nested_repos (REPOS = its result when the caller has it, so a loop over paths walks the tree once)."""
    return nested_repo_of(path, nested_repos(repo) if repos is None else repos)


def check_nested_repo_paths(d, tid, repo=None, prefix="") -> list[str]:
    """Problems for one task file: a Predicted path under a nested-repo dir (PREFIX, pipeline.json `nested_repo_dir_prefix`) that is in no nested git repo of REPO. Job worktrees hold no nested repos unless wt.py gives one a worktree, so otherwise only a lead step (`owner: ops`) may name one. "" = rule off."""
    if not prefix:
        return []
    text = read_text(os.path.join(d, tid + ".md"))
    if LEAD_OWNER_RE.search(text):
        return []
    repos = nested_repos(repo) if repo else []
    hit = next((p for p in paths_in(text) if p.startswith(prefix) and not nested_repo_of(p, repos)), None)
    return (
        [f"{tid}: Predicted path {hit} is in a nested repo with no nested git repo (job worktrees hold none): make it a lead step (`owner: ops`) or drop it"]
        if hit
        else []
    )


OPEN_EDIT_RE = re.compile(r"(?:outside|beyond|other than|not in|not among)\s+(?:the\s+)?(?:predicted|listed|named)\s+(?:paths?|files?)\b", re.I)


def check_open_edit(d, tid, prefix="") -> list[str]:
    """`open-edit:` warning for one task file: the text lets the dev edit files outside Predicted paths ("if it lives outside Predicted paths, edit it"). The dev cannot reach a file in a nested repo (PREFIX, `nested_repo_dir_prefix`) from the job worktree, so the architect names every file; `repos:` warning when Predicted paths are in both the project repo and a nested repo."""
    text = read_text(os.path.join(d, tid + ".md"))
    out = []
    if m := OPEN_EDIT_RE.search(text):
        out.append(
            f"open-edit: {tid}: {m[0]!r} lets the dev edit files nobody listed; a file in a nested repo cannot be edited from the job worktree: name every file under Predicted paths (find it in an earlier task, or give the nested-repo file its own task)"
        )
    paths = paths_in(text)
    if prefix and any(p.startswith(prefix) for p in paths) and any(not p.startswith(prefix) for p in paths):
        out.append(f"repos: {tid}: Predicted paths are in the project repo and in a nested repo ({prefix}...): one task per repo")
    return out


WEBTEST_BY_RE = re.compile(r"(?i)\b(?:run|driven|done|checked|executed)\s+by\s+the\s+web-?tester\b|\bweb-?tester\s+(?:runs|must run|drives)\b")


def check_webtest_type(d, tid) -> list[str]:
    """`webtest:` warning (never fails a check): the brief says the web-tester runs the task but its `Type:` is not `webtest`. A dev cannot drive a browser; the driver would give the task to a dev, who can only reply BLOCKED."""
    text = read_text(os.path.join(d, tid + ".md"))
    if task_type(text) != "webtest" and (m := WEBTEST_BY_RE.search(text)):
        return [
            f"{WEBTEST_WARN_PREFIX} {tid}: says {m[0]!r} but is not `Type: webtest`: the driver would give it to a dev, who cannot drive a browser; add the header line `Type: webtest`"
        ]
    return []


def check_webtest_paths(d, tid, repo) -> list[str]:
    """`webtest-path:` error: a `Type: webtest` task whose Predicted path is not in REPO at plan time. The web-tester checks the files the task names, so a missing one means a wrong path. Glob paths are skipped (they match by pattern); "" REPO = no check."""
    if not repo:
        return []
    text = read_text(os.path.join(d, tid + ".md"))
    if task_type(text) != "webtest":
        return []
    return [
        f"webtest-path: {tid}: Predicted path {p} does not exist in the repo: a webtest task must name the existing files it checks; fix the path"
        for p in paths_in(text)
        if not glob.has_magic(p) and not os.path.exists(os.path.join(repo, p.rstrip("/")))
    ]


def _tracked(repo, rels):
    """-> the paths of RELS that git tracks in REPO; [] when REPO is no git work tree."""
    try:
        r = gitx.run(repo, "ls-files", "-z", "--", *rels)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [f for f in r.stdout.split("\0") if f] if not r.returncode else []


DELETE_VERB = r"(?i)\b(?:delete|deletes|remove)\s+(?:the\s+)?[`'\"]?"  # the verb governs the path that follows it
NEGATED_BEFORE = re.compile(r"(?i)\b(?:not|never|don't|dont|do not)\s+$|n't\s+$")  # the text just before the verb says not to


def _intent_lines(text) -> list[str]:
    """The title, Goal and Done lines of a task file's TEXT: where the task says what to do with a file."""
    title = next((ln for ln in text.splitlines() if ln.strip()), "")
    return [title, _field(text, "Goal"), _field(text, "Done")]


def _says_delete(path, intent) -> bool:
    """True when a delete verb directly governs PATH in the intent lines ("remove the stale row from X" does not)."""
    pat = re.compile(DELETE_VERB + re.escape(path) + r"(?![\w/-]|\.\w)")
    for ln in intent:
        for m in pat.finditer(ln):
            if not NEGATED_BEFORE.search(ln[: m.start()]):  # "do not delete X" keeps X
                return True
    return False


def check_generated_paths(d, tid, repo) -> list[str]:
    """`generated:` warning (never fails a check): Predicted paths names a tracked file whose header says it is generated (setting `generated_marker`). The dev must regenerate it with its generator, not edit it by hand; list the source file instead. No warning for a file the task text (title, Goal, Done) says to delete: a deleted generated file needs no generator."""
    text = read_text(os.path.join(d, tid + ".md"))
    rels = [p for p in paths_in(text) if not p.endswith("/")]
    hits = generated_among(repo, _tracked(repo, rels), marker(workspace_of(d)))
    intent = _intent_lines(text)
    return [
        f"{GENERATED_WARN_PREFIX} {tid}: Predicted paths lists generated file {h}: list its source instead; the dev regenerates it with the generator named in its header"
        for h in hits
        if not _says_delete(h, intent)
    ]


def _test_words(text) -> list[str]:
    """The words of the `Test:` lines of a task file's TEXT, backticks and quotes dropped."""
    return [w.strip("`'\"") for m in re.finditer(r"(?m)^Test:[ \t]*(.*)$", text) for w in m[1].split()]


def _outputs_items(text) -> list[str]:
    """The comma-separated items of a task file's `Outputs:` line, backticks dropped; [] when absent."""
    m = re.search(rf"(?im)^{re.escape(OUTPUTS_FIELD)}:[ \t]*(.*)$", text)
    return [i.strip("` ") for i in (m[1] if m else "").split(",") if i.strip("` ")]


def _run_by(path, words) -> bool:
    """True when a Test-line WORD names PATH by its full path, its trailing name or a glob that covers it."""
    return any(w == path or path.endswith("/" + w) or fnmatch.fnmatchcase(path, w) for w in words)


def check_new_test_run(d, tid, repo) -> list[str]:
    """`test-run:` error: a task whose Predicted paths or `Outputs:` name a new test file (`test_*.py`, not in REPO yet) that no `Test:` line runs, by path, trailing name or a covering glob. The dev writes the file and the gate never runs it. A test file that exists already is not checked. "" repo = rule off."""
    if not repo:
        return []
    text = read_text(os.path.join(d, tid + ".md"))
    words = _test_words(text)
    made = [p for p in (*paths_in(text), *_outputs_items(text)) if not glob.has_magic(p)]
    return [
        f"{NEW_TEST_RUN_PREFIX} {tid}: new test file {p} is in no Test line: name it there (path or a glob that covers it), or the gate never runs it"
        for p in made
        if fnmatch.fnmatchcase(os.path.basename(p), NEW_TEST_GLOB) and not os.path.exists(os.path.join(repo, p)) and not _run_by(p, words)
    ]


def check_affected_tests(d, tid, repo=None) -> list[str]:
    """`tests-use:` warning (never fails a check; the `pins:` errors of plan_pins come with it): a non-test Predicted path whose file name is used by test files that neither the task's `Affected tests:` line, its Predicted paths nor its Test lines name; the dev would find them only when the gate goes red. Skipped for `Type: report` and for a task whose Predicted paths are all test files. Code files only; a name more than AFFECTED_MAX_TESTS tests mention is too common and gives nothing. A name matches as a whole word (a string search, not a call graph): a warning, not proof."""
    text = read_text(os.path.join(d, tid + ".md"))
    if not repo or task_type(text) == "report":
        return []
    out = check_pinned_tests(d, tid, repo)  # `pins:` errors ride with this check
    paths = [p for p in paths_in(text) if not p.endswith("/") and not glob.has_magic(p)]
    src = [p for p in paths if p.endswith(AFFECTED_CODE_EXTS) and not _is_test_path(p)]
    if not src:
        return out
    rels = ["", *nested_repos(repo)]
    for p in src:
        stem = os.path.splitext(os.path.basename(p))[0]
        users = _unlisted_users(repo, rels, p, stem, text)
        if users:
            out.append(_affected_line(tid, p, stem, users))
    return out  # the `tests-use:` warnings, plus the `pins:` errors from plan_pins


def _unlisted_users(repo, rels, p, stem, text):
    """The test files that mention STEM (the name of predicted file P) and are not named anywhere in the task TEXT; none for a too short, too common name."""
    if len(stem) < AFFECTED_MIN_STEM:
        return []
    users = [
        t for t in _referencing_tests(repo, rels, stem) if re.fullmatch(AFFECTED_TEST_NAME_RE, os.path.basename(t))
    ]  # a page helper is no test: `affected-entry:` refuses it under Affected tests
    if len(users) > AFFECTED_MAX_TESTS:
        return []
    return [t for t in users if t != p and t not in text and os.path.basename(t) not in text]


def _affected_line(tid, p, stem, users):
    """The `tests-use:` warning for one predicted file P and the test files USERS that mention its name STEM."""
    return f"{AFFECTED_WARN_PREFIX} {tid}: {', '.join(users[:AFFECTED_SHOWN])} mention {stem!r} ({p}) but the task does not name them: list them under `Affected tests:` (or `none` if they do not assert the old behaviour)"


def check_negative_tag(d, tid) -> list[str]:
    """`neg:` warning (never fails a check): a Done/Test line bans a bare markup tag fragment with a negative grep (`! grep -q "<script"`). Such a criterion also blocks a later fix that legitimately needs the tag; the architect narrows it with an attribute or a path."""
    out = []
    for ln in read_text(os.path.join(d, tid + ".md")).splitlines():
        if re.search(NEG_GREP_RE, ln) and (m := re.search(BARE_TAG_RE, ln)):
            tag = re.sub(r"[\\\"']+$", "", m[0])
            out.append(
                f"{NEG_WARN_PREFIX} {tid}: {ln.strip()[:80]!r} bans the bare tag {tag!r}: narrow it (an attribute such as `<script src=` or a path), a later fix may need the tag"
            )
    return out


def check_skip_gate(d, tid) -> list[str]:
    """`skip-gate:` warning (never fails a check): the task file says a test is skipped (`pytest.mark.skipif`, `pytest.skip(`). cs-qrun exits 3 on a skipped test, so a skip gate reads as not green; a registered marker the conftest deselects is the fix."""
    if re.search(SKIP_GATE_RE, read_text(os.path.join(d, tid + ".md"))):
        return [f"{SKIP_GATE_WARN_PREFIX} {tid} says skipif/pytest.skip: {SKIP_GATE_MSG}"]
    return []


def _field(text, name):
    """Value of the first `<name>: ...` line of a task file's text, '' when absent."""
    m = re.search(rf"(?im)^{re.escape(name)}:[ \t]*(.*)$", text)
    return m[1].strip() if m else ""


def is_per_file_task(text) -> bool:
    """The Covers header decides (`per_file` named or not); without a valid header, heuristic (phrases in configuration PER_FILE_PHRASES): the Goal/Done text says to decide or process each file. The Test, Outputs, Tool and Dry run lines are not searched."""
    decided = task_text.declared(text, COVERS_PER_FILE)
    if decided is not None:
        return decided
    body = "\n".join(
        ln for ln in text.splitlines() if not re.match(rf"(?i)({'|'.join(map(re.escape, (OUTPUTS_FIELD, TOOL_FIELD, DRYRUN_FIELD, 'Test')))}):", ln)
    )
    return any(re.search(p, body) for p in PER_FILE_PHRASES)


def per_file_problems(d, tid) -> list[str]:
    """Problems for one task file: a 'decide per file' task with neither an `Outputs:` list nor a `Test:` line holding a per-file check phrase (PER_FILE_CHECK_PHRASES). The checklist alone does not prove each file was decided."""
    text = read_text(os.path.join(d, tid + ".md"))
    if not is_per_file_task(text) or _field(text, OUTPUTS_FIELD):
        return []
    test = " ".join(task_text.field(text, "Test")).lower()
    if any(w in test for w in PER_FILE_CHECK_PHRASES):
        return []
    return [
        f"{tid}: decides per file but has no per-file acceptance: add `Outputs:` (one expected file or count per input) or a `Test:` that fails while a file is undecided"
    ]


def dryrun_required(text) -> bool:
    """True when the task runs a tool over data: a `Tool:` line, or a script in Predicted paths used with a dry-run flag (DRYRUN_FLAGS) in its text."""
    if _field(text, TOOL_FIELD):
        return True
    return any(p.endswith(SCRIPT_EXTS) for p in paths_in(text)) and any(f in text for f in DRYRUN_FLAGS)


def dryrun_missing_problems(d, tid) -> list[str]:
    """Problems for one task file: it runs a tool over data (dryrun_required) but has no `Dry run: <cmd> # expect > N changes` line, so a no-op tool goes unnoticed."""
    text = read_text(os.path.join(d, tid + ".md"))
    if not dryrun_required(text):
        return []
    return (
        []
        if parse_dryrun(_field(text, DRYRUN_FIELD))
        else [
            f"{tid}: runs a tool over data but has no valid `{DRYRUN_FIELD}: <cmd>  # expect > N changes` line (`plan.py dryrun` proves the tool is not a no-op)"
        ]
    )


DRYRUN_LINE_RE = re.compile(r"^(?P<cmd>.+?)\s*#\s*expect\s*>\s*(?P<n>\d+)\s*changes?\s*$", re.I)


def parse_dryrun(value) -> tuple[str, int] | None:
    """-> (cmd, n) from `cmd  # expect > n changes`, None when malformed."""
    m = DRYRUN_LINE_RE.match(value or "")
    return (m["cmd"], int(m["n"])) if m else None
