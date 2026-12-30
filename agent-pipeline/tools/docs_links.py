"""Check relative links and #anchors in markdown files (stdlib only; `scripts/dev.sh links`).

Inline code spans and fenced code blocks are not links: a backticked name is never checked.
Each broken link prints one line `<doc>: [<text>](<target>): <reason>`; any broken link exits 1.

Why stdlib: lychee was tried first (pinned, synced) but could not run offline, so this check
replaces it. Duplicate headings get GitHub's `-1`, `-2` suffixes.
"""

import re
import sys
from pathlib import Path

FENCE = re.compile(r"^\s*(```|~~~)")
CODE_SPAN = re.compile(r"`[^`]*`")
LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
REFERENCE = re.compile(r"^ {0,3}\[([^\]^][^\]]*)\]:\s*<?([^\s>]+)")  # a reference definition `[text]: target`; `[^1]:` is a footnote
HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
EXTERNAL = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


def raw_lines(text):
    """Yield the lines outside fenced code blocks, unchanged."""
    fenced = False
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced:
            yield line


def prose_lines(text):
    """Yield the lines outside fenced code blocks, with inline code spans blanked."""
    for line in raw_lines(text):
        yield CODE_SPAN.sub("", line)


def slug(heading):
    """GitHub-style anchor of a heading: lower case, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def anchors(path):
    """Anchors of the headings in path; heading text keeps its inline code, so `links` slugs as links.

    A repeated heading slug gets GitHub's suffix: the second `x` is `x-1`, the third `x-2`.
    """
    seen: dict[str, int] = {}
    out: set[str] = set()
    for line in raw_lines(path.read_text(encoding="utf-8")):
        if not (m := HEADING.match(line)):
            continue
        base = slug(m.group(1))
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.add(base if n == 0 else f"{base}-{n}")
    return out


def problems(doc):
    """Return one message per broken relative link or anchor in the markdown file doc."""
    out = []
    for line in prose_lines(doc.read_text(encoding="utf-8")):
        for text, target in LINK.findall(line) + REFERENCE.findall(line):
            if EXTERNAL.match(target):
                continue
            path, _, fragment = target.partition("#")
            dest = doc.parent / path if path else doc
            if not dest.exists():
                out.append(f"{doc}: [{text}]({target}): no such file")
            elif fragment and dest.suffix == ".md" and fragment not in anchors(dest):
                out.append(f"{doc}: [{text}]({target}): no such anchor")
    return out


def markdown_files(paths):
    """Yield (path, error) pairs: each markdown file under the arguments, or one error per missing argument."""
    for p in paths:
        path = Path(p)
        if not path.exists():
            yield p, f"{p}: no such file or directory"
        elif path.is_dir():
            yield from ((doc, None) for doc in sorted(path.rglob("*.md")))
        else:
            yield path, None


def main(argv):
    errors: list[str] = []
    for doc, error in markdown_files(argv):
        errors.extend([error] if error else problems(doc))
    for e in errors:
        print(e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
