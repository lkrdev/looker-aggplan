# aggplan CLI reference

This page covers every command, option, artifact and configuration key. For an
overview and a quick start, see the [README](../README.md).

- [Global behavior](#global-behavior)
- [Commands](#commands): [version](#version) · [doctor](#doctor) · [ingest](#ingest) ·
  [enrich](#enrich) · [analyze](#analyze) · [propose](#propose) · [estimate](#estimate) ·
  [report](#report) · [run](#run) · [schema](#schema) · [skill install](#skill-install)
- [Configuration reference](#configuration-reference)
- Sizing and BigQuery: [cost guard](#sizing-cost-guard) ·
  [sampling](#sampling---sizing-window-days) · [partition awareness](#partition-awareness-bigquery)

## Global behavior

### Output and `--json`

Every command except `version`, `schema` and `skill install` accepts `--json`. With
`--json`, stdout holds one JSON document (on success, `{"ok": true, ...}`; on
failure, `{"ok": false, "error": "...", "fix": "..."}`). Progress logs always go to
**stderr**, so you can parse stdout safely. Without `--json`, commands print a short
human summary. Errors are printed to stderr as `ERROR: ...` with a `Fix: ...` hint.

### Exit codes

| Code | Meaning | Typical causes |
|---|---|---|
| `0` | Success | |
| `2` | Config or usage error | Missing `--model`/`--explore`, unreadable file, missing artifact from an earlier stage, `estimate` without `--yes`, `skill install` target already exists, **sizing scan budget exceeded** (`--max-scan-gb`; progress so far is saved) |
| `3` | looker-cli / Looker error | `looker-cli` not on `PATH`, auth failure, network/timeout, explore not found, a failed `doctor` check that isn't a permission error |
| `4` | Permission denied | API user lacks `see_system_activity`, model access or `use_sql_runner` (including a `doctor` check failing on permissions) |
| `5` | No eligible query shapes | `analyze`/`run` found nothing to recommend (lower `min_runs_any`, widen `--days`). The error JSON lists the top `excluded` reasons and `nearest_misses`; `run` still writes `agg_plan.*` |

### Common options

| Option | Type | Meaning |
|---|---|---|
| `-c`, `--config` | path | `aggplan.yaml` to load. Default: `./aggplan.yaml` if it exists, otherwise built-in defaults. |
| `-m`, `--model` | str | LookML model name. Required (by flag or config) for all stage commands. |
| `-e`, `--explore` | str | Explore name. Required (by flag or config) for all stage commands. |
| `--profile` | str | `looker-cli` profile (passed as `looker-cli --profile`). |
| `--port` | str | Looker API port, passed as `looker-cli --port`. Looker (Google Cloud core) instances usually need `443`. |
| `--out-dir` | path | Artifacts root. Default `./aggplan_out`. |
| `--json` | flag | Machine-readable JSON on stdout. |

Precedence: **CLI flag > `aggplan.yaml` > built-in default**.

### Artifacts

All stage commands read and write files in a per-explore **work directory**:

```text
<out_dir>/<model>__<explore>/        # default: ./aggplan_out/my_model__my_explore/
├── queries.parquet      # ingest:  one row per distinct query (runs, DB runs, DB runtime)
├── sources.parquet      # ingest:  runs/runtime per query id x dashboard / look / source
├── ingest_meta.json     # ingest:  mode, window_days + start/end (API), chunks, truncated chunks, totals
├── explore_meta.json    # enrich:  raw lookml_model_explore response
├── warehouse_meta.json  # enrich (BigQuery): partitioning, clustering, partition range, rows/bytes
├── cardinality.json     # enrich --probe-cardinality / estimate: distinct counts, base rows, bytes per query
├── shapes.parquet       # analyze: eligible query shapes and their filter variants
├── excluded.parquet     # analyze: excluded queries and the reason
├── near_misses.json     # analyze: shapes below min_runs_any (for "Nearest misses")
├── domains.json         # analyze: domains, weight (runtime or runs), analyze_settings
├── estimates.json       # estimate: real row counts, errors, base rows, wide exclusions, bytes per query
├── cost.json            # estimate: dry-run bytes per table build and per representative query
├── validate.json        # validate: per-table PASS / FAIL / NOT_FOUND / OTHER
├── agg_plan.json        # propose / estimate: the plan (schema: `aggplan schema`)
├── agg_plan.md          # propose / estimate / report: human-readable plan
└── agg_plan.csv         # propose / estimate / report: one row per recommended table
```

Stages are re-runnable: each one reads the artifacts of earlier stages, so you can
re-run `propose` with different thresholds without contacting Looker.

### What talks to Looker

All Looker access goes through the `looker-cli` binary
(`looker-cli --timeout <looker.timeout> [--profile P] [--port N] [--token-file] ...`).
Calls fall into three groups:

- **Looker API only:** `session`, `lookml_model_explore`, and the dry-run
  `connection_cost_estimate`. No SQL runs against your data.
- **System Activity:** `run_inline_query` on model `system__activity`, explore
  `history`. This runs on Looker's internal database, not your warehouse.
- **Warehouse metadata (BigQuery only):** during `enrich`, 3 small `INFORMATION_SCHEMA`
  queries (`COLUMNS`, `TABLES` + `TABLE_OPTIONS`, `PARTITIONS`) on the explore's base
  table, run through SQL Runner (`create_sql_query` + `run_sql_query`). They go through the
  model's own connection, so no local BigQuery credentials are needed. See
  [Partition awareness](#partition-awareness-bigquery).
- **Warehouse sizing:** a *size measurement* is `run_inline_query` (format `sql`, which
  only generates SQL), then `create_sql_query` + `run_sql_query` of
  `SELECT COUNT(*) AS row_count FROM (<generated SQL>) AS aggplan_sizing`. That's 3 API
  calls (4 with the dry-run price) and **1 warehouse query**. Only
  `enrich --probe-cardinality` and `estimate --yes` do this, and every batch is
  [priced before it runs](#sizing-cost-guard). Tables with no dimensions are 1 row by
  definition, so no query runs for them.

| Command | Looker API calls | System Activity queries | Warehouse queries |
|---|---|---|---|
| `doctor` | ≤ 3: `session` and 2 × `lookml_model_explore` (plus a local `looker-cli version`) | 0 | 0 |
| `triage` | 3 | 3 (explore runs/runtime by result source; distinct users/dashboards/looks; top dashboards) | 0 |
| `ingest` | `2 × ceil(days / chunk_days)` | `ceil(days / chunk_days)` history chunks (default 90 / 7 → 13) + as many sources chunks (→ 26 in total) | 0 |
| `enrich` | 1 `lookml_model_explore` (+ 6 for metadata on BigQuery) | 0 | 3 `INFORMATION_SCHEMA` queries on BigQuery, otherwise 0 |
| `enrich --probe-cardinality` | the above + 3–4 per sizing query | 0 | the above + `D`, plus 1 base row count unless BigQuery metadata supplied it (see [enrich](#enrich)) |
| `estimate --yes` | 3–4 per sizing query, plus 2 per cost-model dry run (≤ `warehouse.max_dry_runs`, default 200) | 0 | ≤ `--max-queries` (default 60), including the base row count if not already known. Cost-model dry runs scan nothing |
| `validate` | 2 session calls (dev mode), 1 per checked query (`run_query … sql` or `run_inline_query` format `sql`) | 0 | 0 (SQL is generated, never run) |
| `analyze`, `propose`, `report`, `schema` | 0 | 0 | 0 |

**Worked example** (the bundled [`gaming` / `events` run](references/examples/gaming_events/README.md),
90 days, 7-day chunks): `ingest` = 26 System Activity queries (13 history chunks + 13
sources chunks). `enrich` ran 3
`INFORMATION_SCHEMA` queries, which also supplied the base row count. The cardinality
probe came from an earlier run and was reused, because the data is static; its
`--price-only` dry runs had priced it at 11 queries / 586.25 GB (56.58 GB with
`--sizing-window-days 30`, about 10× less). In the latest run, `estimate` used 2 warehouse
queries (counts from earlier runs in `estimates.json` are reused; about 299 GB scanned in
total, including a growth size check) plus 44 free cost-model dry runs (10 table builds + 34
representative queries).

**Sizing and `always_filter`:** every sizing query (probe, base row count and
`estimate`) replaces the explore's `always_filter` / `conditionally_filter` defaults
(for example "last 7 days") with match-all filters: `NOT NULL` for date, time and number
fields, `Yes,No` for yesno fields, and `-NULL` otherwise. That way the counts cover all
the data an aggregate table would hold. A table's own filters still apply on top.
Access filters are left alone (Looker enforces them per user). If the base table has
`require_partition_filter = true`, sizing queries also add a match-all (`NOT NULL`)
filter on the mapped partition field so BigQuery accepts them.

### Sizing cost guard

`enrich --probe-cardinality` and `estimate` price every batch of COUNT queries
**before** running it:

1. **Dry run:** if the explore reports `supports_cost_estimate`, each query is priced with
   Looker's `connection_cost_estimate` endpoint (`looker-cli api metadata
   connection_cost_estimate`). This reads no data.
2. **Full-table fallback:** if dry runs aren't supported, or pricing a query fails, that
   query is assumed to scan the whole base table (`total_logical_bytes` from warehouse
   metadata). It stays budget-protected.
3. **Unpriced:** only when the table size is unknown too does a query run unpriced. It is
   counted in `unpriced_queries`.

If the cumulative bytes would exceed `warehouse.max_scan_gb` (default 1000 GB; flag
`--max-scan-gb`; `0` = unlimited), **nothing in that batch runs**. The command exits `2`
with hints: raise `--max-scan-gb`, use `--sizing-window-days N`, or lower
`--max-queries`. Everything counted so far is saved. The JSON output reports `scan_gb`
(and `unpriced_queries` if any), and `cardinality.json` / `estimates.json` record the
bytes per query. GB here means 1024³ bytes.

**`--price-only`** (on `enrich --probe-cardinality` and `estimate`) generates the sizing
SQL, prices it by dry run, and exits **without running any sizing query**. `estimate
--price-only` doesn't need `--yes`. The JSON output is `price_only: true`, `queries`,
`planned_gb` and `unpriced_queries`:

- For the probe, this is the full price of the probe.
- For `estimate`, it covers the first batch only (counting the current plan). Its `note`
  says that trim and grow checks may add up to `--max-queries` more queries.
- If the base row count is still unknown (no BigQuery metadata, no probe), the first
  estimate batch is that single base-row COUNT.

`enrich --price-only` still fetches the explore metadata and, on BigQuery, runs the 3
small `INFORMATION_SCHEMA` queries. Use `--price-only` to quote an exact GB figure before
asking for consent.

### Sampling (`--sizing-window-days`)

`--sizing-window-days N` (or `warehouse.sizing_window_days`) restricts sizing queries
to the latest `N` days of partitions. It needs a mapped partition field and a partition
range from warehouse metadata. Counts that include the partition dimension_group are
scaled by `total partition days / N`.

- **`estimate`** samples **only** tables whose dimensions include the partition
  dimension_group. They are scaled and get `est_rows_source: "sampled"`. All other tables
  are counted over the full table, so the row cap check stays reliable.
- **Probe** (`enrich --probe-cardinality`) applies the window to every query. Partition-group
  counts are scaled, but plain-dimension cardinalities are **lower bounds** for the window
  (they are listed under `sampled` in `cardinality.json`).

On the example explore (daily partitions, 273 days), `--sizing-window-days 30` cut the
probe's dry-run price from 586.25 GB to 56.58 GB (about 10×).

### Partition awareness (BigQuery)

When `enrich` fetches metadata from the API, the dialect is BigQuery and
`warehouse.metadata` is `true` (opt out with `--no-warehouse-metadata` on `enrich` or
`run`), aggplan:

1. Parses the base view's `sql_table_name` (`project.dataset.table` or
   `dataset.table`, backticks and alias allowed). Liquid, subqueries and derived tables
   are skipped with a note.
2. Runs the 3 `INFORMATION_SCHEMA` queries through SQL Runner and writes
   `warehouse_meta.json`: partition column, expression and granularity
   (day/hour/month/year/integer range), cluster columns, `require_partition_filter`,
   partition count and first/last partition, total rows and logical bytes.
3. Maps the partition column to a base-view LookML field whose SQL references
   `${TABLE}.<column>`. It prefers a dimension_group, breaking ties by query usage.
   Override with `warehouse.partition_field`. An unmapped column gets a note: add a
   dimension_group on it.
4. Uses the metadata's total rows as the **base row count**, so no COUNT query is needed
   and the `min_reduction_factor` cap applies even without a probe.

Other dialects get the note "partition metadata not supported for <dialect>". If an
`INFORMATION_SCHEMA` query fails, the note says so and the run continues without
partition awareness.

The plan then gains:

- `Plan.warehouse`: a summary of the above, rendered as **Warehouse partitioning
  (base table)** in `agg_plan.md`. It deliberately leaves out the fully qualified table
  name (project/dataset), which stays only in the local `warehouse_meta.json`, so plans
  are safe to share as far as table names go.
- Per table, `materialization` (shown as **Suggested materialization**):
  - `increment_key` (the partition dimension) and `increment_offset`, when the table
    contains the partition dimension. It is only included when queries use that
    dimension; it is never forced in. `increment_offset` is grain-aware:
    `ceil(warehouse.late_arrival_days / days per increment unit)` (3 late days → 3 at
    date grain, 1 at week or month grain), unless `warehouse.increment_offset` overrides
    it. No `increment_key` is suggested when every baked time filter is an absolute range
    that ends before the newest partition: that table never changes, so build it once.
  - `partition_keys` = [partition dimension] and `cluster_keys` = up to 4 most-filtered
    non-time dimensions, only when the table's estimated **bytes per partition** reach
    `warehouse.partition_min_gb` (1 GB). Bytes are `est_rows ×` the base table's average
    row size (`total_logical_bytes / total_rows`, a rough upper bound), spread over the
    partition range at the partition dimension's grain. BigQuery recommends clustering
    over partitioning for small partitions (its partitioning guidance puts the break-even
    at roughly 10 GB per partition, so the 1 GB default is lenient), and Looker only
    clusters BigQuery aggregate tables that are partitioned, so smaller tables get
    neither, with a note.
- With `require_partition_filter = true`, every table whose build query has no partition
  filter gets a **`BLOCKER:`** note, because the PDT build would fail. The note lists the
  options: bake in a partition filter that matching queries also carry (the table then
  only serves those queries), relax the option on the base table, or validate an
  incremental build on a dev branch.

### The workload being analyzed

Looker logs every user query run in System Activity `history`. For each run,
`history.result_source` is `query` (Looker ran SQL on your database, a "DB run") or
`cache` (served from Looker's cache).

```text
total_runs           = db_runs + cache_runs
coverage % (runs)    = covered DB runs    / all DB runs    in the window × 100
coverage % (runtime) = covered DB runtime / all DB runtime in the window × 100
```

Coverage is **strict** by default: it follows the documented matching rules.

- **Timezone.** Each query's `query.query_timezone` is part of its filter variant (empty
  means the connection default, `user_timezone` means each user's own timezone). A table
  with time dimensions or a baked time filter gets one `timezone` (the dominant one, by
  DB runtime, among the queries it could serve) and only covers queries in that
  timezone. The timezone only has to match for queries with time dimensions or time
  filters ("Time zone factors"): time-free queries, and tables without time fields,
  match any timezone. Time-bearing `user_timezone` queries are never covered by a
  time-bearing table: Looker needs one table per user timezone. Uncovered shapes say
  when a timezone (or an access filter) is the only reason they aren't served.
- **Exact match.** Exact-match queries (count distinct, fan-out, raw-SQL numbers) need
  the same dimensions, the same measures (queried measures plus building blocks) and the
  same filters as the table, including the values of parameters that no selected field
  reads (they are baked into the table's `filters`).
- **Access filters.** On explores with `access_filter`s, exact-match tables can't carry
  the per-user values (unless the queries already group by every access-filter field),
  so they are flagged `access_filter` and left out of the strict total.

`summary.optimistic_*` is an upper bound: it also counts exact-match queries that use a
subset of a table's measures or other values of unread parameters, plus access-filter
tables. Each table reports `coverage` (strict), `superset_coverage` (optimistic), and
`match_confidence`: `high`, or `needs_dev_check` with `confidence_reasons`
(`multi_timezone`, `ignored_parameter`, `exact_measure_subset`, `access_filter`).
`multi_timezone` means time-bearing queries in other timezones are *not* counted for
this table (strict coverage already excludes them); confirm the table's `timezone` and
decide whether the other timezones deserve their own copy. Per-timezone copies are named
with a `__tz_<zone>` suffix.

Only DB runs can benefit from aggregate tables. By default `ingest` excludes runs whose
`history.source` is `regenerator` (PDT builds), `suggest` (filter suggestions),
`__lookml_test__` or `sqlrunner`. Change this with `ingest.exclude_sources`. Use
`ingest.db_result_sources` to choose which result sources count as DB runs.

---

## Commands

### version

```text
aggplan version
```

Prints the aggplan version. Makes no Looker calls.

### triage

```text
aggplan triage [-c PATH] [-m MODEL] [--profile P] [--port N] [--out-dir DIR]
               [--days 30] [--top 20] [--include-system-activity] [--json]
```

Ranks explores by the **database time** they cause, to pick what to plan (no `-e`
needed; `-m` restricts to one model). Without `-m`, the `system__activity` model (queries
about System Activity itself, including aggplan's own) is excluded unless you pass
`--include-system-activity`. It runs 3 System Activity queries over the window, with the
same `ingest.exclude_sources` filter as `ingest`:

1. Runs and runtime grouped by `query.model`, `query.view`, `history.result_source`.
   DB runs/runtime are rows whose result source is in `ingest.db_result_sources`;
   cache-hit % = `cache` runs / total runs.
2. `user.count`, `dashboard.count` and `look.count` grouped by explore only. These are
   count-distinct measures, so they come from their own query instead of being summed
   across result sources.
3. DB runs and runtime grouped by explore, `history.dashboard_id` and `dashboard.title`
   (DB result sources only), for the top 3 dashboards per explore.

Per explore it reports `db_runs`, `db_runtime_s`, `avg_db_runtime_s`, `total_runs`,
`cache_hit_pct`, `distinct_users`, `dashboards`, `looks`, `top_dashboards` and a
`next_command` (`aggplan run -m <model> -e <explore> ...`). Each query returns at most
50,000 rows; queries that hit that limit are listed in `truncated`.

**Looker calls:** 3 System Activity queries, no warehouse queries. **Writes:**
`<out_dir>/triage.json` (`sa_queries`, `warehouse_queries: 0`, window, `explores`) and
`<out_dir>/triage.md`.

```bash
aggplan triage --profile <profile> --port 443 --days 30 --json
```

### doctor

```text
aggplan doctor [-c PATH] [-m MODEL] [-e EXPLORE] [--profile P] [--port N] [--json]
```

Checks, in order, and stops at the first fatal failure:

1. `looker-cli` is installed (`looker-cli version`, run locally).
2. Auth works (`api session session`).
3. System Activity is readable and has every field aggplan needs
   (`lookml_model_explore system__activity history`).
4. The target explore exists (`lookml_model_explore <model> <explore>`). This check
   is skipped if no model/explore is given.

Options: [common options](#common-options) except `--out-dir`.

**Looker calls:** up to 3 API calls. No System Activity or warehouse queries.
**Artifacts:** none. **Exit:** `4` if any failed check is a permission error, otherwise `3` if any check fails.

```bash
aggplan doctor --profile <profile> --port 443 -m my_model -e my_explore
```

### ingest

```text
aggplan ingest [-c PATH] [-m MODEL] [-e EXPLORE] [--profile P] [--port N] [--out-dir DIR]
               [--from-file FILE] [--days N] [--chunk-days N] [--column-map canonical=Header ...] [--json]
```

Loads the explore's query history and normalizes it to one row per distinct query,
with total runs, DB runs and DB runtime.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `--from-file` | path | – | Read a CSV/JSON history export instead of calling Looker. |
| `--days` | int | `90` (`ingest.days`) | History window, ending today (inclusive). |
| `--chunk-days` | int | `7` (`ingest.chunk_days`) | Days per System Activity request. |
| `--column-map` | str, repeatable | – | For `--from-file`: map a canonical column to your header, e.g. `--column-map runs="History Query Run Count"`. Canonical names: `query_id`, `fields`, `filters`, `pivots`, `dynamic_fields`, `timezone`, `result_source`, `runs`, `total_runtime`, and for attribution `dashboard_id`, `dashboard_title`, `look_id`, `look_title`, `source`. |

Plus [common options](#common-options).

**Looker calls (API mode):** `ceil(days / chunk_days)` `run_inline_query` calls on
`system__activity/history`, filtered to `query.model = <model>`, `query.view =
<explore>`, the chunk's `history.created_date` range, and `history.source` not in
`ingest.exclude_sources`. Up to `ingest.concurrency` requests run in parallel. Each
returns at most `ingest.chunk_row_limit` rows, pre-aggregated by query id (and result
source). A chunk that hits the limit is listed in `truncated_chunks`. If that happens,
lower `--chunk-days`. Then a second System Activity query per chunk (same date ranges and
concurrency) records where each query ran from: `query.id`,
`history.dashboard_id`, `dashboard.title`, `history.look_id`, `look.title`,
`history.source`, `history.result_source` with `history.query_run_count` and
`history.total_runtime`. Chunk rows are concatenated and summed per query id × source
into `sources.parquet` (DB runs only count rows whose result source is in
`ingest.db_result_sources`). A chunk that hits `chunk_row_limit` is listed in
`ingest_meta.json` under `sources.truncated_chunks`, and the plan's `attribution_note`
says so (affected queries count as `unattributed`). If the query fails, ingest continues
without attribution. No warehouse queries.

With `--from-file`: no Looker calls. If the file has dashboard / look / source columns
(for example `History Dashboard ID`, `Dashboard Title`, `History Look ID`, `Look Title`,
`History Source`) and query ids, `sources.parquet` is built from it; otherwise plans have
no attribution and say so (`attribution_note`).

**Writes:** `queries.parquet`, `ingest_meta.json` (with `sa_queries` and `sources`),
`sources.parquet` (when source data exists; a stale one is removed).

```bash
aggplan ingest --profile <profile> --port 443 -m my_model -e my_explore --days 30
aggplan ingest -m my_model -e my_explore --from-file history.csv
```

### enrich

```text
aggplan enrich [-c PATH] [-m MODEL] [-e EXPLORE] [--profile P] [--port N] [--out-dir DIR]
               [--from-file FILE] [--probe-cardinality | --no-probe-cardinality]
               [--no-warehouse-metadata] [--max-scan-gb GB] [--sizing-window-days N]
               [--price-only] [--json]
```

Fetches the explore's LookML metadata (fields, types, SQL, joins, dialect, required
fields). On BigQuery it also reads the base table's partition metadata. Optionally it
measures field cardinality.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `--from-file` | path | – | Read a saved `lookml_model_explore` JSON instead of calling Looker. Skips warehouse metadata (a previous `warehouse_meta.json` is reused). |
| `--probe-cardinality` / `--no-probe-cardinality` | flag | off | Distinct-value count per candidate dimension: `COUNT(*)` over Looker's GROUP BY SQL, run through SQL Runner. **Runs warehouse queries.** Needs `ingest` first and live Looker access (not compatible with `--from-file`). If `analyze` has already run, the probe reuses its `max_time_grain` / `min_runs_any`. |
| `--no-warehouse-metadata` | flag | off | Skip BigQuery partition and cluster metadata (`warehouse.metadata: false`). |
| `--max-scan-gb` | float | `1000` (`warehouse.max_scan_gb`) | Probe scan budget, [priced by dry run first](#sizing-cost-guard). `0` = unlimited. |
| `--sizing-window-days` | int | – (`warehouse.sizing_window_days`) | [Sample](#sampling---sizing-window-days) the latest N days of partitions. Plain-dimension cardinalities become window lower bounds. |
| `--price-only` | flag | off | With `--probe-cardinality`: price the probe by dry run and exit without running it. Output: `price_only`, `queries`, `planned_gb`, `unpriced_queries`. |

Plus [common options](#common-options).

**Looker calls:** 1 `lookml_model_explore` (0 with `--from-file`). On BigQuery, also 3
`INFORMATION_SCHEMA` metadata queries ([partition awareness](#partition-awareness-bigquery)).
With `--probe-cardinality`: `D` sizing queries, plus 1 base row count unless BigQuery
metadata supplied it. Here `D` is the
distinct dimensions and filter fields used by eligible shapes, plus each used
dimension group at `max_time_grain` (time fields are counted once per
group:timeframe). The base row count comes from BigQuery metadata when available.
Otherwise it is a COUNT on the base view's primary key, which is skipped if there is
no primary key. The whole probe is one priced batch: if it exceeds `--max-scan-gb`,
nothing runs and the command exits `2`. Probe failures are recorded and don't stop the
run. Sizing queries neutralize `always_filter` defaults (see
[Sizing and `always_filter`](#what-talks-to-looker)).

**Writes:** `explore_meta.json`; on BigQuery, `warehouse_meta.json`; with probe,
`cardinality.json`. JSON output adds `warehouse` (summary), and with the probe
`scan_gb` / `unpriced_queries`. **Reads (probe):** `queries.parquet`.

> [!TIP]
> The base row count enables the `min_reduction_factor` row cap for wide tables,
> and cardinalities let `propose` size wide tables and skip high-cardinality filters.

```bash
aggplan enrich --profile <profile> --port 443 -m my_model -e my_explore --probe-cardinality --price-only
aggplan enrich --profile <profile> --port 443 -m my_model -e my_explore --probe-cardinality
```

### analyze

```text
aggplan analyze [-c PATH] [-m MODEL] [-e EXPLORE] [--out-dir DIR]
                [--min-runs-any N] [--max-time-grain GRAIN] [--json]
```

Groups queries into **shapes** (same dimensions, measures and filter fields) with
filter-value **variants**. It classifies each shape's measures as `rollup`, `exact`
or `ineligible` (see the
[matching rules](../src/aggplan/skills/looker-aggregate-awareness/references/aggregate-awareness-rules.md)),
excludes ineligible queries with a reason, and clusters shapes into domains.
Weighting uses DB runtime when history has runtime, otherwise DB runs. Parameters and
templated filters that no field in a query reads (for example a dashboard-wide
`drill_by` parameter) are dropped rather than excluding the query
(`analyze.ignore_unused_parameters`).

| Option | Type | Default | Meaning |
|---|---|---|---|
| `--min-runs-any` | int | `5` (`thresholds.min_runs_any`) | Minimum DB runs for a shape to be considered. |
| `--max-time-grain` | str | `date` (`thresholds.max_time_grain`) | Coarsest timeframe a wide table stores. Shapes that need a finer grain are excluded. |

Plus `-c`, `-m`, `-e`, `--out-dir`, `--json`.

**Looker calls:** none. **Reads:** `queries.parquet`, `explore_meta.json`.
**Writes:** `shapes.parquet`, `excluded.parquet`, `domains.json`. **Exit:** `5` if no
eligible shapes.

> [!NOTE]
> `analyze` saves the `max_time_grain` and `min_runs_any` it used in `domains.json`
> (`analyze_settings`). `propose`, `estimate` and `enrich --probe-cardinality` reuse
> those values, so a CLI-only override carries over to the later stages.

```bash
aggplan analyze -m my_model -e my_explore --min-runs-any 3
```

### propose

```text
aggplan propose [-c PATH] [-m MODEL] [-e EXPLORE] [--out-dir DIR] [--min-runs-scoped N]
                [--max-tables N] [--max-dims-wide N] [--max-rows-wide N] [--target-coverage PCT] [--json]
```

Builds **wide** candidates (per domain, as many dimensions as fit under the dims and
rows caps) and **scoped** candidates (one popular shape plus its filters, for
exact-match measures and high-traffic patterns). It then greedily selects tables by
marginal **strict** covered weight until `max_tables` or `target_coverage` is reached
(tables left out of the strict total, `access_filter`, rank after the others). Writes
`agg_plan.json`, `agg_plan.md` and `agg_plan.csv`.

- **Scoped qualification:** a filter variant qualifies when its DB runs are at least
  `max(min_runs_scoped, ceil(db_runs × min_scoped_pct / 100))`, **or** its DB runtime
  is at least `min_scoped_runtime_pct` % of total DB runtime. The runtime rule lets rare
  but slow queries (for example count-distinct KPI tiles) qualify.
- **Required fields** (`always_filter`, `conditionally_filter`, access filters) are added
  as dimensions in wide and rollup scoped tables. Exact-match scoped tables mirror the
  query instead: `always_filter`/`conditionally_filter` values arrive in the query's own
  filters, so they are baked in as filters. Access filters can't be handled that way,
  because their values are per user: on explores with access filters, exact-match tables
  are marked `needs_dev_check` (`access_filter`) and excluded from strict coverage.
- **Timezones:** a time-bearing table gets the dominant timezone of the queries it could
  serve. A copy for another timezone is added as a candidate when that timezone's
  queries alone pass the scoped qualification; it is selected only if its marginal gain
  wins within `max_tables`.
- **Diminishing returns:** each table reports `runs_per_day` (marginal DB runs per day
  of the window), `avg_db_runtime_s` and the cumulative strict coverage
  (`cumulative_db_runtime_pct`, `cumulative_db_runs_pct`), shown as a **Coverage curve**
  in `agg_plan.md`. Tables below `thresholds.min_runs_per_day` (0.5) are flagged
  `low_usage` with a note: consider skipping them or a rarely firing datagroup.
- **Who it serves:** with source data from `ingest`, each table lists `serves`: the top
  `thresholds.max_serves` (5) dashboards, looks or other sources (`explore`, `api`,
  `other`) of its covered queries, with strict covered and marginal DB runs/runtime and
  the number of query ids (≈ tiles). Each variant's runs are split over the sources of
  its query ids in proportion to their DB runs (runtime by DB runtime), so the parts add
  up to the table's coverage. Variants without source data count as `unattributed`.
  Sources with no attributed DB runs (only cache hits) are left out. LookML dashboards
  (string ids `model::name`, which System Activity's `dashboard.title` doesn't join) get
  kind `lookml_dashboard` and the title `model::name (LookML dashboard)`; other dashboards
  without a title show as `Dashboard <id> (untitled or deleted)`.
  `why` is a one-sentence summary for stakeholders (sources, runs/day, average runtime,
  bytes per run before → after). **Dashboards affected** in `agg_plan.md`
  (`dashboards_affected` in JSON) sums the tables' marginal coverage per dashboard, so
  nothing is counted twice.
- **Size column:** after `estimate` on BigQuery, `agg_plan.md` shows `bytes/run before →
  table size`. Otherwise it shows `reduction_factor` relabelled as "rows vs full base
  table (not a speed-up)".
- **Naming:** wide tables are named `{explore}__{domain}__{grain}__wide`. Scoped tables
  are named after their main measure: `{explore}__{domain}__{grain}__scoped_{measure}`.
  `{domain}` is omitted when it equals the explore, `{grain}` is `none` without a time
  dimension, and names longer than 64 characters are truncated with a short hash.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `--min-runs-scoped` | int | `50` | Minimum DB runs for a scoped table (see scoped qualification above). |
| `--max-tables` | int | `10` | Maximum tables in the plan. |
| `--max-dims-wide` | int | `15` | Maximum dimensions in a wide table. |
| `--max-rows-wide` | int | `5000000` | Absolute row cap for a wide table. It is tightened to `base_rows / min_reduction_factor` when base rows are known. |
| `--target-coverage` | float | `80.0` | Stop selecting once this % of DB weight (runtime, or runs) is covered. |
| `--build-frequency` | str | `daily` | Rebuild frequency for the cost model (see [Cost / benefit](#cost--benefit)). Not persisted: set `warehouse.build_frequency` in `aggplan.yaml` to keep it. |

Plus `-c`, `-m`, `-e`, `--out-dir`, `--json`.

**Looker calls:** none. **Reads:** `queries.parquet`, `explore_meta.json`,
`shapes.parquet`, `excluded.parquet`, `domains.json`, and `cardinality.json` /
`estimates.json` if present. Uses `analyze_settings` from `domains.json`, and
`warehouse_meta.json` (if present) for the base row count, `Plan.warehouse` and
per-table `materialization` (see [partition awareness](#partition-awareness-bigquery)).
**Writes:** `agg_plan.json`, `agg_plan.md`, `agg_plan.csv`.

```bash
aggplan propose -m my_model -e my_explore --max-tables 6
```

### estimate

```text
aggplan estimate [-c PATH] [-m MODEL] [-e EXPLORE] [--profile P] [--port N] [--out-dir DIR]
                 [--max-candidates N] [--max-queries N] [--max-scan-gb GB]
                 [--sizing-window-days N] [--price-only] [--build-frequency F] --yes [--json]
```

Measures real row counts for planned tables in the warehouse, then re-proposes. It
works in rounds (at most 12):

1. Count every planned table not yet counted.
2. **Trim:** if a wide table exceeds the row cap, exclude its highest-cardinality
   non-time dimension for that domain. Missing cardinalities are probed first.
3. **Grow:** size-check up to 10 dimension sets per round that `propose` rejected
   only because the cardinality-product upper bound exceeded the cap
   (`pending_size_checks`).

It stops when nothing changes or the budget is spent, then counts any uncounted
tables in the final plan. Finally it builds the **cost model** with free BigQuery dry
runs (`connection_cost_estimate`, no data scanned), capped at `warehouse.max_dry_runs`
(200): the full build SQL of every planned table (dimensions + measures + filters, no
COUNT wrapper), then one representative query per shape (its heaviest filter variant,
with its timezone), heaviest shapes first. Results go to `cost.json`; `propose` folds
them into each table's `cost` (see [Cost / benefit](#cost--benefit)). Without dry-run
support (non-BigQuery, or the dry runs fail) the cost fields stay null with a note.
Every count neutralizes the explore's `always_filter` /
`conditionally_filter` defaults and keeps each table's own filters (see
[Sizing and `always_filter`](#what-talks-to-looker)). Each batch is
[priced before it runs](#sizing-cost-guard).

| Option | Type | Default | Meaning |
|---|---|---|---|
| `--yes` | flag | off | **Required** (unless `--price-only`). Confirms you agree to run warehouse queries. Without it the command exits `2`. |
| `--price-only` | flag | off | Price the first batch (counting the current plan) by dry run and exit without running anything. No `--yes` needed. Output: `price_only`, `queries`, `planned_gb`, `unpriced_queries`, `note` (trim and grow checks may add up to `--max-queries` more). |
| `--max-queries` | int | `60` | Total warehouse COUNT query budget (counting, trimming probes and size checks). |
| `--max-scan-gb` | float | `1000` (`warehouse.max_scan_gb`) | Total GB the sizing queries may scan, priced by dry run first. If a batch would exceed it, nothing in the batch runs, progress is saved and the command exits `2`. `0` = unlimited. |
| `--sizing-window-days` | int | – (`warehouse.sizing_window_days`) | [Sample](#sampling---sizing-window-days) the latest N days, but only for tables that contain the partition dimension_group (scaled, `sampled`). Other tables are counted in full. |
| `--max-candidates` | int | all | Only count the top N planned tables per round. |
| `--build-frequency` | str | `daily` (`warehouse.build_frequency`) | Assumed rebuild frequency for build-cost math: `hourly`, `daily`, `weekly` or `static` (built once). |

Plus [common options](#common-options).

**Looker calls:** at most `--max-queries` warehouse queries (3 API calls each, plus 1
dry-run call when supported). If base rows aren't known yet (from the probe or BigQuery
metadata) and the base view has a primary key, one of them is the base row count.
Zero-dimension tables (1 row by definition) run no query and don't use the budget, so
`queries_used` equals the number of warehouse queries actually run. Failed counts are
recorded under `errors`. **Reads:** analysis artifacts, `warehouse_meta.json`,
`cardinality.json`, `estimates.json`. **Writes:** `estimates.json` (including bytes
and sampled flags per query), `cardinality.json` (if new cardinalities were probed),
`agg_plan.json`, `agg_plan.md`, `agg_plan.csv`.

The JSON result includes `queries_used`, `budget_exhausted`, `scan_gb`,
`unpriced_queries`, `sampled_tables`, `base_rows`, `row_cap_wide`,
`coverage_runtime_pct` (before/after), `trimmed`, `size_checks`, `wide_exclusions`,
`errors`, `dry_runs` and `cost_note` (`--price-only` reports `dry_runs_planned`).

#### Cost / benefit

All figures are bytes (BigQuery on-demand bills bytes; GB = 1024³) over the history
window (`window_days`; for file input `ingest.days` is assumed), attributed to each
table's **marginal** strict coverage so the table figures add up:

```text
bytes_per_run_before = DB-run-weighted dry-run bytes of the representative queries
bytes_per_run_after  = max(est_rows × row width, 10 MB)   # strings 32 B, other columns 8 B;
                                                          # 10 MB = BigQuery minimum per table
query_bytes_avoided  = Σ (before − after) × marginal DB runs
builds_per_window    = hourly 24×days · daily days · weekly days/7 · static 1
build_bytes          = full + (builds − 1) × incremental   # with increment_key
                     = builds × full                        # otherwise (static: 1 × full)
incremental          = full × (increment_offset + 1) × grain days / partition range days
net_bytes            = query_bytes_avoided − build_bytes
payback_runs_per_build = ceil(build_bytes / builds / avoided bytes per run)
```

Compare `payback_runs_per_build` with `runs_per_build` (marginal DB runs per build):
below it, a build pays for itself. Everything is a rough estimate: dry-run bytes of one
variant stand for the whole shape, row widths are guessed, and slot-based (editions)
pricing bills slot time, not bytes. A run served from BigQuery's own 24-hour result
cache bills 0 bytes, so `query_bytes_avoided` is an upper bound when identical queries
repeat (`cost.json` records `cost_unit` and any dry-run `cache_hits`). Tables whose baked
time filters are a closed past range are costed as one build whatever the frequency.
`history.total_runtime` (DB runtime) is Looker-side wall time, an upper bound on
warehouse time.

```bash
aggplan estimate --profile <profile> --port 443 -m my_model -e my_explore --price-only   # quote GB first
aggplan estimate --profile <profile> --port 443 -m my_model -e my_explore --yes
aggplan estimate --profile <profile> --port 443 -m my_model -e my_explore --yes \
  --max-scan-gb 200 --sizing-window-days 30      # large partitioned table
```

### validate

```text
aggplan validate [-c PATH] [-m MODEL] [-e EXPLORE] [--profile P] [--port N] [--out-dir DIR]
                 [--dev | --production] [--per-table N] [--json]
```

Checks that Looker actually picks each planned table, **without running anything on the
warehouse**. For each table it takes up to `--per-table` (3) `example_query_ids` (Looker
generates their SQL: `run_query <id> sql`) and up to `--per-table` representative
queries it serves (their fields, filters, parameter values and timezone, generated with
`run_inline_query` format `sql`). It reads Looker's aggregate-awareness comments in the
generated SQL:

```text
-- use existing <explore>::<aggregate_table> [in <schema.table>]
-- Did not use <explore>::<aggregate_table>; <reason>
```

These formats are what Looker prints today, not a documented contract, so parsing is
best-effort (other lines are ignored). Per query: `PASS` (this table was used), `OTHER`
(another aggregate table was used), `FAIL` (Looker said why it skipped this table) or
`NOT_FOUND` (no comment for it, for example because the table isn't in the LookML yet).
Per table: `FAIL` if any query failed, else `PASS` if any passed, else `OTHER`, else
`NOT_FOUND`, with Looker's reasons. A saved query that no longer exists is recorded as
`ERROR` and skipped.

With `--dev` (default) it switches the API session to the developer's **dev workspace**
(`update_session` `{"workspace_id": "dev"}`) so uncommitted LookML on the user's dev
branch is checked, and switches back to production at the end. The workspace only sticks
when every looker-cli call reuses one token, so `validate --dev` always passes
`--token-file` to looker-cli. If the session still isn't in dev, it validates against
production LookML and says so in `note`. The API user needs the `develop` permission for
dev mode.

> [!IMPORTANT]
> Dev mode evaluates the branch that the **API credentials' user** has checked out. API
> keys often belong to an admin or service user, not the LookML developer. The API user
> must be the developer, or have the branch with the aggregate tables checked out;
> otherwise every table shows `NOT_FOUND`.

Outside Development Mode Looker may only print `-- use existing`; the `-- Did not use …`
reasons are dev-mode comments. In production only `PASS` is conclusive, and `NOT_FOUND`
is expected for tables Looker didn't pick (`note` says so).

**Writes:** `validate.json` (`workspace`, `queries`, `warehouse_queries: 0`, `note`,
`comment_formats`, per-table `verdict`, `counts`, `reasons`, `queries`), the plan's
`validation` field and a **Validation** section in `agg_plan.md`. `propose` keeps the
last validation in the plan. Exits `0` unless Looker errors.

```bash
aggplan validate --profile <profile> --port 443 -m my_model -e my_explore --json
```

### report

```text
aggplan report [-c PATH] [-m MODEL] [-e EXPLORE] [--out-dir DIR] [--formats LIST] [--json]
```

Re-renders `agg_plan.md` and/or `agg_plan.csv` from `agg_plan.json`. `propose` and
`estimate` already write all three files, so you only need `report` to pick specific formats.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `--formats` | str | `json,md,csv` | Comma-separated list. `md` and `csv` are written. `agg_plan.json` is never rewritten here (it is always listed as an output). |

**Looker calls:** none. **Reads:** `agg_plan.json`. **Writes:** `agg_plan.md`, `agg_plan.csv`.

```bash
aggplan report -m my_model -e my_explore --formats md
```

### run

```text
aggplan run [-c PATH] [-m MODEL] [-e EXPLORE] [--profile P] [--port N] [--out-dir DIR]
            [--history-file FILE] [--explore-file FILE] [--days N] [--refresh]
            [--min-runs-scoped N] [--max-tables N] [--target-coverage PCT]
            [--no-warehouse-metadata] [--json]
```

Runs `ingest → enrich → analyze → propose → report`. If `queries.parquet` /
`explore_meta.json` already exist, they are reused unless you pass `--refresh` or the
matching file option. If the cached history came from the API with a different window
than `--days` (or `ingest.days`), `run` re-fetches it automatically and says so on
stderr. `run` never probes cardinality and never runs `estimate`.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `--history-file` | path | – | History CSV/JSON (like `ingest --from-file`). |
| `--explore-file` | path | – | Explore metadata JSON (like `enrich --from-file`). |
| `--days` | int | `90` | History window. |
| `--refresh` | flag | off | Re-fetch history and metadata even if cached. |
| `--min-runs-scoped` | int | `50` | See [propose](#propose). |
| `--max-tables` | int | `10` | See [propose](#propose). |
| `--target-coverage` | float | `80.0` | See [propose](#propose). |
| `--no-warehouse-metadata` | flag | off | Skip BigQuery partition metadata during the enrich step. |

Plus [common options](#common-options). Chunk size and other ingest settings come from
`aggplan.yaml`.

**Looker calls:** those of `ingest` + `enrich` (without probe, but with the 3
BigQuery metadata queries) when not cached; otherwise none. **Writes:** all artifacts
except `cardinality.json` and `estimates.json`.
**Exit:** `5` if no eligible shapes. `agg_plan.json`/`.md`/`.csv` are still written,
with the summary, the excluded reasons and a **Nearest misses** list (the largest
shapes below `min_runs_any`, with the `min_runs_any` value that would admit each).

```bash
aggplan run --profile <profile> --port 443 -m my_model -e my_explore --days 90
aggplan run -m my_model -e my_explore --history-file history.csv --explore-file explore.json
```

### schema

```text
aggplan schema
```

Prints the JSON Schema of `agg_plan.json` (`schema_version` 1). See also the
[output schema reference](../src/aggplan/skills/looker-aggregate-awareness/references/output-schema.md).
Makes no Looker calls.

### skill install

```text
aggplan skill install [--dest DIR] [--force | --no-force]
```

Copies the bundled `looker-aggregate-awareness` agent skill into
`<dest>/looker-aggregate-awareness`.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `--dest` | path | `./skills` | Your agent's skills directory. Pass your own agent's directory. |
| `--force` / `--no-force` | flag | off | Overwrite an existing copy. Without it, an existing target exits `2`. |

```bash
aggplan skill install --dest <your agent's skills dir>
```

---

## Configuration reference

Put an `aggplan.yaml` in the directory you run aggplan from, or pass `-c PATH`. All
keys are optional. Start from [`aggplan.example.yaml`](../aggplan.example.yaml).
Precedence: **CLI flag > `aggplan.yaml` > default**.

### Top level

| Key | Default | Meaning |
|---|---|---|
| `model` | – | LookML model (`-m`). |
| `explore` | – | Explore name (`-e`). |
| `out_dir` | `./aggplan_out` | Artifacts root (`--out-dir`). |

### `looker`

| Key | Default | Meaning |
|---|---|---|
| `looker.profile` | – | `looker-cli` profile (`--profile`). |
| `looker.port` | – | API port, as a string, e.g. `"443"` (`--port`). |
| `looker.binary` | `looker-cli` | Name or path of the looker-cli binary. |
| `looker.timeout` | `120` | Seconds, passed as `looker-cli --timeout`. The subprocess is killed after `timeout + 30`. |
| `looker.token_file` | `false` | Pass `--token-file` to looker-cli. |

### `ingest`

| Key | Default | Meaning |
|---|---|---|
| `ingest.days` | `90` | History window in days (`--days`). |
| `ingest.chunk_days` | `7` | Days per System Activity request (`--chunk-days`). |
| `ingest.chunk_row_limit` | `500000` | Row limit per request. Chunks that reach it are reported as truncated. |
| `ingest.concurrency` | `4` | Parallel chunk requests (looker-cli subprocesses). |
| `ingest.parallel_threshold_rows` | `1000000` | Above this many raw rows, normalization uses a process pool. |
| `ingest.max_workers` | `8` | Process-pool size for normalization. |
| `ingest.exclude_sources` | `[regenerator, suggest, __lookml_test__, sqlrunner]` | `history.source` values excluded as non-user workload. |
| `ingest.db_result_sources` | `[query]` | `history.result_source` values that count as a database run. |
| `ingest.column_map` | `{}` | `canonical: "Header"` overrides for `--from-file` (`--column-map`). |

Performance notes:
- Chunks are fetched in a bounded thread pool (`concurrency`). With 4 workers, a 13-chunk
  ingest takes about a third of the sequential time.
- Normalization is vectorized. Each distinct fields/filters string is parsed once.
- Inputs above `parallel_threshold_rows` (for example, a large `--from-file` import) are
  normalized in a process pool. If the pool can't start, aggplan falls back to sequential.
  Library callers that use the pool need the standard `if __name__ == "__main__":` guard.

### `thresholds`

| Key | Default | Used by | Meaning |
|---|---|---|---|
| `thresholds.min_runs_any` | `5` | analyze | Minimum DB runs for a shape to be eligible. |
| `thresholds.min_runs_scoped` | `50` | propose | Minimum DB runs for a scoped table. |
| `thresholds.min_scoped_pct` | `1.0` | propose | Scoped tables also need this % of total DB runs (the larger minimum wins). |
| `thresholds.min_scoped_runtime_pct` | `1.0` | propose | Alternative qualifier: a filter variant also qualifies for a scoped table if its DB runtime is at least this % of total DB runtime. This applies only when history has runtime; `0` disables it. |
| `thresholds.max_dims_wide` | `15` | analyze, propose | Maximum dimensions in a wide table. |
| `thresholds.max_rows_wide` | `5000000` | propose, estimate | Absolute wide-table row cap. |
| `thresholds.min_reduction_factor` | `10.0` | propose, estimate | A table must be at least this many times smaller than the base table. This caps wide tables at `base_rows / factor` and flags scoped tables below it. Needs base rows from the probe or `estimate`. |
| `thresholds.max_time_grain` | `date` | analyze, enrich probe, propose | Coarsest timeframe stored in wide tables. |
| `thresholds.max_tables` | `10` | propose | Maximum tables in the plan. |
| `thresholds.target_coverage` | `80.0` | propose | Stop when this % of DB weight (runtime if available, else runs) is covered. |
| `thresholds.max_filter_dim_cardinality` | `1000` | propose | Shapes that filter on a non-time field with more distinct values than this are kept out of wide tables, and their filter variants aren't merged into one scoped table. Needs cardinalities. |
| `thresholds.top_shapes` | `5000` | analyze | Keep only the top N shapes by weight. The rest are excluded as `beyond_top_shapes`. |
| `thresholds.max_serves` | `5` | propose | Dashboards / looks / sources listed per table in `serves`. |
| `thresholds.min_runs_per_day` | `0.5` | propose | Tables adding fewer marginal DB runs per day of the window are flagged `low_usage` (note + coverage curve). Needs a known window (API ingest). |

### `analyze`

| Key | Default | Meaning |
|---|---|---|
| `analyze.include_dimension_only` | `false` | Include queries with no measures. |
| `analyze.ignore_unused_parameters` | `true` | Drop parameter and templated-filter values that no field in the query reads (for example a dashboard-wide parameter). When `false`, such queries are excluded instead. |
| `analyze.exclude_fields_regex` | `[]` | Regexes. Queries that select or filter on a matching field are excluded (`excluded_by_regex`). |
| `analyze.domain_overrides` | `{}` | `view: domain label` overrides for domain naming. |
| `analyze.louvain_seed` | `42` | Seed for domain clustering (keeps output deterministic). |
| `analyze.approximate_measures` | `[]` | Measures that have (or will have) `allow_approximate_optimization: yes`. They are treated as roll-up on HLL dialects. |
| `analyze.hll_dialects` | `[bigquery_standard_sql, snowflake, redshift, presto, trino, databricks, spark3, starburst, athena]` | Dialects where approximate (HLL) optimization applies. |

### `warehouse`

See [partition awareness](#partition-awareness-bigquery), the
[sizing cost guard](#sizing-cost-guard) and [sampling](#sampling---sizing-window-days).

| Key | Default | Used by | Meaning |
|---|---|---|---|
| `warehouse.metadata` | `true` | enrich, run | BigQuery only: read the base table's partition and cluster metadata (3 `INFORMATION_SCHEMA` queries via SQL Runner). Flag: `--no-warehouse-metadata`. |
| `warehouse.partition_field` | – | enrich | Override the LookML field mapped to the partition column, e.g. `events.event_date`. |
| `warehouse.max_scan_gb` | `1000.0` | probe, estimate | Total GB the sizing queries may scan, priced before running. `0` = unlimited. Flag: `--max-scan-gb`. |
| `warehouse.sizing_window_days` | – | probe, estimate | Size using only the latest N days of partitions. `estimate` samples only tables containing the partition dimension_group (scaled, `est_rows_source: "sampled"`) and counts others in full. The probe windows every query (plain-dimension cardinalities are lower bounds). Flag: `--sizing-window-days`. |
| `warehouse.partition_min_gb` | `1.0` | propose | Suggest `partition_keys` / `cluster_keys` only when estimated bytes per partition reach this many GB (see [Partition awareness](#partition-awareness-bigquery)). Replaces `partition_min_rows`. |
| `warehouse.late_arrival_days` | `3` | propose | Days data can arrive late; `increment_offset = ceil(days / grain days)`. |
| `warehouse.increment_offset` | – | propose | Explicit `increment_offset` (in increment units); overrides `late_arrival_days`. |
| `warehouse.build_frequency` | `daily` | propose, estimate | Rebuild frequency for the cost model: `hourly`, `daily`, `weekly`, `static`. Flag: `--build-frequency`. |
| `warehouse.max_dry_runs` | `200` | estimate | Cap on free cost-model dry runs (table builds first, then shapes by DB runtime). |

Example:

```yaml
model: my_model
explore: my_explore
looker:
  profile: "<your-profile>"
  port: "443"
ingest:
  days: 60
  exclude_sources: [regenerator, suggest, __lookml_test__, sqlrunner]
thresholds:
  max_tables: 6
  max_time_grain: date
analyze:
  approximate_measures: [users.count_distinct_users]
warehouse:
  max_scan_gb: 200
  sizing_window_days: 30
```
