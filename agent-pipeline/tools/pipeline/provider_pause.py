"""provider_pause: a provider whose usage is used up is skipped until it resets, so no session is lost on it in between.

The state is PROVIDER_PAUSE_FILE in the work folder of the feature, {provider: when it ends, epoch seconds}: a restarted driver reads it again. Delete the
file to try the provider at once. A session outside of a work folder has no state."""

import json
import os
import re
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .agent_sandbox import report_files, work_top
from .configuration import ENV_PLAN_FOLDER, ENV_SCRATCH_DIR, PROVIDER_PAUSE_FILE, PROVIDER_PAUSE_S
from .util import write_text

MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
ISO_RE = re.compile(r"\b\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)?)?")
MONTH = "|".join(f"{m[:3]}(?:{m[3:]})?" for m in MONTHS)
DAY = "|".join(f"{d[:3]}(?:{d[3:]})?" for d in DAYS)
IN_RE = re.compile(r"\bin\s+(?:(?P<d>\d+)\s*d(?:ays?)?\b)?,?\s*(?:(?P<h>\d+)\s*h(?:ours?|rs?)?\b)?,?\s*(?:(?P<m>\d+)\s*m(?:in(?:ute)?s?)?\b)?", re.I)
DATE_RE = re.compile(rf"\b(?:(?P<before>\d{{1,2}})\s+)?(?P<mon>{MONTH})\b(?:\s+(?P<after>\d{{1,2}})\b(?!:))?(?:,?\s+(?P<year>\d{{4}})\b)?", re.I)
DAY_RE = re.compile(rf"\b(?P<day>{DAY})\b", re.I)
CLOCK_RE = re.compile(r"\b(?P<h>\d{1,2}):(?P<m>\d\d)\b")
LOCK = threading.Lock()  # the sessions of a driver run in threads of one process


def _date(tail, now) -> datetime | None:
    """-> the day TAIL names after NOW, at midnight; None when it names none."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if (m := DATE_RE.search(tail)) and (m["before"] or m["after"]):
        month = next(i for i, name in enumerate(MONTHS, 1) if name.startswith(m["mon"][:3].lower()))
        found = midnight.replace(year=int(m["year"] or now.year), month=month, day=int(m["before"] or m["after"]))
        return found.replace(year=found.year + 1) if not m["year"] and found < midnight else found
    if m := DAY_RE.search(tail):
        day = next(i for i, name in enumerate(DAYS) if name.startswith(m["day"][:3].lower()))
        return midnight + timedelta(days=(day - now.weekday()) % 7)
    return None


def _day_and_clock(tail, now) -> datetime:
    """-> the day and the hour TAIL names, each optional; NOW when it names neither."""
    day, clock = _date(tail, now), CLOCK_RE.search(tail)
    if not clock:
        return day or now
    found = (day or now).replace(hour=int(clock["h"]), minute=int(clock["m"]), second=0, microsecond=0)
    return found if day or found > now else found + timedelta(days=1)


def reset_at(text, now) -> float | None:
    """-> when the usage resets by the words after `reset` in TEXT (UTC where they name no zone), None when they name no time after NOW."""
    word = re.search(r"\breset", text, re.IGNORECASE)
    if not word:
        return None
    tail, base = text[word.start() :], datetime.fromtimestamp(now, UTC)
    try:
        if m := ISO_RE.search(tail):
            found = datetime.fromisoformat(m[0])
            found = found if found.tzinfo else found.replace(tzinfo=UTC)
        elif (m := IN_RE.search(tail)) and any(m.groups()):
            found = base + timedelta(days=int(m["d"] or 0), hours=int(m["h"] or 0), minutes=int(m["m"] or 0))
        else:
            found = _day_and_clock(tail, base)
    except (ValueError, OverflowError):  # no such day or hour
        return None
    return found.timestamp() if found > base else None


def _tell(line) -> None:
    print(f"wave: {line}", file=sys.stderr, flush=True)


@dataclass(frozen=True, slots=True)
class Pause:
    """The skip state of one session: the file PATH ("" for none) and the clock NOW (epoch seconds)."""

    path: str
    now: Callable[[], float]

    def _read(self) -> dict[str, float]:
        try:
            with open(self.path, encoding="utf-8") as f:
                found = json.load(f)
        except (OSError, ValueError):
            return {}
        return {k: float(v) for k, v in found.items() if isinstance(v, (int, float))} if isinstance(found, dict) else {}

    def active(self, provider) -> bool:
        """Whether PROVIDER is to be skipped now. The first call after the end takes the entry away and says so."""
        if not self.path:
            return False
        with LOCK:
            state = self._read()
            if provider not in state:
                return False
            if self.now() < state[provider]:
                return True
            del state[provider]
            write_text(self.path, json.dumps(state) + "\n")
        _tell(f"{provider} is tried again: the wait for its usage limit is over")
        return False

    def start(self, provider, error) -> None:
        """Skip PROVIDER from now on, after a session ended with the usage limit ERROR: until the reset it names, else for PROVIDER_PAUSE_S."""
        if not self.path:
            return
        now = self.now()
        with LOCK:
            state = self._read()
            known = state.get(provider, 0.0) > now  # a session that ran beside this one met the limit too
            until = max(reset_at(error, now) or now + PROVIDER_PAUSE_S, state.get(provider, 0.0))
            write_text(self.path, json.dumps({**state, provider: until}) + "\n")
        if not known:
            at = time.strftime("%Y-%m-%d %H:%M", time.localtime(until))
            _tell(f"{provider} is at its usage limit: its sessions run on claude until {at} (delete {self.path} to try it sooner)")


def pause_of(env: Mapping[str, str], now) -> Pause:
    """-> the skip state of the session with the environment ENV: in the work folder of its scratch dir, its plan or its report."""
    named = (env.get(ENV_SCRATCH_DIR, ""), env.get(ENV_PLAN_FOLDER, ""), *map(os.path.dirname, report_files(env)))
    top = next(filter(None, map(work_top, named)), "")
    return Pause(os.path.join(top, PROVIDER_PAUSE_FILE) if top else "", now)
