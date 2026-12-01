# Providers practice

How to change which role runs on Mistral Vibe. The mechanics are in [docs/modules/providers.md](../../docs/modules/providers.md).

## Add a role or model to the route table
1. Add the row to the trial first: a row in `docs/trials/mistral-routing.md` with the role, tier, model, reasoning, max-turns, max-price and time-limit. No route without a trial row.
2. Add the matching row to `PROVIDER_ROUTES` in `configuration/literals.py`, with the same values. Add the model's price to `PROVIDER_PRICES` so its cost is counted.
3. Run the provider tests (`test_providers_router.py` checks the table against the trial doc).
4. A new model is enabled only when `PROVIDERS` names its provider. Keep `claude` as the default.

## Retiring model: lifecycle
A model the Mistral lifecycle page dates as retired is dropped by the lifecycle check: `route` sends its roles to the claude row. Do not wait for a manual edit. Add the model to `PROVIDER_RETIRED` only when the page cannot be read and the date is known. The wave start line shows each retirement.

## Roles below the Sonnet gate
A role whose vibe gate pass rate is below the Sonnet gate pass rate stays on claude. Record the pass rate and the reason in the trial report (`docs/trials/mistral-trial.md`), and leave its route row out of `PROVIDER_ROUTES`. Re-add it only after a new trial run beats the Sonnet rate.

## Fallback
A usage limit or a clean vibe failure reruns the role on the `PROVIDER_FALLBACK` provider (claude by default). Do not change the fallback to skip the claude rerun without a trial row that says why.
