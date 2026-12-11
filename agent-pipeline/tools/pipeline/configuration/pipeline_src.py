"""Where the pipeline install items live in the repo, and the pattern that names one of them in repo-relative text.

PIPELINE_SRC_DIR is the one definition of the source dir name. Before the move the items sat in LEGACY_PIPELINE_SRC_DIR;
pipeline_src_dir picks whichever dir a repo root holds. REPO_REL_MOVED_RE matches an item named as a repo-relative path."""

import re
from pathlib import Path

from .public import PUBLIC_ROOT_HOME_PREFIX

PIPELINE_SRC_DIR = "agent-pipeline"  # repo-relative dir that holds the pipeline install items after the move
LEGACY_PIPELINE_SRC_DIR = ".claude"  # repo-relative dir that holds them before the move; the fallback of pipeline_src_dir
MOVED_ITEMS: tuple[str, ...] = (
    "tools",
    "agents",
    "practices",
    "bin",
    "bin-host",
    "commands",
    "skills",
    "git",
    "paths.json",
    "settings.json",
    "ORCHESTRATOR.md",
    "EXTRA-TOOLS.md",
)  # install items under the pipeline source dir, by their name inside it


def pipeline_src_dir(root: Path) -> Path:
    """Return the pipeline source dir of the repo at root: PIPELINE_SRC_DIR when that dir exists there, else LEGACY_PIPELINE_SRC_DIR."""
    current = root / PIPELINE_SRC_DIR
    if current.is_dir():
        return current
    return root / LEGACY_PIPELINE_SRC_DIR


_ITEM_ALTERNATIVES = "|".join(re.escape(item) for item in MOVED_ITEMS)

# Matches the legacy dir + "/" + one moved item, when the text is repo-relative: not after a root-home prefix, "~/", "$HOME/" or
# "${HOME}/", not inside a longer name (word char or dot before), and ended by end, "/", whitespace, a quote, a backtick,
# ")", ":", ",", ";", "]" or a dot that is not followed by a word char.
REPO_REL_MOVED_RE = re.compile(
    r"(?<!"
    + re.escape(PUBLIC_ROOT_HOME_PREFIX)
    + r")(?<!~/)(?<!\$HOME/)(?<!\$\{HOME\}/)(?<![\w.])"
    + re.escape(LEGACY_PIPELINE_SRC_DIR)
    + "/(?:"
    + _ITEM_ALTERNATIVES
    + ")"
    + r"(?=$|[/\s'\"`)\]:,;]|\.(?!\w))"
)
