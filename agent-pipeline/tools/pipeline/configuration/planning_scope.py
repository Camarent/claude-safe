"""Scope boundary rule of the plan check: a code task whose Pattern file is a nearby shared module outside its Predicted paths."""

SCOPE_WARN_PREFIX = "scope-boundary:"  # warning prefix of plan_rules_scope.check_scope_boundary; plan_check.errors_of never fails on it
SCOPE_PATTERN_RE = r"(?im)^Pattern:[ \t]*`?([\w./-]+\.\w+)`?"  # the file a task's Pattern line names (group 1); its symbol after it is not read
SCOPE_BOUNDARY_RE = r"(?im)^\W*scope\s*:|\bdo not (?:touch|edit|change|modify)\b|\bdon'?t (?:touch|edit)\b"  # wording that bounds a task: a Scope: line or a do-not-touch phrase
SCOPE_NON_CODE_EXTS = (".md", ".rst", ".txt")  # a Pattern file with one of these is a document, not code: no scope advisory
