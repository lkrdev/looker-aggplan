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

   > Using the looker-aggregate-awareness skill, profile the `order_items` explore in the
   > `thelook` model on my `<profile>` looker-cli profile for the last 90 days. Probe
   > cardinality and estimate table sizes (OK to run warehouse COUNT queries), then summarize
   > the recommended aggregate tables and coverage.

The agent runs `doctor` and then `run`. It probes and estimates only with your consent, then
summarizes the plan. For the kind of output to expect, see the
[bundled example](docs/references/examples/thelook_order_items/README.md).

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
- **estimate** measures real row counts and trims tables that are too big.
- **report** writes the Markdown and CSV files.

## Requirements

- Python ≥ 3.11, and [`uv`](https://docs.astral.sh/uv/) (recommended) or `pip`.
- `looker-cli` on your `PATH`, with a profile set up:
  `looker-cli profile add <profile> --host <host> --client-id <id> --client-secret <secret>`.
  Looker (Google Cloud core) instances usually need `--port 443`.
- Looker API permissions:
  - `see_system_activity`, for `ingest`.
  - Access to the model, for `enrich`.
  - `use_sql_runner`, only for `estimate` and `--probe-cardinality`.

## Where do queries go?

`total runs = DB runs + cache runs`. Only DB runs can benefit from aggregate tables, so
coverage % is measured against DB runs and DB runtime. PDT builds, filter suggestions, LookML
tests and SQL Runner queries are excluded by default.

| Command | System Activity queries | Warehouse queries |
|---|---|---|
| `ingest` | `ceil(days / chunk_days)` (default 13) | 0 |
| `enrich --probe-cardinality` | 0 | 1 + candidate fields |
| `estimate --yes` | 0 | ≤ `--max-queries` (default 60) |
| everything else | 0 | 0 |

Each warehouse query is a single `SELECT COUNT(*)` run through SQL Runner. `analyze`,
`propose` and `report` are fully offline. The bundled example used 13 / 30 / 36. Full details
are in the [CLI reference](docs/cli-reference.md#what-talks-to-looker).

## Example output

From the bundled `thelook` / `order_items` example (90 days):

| Distinct queries | Total runs | DB runs / runtime | Covered by 10 tables |
|---|---|---|---|
| 1,419 | 13,862 | 3,485 / 6,620.6s | 44.0% of runs · 37.8% of runtime |

| # | Name | Type | Dims | Measures | Filters | Marginal DB runs | Est. rows |
|---|---|---|---|---|---|---|---|
| 1 | `order_items__date__wide` | wide | 3 | 4 | 0 | 550 | 7,662 |
| 2 | `order_items__date__scoped_created_date_90_days_categor` | scoped | 2 | 1 | 2 | 153 | 522 |
| 3 | `order_items__order_items_users__none__scoped_created_date_14d310` | scoped | 2 | 3 | 1 | 109 | 21,547 |

## Docs

- [CLI reference](docs/cli-reference.md): commands, options, exit codes, artifacts, config keys,
  and Looker call counts.
- Example run: [README](docs/references/examples/thelook_order_items/README.md) ·
  [agg_plan.md](docs/references/examples/thelook_order_items/agg_plan.md) ·
  [agg_plan.json](docs/references/examples/thelook_order_items/agg_plan.json) ·
  [agg_plan.csv](docs/references/examples/thelook_order_items/agg_plan.csv)
- Skill references:
  [matching rules](src/aggplan/skills/looker-aggregate-awareness/references/aggregate-awareness-rules.md) ·
  [output schema](src/aggplan/skills/looker-aggregate-awareness/references/output-schema.md) ·
  [troubleshooting](src/aggplan/skills/looker-aggregate-awareness/references/troubleshooting.md)
- [AGENTS.md](AGENTS.md): contributor guide.

Every command accepts `--json`, which prints machine-readable output on stdout; logs go to
stderr. Exit codes: `0` ok · `2` config · `3` looker-cli/auth · `4` permission · `5` no
eligible shapes.
