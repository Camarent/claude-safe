"""vibe_prompt: the prompt a Mistral Vibe run gets for one role: the lp navigation lines first, then the agent file's role rules without the
Claude-only tool lines, the guideline digest for the changed paths and a stop rule. The repo's own context files (AGENTS.md and the like)
are never read or passed; the session args carry the prompt and nothing else."""

import os
import re

from . import guidelines, vibe_confine, vibe_guard
from .configuration import (
    ADD_DIR_FLAG,
    DEFAULT_AGENTS_DIR,
    ENV_AGENTS_DIR,
    GUIDELINES_DIR,
    INSTALLED_FOLDER,
    LP_LINE,
    MUTATION_LABEL,
    MUTATION_LINE,
    SCOPE_NOTES_DIR,
    SYSTEM_FLAG,
    VIBE_CLAUDE_ONLY_TOOLS,
    VIBE_PATH_RULE,
    WORK_DIR,
    tool_cmd,
    tool_setting,
)
from .configuration.handoff import GUIDELINES_HEAD, SHARED_MARK
from .report_preflight import done_line
from .util import split_fence

CLAUDE_ONLY = re.compile(r"\b(" + "|".join(VIBE_CLAUDE_ONLY_TOOLS) + r")\b")
SENTENCE_END = re.compile(r"(?<=\.) ")
MUTATION_ASKED = re.compile(rf"\b{MUTATION_LABEL}\b", re.I)  # the Done line asks for the mutation report line


def _cap_line() -> str:
    """-> the refusal-cap bullet of the tool notes, with the cap the run really uses (VIBE_MAX_DENIALS; 0 = no cap)."""
    cap = tool_setting("VIBE_MAX_DENIALS")
    if not cap:
        return "- No cap on refused calls in this run. When a refusal cannot be re-formed, stop and reply `BLOCKED: <what you need>`."
    return f"- The run stops with a BLOCKED answer at the cap of {cap} refused calls. When a refusal cannot be re-formed, stop and reply `BLOCKED: <what you need>`."


def tool_notes() -> str:
    """-> the tool notes of a vibe run; the refusal cap is read from the configuration on each call."""
    return (
        "Tools in this run (Mistral Vibe, headless: a call that needs an approval is refused, nothing asks you):\n"
        "- Read a file with the read_file tool or `cat FILE`. There is no grep tool: search in bash with `grep PATTERN FILE...`, or `grep -rn PATTERN DIR` for a folder. List with `ls DIR` or `find DIR -name PATTERN` (no -exec). Pipes such as `| head -20` and `2>/dev/null` work.\n"
        "- Refused in bash: `grep -r` over a path outside the worktree and the read roots, or after a `cd` the guard cannot follow, `grep -R` (it follows links), `ls -R`, `sh -c`, brace expansion `{a,b}`, and `git push`. "
        "A command name holding a `$` (`$cmd f`, `${cmd} f`, `$(echo find) . -delete`) is refused in bash: write the command name literally, and put a script body in a file with the write_file tool. "
        "`xargs` is refused only when the words it runs are refused: a recursive read outside the worktree and the read roots, or a `find` with a hidden action word (`echo a | xargs grep -n x` runs). "
        "Allowed forms: name the files (`grep needle docs/a.md docs/b.md`, a glob like `docs/*.md` works), or give a path inside the worktree (`grep -rn needle docs`). "
        "The shell starts in the job worktree: run each command there with no `cd`. "
        "A `cd` out of the worktree is refused, except into a read folder when the rest of the command only reads; the job scratch folder above the worktree is not a read folder, so a `cd` there is refused too. Two refusals of one rule stop the run. "
        "A leading `cd` to the worktree is dropped only when the command is rewritten; do not `cd` elsewhere, "
        "since a `cd` to another directory is kept; absolute paths inside the worktree work too. "
        "A `cd` into a read folder (the practices and tools folders, or the project work dir) is allowed when the rest of the command only reads. "
        "Do not retry a refused call in another form: find the files first, "
        "for example `find docs -name '*.md'`.\n"
        "- The `.work/` folder is readable file by file with paths as the assignment gives them. You may write there, with the write_file or edit tool, only the files the assignment's Outputs line names; any other write there is refused. "
        "The report's input file (`.in`) is written with write_file; the report file itself only with the command the assignment names.\n" + _cap_line()
    )


def paths_note(worktree, scratch="") -> str:
    """-> the line that names the folders the run may write: the job worktree and, when set, its scratch folder, each by its absolute path."""
    root = os.path.abspath(worktree)
    where = f"`{root}` (the job worktree)" + (f" and `{os.path.abspath(scratch)}` (the scratch folder, for temp files)" if scratch else "")
    return (
        f"Allowed folders: write only under {where}, plus the files the Outputs line of the assignment names. "
        "A recursive grep (`grep -r`) outside the worktree and the read folders is refused."
    )


def stop_rule() -> str:
    """-> the stop rule, naming wt.py in the installed tools folder (read at call time, so a patched TOOLS_DIR shows)."""
    return (
        f"Stop rule: fix the bug, run the Test line once. When it passes, commit the work with `{tool_cmd('wt.py')} commit` if the assignment asks for a commit, "
        "write the report as the assignment says, and stop. If it cannot pass, reply `ESCALATE: <one line>` or `BLOCKED: <one line>` and stop."
    )


def _drop_claude_sentences(line):
    """-> the line without its Claude-only sentences; the other sentences of the line stay."""
    return " ".join(sentence for sentence in SENTENCE_END.split(line) if not CLAUDE_ONLY.search(sentence))


def readable_paths(text) -> str:
    """-> TEXT with each installed folder the run may read (PIPELINE_READ_DIRS) named by its real path. A file or folder of the installed home
    the run may not read gets a note, so the run does not try it: a refused read counts toward the stop."""
    real = {os.path.basename(d): d for d in vibe_confine.PIPELINE_READ_DIRS}
    return INSTALLED_FOLDER.sub(lambda m: real[m[1]] + m[2] if m[1] in real else f"{m[1]}{m[2]} (not readable in this run)", text)


def report_lines(task_prompt) -> str:
    """-> the report line the task's Done line asks for (the mutation line, in the configured format), or '' when the Done line asks none."""
    if MUTATION_ASKED.search(done_line(task_prompt)):
        return (
            f"Report line: the Done line asks a mutation. Put this line in the report text, with your own text in place of the placeholder: `{MUTATION_LINE}`."
        )
    return ""


def render(agent_text, task_prompt, repo, changed_paths, guidelines_dir=GUIDELINES_DIR, scratch=""):
    """-> (prompt, session args) for one vibe run. The frontmatter is not sent; `repo` is the folder the run works in,
    `scratch` its scratch folder (both named in the prompt)."""
    _, body = split_fence(agent_text)
    lp_lines = [line for line in body.split("\n") if LP_LINE.match(line)]
    rules = [_drop_claude_sentences(line) for line in body.split("\n") if not LP_LINE.match(line)]
    rules = [line for line in rules if line.strip()]
    digest = [] if GUIDELINES_HEAD in task_prompt else guidelines.digest(repo, changed_paths, guidelines_dir)  # a brief with the full text needs no digest
    sections = [
        readable_paths("\n".join(lp_lines)),
        "Role rules:\n" + readable_paths("\n".join(rules).strip()),
        "Guidelines for the changed files:\n" + readable_paths("\n".join(digest)) if digest else "",
        tool_notes(),
        paths_note(repo, scratch),
        report_lines(task_prompt),
        VIBE_PATH_RULE,
        stop_rule(),
        "Assignment:\n" + task_prompt.strip(),
    ]
    prompt = "\n\n".join(section for section in sections if section.strip())
    return prompt, ["-p", prompt]


def _flag_values(args, flag):
    """-> the value after each FLAG in the claude session ARGS."""
    return [args[i + 1] for i, a in enumerate(args[:-1]) if a == flag]


def work_dirs(dirs):
    """-> the dirs among DIRS whose basename is the project work dir (WORK_DIR), in order: the one rule for which add-dir is a work dir."""
    return [d for d in dirs if os.path.basename(os.path.normpath(d)) == WORK_DIR]


def session_inputs(args, repo, changed_paths=(), scratch=""):
    """-> (prompt, agent tools, read dirs) of the vibe run for the claude session ARGS (claude.claude_args: `--agent NAME`, `--add-dir D`, the task prompt last).
    The prompt is render() of the agent file and both parts of the brief (briefs.shared_text, the task prompt); the tools are the agent file's
    frontmatter tools; the read dirs are the `.work` dirs the session may read (its task file and the stage reports) and the `.notes` dir next to each, the only add-dir the vibe run takes besides the practices folder: the project root stays out.
    An agent without a file (or no agent) runs on the task prompt alone with no tool list."""
    shared = [text for text in _flag_values(args, SYSTEM_FLAG) if text.startswith(SHARED_MARK)]  # not the turn cap of a claude session
    task_prompt = "\n\n".join([*shared, args[-1]])
    agents = _flag_values(args, "--agent")
    agent_file = os.path.join(os.environ.get(ENV_AGENTS_DIR, DEFAULT_AGENTS_DIR), agents[0] + ".md") if agents else ""
    read_dirs = work_dirs(_flag_values(args, ADD_DIR_FLAG))
    notes_dirs = [os.path.join(os.path.dirname(os.path.normpath(d)), SCOPE_NOTES_DIR) for d in read_dirs]  # the project notes sit next to `.work`
    read_dirs += [d for d in notes_dirs if os.path.isdir(d)]
    if not agent_file or not os.path.isfile(agent_file):
        return task_prompt, (), read_dirs
    with open(agent_file, encoding="utf-8") as f:
        agent_text = f.read()
    prompt, _ = render(agent_text, task_prompt, repo, changed_paths, scratch=scratch)
    return prompt, vibe_guard.frontmatter_tools(agent_file), read_dirs
