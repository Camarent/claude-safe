"""Per-project setting defaults (PROJECT_DEFAULTS): gathers the entries that each area module holds for its own settings.

The area dicts are merged here; this module defines no setting of its own. An area dict added after the split is named
`__project_defaults__`: a dunder name is shared wiring, not a configuration name, so the facade does not list it.
The names re-exported below have a direct importer in this package or in tests."""

from .audit import AUDIT_PROJECT_DEFAULTS
from .early_plan import __project_defaults__ as _early_plan
from .entry_flow import __project_defaults__ as _entry_flow
from .gate_runs import GATE_RUNS_PROJECT_DEFAULTS
from .gate_runs import __project_defaults__ as _gate_runs_extra
from .home_guard import HOME_GUARD_PROJECT_DEFAULTS
from .layout import DOCS_LINKS_FALLBACK
from .layout import __project_defaults__ as _layout
from .limits_run import __project_defaults__ as _limits_run
from .planning_affected import __project_defaults__ as _affected
from .planning_wiring import __project_defaults__ as _planning_wiring
from .publish import REGENERATE_KEY
from .publish import __project_defaults__ as _publish
from .tuning import UI_SHOTS_CMD_KEY, UI_SHOTS_DIR_DEFAULT, UI_SHOTS_DIR_KEY, WEB_CHECK_SKIP_KEY
from .tuning import __project_defaults__ as _tuning
from .turn_limits import __project_defaults__ as _turn_limits

__all__ = [
    "DOCS_LINKS_FALLBACK",
    "PROJECT_DEFAULTS",
    "REGENERATE_KEY",
    "UI_SHOTS_CMD_KEY",
    "UI_SHOTS_DIR_DEFAULT",
    "UI_SHOTS_DIR_KEY",
    "WEB_CHECK_SKIP_KEY",
]  # the re-exports: names a module imports from here

PROJECT_DEFAULTS: dict = {
    **AUDIT_PROJECT_DEFAULTS,
    **GATE_RUNS_PROJECT_DEFAULTS,
    **HOME_GUARD_PROJECT_DEFAULTS,
    **_early_plan,
    **_entry_flow,
    **_turn_limits,
    **_gate_runs_extra,
    **_layout,
    **_limits_run,
    **_planning_wiring,
    **_affected,
    **_publish,
    **_tuning,
}
