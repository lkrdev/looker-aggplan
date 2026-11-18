"""Coverage predicate: does an aggregate table serve a shape's filter variant?"""

from __future__ import annotations

from dataclasses import dataclass, field

from aggplan.core import rules
from aggplan.core.classify import ExploreMeta
from aggplan.core.shapes import Shape, Variant
from aggplan.core.timeframes import can_derive


@dataclass
class TableSpec:
    kind: str  # wide | scoped
    domain: str
    dims: set[str]
    measures: set[str]
    filters: dict[str, str] = field(default_factory=dict)
    required: set[str] = field(default_factory=set)
    source_shapes: list[str] = field(default_factory=list)
    name: str = ""
    # Query timezone the table is built in ("" = connection default). Only matters
    # for time-bearing tables (see `time_bearing`); others are timezone-agnostic.
    timezone: str = ""
    # Built to mirror exact-match (e.g. count_distinct) queries.
    exact: bool = False

    def time_columns(self, meta: ExploreMeta) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for d in self.dims:
            ti = meta.time_info(d)
            if ti:
                out.setdefault(ti[0], set()).add(ti[1])
        return out

    def time_bearing(self, meta: ExploreMeta) -> bool:
        """Time dimensions or a baked time filter: results depend on the timezone."""
        return bool(self.time_columns(meta)) or any(meta.time_info(f) for f in self.filters)


def _dim_ok(name: str, table: TableSpec, tcols: dict[str, set[str]], meta: ExploreMeta) -> bool:
    if name in table.dims:
        return True
    ti = meta.time_info(name)
    if ti is None:
        return False
    group, tf = ti
    return any(can_derive(src, tf) for src in tcols.get(group, ()))


def query_time_bearing(shape: Shape, variant: Variant, meta: ExploreMeta) -> bool:
    """Looker matches the timezone only for queries with date dimensions or date
    filters (aggregate awareness docs, "Time zone factors")."""
    return any(meta.time_info(d) for d in shape.dims) or any(
        meta.time_info(f) for f in variant.filters
    )


def _is_param(name: str, meta: ExploreMeta) -> bool:
    f = meta.get(name)
    return bool(f and f.kind in ("parameter", "filter"))


def covers(
    table: TableSpec,
    shape: Shape,
    variant: Variant,
    meta: ExploreMeta,
    mode: str = "strict",
    check_tz: bool = True,
) -> bool:
    """Can Looker answer this shape's filter variant from `table`?

    mode="strict" follows the documented exact-match definition (same measures,
    dimensions, filters and parameters). mode="superset" is the optimistic variant:
    an exact-match query may use a subset of the table's measures, and parameters
    no selected field reads are ignored. Timezones must match when both the table
    and the query are time-bearing (`check_tz=False` skips that, for attribution)."""
    if (
        check_tz
        and variant.timezone != table.timezone
        and table.time_bearing(meta)
        and query_time_bearing(shape, variant, meta)
    ):
        return False
    if not shape.measures <= table.measures:
        return False
    if shape.measure_class == rules.CLASS_EXACT:
        if (table.dims - table.required) != set(shape.dims):
            return False
        if mode == "strict":
            return table.measures == set(shape.measures) and table.filters == {
                **variant.filters,
                **variant.params,
            }
        return {k: v for k, v in table.filters.items() if not _is_param(k, meta)} == {
            k: v for k, v in variant.filters.items() if not _is_param(k, meta)
        }
    # Every baked-in table filter must be present (identically) in the query.
    passed = {**variant.filters, **variant.params}
    for k, v in table.filters.items():
        if passed.get(k) != v:
            return False
    tcols = table.time_columns(meta)
    for d in shape.dims:
        if not _dim_ok(d, table, tcols, meta):
            return False
    for f, expr in variant.filters.items():
        if table.filters.get(f) == expr:
            continue
        if not _dim_ok(f, table, tcols, meta):
            return False
    return True
