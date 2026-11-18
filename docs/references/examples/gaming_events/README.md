# Example: `gaming` / `events`

This is a real `aggplan` run against a sample mobile-gaming LookML model, **`gaming`**,
and its **`events`** explore (BigQuery). It used:

- a **90-day** System Activity window (7-day chunks, so 13 System Activity queries)
- **default thresholds**
- a **cardinality probe** (`enrich --probe-cardinality`: 11 fields + 1 base row count = 12 warehouse queries)
- **`estimate --yes`** (13 warehouse queries)

The workload had 152 distinct queries and 2,557 total runs. Of those, 572 were DB runs
totalling 106,084 s of DB runtime: about 185 s per DB query, from slow dashboard tiles.
The base table has **3,654,795,534 rows**. The 10x reduction rule would allow
365 million rows, so the binding wide-table cap is `max_rows_wide` = **5,000,000**.

> [!NOTE]
> This run predates timezone-correct, strict coverage. Its `agg_plan.*` files use the
> older, optimistic matching (no per-table `timezone`, `match_confidence` or
> `superset_coverage`) and the old combined timezone note. Re-run aggplan to get the
> strict numbers; with queries in 2 timezones and the `drill_by` parameter on most
> tiles, expect lower strict coverage than shown here.

**Result:** 10 tables (1 wide + 9 scoped) cover **53.0% of DB runs** and **57.8% of DB
runtime**. Every table has between 1 and 5,130 rows.

Equivalent commands:

```bash
aggplan ingest   --profile <profile> --port 443 -m gaming -e events --days 90
aggplan enrich   --profile <profile> --port 443 -m gaming -e events --probe-cardinality
aggplan analyze  -m gaming -e events
aggplan propose  -m gaming -e events
aggplan estimate --profile <profile> --port 443 -m gaming -e events --yes
```

`propose` and `estimate` write all three files below.

## What this example shows

- **`always_filter`:** the explore has an `always_filter` on `events.event_date` (default
  "last 7 days"), but the data is a fixed historical export. Sizing queries neutralize
  always_filter defaults so they count all the data. Required fields become dimensions in
  wide tables, but are baked in as filters in exact-match scoped tables.
- **Inert parameters:** every dashboard tile passes a `drill_by` parameter that most tiles'
  fields never read. aggplan ignores such parameters instead of excluding the query
  (`analyze.ignore_unused_parameters`, default `true`).
- **Count-distinct KPIs:** KPI tiles heavy on count-distinct get exact-match scoped tables.
  They have only ~16 runs each but qualify through the runtime-share rule
  (`thresholds.min_scoped_runtime_pct`, 1% of DB runtime).
- **The wide table rolls up:** `events__date__wide` also serves queries that group by no
  dimension or only a categorical one. About 65 of its 108 runs are single-number KPI tiles.
- **`max_tables` (10) was the binding limit.** The report lists the next uncovered patterns.

## Partition awareness (BigQuery)

The bundled files include the **Warehouse partitioning** section and a **Suggested
materialization** block per table:

- **Partitioning:** the base table is partitioned by `DATE(event)` (daily, 273 partitions),
  clustered by `user_id`, `event_name`, with `require_partition_filter = false`. The base
  row count came from `INFORMATION_SCHEMA`, so no COUNT query was needed.
- **Pricing:** `--price-only` priced the probe at 11 queries / 586.25 GB (56.58 GB with
  `--sizing-window-days 30`, about 10× less), and the first estimate batch at 7 queries /
  261.35 GB. The full estimate run scanned about 282 GB. Both are under the default 1000 GB
  `--max-scan-gb`.
- **Materialization:** the wide table and two scoped tables got
  `increment_key: events.event_date`. All tables are small, so no `partition_keys` /
  `cluster_keys` were suggested.

## Files

| File | What it is | How to read it |
|---|---|---|
| [agg_plan.md](agg_plan.md) | Human-readable report | Start here. Read the **Summary** first, then **Recommended aggregate tables** (each with dimensions, measures, filters and developer notes), then the uncovered shapes and excluded queries. |
| [agg_plan.json](agg_plan.json) | Machine-readable plan (`schema_version` 1) | The source of truth for tools and agents. See the [output schema](../../../../src/aggplan/skills/looker-aggregate-awareness/references/output-schema.md), or run `aggplan schema`. |
| [agg_plan.csv](agg_plan.csv) | One row per recommended table | Import into a spreadsheet to track implementation. Multi-value cells are newline-separated. |

Key terms:

- **Marginal DB runs/runtime** is the extra database work a table covers beyond the
  higher-priority tables.
- **Reduction** = base rows / estimated table rows.
- **Est. rows (estimate)** means the count was measured in the warehouse.

See the [CLI reference](../../../cli-reference.md) and the [project README](../../../../README.md).
