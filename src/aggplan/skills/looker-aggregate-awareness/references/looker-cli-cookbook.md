# looker-cli cookbook (what aggplan runs)

`P` = `--profile <name>`. Add `--port 443` for Looker on Google Cloud core.

| Stage | Command |
|---|---|
| Check auth | `looker-cli P api session session` |
| Check System Activity | `looker-cli P api lookmlmodel lookml_model_explore system__activity history` |
| Explore metadata | `looker-cli P api lookmlmodel lookml_model_explore <model> <explore> > explore.json` |
| History (one chunk) | `looker-cli P api query run_inline_query csv body.json > history.csv` |
| Get Looker-generated SQL | `looker-cli P api query run_inline_query sql body.json` |
| SQL Runner | `looker-cli P api query create_sql_query body.json` → `slug`, then `looker-cli P api query run_sql_query <slug> json` |
| List models | `looker-cli P model ls` |

## System Activity history body (`body.json`)

```json
{
  "model": "system__activity",
  "view": "history",
  "fields": ["query.id", "query.fields", "query.filters", "query.pivots",
             "query.dynamic_fields", "query.query_timezone",
             "history.result_source", "history.query_run_count", "history.total_runtime"],
  "filters": {
    "query.model": "<model>",
    "query.view": "<explore>",
    "history.created_date": "90 days",
    "history.source": "-regenerator,-suggest,-^_^_lookml^_test^_^_,-sqlrunner"
  },
  "sorts": ["query.id"],
  "limit": "500000"
}
```

- Escape `_` as `^_` in model and explore filter values.
- `aggplan ingest` splits the window into `--chunk-days` slices
  (`history.created_date: "YYYY/MM/DD to YYYY/MM/DD"`) and merges them by `query.id`.
  This keeps each request under row limits and timeouts.
- `history.result_source = query` means the database was hit. `cache` rows count
  toward total runs but not DB runs or runtime.

## Manual flow (no network from aggplan)

```bash
looker-cli P api query run_inline_query csv body.json > history.csv
looker-cli P api lookmlmodel lookml_model_explore M E > explore.json
aggplan run -m M -e E --history-file history.csv --explore-file explore.json --json
```

`--history-file` also accepts a CSV or JSON exported from the Looker UI.
Columns are auto-detected from labels such as "Query Fields" and
"History Query Run Count". Override detection with
`aggplan ingest --column-map fields="My Fields Column"`.
