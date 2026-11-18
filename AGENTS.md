# AGENTS.md: contributing to looker-aggplan

## Layout
- `src/aggplan/core/*` is the **pure** analysis core. It must not import subprocess,
  network or `aggplan.looker.cli`. Everything here is unit-tested with fixtures.
  - `normalize.py`: history rows → one row per query (runs, DB runs, DB runtime)
  - `classify.py` + `rules.py`: explore metadata, measure classes (rollup, exact, ineligible), fan-out
  - `timeframes.py`: timeframe derivation lattice
  - `shapes.py`: query → shape (structure) plus variants (filter values)
  - `domains.py`: measure-view anchor plus Louvain co-occurrence clustering
  - `coverage.py`: the coverage predicate (the single source of truth)
  - `propose.py`: wide packing, scoped tables, greedy selection, naming, notes
  - `estimate.py`: sizing through any `LookerClient`
  - `triage.py`: ranks explores by DB runtime from System Activity rows (`aggplan triage`)
- `src/aggplan/looker/cli.py` is the **only** module that shells out (to `looker-cli`).
  `looker/fake.py` is the test double. `looker/queries.py` builds the request bodies.
- `pipeline.py` holds the stage functions that read and write artifacts. `cli.py` is a thin typer layer.
- `src/aggplan/skills/looker-aggregate-awareness/` is the agent skill shipped in the
  wheel. `aggplan skill install` copies it into an agent's skills directory.

## Rules
- Looker access goes only through `looker-cli` (`LookerCli`). Add new endpoints there,
  and add a matching fake method.
- Keep the core deterministic: sort sets before output, and keep the fixed Louvain seed.
- Any change to the output model must bump `SCHEMA_VERSION` in `models.py` if it breaks consumers.
- Matching-rule changes go in `rules.py`, with a docs citation, plus a test in `tests/test_core.py`.

## Dev loop
```bash
uv venv && uv pip install -e '.[dev]'
.venv/bin/pytest -q
.venv/bin/ruff check src tests && .venv/bin/ruff format src tests
```

## Recording fixtures
```bash
looker-cli --profile P --port 443 api lookmlmodel lookml_model_explore M E > tests/fixtures/<name>_meta.json
looker-cli --profile P --port 443 api query run_inline_query csv body.json > tests/fixtures/<name>_history.csv
```
Use the body from the skill's `references/looker-cli-cookbook.md`. Scrub customer data before committing.
