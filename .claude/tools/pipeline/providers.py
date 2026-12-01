"""Provider router: the provider and model a role runs on, read from the provider settings of configuration.literals.

route() returns the PROVIDER_ROUTES row for a role and tier. It returns the claude row instead when no row matches, when the row's
provider is not enabled in PROVIDERS, or when the row's model is retired on or before the given day. A setting that names a provider
the code does not know raises ProviderConfigError: a config error, never a silent run on claude."""

import datetime
import re

from .configuration.literals import CLAUDE_PROVIDER, KNOWN_PROVIDERS, tool_setting
from .configuration.verdicts import ARCHITECT, DEV, DOCS_WRITER, FINAL_DOCS, FIX_PLAN, MODEL_SONNET, PLAN_REVIEWER

ROUTE_FIELDS = ("role", "tier", "provider", "model", "reasoning", "max_turns", "max_price", "time_limit")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
MODEL_ID_RE = re.compile(r"(?<![\w-])mistral-[a-z0-9][\w.-]*[a-z0-9](?![\w-])")
TAG_RE = re.compile(r"<[^>]+>")
ROW_SPLIT_RE = re.compile(r"</tr>|\n")
ROW_MAX_CHARS = 400  # a lifecycle row is short: a longer chunk is page markup, not a table row, and holds no model date

# model -> retirement date read from the lifecycle page by the last refresh_lifecycle; _retired reads it beside PROVIDER_RETIRED
_page_retired: dict[str, datetime.date] = {}


class ProviderConfigError(ValueError):
    """A provider setting names a provider that is not in KNOWN_PROVIDERS."""


def claude_row(role, tier):
    """-> the route row of a role that runs on the claude provider: no model, no limits."""
    return dict(zip(ROUTE_FIELDS, (role, tier, CLAUDE_PROVIDER, "", "", None, None, None), strict=True))


def _config():
    """-> (routes, fallback, enabled) as the settings hold them; ProviderConfigError when a route, fallback or enabled name is unknown."""
    routes = tool_setting("PROVIDER_ROUTES")
    fallback = tool_setting("PROVIDER_FALLBACK")
    enabled = tool_setting("PROVIDERS")
    names = [row[2] for row in routes] + [name for pair in fallback for name in pair] + list(enabled)
    for name in names:
        if name not in KNOWN_PROVIDERS:
            raise ProviderConfigError(f"unknown provider {name!r}: the known providers are {', '.join(KNOWN_PROVIDERS)}")
    return routes, fallback, enabled


def _retired(model, today):
    """-> True when `model` is retired on or before `today` (a datetime.date): by PROVIDER_RETIRED or by the lifecycle page dates."""
    days = [datetime.date.fromisoformat(day) for name, day in tool_setting("PROVIDER_RETIRED") if name == model]
    if model in _page_retired:
        days.append(_page_retired[model])
    return any(day <= today for day in days)


def _roles_by_model():
    """-> {model: [role, ...]} for the PROVIDER_ROUTES rows."""
    roles: dict[str, list[str]] = {}
    for row in tool_setting("PROVIDER_ROUTES"):
        roles.setdefault(row[3], []).append(row[0])
    return roles


def _default_fetch(url):
    """-> the text of `url`: the one network call of this module, made only when no fetch is injected. Only https is read;
    any other scheme raises ValueError, which _page_dates turns into an unreachable page."""
    import urllib.parse
    import urllib.request

    if urllib.parse.urlsplit(url).scheme != "https":
        raise ValueError(f"lifecycle page must be an https url: {url!r}")
    with urllib.request.urlopen(url) as page:  # noqa: S310  # the scheme is checked above: https only  # nosec B310 - the scheme is checked above: https only
        return page.read().decode("utf-8")


def _row_date(line):
    """-> the first valid YYYY-MM-DD date in `line` as a datetime.date, else None."""
    for found in DATE_RE.findall(line):
        try:
            return datetime.date.fromisoformat(found)
        except ValueError:
            continue
    return None


def _page_dates(fetch, url):
    """-> {model: date} for each route or price model that a short row (table row or line, tags stripped) of the lifecycle page holds with a date; None when the page
    cannot be read or holds no date. Never raises: a fetch error is an unreachable page."""
    try:
        text = (fetch or _default_fetch)(url)
    except Exception:  # noqa: BLE001  # KEEP: fail soft on any fetch error: the page is unreachable
        return None
    models = set(_roles_by_model()) | {row[0] for row in tool_setting("PROVIDER_PRICES")}
    dates = {}
    for chunk in ROW_SPLIT_RE.split(text):
        line = " ".join(TAG_RE.sub(" ", chunk).split())
        day = _row_date(line) if len(line) <= ROW_MAX_CHARS else None
        if day is None:
            continue
        owner = MODEL_ID_RE.search(line)  # the row belongs to its first model id: a later one is only named (a replacement)
        if owner and owner.group() in models and owner.group() not in dates:
            dates[owner.group()] = day
    return dates or None


def lifecycle_report(fetch, today):
    """-> [(model, date ISO, routed)] for each route or price model the lifecycle page dates; routed is True for a route model
    not yet retired on `today`. Empty when the page cannot be read or holds no date."""
    dates = _page_dates(fetch, tool_setting("PROVIDER_LIFECYCLE_URL")) or {}
    roles = _roles_by_model()
    return [(model, day.isoformat(), model in roles and day > today) for model, day in sorted(dates.items())]


def refresh_lifecycle(fetch, today):
    """-> report lines. Merges the lifecycle page dates into the table route() reads; a page that cannot be read or has no
    date clears them, so the static PROVIDER_RETIRED table holds, and the line says the page is unreachable. Never raises."""
    url = tool_setting("PROVIDER_LIFECYCLE_URL")
    dates = _page_dates(fetch, url)
    _page_retired.clear()
    if not dates:
        return [f"lifecycle page unreachable or without dates ({url}): static PROVIDER_RETIRED kept"]
    _page_retired.update(dates)
    roles = _roles_by_model()
    return [
        f"{model} retired {day.isoformat()}: roles {', '.join(roles[model])} fall back to {CLAUDE_PROVIDER}"
        for model, day in sorted(dates.items())
        if model in roles and _retired(model, today)
    ]


def route(role, tier, today):
    """-> the route row (a dict keyed by ROUTE_FIELDS) that role at tier runs on, on the day `today`; the claude row when none applies."""
    routes, _, enabled = _config()
    for row in routes:
        if row[0] == role and row[1] == tier:
            if row[2] in enabled and not _retired(row[3], today):
                return dict(zip(ROUTE_FIELDS, row, strict=True))
            break
    return claude_row(role, tier)


def route_of(d):
    """-> (role, tier) the session of dispatch d runs under. A Haiku dev is tier 1, which has no route row, so it stays on claude;
    a Sonnet dev (an E1 step) is tier 2, the dev route row that takes over. Docs, plan review and fix-plan architect steps have
    no tier. (None, None) for every other dispatch: reviewers, auditors and the other architects keep the claude path."""
    agent = d["agent"]
    if agent == DEV:
        return DEV, (2 if d.get("model") == MODEL_SONNET else 1)
    if agent == DOCS_WRITER:
        return FINAL_DOCS, None
    if agent == PLAN_REVIEWER:
        return PLAN_REVIEWER, None
    if agent == ARCHITECT and str(d.get("id", "")).startswith(FIX_PLAN):
        return FIX_PLAN, None
    return None, None


def wave_start_line(today):
    """-> the one lifecycle line printed at wave start: the retirement lines of the lifecycle page (refresh_lifecycle), joined; "" when
    the page gives no date or only claude is enabled (then nothing is read)."""
    if all(name == CLAUDE_PROVIDER for name in tool_setting("PROVIDERS")):
        return ""
    lines = refresh_lifecycle(_default_fetch, today)
    return "; ".join(lines) if _page_retired else ""


def fallback_provider(provider):
    """-> the provider to rerun on when `provider` hits a usage limit or fails cleanly: the second name of its PROVIDER_FALLBACK row, else the claude provider."""
    _, fallback, _ = _config()
    for src, dst in fallback:
        if src == provider:
            return dst
    return CLAUDE_PROVIDER


def fallback_route(role, tier, provider, today):
    """-> the route row that ROLE at TIER reruns on when a session on PROVIDER hits a usage limit: the row of the fallback provider
    (fallback_provider) when that provider is enabled, not the claude provider, and has a row for the role at the tier; else None."""
    if role is None:
        return None
    routes, _, enabled = _config()
    target = fallback_provider(provider)
    if target == CLAUDE_PROVIDER or target not in enabled:
        return None
    for row in routes:
        if row[0] == role and row[1] == tier and row[2] == target and not _retired(row[3], today):
            return dict(zip(ROUTE_FIELDS, row, strict=True))
    return None
