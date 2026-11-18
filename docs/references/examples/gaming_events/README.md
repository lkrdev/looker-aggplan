# Example: `gaming` / `events`

This is a real `aggplan` run against a sample mobile-gaming LookML model, **`gaming`**,
and its **`events`** explore (BigQuery), with **default thresholds**:

- a **90-day** window: 26 System Activity queries (13 history chunks + 13 sources chunks
  for per-dashboard attribution, 7 days each)
- BigQuery partition metadata (3 small `INFORMATION_SCHEMA` queries during `enrich`)
- the cardinality probe from an earlier run, reused because the source data is a static
  export (not re-run here)
- **`estimate --yes`**: 2 warehouse COUNT queries in this run (counts from earlier runs
  are reused; about 299 GB scanned in total, including a growth size check), plus
  **44 free dry runs** for the cost model

All sizes use binary units, as everywhere in aggplan (GB = 1024³ bytes, TB = 1024⁴).

The workload had 244 distinct queries and 2,719 total runs. Of those, 572 were DB runs
totalling 106,084 s of DB runtime: about 185 s per DB run, from slow dashboard tiles. 34
query shapes were eligible (493 DB runs, 97,943 s). The base table has
**3,654,795,534 rows** (971.8 GB). The 10x reduction rule would allow 365 million rows, so
the binding wide-table cap is `max_rows_wide` = **5,000,000**.

**Result:** 10 tables (1 wide + 9 scoped) cover **48.3% of DB runs** and **52.0% of DB
runtime** under the strict rules. The optimistic figure is **50.7% / 55.3%**. Over the 90
days, at daily builds, they would avoid about **10.7 TB** of query bytes and cost about
**978 GB** of build bytes, a net of about **9.8 TB**. Most of that benefit lands on two
dashboards, *Daily Pulse* and *Game Monetization*.

Equivalent commands:

```bash
aggplan ingest   --profile <profile> --port 443 -m gaming -e events --days 90
aggplan enrich   --profile <profile> --port 443 -m gaming -e events   # + --probe-cardinality (earlier run)
aggplan analyze  -m gaming -e events
aggplan propose  -m gaming -e events
aggplan estimate --profile <profile> --port 443 -m gaming -e events --yes   # sizes + cost model
```

`propose` and `estimate` write all three files below.

## Who each table serves

`ingest` records where every query ran from (dashboard, LookML dashboard, Look, Explore or
API). Each table then lists the dashboards it serves (`serves`) and gets a one-sentence
**Why**. For the wide table, `events__date__wide`:

> Serves 8 queries on *Game Monetization* (0.83 runs/day) and 5 queries on *Daily Pulse*
> (0.58 runs/day), plus 3 more source(s); avg 143 s per DB run; replaces ~26.0 GB/run with
> ~127.6 MB.

The "3 more" are the LookML versions of the same two dashboards
(`gaming::game_monetization`, `gaming::daily_pulse`) and one API source. **Dashboards
affected** in [agg_plan.md](agg_plan.md) adds up the tables' marginal coverage per
dashboard, so nothing is counted twice:

| Dashboard | Tables | Covered DB runs | Covered DB runtime |
|---|---|---|---|
| Daily Pulse | all 10 | 186 | 43,446 s |
| Game Monetization | `events__date__wide`, `events__none__scoped_percent_spenders` | 82 | 10,671 s |
| `gaming::game_monetization` (LookML dashboard) | `events__date__wide` | 5 | 814 s |
| `gaming::daily_pulse` (LookML dashboard) | `events__date__wide` | 1 | 212 s |

Each of the nine scoped tables serves one *Daily Pulse* KPI tile. Table 9 also serves a
*Game Monetization* tile, and table 4 also serves one API query. This gives a stakeholder
a direct way to judge each table: "this table makes that tile fast".

## What this example shows

- **Strict vs optimistic coverage.** Strict coverage (48.3% / 52.0%) follows Looker's
  documented matching rules: the same timezone, and for exact-match measures the same
  dimensions, measures and filters. Optimistic coverage (50.7% / 55.3%) also counts
  exact-match queries that use only a subset of a table's measures, or other values of
  parameters that no field reads. Quote the strict number. Treat the gap as what a
  Development Mode check might add.
- **Timezones.** 97.9% of DB runtime runs in the connection's default timezone; 2.0% is
  `America/Los_Angeles` and 0.2% is `UTC` (see **Query timezones** in
  [agg_plan.md](agg_plan.md)). Every table therefore gets the connection default
  (`timezone` left unset). The wide table's note says that 7 runs (1,019.7 s) in
  `America/Los_Angeles` are not covered by it. Those runs were too few to earn a
  per-timezone copy.
- **Match confidence.** All 10 tables are `needs_dev_check`. Almost every dashboard tile
  passes a `drill_by` parameter that its own fields never read (`ignored_parameter`).
  The exact-match scoped tables bake the observed `drill_by` value into their `filters`,
  so they mirror the dashboard's query. The wide table is also `multi_timezone`. Table 4
  is `exact_measure_subset`: more queries would match if Looker accepted subset measures.
  Validate these tables on a dev branch before relying on the numbers.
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
| 11,801,698,037,313 B (10.7 TB) | 1,050,035,939,992 B (977.9 GB) | **10,751,662,097,321 B (9.8 TB)** |

Example, table 1 `events__date__wide` (6 dimensions, 619,379 rows):

- Its queries scan about 26.0 GB per run. Reading the table costs about 127.6 MB.
- Over its 134 marginal DB runs that avoids about 3.4 TB.
- A full build scans 216.1 GB. With `increment_key: events.event_date` and
  `increment_offset: 3`, each incremental rebuild scans about 3.2 GB (4 of 273 daily
  partitions). 90 daily builds therefore cost about 498 GB, for a net of about 2.9 TB.
- It serves about 1.5 runs per build. One build pays for itself after 1 run
  (`payback_runs_per_build`).

The nine scoped tables bake in a closed past date range (`2023/01/01 to 2023/03/01`), so
their data never changes. They get no `increment_key` and are costed as a single build;
the ones with a date dimension also get a note to build them once. Table 2, for example,
scans 52.5 GB to build and avoids about 682 GB.

The **Coverage curve** in [agg_plan.md](agg_plan.md) shows how coverage builds up:

- The wide table alone reaches 18.1% of DB runtime.
- Each scoped table then adds about 3.5 to 4.1 points, up to 52.0%.
- Every scoped table adds only 0.14 to 0.24 DB runs per day, so each is flagged
  `low_usage` (below `thresholds.min_runs_per_day` = 0.5).

Here the scoped tables still pay for themselves, because a single build is cheap compared
with the bytes those slow tiles scan. On live data with daily rebuilds that may not hold.

## Partition awareness (BigQuery)

- **Partitioning:** the base table is partitioned by `DATE(event)` (daily, 273
  partitions, 2022-06-03 to 2023-03-02), clustered by `user_id`, `event_name`, with
  `require_partition_filter = false`. The base row count came from `INFORMATION_SCHEMA`,
  so no COUNT query was needed.
- **Pricing:** every sizing batch is priced by dry run before it runs. On this explore,
  an earlier `--price-only` priced the probe at 11 queries / 586.25 GB (56.58 GB with
  `--sizing-window-days 30`). Every run stayed under the default 1000 GB `--max-scan-gb`.
- **Materialization:** only the wide table gets `increment_key: events.event_date`
  (`increment_offset: 3` = 3 late-arrival days at date grain). Even the wide table
  amounts to only ~0.6 MB per daily partition, far below the ~1 GB-per-partition
  threshold, so no `partition_keys` / `cluster_keys` are suggested.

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
| [agg_plan.md](agg_plan.md) | Human-readable report | Start here. Read the **Summary** (strict and optimistic coverage, bytes, timezones), then **Recommended aggregate tables** (each with a **Why**, dimensions, measures, filters, match confidence, cost/benefit and developer notes), the **Coverage curve** and **Dashboards affected**, then the uncovered shapes, nearest misses and excluded queries. |
| [agg_plan.json](agg_plan.json) | Machine-readable plan (`schema_version` 1) | The source of truth for tools and agents. See the [output schema](../../../../src/aggplan/skills/looker-aggregate-awareness/references/output-schema.md), or run `aggplan schema`. |
| [agg_plan.csv](agg_plan.csv) | One row per recommended table | Import into a spreadsheet to track implementation. Multi-value cells are newline-separated. |

Key terms:

- **Marginal DB runs/runtime** is the extra database work a table covers beyond the
  higher-priority tables.
- **Strict / optimistic coverage**: see above, or the
  [CLI reference](../../../cli-reference.md#the-workload-being-analyzed).
- **Serves / Dashboards affected**: each table's covered DB runs, split over the
  dashboards, Looks and other sources whose queries it answers.
- **Bytes/run → table** compares the dry-run bytes of the queries a table takes over with
  the bytes needed to read the table. The row-based reduction factor compares rows with
  the full base table and is not a speed-up.
- **Est. rows (estimate)** means the count was measured in the warehouse.

See the [CLI reference](../../../cli-reference.md) and the [project README](../../../../README.md).
