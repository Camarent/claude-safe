"""Pipeline home and tool paths, the command index (`cs-*` names) and the qrun wrapper patterns."""

import itertools
import os
import re

from pipeline import cmdnames

from .public import PUBLIC_ROOT_CLAUDE_DIR

# Where the pipeline lives (the folder with tools/, agents/, practices/). Derived from this file, so a clone, a worktree and the
# container (/root/.claude) all work without edits; env PIPELINE_HOME overrides. Never write /root/.claude as a literal elsewhere.
HOME = os.environ.get("PIPELINE_HOME") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TOOLS_DIR = os.path.join(HOME, "tools")
CS_WAVE = os.path.join(HOME, "bin", "cs-wave")  # the stage/feature driver entry point (scripts/pipeline_auto.py execs it)
CS_PLAN = os.path.join(HOME, "bin", "cs-plan")  # the installed plan wrapper: host agents call it by this full path
WAVE_MODES = ("feature", "run")  # cs-wave subcommands the auto-mode launcher starts
NO_TERMINAL_NOTE = (  # printed by the auto-mode launcher when it has no terminal: the stage would die with its session
    "pipeline_auto: no terminal attached. Launch this through the Bash tool with run_in_background, never a plain &\n"
)
ASK_HOME = os.path.join(
    os.path.expanduser("~"), ".local", "share", "claude-safe", "code-search"
)  # host folder of the embedding library and model (search/ask_env.py fills it)
ASK_VENV_PY = os.path.join(ASK_HOME, "venv", "bin", "python")  # the embedding library's own venv (env ASK_CODE_PY overrides: the image sets it)
ASK_MODEL_DIR = os.path.join(ASK_HOME, "model")  # the embedding model files (env ASK_MODEL_PATH overrides: the image sets it)
ASK_CACHE_DIR = os.path.join(ASK_HOME, "cache")  # what the embedding libraries write beside the model, kept out of ~/.cache
ASK_BUILD_LOCK = os.path.join(ASK_HOME, "build.lock")  # held by the one vector build of this host
ENV_ASK_PY = "ASK_CODE_PY"  # overrides ASK_VENV_PY
NO_ASK_PY = "/nonexistent/python"  # ENV_ASK_PY of a test run: same result with and without the library on the host, and no search server starts
ASK_EMBED_MODEL = "BAAI/bge-small-en-v1.5"  # the embedding model of `lp find`; the image bakes the same files
ASK_MODEL_REPO = "qdrant/bge-small-en-v1.5-onnx-q"  # where its ONNX files are downloaded from
ASK_MODEL_REVISION = "aa8f8b060edb00e03bfdd08813a2949946c8ba55"  # the commit of ASK_MODEL_REPO that is installed
ASK_EMBED_PACKAGES = ("fastembed==0.9.1", "numpy==2.6.0")  # what the venv gets; the Dockerfile pins the same versions
ASK_INSTALL_TIMEOUT_S = 120  # seconds the whole install (packages and model download) may take; the next sync tries again
ASK_EMBED_THREADS = max(1, (os.cpu_count() or 2) // 4)  # threads of the embedding model, in the search server and in the background vector build
ASK_MAX_PENDING_SHARE = (
    0.03  # `lp find` ranks with the vectors only when at most this share of the chunks has none: a part of them pushes out better keyword hits
)
SEARCH_MIN_FREE_MB = 3000  # below this much available memory no warm language server and no vector build starts, and the idle servers end
LSP_POOL_MAX = 2  # warm language servers at once, all projects and worktrees together (env of the same name overrides); one can hold 1 GB
LSP_POOL_IDLE_S = 120  # seconds a warm language server may stay unused (env LSP_POOL_IDLE overrides)
LSP_SERVER_MAX_MB = 1000  # a warm language server that holds more is closed when no request uses it, and its project gets one-shot servers from then on
LSP_POOL_CHECK_S = 10.0  # seconds between two checks of the warm language servers against these limits
CODESRV_MAX_MB = 600  # the search server ends itself between requests when it holds more; the next call starts a fresh one
VERDICT_PREFIX = "VERDICT: "  # first line of a step's output: the driver reads the verdict word after it
AGENTS_DIR = os.path.join(HOME, "agents")
PRACTICES_DIR = os.path.join(HOME, "practices")
GUIDELINES_DIR = os.path.join(PRACTICES_DIR, "guidelines")  # guidelines.py / prepare_repo.py: one <lang>.md per language plus base.md
CLAUDE_PROJECTS_DIR = os.path.join("~", PUBLIC_ROOT_CLAUDE_DIR, "projects")  # Claude Code's transcript root; expanduser at use, never write the literal path


def tool_cmd(script) -> str:
    """Command prefix that runs a pipeline tool in isolated mode: tool_cmd("qrun.py") -> "python3 -I <tools>/qrun.py"."""
    return f"python3 -I {os.path.join(TOOLS_DIR, script)}"


def cs_index():
    """The command index of this home, or None when paths.json is missing or unreadable (matchers then fall back to the python form)."""
    try:
        return cmdnames.load(HOME)
    except (OSError, ValueError):  # no or bad paths.json: the matchers use the python form, as documented
        return None


def cs_names(index=None) -> tuple[str, ...]:
    """Every container-side `cs-*` name (prefix from the index) plus its aliases that carry the prefix; derived from cmdnames.names_for."""
    index = index or cs_index()
    if not index:
        return ()
    keys = cmdnames.commands(index, "container")
    return tuple(dict.fromkeys(n for k in keys for n in cmdnames.names_for(index, k) if n.startswith(index["prefix"])))


QRUN_WRAPPER = next((n for n in cs_names() if n.endswith("qrun")), "cs-qrun")  # the wrapper name of qrun.py
REPORT_WRITE_CMD = "cs-report write"  # the one cs-report call an agent may run (tools/cs_report.py)
REPORT_INPUT_SUFFIX = ".in"  # ends the name of a report's input file, which cs-report reads: the report path plus this
QRUN_PATTERN = (  # head of a qrun call: `python3 -I .../qrun.py`, a bare path to it, or the wrapper
    rf"(?:(?:python3?\s+(?:-\w+\s+)*)?[\"']?\S*qrun\.py[\"']?|(?:\S*/)?{re.escape(QRUN_WRAPPER)})"
)


EARLIER_REPORT_SUFFIX = ".earlier-{n}"  # ends the name of the n-th report that earlier attempts of the same session left; no report name ends like it


def earlier_report_path(report: str) -> str:
    """-> where the REPORT of an earlier attempt goes when the next one starts: the first free name, so each attempt keeps its own. Not the report path, where
    it would pass as the next one's."""
    names = (report + EARLIER_REPORT_SUFFIX.format(n=n) for n in itertools.count(1))
    return next(name for name in names if not os.path.exists(name))


def report_input_path(report: str) -> str:
    """-> the file an agent writes for `cs-report write`, beside the REPORT it becomes. A file, not a heredoc: Claude Code refuses a shell command
    whose text holds, for example, a quote after an opening brace."""
    return report + REPORT_INPUT_SUFFIX


INSTALLED_NOTE = (  # system text of every agent session: an agent file names installed files without the machine's path
    f"Installed files: `~/.claude/` in your rules is `{HOME}/`, also where `~` is another folder; `practices/<file>` is `{HOME}/practices/<file>` and"
    f" `<role>/rare-rules.md` is `{HOME}/agents/<role>/rare-rules.md`. Open each with the Read tool by that full path."
)


def allowed(*words) -> str:
    """Verdict list as written in a report instruction: allowed(DONE, FAIL) -> "DONE|FAIL"."""
    return "|".join(words)
