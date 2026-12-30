"""The installed packages of the lock and manifest files of Go, Rust, pnpm and Yarn, for the Dependabot check of pr_dep_fix: package name -> the version of
every
copy. A version that is no plain release (a git ref, a pseudo-version, a replaced module) stays as written, so the caller reads it as unknown."""

import re
import tomllib
from collections.abc import Callable, Iterable

REPLACED = "replaced"  # stands for the version of a Go module that a `replace` line swaps for other code
_GO_LINE_RE = re.compile(r"^(?:require\s+)?(\S+)\s+v([\w.+-]+)$")
_GO_BLOCK_RE = re.compile(r"^(\w+)\s*\($")
_YARN_VERSION_RE = re.compile(r"^  version:? \"?([^\"\s]+)\"?$")


def _map(pairs: Iterable[tuple[str, str]]) -> dict:
    out: dict = {}
    for name, version in pairs:
        out.setdefault(name, []).append(version)
    return out


def _go_version(text: str) -> str:
    return text.removesuffix("+incompatible")


def go_mod(text: str) -> dict:
    """-> go.mod: module -> [version] of its `require` lines; a module named by a `replace` line is REPLACED."""
    pairs, block = [], ""
    for raw in text.splitlines():
        line = raw.split("//", 1)[0].strip()
        if m := _GO_BLOCK_RE.match(line):
            block = m[1]
        elif line == ")":
            block = ""
        elif block == "replace" or line.startswith("replace "):
            words = line.removeprefix("replace ").split()
            pairs += [(words[0], REPLACED)] if words else []
        elif (block == "require" or (not block and line.startswith("require "))) and (m := _GO_LINE_RE.match(line)):
            pairs.append((m[1], _go_version(m[2])))
    return _map(pairs)


def go_sum(text: str) -> dict:
    """-> go.sum: module -> [version] of every module whose code it pins; a `/go.mod` row pins no code."""
    rows = [line.split() for line in text.splitlines()]
    return _map((r[0], _go_version(r[1].removeprefix("v"))) for r in rows if len(r) == len(("module", "version", "hash")) and not r[1].endswith("/go.mod"))


def cargo_lock(text: str) -> dict:
    """-> Cargo.lock: crate -> [version] of its `[[package]]` tables."""
    return _map((str(p.get("name", "")), p.get("version", "")) for p in tomllib.loads(text).get("package", []))


def _spec(text: str) -> tuple[str, str]:
    """-> (package, version or range) of `name@range`; an alias `x@npm:real@range` answers to the package it installs."""
    at = text.find("@", 1)
    if at < 0:
        return text, ""
    name, rest = text[:at], text[at + 1 :]
    inner = rest.removeprefix("npm:")
    if rest != inner and "@" in inner[1:]:
        return _spec(inner)
    return name, inner


def pnpm_lock(text: str) -> dict:
    """-> pnpm-lock.yaml: package -> [version] of the keys of its `packages` map (`/foo/1.0.0`, `/foo@1.0.0(peer@2.0.0)`, `foo@1.0.0`)."""
    old = re.search(r"^lockfileVersion: '?5", text, re.M) is not None
    pairs, inside = [], False
    for line in text.splitlines():
        if line and not line.startswith(" "):
            inside = line.rstrip() == "packages:"
        elif inside and (m := re.match(r"^  ['\"]?(\S.*?)['\"]?:(?: \{.*\})?$", line)):
            key = m[1].removeprefix("/")
            if old:
                name, _, version = key.rpartition("/")
                pairs.append((name, version.split("_", 1)[0]))
            else:
                pairs.append(_spec(key.split("(", 1)[0]))
    return _map(pairs)


def yarn_lock(text: str) -> dict:
    """-> yarn.lock, v1 and Berry: package -> [version] of its entries."""
    pairs, name = [], ""
    for line in text.splitlines():
        if line and line[0] not in " #":
            name = _spec(line.split(",", 1)[0].strip().rstrip(":").strip('"'))[0]
        elif name and (m := _YARN_VERSION_RE.match(line)):
            pairs.append((name, m[1]))
            name = ""
    return _map(pairs)


PARSERS: dict[str, Callable[[str], dict]] = {
    "go.mod": go_mod,
    "go.sum": go_sum,
    "Cargo.lock": cargo_lock,
    "pnpm-lock.yaml": pnpm_lock,
    "yarn.lock": yarn_lock,
}
