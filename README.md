# looker-aggplan

`aggplan` is a CLI that recommends **aggregate awareness tables** for one Looker explore.
It reads the explore's query history from System Activity, combines it with the explore's
LookML metadata, and outputs table specs: name, dimensions, measures and filters. A LookML
developer then implements them. It does **not** write LookML. All Looker access goes through
the `looker-cli` binary.

**Why use it**
- **Faster explores and dashboards.** [Aggregate awareness](https://cloud.google.com/looker/docs/aggregate_awareness)
  answers matching queries from small pre-aggregated tables.
- **Lower warehouse cost.** It targets the queries that actually hit your database.
- **Data-driven.** Tables are ranked by the real DB runs and runtime they cover.
- **Tied to your dashboards.** Each recommended table says which dashboards (including
  LookML dashboards) and Looks it serves, with runs/day and runtime, in a one-sentence
  "why". A **Dashboards affected** summary shows the covered DB work per dashboard.
- **Wide** tables roll up many dimensions so one table answers many queries. **Scoped** tables
  match one popular query exactly, filters included.
- **Verified sizing (optional).** Real warehouse row counts confirm each table is much smaller
  than the base table.

## Quick start with an AI agent

```bash
uv tool install git+https://github.com/lkrdev/looker-aggplan.git   # 1. install the package
aggplan skill install --dest <your agent's skills dir>              # 2. install the agent skill
```

3. Ask your agent, for example:

   > Using the looker-aggregate-awareness skill, profile the `events` explore in the
   > `gaming` model on my `<profile>` looker-cli profile for the last 90 days. Probe
   > cardinality and estimate table sizes (OK to run warehouse COUNT queries), then summarize
   > the recommended aggregate tables and coverage.

The agent runs `doctor` and then `run`. It probes and estimates only with your consent, then
summarizes the plan. For the kind of output to expect, see the
[bundled example](docs/references/examples/gaming_events/README.md).

## Quick start (CLI)

```bash
aggplan doctor   --profile <profile> --port 443 -m my_model -e my_explore   # check access
aggplan run      --profile <profile> --port 443 -m my_model -e my_explore --days 90
# -> aggplan_out/my_model__my_explore/agg_plan.{md,json,csv}
aggplan propose  -m my_model -e my_explore --max-tables 6                   # iterate offline
aggplan estimate --profile <profile> --port 443 -m my_model -e my_explore --yes  # optional sizing
```

For development, install with `uv venv && uv pip install -e .` instead. To skip repeating
flags, copy [`aggplan.example.yaml`](aggplan.example.yaml) to `aggplan.yaml`.

## How it works

```mermaid
flowchart LR
  A[ingest] --> B[enrich] --> C[analyze] --> D[propose] --> E["estimate (optional)"] --> F[report]
```

- **ingest** pulls query history from System Activity.
- **enrich** fetches the explore's LookML metadata and can optionally probe field cardinality.
- **analyze** groups queries into shapes and classifies measures.
- **propose** picks the tables that cover the most DB work.
- **estimate** measures real row counts and trims tables that are too big. On BigQuery
  it also prices query and build bytes with free dry runs (net bytes and payback per table).
- **validate** generates SQL for each table's queries (no warehouse queries) and checks
  Looker's aggregate-awareness comments: PASS / FAIL / NOT_FOUND per table.
- **report** writes the Markdown and CSV files.

## Requirements

- Python ≥ 3.11, and [`uv`](https://docs.astral.sh/uv/) (recommended) or `pip`.
- `looker-cli` on your `PATH`, with a profile set up:
  `looker-cli profile add <profile> --host <host> --client-id <id> --client-secret <secret>`.
  Looker (Google Cloud core) instances usually need `--port 443`.
- Looker API permissions:
  - `see_system_activity`, for `ingest`.
  - Access to the model, for `enrich`.
  - `develop`, for `validate` in the dev workspace (the default).
  - `use_sql_runner`, for `estimate` and `--probe-cardinality`, and on BigQuery also for
    `enrich`/`run`, which read the base table's partition metadata with 3 small
    `INFORMATION_SCHEMA` queries through SQL Runner (skip with `--no-warehouse-metadata`).

## Where do queries go?

`total runs = DB runs + cache runs`. Only DB runs can benefit from aggregate tables, so
coverage % is measured against DB runs and DB runtime. PDT builds, filter suggestions, LookML
tests and SQL Runner queries are excluded by default.

| Command | System Activity queries | Warehouse queries |
|---|---|---|
| `ingest` | `2 × ceil(days / chunk_days)`: history + sources chunks (default 26) | 0 |
| `enrich --probe-cardinality` | 0 | candidate fields (+1 base count without BigQuery metadata) |
| `estimate --yes` | 0 | ≤ `--max-queries` (default 60), plus free dry runs for the cost model |
| `validate` | 0 | 0 (generates SQL only) |
| everything else | 0 | 0 |

Each warehouse query is a single `SELECT COUNT(*)` run through SQL Runner. Probe and estimate
batches are priced by dry run first (`--price-only` only prices them) and stop before running
if they'd exceed `--max-scan-gb` (default 1 TB). On BigQuery, `enrich` also runs 3 tiny
`INFORMATION_SCHEMA` queries to read partitioning. `analyze`,
`propose` and `report` are fully offline. The bundled example used 26 System Activity
queries (13 history + 13 sources chunks), 3 `INFORMATION_SCHEMA` queries, 2 estimate
warehouse queries and 44 free cost-model dry runs. Full details
are in the [CLI reference](docs/cli-reference.md#what-talks-to-looker).

## Example output

From the bundled `gaming` / `events` example (90 days, BigQuery, 3.65 billion-row base table):

| Distinct queries | Total runs | DB runs / runtime | Covered by 10 tables (strict · optimistic) | Net bytes (90 days, daily builds) |
|---|---|---|---|---|
| 244 | 2,719 | 572 / 106,083.9s | 48.3% of runs · 52.0% of runtime (50.7% · 55.3%) | 9.8 TB |

| # | Name | Type | Dims | Measures | Filters | Marginal DB runs | Est. rows | Bytes/run → table | Confidence |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `events__date__wide` | wide | 6 | 9 | 0 | 134 | 619,379 | 26.0 GB → 127.6 MB | needs dev check (ignored_parameter, multi_timezone) |
| 2 | `events__date__scoped_number_of_new_users` | scoped | 1 | 1 | 3 | 13 | 59 | 52.5 GB → 10.0 MB | needs dev check (ignored_parameter) |
| 3 | `events__none__scoped_number_of_users` | scoped | 2 | 2 | 4 | 16 | 124 | 58.9 GB → 10.0 MB | needs dev check (ignored_parameter) |

Each table explains who it helps. For `events__date__wide`:

> **Why:** Serves 8 queries on *Game Monetization* (0.83 runs/day) and 5 queries on
> *Daily Pulse* (0.58 runs/day), plus 3 more source(s); avg 143 s per DB run; replaces
> ~26.0 GB/run with ~127.6 MB.

**Dashboards affected** (top 2):

| Dashboard | Tables | Covered DB runs | Covered DB runtime |
|---|---|---|---|
| Daily Pulse | all 10 tables | 186.0 | 43,446.4s |
| Game Monetization | `events__date__wide`, `events__none__scoped_percent_spenders` | 82.0 | 10,670.8s |

## Docs

- [CLI reference](docs/cli-reference.md): commands, options, exit codes, artifacts, config keys,
  and Looker call counts. More commands: `validate` (check that Looker picks each table) and
  `triage` (rank explores by DB runtime).
- Example run: [README](docs/references/examples/gaming_events/README.md) ·
  [agg_plan.md](docs/references/examples/gaming_events/agg_plan.md) ·
  [agg_plan.json](docs/references/examples/gaming_events/agg_plan.json) ·
  [agg_plan.csv](docs/references/examples/gaming_events/agg_plan.csv)
- Skill references:
  [matching rules](src/aggplan/skills/looker-aggregate-awareness/references/aggregate-awareness-rules.md) ·
  [output schema](src/aggplan/skills/looker-aggregate-awareness/references/output-schema.md) ·
  [troubleshooting](src/aggplan/skills/looker-aggregate-awareness/references/troubleshooting.md)
- [AGENTS.md](AGENTS.md): contributor guide.

Every command accepts `--json`, which prints machine-readable output on stdout; logs go to
stderr. Exit codes: `0` ok · `2` config · `3` looker-cli/auth · `4` permission · `5` no
eligible shapes.
