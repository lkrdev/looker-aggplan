"""One row per recommended aggregate table."""

from __future__ import annotations

import csv
from pathlib import Path

from aggplan.models import Plan

COLUMNS = [
    "priority",
    "name",
    "type",
    "domain",
    "time_grain",
    "dimensions",
    "measures",
    "filters",
    "timezone",
    "match_confidence",
    "confidence_reasons",
    "covered_db_runs",
    "covered_db_runtime_s",
    "marginal_db_runs",
    "marginal_db_runtime_s",
    "optimistic_db_runs",
    "est_rows",
    "est_rows_source",
    "notes",
]


def write_csv(plan: Plan, path: Path) -> None:
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        for t in plan.aggregate_tables:
            w.writerow(
                {
                    "priority": t.priority,
                    "name": t.name,
                    "type": t.type,
                    "domain": t.domain,
                    "time_grain": t.time_grain or "",
                    "dimensions": "\n".join(t.dimensions),
                    "measures": "\n".join(t.measures),
                    "filters": "\n".join(f"{k}: {v}" for k, v in t.filters.items()),
                    "timezone": t.timezone or "",
                    "match_confidence": t.match_confidence,
                    "confidence_reasons": " ".join(t.confidence_reasons),
                    "covered_db_runs": t.coverage.db_runs,
                    "covered_db_runtime_s": round(t.coverage.db_runtime_s, 3),
                    "marginal_db_runs": t.marginal_coverage.db_runs,
                    "marginal_db_runtime_s": round(t.marginal_coverage.db_runtime_s, 3),
                    "optimistic_db_runs": t.superset_coverage.db_runs,
                    "est_rows": "" if t.est_rows is None else t.est_rows,
                    "est_rows_source": t.est_rows_source,
                    "notes": " | ".join(t.notes),
                }
            )
