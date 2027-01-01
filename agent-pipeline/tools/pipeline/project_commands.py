"""The brief text that tells a session how to run the project's code, in any language: the commands of the project's own configuration, the place to find the
others, and the rule for a throwaway check. It names no language, build tool or layout."""

from .configuration import QRUN_WRAPPER
from .configuration.planning_affected import AFFECTED_TEST_CMD_KEY
from .configuration.project import all_gates_of, driver_gates_on
from .util import strip_qrun_prefix

FILES_FORM = "`{files}` stands for the test files"


def configured_commands(cfg) -> list[str]:
    """-> the build, check and test commands of the project configuration CFG as `name: cmd`, each command once, in the order a session needs them."""
    gates = [(g["name"], g["cmd"]) for g in all_gates_of(cfg)]
    value = cfg.get(AFFECTED_TEST_CMD_KEY)
    tests = [(f"tests of named files ({p})", cmd) for p, cmd in value.items()] if isinstance(value, dict) else [("tests of named files", value)]
    named = [*tests, *gates]
    first: dict[str, str] = {}
    for name, cmd in named:
        if cmd:
            first.setdefault(cmd, name)
    return [f"{name}: `{cmd}`" for cmd, name in first.items()]


def check_commands(cfg) -> list[str]:
    """-> the commands of the project's checks (task, merge and final), without the qrun wrapper, each once."""
    return list(dict.fromkeys(strip_qrun_prefix(g["cmd"].strip()) for g in all_gates_of(cfg)))


def driver_commands(cfg) -> list[str]:
    """-> the check commands that the driver runs, so that a dev never does; [] when the dev runs the checks."""
    return check_commands(cfg) if driver_gates_on(cfg) else []


def commands_clause(cfg, checks: str, scratch: str) -> str:
    """-> the brief text on how to run the project's code; CHECKS is the absolute path of the folder the session may write its
    own checks in, SCRATCH the one of its scratch folder."""
    known = configured_commands(cfg)
    listed = f" Its configuration names these commands ({FILES_FORM}): {'; '.join(known)}." if known else " Its configuration names no command."
    return (
        " How to run the code: use the project's own commands and its own language."
        + listed
        + " Find the others in its files (readme, build and package files, CI, scripts). They show how it builds and runs: narrow each to the one case "
        f"or test file you need. Start each one from the repo folder as `{QRUN_WRAPPER} -- <command>`; a direct call may "
        "be denied. The first line it prints names the log that holds the whole output. For a case no command reaches, write a "
        f"small throwaway check in the project's language in a subfolder of {checks}/, as a project of its own that uses the code of the repo, with its "
        f"build output under {scratch}/, and never a file in the repo folder. When the language lets only code of the same package use what you test, give "
        "that project a name below the repo's own package name and point its dependency at the repo folder, or lay the check over "
        "the repo with an option of the build tool."
    )
