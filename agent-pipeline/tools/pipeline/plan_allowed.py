"""plan.py check rule: a command a dev session may not run. A `Test:` part, or a backticked Done span that is a command, must match the Bash allowlist the session gets (configuration SESSION_ALLOW); inside a qrun call the command may match that list or a test-runner regex (test_runners)."""

import fnmatch
import os
import re

from . import task_text
from .configuration import AFFECTED_TEST_CMD_KEY, COMMAND_HEADS, SESSION_ALLOW, SESSION_CMD_PREFIX, project, repo_dir, test_runners
from .configuration.plan_tool import TEST_FORM_EXAMPLES
from .guidelines import lang_allow, lang_allow_hint
from .plan_task_fields import with_qrun
from .qrun_chain import QRUN_HEAD, command_head, is_qrun
from .shellwords import split_commands
from .util import read_text

BANG_RE = re.compile(r"^!\s*")  # a leading `!` negates the command: the rule judges the command after it
QRUN_SEP = "--"  # the word that ends the qrun options: the program follows it
BIN_PATH_GLOB = "*/bin/*"  # a first word that is a binary path (`.venv/bin/pytest`) makes a Done span a command
DONE_SPAN_RE = re.compile(r"`([^`]+)`")  # a backticked span of a Done line
BASH_RULE_RE = re.compile(r"Bash\((.+)\)")  # a permission rule of the setting `allow`: its pattern
ARGS_SUFFIX = " *"  # an allowlist pattern `X *` also allows the bare command `X`


def _allowed(cmd, patterns) -> bool:
    """-> True when CMD matches one Bash allowlist pattern: an fnmatch of the whole text, or `X *` matching bare `X`."""
    return any(fnmatch.fnmatchcase(cmd, pat) or (pat.endswith(ARGS_SUFFIX) and cmd == pat[: -len(ARGS_SUFFIX)]) for pat in patterns)


def _runs_test(inner, runners) -> bool:
    """-> True when INNER starts with one test-runner regex of the project."""
    return any(re.match(rx, inner) for rx in runners)


def _part_denied(part, allow, runners) -> bool:
    """-> True when one command PART (no chain operator) is not allowed for a dev session. A qrun call is judged by the command it wraps; any other part by its whole text."""
    text = BANG_RE.sub("", part.strip())
    if not text:
        return False
    head = command_head(text)
    m = QRUN_HEAD.match(head)
    if m:
        inner = head[m.end() :].strip()
        if inner.startswith(QRUN_SEP):
            inner = inner[len(QRUN_SEP) :].strip()
        return not (inner and (_allowed(inner, allow) or _runs_test(inner, runners)))
    return not _allowed(text, allow)


def _denied_parts(tid, where, text, allow, runners, hint) -> list[str]:
    """-> one `sessioncmd:` error per part of TEXT (split at `&&`, `||`, `;`, `|`, a lone `&`) that a dev session may not run; WHERE names the field (Test or Done), HINT(part) adds a reason."""
    return [
        f"{SESSION_CMD_PREFIX} {tid}: {where} runs `{part.strip()}`, which a dev session may not run (not in its Bash allowlist, and not a test run inside cs-qrun --): wrap the test run as cs-qrun -- <test command>, one command per Test line{hint(part.strip())}"
        for part in split_commands(text, newline=False)
        if _part_denied(part, allow, runners)
    ]


def _is_command_span(span) -> bool:
    """-> True when a backticked Done SPAN is a command: it starts with the qrun wrapper, a */bin/* path or a COMMAND_HEADS word. A symbol or a file name is no command."""
    words = span.split()
    if not words:
        return False
    return is_qrun(span.strip()) or _matches_bin(words[0]) or words[0] in COMMAND_HEADS


def _matches_bin(word) -> bool:
    return fnmatch.fnmatchcase(word, BIN_PATH_GLOB)


def _project_allow(cfg) -> list[str]:
    """-> the patterns of the commands the project names in `tools`, which each session may run (claude.project_allow)."""
    allow = cfg.get("allow")
    return [m[1] for rule in allow if (m := BASH_RULE_RE.fullmatch(str(rule)))] if isinstance(allow, list) else []


def is_test_form(cmd, cfg) -> bool:
    """-> True when a dev session of a project with the settings CFG may run CMD as a Test line, by the rule of check_session_commands. The language tools
    of a repo come on top there, so an accepted form stays accepted."""
    allow, runners = (*SESSION_ALLOW, *_project_allow(cfg)), test_runners(cfg)
    return not any(_part_denied(part, allow, runners) for part in split_commands(with_qrun(cmd), newline=False))


def test_forms(cfg) -> tuple[list[str], list[str]]:
    """-> (the accepted, the refused ones) of TEST_FORM_EXAMPLES for a project with the settings CFG, the accepted commands of its
    `test_files` setting first."""
    setting = cfg.get(AFFECTED_TEST_CMD_KEY)
    own = {cmd.replace("{files}", pattern): None for pattern, cmd in setting.items()} if isinstance(setting, dict) else {}
    accepted = [cmd for cmd in (*own, *TEST_FORM_EXAMPLES) if is_test_form(cmd, cfg)]
    return accepted, [cmd for cmd in TEST_FORM_EXAMPLES if cmd not in accepted]


def check_session_commands(d, tid, workspace) -> list[str]:
    """`sessioncmd:` errors for one task: a `Test:` part, or a backticked Done command, that the dev session's Bash allowlist (SESSION_ALLOW, the language tools of the repo and the project's `tools`) does not allow, unless it is a test run inside cs-qrun."""
    cfg = project(workspace)
    repos = [repo_dir(workspace, cfg)]
    allow, runners = (*SESSION_ALLOW, *lang_allow(repos, cfg), *_project_allow(cfg)), test_runners(cfg)

    def hint(part):
        return lang_allow_hint(part, repos, cfg)

    text = read_text(os.path.join(d, tid + ".md"))
    out: list[str] = []
    for value in task_text.field(text, "Test"):
        out += _denied_parts(tid, "Test", value.replace("`", " "), allow, runners, hint)
    for line in task_text.done_block(text):
        for span in DONE_SPAN_RE.findall(line):
            if _is_command_span(span):
                out += _denied_parts(tid, "Done", span, allow, runners, hint)
    return out
