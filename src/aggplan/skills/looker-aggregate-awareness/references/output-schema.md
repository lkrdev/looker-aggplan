# agg_plan.json (schema_version 1)

Print the full JSON Schema with `aggplan schema`.

| Field | Meaning |
|---|---|
| `summary.covered_db_runtime_pct` / `covered_db_runs_pct` | Share of **all** DB-hit runtime and runs in the window that the plan serves |
| `summary.eligible_*` | Runs and runtime from shapes that could use an aggregate table at all |
| `base_rows`, `row_cap_wide` | Base table rows (from BigQuery metadata, the probe or `estimate`) and the wide-table row cap |
| `warehouse` | BigQuery base-table summary (empty for other dialects or with metadata off): `supported`, `partition_column`, `partition_by`, `partition_granularity`, `partition_field` (mapped LookML field: `group`, `field`, `fields`), `cluster_columns`, `require_partition_filter`, `partitions`, `first_partition`, `last_partition`, `total_rows`, `total_logical_bytes`, `note`. The fully qualified table name is deliberately left out (it stays in the local `warehouse_meta.json`), so plans can be shared |
| `aggregate_tables[].name` | Suggested table name: `{explore}__{domain}__{grain}__wide` or `{explore}__{domain}__{grain}__scoped_{measure}` (named after the main measure). The domain is omitted when it equals the explore name |
| `.type` | `wide` (no filters, rolls up) or `scoped` (filters baked in, often exact-match) |
| `.dimensions`, `.measures`, `.filters` | Copy these straight into the `aggregate_table` `query` |
| `.time_grain` | The finest timeframe stored in the table |
| `.coverage` / `.marginal_coverage` | Everything the table serves, and what it adds beyond higher-priority tables |
| `.est_rows`, `.est_rows_source` | `estimate` (SQL Runner COUNT), `sampled` (`estimate --sizing-window-days`: only tables containing the partition dimension_group, counted over the latest N days and scaled up; other tables are counted in full), `probe` (product of cardinalities) or `unknown` |
| `.reduction_factor` | `base_rows / est_rows` (higher is better) |
| `.materialization` | Suggested settings (BigQuery partition metadata required): `increment_key` + `increment_offset` when the table contains the partition dimension; `partition_keys` and `cluster_keys` (up to 4 most-filtered non-time dimensions) only when `est_rows ≥ warehouse.partition_min_rows` |
| `.notes` | Developer caveats: datagroup, timezone, required fields, exact-match, small-table materialization, and `BLOCKER:` notes (for example, the base table requires a partition filter that the build lacks) |
| `approx_opportunities` | count_distinct measures that could roll up if approximation were enabled |
| `uncovered_top_shapes` | The largest shapes the plan doesn't serve, with the reason |
| `excluded` | Queries skipped, grouped by reason, with example query ids |

## Spec → LookML (done by the developer)

```lookml
explore: +<explore> {
  aggregate_table: <name> {
    query: {
      dimensions: [<dimensions>]
      measures: [<measures>]
      filters: [<field>: "<value>", ...]
      timezone: "<query timezone>"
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
