"""The line of the system prompt that tells an agent session where the installed files are that its agent file names."""

from .configuration import INSTALLED_NOTE, SYSTEM_FLAG


def with_installed_paths(args: list[str]) -> list[str]:
    """-> ARGS of an agent session with INSTALLED_NOTE in its system prompt, after a system text that is there already: claude takes one such option.
    ARGS without an agent are unchanged."""
    flags_end = args.index("--") if "--" in args else len(args)
    if "--agent" not in args[:flags_end]:
        return list(args)
    if SYSTEM_FLAG not in args[:flags_end]:
        return [args[0], SYSTEM_FLAG, INSTALLED_NOTE, *args[1:]]
    at = args.index(SYSTEM_FLAG) + 1
    return [*args[:at], f"{args[at]}\n\n{INSTALLED_NOTE}", *args[at + 1 :]]
