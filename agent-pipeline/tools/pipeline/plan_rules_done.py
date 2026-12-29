"""Done-when, acceptance and release-flag rules of plan_rules: files a `done_when` names, the paths a command writes, acceptance commands, the release flag."""

import fnmatch
import os
import re
import shlex

from . import task_text
from .configuration import (
    ACCEPTANCE_CMD_TAG,
    ACCEPTANCE_MANUAL,
    ACCEPTANCE_PROSE_OPENERS,
    ACCEPTANCE_PROSE_WORDS,
    CITE_SKIP_DIRS,
    CMD_REF_PREFIX,
    COVERS_SUBPROCESS,
    DEFAULT_WORKSPACE,
    DONE_SECTION_RE,
    DONE_WHEN_EXTS,
    PATH_GREP_OPERANDS,
    PATH_TEST_ARGS,
    PLAN_FILE,
    PR_TITLE_LINE_RE,
    PROSE_MIN_WORDS,
    RELEASE_BRIEF_LINE_RE,
    RELEASE_DEFAULT_TYPES,
    REQUEST_FILE,
    SUBPROCESS_GUARD_PREFIX,
    SUBPROCESS_GUARD_TEST,
    SUBPROCESS_TASK_RE,
    TOOLS_DIR,
    WORK_DIR,
)
from .plan_files import PATH_FILE, acceptance_items, checklist_items, none_line_reason, paths_in
from .plan_pins import is_test_path
from .retry_note import path_tokens, same_path
from .shellwords import split_commands
from .util import read_text

ABS_PATH_RE = re.compile(r"(?<![\w.])/[\w@%+=:,.~/-]+")


def _under(path, root):
    return path == root or path.startswith(os.path.join(root, ""))


MAIN_CHECKOUT_MSG = "Test line names an absolute workspace path (it runs in the main checkout, not the job worktree, so a new test file is 'not found'): use a path relative to the repo root"


def main_checkout_problems(test_text, repo=None) -> list[str]:
    """Problems for the text of one `Test:` line: an absolute path inside the main checkout, i.e. under DEFAULT_WORKSPACE or REPO. The dev runs in a job worktree, so such a path runs the main tree or nothing. Exempt: paths under TOOLS_DIR (qrun, ptest) and under a WORK_DIR folder of a root (scratch output). Shared by brieflint and plan.py check."""
    roots = {os.path.normpath(r) for r in (DEFAULT_WORKSPACE, repo) if r}
    for tok in ABS_PATH_RE.findall(test_text):
        full = os.path.normpath(tok)
        if _under(full, os.path.normpath(TOOLS_DIR)):
            continue
        if any(_under(full, root) and not _under(full, os.path.join(root, WORK_DIR)) for root in roots):
            return [MAIN_CHECKOUT_MSG]
    return []


FILE_TOKEN_RE = re.compile(rf"(?<![\w./$~-])({PATH_FILE})(?![\w/*?])")
QUOTED_RE = re.compile(r"\"[^\"]*\"|'[^']*'")
MODULE_ARG_RE = re.compile(r"(?<!\S)-m\s+\S+")
TEE_APPEND = "-a"  # `tee -a FILE`: the flag is not the file


def _split_words(cmd):
    """Shell words of `cmd`; an unbalanced quote falls back to whitespace split."""
    try:
        return shlex.split(cmd)
    except ValueError:
        return cmd.split()


def _target(words, i, attached):
    """The file a write marker names: the text glued to the marker, else the next word (`tee -a` skips its flag)."""
    if attached:
        return attached
    if i + 1 < len(words) and words[i + 1] == TEE_APPEND:
        i += 1
    return words[i + 1] if i + 1 < len(words) else ""


def written_files(cmd) -> set[str]:
    """Files the command itself writes (`>`, `>>`, `tee [-a]`, `-o`, `--output`), with trailing `;&|)` removed."""
    out = set()
    words = _split_words(cmd)
    for i, w in enumerate(words):
        if ">" in w:
            hit = _target(words, i, w[w.index(">") :].lstrip(">"))
        elif w == "tee" or w.endswith(("|tee", "(tee")):
            hit = _target(words, i, "")
        elif w.startswith("--output"):
            rest = w[len("--output") :]
            hit = rest[1:] if rest.startswith("=") else (_target(words, i, "") if not rest else "")
        elif w.startswith("-o"):
            hit = _target(words, i, w[2:])
        else:
            hit = ""
        if hit:
            out.add(hit.strip(";&|)"))
    return out


def same_plan_path(a, b) -> bool:
    a, b = a.rstrip("/"), b.rstrip("/")
    return a == b or a.endswith("/" + b) or b.endswith("/" + a) or a.startswith(b + "/") or fnmatch.fnmatch(a, b)


def _is_file_token(tok):
    return "/" in tok or tok.rsplit(".", 1)[-1].lower() in DONE_WHEN_EXTS


def done_when_problems(phase, repo, produced, lead_text) -> list[str]:
    """Problems for one Plan.md phase: a file named in `done_when` that does not exist and that no Predicted/owned path, no lead step (ops-N line, LEAD_TEXT) and no `>`/`-o`/`tee` of the command produces. A path with `/` is an error; a bare name is a `done:` warning (it may be a tool argument). Quoted strings, `-m` arguments, absolute paths and names without `/` or a known extension are skipped."""
    cmd = MODULE_ARG_RE.sub(" ", QUOTED_RE.sub(" ", phase["done_when"]))
    written = written_files(cmd)
    probs = []
    for tok in sorted(set(FILE_TOKEN_RE.findall(cmd))):
        if (
            tok.startswith(("-", "/", CMD_REF_PREFIX))
            or not _is_file_token(tok)
            or any(same_plan_path(tok, w) for w in written)
            or os.path.exists(os.path.join(repo, tok))
        ):
            continue
        if any(same_plan_path(tok, q) for q in [*produced, *phase["paths"]]) or tok in lead_text:
            continue
        msg = f"{phase['dir']}: done_when needs {tok}, but no Predicted path produces it and no lead step names it: add the path to a task or an ops step"
        probs.append(msg if "/" in tok else "done: " + msg)
    probs.extend(
        f"{phase['dir']}: done_when glob `{w}` matches no file and no Predicted path or lead step produces one: check the name"
        for w in glob_words(cmd)
        if not glob_hits(repo, w, [*produced, *phase["paths"], *written])
    )
    return probs


ACCEPT_ENV_RE = re.compile(r"^[A-Za-z_]\w*=")
ACCEPT_CD_RE = re.compile(r"(?:^|[;&|]\s*)cd(?:\s|$)")


def reads_as_prose(text) -> bool:
    """True when TEXT is a sentence, not a command, judged from the words alone (never from this host's PATH, so a plan checks the same everywhere): two or more sentence words, a sentence word or opener as the first word, or a full stop at the end. A word that is an option, a path, an assignment or holds a quote or shell character means a command."""
    words = text.split()
    if len(words) < PROSE_MIN_WORDS or any(w.startswith("-") or any(c in w for c in "/=$`|<>;&('\"") for w in words):
        return False
    low = [w.lower() for w in words]
    return text.endswith(".") or low[0] in ACCEPTANCE_PROSE_OPENERS or sum(w in ACCEPTANCE_PROSE_WORDS for w in low) >= PROSE_MIN_WORDS


def manual_tag(text) -> str | None:
    """-> the text after `MANUAL:` when `done_when` TEXT starts with that tag (a check a person runs, not a shell command), else None. An empty rest is a tag with no check."""
    head, sep, rest = text.partition(":")
    return rest.strip() if sep and head.strip() == ACCEPTANCE_MANUAL else None


PATH_TEST_FLAGS = ("-f", "-e", "-s", "-d")
PATH_GREP_FLAGS = ("-q", "-c")


def _is_path_test(args):
    """`test -f|-e|-s|-d X` (args after `test`, or after `[` with the closing `]` removed)."""
    return len(args) == PATH_TEST_ARGS and args[0] in PATH_TEST_FLAGS


def _is_path_ls(args):
    """`ls X` or `stat X`: one operand, no option."""
    return len(args) == 1 and not args[0].startswith("-")


def _is_path_grep(args):
    """`grep -q|-c NAME FILE`: only the quiet or count option, two operands."""
    opts = [a for a in args if a.startswith("-")]
    operands = [a for a in args if not a.startswith("-")]
    return bool(opts) and all(o in PATH_GREP_FLAGS for o in opts) and len(operands) == PATH_GREP_OPERANDS


# command name -> predicate over its arguments; a command not listed here never only tests a path
PATH_ONLY_PREDICATES = {"test": _is_path_test, "ls": _is_path_ls, "stat": _is_path_ls, "grep": _is_path_grep}


def _path_only_segment(words):
    """True when WORDS (one command segment, split on blanks) only tests that a path exists: `test -f|-e|-s|-d X`, `[ -f X ]`, `ls X`, `stat X`, `grep -q|-c NAME FILE`."""
    name, args = words[0], words[1:]
    if name == "[":
        if not args or args[-1] != "]":
            return False
        name, args = "test", args[:-1]
    predicate = PATH_ONLY_PREDICATES.get(name)
    return predicate is not None and predicate(args)


def _only_tests_path(text):
    """True when every segment of TEXT (split at `&&`, `||`, `;`, `|`, `&`, newline) only tests that a path exists: a check that runs no behaviour."""
    segs = [s.split() for s in split_commands(text)]
    segs = [w for w in segs if w]
    return bool(segs) and all(_path_only_segment(w) for w in segs)


GLOB_WORD_RE = re.compile(r"[\w.*?][\w./*?-]*")  # a path-like shell word: no leading `/` or `-`, no quotes, no `(`


def glob_words(text) -> list[str]:
    """Shell words of TEXT that are file globs (a `*` or `?` in a path-like word); `print(1*2)`, options and full ref names (`refs/tags/v*`) are not."""
    return [w for w in _split_words(text) if GLOB_WORD_RE.fullmatch(w) and re.search(r"[*?]", w) and not w.startswith(CMD_REF_PREFIX)]


def glob_matches(repo, pattern) -> list[str]:
    """Repo-relative files that PATTERN matches at any depth under REPO (`test_x*` finds `a/tests/test_x1.py`)."""
    pat = pattern.removeprefix("./")
    out = []
    for root, dirs, files in os.walk(repo):  # glob.glob skips dot folders such as .claude
        dirs[:] = [d for d in dirs if d not in CITE_SKIP_DIRS]
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), repo).replace(os.sep, "/")
            if fnmatch.fnmatch(rel if "/" in pat else f, pat):
                out.append(rel)
    return out


def glob_hits(repo, pattern, names=()) -> list[str]:
    """What PATTERN matches: the repo files (`glob_matches`) plus the NAMES (Predicted paths, written files) it matches. An empty list means the glob names no file."""
    return glob_matches(repo, pattern) + [n for n in names if fnmatch.fnmatch(n, pattern)]


def glob_problems(text, repo, test_only) -> list[str]:
    """Problems for the glob words of one command TEXT, judged over REPO: a glob that matches no file; with TEST_ONLY also a glob that matches only non-test files."""
    probs = []
    for w in glob_words(text):
        hits = glob_hits(repo, w)
        if not hits:
            probs.append(f"glob `{w}` matches no file (check the name and directory)")
        elif test_only and not any(is_test_path(h) for h in hits):
            probs.append(f"glob `{w}` matches only non-test files (name a test file)")
    return probs


def _accept_cmd_problems(text, repo):
    """-> problem words for one `cmd:` text: the agents' sandbox denies `cd`, `&&` and an env prefix, and a job worktree is not the main checkout."""
    if not text:
        return ["has no command"]
    probs = []
    if ACCEPT_ENV_RE.match(text):
        probs.append("starts with an env assignment")
    if ACCEPT_CD_RE.search(text):
        probs.append("uses `cd`")
    if "&&" in text:
        probs.append("chains with `&&`")
    if main_checkout_problems(text, repo):
        probs.append("names an absolute main-checkout path")
    if reads_as_prose(text):
        probs.append("reads as a sentence, not a command (write the command that proves it, or use `eyes:`)")
    if _only_tests_path(text):
        probs.append("only tests that a path exists (write the command that runs the behaviour, or use `eyes:`)")
    if repo:
        probs += glob_problems(text, repo, test_only=True)
    return probs


def _checklist_file_problems(text, repo, produced) -> list[str]:
    """-> problem words for each folder path TEXT names (a bare file name is not judged): it must exist in REPO or be one of PRODUCED, the Predicted paths and outputs of the plan's tasks and phases. An absolute path is main_checkout_problems' job. No REPO: nothing to judge against."""
    if not repo:
        return []
    probs = []
    for tok in path_tokens(text):
        if "/" not in tok or tok.startswith("/") or os.path.exists(os.path.join(repo, tok)) or any(same_path(tok, p) for p in produced):
            continue
        probs.append(f"names `{tok}`, which neither exists nor is a task or phase path or output")
    return probs


def acceptance_problems(plan_md_text, repo=None, produced=()) -> list[str]:
    """Problems for the `## Acceptance checklist` lines: each starts with `cmd:` or `eyes:`; a cmd is one plain shell command. A line may name a repo file only when it exists in REPO or is in PRODUCED (the plan's task and phase paths and outputs). A missing section is reported elsewhere."""
    nones = [ln for ln in checklist_items(plan_md_text) if none_line_reason(ln) is not None]
    if nones:
        if len(checklist_items(plan_md_text)) != 1:
            return [f"{PLAN_FILE} checklist: `- none:` must be the only checklist line"]
        return [] if none_line_reason(nones[0]) else [f"{PLAN_FILE} checklist: `- none:` line needs a reason: `- none: <reason>`"]
    probs = []
    for tag, text in acceptance_items(plan_md_text):
        if not tag:
            probs.append(f"{PLAN_FILE} checklist: `{text[:60]}` starts with neither `cmd:` nor `eyes:`")
            continue
        if tag == ACCEPTANCE_CMD_TAG:
            probs += [f"{PLAN_FILE} checklist: cmd `{text[:60]}` {w}" for w in _accept_cmd_problems(text, repo)]
        probs += [f"{PLAN_FILE} checklist: `{text[:60]}` {w}" for w in _checklist_file_problems(text, repo, produced)]
    return probs


def says_subprocess(text) -> bool:
    """-> True when TEXT's Covers header names `subprocess`, or, without a valid header, when a Test or Goal line of TEXT names subprocess (SUBPROCESS_TASK_RE)."""
    decided = task_text.declared(text, COVERS_SUBPROCESS)
    if decided is not None:
        return decided
    return bool(re.search(SUBPROCESS_TASK_RE, text))


def subprocess_guard_problems(d, tid) -> list[str]:
    """`subprocess-env:` error for one task: its Predicted paths add a test file and its Test or Goal names subprocess, but its Done does not name SUBPROCESS_GUARD_TEST (the subprocess env-HOME guard). A subprocess in Done text only is not a trigger."""
    text = read_text(os.path.join(d, tid + ".md"))
    if not any(is_test_path(p) for p in paths_in(text)) or not says_subprocess(text):
        return []
    done = re.search(DONE_SECTION_RE, text)
    if done and SUBPROCESS_GUARD_TEST in done.group(1):
        return []
    return [f"{SUBPROCESS_GUARD_PREFIX} {tid}: adds a subprocess test but its Done does not name `{SUBPROCESS_GUARD_TEST}`: name the env-HOME guard in Done"]


def release_flag_problems(tasks_mds) -> list[str]:
    """`release:` warnings (never fail) over the TASKS.md of a feature's phases (in order): `no-release` set in a non-final phase but not in the final one. The driver reads the release flag from the final phase alone, so the flag would be dropped."""
    seen = [(m, bool(re.search(r"(?im)^\s*flags\s*:.*\bno-release\b", read_text(m)))) for m in tasks_mds]
    if len(seen) > 1 and not seen[-1][1] and any(v for _, v in seen[:-1]):
        on = [os.path.basename(os.path.dirname(m)) for m, v in seen[:-1] if v]
        return [
            f"release: `no-release` is set only in {', '.join(on)}, not in the final phase; the release flag is read from the final phase alone: set it there too, or drop it"
        ]
    return []


def feat_title_problems(stage_dir, tasks_text) -> list[str]:
    """`release:` warning (never fails) when the `pr-title:` of a stage TASKS.md has a type whose RELEASE_DEFAULT_TYPES level is minor, and the request copy in stage_dir names no `release: minor` or `release: major` line (a missing copy names none)."""
    m = PR_TITLE_LINE_RE.search(tasks_text)
    if not m or RELEASE_DEFAULT_TYPES.get(m["type"]) != "minor":
        return []
    request = os.path.join(stage_dir, REQUEST_FILE)
    if RELEASE_BRIEF_LINE_RE.search(read_text(request) if os.path.isfile(request) else ""):
        return []
    return [
        f"release: pr-title `{m['type']}` cuts a minor release, but the request names no `release:` level: add `release: minor` or `release: major` to {REQUEST_FILE}, or use a fix title"
    ]
