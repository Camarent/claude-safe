"""pr-ready alerts of a PR, split into new (the PR adds them) and old (the base has them too). Code scanning is compared with the base branch by (rule, path, message); Dependabot and secret-scanning are repo-level with no per-branch view, so they count as new when their file (manifest path, secret location) is in the PR diff; a Dependabot alert also counts as old when it has no patched version, the PR head already holds it (pr_dep_fix), or the current base already holds the package vulnerable. The diff and the base are taken against origin/<base> after a fetch. The alerts API is read through `gh api`; the status codes in ALERTS_OFF_STATUS mean the API is off for the repo and are skipped, any other failure blocks."""

import re
from dataclasses import dataclass

from . import pr_base, pr_dep_fix, pr_mode
from .configuration.limits import GIT_NETWORK_TIMEOUT_S
from .configuration.literals import GIT_REMOTE
from .configuration.pr_gates import ALERTS_MARK, ALERTS_OFF_STATUS, ALERTS_PER_PAGE


class FindingsReadError(pr_base.BlockedError):
    """The alerts of a PR could not be read: never read as "no alerts" (a merge must not pass on it)."""


@dataclass
class Alert:
    kind: str
    number: int | None
    rule: str
    severity: str
    path: str
    line: int | None
    message: str
    help: str
    url: str


def _http_status(r) -> int | None:
    """-> the HTTP status gh prints on a failed API call (`HTTP 404`), None when it prints none."""
    m = re.search(r"HTTP (\d{3})", f"{r.stderr or ''}{r.stdout or ''}")
    return int(m.group(1)) if m else None


def _pages(text, endpoint) -> list:
    """-> the alert dicts of the JSON arrays gh prints one after another (`--paginate` joins the pages); FindingsReadError on bad JSON."""
    out: list[dict] = []
    for obj in pr_base.json_pages(text, lambda: FindingsReadError(f"gh api {endpoint} gave no JSON")):
        if not isinstance(obj, list):
            raise FindingsReadError(f"gh api {endpoint} gave no alert list")
        for x in obj:
            if not isinstance(x, dict):
                raise FindingsReadError(f"gh api {endpoint} gave a non-alert item")
            out.append(x)
    return out


def _read(run, repo, endpoint, feature, say):
    """-> the alert dicts of ENDPOINT, None when the API is off for the repo (one line said). Any other failure raises FindingsReadError."""
    r = run(["gh", "api", endpoint, "--paginate"], repo)
    if r.returncode:
        status = _http_status(r)
        if status in ALERTS_OFF_STATUS:
            say(f"{feature} alerts skipped: the API is off for this repo (HTTP {status})")
            return None
        raise FindingsReadError(f"gh api {endpoint} failed: {(r.stderr or r.stdout or '').strip()}")
    return _pages(r.stdout, endpoint)


def _code_alert(x) -> Alert:
    rule = x.get("rule") or {}
    inst = x.get("most_recent_instance") or {}
    loc = inst.get("location") or {}
    return Alert(
        kind="code-scanning",
        number=x.get("number"),
        rule=rule.get("id") or "",
        severity=rule.get("security_severity_level") or rule.get("severity") or "",
        path=loc.get("path") or "",
        line=loc.get("start_line"),
        message=(inst.get("message") or {}).get("text") or "",
        help=rule.get("help") or rule.get("description") or "",
        url=x.get("html_url") or "",
    )


def _code_key(a: Alert):
    """Identity of a code-scanning alert across branches: the line is left out, so a moved line stays the same alert."""
    return (a.rule, a.path, a.message)


def _dependabot_alert(x) -> Alert:
    adv = x.get("security_advisory") or {}
    dep = x.get("dependency") or {}
    return Alert(
        kind="dependabot",
        number=x.get("number"),
        rule=adv.get("ghsa_id") or "",
        severity=adv.get("severity") or "",
        path=dep.get("manifest_path") or "",
        line=None,
        message=adv.get("summary") or "",
        help=adv.get("description") or "",
        url=x.get("html_url") or "",
    )


def _patched(x) -> str:
    """-> the first patched version of Dependabot alert X, "" when GitHub names none."""
    return ((x.get("security_vulnerability") or {}).get("first_patched_version") or {}).get("identifier") or ""


def _package(x) -> str:
    """-> the package name of Dependabot alert X, "" when missing."""
    return ((x.get("dependency") or {}).get("package") or {}).get("name") or ""


def _range_patched(x) -> list[str]:
    """-> the first patched version of every vulnerable range of Dependabot alert X for its package; "" for a range that names none."""
    name = _package(x)
    vulns = (x.get("security_advisory") or {}).get("vulnerabilities") or []
    return [
        ((v.get("first_patched_version") or {}).get("identifier") or "") for v in vulns if isinstance(v, dict) and (v.get("package") or {}).get("name") == name
    ]


def _vuln_ranges(x) -> list[tuple[str, str]]:
    """-> (vulnerable_version_range, first_patched_version) of every vulnerable range of Dependabot alert X for its
    package, the alert's own range first; the range string may be empty (reads as every version below the patched)."""
    name = _package(x)
    out = []
    sv = x.get("security_vulnerability") or {}
    patched = (sv.get("first_patched_version") or {}).get("identifier") or ""
    if patched:
        out.append((sv.get("vulnerable_version_range") or "", patched))
    vulns = (x.get("security_advisory") or {}).get("vulnerabilities") or []
    out.extend(
        (v.get("vulnerable_version_range") or "", (v.get("first_patched_version") or {}).get("identifier") or "")
        for v in vulns
        if isinstance(v, dict) and (v.get("package") or {}).get("name") == name
    )
    return out


def _secret_alert(x) -> Alert:
    return Alert(
        kind="secret-scanning",
        number=x.get("number"),
        rule=x.get("secret_type") or "",
        severity="",
        path="",
        line=None,
        message=x.get("secret_type_display_name") or "",
        help="",
        url=x.get("html_url") or "",
    )


def _code_scanning(run, repo, pr_number, base_ref, say):
    """-> (new, old) code-scanning alerts of the PR, or None when the API is off. A base the API cannot show counts as having no alerts (fail closed)."""
    per_page = f"per_page={ALERTS_PER_PAGE}"
    pr_items = _read(run, repo, f"repos/{{owner}}/{{repo}}/code-scanning/alerts?pr={pr_number}&state=open&{per_page}", "code-scanning", say)
    if pr_items is None:
        return None
    base_items = (
        _read(run, repo, f"repos/{{owner}}/{{repo}}/code-scanning/alerts?ref=refs/heads/{base_ref}&state=open&{per_page}", "code-scanning base", say) or []
    )
    base_keys = {_code_key(_code_alert(x)) for x in base_items}
    new: list[Alert] = []
    old: list[Alert] = []
    for x in pr_items:
        a = _code_alert(x)
        (old if _code_key(a) in base_keys else new).append(a)
    return new, old


def _pr_diff(repo, base_ref, head) -> set | None:
    """-> the paths the PR branch HEAD changes against BASE_REF, None when git cannot tell (fail closed)."""
    try:
        r = pr_base.git(repo, "diff", "--name-only", "-z", f"{base_ref}...{head}")
    except (pr_base.BlockedError, OSError):
        return None
    if r.returncode:
        return None
    return {p for p in (r.stdout or "").split("\0") if p}


def _secret_paths(run, repo, number) -> list[str]:
    """-> the file paths of secret alert NUMBER from its locations endpoint; [] when the read fails or holds none (the caller counts that as new)."""
    if number is None:
        return []
    endpoint = f"repos/{{owner}}/{{repo}}/secret-scanning/alerts/{number}/locations"
    try:
        r = run(["gh", "api", endpoint, "--paginate"], repo)
        locations = [] if r.returncode else _pages(r.stdout, endpoint)
    except (pr_base.BlockedError, FindingsReadError):
        return []
    paths = []
    for loc in locations:
        details = loc.get("details")
        if isinstance(details, dict) and isinstance(details.get("path"), str):
            paths.append(details["path"])
    return paths


def _time_split(pairs, diff):
    """-> (new, old) of repo-level alerts, given as (Alert, paths): new when one path is in the PR diff DIFF; new too when DIFF is None (unknown) or the alert has no path (fail closed)."""
    new: list[Alert] = []
    old: list[Alert] = []
    for a, paths in pairs:
        known = [p for p in paths if p]
        (new if diff is None or not known or any(p in diff for p in known) else old).append(a)
    return new, old


def _dependabot_split(items, diff, repo, base, head, say):
    """-> (new, old) of the Dependabot alerts ITEMS. Old when the alert has no patched version (said), when its manifest is in DIFF and HEAD already holds the patched version (said), or when its manifest is in DIFF and BASE already holds the package vulnerable (said: the PR does not add it). Otherwise new: an unknown DIFF or missing path counts as new (fail closed)."""
    new, old = [], []
    for x in items:
        a = _dependabot_alert(x)
        patched = _patched(x)
        ranges = [patched, *_range_patched(x)] if patched else []
        if not patched:
            say(f"dependabot alert {a.number} on {a.path}: no patched version, kept old")
            old.append(a)
        elif diff is not None and a.path and a.path not in diff:
            old.append(a)
        elif diff is not None and a.path and pr_dep_fix.fixed_on_branch(repo, head, a.path, _package(x), pr_dep_fix.highest_patched(ranges)):
            say(f"dependabot alert {a.number} on {a.path}: fixed on {head}, kept old")
            old.append(a)
        elif diff is not None and a.path and pr_dep_fix.vulnerable_on_base(repo, base, a.path, _package(x), _vuln_ranges(x)):
            say(f"dependabot alert {a.number} on {a.path}: vulnerable on {base} already, kept old")
            old.append(a)
        else:
            new.append(a)
    return new, old


def _current_base(repo, base_ref, say) -> str:
    """-> GIT_REMOTE/BASE_REF after a fetch of that branch; the local BASE_REF (said) when the fetch fails.
    The alerts are split against the base as it is now, not the merge base a reused stage branch was cut from."""
    try:
        r = pr_base.git(repo, "-c", pr_mode.GH_CRED, "fetch", GIT_REMOTE, base_ref, timeout=GIT_NETWORK_TIMEOUT_S)
    except (pr_base.BlockedError, OSError):
        r = None
    if r is not None and r.returncode == 0:
        return f"{GIT_REMOTE}/{base_ref}"
    say(f"base {base_ref} not fetched: dependabot alerts split against the local {base_ref}")
    return base_ref


def pr_alerts(repo, pr_number, base_ref, head, run=pr_base.run, say=print) -> dict:
    """-> {new: [Alert], old: [Alert], diff: set | None} of the alerts of PR_NUMBER whose branch is HEAD. Dependabot alerts are new when their manifest is in the PR diff and not yet fixed on HEAD nor already vulnerable on the current base; secret alerts are new when their file is in the PR diff. DIFF is the paths of that diff against the current base (None when git cannot tell), one `git diff` per call. Raises FindingsReadError when a read fails."""
    new, old = [], []
    code = _code_scanning(run, repo, pr_number, base_ref, say)
    if code is not None:
        new.extend(code[0])
        old.extend(code[1])
    base = _current_base(repo, base_ref, say)
    diff = _pr_diff(repo, base, head)
    dependabot = _read(run, repo, "repos/{owner}/{repo}/dependabot/alerts?state=open", "dependabot", say)
    if dependabot is not None:
        n, o = _dependabot_split(dependabot, diff, repo, base, head, say)
        new.extend(n)
        old.extend(o)
    secrets = _read(run, repo, "repos/{owner}/{repo}/secret-scanning/alerts?state=open", "secret-scanning", say)
    if secrets is not None:
        n, o = _time_split([(_secret_alert(x), _secret_paths(run, repo, x.get("number"))) for x in secrets], diff)
        new.extend(n)
        old.extend(o)
    return {"new": new, "old": old, "diff": diff}


def alert_urls(alerts, repo) -> list:
    """-> the html_url of each alert, in order. REPO is the checkout the alerts were read for; the URLs are absolute."""
    return [a.url for a in alerts]


def blocked_text(alerts, repo) -> str:
    """-> one line per alert for the lead: rule, severity, path:line and url, under a header that names REPO."""
    lines = [f"{repo}: {len(alerts)}{ALERTS_MARK}"]
    for a in alerts:
        loc = f"{a.path}:{a.line}" if a.line else a.path
        lines.append(f"{a.rule} {a.severity} {loc} {a.url}")
    return "\n".join(lines)
