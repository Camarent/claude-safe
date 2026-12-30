"""The optional ports of fixer_hook.supervise: a stop check and the blocked-message sender.
The defaults do nothing; the composition root builds the real ports."""

from collections.abc import Callable
from typing import NamedTuple


def no_notify() -> None:
    """The harmless notify port: sends nothing. The real port is built at the composition root."""


class SuperviseHooks(NamedTuple):
    """The optional ports of supervise: stopped() is True once the user asked a stop. notify() is called once at each final block:
    the restart limit, no open ask, no runnable ask, or a fixer run that ends needs-lead, needs-owner or failed; it sends the blocked message."""

    stopped: Callable[[], bool] = lambda: False
    notify: Callable[[], None] = no_notify


NO_HOOKS = SuperviseHooks()  # the default ports: nothing stopped, nothing sent
