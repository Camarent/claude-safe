"""prepare-repo checks that only REPORT: malformed AUDIT.md audit-tools lines, a missing `worktrees` setting, gate tools missing from PATH. Nothing is written or installed here."""

import os
import re
import shlex
import shutil
import subprocess
import tempfile

from . import ci_drift, pr_base, release_files
from .configuration import (
    AUDIT_TOOLS_MIN_FIELDS,
    AUDIT_TOOLS_TAG,
    DOCS_LINKS_CMD_KEY,
    DOCS_LINKS_FALLBACK,
    GATES_KEY,
    PATH_HINT,
    PIPELINE_JSON,
    PYTHON_MODULE_PROBES,
    SHELL_BUILTINS,
    SHELL_KEYWORDS,
    TOOL_PROBE_TIMEOUT_S,
    WORKTREES_KEY,
    all_gates_of,
    project,
)
from .configuration.errors import ConfigError
from .configuration.project_file import read_internal
from .configuration.release import (
    RELEASE_EXTRA_WORKFLOW,
    RELEASE_FILE_PATH,
    RELEASE_KEY,
    RELEASE_SCRIPT_KEY,
    RELEASE_VERSION_FILES,
    RELEASE_WORKFLOW_DIR,
    release_entries,
)
from .shellwords import strip_heredocs, unquoted_text
from .util import read_text

BLOCK_RE = re.compile(r"^```" + re.escape(AUDIT_TOOLS_TAG) + r"\s*\n(.*?)^```", re.M | re.S)
ASSIGN_RE = re.compile(r"^\w+=")
# the gate cut set, matched on unquoted_text: `||`, `&&`, `|`, `;`, a background `&` (not `2>&1`, `&>f`), newlines and group parens; `{}` in a word and `${...}` are not cuts
GATE_CUT_RE = re.compile(r"\|\||&&|\||;|(?<![<>])&(?!>)|\n|[()]")
PARAM_EXPANSION_RE = re.compile(r"\$\{[^}]*\}")  # a `${VAR}` word: its body (`:-(x)`) is not a cut
GROUP_WORDS = frozenset({"{", "}"})  # a brace group word `{ cmd; }`: not a program


def malformed_audit_lines(repo: str) -> list[str]:
    """-> report lines for audit-tools lines with too few fields (never rewritten). No block, no report."""
    cfg = project(repo)
    path = os.path.join(repo, str(cfg.get("audit_file")))
    text = read_text(path)
    m = BLOCK_RE.search(text)
    if not m:
        return []
    first = text[: m.start(1)].count("\n") + 1
    out = []
    for i, line in enumerate(m.group(1).splitlines()):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        n = len(line.split("|"))
        if n < AUDIT_TOOLS_MIN_FIELDS:
            out.append(
                f"{os.path.basename(path)}:{first + i}: audit-tools line has {n} fields, needs {AUDIT_TOOLS_MIN_FIELDS} (name | cwd | command | parser): {line.strip()}"
            )
    return out


def worktrees_missing(repo: str) -> bool:
    """True when pipeline.json (or its absence) leaves the `worktrees` key unset."""
    path = os.path.join(repo, PIPELINE_JSON)
    if not os.path.exists(path):
        return True
    try:
        data = read_internal(read_text(path))
    except ValueError:
        return False  # broken file: not ours to judge
    return isinstance(data, dict) and WORKTREES_KEY not in data


def _tokens(cmd):
    """-> the shell tokens of CMD, quote-aware, with the operators (`&&`, `;`, `|`, parens, redirects) as tokens of their own; the plain split when the quotes do not balance."""
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        lex.commenters = ""  # shlex treats `#` inside a word as a comment, a shell only at the start of a word
        return list(lex)
    except ValueError:
        return cmd.split()


REDIRECT_RE = re.compile(r"\d*[<>]+&?\d*")  # a redirect token as shlex splits it: `>`, `>>`, `<`, `>&`, `2>`


def _segments(cmd):
    """-> the token lists of the commands of a gate command: cut at GATE_CUT_RE on the unquoted text (chain operators, pipes, newlines, group parens outside quotes), each piece tokenized, redirects dropped with their target and the file descriptor number in front (`2>&1`, `2>/dev/null`)."""
    mask = PARAM_EXPANSION_RE.sub(lambda m: "_" * len(m.group()), unquoted_text(cmd))  # same length as CMD
    parts, pos = [], 0
    for m in GATE_CUT_RE.finditer(mask):
        parts.append(cmd[pos : m.start()])
        pos = m.end()
    parts.append(cmd[pos:])
    return [_redirect_free(_tokens(piece)) for piece in parts]


def _redirect_free(toks):
    """-> the words of one piece's tokens with each redirect dropped, with its target and its file descriptor number."""
    words: list[str] = []
    skip = False
    for i, t in enumerate(toks):
        if skip:
            skip = False
        elif REDIRECT_RE.fullmatch(t):
            skip = True  # the word after a redirect is its target (`>&` is followed by a descriptor number)
        elif t.isdigit() and i + 1 < len(toks) and REDIRECT_RE.fullmatch(toks[i + 1]):
            continue  # the descriptor number of `2>&1`
        else:
            words.append(t)
    return words


def _command_of(seg):
    """-> (program word, tokens) of one command's tokens, minus leading env assignments and shell keywords; None for a builtin or nothing."""
    toks = list(seg)
    while toks and (ASSIGN_RE.match(toks[0]) or toks[0] in SHELL_KEYWORDS or toks[0] in GROUP_WORDS):
        toks = [] if toks[0] in ("for", "select", "case") else toks[1:]  # after these comes a variable or a pattern, not a program
    return (toks[0], toks) if toks and toks[0] not in SHELL_BUILTINS else None


def _first_words(cmd):
    """-> [(command word, tokens)] of each command of a gate command (`&&`, `||`, `;`, `|`, subshells; quotes respected; a heredoc body is dropped first), minus env assignments, shell builtins and keywords. A command with a substitution (`$(...)`, backticks) yields only its own first word."""
    cmd = strip_heredocs(cmd)
    substituted = "$(" in cmd or "`" in cmd
    segs = [_tokens(cmd)[:1]] if substituted else _segments(cmd)
    return [c for c in map(_command_of, segs) if c]


def _probe(python, module):
    """True when PYTHON can import MODULE. The probe runs in an empty temp dir (a `pytest.py` in the project must not be found through the cwd) with the normal environment (PYTHONPATH and the user site count, as they do for the gate); stdin is closed."""
    try:
        with tempfile.TemporaryDirectory() as empty:
            r = subprocess.run(
                [python, "-c", f"import {module}"], check=False, capture_output=True, stdin=subprocess.DEVNULL, cwd=empty, timeout=TOOL_PROBE_TIMEOUT_S
            )
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def toolchain_problems(repo: str) -> list[str]:
    """-> one line per gate tool missing from PATH, or per python module (pytest) the gate's interpreter cannot import."""
    out, seen = [], set()
    for g in all_gates_of(project(repo)):
        for word, toks in _first_words(g["cmd"]):
            exe = shutil.which(os.path.join(repo, word) if os.sep in word and not os.path.isabs(word) else word)
            if not exe:
                if word not in seen:
                    seen.add(word)
                    out.append(f"gate `{g['name']}`: `{word}` is not on PATH: {PATH_HINT}")
                continue
            for mod in PYTHON_MODULE_PROBES:
                if "-m" in toks and toks[toks.index("-m") + 1 : toks.index("-m") + 2] == [mod] and (word, mod) not in seen:
                    seen.add((word, mod))
                    if not _probe(exe, mod):
                        out.append(
                            f"gate `{g['name']}`: `{word}` cannot import `{mod}`: install it in that interpreter's environment (or point the gate at the venv's python)"
                        )
    return out


def gates_missing(repo: str) -> list[str]:
    """-> a report line when pipeline.json exists and its `gates` list is absent or empty (the driver then runs no gate). No pipeline.json, no line."""
    if not os.path.exists(os.path.join(repo, PIPELINE_JSON)):
        return []
    if project(repo).get(GATES_KEY):
        return []
    return [f"{PIPELINE_JSON}: no `{GATES_KEY}` list (or it is empty): the project runs no gate; add the project's gate commands"]


def ci_drift_findings(repo: str) -> list[str]:
    """-> the `ci-drift:` lines cs-plan check blocks a plan on, found before any planning session. None when gates_missing reports the empty gate list."""
    if gates_missing(repo):
        return []
    return [f"{PIPELINE_JSON}: ci-drift: {line}" for line in ci_drift.drift(repo, project(repo))]


def release_problems(repo: str) -> list[str]:
    """-> report lines for the `release` section of pipeline.json: a bad section (the ConfigError text, which names the key), both `release_script` and `release` set, a version file missing, a version pattern whose count is wrong, an `extra_workflow` file missing. No file, a broken file or no `release` key = no line."""
    try:
        with open(os.path.join(repo, PIPELINE_JSON), encoding="utf-8") as handle:
            data = read_internal(handle.read())
    except (OSError, ValueError):
        return []  # no file or a broken one: not ours to judge here
    if not isinstance(data, dict) or data.get(RELEASE_KEY) is None:
        return []
    out = []
    if data.get(RELEASE_SCRIPT_KEY):
        out.append(
            f"{PIPELINE_JSON}: both `{RELEASE_SCRIPT_KEY}` and `{RELEASE_KEY}` are set: `{RELEASE_SCRIPT_KEY}` wins and the `{RELEASE_KEY}` section is not used; remove one"
        )
    try:
        section = release_entries(data)
    except ConfigError as err:
        return [*out, str(err)]
    if section is None:  # unreachable: the `release` key is set (checked above)
        return out
    out += _version_problems(repo, data, section)
    if section[RELEASE_EXTRA_WORKFLOW] and not os.path.isfile(os.path.join(repo, RELEASE_WORKFLOW_DIR, section[RELEASE_EXTRA_WORKFLOW])):
        out.append(
            f"{PIPELINE_JSON}: `{RELEASE_KEY}.{RELEASE_EXTRA_WORKFLOW}` names {section[RELEASE_EXTRA_WORKFLOW]!r}, which is not a file under {RELEASE_WORKFLOW_DIR}"
        )
    return out


def _version_problems(repo: str, data: dict, section: dict) -> list[str]:
    """-> a line per version_files path missing in REPO; else the one line release_files.current reports (count or disagreement), or none."""
    where = f"{PIPELINE_JSON}: `{RELEASE_KEY}.{RELEASE_VERSION_FILES}`"
    missing = [entry[RELEASE_FILE_PATH] for entry in section[RELEASE_VERSION_FILES] if not os.path.isfile(os.path.join(repo, entry[RELEASE_FILE_PATH]))]
    if missing:
        return [f"{where}: {path!r} is not a file in the repo" for path in missing]
    try:
        release_files.current(repo, data)
    except pr_base.BlockedError as err:
        return [f"{where}: {err}"]
    return []


def docs_links_missing(repo: str) -> list[str]:
    """-> a report line when pipeline.json sets `docs_links_cmd` and its first word is neither on PATH nor a repo file; the stdlib fallback is named."""
    try:
        data = read_internal(read_text(os.path.join(repo, PIPELINE_JSON)))
    except (OSError, ValueError):
        return []  # no file or a broken one: not ours to judge here
    cmd = data.get(DOCS_LINKS_CMD_KEY) if isinstance(data, dict) else None
    words = _first_words(cmd) if isinstance(cmd, str) and cmd.strip() else []
    if not words:
        return []
    word = words[0][0]
    if os.path.isfile(os.path.join(repo, word)) or shutil.which(word):
        return []
    return [
        f"{PIPELINE_JSON}: `{DOCS_LINKS_CMD_KEY}` runs `{word}`, which is not on PATH and not a repo file: final-docs cannot check links; use the fallback `{DOCS_LINKS_FALLBACK}` (python3 -I {DOCS_LINKS_FALLBACK} FILE...)"
    ]
