"""vibe_thinking: the thinking level a vibe run sends. A route names the pipeline's own level (VIBE_THINKING_LEVELS); the model gets one it accepts."""

import sys

from .configuration import VIBE_MODEL_THINKING, VIBE_THINKING_LEVELS


def sent_thinking(model, requested) -> str:
    """-> the thinking level to send to MODEL for the route's REQUESTED level (VIBE_MODEL_THINKING): REQUESTED when the model accepts it or has
    no row, else the nearest accepted level above it, else the nearest below; "" when its row accepts none (send no level)."""
    accepted = dict(VIBE_MODEL_THINKING).get(model)
    if accepted is None or requested in accepted:
        return requested
    at = VIBE_THINKING_LEVELS.index(requested)
    nearest = (*VIBE_THINKING_LEVELS[at + 1 :], *reversed(VIBE_THINKING_LEVELS[:at]))
    return next((level for level in nearest if level in accepted), "")


def tell(route) -> None:
    """Print the session log line of ROUTE: the requested and the sent thinking level."""
    level = sent_thinking(route["model"], route["reasoning"]) or "none"
    print(f"wave: vibe session on {route['model']}: thinking requested {route['reasoning']}, sent {level}", file=sys.stderr, flush=True)
