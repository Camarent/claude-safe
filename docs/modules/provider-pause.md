---
paths: [agent-pipeline/tools/pipeline/provider_pause.py]
summary: what happens when the usage of the second provider is used up: a failure kind of its own, a skip until the reset, and the wait when claude is at its limit too
---
# provider-pause

## Purpose
A plan that is used up fails every session until it resets. One session finds out; the next ones go to claude at once. The routing itself is in [providers.md](providers.md).

## Public surface
- The failure: an error of Vibe that matches `VIBE_USAGE_LIMIT_RE` (HTTP 402, a used-up allowance, budget, quota or credit, a spending limit, a missing plan) is a clean failure of the kind `usage_limit`. It is not tried again on Vibe and reruns on claude. HTTP 429 without such words stays a rate limit with retries; HTTP 403 is a refused credential.
- The skip ([provider_pause.py](../../agent-pipeline/tools/pipeline/provider_pause.py)): until the reset the error names, else for `PROVIDER_PAUSE_S` (60 minutes). Its state is `.work/<stage>/provider-limit.json`, so a restarted driver keeps it. One line on stderr says when it starts and one when it ends. Delete the file to try the provider sooner.
- The metrics line of a skipped session has `provider_skipped`; `cs-numbers` counts them under "Skipped at a usage limit".

## Invariants and gotchas
- Both providers at their limit: the session waits for the reset of claude. The skipped provider is not asked again, so the two never pass a session back and forth.
- A reset time without a zone is read as UTC, the zone Vibe prints. A date or an hour that does not exist, or one that is over, counts as no time.
- A session outside a work folder has no state: each one finds the limit itself.

## Depends on / used by
- Depends on: `work_top` (agent_sandbox.py), the constants of `configuration/provider_literals.py`.
- Used by: `session` (routed_session.py).
