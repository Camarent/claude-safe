"""Detect the languages of a repo from marker files in its root (top level only, no deep walk)."""

import fnmatch
import logging
import os

from pipeline.configuration import (
    BASE_GUIDELINE,
    GUIDELINES_DIGEST_MAX_LINES,
    GUIDELINES_DIR,
    GUIDELINES_EXT,
    LANG_EXTENSIONS,
    LANG_MARKERS,
)
from pipeline.configuration.limits_run import LANG_ALLOW_KEY
from pipeline.util import read_text

logger = logging.getLogger(__name__)


def _has(repo, patterns, subdirs):
    for sub in subdirs:
        try:
            names = os.listdir(os.path.join(repo, sub))
        except OSError:
            continue
        if any(fnmatch.fnmatch(n, p) for n in names for p in patterns):
            return True
    return False


def detect(repo) -> list[str]:
    """-> the sorted language slugs whose marker files are in the repo root (cpp also looks in `src/`)."""
    return sorted(lang for lang, patterns, subdirs in LANG_MARKERS if _has(repo, patterns, subdirs))


def lang_allow(repos, cfg) -> list[str]:
    """-> the Bash patterns that setting `lang_allow` adds to the allowlist for the languages found in the roots of REPOS; [] when the project replaces the
    allowlist (`bash_allow`)."""
    found = {lang for repo in repos for lang in detect(repo)}
    return [pattern for lang, patterns in sorted(_lang_patterns(cfg).items()) if lang in found for pattern in patterns]


def _lang_patterns(cfg) -> dict[str, list[str]]:
    """-> the valid entries of setting `lang_allow`; {} when the project replaces the allowlist. A value that is no list of patterns allows nothing and is
    logged: read letter by letter, the text `go *` would allow every command."""
    by_lang = {} if cfg.get("bash_allow") else cfg.get(LANG_ALLOW_KEY) or {}
    if not isinstance(by_lang, dict):
        logger.warning("setting %s ignored: it must map a language to a list of command patterns", LANG_ALLOW_KEY)
        return {}
    valid = {}
    for lang, patterns in by_lang.items():
        if isinstance(patterns, list) and all(isinstance(p, str) and p.strip() for p in patterns):
            valid[lang] = patterns
        else:
            logger.warning("setting %s ignored for %s: it must be a list of command patterns", LANG_ALLOW_KEY, lang)
    return valid


def lang_allow_hint(command, repos, cfg) -> str:
    """-> why `lang_allow` does not allow COMMAND although it lists it: no repo of REPOS has a marker file of that language in its root; else ''."""
    found = {lang for repo in repos for lang in detect(repo)}
    for lang, files, _ in LANG_MARKERS:
        if lang not in found and any(fnmatch.fnmatchcase(command, p) for p in _lang_patterns(cfg).get(lang, ())):
            return f"; setting `{LANG_ALLOW_KEY}` allows it only in a repo with {' or '.join(files)} in its root"
    return ""


def _langs_for(path):
    ext = os.path.splitext(path)[1].lower()
    return [lang for lang, exts in LANG_EXTENSIONS if ext in exts]


def served(paths, guidelines_dir=GUIDELINES_DIR, overrides=None) -> list[str]:
    """-> the full paths of the guideline files for a task whose predicted PATHS are given: base.md, then the <lang>.md of each
    language those paths touch (docs-only paths name no language file). OVERRIDES (pipeline.json `guidelines`: lang -> file name)
    replaces the "<lang>.md" file name of that language."""
    overrides = overrides or {}
    langs = sorted({lang for path in paths for lang in _langs_for(path)})
    names = [BASE_GUIDELINE] + [overrides.get(lang, lang + GUIDELINES_EXT) for lang in langs]
    return [os.path.join(guidelines_dir, name) for name in names]


def text_of(files) -> str:
    """-> the whole text of the guideline FILES, each under its file name; a file that cannot be read is named as missing."""
    return "".join(f"\n## {os.path.basename(path)}\n{read_text(path).strip() or '(missing)'}\n" for path in files)


def digest(repo, changed_paths, guidelines_dir=GUIDELINES_DIR) -> list[str]:
    """-> at most GUIDELINES_DIGEST_MAX_LINES lines for the changed file types: the base guideline and the <lang>.md of each
    changed type, each preceded by its full path. No matching type -> the full path list only. `repo` is the repo the paths
    belong to; the guideline files are shared, so only the paths select them."""
    langs = sorted({lang for path in changed_paths for lang in _langs_for(path)})
    if not langs:
        return [os.path.join(guidelines_dir, f) for f in sorted(os.listdir(guidelines_dir)) if f.endswith(GUIDELINES_EXT)]
    files = [BASE_GUIDELINE] + [lang + GUIDELINES_EXT for lang in langs]
    pointers = [f"full guideline: {os.path.join(guidelines_dir, f)}" for f in files]
    cap = GUIDELINES_DIGEST_MAX_LINES - len(pointers)
    body: list[str] = []
    for f in files:
        with open(os.path.join(guidelines_dir, f), encoding="utf-8") as fh:
            body.extend(line.rstrip("\n") for line in fh)
    if len(body) <= cap:
        return pointers + body
    return pointers + body[: cap - 1] + ["... cut: read the full guideline files above"]
