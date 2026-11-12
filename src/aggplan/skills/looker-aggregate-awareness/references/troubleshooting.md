# Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `doctor`: auth failed, "no profiles" | Have the user run `looker-cli profile add <name> --host <host> --client-id ... --client-secret ...`, then pass `--profile <name>` |
| Connection timed out (`:19999`) | Looker on Google Cloud core serves the API on 443. Pass `--port 443`, or set `looker.port: "443"` in `aggplan.yaml` |
| 403 on System Activity | The API user needs `see_system_activity`. As a fallback, export history from the UI and run with `--history-file` |
| 404 on the explore | Check the model and explore names (`looker-cli P model ls`) and the user's model set access |
| 403 on estimate or probe | Needs `use_sql_runner` on the model's connection |
| Exit code 5: no eligible shapes | The window is too small or thresholds too high. Use `--days 180`, or set `thresholds.min_runs_any: 1` for demo instances. Check `excluded` reasons |
| `ingest_meta.json` lists `truncated_chunks` | A chunk hit `chunk_row_limit`. Lower `--chunk-days` (for example 1) and re-run with `--refresh` |
| Ingest is slow | Raise `ingest.concurrency` (default 4) if Looker and the warehouse can take more concurrent System Activity queries. Lower it if you see 429s or timeouts |
| Very large explores (many shapes) | `thresholds.top_shapes` caps the shapes planned (default 5000). Raise `min_runs_any` |
| Several query timezones flagged | An aggregate table matches one timezone. Standardize the timezone, or create per-timezone tables |
| A wide table is too big after `estimate` | Lower `max_dims_wide`, set `max_time_grain: month`, or run `enrich --probe-cardinality` so packing respects `max_rows_wide` |

Exit codes: 0 ok · 2 config/usage · 3 looker-cli/auth · 4 permission · 5 no eligible shapes.
