"""Name check of the docs: every command, flag, setting and file name a doc puts in code formatting must exist (stdlib only).

Scanned: tracked markdown only (the root files except the changelog, docs/, the pipeline readme and orchestrator, and the agent, practice, command
and skill markdown).
Checked: inline code spans and fenced blocks. A code file is any tracked non-markdown file outside the tests and the allow
file. A test file adds only its def, class and constant names (a doc may name a test helper, not a string a test holds).
Each hit prints one line `<doc>: <kind> <name>`; any hit exits 1.
- command: a `cs-` token needs a wrapper in the pipeline bin or bin-host folder; `scripts/dev.sh <sub>` needs that case in the dev script.
- flag: a `--flag` token must occur literally in a code file.
- setting: a backticked snake_case or UPPER_SNAKE token must occur as a word in a code file, or name a tracked file without its
  suffix (inline spans only).
- file: a token that looks like a repo path (a slash or a known suffix) must resolve from the root, the pipeline folder,
  the doc folder, or as a tracked base name.
Exceptions: stale_names_allow.json, one entry per name with a reason. Usage: python3 -I stale_names.py [ROOT].
"""

import json
import os
import posixpath
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pipeline import gitx

ALLOW_FILE = Path(__file__).with_name("stale_names_allow.json")
CHANGELOG = "changelog.md"
PIPELINE_DIR = "agent-pipeline"
BIN_DIRS = ("agent-pipeline/bin", "agent-pipeline/bin-host")  # image wrappers and host wrappers
DEV_SCRIPT = "scripts/dev.sh"
DOC_DIRS = (
    "docs/",
    "agent-pipeline/agents/",
    "agent-pipeline/practices/",
    "agent-pipeline/commands/",
    "agent-pipeline/skills/",
)
DOC_FILES = ("agent-pipeline/README.md", "agent-pipeline/ORCHESTRATOR.md")
WORK_DIR = ".work/"
FILE_SUFFIXES = (".py", ".sh", ".md", ".json", ".toml", ".yml", ".yaml", ".js", ".ts", ".txt", ".cfg", ".ini")
UNSAFE_PATH_CHARS = frozenset("<*$@{~=>#(")  # placeholder, glob, variable, assignment, shebang or call syntax: not a path
KINDS = ("command", "flag", "setting", "file")
STRIP_CHARS = "\"'`()[],;:!?"

FENCE = re.compile(r"^\s*(```|~~~)")
SPAN = re.compile(r"`([^`]+)`")
LINE_SUFFIX = re.compile(r":\d+$")
COMMAND = re.compile(r"cs-[a-z0-9][a-z0-9-]*")
FLAG = re.compile(r"--[a-z][a-z0-9-]*")
SETTING = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+|[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+")
SUBCOMMAND = re.compile(r"[a-z][a-z0-9-]*")
CASE_LABEL = re.compile(r"^\s*([a-z][a-z0-9-]*(?:\|[a-z][a-z0-9-]*)*)\)", re.MULTILINE)
ALLOW_REL = f"{PIPELINE_DIR}/tools/{ALLOW_FILE.name}"
TEST_PATH = re.compile(r"(^|/)tests?/|(^|/)test_[^/]*$|_test\.py$")  # Python test modules: def and class names are read from them
TEST_NAME = re.compile(r"^\s*(?:async\s+def|def|class)\s+([A-Za-z_]\w*)|^([A-Z][A-Z0-9_]*)\s*(?::[^=\n]*)?=", re.MULTILINE)


@dataclass(frozen=True)
class Index:
    """What the docs may name: tracked paths, base names, code text and words, dev-script labels, exceptions."""

    paths: frozenset[str]  # tracked files and their parent folders
    basenames: frozenset[str]  # base names of tracked files
    code: str  # text of every code file outside the tests and the allow file
    words: frozenset[str]  # word tokens of the code text, plus the def, class and constant names of the tests
    stems: frozenset[str]  # base names of tracked files without the suffix (module and test-file names)
    labels: frozenset[str]  # case labels of the dev script
    allow: frozenset[tuple[str, str]]  # (kind, name) exceptions


def tracked_files(root: Path) -> list[str]:
    """Tracked paths of the git repo root, sorted; a git error raises ValueError."""
    proc = gitx.run(str(root), "ls-files", "-z")
    if proc.returncode:
        raise ValueError(f"git ls-files failed in {root}: {proc.stderr.strip()}")
    return sorted(p for p in proc.stdout.split("\0") if p)


def is_doc(rel: str) -> bool:
    """True for a markdown file the name check scans: root files but the changelog, and the doc folders."""
    if not rel.endswith(".md"):
        return False
    if "/" not in rel:
        return rel.lower() != CHANGELOG
    return rel in DOC_FILES or rel.startswith(DOC_DIRS)


def is_test(rel: str) -> bool:
    """True for a tracked non-markdown test file: its words do not count, only its def, class and constant names."""
    return not rel.endswith(".md") and bool(TEST_PATH.search(rel))


def is_code(rel: str) -> bool:
    """True for a tracked non-markdown file outside the tests and the allow file: the text that words and flags come from."""
    return not rel.endswith(".md") and not is_test(rel) and rel != ALLOW_REL


def def_names(text: str) -> frozenset[str]:
    """The def, class and UPPER_CASE constant names of a test file text; its string values do not count."""
    return frozenset(a or b for a, b in TEST_NAME.findall(text))


def tracked_paths(tracked: list[str]) -> frozenset[str]:
    """Tracked files plus every folder above them."""
    out = set(tracked)
    for rel in tracked:
        parent = posixpath.dirname(rel)
        while parent and parent not in out:
            out.add(parent)
            parent = posixpath.dirname(parent)
    return frozenset(out)


def dev_labels(text: str) -> frozenset[str]:
    """Subcommand case labels of the dev script text; `test|ptest)` gives both labels."""
    return frozenset(label for group in CASE_LABEL.findall(text) for label in group.split("|"))


def build_index(root: Path, tracked: list[str], allow: frozenset[tuple[str, str]]) -> Index:
    """Read the code files once and build the index every doc is checked against."""
    code = "\n".join((root / rel).read_text(encoding="utf-8", errors="replace") for rel in tracked if is_code(rel))
    tests = "\n".join((root / rel).read_text(encoding="utf-8", errors="replace") for rel in tracked if is_test(rel))
    labels = dev_labels((root / DEV_SCRIPT).read_text(encoding="utf-8", errors="replace")) if DEV_SCRIPT in tracked else frozenset()
    return Index(
        paths=tracked_paths(tracked),
        basenames=frozenset(posixpath.basename(rel) for rel in tracked),
        code=code,
        words=frozenset(re.findall(r"\w+", code)) | def_names(tests),
        stems=frozenset(posixpath.splitext(posixpath.basename(rel))[0] for rel in tracked),
        labels=labels,
        allow=allow,
    )


def tokens(text: str):
    """Whitespace tokens of text, with quotes, brackets, trailing punctuation and a `:line` suffix removed."""
    for raw in text.split():
        tok = LINE_SUFFIX.sub("", raw.strip(STRIP_CHARS).rstrip("."))
        if tok:
            yield tok


def is_path(tok: str) -> bool:
    """True for a token that looks like a repo path: a slash or a known suffix, and no placeholder, url, absolute or work-folder form."""
    if tok in FILE_SUFFIXES or not tok.strip("./"):  # a bare suffix or a run of dots and slashes names no file
        return False
    if "://" in tok or tok.startswith(("/", WORK_DIR)) or UNSAFE_PATH_CHARS & set(tok):
        return False
    return "/" in tok or tok.endswith(FILE_SUFFIXES)


def resolves(tok: str, index: Index, doc_dir: str) -> bool:
    """True when tok names a tracked path from the root, the pipeline folder or the doc folder, or a tracked base name."""
    rel = tok.rstrip("/")
    for base in ("", PIPELINE_DIR, doc_dir):
        if posixpath.normpath(posixpath.join(base, rel)) in index.paths:
            return True
    return posixpath.basename(rel) in index.basenames


def token_hits(tok: str, index: Index, doc_dir: str, in_span: bool) -> list[tuple[str, str]]:
    """The (kind, name) problems of one token; settings are checked in inline spans only."""
    found = []
    if COMMAND.fullmatch(tok) and not any(f"{d}/{tok}" in index.paths for d in BIN_DIRS):
        found.append(("command", tok))
    if FLAG.fullmatch(tok) and not re.search(rf"{re.escape(tok)}(?![\w-])", index.code):
        found.append(("flag", tok))
    if in_span and SETTING.fullmatch(tok) and tok not in index.words | index.stems:
        found.append(("setting", tok))
    if is_path(tok) and not resolves(tok, index, doc_dir):
        found.append(("file", tok))
    return found


def subcommand_hits(toks: list[str], index: Index) -> list[tuple[str, str]]:
    """Each `scripts/dev.sh <sub>` whose sub is not a case label of the dev script."""
    return [
        ("command", nxt)
        for prev, nxt in zip(toks, toks[1:], strict=False)
        if posixpath.basename(prev) == "dev.sh" and SUBCOMMAND.fullmatch(nxt) and nxt not in index.labels
    ]


def text_hits(text: str, index: Index, doc_dir: str, in_span: bool) -> list[tuple[str, str]]:
    """The problems of one span or fenced line."""
    toks = list(tokens(text))
    found = [hit for tok in toks for hit in token_hits(tok, index, doc_dir, in_span)]
    return found + subcommand_hits(toks, index)


def doc_hits(text: str, doc_dir: str, index: Index) -> list[tuple[str, str]]:
    """Distinct (kind, name) problems of a markdown text, in order, minus the exceptions."""
    found: list[tuple[str, str]] = []
    in_fence = False
    for line in text.splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
        elif in_fence:
            found += text_hits(line, index, doc_dir, False)
        else:
            for span in SPAN.findall(line):
                found += text_hits(span, index, doc_dir, True)
    return [hit for hit in dict.fromkeys(found) if hit not in index.allow]


def scan(root: Path, allow: frozenset[tuple[str, str]]) -> list[str]:
    """One `<doc>: <kind> <name>` line per problem in the tracked docs of root."""
    tracked = tracked_files(root)
    index = build_index(root, tracked, allow)
    out = []
    for rel in tracked:
        if is_doc(rel):
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
            out += [f"{rel}: {kind} {name}" for kind, name in doc_hits(text, posixpath.dirname(rel), index)]
    return out


def load_allow(path: Path) -> frozenset[tuple[str, str]]:
    """The (kind, name) exceptions of an allow file; each entry needs a kind of KINDS, a name and a reason."""
    entries = json.loads(path.read_text(encoding="utf-8"))["allow"]
    out = set()
    for entry in entries:
        kind, name, reason = entry.get("kind"), entry.get("name"), entry.get("reason")
        if kind not in KINDS or not name or not reason:
            raise ValueError(f"{path}: an allow entry needs a kind of {KINDS}, a name and a reason: {entry}")
        out.add((kind, name))
    return frozenset(out)


def main(argv: list[str]) -> int:
    root = Path(argv[0]) if argv else Path.cwd()
    try:
        hits = scan(root, load_allow(ALLOW_FILE))
    except (OSError, ValueError) as err:
        print(f"stale_names: {err}", file=sys.stderr)
        return 2
    for line in hits:
        print(line)
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
