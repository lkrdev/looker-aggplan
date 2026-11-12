---
name: looker-aggregate-awareness
description: >-
  Profiles query history for one Looker explore and recommends aggregate awareness
  tables (name, dimensions, measures, filters) using the `aggplan` CLI, which calls
  Looker only through `looker-cli`. Use when the user asks to speed up an explore,
  find aggregate table / aggregate awareness candidates, profile explore query
  activity, or produce an agg table handoff for a LookML developer. Don't use for
  writing the LookML itself, PDT tuning unrelated to aggregate tables, or general
  Looker API tasks.
---

# Looker aggregate awareness planner (`aggplan`)

`aggplan` reads System Activity history for **one explore** plus that explore's
`lookml_model_explore` metadata. It outputs aggregate table **specs** in
`agg_plan.json`, `agg_plan.md` and `agg_plan.csv`. It never writes LookML. All
Looker calls go through `looker-cli`. Never call the Looker API another way.

## Golden path

Run each step. Always pass `--json` and parse stdout. Progress logs go to stderr.

1. **Check the environment**
   ```bash
   aggplan doctor --profile <profile> [--port 443] -m <model> -e <explore> --json
   ```
   - If `aggplan` is missing, install it with
     `uv tool install <path-to-looker-aggplan>`.
   - If `looker-cli` has no profile, ask the user to run
     `looker-cli profile add <name> --host <host> --client-id ... --client-secret ...`.
     Never ask for secrets in chat, and never echo or store them.
   - If the call times out on the default port 19999, retry with `--port 443`
     (Looker on Google Cloud core).
   - For permission failures, see [troubleshooting](references/troubleshooting.md).
2. **Confirm scope with the user:** the model and explore, the window (default
   90 days), and the profile. If they don't know the explore names, run
   `looker-cli --profile P model ls` and
   `looker-cli --profile P api lookmlmodel lookml_model <model>`.
3. **Run the pipeline**
   ```bash
   aggplan run --profile <p> [--port 443] -m <model> -e <explore> [--days 90] --json
   ```
   - History and metadata are cached in `./aggplan_out/<model>__<explore>/`.
     Pass `--refresh` to fetch them again.
   - Exit code 5 means no eligible shapes. Suggest lowering `min_runs_any` (small
     or demo instances) or widening `--days`. Show the `excluded` reasons from
     `agg_plan.json` if one exists.
4. **Summarize for the user** from the JSON:
   - coverage: `summary.covered_db_runtime_pct` and `covered_db_runs_pct`
   - the table list: name, type, marginal runs and runtime
   - `approx_opportunities` and the top `uncovered_top_shapes`, each with its reason

   Explain the wide vs. scoped distinction in one sentence each (see
   [rules](references/aggregate-awareness-rules.md)).
5. **Iterate.** Offer threshold changes and re-run only propose and report. This
   is fast and runs no Looker calls:
   ```bash
   aggplan propose -m M -e E --max-tables 6 --min-runs-scoped 20 --json && aggplan report -m M -e E --json
   ```
6. **Optionally size the tables.** First ask: "This runs COUNT(*) queries on your
   warehouse through SQL Runner. OK?" Only after the user says yes:
   ```bash
   aggplan estimate --profile <p> -m M -e E --yes --json
   ```
   `aggplan enrich --probe-cardinality` (also runs warehouse queries) feeds
   per-dimension cardinalities into wide-table packing. It needs the same consent.
7. **Hand off.** Point the user to `agg_plan.md` (for the developer),
   `agg_plan.json` (machine-readable) and `agg_plan.csv` (tickets and sheets).

## Guardrails

- Use only `looker-cli` (directly or through `aggplan`) for Looker access.
- Never print or log client secrets or tokens.
- Never run `estimate` or `--probe-cardinality` without explicit consent.
- Don't invent field names. Every field in the plan comes from the explore metadata.
- Without `aggplan`, use the manual flow in the
  [looker-cli cookbook](references/looker-cli-cookbook.md), then
  `aggplan run --history-file ... --explore-file ...`.

## References

- [looker-cli cookbook](references/looker-cli-cookbook.md): the exact commands for each stage.
- [Aggregate awareness rules](references/aggregate-awareness-rules.md): why a shape is wide, scoped or excluded.
- [Output schema](references/output-schema.md): the `agg_plan.json` fields, and how a spec maps to `aggregate_table`.
- [Troubleshooting](references/troubleshooting.md): permissions, timeouts, large instances.
