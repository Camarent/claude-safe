"""pr-ready alerts of a PR, split into new (the PR adds them) and old (the base has them too). Code scanning is compared with the base branch by (rule, path, message); Dependabot and secret-scanning are repo-level with no per-branch view, so they count as new when their file (manifest path, secret location) is in the PR diff. The alerts API is read through `gh api`; the status codes in ALERTS_OFF_STATUS mean the API is off for the repo and are skipped, any other failure blocks."""

import re
from dataclasses import dataclass

from . import pr_base
from .configuration.pr_gates import ALERTS_OFF_STATUS, ALERTS_PER_PAGE, REVIEW_BOT_LOGIN, REVIEW_BOT_SUFFIX, REVIEW_THREADS_QUERY


class FindingsReadError(pr_base.Blocked):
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


def _review_key(a: Alert):
    """Identity of a review comment across rounds: unlike _code_key, the line is kept, so the same text on another line is a new finding."""
    return (a.rule, a.path, str(a.line), a.message)


def _review_alert(x) -> Alert:
    """-> the Alert of one PR review comment of the code-scanning bot: its body is the finding text, its file and line the location."""
    return Alert(
        kind="review-comment",
        number=x.get("id"),
        rule="",
        severity="",
        path=x.get("path") or "",
        line=x.get("line"),
        message=x.get("body") or "",
        help="",
        url=x.get("html_url") or "",
    )


def _is_review_bot(login) -> bool:
    """-> True when LOGIN is the code-scanning bot, with or without the GitHub App suffix the REST API may add."""
    return isinstance(login, str) and login.removesuffix(REVIEW_BOT_SUFFIX) == REVIEW_BOT_LOGIN


def _bot_resolved_ids(run, repo, pr_number, say) -> set:
    """-> the first-comment ids of the review threads of PR_NUMBER that the code-scanning bot itself resolved (it closed the finding); a thread another user resolved is not in the set. Empty when the threads cannot be read (one line said), so every comment still counts."""
    fields = ["-F", "owner={owner}", "-F", "name={repo}", "-F", f"number={pr_number}", "-F", f"per_page={ALERTS_PER_PAGE}"]
    r = run(["gh", "api", "graphql", "--paginate", *fields, "-f", f"query={REVIEW_THREADS_QUERY}"], repo)
    try:
        if r.returncode:
            raise ValueError((r.stderr or r.stdout or "").strip())
        out = set()
        for page in pr_base.json_pages(r.stdout, lambda: ValueError("no JSON")):
            for thread in page["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"]:
                if thread["isResolved"] and _is_review_bot((thread["resolvedBy"] or {}).get("login")):
                    out.add(thread["comments"]["nodes"][0]["databaseId"])
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as err:
        say(f"review threads not read, every review comment counts: {err}")
        return set()
    return out


def _review_comments(run, repo, pr_number, seen, listed, say) -> list[Alert]:
    """-> the review-comment alerts of the code-scanning bot on PR_NUMBER, one per finding: comments of other users are ignored, outdated comments (no line: the code changed since) are ignored, comments of a thread the bot resolved are ignored, a finding whose key is in SEEN (reported in an earlier round) or already listed is not reported again; LISTED are the code-scanning alerts already new, a comment with their path and message is the same finding and is left out."""
    comments = _read(run, repo, f"repos/{{owner}}/{{repo}}/pulls/{pr_number}/comments?per_page={ALERTS_PER_PAGE}", "review-comments", say)
    out: list[Alert] = []
    keys = set(seen)
    scanned = {(a.path, a.message) for a in listed}
    current = [x for x in comments or [] if _is_review_bot((x.get("user") or {}).get("login")) and x.get("line") is not None]
    resolved = _bot_resolved_ids(run, repo, pr_number, say) if current else set()
    for x in current:
        if x.get("id") in resolved:  # dropped before the de-duplication: a closed comment never hides an open one with the same key
            continue
        a = _review_alert(x)
        if _review_key(a) in keys or (a.path, a.message) in scanned:
            continue
        keys.add(_review_key(a))
        out.append(a)
    return out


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
        r = pr_base._git(repo, "diff", "--name-only", "-z", f"{base_ref}...{head}")
    except (pr_base.Blocked, OSError):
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
    except (pr_base.Blocked, FindingsReadError):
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


def pr_alerts(repo, pr_number, base_ref, head, run=pr_base._run, say=print, seen=()) -> dict:
    """-> {new: [Alert], old: [Alert], diff: set | None} of the alerts of PR_NUMBER whose branch is HEAD. Dependabot and secret alerts are new when their file is in the PR diff; DIFF is the paths of that diff (None when git cannot tell), one `git diff` per call. The code-scanning bot's review comments on the PR are new; those whose key is in SEEN (reported in an earlier round) are left out. Raises FindingsReadError when a read fails."""
    new, old = [], []
    code = _code_scanning(run, repo, pr_number, base_ref, say)
    if code is not None:
        new.extend(code[0])
        old.extend(code[1])
    new.extend(_review_comments(run, repo, pr_number, seen, code[0] if code is not None else [], say))
    diff = _pr_diff(repo, base_ref, head)
    dependabot = _read(run, repo, "repos/{owner}/{repo}/dependabot/alerts?state=open", "dependabot", say)
    if dependabot is not None:
        n, o = _time_split([(a, [a.path]) for a in (_dependabot_alert(x) for x in dependabot)], diff)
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
    lines = [f"{repo}: {len(alerts)} alert(s)"]
    for a in alerts:
        loc = f"{a.path}:{a.line}" if a.line else a.path
        lines.append(f"{a.rule} {a.severity} {loc} {a.url}")
    return "\n".join(lines)
