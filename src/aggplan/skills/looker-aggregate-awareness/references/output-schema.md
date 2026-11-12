# agg_plan.json (schema_version 1)

Print the full JSON Schema with `aggplan schema`.

| Field | Meaning |
|---|---|
| `summary.covered_db_runtime_pct` / `covered_db_runs_pct` | Share of **all** DB-hit runtime and runs in the window that the plan serves |
| `summary.eligible_*` | Runs and runtime from shapes that could use an aggregate table at all |
| `aggregate_tables[].name` | Suggested table name: `{explore}__{domain}__{grain}__wide` or `...__scoped_{filter_slug}`. The domain is omitted when it equals the explore name |
| `.type` | `wide` (no filters, rolls up) or `scoped` (filters baked in, often exact-match) |
| `.dimensions`, `.measures`, `.filters` | Copy these straight into the `aggregate_table` `query` |
| `.time_grain` | The finest timeframe stored in the table |
| `.coverage` / `.marginal_coverage` | Everything the table serves, and what it adds beyond higher-priority tables |
| `.est_rows`, `.est_rows_source` | `estimate` (SQL Runner COUNT), `probe` (product of cardinalities) or `unknown` |
| `.notes` | Developer caveats: datagroup, timezone, required fields, exact-match |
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
    materialization: { datagroup_trigger: <datagroup> }
  }
}
```
