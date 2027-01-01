"""Whether a headless session can use a browser: through the tools of an MCP server, or a Chrome or Chromium of the host that it drives with ux_shots.js.
The flags it starts with decide about the tools: with STRICT_MCP_FLAG a session has only the servers that an MCP_CONFIG_FLAG names. So the answer needs no
session and no setting."""

import json
import os
import shlex
import shutil
from collections.abc import Callable, Mapping

from .configuration import (
    BROWSER_BINARIES,
    BROWSER_DRIVER,
    BROWSER_MCP_SERVER,
    DEFAULT_FLAGS,
    ENV_CLAUDE_FLAGS,
    MCP_CONFIG_FLAG,
    MCP_TOOL_PREFIX,
    STRICT_MCP_FLAG,
)

Which = Callable[[str], str | None]


def _configs(args: list[str]) -> list[str]:
    """-> the values of every MCP_CONFIG_FLAG in ARGS: the words up to the next option, each a file or a JSON text."""
    found, taking = [], False
    for arg in args:
        flag, sep, value = arg.partition("=")
        if arg.startswith("--"):
            taking = flag == MCP_CONFIG_FLAG
            if taking and sep:
                found.append(value)
        elif taking:
            found.append(arg)
    return found


def _names_browser(config: str) -> bool:
    """True when CONFIG (a file or a JSON text) defines BROWSER_MCP_SERVER. One that cannot be read defines nothing."""
    try:
        if not config.lstrip().startswith("{"):
            with open(config, encoding="utf-8") as fh:
                config = fh.read()
        servers = json.loads(config).get("mcpServers")
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(servers, dict) and BROWSER_MCP_SERVER in servers


def headless_browser(which: Which = shutil.which) -> str:
    """-> the browser of this host that a session can drive with ux_shots.js (BROWSER_BINARIES), "" when there is none or no BROWSER_DRIVER to run the script.
    WHICH finds a program."""
    return next((exe for name in BROWSER_BINARIES if (exe := which(name))), "") if which(BROWSER_DRIVER) else ""


def missing(environ: Mapping[str, str] | None = None, which: Which = shutil.which) -> str:
    """-> the prefix of the browser tools when a headless session has no way to a browser, "" when it has one or may have one. The flags of ENVIRON (default:
    this process) can give it the tools; without STRICT_MCP_FLAG the host's own servers count too. Else a browser of the host (headless_browser) does. The
    web-tester says itself when neither works."""
    args = shlex.split((os.environ if environ is None else environ).get(ENV_CLAUDE_FLAGS, DEFAULT_FLAGS))
    if STRICT_MCP_FLAG not in args or any(_names_browser(c) for c in _configs(args)) or headless_browser(which):
        return ""
    return MCP_TOOL_PREFIX + BROWSER_MCP_SERVER
