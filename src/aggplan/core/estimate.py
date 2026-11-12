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


def count_rows(
    client: LookerClient,
    model: str,
    explore: str,
    dims: list[str],
    filters: dict[str, str],
) -> int:
    if not dims:
        return 1
    sql = client.run_inline(sizing_body(model, explore, dims, filters), fmt="sql")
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
            cards[key] = count_rows(client, model, explore, [f], {})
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
) -> tuple[dict[str, int], dict[str, str]]:
    rows, errors = {}, {}
    for t in tables:
        try:
            n = count_rows(client, model, explore, t["dimensions"], t["filters"])
            rows[spec_key(t["dimensions"], t["filters"])] = n
            if progress:
                progress(f"{t['name']}: {n:,} rows")
        except (LookerCliError, ValueError) as e:
            errors[t["name"]] = str(e)
    return rows, errors
