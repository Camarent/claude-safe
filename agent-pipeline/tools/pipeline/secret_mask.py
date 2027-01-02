"""Secrets in a text that leaves its place: a message to the owner, or the error of one session that goes into the prompt of the next."""

import re
from collections.abc import Iterable

REMOVED = "[removed]"
URL_RE = re.compile(r"\b[a-z][a-z0-9+.-]{0,31}://[^\s'\"<>]*[^\s'\"<>.,;:)]", re.IGNORECASE)
CREDENTIAL_PATTERNS = (  # bot tokens, bearer values, named secrets and long opaque keys
    re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{30,}"),
    re.compile(r"(?<=\bbearer )[A-Za-z0-9._~+/=-]+", re.IGNORECASE),
    re.compile(r"\bauthorization:\s*basic\s+[A-Za-z0-9+/=._~-]+", re.IGNORECASE),
    re.compile(r"(?:token|password|secret|key)\"?\s*[:=]\s*\"?[^\s,;\"}]+", re.IGNORECASE),
    re.compile(r"(?<![A-Za-z0-9_-])(?:sk|gh[pousr]|glpat|github_pat|xox[abp])[-_][A-Za-z0-9_-]{16,}"),
    re.compile(r"(?<![A-Za-z0-9_-])AKIA[0-9A-Z]{16}(?![A-Za-z0-9_-])"),  # AWS access key id
    re.compile(r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{35}"),  # Google API key
)
SECRET_PATTERNS = (URL_RE, *CREDENTIAL_PATTERNS)


def masked(text: str, patterns: Iterable[re.Pattern[str]] = SECRET_PATTERNS) -> str:
    """-> TEXT with REMOVED in the place of every match of PATTERNS: every secret, and every URL."""
    for pattern in patterns:
        text = pattern.sub(REMOVED, text)
    return text
