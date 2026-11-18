"""Request bodies for the Looker queries aggplan issues (System Activity + sizing)."""

from __future__ import annotations

import re
from datetime import date, timedelta

# Canonical System Activity history fields (verified via lookml_model_explore
# system__activity/history). `aggplan doctor` re-checks these on each instance.
HISTORY_FIELDS = [
    "query.id",
    "query.fields",
    "query.filters",
    "query.pivots",
    "query.dynamic_fields",
    "query.query_timezone",
    "history.result_source",
    "history.query_run_count",
    "history.total_runtime",
]
HISTORY_FILTER_FIELDS = ["query.model", "query.view", "history.created_date", "history.source"]
# Where each query ran from (one extra System Activity query during ingest).
SOURCE_FIELDS = [
    "query.id",
    "history.dashboard_id",
    "dashboard.title",
    "history.look_id",
    "look.title",
    "history.source",
    "history.result_source",
    "history.query_run_count",
    "history.total_runtime",
]
# `aggplan triage`: explore ranking (runs/runtime by result source), distinct counts
# (users, dashboards, looks: count_distinct measures, never summed), top dashboards.
TRIAGE_RUN_FIELDS = [
    "query.model",
    "query.view",
    "history.result_source",
    "history.query_run_count",
    "history.total_runtime",
]
TRIAGE_DISTINCT_FIELDS = [
    "query.model",
    "query.view",
    "user.count",
    "dashboard.count",
    "look.count",
]
TRIAGE_DASHBOARD_FIELDS = [
    "query.model",
    "query.view",
    # history.dashboard_id also carries LookML dashboards (`model::name`).
    "history.dashboard_id",
    "dashboard.title",
    "history.query_run_count",
    "history.total_runtime",
]


def _escape(value: str) -> str:
    # Looker filter expressions: escape '_' (wildcard-ish), ',' and '^' with '^'.
    return re.sub(r"([_,^%])", r"^\1", value)


def date_chunks(days: int, chunk_days: int, today: date | None = None) -> list[tuple[date, date]]:
    """Half-open [start, end) date windows covering the last `days` days."""
    today = today or date.today()
    end = today + timedelta(days=1)
    start = end - timedelta(days=days)
    out = []
    cur = start
    while cur < end:
        nxt = min(cur + timedelta(days=chunk_days), end)
        out.append((cur, nxt))
        cur = nxt
    return out


def history_body(
    model: str,
    explore: str,
    start: date,
    end: date,
    exclude_sources: list[str],
    limit: int,
) -> dict:
    filters = {
        "query.model": _escape(model),
        "query.view": _escape(explore),
        # Looker date range "A to B" is inclusive of A, exclusive of B.
        "history.created_date": f"{start:%Y/%m/%d} to {end:%Y/%m/%d}",
    }
    if exclude_sources:
        filters["history.source"] = ",".join(f"-{_escape(s)}" for s in exclude_sources)
    return {
        "model": "system__activity",
        "view": "history",
        "fields": HISTORY_FIELDS,
        "filters": filters,
        "sorts": ["query.id"],
        "limit": str(limit),
    }


def _window_filters(start: date, end: date, exclude_sources: list[str]) -> dict:
    filters = {"history.created_date": f"{start:%Y/%m/%d} to {end:%Y/%m/%d}"}
    if exclude_sources:
        filters["history.source"] = ",".join(f"-{_escape(s)}" for s in exclude_sources)
    return filters


def sources_body(
    model: str, explore: str, start: date, end: date, exclude_sources: list[str], limit: int
) -> dict:
    """Runs and runtime per query id x dashboard / look / source over the window."""
    filters = {
        "query.model": _escape(model),
        "query.view": _escape(explore),
        **_window_filters(start, end, exclude_sources),
    }
    return {
        "model": "system__activity",
        "view": "history",
        "fields": SOURCE_FIELDS,
        "filters": filters,
        "sorts": ["query.id"],
        "limit": str(limit),
    }


def triage_bodies(
    start: date,
    end: date,
    exclude_sources: list[str],
    model: str | None,
    db_result_sources: list[str],
    limit: int,
    include_system_activity: bool = False,
) -> dict[str, dict]:
    base = _window_filters(start, end, exclude_sources)
    if model:
        base["query.model"] = _escape(model)
    elif not include_system_activity:
        # aggplan's own (and other tools') System Activity queries aren't workload.
        base["query.model"] = "-" + _escape("system__activity")

    def body(fields, extra=None, sorts=None):
        return {
            "model": "system__activity",
            "view": "history",
            "fields": fields,
            "filters": {**base, **(extra or {})},
            "sorts": sorts or ["history.total_runtime desc"],
            "limit": str(limit),
        }

    return {
        "runs": body(TRIAGE_RUN_FIELDS),
        "distinct": body(TRIAGE_DISTINCT_FIELDS, sorts=["user.count desc"]),
        # DB runs only: dashboards ranked by the database time they cause.
        "dashboards": body(
            TRIAGE_DASHBOARD_FIELDS,
            {"history.result_source": ",".join(_escape(s) for s in db_result_sources)},
        ),
    }


def sizing_body(model: str, explore: str, dimensions: list[str], filters: dict[str, str]) -> dict:
    return {
        "model": model,
        "view": explore,
        "fields": list(dimensions),
        "filters": dict(filters),
        "limit": "-1",
    }


_LIMIT_RE = re.compile(r"\bLIMIT\s+\d+\s*;?\s*$", re.IGNORECASE)


def count_sql(inner_sql: str) -> str:
    sql = inner_sql.strip().rstrip(";")
    sql = _LIMIT_RE.sub("", sql).strip()
    return f"SELECT COUNT(*) AS row_count FROM (\n{sql}\n) AS aggplan_sizing"
