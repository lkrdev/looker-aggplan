# Example: `gaming` / `events`

This is a real `aggplan` run against a sample mobile-gaming LookML model, **`gaming`**,
and its **`events`** explore (BigQuery), with **default thresholds**:

- a **90-day** System Activity window (7-day chunks: 13 System Activity queries)
- BigQuery partition metadata (3 small `INFORMATION_SCHEMA` queries during `enrich`)
- the cardinality probe from an earlier run, reused because the source data is a static
  export (not re-run here)
- **`estimate --yes`**: 7 warehouse COUNT queries, about 282 GB scanned (the first batch
  was priced at 261 GB by dry run first), plus **44 free dry runs** for the cost model

This run predates per-dashboard attribution, so its tables have no `serves` / `why`
yet; a re-run adds them (one more System Activity query per `ingest` chunk).

All sizes use binary units, as everywhere in aggplan (GB = 1024³ bytes, TB = 1024⁴).

The workload had 198 distinct queries and 2,650 total runs. Of those, 572 were DB runs
totalling 106,084 s of DB runtime: about 185 s per DB run, from slow dashboard tiles. 34
query shapes were eligible (493 DB runs, 97,943 s). The base table has
**3,654,795,534 rows** (971.8 GB). The 10x reduction rule would allow 365 million rows, so
the binding wide-table cap is `max_rows_wide` = **5,000,000**.

**Result:** 10 tables (1 wide + 9 scoped) cover **42.5% of DB runs** and **47.2% of DB
runtime** under the strict rules. The optimistic figure is **44.9% / 50.5%**. Over the 90
days, at daily builds, they would avoid about **9.7 TB** of query bytes and cost about
**896 GB** of build bytes, a net of about **8.8 TB**.

Equivalent commands:

```bash
aggplan ingest   --profile <profile> --port 443 -m gaming -e events --days 90
aggplan enrich   --profile <profile> --port 443 -m gaming -e events   # + --probe-cardinality (earlier run)
aggplan analyze  -m gaming -e events
aggplan propose  -m gaming -e events
aggplan estimate --profile <profile> --port 443 -m gaming -e events --yes   # sizes + cost model
```

`propose` and `estimate` write all three files below.

## What this example shows

- **Strict vs optimistic coverage.** Strict coverage (42.5% / 47.2%) follows Looker's
  documented matching rules: the same timezone, and for exact-match measures the same
  dimensions, measures and filters. Optimistic coverage (44.9% / 50.5%) also counts
  exact-match queries that use only a subset of a table's measures, or other values of
  parameters that no field reads. Quote the strict number. Treat the gap as what a
  Development Mode check might add.
- **Timezones.** 97.9% of DB runtime runs in the connection's default timezone; 2.0% is
  `America/Los_Angeles` and 0.2% is `UTC` (see **Query timezones** in
  [agg_plan.md](agg_plan.md)). Every table therefore gets the connection default
  (`timezone` left unset). The wide table's note says that 7 runs (1,019.7 s) in
  `America/Los_Angeles` are not covered by it. Those runs were too few to earn a
  per-timezone copy.
- **Match confidence.** All 10 tables are `needs_dev_check`, because almost every
  dashboard tile passes a `drill_by` parameter that its own fields never read
  (`ignored_parameter`). The exact-match scoped tables bake the observed `drill_by` value
  into their `filters`, so they mirror the dashboard's query. The wide table is also
  `multi_timezone`, and table 4 is `exact_measure_subset` (more queries would match if
  Looker accepts subset measures). Validate them on a dev branch before relying on the
  numbers.
- **`always_filter`:** the explore has an `always_filter` on `events.event_date` (default
  "last 7 days"), but the data is a fixed historical export. Sizing queries neutralize
  always_filter defaults so they count all the data. Required fields become dimensions in
  wide tables. Exact-match scoped tables mirror the query instead, keeping the dashboards'
  date range (`2023/01/01 to 2023/03/01`) as a filter.
- **Count-distinct KPIs:** KPI tiles heavy on count-distinct get exact-match scoped tables.
  They have only 13 to 22 runs each but qualify through the runtime-share rule
  (`thresholds.min_scoped_runtime_pct`, 1% of DB runtime).
- **`max_tables` (10) was the binding limit.** The **Top uncovered shapes** are all
  exact-match patterns that did not fit. **Approximate count-distinct opportunities**
  shows the alternative: with `allow_approximate_optimization` (HyperLogLog, ~2% error),
  `events.number_of_users` alone could roll up into wide tables for up to 89 more DB runs.

## Cost / benefit and diminishing returns

The cost model uses 44 free BigQuery dry runs (no data scanned): the build SQL of each of
the 10 tables, plus one representative query for each of the 34 shapes. From
`cost_summary` in [agg_plan.json](agg_plan.json), at `build_frequency: daily` over 90 days:

| Query bytes avoided | Build bytes | Net |
|---|---|---|
| 10,645,437,837,270 B (9.7 TB) | 962,290,704,179 B (896.2 GB) | **9,683,147,133,091 B (8.8 TB)** |

Example, table 1 `events__date__wide` (5,130 rows):

- Its queries scan about 23.7 GB per run. Reading the table costs at most 10 MB, BigQuery's
  minimum per table read.
- Over its 101 marginal DB runs that avoids about 2.3 TB.
- A full build scans 180.6 GB. With `increment_key: events.event_date` and
  `increment_offset: 3`, each incremental rebuild scans about 2.6 GB (4 of 273 daily
  partitions). 90 daily builds therefore cost about 416 GB, for a net of about 1.9 TB.
- It serves about 1.1 runs per build. One build pays for itself after 1 run
  (`payback_runs_per_build`).

The nine scoped tables bake in a closed past date range (`2023/01/01 to 2023/03/01`), so
their data never changes. They get no `increment_key` and are costed as a single build.
The ones with a date dimension also get a note to build them once.
Table 2, for example, scans 52.5 GB to build and avoids about 682 GB.

The **Coverage curve** in [agg_plan.md](agg_plan.md) shows how coverage grows:

- The wide table reaches 13.2% of DB runtime on its own.
- Each scoped table then adds about 3.6 to 4.1 points, up to 47.2%.
- Every scoped table adds only 0.14 to 0.24 DB runs per day, so each is flagged
  `low_usage` (below `thresholds.min_runs_per_day` = 0.5).
- Here they still pay for themselves, because a single build is cheap compared with the
  bytes those slow tiles scan. On live data with daily rebuilds that may not hold.

## Partition awareness (BigQuery)

- **Partitioning:** the base table is partitioned by `DATE(event)` (daily, 273
  partitions, 2022-06-03 to 2023-03-02), clustered by `user_id`, `event_name`, with
  `require_partition_filter = false`. The base row count came from `INFORMATION_SCHEMA`,
  so no COUNT query was needed.
- **Pricing:** every sizing batch is priced by dry run before it runs. On this explore,
  an earlier `--price-only` priced the probe at 11 queries / 586.25 GB (56.58 GB with
  `--sizing-window-days 30`). Both runs stayed under the default 1000 GB `--max-scan-gb`.
- **Materialization:** only the wide table gets `increment_key: events.event_date`
  (`increment_offset: 3` = 3 late-arrival days at date grain). All tables are tiny
  compared with the ~1 GB-per-partition threshold, so no `partition_keys` /
  `cluster_keys` are suggested.

## Next step: validate

After a LookML developer adds the tables on a dev branch:

```bash
aggplan validate --profile <profile> --port 443 -m gaming -e events --json
```

`validate` generates SQL only, with no warehouse queries, for each table's example and
representative queries in the dev workspace. It reads Looker's `-- use existing` /
`-- Did not use …; <reason>` comments and reports PASS, FAIL or NOT_FOUND per table. This
is the check that settles the `needs_dev_check` tables. The API user must be the
developer, or have the branch with the aggregate tables checked out.

## Files

| File | What it is | How to read it |
|---|---|---|
| [agg_plan.md](agg_plan.md) | Human-readable report | Start here. Read the **Summary** (strict and optimistic coverage, bytes, timezones), then **Recommended aggregate tables** (each with dimensions, measures, filters, match confidence, cost/benefit and developer notes), the **Coverage curve**, then the uncovered shapes, nearest misses and excluded queries. |
| [agg_plan.json](agg_plan.json) | Machine-readable plan (`schema_version` 1) | The source of truth for tools and agents. See the [output schema](../../../../src/aggplan/skills/looker-aggregate-awareness/references/output-schema.md), or run `aggplan schema`. |
| [agg_plan.csv](agg_plan.csv) | One row per recommended table | Import into a spreadsheet to track implementation. Multi-value cells are newline-separated. |

Key terms:

- **Marginal DB runs/runtime** is the extra database work a table covers beyond the
  higher-priority tables.
- **Strict / optimistic coverage**: see above, or the
  [CLI reference](../../../cli-reference.md#the-workload-being-analyzed).
- **Bytes/run → table** compares the dry-run bytes of the queries a table takes over with
  the bytes needed to read the table. The row-based reduction factor compares rows with
  the full base table and is not a speed-up.
- **Est. rows (estimate)** means the count was measured in the warehouse.

See the [CLI reference](../../../cli-reference.md) and the [project README](../../../../README.md).
