# agg_plan.json (schema_version 1)

Print the full JSON Schema with `aggplan schema`.

| Field | Meaning |
|---|---|
| `summary.covered_db_runtime_pct` / `covered_db_runs_pct` | Share of **all** DB-hit runtime and runs in the window that the plan serves under the documented rules (strict: same timezone; exact-match needs identical dimensions, measures and filters; access-filter exact tables left out) |
| `summary.optimistic_covered_*` | Upper bound: also exact-match queries using a subset of a table's measures or other values of unread parameters, plus access-filter tables |
| `window_days`, `window_start`, `window_end` | History window of the ingested data (from `ingest_meta.json`; null for file input; `window_end` is exclusive) |
| `timezone_distribution` | Queries, DB runs and DB runtime per query timezone (`""` = connection default, `user_timezone` = per-user) |
| `summary.eligible_*` | Runs and runtime from shapes that could use an aggregate table at all |
| `base_rows`, `row_cap_wide` | Base table rows (from BigQuery metadata, the probe or `estimate`) and the wide-table row cap |
| `warehouse` | BigQuery base-table summary (empty for other dialects or with metadata off): `supported`, `partition_column`, `partition_by`, `partition_granularity`, `partition_field` (mapped LookML field: `group`, `field`, `fields`), `cluster_columns`, `require_partition_filter`, `partitions`, `first_partition`, `last_partition`, `total_rows`, `total_logical_bytes`, `note`. The fully qualified table name is deliberately left out (it stays in the local `warehouse_meta.json`), so plans can be shared |
| `aggregate_tables[].name` | Suggested table name: `{explore}__{domain}__{grain}__wide` or `{explore}__{domain}__{grain}__scoped_{measure}` (named after the main measure). The domain is omitted when it equals the explore name |
| `.type` | `wide` (no filters, rolls up) or `scoped` (filters baked in, often exact-match) |
| `.dimensions`, `.measures`, `.filters` | Copy these straight into the `aggregate_table` `query` |
| `.time_grain` | The finest timeframe stored in the table |
| `.timezone` | The `timezone` to set in the `aggregate_table` query; null = leave it unset (connection default, or the table has no time fields) |
| `.coverage` / `.marginal_coverage` | Everything the table serves (strict), and what it adds to the strict total beyond higher-priority tables (0 for `access_filter` tables) |
| `.superset_coverage` | Optimistic coverage (see `summary.optimistic_covered_*`) |
| `.match_confidence`, `.confidence_reasons` | `high`, or `needs_dev_check` with reasons: `multi_timezone` (time-bearing queries in other timezones aren't counted for this table; strict coverage already excludes them), `ignored_parameter` (queries pass parameters no field reads; exact tables bake the values into `filters`), `exact_measure_subset` (more queries would match if subset measures were accepted), `access_filter` (per-user values can't be baked into an exact table that doesn't group by the access-filter fields) |
| `.est_rows`, `.est_rows_source` | `estimate` (SQL Runner COUNT), `sampled` (`estimate --sizing-window-days`: only tables containing the partition dimension_group, counted over the latest N days and scaled up; other tables are counted in full), `probe` (product of cardinalities) or `unknown` |
| `.reduction_factor` | `base_rows / est_rows`: rows vs the full base table, not a speed-up |
| `.materialization` | Suggested settings (BigQuery partition metadata required): `increment_key` + `increment_offset` (`ceil(late_arrival_days / grain days)`) when the table contains the partition dimension, unless its baked time filters are a closed past range; `partition_keys` and `cluster_keys` (up to 4 most-filtered non-time dimensions) only when estimated bytes per partition ≥ `warehouse.partition_min_gb` |
| `.runs_per_day`, `.avg_db_runtime_s`, `.low_usage` | Marginal DB runs per day of the window, average DB runtime per marginal run, and whether runs/day is below `thresholds.min_runs_per_day` |
| `.cumulative_db_runtime_pct`, `.cumulative_db_runs_pct` | Strict coverage of this table plus all higher-priority ones (the coverage curve) |
| `.serves` | Top dashboards / looks / sources of the covered queries: `kind` (`dashboard`, `lookml_dashboard`, `look`, `explore`, `api`, `other`; sources with no attributed DB runs are left out), `id`, `title`, `queries` (query ids ≈ tiles), `db_runs`/`db_runtime_s` (strict coverage) and `marginal_db_runs`/`marginal_db_runtime_s`. Runs are split over a variant's query ids in proportion to their DB runs, so they add up to the coverage |
| `.why` | One-sentence stakeholder summary: the main dashboards (runs/day), average DB runtime per run, bytes per run before → after |
| `.cost` | After `estimate` on BigQuery (free dry runs): `bytes_per_run_before`/`_after`, `query_bytes_avoided`, `build_bytes_full`/`_incremental`, `builds_per_window`, `build_bytes`, `net_bytes`, `runs_per_build`, `payback_runs_per_build`, `priced_db_runs`/`unpriced_db_runs`, `note`. Bytes over the window; null without dry-run support |
| `.notes` | Developer caveats: datagroup, timezone (the single value to set, and the runs in other timezones it doesn't cover), required fields, exact-match, small-table materialization, and `BLOCKER:` notes (for example, the base table requires a partition filter that the build lacks) |
| `approx_opportunities` | count_distinct measures that could roll up if approximation were enabled |
| `uncovered_top_shapes` | The largest shapes the plan doesn't serve, with the reason |
| `excluded` | Queries skipped, grouped by reason, with example query ids |
| `dashboards_affected` | Per dashboard (`kind` `dashboard` or `lookml_dashboard`): `tables` serving it, and `covered_db_runs`/`covered_db_runtime_s` summed over the tables' marginal coverage (no double counting) |
| `attribution_note` | Why `serves` is empty (history came from a file without dashboard/look/source columns) |
| `cost_summary` | Totals of the cost model: `query_bytes_avoided`, `build_bytes`, `net_bytes`, `dry_runs`, `window_days`, `build_frequency`, `supported`, `note` (null before `estimate`) |
| `validation` | Last `aggplan validate` result: `workspace`, `queries`, `note`, per-table `verdict` (`PASS`, `FAIL`, `NOT_FOUND`, `OTHER`), `counts`, `reasons` |
| `nearest_misses` | The largest shapes below `min_runs_any`, with the `min_runs_any` value that would admit each |

## Spec → LookML (done by the developer)

```lookml
explore: +<explore> {
  aggregate_table: <name> {
    query: {
      dimensions: [<dimensions>]
      measures: [<measures>]
      filters: [<field>: "<value>", ...]
      timezone: "<.timezone>"   # omit when .timezone is null
    }
    materialization: {
      datagroup_trigger: <datagroup>
      # from .materialization, when present:
      increment_key: "<increment_key>"
      increment_offset: <increment_offset>
      partition_keys: [<partition_keys>]
      cluster_keys: [<cluster_keys>]
    }
  }
}
```
