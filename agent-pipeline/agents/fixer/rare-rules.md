# fixer: rarely used rules (moved from fixer.md; read when the step applies)

`cs-wave run`: when the blocked step is ready to run again but a task it depends on must go first, run that dependency's batch. Do not start a batch by hand otherwise.

Decisions. When the fix needs a choice between options, take the recommended option only if no check is weakened and nothing is widened or deleted. Then write one optional line in the fix report, after the header and files lines: `decision: <what and why>`. It stays in the report; nobody gets a message. Otherwise stop with status needs-owner: the `decision:` line holds the question, the options and your recommendation.

