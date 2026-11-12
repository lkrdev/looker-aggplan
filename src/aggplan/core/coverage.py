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

    def time_columns(self, meta: ExploreMeta) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for d in self.dims:
            ti = meta.time_info(d)
            if ti:
                out.setdefault(ti[0], set()).add(ti[1])
        return out


def _dim_ok(name: str, table: TableSpec, tcols: dict[str, set[str]], meta: ExploreMeta) -> bool:
    if name in table.dims:
        return True
    ti = meta.time_info(name)
    if ti is None:
        return False
    group, tf = ti
    return any(can_derive(src, tf) for src in tcols.get(group, ()))


def covers(table: TableSpec, shape: Shape, variant: Variant, meta: ExploreMeta) -> bool:
    if not shape.measures <= table.measures:
        return False
    if shape.measure_class == rules.CLASS_EXACT:
        return (table.dims - table.required) == set(shape.dims) and table.filters == {
            k: v for k, v in variant.filters.items()
        }
    # Every baked-in table filter must be present (identically) in the query.
    for k, v in table.filters.items():
        if variant.filters.get(k) != v:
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
