# fixer: rarely used rules (moved from fixer.md; read when the step applies)

backlog.md line rule: only for a problem still open: `fix_report.py backlog --cause C --sentence S --done D --report R --status T`; T = report status, D = one checkable sentence of open work. The tool answers `added`, `solved` (status `fixed`) or `repeat` (an open or blocked entry has this cause and sentence). One entry per cause and sentence.

`cs-wave run`: when the blocked step is ready to run again but a task it depends on must go first, run the batch named in the brief. Do not start a batch by hand otherwise.

Decisions. When the fix needs a choice between options, take the recommended option only if no check is weakened and nothing is widened or deleted. Then write one optional line in the fix report, after the header and files lines: `decision: <what and why>`. It stays in the report; nobody gets a message. Otherwise stop with status needs-owner: the `decision:` line holds the question, the options and your recommendation.

Red merge, late and partial asks (`merge-wN-late<k>`, `merge-wN-p<k>`): close them like `merge-wN`, with `--close-wave <N>`; only a DONE report of this fixer run counts.
