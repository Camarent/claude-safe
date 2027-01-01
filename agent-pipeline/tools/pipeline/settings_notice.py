"""The advisory lines of a start command: one per old or unknown name in the project's settings, with what becomes of it. They change no exit code."""

import sys
from collections.abc import Mapping
from pathlib import Path

from .configuration import ENV_AGENT_SESSION, ENV_OVERRIDES, LOCAL_CONFIG_FILE, PROJECT_FILE
from .configuration.project_file import advisories, parse

_TOLD: set[str] = set()  # the lines this process wrote: a feature run starts many stages


def _text_of(path: Path) -> str:
    """-> the text of PATH, "" when it cannot be read as text."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


def _lines(source: str, text: str) -> list[str]:
    """-> the advisory lines for the settings object in TEXT, each after SOURCE; none when TEXT is no JSON object (the loader reports that)."""
    try:
        data = parse(text)
    except ValueError:
        return []
    return [f"{source}: {line}" for line in advisories(data, of_project=source == PROJECT_FILE)] if isinstance(data, dict) else []


def tell(workspace: str, environ: Mapping[str, str]) -> None:
    """Write the lines of the settings of WORKSPACE on stderr, each once per process. An agent session gets none: the file is the owner's, and the
    lines would fill its context at every check."""
    if environ.get(ENV_AGENT_SESSION):
        return
    sources = [(name, _text_of(Path(workspace, name))) for name in (PROJECT_FILE, LOCAL_CONFIG_FILE)]
    for source, text in (*sources, (ENV_OVERRIDES, environ.get(ENV_OVERRIDES, ""))):
        for line in _lines(source, text):
            if line not in _TOLD:
                _TOLD.add(line)
                sys.stderr.write(line + "\n")
