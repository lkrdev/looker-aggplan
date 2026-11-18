"""Sizing via Looker-generated SQL wrapped in COUNT(*) and run through SQL Runner."""

from __future__ import annotations

import json
from collections.abc import Callable

from aggplan.core.classify import ExploreMeta
from aggplan.looker.cli import LookerClient, LookerCliError
from aggplan.looker.queries import count_sql, sizing_body


def _parse_count(text: str) -> int:
    data = json.loads(text)
    if isinstance(data, list) and data:
        row = data[0]
        for k, v in row.items():
            if "row_count" in k.lower() or len(row) == 1:
                return int(float(v))
    raise ValueError(f"unexpected SQL Runner result: {text[:200]}")


def sizing_filters(meta: ExploreMeta) -> dict[str, str]:
    """Neutralize always_filter / conditionally_filter defaults (e.g. "last 7 days")
    so sizing counts cover all the data a wide table would hold. Access filters are
    enforced by Looker per user and are left alone."""
    out = {}
    for name in getattr(meta, "default_filter_fields", []):
        f = meta.get(name)
        ftype = (f.type if f else "") or ""
        if ftype == "yesno":
            out[name] = "Yes,No"
        elif ftype.startswith("date") or ftype in ("number", "time", "duration"):
            out[name] = "NOT NULL"
        else:
            out[name] = "-NULL"
    return out


def count_rows(
    client: LookerClient,
    model: str,
    explore: str,
    dims: list[str],
    filters: dict[str, str],
    base_filters: dict[str, str] | None = None,
) -> int:
    if not dims:
        return 1
    merged = {**(base_filters or {}), **filters}
    sql = client.run_inline(sizing_body(model, explore, dims, merged), fmt="sql")
    return _parse_count(client.run_sql(count_sql(sql), model=model, fmt="json"))


def probe_cardinality(
    client: LookerClient,
    meta: ExploreMeta,
    model: str,
    explore: str,
    fields: list[str],
    progress: Callable[[str], None] | None = None,
) -> tuple[dict[str, int], dict[str, str]]:
    """COUNT DISTINCT per plain dimension; for time fields key is 'group:timeframe'."""
    cards, errors = {}, {}
    for f in sorted(set(fields)):
        ti = meta.time_info(f)
        key = f"{ti[0]}:{ti[1]}" if ti else f
        if key in cards:
            continue
        try:
            cards[key] = count_rows(client, model, explore, [f], {}, sizing_filters(meta))
            if progress:
                progress(f"{f}: {cards[key]:,}")
        except (LookerCliError, ValueError) as e:
            errors[f] = str(e)
    return cards, errors


def spec_key(dims: list[str], filters: dict[str, str]) -> str:
    """Row count depends only on dimensions + filters; key estimates by that."""
    return json.dumps([sorted(dims), dict(sorted(filters.items()))])


def estimate_tables(
    client: LookerClient,
    model: str,
    explore: str,
    tables: list[dict],
    progress: Callable[[str], None] | None = None,
    base_filters: dict[str, str] | None = None,
) -> tuple[dict[str, int], dict[str, str]]:
    rows, errors = {}, {}
    for t in tables:
        try:
            n = count_rows(client, model, explore, t["dimensions"], t["filters"], base_filters)
            rows[spec_key(t["dimensions"], t["filters"])] = n
            if progress:
                progress(f"{t['name']}: {n:,} rows")
        except (LookerCliError, ValueError) as e:
            errors[t["name"]] = str(e)
    return rows, errors
