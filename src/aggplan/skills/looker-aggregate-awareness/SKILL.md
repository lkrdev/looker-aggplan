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
   90 days), and the profile. If the user doesn't name an explore, run triage first
   and propose the top candidates (DB runtime, cache-hit %, top dashboards), then use
   the chosen row's `next_command`:
   ```bash
   aggplan triage --profile <p> [--port 443] [-m <model>] [--days 30] --json
   ```
   It runs 3 System Activity queries and no warehouse queries.
3. **Run the pipeline**
   ```bash
   aggplan run --profile <p> [--port 443] -m <model> -e <explore> [--days 90] --json
   ```
   - History and metadata are cached in `./aggplan_out/<model>__<explore>/`.
     Pass `--refresh` to fetch them again. A different `--days` than the cached
     window re-fetches history automatically.
   - Exit code 5 means no eligible shapes. The error JSON lists the top `excluded`
     reasons and `nearest_misses` (each with the `min_runs_any` that would admit it),
     and `agg_plan.md`/`.json` are still written. Show those, then suggest lowering
     `min_runs_any` (small or demo instances) or widening `--days`.
4. **Summarize for the user** from the JSON:
   - coverage: `summary.covered_db_runtime_pct` and `covered_db_runs_pct` (strict,
     the number to quote), plus `optimistic_covered_db_runtime_pct` as the upper bound
   - per table: `timezone` to set, and `match_confidence`; for `needs_dev_check`
     tables give the `confidence_reasons` and say they must be checked in
     Development Mode before counting on them
   - the table list: name, type, marginal runs and runtime, and the dashboards each
     table serves (`serves`; `why` is a ready-made one-sentence summary). If
     `attribution_note` is set, say why dashboards are unknown
   - `approx_opportunities` and the top `uncovered_top_shapes`, each with its reason

   Explain the wide vs. scoped distinction in one sentence each (see
   [rules](references/aggregate-awareness-rules.md)).
5. **Iterate.** Offer threshold changes and re-run only propose (it rewrites the
   `.json`, `.md` and `.csv`). This is fast and runs no Looker calls:
   ```bash
   aggplan propose -m M -e E --max-tables 6 --min-runs-scoped 20 --json
   ```
6. **Optionally size the tables.** These commands run COUNT(*) queries on the user's
   warehouse, so price them first and get explicit consent with the exact cost.
   - **Price first.** `--price-only` generates and dry-run prices the sizing SQL and
     exits without running any sizing query (no `--yes` needed):
     ```bash
     aggplan enrich   --profile <p> -m M -e E --probe-cardinality --price-only --json
     aggplan estimate --profile <p> -m M -e E --price-only --json
     ```
     Read `queries` and `planned_gb` (and `unpriced_queries`). For `estimate`, this is
     the first batch only; its `note` says trim and grow checks may add up to
     `--max-queries` more queries.
   - **If the price is large** (for example hundreds of GB), suggest
     `--sizing-window-days 30` and re-price. On the example explore, the probe dropped
     from 586 GB to 57 GB (about 10×). `estimate` then samples only tables containing the
     partition date (marked `sampled`, scaled up) and counts others in full. The probe
     windows every query, so its plain-dimension cardinalities become lower bounds.
   - **Ask** with the exact figure, for example: "Sizing will run 11 COUNT(*) queries on
     your warehouse through SQL Runner, scanning about 586 GB (dry-run estimate). With
     `--sizing-window-days 30` it's about 57 GB. Which should I run?" Set `--max-scan-gb`
     slightly above the agreed figure. Only after the user says yes:
     ```bash
     aggplan enrich   --profile <p> -m M -e E --probe-cardinality --max-scan-gb <X> [--sizing-window-days 30] --json
     aggplan estimate --profile <p> -m M -e E --yes --max-scan-gb <X> [--sizing-window-days 30] --json
     ```
   - **Afterwards**, report `scan_gb` (GB actually scanned) and any `unpriced_queries`.
   - If the command exits 2 with "sizing would scan … over the … GB budget", nothing in
     that batch ran and progress is saved. Show the user the GB figure and ask before
     raising `--max-scan-gb` or adding `--sizing-window-days`.
   - `--probe-cardinality` feeds per-dimension cardinalities into wide-table packing.
   - On BigQuery, `estimate` also builds a cost model with free dry runs (no data
     scanned, capped by `warehouse.max_dry_runs`). Report `cost_summary.net_bytes` and,
     per table, `cost.net_bytes`, `runs_per_build` vs `payback_runs_per_build`. Ask
     how often the tables would rebuild (`--build-frequency hourly|daily|weekly|static`).
7. **Hand off.** Point the user to `agg_plan.md` (for the developer),
   `agg_plan.json` (machine-readable) and `agg_plan.csv` (tickets and sheets). Call out
   any `BLOCKER:` notes (for example, the base table has `require_partition_filter`)
   and the suggested `materialization` (`increment_key`, `partition_keys`,
   `cluster_keys`). Flag `low_usage` tables (below `thresholds.min_runs_per_day`).
8. **Validate after the developer adds the tables** (on their dev branch):
   ```bash
   aggplan validate --profile <p> -m M -e E --json
   ```
   It only generates SQL (no warehouse queries) and reads Looker's
   `-- use existing` / `-- Did not use …; <reason>` comments. Report each table's
   `verdict` with its `reasons`. Dev mode checks the branch the API user has checked
   out, so the API user must be the developer (or have that branch checked out);
   otherwise every table shows NOT_FOUND. If `workspace` is `production`, say the dev
   session didn't stick (see `note`), that only deployed LookML was checked, and that
   only PASS is conclusive there (Looker prints the "Did not use" reasons in dev mode).

## Guardrails

- Use only `looker-cli` (directly or through `aggplan`) for Looker access.
- Never print or log client secrets or tokens.
- Never run `estimate` or `--probe-cardinality` without explicit consent. Never raise
  `--max-scan-gb` or set it to `0` (unlimited) without consent either.
- Don't invent field names. Every field in the plan comes from the explore metadata.
- Without `aggplan`, use the manual flow in the
  [looker-cli cookbook](references/looker-cli-cookbook.md), then
  `aggplan run --history-file ... --explore-file ...`.

## References

- [looker-cli cookbook](references/looker-cli-cookbook.md): the exact commands for each stage.
- [Aggregate awareness rules](references/aggregate-awareness-rules.md): why a shape is wide, scoped or excluded.
- [Output schema](references/output-schema.md): the `agg_plan.json` fields, and how a spec maps to `aggregate_table`.
- [Troubleshooting](references/troubleshooting.md): permissions, timeouts, large instances.
