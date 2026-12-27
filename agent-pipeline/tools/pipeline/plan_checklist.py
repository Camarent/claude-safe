"""The `## Acceptance checklist` section of Plan.md: finding, reading and rewriting its lines."""

import re

from .configuration import ACCEPTANCE_CMD_TAG, ACCEPTANCE_EYES_TAG, ACCEPTANCE_NONE_TAG

CHECKLIST_HEAD = "## Acceptance checklist"  # `plan-init` writes it empty; `check` fails until it holds `- cmd:` / `- eyes:` lines
SECTION_PREFIX = "## "  # the start of any level-2 heading
BULLET_PREFIX = "- "  # the start of a checklist line


def section_body(text, is_head, stop_prefix) -> str | None:
    """The text after the first line `is_head` accepts (that line must end with a newline), up to the next line that starts with `stop_prefix`; None
    when there is no such heading."""
    lines = text.split("\n")
    for i, line in enumerate(lines[:-1]):
        if is_head(line):
            body = []
            for nxt in lines[i + 1 :]:
                if nxt.startswith(stop_prefix):
                    break
                body.append(nxt)
            return "\n".join(body)
    return None


def checklist_items(plan_md_text) -> list[str]:
    """Bullet lines under `## Acceptance checklist` (up to the next `## `); [] when the section is missing or empty."""
    body = section_body(plan_md_text, lambda ln: ln.rstrip(" \t") == CHECKLIST_HEAD, "## ")
    return [ln for ln in (body or "").splitlines() if re.match(r"\s*[-*] \S", ln)]


def checklist_with(plan_md_text, lines) -> str:
    """plan_md_text with the body of `## Acceptance checklist` replaced by LINES, then one blank line before the next `## ` heading; a plan without the
    section gets it appended. Same input gives the same text."""
    all_lines = plan_md_text.split("\n")
    body = [*lines, ""]
    for i, ln in enumerate(all_lines):
        if ln.rstrip(" \t") == CHECKLIST_HEAD:
            end = next((k for k in range(i + 1, len(all_lines)) if all_lines[k].startswith(SECTION_PREFIX)), len(all_lines))
            return "\n".join([*all_lines[:i], CHECKLIST_HEAD, *body, *all_lines[end:]])
    base = plan_md_text.rstrip("\n")
    return (base + "\n\n" if base else "") + "\n".join([CHECKLIST_HEAD, *body])


_EXPECTED_RE = re.compile(r"\s+\([^()]*\)\s*$")  # trailing `(expected result)` of a cmd line


def acceptance_items(plan_md_text) -> list[tuple[str, str]]:
    """-> [(tag, text)] of the checklist lines, tag = `cmd:`, `eyes:` or "" for a line with neither. A cmd text loses surrounding backticks and a
    trailing `(expected result)`."""
    out = []
    for ln in checklist_items(plan_md_text):
        body = re.sub(r"^\s*[-*] ", "", ln).strip()
        tag = next((t for t in (ACCEPTANCE_CMD_TAG, ACCEPTANCE_EYES_TAG) if body.startswith(t)), "")
        text = body[len(tag) :].strip()
        if tag == ACCEPTANCE_CMD_TAG:
            text = (_EXPECTED_RE.sub("", text) or text).strip("` ")
        out.append((tag, text if tag else body))
    return out


def none_line_reason(line) -> str | None:
    """The reason of a `- none: <reason>` checklist line (stripped, "" when blank); None when LINE is not a none line."""
    body = re.sub(r"^\s*[-*] ", "", line).strip()
    if not body.startswith(ACCEPTANCE_NONE_TAG):
        return None
    return body[len(ACCEPTANCE_NONE_TAG) :].strip()
