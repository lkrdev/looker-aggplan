# Example: `thelook` / `order_items`

This is a real `aggplan` run against Looker's sample **`thelook`** model and its
**`order_items`** explore. It used:

- a **90-day** history window (7-day chunks, so 13 System Activity queries)
- **default thresholds** (max 10 tables, 80% target coverage, and so on)
- a **cardinality probe** (`enrich --probe-cardinality`: 29 fields + 1 base row count = 30 warehouse queries)
- **`estimate --yes`** (36 of the 60-query budget)

The probe found a base table of **310,412 rows**. With the default
`min_reduction_factor` of 10, wide tables are therefore capped at **31,041 rows**
(310,412 / 10). The final plan has 10 tables covering 44.0% of DB runs and 37.8% of
DB runtime.

Equivalent commands:

```bash
aggplan ingest   --profile <profile> --port 443 -m thelook -e order_items --days 90
aggplan enrich   --profile <profile> --port 443 -m thelook -e order_items --probe-cardinality
aggplan analyze  -m thelook -e order_items
aggplan propose  -m thelook -e order_items
aggplan estimate --profile <profile> --port 443 -m thelook -e order_items --yes
```

`propose` and `estimate` write all three files below.

## Files

| File | What it is | How to read it |
|---|---|---|
| [agg_plan.md](agg_plan.md) | Human-readable report | Start here. Read the **Summary** table first, then **Recommended aggregate tables** (ranked by marginal DB runtime). Each table section lists its dimensions, measures, filters and developer notes. Later sections cover approximate-count opportunities, top uncovered shapes and excluded queries. |
| [agg_plan.json](agg_plan.json) | Machine-readable plan (`schema_version` 1) | The source of truth for tools and agents. Fields are described in the [output schema](../../../../src/aggplan/skills/looker-aggregate-awareness/references/output-schema.md), or run `aggplan schema`. |
| [agg_plan.csv](agg_plan.csv) | One row per recommended table | Import into a spreadsheet to track implementation. Multi-value cells (dimensions, measures) are newline-separated. |

Key terms:

- **Marginal DB runs/runtime** is the extra database work a table covers beyond the
  higher-priority tables.
- **Reduction** = base rows / estimated table rows (higher is better).
- **Est. rows (estimate)** means the count was measured in the warehouse, not guessed.

See the [CLI reference](../../../cli-reference.md) and the [project README](../../../../README.md).
