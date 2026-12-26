"""Apply the per-PC settings overlay: append its autoMode.allow entries that a settings file lacks.

The overlay is untracked (per PC, under ~/.config/claude-safe) and holds only what this PC adds. Missing overlay: nothing
changes. Broken JSON or a wrong shape: exit 2, the file named on stderr, nothing written.
  python3 -I local_settings.py --overlay OVERLAY --settings SETTINGS
"""

import argparse
import json
import sys
from pathlib import Path

AUTO_MODE_KEY = "autoMode"
ALLOW_KEY = "allow"
EXIT_BROKEN = 2


def read_json_object(path: Path) -> dict:
    """The JSON object in `path`; ValueError names the file when it is not valid JSON or not an object."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as err:
        raise ValueError(f"{path}: not valid JSON ({err.msg} at line {err.lineno}); nothing written, fix the file and rerun") from err
    if not isinstance(data, dict):
        raise ValueError(f"{path}: top level must be a JSON object; nothing written, fix the file and rerun")
    return data


def allow_entries(data: dict, path: Path) -> list:
    """The autoMode.allow list of `data` (empty when absent); ValueError names `path` when the shape is wrong."""
    auto = data.get(AUTO_MODE_KEY, {})
    if not isinstance(auto, dict):
        raise ValueError(f"{path}: {AUTO_MODE_KEY} must be a JSON object; nothing written, fix the file and rerun")
    allow = auto.get(ALLOW_KEY, [])
    if not isinstance(allow, list):
        raise ValueError(f"{path}: {AUTO_MODE_KEY}.{ALLOW_KEY} must be a JSON list; nothing written, fix the file and rerun")
    return allow


def with_overlay_entries(settings: dict, overlay_allow: list, path: Path) -> dict | None:
    """`settings` with the overlay entries it lacks appended to autoMode.allow; None when nothing is missing."""
    allow = allow_entries(settings, path)
    merged = list(allow)
    for entry in overlay_allow:
        if entry not in merged:
            merged.append(entry)
    if merged == allow:
        return None
    auto = settings.get(AUTO_MODE_KEY, {})
    return {**settings, AUTO_MODE_KEY: {**auto, ALLOW_KEY: merged}}


def apply_overlay(overlay: Path, settings: Path) -> bool:
    """Write the overlay entries into `settings`; True when the file changed. Missing overlay: no change."""
    if not overlay.is_file():
        return False
    overlay_allow = allow_entries(read_json_object(overlay), overlay)
    current = read_json_object(settings)
    merged = with_overlay_entries(current, overlay_allow, settings)
    if merged is None:
        return False
    settings.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Append the per-PC overlay's autoMode.allow entries to a settings file.")
    parser.add_argument("--overlay", required=True, type=Path, help="the overlay JSON; a missing file changes nothing")
    parser.add_argument("--settings", required=True, type=Path, help="the settings.json to merge into")
    args = parser.parse_args(argv)
    try:
        apply_overlay(args.overlay, args.settings)
    except (OSError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        return EXIT_BROKEN
    return 0


if __name__ == "__main__":
    sys.exit(main())
