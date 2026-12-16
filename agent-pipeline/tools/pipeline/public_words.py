"""Public-words scan: which git-tracked text lines contain a forbidden word (case-insensitive, whole text, not regex)."""

import hashlib
import os
import re

from . import gitx
from .configuration import (
    GIT_QUICK_TIMEOUT_S,
    GIT_SAFE_ENV,
    PUBLIC_BINARY_SNIFF_BYTES,
    PUBLIC_HOME_PREFIX,
    PUBLIC_ROOT_CLAUDE_DIR,
    PUBLIC_ROOT_HOME_PREFIX,
    release_branch,
)

_HIT = "{file}:{line}: {word}"  # one hit line: path, 1-based line number, the word found
_NAME_TOKEN = re.compile(r"[a-z0-9_-]+")  # a private-name candidate: a run of lowercase letters, digits, _ and -
_ROOT_OUTSIDE_CLAUDE = re.compile(re.escape(PUBLIC_ROOT_HOME_PREFIX) + r"(?!" + re.escape(PUBLIC_ROOT_CLAUDE_DIR) + r")")  # a root-home path not into .claude


class ScanError(Exception):
    """The tracked files could not be listed, so the scan cannot say it is clean."""


def stage_added_lines(repo, cfg) -> dict[str, list[tuple[int, str]]]:
    """-> {file: [(line, text)]} for the lines the stage adds: `git diff -U0` from the merge-base of the release branch and HEAD. Raises ScanError when the base or the diff cannot be read (the gate then fails closed)."""
    rel = release_branch(repo, cfg)
    mb = gitx.try_run(repo, "merge-base", rel, "HEAD", timeout=GIT_QUICK_TIMEOUT_S)
    if mb is None or mb.returncode != 0 or not mb.stdout.strip():
        raise ScanError(f"scan failed: no stage base: cannot find the merge-base of {rel} and HEAD")
    diff = gitx.try_run(repo, "diff", "-U0", "--no-color", mb.stdout.strip(), "HEAD", timeout=GIT_QUICK_TIMEOUT_S)
    if diff is None or diff.returncode != 0:
        raise ScanError("scan failed: git could not diff the stage against its base")
    return gitx.added_lines(diff.stdout)


def split_on_stage(new, added) -> tuple[list[tuple[str, int, str, str]], list[tuple[str, int, str, str]]]:
    """-> (blocking, on_base) from `new` records: `blocking` are the hits on a line the stage adds, `on_base` the hits on lines that were already there."""
    added_at = {(rel, n) for rel, rows in added.items() for n, _text in rows}
    blocking = [rec for rec in new if (rec[0], rec[1]) in added_at]
    on_base = [rec for rec in new if (rec[0], rec[1]) not in added_at]
    return blocking, on_base


def hits(repo, words) -> list[str]:
    """-> ["file:line: word", ...] for every line of every tracked text file of `repo` that contains a word of `words` (case-insensitive). Raises ScanError as records() does."""
    return [_HIT.format(file=rel, line=n, word=w) for rel, n, w, _text in records(repo, words)]


def hit_key(rel, word, text) -> str:
    """-> the baseline key of one hit: `file TAB word TAB line text stripped`. No line number: the key stays the same when lines above the hit move."""
    return f"{rel}\t{word}\t{text.strip()}"


def read_baseline(path) -> set[str]:
    """-> set of hit keys listed in the baseline file at `path`. Blank lines and lines starting with # are ignored. A missing file is an empty baseline. Raises ScanError when the file exists but cannot be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        return set()
    except OSError:
        raise ScanError(f"scan failed: cannot read baseline {path}") from None
    return {s for s in (line.strip() for line in lines) if s and not s.startswith("#")}


def diff(found, baseline) -> tuple[list[tuple[str, int, str, str]], list[str]]:
    """-> (new, stale): `new` are the records of `found` whose hit key is not in `baseline`, in scan order; `stale` are the baseline keys no record matches, sorted. A key listed once covers every identical line."""
    new = []
    seen = set()
    for rec in found:
        key = hit_key(rec[0], rec[2], rec[3])
        seen.add(key)
        if key not in baseline:
            new.append(rec)
    return new, sorted(baseline - seen)


def records(repo, words, skip=()) -> list[tuple[str, int, str, str]]:
    """-> [(file, line, word, text), ...] for every line of every tracked text file of `repo` that contains a word of `words` (case-insensitive). `line` is 1-based, `text` the raw line. Empty words -> []. Blank words are ignored: an empty pattern would match every line; the rest are stripped. Binary files (NUL byte in the first PUBLIC_BINARY_SNIFF_BYTES) and the repo-relative files in `skip` are not scanned. Raises ScanError when git cannot list the tracked files."""
    needles = [w.strip() for w in words if w and w.strip()]
    if not needles:
        return []
    found = []
    for rel, lines in _scan_files(repo, skip):
        found.extend(_hits(rel, lines, needles))
    return sorted(found, key=lambda rec: (rec[0], rec[1], rec[2]))


def blame_commit(repo, rel, line) -> str | None:
    """-> the full sha of the commit that last wrote line `line` (1-based) of `rel` at HEAD, or None when git cannot say (no such line, git error, timeout). Bounded by GIT_QUICK_TIMEOUT_S."""
    r = gitx.try_run(repo, "blame", "--porcelain", "-L", f"{line},{line}", "--", rel, timeout=GIT_QUICK_TIMEOUT_S)
    if r is None or r.returncode != 0 or not r.stdout.strip():
        return None
    return r.stdout.split(None, 1)[0].lstrip("^")


def rule_records(repo, root_allowed_files, name_hashes, internal_paths, skip=()) -> list[tuple[str, int, str, str]]:
    """-> [(file, line, word, text), ...] for the rule hits of every tracked file of `repo` not in `skip`. Words: 'home-path' (a line holds PUBLIC_HOME_PREFIX), 'root-path' (a line holds PUBLIC_ROOT_HOME_PREFIX not followed by PUBLIC_ROOT_CLAUDE_DIR, unless the file is in `root_allowed_files`), 'private-name' (a lowercased token of [a-z0-9_-]+ hashes with sha256 to a digest in `name_hashes`), 'internal-path' (a tracked file under a prefix of `internal_paths`, line 0). Private-name and internal-path records carry text '' so no baseline key holds the name or the path. Raises ScanError as records() does."""
    allowed = set(root_allowed_files)
    hashed = set(name_hashes)
    prefixes = tuple(p for p in internal_paths if p)
    found = []
    for rel in _tracked_files(repo):
        if rel in skip:
            continue
        if rel.startswith(prefixes):
            found.append((rel, 0, "internal-path", ""))
        lines = _text_lines_of(repo, rel)
        if lines is not None:
            found.extend(_rule_hits(rel, lines, allowed, hashed))
    return found


def _tracked_files(repo) -> list[str]:
    """-> the git-tracked paths of `repo`, names kept raw. Raises ScanError when git cannot list them."""
    # -z: NUL-separated, names kept raw (git would quote non-ASCII names and the open() would fail)
    listed = gitx.try_run(repo, "ls-files", "-z", timeout=GIT_QUICK_TIMEOUT_S, env={**os.environ, **GIT_SAFE_ENV})
    if listed is None or listed.returncode != 0:
        raise ScanError("scan failed: git could not list the tracked files")
    return sorted(filter(None, listed.stdout.split("\0")))


def _scan_files(repo, skip):
    """Yield (file, lines) for each tracked text file of `repo` not in `skip`. A tracked symlink names a target outside the repo: it is not repo text, so it is not yielded."""
    for rel in _tracked_files(repo):
        if rel in skip or os.path.islink(os.path.join(repo, rel)):
            continue
        lines = _text_lines_of(repo, rel)
        if lines is not None:
            yield rel, lines


def _rule_hits(rel, lines, allowed, hashed) -> list[tuple[str, int, str, str]]:
    """-> (file, line, word, text) for the content rules that hit a line of `rel`. `allowed` lifts the root-path rule; `hashed` is the set of private-name digests."""
    root_ok = rel in allowed
    out = []
    for n, text in enumerate(lines, 1):
        if PUBLIC_HOME_PREFIX in text:
            out.append((rel, n, "home-path", text))
        if not root_ok and _ROOT_OUTSIDE_CLAUDE.search(text):
            out.append((rel, n, "root-path", text))
        if hashed and _has_hashed_token(text, hashed):
            out.append((rel, n, "private-name", ""))
    return out


def _has_hashed_token(text, hashed) -> bool:
    """True when a lowercased token of `text` hashes (sha256 hex of its UTF-8 bytes) to a digest in `hashed`. A token inside a longer token is not a token of its own."""
    return any(hashlib.sha256(tok.encode("utf-8")).hexdigest() in hashed for tok in _NAME_TOKEN.findall(text.lower()))


def _text_lines_of(repo, rel) -> list[str] | None:
    """The lines of a tracked file, or None for a binary file (NUL byte in the first PUBLIC_BINARY_SNIFF_BYTES). Raises ScanError when it cannot be read."""
    try:
        with open(os.path.join(repo, rel), "rb") as f:
            head = f.read(PUBLIC_BINARY_SNIFF_BYTES)
            if b"\0" in head:
                return None
            raw = head + f.read()
    except OSError:
        raise ScanError(f"scan failed: cannot read tracked file {rel}") from None
    return raw.decode("utf-8", errors="replace").splitlines()


def _hits(rel, lines, needles) -> list[tuple[str, int, str, str]]:
    """-> (file, line, word, text) for each line that contains a needle, case-insensitive."""
    return [(rel, n, w, text) for n, text in enumerate(lines, 1) for w in needles if re.search(re.escape(w), text, re.IGNORECASE)]
