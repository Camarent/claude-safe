"""Project settings that are gone. A pipeline.json that still sets one loads: project() leaves the key out and says what happens now."""

_EXAMINER_NOW = "one examiner per entry always runs in the last phase"
_CARD_NOW = "no probe runs and no entry card is written; the briefs carry the text of the entry"
_SESSION_NOW = "each dev run starts its own session"
REMOVED_SETTINGS = {  # setting -> what happens now
    "entry_briefs": "the briefs always carry the backlog entry of the task",
    "entry_examiner": _EXAMINER_NOW,
    "entry_pairs_examiner": f"{_EXAMINER_NOW}, none for the pairs of entries",
    "entry_probe": _CARD_NOW,
    "probe_model": _CARD_NOW,
    "probe_max_turns": _CARD_NOW,
    "entry_session": _SESSION_NOW,
    "entry_session_max_context": _SESSION_NOW,
    "examiner_unchecked_blocks": "a scenario an examiner could not run is shown and the feature goes on",
    "examiner_unexamined_stays": "an entry of which an examiner could run nothing always stays in the backlog, blocked",
    "fix_class_check": "fix tasks need no fault class header, and no script checks for one",
    "off_entry_security_blocks": "a critical or high security finding outside the entries always asks for a fix",
    "request_entries": "cs-plan run always writes the entries file of a feature that has none",
}
