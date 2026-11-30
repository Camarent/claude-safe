# Mistral research: trial facts (report a24)

Source of all measured facts: owner session 2026-11-30, recorded in `.work/mistral-provider/request.md:13-26`. I had no web access and did not re-check any of them. Items below marked unverifiable have no source in the tree.

## Batch endpoint and prices
Unverifiable for batch. Token prices are measured from docs.mistral.ai/inference/pricing (`request.md:23`). Batch prices were not extracted; `request.md:23` says "re-check".
Measured token prices, USD per 1M tokens (input / cached / output): Large 4 0.70 / 0.07 / 2.10; Small 4 0.15 / - / 0.60; GLM 5.3 1.40 / 0.14 / 4.40; GLM 5.3 Flash 0.15 / 0.03 / 0.50; DeepSeek V4.1 Flash 0.30 / 0.007 / 1.20. OCR 4.1 is $4 per 1,000 pages. Regional inference adds 10%.

## Monthly quota
Unverifiable. A monthly quota exists and resets on the 1st (`request.md:22`). It is not in response headers; the owner reads it in the console. No amount is recorded.

## process_start hook
Measured. Project `.vibe/hooks.toml` `pre_tool` hooks receive `hook_event_name` and `tool_name`; background commands use `process_start` (`request.md:20`). Blocking works: stdout `{"decision": "deny", "reason": "..."}` with exit 0 (`request.md:20`).

## Shell-redirect refusal
Measured, one run only. Vibe's bash approval layer refused `echo ok > a.txt && ...` (`request.md:20`). Confinement with `outside_workdir = "deny"` also refused outside reads and writes (`request.md:18`). The sample is one run, so this is not a rule for all cases.

## 429 and network drop
Unverifiable. No 429 or network-drop behavior is recorded in the tree. Only one-token response headers were read (`request.md:22`).

## Deprecation per candidate model
Source: docs.mistral.ai/getting-started/models, as recorded in `request.md:24`. No retirement is announced for any candidate. Candidate list: Large 4, Small 4, GLM 5.3, GLM 5.3 Flash, DeepSeek V4.1 Flash 1017, OCR 4.1. Retirement date: none for each. Retirements in the recorded lifecycle note (`request.md:24`) are GLM 5.2 (already retired), Medium 3.5 and Large 3 (retire 2027-04-30). None of these is a candidate.
Retiring candidates DROPPED: none. No candidate model is dropped.

## Other tree facts used by later tasks
- Account limits: `mistral-large-4-0` and `zai-glm-5-3` 1,000,000 tokens/min and 2,000 requests/min; `deepseek-v4-1-flash-1017` 10,000,000 tokens/min and 1,333 requests/min (`request.md:22`).
- Invocation: `vibe -p ... --output json --output-dir D`; `D/export.json` holds usage and `cost_usd` (0.0 for these models) (`request.md:15`).

Tests: not run (no edit, read-only task). The required `retire` string appears in this body.
