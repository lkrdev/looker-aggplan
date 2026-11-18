# Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `doctor`: auth failed, "no profiles" | Have the user run `looker-cli profile add <name> --host <host> --client-id ... --client-secret ...`, then pass `--profile <name>` |
| Connection timed out (`:19999`) | Looker on Google Cloud core serves the API on 443. Pass `--port 443`, or set `looker.port: "443"` in `aggplan.yaml` |
| 403 on System Activity | The API user needs `see_system_activity`. As a fallback, export history from the UI and run with `--history-file` |
| 404 on the explore | Check the model and explore names (`looker-cli P model ls`) and the user's model set access |
| 403 on estimate or probe | Needs `use_sql_runner` on the model's connection |
| Exit code 5: no eligible shapes | The window is too small or thresholds too high. Use `--days 180`, or set `thresholds.min_runs_any: 1` for demo instances. Check the `excluded` reasons and `nearest_misses` in the error JSON or `agg_plan.md` |
| `ingest_meta.json` lists `truncated_chunks` | A chunk hit `chunk_row_limit`. Lower `--chunk-days` (for example 1) and re-run with `--refresh` |
| Ingest is slow | Raise `ingest.concurrency` (default 4) if Looker and the warehouse can take more concurrent System Activity queries. Lower it if you see 429s or timeouts |
| Very large explores (many shapes) | `thresholds.top_shapes` caps the shapes planned (default 5000). Raise `min_runs_any` |
| Several query timezones flagged | An aggregate table matches one timezone. Standardize the timezone, or create per-timezone tables |
| A wide table is too big after `estimate` | Lower `max_dims_wide`, set `max_time_grain: month`, or run `enrich --probe-cardinality` so packing respects `max_rows_wide` |
| Exit code 2: "sizing would scan X GB across N queries … over the … GB budget" | The dry-run price of the next batch would exceed `--max-scan-gb` (default 1000). Nothing in that batch ran, and earlier counts are saved. With the user's consent: add `--sizing-window-days 30` (big partitioned tables), lower `--max-queries`, or raise `--max-scan-gb` |
| `unpriced_queries` > 0 | Neither a dry-run price nor the table size was available (non-BigQuery or metadata off, and no dry-run support or a failed dry run), so those queries ran unpriced. If a dry run fails but warehouse metadata is known, the query is priced at full-table size and stays budget-protected. On BigQuery, keep `warehouse.metadata` on |
| Want the cost before running anything | Add `--price-only` to `enrich --probe-cardinality` or `estimate` (no `--yes` needed). It reports `queries` and `planned_gb` and runs no sizing queries. For `estimate`, this is the first batch only |
| `warehouse.note`: "INFORMATION_SCHEMA query failed: …" (often 403 / access denied) | The Looker connection's service account needs metadata access on the dataset (for example BigQuery Metadata Viewer, or Data Viewer) to read `INFORMATION_SCHEMA`. The API user also needs `use_sql_runner`. aggplan continues without partition awareness, or skip it with `--no-warehouse-metadata` |
| `warehouse.note`: "partition column `X` is not exposed by any base-view field" | Add a `dimension_group` on `${TABLE}.X` in the base view, or set `warehouse.partition_field: <view>.<field>` in `aggplan.yaml`. Without it, there are no `increment_key` suggestions and no sampling |
| `warehouse.note`: "base view is a derived or templated table" | `sql_table_name` uses Liquid or a subquery (or it's a derived table), so partition metadata is skipped. This is expected |
| `BLOCKER:` note on a table | The base table has `require_partition_filter = true` and the table's build has no partition filter. Follow the options in the note |

Exit codes: 0 ok · 2 config/usage · 3 looker-cli/auth · 4 permission · 5 no eligible shapes.
