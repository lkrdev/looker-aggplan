"""Sizing via Looker-generated SQL wrapped in COUNT(*) and run through SQL Runner.

All warehouse queries go through `Sizer`, which (when the connection supports it)
prices each batch with Looker's dry-run cost estimate *before* running anything and
stops if the run would exceed the scan budget. Optional sampling restricts sizing to
the latest N days of the partition column and scales date-grain counts back up.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field

from aggplan.core.classify import ExploreMeta
from aggplan.looker.cli import LookerClient, LookerCliError
from aggplan.looker.queries import count_sql, sizing_body

GB = 1024**3


class PriceOnly(RuntimeError):
    """Raised by a price-only Sizer after pricing its first batch (nothing runs)."""

    def __init__(self, planned_bytes: int, n: int, unpriced: int):
        self.planned_bytes, self.n, self.unpriced = planned_bytes, n, unpriced
        super().__init__(f"{n} queries, {planned_bytes / GB:,.2f} GB (dry run)")


class SizingBudgetExceeded(RuntimeError):
    def __init__(self, planned_bytes: int, spent_bytes: int, budget_bytes: int, n: int):
        self.planned_bytes, self.spent_bytes = planned_bytes, spent_bytes
        self.budget_bytes, self.n = budget_bytes, n
        super().__init__(
            f"sizing would scan {planned_bytes / GB:,.1f} GB across {n} queries "
            f"(already used {spent_bytes / GB:,.1f} GB) — over the "
            f"{budget_bytes / GB:,.0f} GB budget"
        )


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
        out[name] = match_all_expr(meta, name)
    return out


def match_all_expr(meta: ExploreMeta, name: str) -> str:
    f = meta.get(name)
    ftype = (f.type if f else "") or ""
    if ftype == "yesno":
        return "Yes,No"
    if ftype.startswith("date") or ftype in ("number", "time", "duration"):
        return "NOT NULL"
    return "-NULL"


def spec_key(dims: list[str], filters: dict[str, str]) -> str:
    """Row count depends only on dimensions + filters; key estimates by that."""
    return json.dumps([sorted(dims), dict(sorted(filters.items()))])


def build_key(dims, measures, filters: dict[str, str]) -> str:
    """Build bytes depend on dimensions, measures and filters."""
    return json.dumps([sorted(dims), sorted(measures), dict(sorted(filters.items()))])


@dataclass
class Sizer:
    client: LookerClient
    model: str
    explore: str
    connection: str | None = None
    base_filters: dict[str, str] = field(default_factory=dict)
    budget_bytes: int | None = None  # None = unlimited
    supports_cost: bool = False
    # Sampling: filter the partition field to a recent window and scale counts of
    # tables that contain the partition dimension_group by `scale`.
    sample_filter: dict[str, str] = field(default_factory=dict)
    sample_group: str | None = None
    scale: float = 1.0
    meta: ExploreMeta | None = None
    # Dialects without dry-run pricing: assume each query scans this many bytes
    # (worst case = whole table, from warehouse metadata). None = cannot price.
    fallback_bytes: int | None = None
    # "all": window filter on every query (probe; plain-dim counts become lower bounds).
    # "partition": only queries containing the partition dimension_group are sampled
    # (estimate; other tables are counted in full so the row cap stays reliable).
    sample_scope: str = "all"
    price_only: bool = False
    spent_bytes: int = 0
    unpriced: int = 0
    query_bytes: dict[str, int] = field(default_factory=dict)
    sampled: set[str] = field(default_factory=set)

    def _is_sampled(self, dims: list[str]) -> bool:
        if not self.sample_filter or not self.meta:
            return False
        return any((ti := self.meta.time_info(d)) and ti[0] == self.sample_group for d in dims)

    def count_many(
        self,
        items: list[tuple[str, list[str], dict[str, str]]],
        progress: Callable[[str], None] | None = None,
        label: Callable[[str], str] | None = None,
    ) -> tuple[dict[str, int], dict[str, str]]:
        """items: (key, dims, filters). Prices the whole batch first, then runs it."""
        results: dict[str, int] = {}
        errors: dict[str, str] = {}
        planned: list[tuple[str, str, list[str]]] = []
        for key, dims, filters in items:
            if not dims:
                results[key] = 1  # zero-dimension table: one row, no query needed
                continue
            in_scope = self.sample_scope == "all" or self._is_sampled(dims)
            sample = self.sample_filter if in_scope else {}
            merged = {**self.base_filters, **sample, **filters}
            try:
                sql = self.client.run_inline(
                    sizing_body(self.model, self.explore, dims, merged), fmt="sql"
                )
                planned.append((key, count_sql(sql), dims))
            except LookerCliError as e:
                errors[key] = str(e)
        # 1) price every query (dry run, no data scanned)
        prices: dict[str, int] = {}
        if planned and self.supports_cost and self.connection:
            for key, sql, _ in planned:
                try:
                    est = self.client.cost_estimate(self.connection, sql)
                    prices[key] = int(est.get("cost") or 0)
                except (LookerCliError, ValueError, AttributeError):
                    if self.fallback_bytes:  # still budget-protected: assume full table
                        prices[key] = self.fallback_bytes
                    else:
                        self.unpriced += 1
        elif planned and self.fallback_bytes:
            prices = {key: self.fallback_bytes for key, _, _ in planned}
        else:
            self.unpriced += len(planned)
        total = sum(prices.values())
        if self.price_only:
            raise PriceOnly(total, len(planned), len(planned) - len(prices))
        if self.budget_bytes is not None and self.spent_bytes + total > self.budget_bytes:
            raise SizingBudgetExceeded(total, self.spent_bytes, self.budget_bytes, len(planned))
        if progress and prices:
            progress(f"pricing: {len(planned)} queries, {total / GB:,.2f} GB (dry run)")
        # 2) run
        for key, sql, dims in planned:
            try:
                n = _parse_count(self.client.run_sql(sql, model=self.model, fmt="json"))
            except (LookerCliError, ValueError) as e:
                errors[key] = str(e)
                continue
            self.spent_bytes += prices.get(key, 0)
            self.query_bytes[key] = prices.get(key, 0)
            if self._is_sampled(dims):
                n = round(n * self.scale)
                self.sampled.add(key)
            elif self.sample_filter and self.sample_scope == "all":
                self.sampled.add(key)  # sampled but not scalable: a lower bound
            results[key] = n
            if progress:
                tag = " (sampled, scaled)" if key in self.sampled else ""
                progress(f"{label(key) if label else key}: {n:,} rows{tag}")
        return results, errors


# ---- convenience wrappers --------------------------------------------------------------
def count_rows(
    client: LookerClient,
    model: str,
    explore: str,
    dims: list[str],
    filters: dict[str, str],
    base_filters: dict[str, str] | None = None,
    sizer: Sizer | None = None,
) -> int:
    sizer = sizer or Sizer(client, model, explore, base_filters=dict(base_filters or {}))
    res, err = sizer.count_many([("x", dims, filters)])
    if "x" in err:
        raise ValueError(err["x"])
    return res["x"]


def probe_cardinality(
    client: LookerClient,
    meta: ExploreMeta,
    model: str,
    explore: str,
    fields: list[str],
    progress: Callable[[str], None] | None = None,
    sizer: Sizer | None = None,
) -> tuple[dict[str, int], dict[str, str]]:
    """Distinct values per dimension (COUNT(*) over Looker's GROUP BY SQL).
    For time fields the key is 'group:timeframe'."""
    sizer = sizer or Sizer(client, model, explore, base_filters=sizing_filters(meta), meta=meta)
    items, seen = [], set()
    for f in sorted(set(fields)):
        ti = meta.time_info(f)
        key = f"{ti[0]}:{ti[1]}" if ti else f
        if key in seen:
            continue
        seen.add(key)
        items.append((key, [f], {}))
    return sizer.count_many(items, progress)


def estimate_tables(
    client: LookerClient,
    model: str,
    explore: str,
    tables: list[dict],
    progress: Callable[[str], None] | None = None,
    base_filters: dict[str, str] | None = None,
    sizer: Sizer | None = None,
) -> tuple[dict[str, int], dict[str, str]]:
    sizer = sizer or Sizer(client, model, explore, base_filters=dict(base_filters or {}))
    names = {spec_key(t["dimensions"], t["filters"]): t["name"] for t in tables}
    items = [
        (spec_key(t["dimensions"], t["filters"]), t["dimensions"], t["filters"]) for t in tables
    ]
    rows, errs = sizer.count_many(items, progress, label=lambda k: names.get(k, k))
    return rows, {names.get(k, k): v for k, v in errs.items()}
