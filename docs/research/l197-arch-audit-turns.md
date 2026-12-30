# L197: why the first arch audit runs past its turn cap

Question: why does the first arch audit of a stage hit its turn cap and cost the most of all audits?

Result: the session reads and searches one item per message, and it repeats work the driver has already done. The cap is not too low.

## Evidence

- The `audit-arch` rows of the `metrics.jsonl` files under `.work/`, up to 2026-12-27. Small stages end in 5 to 20 turns (0.10 to 0.30 USD). The last three audits of batch `backlog-auto-20261226-020024` took 90, 108 and 113 turns (1.47, 2.03 and 1.92 USD).
- The transcript of one such session (dispatch `a367`): it read every diff slice in its own message, then sent about 50 single greps, one per message. Each message sent the grown context again: 3.6 million cache-read tokens in one session.
- The same session ran `scripts/dev.sh cov`, which this project runs as a final gate.

## Change

`audit_format.RUN_BOUNDARY` tells the sec and arch auditors to read all slice files in one message, to send independent searches together, and to search again only for a finding. `audit_format._coverage_clause` tells them to run no coverage when a project gate measures it. The turn cap stays.

Not proven yet: the effect on turns. Compare the next `audit-arch` rows with the numbers above.
