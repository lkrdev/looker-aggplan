# aggplan CLI reference

This page covers every command, option, artifact and configuration key. For an
overview and a quick start, see the [README](../README.md).

- [Global behavior](#global-behavior)
- [Commands](#commands): [version](#version) · [doctor](#doctor) · [ingest](#ingest) ·
  [enrich](#enrich) · [analyze](#analyze) · [propose](#propose) · [estimate](#estimate) ·
  [report](#report) · [run](#run) · [schema](#schema) · [skill install](#skill-install)
- [Configuration reference](#configuration-reference)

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
| `2` | Config or usage error | Missing `--model`/`--explore`, unreadable file, missing artifact from an earlier stage, `estimate` without `--yes`, `skill install` target already exists |
| `3` | looker-cli / Looker error | `looker-cli` not on `PATH`, auth failure, network/timeout, explore not found, a failed `doctor` check that isn't a permission error |
| `4` | Permission denied | API user lacks `see_system_activity`, model access or `use_sql_runner` (including a `doctor` check failing on permissions) |
| `5` | No eligible query shapes | `analyze`/`run` found nothing to recommend (lower `min_runs_any`, widen `--days`) |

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
├── ingest_meta.json     # ingest:  mode, window, chunks, truncated chunks, totals
├── explore_meta.json    # enrich:  raw lookml_model_explore response
├── cardinality.json     # enrich --probe-cardinality / estimate: distinct counts, base rows
├── shapes.parquet       # analyze: eligible query shapes and their filter variants
├── excluded.parquet     # analyze: excluded queries and the reason
├── domains.json         # analyze: domains, weight (runtime or runs), analyze_settings
├── estimates.json       # estimate: real row counts, errors, base rows, wide exclusions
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

- **Looker API only:** `session`, `lookml_model_explore`. No SQL runs.
- **System Activity:** `run_inline_query` on model `system__activity`, explore
  `history`. This runs on Looker's internal database, not your warehouse.
- **Warehouse:** a *size measurement* is `run_inline_query` (format `sql`, which only
  generates SQL), then `create_sql_query` + `run_sql_query` of
  `SELECT COUNT(*) AS row_count FROM (<generated SQL>) AS aggplan_sizing`. That's 3 API
  calls and **1 warehouse query**. Only `enrich --probe-cardinality` and
  `estimate --yes` do this. Tables with no dimensions are 1 row by definition, so no
  query runs for them.

| Command | Looker API calls | System Activity queries | Warehouse queries |
|---|---|---|---|
| `doctor` | ≤ 3: `session` and 2 × `lookml_model_explore` (plus a local `looker-cli version`) | 0 | 0 |
| `ingest` | `ceil(days / chunk_days)` | `ceil(days / chunk_days)` (default 90 / 7 → 13) | 0 |
| `enrich` | 1 `lookml_model_explore` | 0 | 0 |
| `enrich --probe-cardinality` | 1 + 3 × warehouse queries | 0 | `1 + D` (see [enrich](#enrich)) |
| `estimate --yes` | 3 × warehouse queries | 0 | ≤ `--max-queries` (default 60), including the base row count if not already known |
| `analyze`, `propose`, `report`, `schema` | 0 | 0 | 0 |

**Worked example** (the bundled [`gaming` / `events` run](references/examples/gaming_events/README.md),
90 days, 7-day chunks): `ingest` = 13 System Activity queries. The probe measured 11
fields + 1 base row count = 12 warehouse queries (37 API calls). `estimate` used 13
warehouse queries (39 API calls).

**Sizing and `always_filter`:** every sizing query (probe, base row count and
`estimate`) replaces the explore's `always_filter` / `conditionally_filter` defaults
(for example "last 7 days") with match-all filters: `NOT NULL` for date, time and number
fields, `Yes,No` for yesno fields, and `-NULL` otherwise. That way the counts cover all
the data an aggregate table would hold. A table's own filters still apply on top.
Access filters are left alone (Looker enforces them per user).

### The workload being analyzed

Looker logs every user query run in System Activity `history`. For each run,
`history.result_source` is `query` (Looker ran SQL on your database, a "DB run") or
`cache` (served from Looker's cache).

```text
total_runs           = db_runs + cache_runs
coverage % (runs)    = covered DB runs    / all DB runs    in the window × 100
coverage % (runtime) = covered DB runtime / all DB runtime in the window × 100
```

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
| `--column-map` | str, repeatable | – | For `--from-file`: map a canonical column to your header, e.g. `--column-map runs="History Query Run Count"`. Canonical names: `query_id`, `fields`, `filters`, `pivots`, `dynamic_fields`, `timezone`, `result_source`, `runs`, `total_runtime`. |

Plus [common options](#common-options).

**Looker calls (API mode):** `ceil(days / chunk_days)` `run_inline_query` calls on
`system__activity/history`, filtered to `query.model = <model>`, `query.view =
<explore>`, the chunk's `history.created_date` range, and `history.source` not in
`ingest.exclude_sources`. Up to `ingest.concurrency` requests run in parallel. Each
returns at most `ingest.chunk_row_limit` rows, pre-aggregated by query id (and result
source). A chunk that hits the limit is listed in `truncated_chunks`. If that happens,
lower `--chunk-days`. No warehouse queries. With `--from-file`: no Looker calls.

**Writes:** `queries.parquet`, `ingest_meta.json`.

```bash
aggplan ingest --profile <profile> --port 443 -m my_model -e my_explore --days 30
aggplan ingest -m my_model -e my_explore --from-file history.csv
```

### enrich

```text
aggplan enrich [-c PATH] [-m MODEL] [-e EXPLORE] [--profile P] [--port N] [--out-dir DIR]
               [--from-file FILE] [--probe-cardinality | --no-probe-cardinality] [--json]
```

Fetches the explore's LookML metadata (fields, types, SQL, joins, dialect, required
fields) and optionally measures field cardinality.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `--from-file` | path | – | Read a saved `lookml_model_explore` JSON instead of calling Looker. |
| `--probe-cardinality` / `--no-probe-cardinality` | flag | off | Distinct-value count per candidate dimension: `COUNT(*)` over Looker's GROUP BY SQL, run through SQL Runner. Also counts the base table rows. **Runs warehouse queries.** Needs `ingest` first and live Looker access (not compatible with `--from-file`). If `analyze` has already run, the probe reuses its `max_time_grain` / `min_runs_any`. |

Plus [common options](#common-options).

**Looker calls:** 1 `lookml_model_explore` (0 with `--from-file`). With
`--probe-cardinality`: `1 + D` warehouse queries (3 API calls each). Here `D` is the
distinct dimensions and filter fields used by eligible shapes, plus each used
dimension group at `max_time_grain` (time fields are counted once per
group:timeframe). The `+1` is the base view's row count via its primary key, which is
skipped if the base view has no primary key. Probe failures are recorded and don't
stop the run. Sizing queries neutralize `always_filter` defaults (see
[Sizing and `always_filter`](#what-talks-to-looker)).

**Writes:** `explore_meta.json`; with probe, `cardinality.json`. **Reads (probe):**
`queries.parquet`.

> [!TIP]
> The base row count enables the `min_reduction_factor` row cap for wide tables,
> and cardinalities let `propose` size wide tables and skip high-cardinality filters.

```bash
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
marginal covered weight until `max_tables` or `target_coverage` is reached. Writes
`agg_plan.json`, `agg_plan.md` and `agg_plan.csv`.

- **Scoped qualification:** a filter variant qualifies when its DB runs are at least
  `max(min_runs_scoped, ceil(db_runs × min_scoped_pct / 100))`, **or** its DB runtime
  is at least `min_scoped_runtime_pct` % of total DB runtime. The runtime rule lets rare
  but slow queries (for example count-distinct KPI tiles) qualify.
- **Required fields** (`always_filter`, `conditionally_filter`, access filters) are added
  as dimensions in wide tables. In exact-match scoped tables they are baked in as filters.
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

Plus `-c`, `-m`, `-e`, `--out-dir`, `--json`.

**Looker calls:** none. **Reads:** `queries.parquet`, `explore_meta.json`,
`shapes.parquet`, `excluded.parquet`, `domains.json`, and `cardinality.json` /
`estimates.json` if present. Uses `analyze_settings` from `domains.json`.
**Writes:** `agg_plan.json`, `agg_plan.md`, `agg_plan.csv`.

```bash
aggplan propose -m my_model -e my_explore --max-tables 6
```

### estimate

```text
aggplan estimate [-c PATH] [-m MODEL] [-e EXPLORE] [--profile P] [--port N] [--out-dir DIR]
                 [--max-candidates N] [--max-queries N] --yes [--json]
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
tables in the final plan. Every count neutralizes the explore's `always_filter` /
`conditionally_filter` defaults and keeps each table's own filters (see
[Sizing and `always_filter`](#what-talks-to-looker)).

| Option | Type | Default | Meaning |
|---|---|---|---|
| `--yes` | flag | off | **Required.** Confirms you agree to run warehouse queries. Without it the command exits `2`. |
| `--max-queries` | int | `60` | Total warehouse COUNT query budget (counting, trimming probes and size checks). |
| `--max-candidates` | int | all | Only count the top N planned tables per round. |

Plus [common options](#common-options).

**Looker calls:** at most `--max-queries` warehouse queries (3 API calls each). If
base rows aren't known yet and the base view has a primary key, one of them is the base
row count. Zero-dimension tables (1 row by definition) run no query and don't use the
budget, so `queries_used` equals the number of warehouse queries actually run. Failed
counts are recorded under `errors`. **Reads:** analysis artifacts, `cardinality.json`,
`estimates.json`. **Writes:** `estimates.json`, `cardinality.json` (if new
cardinalities were probed), `agg_plan.json`, `agg_plan.md`, `agg_plan.csv`.

The JSON result includes `queries_used`, `budget_exhausted`, `base_rows`,
`row_cap_wide`, `coverage_runtime_pct` (before/after), `trimmed`, `size_checks`,
`wide_exclusions` and `errors`.

```bash
aggplan estimate --profile <profile> --port 443 -m my_model -e my_explore --yes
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
            [--min-runs-scoped N] [--max-tables N] [--target-coverage PCT] [--json]
```

Runs `ingest → enrich → analyze → propose → report`. If `queries.parquet` /
`explore_meta.json` already exist, they are reused unless you pass `--refresh` or the
matching file option. `run` never probes cardinality and never runs `estimate`.

| Option | Type | Default | Meaning |
|---|---|---|---|
| `--history-file` | path | – | History CSV/JSON (like `ingest --from-file`). |
| `--explore-file` | path | – | Explore metadata JSON (like `enrich --from-file`). |
| `--days` | int | `90` | History window. |
| `--refresh` | flag | off | Re-fetch history and metadata even if cached. |
| `--min-runs-scoped` | int | `50` | See [propose](#propose). |
| `--max-tables` | int | `10` | See [propose](#propose). |
| `--target-coverage` | float | `80.0` | See [propose](#propose). |

Plus [common options](#common-options). Chunk size and other ingest settings come from
`aggplan.yaml`.

**Looker calls:** those of `ingest` + `enrich` (without probe) when not cached;
otherwise none. **Writes:** all artifacts except `cardinality.json` and `estimates.json`.
**Exit:** `5` if no eligible shapes.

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
```
