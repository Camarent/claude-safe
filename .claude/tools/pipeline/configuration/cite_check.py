"""Names of the cite check: how a `path:line` cite is found and how far a named symbol may sit from it, plus the docs folder key."""

import re

CITE_WINDOW_LINES = 3  # lines either side of a cited line where the symbol named just before the cite must occur
CITE_SKIP_DIRS = frozenset(
    {".git", ".venv", ".uv", "node_modules", ".wt", ".work", "__pycache__"}
)  # folders not searched when a bare file name in a cite is resolved to its one tracked file
CITE_EXTENSIONS = ("py", "md", "sh", "yml", "yaml", "toml", "json", "js", "ts", "go", "rs", "c", "h", "java", "txt")  # extensions a cite path may end in
CITE_RE = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w-]+\.(?:" + "|".join(CITE_EXTENSIONS) + r")):(\d+)(?:-(\d+))?\b")  # path:line or path:start-end
CITE_BACKTICK_FILE_RE = re.compile(r"`((?:[\w.-]+/)*[\w-]+\.(?:" + "|".join(CITE_EXTENSIONS) + r"))`")  # a backticked file name with a cite extension, no line
LINE_CITE_RE = re.compile(
    r"\b[\w./-]+\.(?:" + "|".join(CITE_EXTENSIONS) + r")(?!\w):\d+(?:-\d+)?\b|\blines?\s+\d+(?:\s*-\s*\d+)?\b",
    re.IGNORECASE,
)  # a line cite: `path.ext:N` or `path.ext:N-M` for any CITE_EXTENSIONS ext, or prose `line N` / `lines N-M`
LINE_CITE_ASK_RE = re.compile(r"\bno line (?:cites?|numbers?)\b", re.IGNORECASE)  # a Done line that asks for no line cites: the no-line-cites check runs on it
LINE_CITE_PREFIX = "line-cite:"  # error prefix of no_line_cites.check_no_line_cites: a Done line asks for no line cites and names one
CITE_URL_RE = re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.-]*://\S+")  # URLs are not cites: `https://host:80/x`
CITE_SYMBOL_BEFORE_RE = re.compile(r"`([A-Za-z_]\w*)`[\s(]*$")  # a backticked symbol right before a cite
CITE_PATTERN_SYMBOL_RE = re.compile(
    r"`?([\w./-]+\.\w+)`?[ \t]+`?([A-Za-z_]\w*)`?"
)  # the value of a `Pattern:` line naming a file and the symbol it holds, no line: group 1 the file, group 2 the symbol
CITE_DEF_RE = r"\b(?:def|class|function|func|fn|const|let|var)\s+{sym}\b"  # template: a definition of the symbol
CITE_WORD_RE = r"\b{sym}\b"  # template: any occurrence of the symbol
CITE_CHECK_KEY = "cite_check"  # pipeline.json key: the cite check runs after the Test lines are green (testrun.py)
CITE_CHECK_DEFAULT = True  # the key when pipeline.json does not set it
CITE_DIFF_MAX_CHARS = 10**7  # the job diff is read whole (testrun.py): a cut would hide the files past it
DOCS_DIR_KEY = "docs_dir"  # pipeline.json key: folder below the repo that holds the docs


def docs_dir_of(cfg: dict) -> str:
    """-> the docs folder of pipeline.json `cfg` (DOCS_DIR_KEY), "" when unset: the docs checks are off."""
    return str(cfg.get(DOCS_DIR_KEY) or "")
