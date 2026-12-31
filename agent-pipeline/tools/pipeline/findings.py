"""Findings of a reviewer report: the `findings` list of its status block, checked once here.

A finding is an object {severity, file, line, text} with an optional area and, in an audit report, an id
(open_findings.ids_fault). severity is one of SEVERITIES: wrong and risky (introduced by
the diff) block a PASS and count; inherited (the base already had it) counts in none; nit counts as nit. The list is well formed when every
item is; findings_error names the first defect. This module imports only configuration, verdicts.py imports it."""

from .configuration.status_marks import FINDING_AREA_SECURITY, FINDINGS_KEY, SEVERITIES, SEVERITY_NIT, SEVERITY_RISKY, SEVERITY_WRONG

BLOCKING_SEVERITIES = (SEVERITY_WRONG, SEVERITY_RISKY)  # the findings that block a PASS and count as a defect


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def finding_error(item) -> str:
    """-> why ITEM is no well-formed finding (object with str file and text, int line, a SEVERITIES word, an optional area of security); "" when it is one."""
    if not isinstance(item, dict):
        return "finding is not an object"
    if not (isinstance(item.get("file"), str) and isinstance(item.get("text"), str) and _is_int(item.get("line"))):
        return "finding file, line or text missing or of the wrong type"
    if item.get("severity") not in SEVERITIES:
        return f"finding severity {item.get('severity')!r} is not one of {', '.join(SEVERITIES)}"
    if "area" in item and item["area"] != FINDING_AREA_SECURITY:
        return f"finding area {item['area']!r} is not {FINDING_AREA_SECURITY!r}"
    return ""


def findings_error(value) -> str:
    """-> why VALUE, the `findings` value of a status block, is no well-formed list (a list of findings; an empty list is well formed); "" when it is one."""
    if not isinstance(value, list):
        return f"{FINDINGS_KEY} is not a list"
    for item in value:
        error = finding_error(item)
        if error:
            return error
    return ""


def findings_counts(items: list[dict]) -> dict:
    """-> {wrong, risky, nit}: the findings ITEMS of each of those severities; inherited counts in none. ITEMS is a well-formed list (findings_error)."""
    return {name: sum(1 for item in items if item["severity"] == name) for name in (SEVERITY_WRONG, SEVERITY_RISKY, SEVERITY_NIT)}


def blocking(items: list[dict]) -> list[dict]:
    """-> the wrong and risky findings of ITEMS, a well-formed list (findings_error)."""
    return [item for item in items if item["severity"] in BLOCKING_SEVERITIES]


def has_blocking(items: list[dict]) -> bool:
    """True when a finding of ITEMS is wrong or risky. ITEMS is a well-formed list (findings_error)."""
    return bool(blocking(items))
