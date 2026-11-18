"""Warehouse table metadata (BigQuery): partitioning, clustering, size.

Queries BigQuery INFORMATION_SCHEMA through Looker's SQL Runner (the model's own
connection), so no local warehouse credentials are needed. Only the explore's base
table (from `sql_table_name`) is inspected.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date, datetime

from aggplan.core.classify import ExploreMeta

_IDENT = r"[A-Za-z0-9_\-]+"
_TABLE_RE = re.compile(
    rf"^\s*`?(?:(?P<project>{_IDENT})`?\.`?)?(?P<dataset>{_IDENT})`?\.`?(?P<table>{_IDENT})`?"
    r"(?:\s+(?:AS\s+)?\w+)?\s*;?\s*$",
    re.IGNORECASE,
)


def is_bigquery(dialect: str | None) -> bool:
    return bool(dialect) and dialect.startswith("bigquery")


def parse_table_ref(sql_table_name: str | None) -> dict | None:
    """`project.dataset.table` / `dataset.table` (backticks, alias ok) -> parts.
    Returns None for Liquid, subqueries or anything not a plain table reference."""
    if not sql_table_name:
        return None
    s = sql_table_name.strip()
    if any(tok in s for tok in ("{{", "{%", "(")) or re.search(r"\bselect\b", s, re.IGNORECASE):
        return None
    # `project.dataset.table` may be a single backticked identifier
    s = re.sub(r"`([^`]*)`", lambda m: "`" + m.group(1).replace("`", "") + "`", s)
    m = _TABLE_RE.match(s.replace("`", ""))
    if not m:
        return None
    return {k: m.group(k) for k in ("project", "dataset", "table")}


def _schema(ref: dict) -> str:
    return (
        f"`{ref['project']}.{ref['dataset']}`.INFORMATION_SCHEMA"
        if ref.get("project")
        else f"{ref['dataset']}.INFORMATION_SCHEMA"
    )


def metadata_sql(ref: dict) -> dict[str, str]:
    schema, table = _schema(ref), ref["table"].replace("'", "")
    return {
        "columns": (
            "SELECT column_name, data_type, is_partitioning_column, clustering_ordinal_position "
            f"FROM {schema}.COLUMNS WHERE table_name = '{table}' "
            "AND (is_partitioning_column = 'YES' OR clustering_ordinal_position IS NOT NULL)"
        ),
        "table": (
            "SELECT REGEXP_EXTRACT(t.ddl, r'PARTITION BY ([^\\n;]+)') AS partition_by, "
            "REGEXP_EXTRACT(t.ddl, r'CLUSTER BY ([^\\n;]+)') AS cluster_by, "
            f"(SELECT option_value FROM {schema}.TABLE_OPTIONS o WHERE o.table_name = "
            "t.table_name AND o.option_name = 'require_partition_filter') "
            "AS require_partition_filter "
            f"FROM {schema}.TABLES t WHERE t.table_name = '{table}'"
        ),
        "partitions": (
            "SELECT COUNT(*) AS partitions, SUM(total_rows) AS total_rows, "
            "SUM(total_logical_bytes) AS total_logical_bytes, "
            "MIN(IF(partition_id NOT IN ('__NULL__', '__UNPARTITIONED__'), partition_id, NULL)) "
            "AS first_partition, "
            "MAX(IF(partition_id NOT IN ('__NULL__', '__UNPARTITIONED__'), partition_id, NULL)) "
            "AS last_partition "
            f"FROM {schema}.PARTITIONS WHERE table_name = '{table}'"
        ),
    }


def _rows(text: str) -> list[dict]:
    data = json.loads(text) if text else []
    return data if isinstance(data, list) else []


def parse_metadata(ref: dict, results: dict[str, str]) -> dict:
    cols = _rows(results.get("columns", ""))
    tbl = (_rows(results.get("table", "")) or [{}])[0]
    parts = (_rows(results.get("partitions", "")) or [{}])[0]
    part = next((c for c in cols if str(c.get("is_partitioning_column")).upper() == "YES"), None)
    clusters = sorted(
        (c for c in cols if c.get("clustering_ordinal_position") is not None),
        key=lambda c: int(c["clustering_ordinal_position"]),
    )
    partition_by = (tbl.get("partition_by") or "").strip() or None
    pseudo = None
    if part is None and partition_by and "_PARTITION" in partition_by.upper():
        pseudo = "_PARTITIONTIME" if "TIME" in partition_by.upper() else "_PARTITIONDATE"

    def _int(v):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None

    return {
        "table": ".".join(p for p in (ref.get("project"), ref["dataset"], ref["table"]) if p),
        "partition_column": part["column_name"] if part else pseudo,
        "partition_data_type": part.get("data_type") if part else None,
        "partition_by": partition_by,
        "partition_granularity": _granularity(partition_by),
        "cluster_columns": [c["column_name"] for c in clusters],
        "require_partition_filter": str(tbl.get("require_partition_filter", "")).lower() == "true",
        "partitions": _int(parts.get("partitions")),
        "first_partition": parts.get("first_partition"),
        "last_partition": parts.get("last_partition"),
        "total_rows": _int(parts.get("total_rows")),
        "total_logical_bytes": _int(parts.get("total_logical_bytes")),
    }


def _granularity(partition_by: str | None) -> str | None:
    if not partition_by:
        return None
    p = partition_by.upper()
    for g in ("HOUR", "MONTH", "YEAR"):
        if f", {g})" in p or f"{g})" in p and "TRUNC" in p:
            return g.lower()
    if "RANGE_BUCKET" in p:
        return "integer_range"
    return "day"


def partition_date(pid: str | None) -> date | None:
    """BigQuery partition_id (YYYYMMDD / YYYYMMDDHH / YYYYMM / YYYY) -> date."""
    if not pid or not pid.isdigit():
        return None
    for fmt, n in (("%Y%m%d%H", 10), ("%Y%m%d", 8), ("%Y%m", 6), ("%Y", 4)):
        if len(pid) == n:
            return datetime.strptime(pid, fmt).date()
    return None


def map_partition_field(
    meta: ExploreMeta, column: str | None, usage: Counter | None = None
) -> dict | None:
    """Find the base-view LookML field(s) built on the partition column.

    Returns {"group": dimension_group or None, "field": a representative field,
    "fields": all matches}. Prefers a dimension_group; ties broken by usage."""
    if not column:
        return None
    pat = re.compile(rf"\$\{{TABLE\}}\.`?{re.escape(column)}`?(?![A-Za-z0-9_])", re.IGNORECASE)
    matches = [
        f
        for f in meta.fields.values()
        if f.view == meta.base_view and f.kind == "dimension" and f.sql and pat.search(f.sql)
    ]
    if not matches:
        return None
    usage = usage or Counter()
    groups: dict[str, list] = {}
    for f in matches:
        if f.dimension_group:
            groups.setdefault(f.dimension_group, []).append(f)
    if groups:
        g = max(groups, key=lambda k: (sum(usage[f.name] for f in groups[k]), k))
        tfs = meta.groups.get(g, {})
        rep = next((tfs[t] for t in ("date", "time", "raw") if t in tfs), groups[g][0].name)
        return {"group": g, "field": rep, "fields": sorted(f.name for f in groups[g])}
    best = max(matches, key=lambda f: (usage[f.name], f.name))
    return {"group": None, "field": best.name, "fields": sorted(f.name for f in matches)}
