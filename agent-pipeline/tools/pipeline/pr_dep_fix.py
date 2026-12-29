"""Dependabot alerts the PR can fix: is the dependency already at its patched version in the PR head manifest? The manifest is read with `git show` and parsed (json for package-lock.json, tomllib for uv.lock and poetry.lock, a line split for requirements*.txt). Fail closed: an unknown manifest type, a read or parse error, a missing package and a non-numeric version all answer not fixed."""

import json
import re
import tomllib
from collections.abc import Callable
from pathlib import PurePosixPath

from . import pr_base

RELEASE_RE = re.compile(r"\d+(?:\.\d+)*")


def _py_name(name: str) -> str:
    """-> the PEP 503 name: extras left out, runs of `-_.` folded to `-`, lower case."""
    return re.sub(r"[-_.]+", "-", name.split("[", 1)[0].strip()).lower()


NPM_ALIAS_PREFIX = "npm:"
REQ_NAME_END = "<>=!~[ @"  # the characters that end the project name in a requirement line


def _npm_alias(name: str, version) -> tuple[str, object]:
    """-> the installed (package name, version) of a v1 entry: an alias is written `npm:<name>@<version>` and names the real package."""
    if isinstance(version, str) and version.startswith(NPM_ALIAS_PREFIX):
        target, sep, real = version[len(NPM_ALIAS_PREFIX) :].rpartition("@")
        if sep and target:
            return target, real
    return name, version


def _npm_v1(deps, out: dict) -> None:
    """Adds the `dependencies` tree of a v1 package-lock.json to OUT: package name -> [version] (nested entries too)."""
    if not isinstance(deps, dict):
        raise ValueError("package-lock dependencies is not an object")
    for name, entry in deps.items():
        if isinstance(entry, dict):
            package, version = _npm_alias(name, entry.get("version"))
            out.setdefault(package, []).append(version)
            _npm_v1(entry.get("dependencies") or {}, out)


def _npm_map(text: str) -> dict:
    """-> package-lock.json: package name -> [version] of every installed copy of the package (v2/v3 `packages` and v1 `dependencies`). An alias answers to the package it installs."""
    doc = json.loads(text)
    if not isinstance(doc, dict):
        raise ValueError("package-lock.json is not an object")
    out: dict = {}
    for key, entry in (doc.get("packages") or {}).items():
        if "node_modules/" in key and isinstance(entry, dict):
            package = entry.get("name") or key.rsplit("node_modules/", 1)[1]
            out.setdefault(package, []).append(entry.get("version"))
    _npm_v1(doc.get("dependencies") or {}, out)
    return out


def _toml_map(text: str) -> dict:
    """-> uv.lock or poetry.lock: PEP 503 name -> [version] of its `[[package]]` tables."""
    out: dict = {}
    for pkg in tomllib.loads(text).get("package", []):
        if isinstance(pkg, dict):
            out.setdefault(_py_name(str(pkg.get("name", ""))), []).append(pkg.get("version"))
    return out


def _req_name(spec: str) -> str:
    """-> the project name at the start of requirement SPEC: cut at the first of REQ_NAME_END (no regex)."""
    for mark in REQ_NAME_END:
        spec = spec.split(mark, 1)[0]
    return spec.strip()


def _req_map(text: str) -> dict:
    """-> requirements*.txt: PEP 503 name -> [pin] for every line of a package. A line with `==` gives its pin; any other line (range, bare name) gives "", which reads as non-numeric and so keeps the package not fixed."""
    out: dict = {}
    for line in text.splitlines():
        spec = line.split("#", 1)[0].split(";", 1)[0].strip()
        if not spec:
            continue
        words = spec.split("==", 1)[1].split() if "==" in spec else []
        out.setdefault(_py_name(_req_name(spec)), []).append(words[0] if words else "")
    return out


def _parser(path: str) -> Callable[[str], dict] | None:
    """-> the parser of the manifest at PATH, None when its type is unknown (fail closed)."""
    name = PurePosixPath(path).name
    if name == "package-lock.json":
        return _npm_map
    if name in ("uv.lock", "poetry.lock"):
        return _toml_map
    if name.startswith("requirements") and name.endswith(".txt"):
        return _req_map
    return None


def _release(version) -> tuple[int, ...] | None:
    """-> the numeric release of VERSION as ints; None for a non-string, a pre-release or any other non-numeric form."""
    if not isinstance(version, str) or not RELEASE_RE.fullmatch(version):
        return None
    try:
        return tuple(int(part) for part in version.split("."))
    except ValueError:  # a part over the int digit limit: fail closed
        return None


def _at_least(version, patched: str) -> bool:
    """-> True when the release VERSION is at or after PATCHED; a shorter release counts with zeros (2.31 is 2.31.0)."""
    have, want = _release(version), _release(patched)
    if have is None or want is None:
        return False
    width = max(len(have), len(want))
    return have + (0,) * (width - len(have)) >= want + (0,) * (width - len(want))


def highest_patched(versions: list[str]) -> str:
    """-> the highest of the first patched VERSIONS of every vulnerable range of one advisory and package: the version HEAD must reach. "" when a range has none (fail closed); a non-numeric one is returned as is, so the check fails closed."""
    if not versions or not all(versions):
        return ""
    for v in versions:
        if _release(v) is None:
            return v
    return max(versions, key=lambda v: _release(v) or ())


def fixed_on_branch(repo: str, head: str, path: str, package: str, patched: str) -> bool:
    """-> True when every entry of PACKAGE in the manifest PATH at HEAD is at PATCHED or later (pass highest_patched for an advisory with several ranges). False (keep the alert new) on any problem: unknown manifest type, git error, parse error, package not found, non-numeric version."""
    parse = _parser(path)
    if parse is None or not package or not patched:
        return False
    try:
        r = pr_base.git(repo, "show", f"{head}:{path}")
        if r.returncode:
            return False
        key = _py_name(package) if parse in (_toml_map, _req_map) else package
        versions = parse(r.stdout or "").get(key, [])
    except (pr_base.BlockedError, OSError, ValueError, AttributeError, TypeError):
        return False
    return bool(versions) and all(_at_least(v, patched) for v in versions)
