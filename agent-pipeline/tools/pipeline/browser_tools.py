"""Whether a headless session has browser tools. The flags it starts with decide that: with STRICT_MCP_FLAG a session has only the servers that an
MCP_CONFIG_FLAG names, so the answer needs no session and no setting."""

import json
import os
import shlex
from collections.abc import Mapping

from .configuration import BROWSER_MCP_SERVER, DEFAULT_FLAGS, ENV_CLAUDE_FLAGS, MCP_CONFIG_FLAG, MCP_TOOL_PREFIX, STRICT_MCP_FLAG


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


def missing(environ: Mapping[str, str] | None = None) -> str:
    """-> the prefix of the browser tools when a headless session started with the flags of ENVIRON (default: this process) has none of them, "" when it
    has them or may have them: without STRICT_MCP_FLAG the host's own servers count too, and the web-tester then says itself when there are none."""
    args = shlex.split((os.environ if environ is None else environ).get(ENV_CLAUDE_FLAGS, DEFAULT_FLAGS))
    if STRICT_MCP_FLAG not in args or any(_names_browser(c) for c in _configs(args)):
        return ""
    return MCP_TOOL_PREFIX + BROWSER_MCP_SERVER
