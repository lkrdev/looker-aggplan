# Aggregate awareness rules used by aggplan

Source: https://cloud.google.com/looker/docs/aggregate_awareness and the
[tutorial](https://cloud.google.com/looker/docs/best-practices/aggregate-awareness-tutorial).
The rules live as data in `aggplan/core/rules.py`.

## Measure classes

| Class | Measures | Effect |
|---|---|---|
| rollup | `count`, `sum`, `average`, `min`, `max`; `number` measures whose `${}` references are all rollup measures | Can be answered from a **wide** table at a finer grain |
| exact | `count_distinct`, `sum_distinct`, `average_distinct`, `median`, `percentile`, `list`, `percent_of_total`; raw-SQL `number` measures; measures with join fan-out | Need a **scoped** table whose dimensions and filters match the query exactly |
| rollup (approx) | `count_distinct` with `allow_approximate_optimization: yes` on an HLL dialect (BigQuery, Snowflake, Redshift, Presto/Trino, Databricks, ...) | Treated as rollup. List them in `analyze.approximate_measures` |
| ineligible | Liquid in `sql`, parameters, templated filters, custom fields or table calcs (fields not in the explore metadata) | The query is excluded, with a reason |

## Coverage predicate

A table covers one filter variant of a query shape when all of these hold:

1. The table has every measure the shape uses, including the building blocks of `number` measures.
2. Each shape dimension is in the table, or is a timeframe that can be derived from a
   table timeframe of the same `dimension_group`. Derivation goes from finer to coarser:
   `date` → week, month, quarter, year and date parts; `month` → quarter → year.
   **Week does not roll up to month.**
3. Each filtered field is a table dimension, or the table has the identical filter baked in.
4. Every filter baked into the table is present, identically, in the query.
5. For exact shapes, the table's dimensions equal the query's dimensions and the
   table's filters equal the query's filters.

## Wide vs. scoped

- **Wide** tables have no filters. They are built per domain by greedy packing of
  rollup shapes, weighted by DB runtime. Packing stops at `max_dims_wide` and
  `max_rows_wide` (when sizes are known). The time grain is the coarsest one that
  can derive every needed timeframe, and is never finer than `max_time_grain`.
  Filtered fields become dimensions.
- **Scoped** tables have filters baked in. One is created per exact-shape filter
  variant with DB runs ≥ max(`min_runs_scoped`, `min_scoped_pct`% of DB runs).
  One is also created for rollup variants that no wide table covers.
- Tables are chosen greedily by marginal DB runtime until `max_tables` is reached
  or `target_coverage` is met.

## Developer notes the report adds automatically

- A relative date filter means the table needs a datagroup that rebuilds at least daily.
- Time dimensions or a baked time filter mean the table's `timezone` must match the
  queries. Each such table gets exactly one timezone (the dominant one by DB runtime),
  and the note says how many runs use other timezones and are not covered.
  `user_timezone` queries need one table per user timezone (docs, "Time zone factors").
- Exact-match tables bake in the values of parameters the queries passed but no field
  reads, and are flagged `needs_dev_check` (`ignored_parameter`). On explores with
  access filters they are flagged `access_filter` and left out of strict coverage.
- Fields from `always_filter`, `conditionally_filter` and access filters are added to every table.
- Exact-match and fan-out caveats.
