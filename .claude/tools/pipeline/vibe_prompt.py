"""vibe_prompt: the prompt a Mistral Vibe run gets for one role: the lp navigation lines first, then the agent file's role rules without the
Claude-only tool lines, the guideline digest for the changed paths and a stop rule. The repo's own context files (AGENTS.md and the like)
are never read or passed; the session args carry the prompt and nothing else."""

import re

from . import guidelines
from .configuration import GUIDELINES_DIR, VIBE_CLAUDE_ONLY_TOOLS

# the agent-file lines that teach lp navigation (kept, moved to the top of the prompt)
LP_LINE = re.compile(r"^(Code navigation:|Locating code:|Unknown location:|For `lp )")
CLAUDE_ONLY = re.compile(r"\b(" + "|".join(VIBE_CLAUDE_ONLY_TOOLS) + r")\b")
SENTENCE_END = re.compile(r"(?<=\.) ")
STOP_RULE = "Stop rule: when the Test line passes, stop. If it cannot pass, reply `ESCALATE: <one line>` or `BLOCKED: <one line>` and stop."


def split_frontmatter(text):
    """-> (frontmatter lines without the --- fences, body text); ([], text) when there is no frontmatter."""
    lines = text.split("\n")
    if lines and lines[0] == "---" and "---" in lines[1:]:
        end = lines.index("---", 1)
        return lines[1:end], "\n".join(lines[end + 1 :])
    return [], text


def _drop_claude_sentences(line):
    """-> the line without its Claude-only sentences; the other sentences of the line stay."""
    return " ".join(sentence for sentence in SENTENCE_END.split(line) if not CLAUDE_ONLY.search(sentence))


def render(agent_text, task_prompt, repo, changed_paths, guidelines_dir=GUIDELINES_DIR):
    """-> (prompt, session args) for one vibe run. The frontmatter is not sent; `repo` only names the repo the paths belong to."""
    _, body = split_frontmatter(agent_text)
    lp_lines = [line for line in body.split("\n") if LP_LINE.match(line)]
    rules = [_drop_claude_sentences(line) for line in body.split("\n") if not LP_LINE.match(line)]
    rules = [line for line in rules if line.strip()]
    digest = guidelines.digest(repo, changed_paths, guidelines_dir)
    sections = [
        "\n".join(lp_lines),
        "Role rules:\n" + "\n".join(rules).strip(),
        "Guidelines for the changed files:\n" + "\n".join(digest),
        STOP_RULE,
        "Assignment:\n" + task_prompt.strip(),
    ]
    prompt = "\n\n".join(section for section in sections if section.strip())
    return prompt, ["-p", prompt]
