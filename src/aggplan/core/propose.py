"""Propose wide (no filters) and scoped (filters baked in) aggregate tables."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

from aggplan.config import Config
from aggplan.core import rules
from aggplan.core.classify import ExploreMeta
from aggplan.core.coverage import TableSpec, covers, query_time_bearing
from aggplan.core.domains import slug
from aggplan.core.estimate import build_key, spec_key
from aggplan.core.shapes import USER_TIMEZONE, Excluded, Shape
from aggplan.core.timeframes import coarsest_common_source, finer_than, spine_rank
from aggplan.core.warehouse import partition_date
from aggplan.models import (
    AggTable,
    ApproxOpportunity,
    CostSummary,
    Coverage,
    DashboardImpact,
    ExcludedGroup,
    Materialization,
    NearMiss,
    Plan,
    Served,
    Summary,
    TableCost,
    TimezoneShare,
    UncoveredShape,
)

GB_BYTES = 1024**3

_RELATIVE_RE = re.compile(
    r"(\b\d+\s+(second|minute|hour|day|week|month|quarter|year|fiscal)s?\b)|"
    r"\b(today|yesterday|tomorrow|this|last|next|ago|now)\b",
    re.IGNORECASE,
)


@dataclass
class _WideBuilder:
    domain: str
    plain: set[str] = field(default_factory=set)
    time_needs: dict[str, set[str]] = field(default_factory=dict)
    measures: set[str] = field(default_factory=set)
    shapes: list[str] = field(default_factory=list)
    grains: dict[str, str] = field(default_factory=dict)


def _needs(shape: Shape, meta: ExploreMeta, required: list[str]):
    plain, tneeds = set(), defaultdict(set)
    for f in set(shape.dims) | set(shape.filter_fields) | set(required):
        ti = meta.time_info(f)
        if ti:
            tneeds[ti[0]].add(ti[1])
        elif meta.get(f):
            plain.add(f)
    return plain, tneeds


def row_cap(cfg: Config, base_rows: int | None) -> int:
    """Max rows for a wide table: absolute cap, tightened by the reduction factor."""
    cap = cfg.thresholds.max_rows_wide
    if base_rows and cfg.thresholds.min_reduction_factor > 0:
        cap = min(cap, int(base_rows / cfg.thresholds.min_reduction_factor))
    return max(cap, 1)


def _est_rows(plain, grains, cards: dict[str, int], base_rows: int | None = None) -> int | None:
    """Product of cardinalities (upper bound), capped at the base row count."""
    total = 1
    for f in plain:
        if f not in cards:
            return None
        total *= max(cards[f], 1)
    for g, tf in grains.items():
        key = f"{g}:{tf}"
        if key not in cards:
            return None
        total *= max(cards[key], 1)
    return min(total, base_rows) if base_rows else total


def _try_merge(
    b: _WideBuilder,
    shape: Shape,
    meta,
    required,
    cfg: Config,
    cards,
    cap: int,
    verified: dict[str, int] | None = None,
    pending: dict[str, tuple[float, list[str]]] | None = None,
    weight: float = 0.0,
) -> dict | None:
    plain, tneeds = _needs(shape, meta, required)
    new_plain = b.plain | plain
    new_needs = {g: set(v) for g, v in b.time_needs.items()}
    for g, tfs in tneeds.items():
        new_needs.setdefault(g, set()).update(tfs)
    grains = {}
    for g, tfs in new_needs.items():
        avail = set(meta.groups.get(g, {}))
        src = coarsest_common_source(tfs, avail)
        if src is None or finer_than(src, cfg.thresholds.max_time_grain):
            return None
        grains[g] = src
    if len(new_plain) + len(grains) > cfg.thresholds.max_dims_wide:
        return None
    dims = sorted(set(new_plain) | {meta.groups[g][tf] for g, tf in grains.items()})
    key = spec_key(dims, {})
    if verified and key in verified:
        # A real COUNT(*) from `estimate` beats the independence-assuming product.
        return (
            {"plain": new_plain, "needs": new_needs, "grains": grains}
            if verified[key] <= cap
            else None
        )
    est = _est_rows(new_plain, grains, cards, cards.get("__base_rows__"))
    if est is not None and est > cap:
        # The product of cardinalities is an upper bound; real data is usually far
        # sparser. Ask `estimate` to verify this combination with a real count.
        if pending is not None:
            prev = pending.get(key)
            pending[key] = (max(weight, prev[0] if prev else 0.0), dims)
        return None
    return {"plain": new_plain, "needs": new_needs, "grains": grains}


def _high_card_filter(shape: Shape, meta, cfg: Config, cards) -> bool:
    for f in shape.filter_fields:
        if meta.time_info(f):
            continue
        if cards.get(f, 0) > cfg.thresholds.max_filter_dim_cardinality:
            return True
    return False


def _too_wide_dim(shape: Shape, meta, cards, cap: int, excluded: set[str]) -> bool:
    """A single dimension that alone breaks the row cap (or was trimmed by estimate)."""
    for f in set(shape.dims) | set(shape.filter_fields):
        if f in excluded:
            return True
        if not meta.time_info(f) and cards.get(f, 0) > cap:
            return True
    return False


def build_wide(
    shapes,
    meta,
    cfg: Config,
    cards,
    required,
    cap: int | None = None,
    exclusions=None,
    verified: dict[str, int] | None = None,
    pending: dict | None = None,
    use_runtime: bool = True,
) -> list[TableSpec]:
    cap = cap or cfg.thresholds.max_rows_wide
    exclusions = exclusions or {}
    by_domain: dict[str, list[_WideBuilder]] = defaultdict(list)
    for s in shapes:
        if s.measure_class != rules.CLASS_ROLLUP or s.finer_than_cap:
            continue
        if _high_card_filter(s, meta, cfg, cards):
            continue
        if _too_wide_dim(s, meta, cards, cap, set(exclusions.get(s.domain, []))):
            continue
        placed = False
        for b in by_domain[s.domain]:
            m = _try_merge(
                b, s, meta, required, cfg, cards, cap, verified, pending, s.weight(use_runtime)
            )
            if m:
                b.plain, b.time_needs, b.grains = m["plain"], m["needs"], m["grains"]
                b.measures |= set(s.measures)
                b.shapes.append(s.shape_id)
                placed = True
                break
        if not placed:
            b = _WideBuilder(domain=s.domain)
            m = _try_merge(
                b, s, meta, required, cfg, cards, cap, verified, pending, s.weight(use_runtime)
            )
            if m is None:
                continue
            b.plain, b.time_needs, b.grains = m["plain"], m["needs"], m["grains"]
            b.measures |= set(s.measures)
            b.shapes.append(s.shape_id)
            by_domain[s.domain].append(b)
    out = []
    for builders in by_domain.values():
        for b in builders:
            dims = set(b.plain) | {meta.groups[g][tf] for g, tf in b.grains.items()}
            out.append(
                TableSpec(
                    "wide",
                    b.domain,
                    dims,
                    set(b.measures),
                    {},
                    set(required) & dims,
                    list(b.shapes),
                )
            )
    return out


def _scoped_ok(v, scoped_min: int, rt_min: float | None) -> bool:
    """A filter variant earns a scoped table by run count OR by DB runtime share
    (a few very slow tiles can matter more than many fast ones)."""
    return v.runs_db >= scoped_min or (rt_min is not None and v.runtime_db >= rt_min)


def _qualifying(s: Shape, scoped_min: int, rt_min, with_params: bool):
    """Groups of variants with the same filters (and parameter values when
    `with_params`) that together earn a scoped table; the timezone split is decided
    later (`assign_timezones`)."""
    groups: dict[str, list] = defaultdict(list)
    for v in s.variants:
        key = [v.filters, v.params] if with_params else v.filters
        groups[json.dumps(key, sort_keys=True)].append(v)
    out = []
    for vs in groups.values():
        total = _VariantSum(sum(v.runs_db for v in vs), sum(v.runtime_db for v in vs))
        if _scoped_ok(total, scoped_min, rt_min):
            out.append(vs)
    return out


@dataclass
class _VariantSum:
    runs_db: int
    runtime_db: float


def build_scoped(
    shapes, meta, cfg: Config, required, scoped_min: int, wide, cards, rt_min=None
) -> list[TableSpec]:
    out: list[TableSpec] = []
    req_dims = set(required)
    for s in shapes:
        if s.measure_class == rules.CLASS_EXACT:
            # Exact-match tables must mirror the query: no extra dimensions, and the
            # values of parameters the query passed (even ones no field reads) are baked
            # in as filters. always_filter fields are already in the query's filters.
            # Access-filter values are per user and can't be baked in: such tables are
            # flagged `access_filter` and left out of strict coverage.
            for vs in _qualifying(s, scoped_min, rt_min, with_params=True):
                v = vs[0]
                out.append(
                    TableSpec(
                        "scoped",
                        s.domain,
                        set(s.dims),
                        set(s.measures),
                        {**v.filters, **v.params},
                        set(),
                        [s.shape_id],
                        timezone=v.timezone,
                        exact=True,
                    )
                )
            continue
        good = [v for vs in _qualifying(s, scoped_min, rt_min, with_params=False) for v in vs]
        if not good:
            continue
        # Rollup shape: only needed if no wide table covers these variants.
        uncovered = [v for v in good if not any(covers(t, s, v, meta) for t in wide)]
        if not uncovered:
            continue
        merged = _merge_variants(uncovered, cfg, cards)
        for dims_extra, baked in merged:
            out.append(
                TableSpec(
                    "scoped",
                    s.domain,
                    set(s.dims) | dims_extra | req_dims,
                    set(s.measures),
                    baked,
                    req_dims,
                    [s.shape_id],
                )
            )
    return out


def _merge_variants(variants, cfg: Config, cards):
    """Variants that differ in <= 2 low-card fields collapse into one table."""
    if len(variants) == 1:
        return [(set(), dict(variants[0].filters))]
    keys = set().union(*(v.filters.keys() for v in variants))
    differing = {k for k in keys if len({v.filters.get(k) for v in variants}) > 1}
    max_card = cfg.thresholds.max_filter_dim_cardinality
    if len(differing) <= 2 and all(cards.get(k, 0) <= max_card for k in differing):
        common = {k: variants[0].filters[k] for k in keys - differing if k in variants[0].filters}
        return [(differing, common)]
    return [(set(), dict(v.filters)) for v in variants]


def _grain_label(t: TableSpec, meta: ExploreMeta) -> str:
    tcols = t.time_columns(meta)
    if not tcols:
        return "none"
    finest = min((tf for tfs in tcols.values() for tf in tfs), key=spine_rank)
    return finest


def _name(t: TableSpec, explore: str, meta: ExploreMeta, used: set[str], shapes_by_id=None) -> str:
    grain = _grain_label(t, meta)
    if t.kind == "wide":
        parts = [explore, t.domain, grain, "wide"]
    else:
        # Name scoped tables after what they answer (their main measure); filter
        # values are often shared dashboard defaults and make poor names.
        src = [shapes_by_id[i] for i in t.source_shapes if shapes_by_id and i in shapes_by_id]
        queried = sorted({m for s in src for m in s.queried_measures}, key=lambda m: (len(m), m))
        if queried:
            fslug = slug(queried[0].split(".")[-1], 28)
        elif t.filters:
            fparts = [f"{k.split('.')[-1]}_{v}" for k, v in sorted(t.filters.items())]
            fslug = slug("_".join(fparts), 28)
        else:
            fslug = "exact"
        parts = [explore, t.domain, grain, f"scoped_{fslug}"]
    # Per-timezone copies must be told apart: suffix the named timezone (kept even
    # when the rest of the name is truncated).
    tz_sfx = (
        "__tz_" + slug(t.timezone.split("/")[-1], 20) if t.timezone and t.time_bearing(meta) else ""
    )
    if slug(t.domain) == slug(explore):
        parts.pop(1)
    base = "__".join(slug(p, 60) for p in parts)
    if len(base) + len(tz_sfx) > 64:
        h = hashlib.sha1((base + tz_sfx).encode()).hexdigest()[:6]
        base = base[: 57 - len(tz_sfx)].rstrip("_") + "_" + h
    base += tz_sfx
    name, i = base, 2
    while name in used:
        name = f"{base[:60]}_{i}"
        i += 1
    used.add(name)
    return name


def _units(shapes):
    for s in shapes:
        for vi, v in enumerate(s.variants):
            yield s, vi, v


def _cov_add(c: Coverage, s, v, new_shape: bool):
    c.variants += 1
    c.shapes += 1 if new_shape else 0
    c.runs_total += v.runs_total
    c.db_runs += v.runs_db
    c.db_runtime_s += v.runtime_db


def _tz_split(t: TableSpec, shapes, meta, use_runtime) -> dict[str, list[float]]:
    """Per query timezone: [weight, db_runs, db_runtime] of the time-bearing units
    `t` would cover if timezones didn't matter (time-free queries match any tz)."""
    out: dict[str, list[float]] = defaultdict(lambda: [0.0, 0, 0.0])
    for s, _, v in _units(shapes):
        if query_time_bearing(s, v, meta) and covers(t, s, v, meta, check_tz=False):
            acc = out[v.timezone]
            acc[0] += v.runtime_db if use_runtime else v.runs_db
            acc[1] += v.runs_db
            acc[2] += v.runtime_db
    return out


def _spec_key(t: TableSpec, meta: ExploreMeta):
    tz = t.timezone if t.time_bearing(meta) else None
    return (
        t.kind,
        frozenset(t.dims),
        frozenset(t.measures),
        tuple(sorted(t.filters.items())),
        frozenset(t.required),
        tz,
    )


def assign_timezones(
    cands: list[TableSpec], shapes, meta, use_runtime, scoped_min: int, rt_min=None
) -> list[TableSpec]:
    """One timezone per time-bearing table: the dominant one (by weight) among the
    queries it could serve. A copy per other timezone is added when that timezone's
    queries alone pass the scoped thresholds (selection then decides on marginal
    gain). `user_timezone` (per-user time zones) never gets a table: Looker needs
    one per actual user timezone. Identical candidates are dropped."""
    out: list[TableSpec] = []
    seen: set = set()

    def add(t: TableSpec) -> None:
        k = _spec_key(t, meta)
        if k not in seen:
            seen.add(k)
            out.append(t)

    for t in cands:
        if not t.time_bearing(meta):
            t.timezone = ""
            add(t)
            continue
        split = {
            tz: w
            for tz, w in _tz_split(t, shapes, meta, use_runtime).items()
            if tz != USER_TIMEZONE
        }
        # No named-timezone time queries (only time-free or user_timezone ones):
        # connection default; selection drops it if it serves nothing.
        order = sorted(split, key=lambda tz: (-split[tz][0], tz)) or [""]
        t.timezone = order[0]
        add(t)
        for tz in order[1:]:
            if _scoped_ok(_VariantSum(int(split[tz][1]), split[tz][2]), scoped_min, rt_min):
                add(
                    TableSpec(
                        t.kind,
                        t.domain,
                        set(t.dims),
                        set(t.measures),
                        dict(t.filters),
                        set(t.required),
                        list(t.source_shapes),
                        timezone=tz,
                        exact=t.exact,
                    )
                )
    return out


def _access_excluded(t: TableSpec, meta: ExploreMeta) -> bool:
    """Exact tables can't carry per-user access-filter values (no extra dimensions),
    unless every access-filter field is already one of their dimensions."""
    fields = set(getattr(meta, "access_filter_fields", None) or [])
    return t.exact and bool(fields) and not fields <= t.dims


def select_tables(cands, shapes, meta, cfg: Config, use_runtime, total_weight):
    """Greedy by marginal strict-covered weight until max_tables / target coverage.

    Tables left out of the strict total (access_filter) rank after every table that
    adds to it, by the strict coverage they would add if validated."""
    unit_cov = {
        id(t): {(s.shape_id, vi) for s, vi, v in _units(shapes) if covers(t, s, v, meta)}
        for t in cands
    }
    counted = {id(t): set() if _access_excluded(t, meta) else unit_cov[id(t)] for t in cands}
    weights = {
        (s.shape_id, vi): (v.runtime_db if use_runtime else v.runs_db)
        for s, vi, v in _units(shapes)
    }
    chosen, covered, covered_any = [], set(), set()
    remaining = list(cands)

    def key(t):
        return (
            sum(weights[u] for u in counted[id(t)] - covered),
            sum(weights[u] for u in unit_cov[id(t)] - covered_any),
            t.kind == "wide",
            -len(t.dims),
        )

    while remaining and len(chosen) < cfg.thresholds.max_tables:
        best = max(remaining, key=key)
        gain, gain_any = key(best)[:2]
        if gain <= 0 and gain_any <= 0:
            break
        chosen.append(best)
        covered |= counted[id(best)]
        covered_any |= unit_cov[id(best)]
        remaining.remove(best)
        if total_weight and 100.0 * sum(weights[u] for u in covered) / total_weight >= (
            cfg.thresholds.target_coverage
        ):
            break
    return chosen, unit_cov


def _tz_label(tz: str) -> str:
    return tz or "connection default"


def _tz_notes(t: TableSpec, meta: ExploreMeta, split: dict[str, list[float]]) -> list[str]:
    if not t.time_bearing(meta):
        return []
    if t.timezone:
        notes = [f'Timezone: set `timezone: "{t.timezone}"` in the aggregate_table query.']
    else:
        notes = [
            (
                "Timezone: leave `timezone` unset (these queries run in the connection's "
                "default query time zone)."
            )
        ]
    other = {tz: w for tz, w in split.items() if tz != t.timezone}
    if other:
        runs = int(sum(w[1] for w in other.values()))
        rt = sum(w[2] for w in other.values())
        names = ", ".join(_tz_label(tz) for tz in sorted(other))
        notes.append(
            f"{runs:,} runs / {rt:,.1f}s use other timezones ({names}) and are not covered "
            "by this table."
        )
    if USER_TIMEZONE in other:
        notes.append(
            f"{int(other[USER_TIMEZONE][1]):,} of those runs use per-user time zones "
            "(`user_timezone`): Looker needs one aggregate table per user time zone "
            '(aggregate awareness docs, "Time zone factors").'
        )
    return notes


def _notes(t: TableSpec, shapes_by_id, meta: ExploreMeta, cards) -> list[str]:
    notes = []
    rel = [f"{k}: {v}" for k, v in t.filters.items() if _RELATIVE_RE.search(v)]
    if rel:
        notes.append(
            "Relative date filter (" + "; ".join(rel) + "): use a datagroup that rebuilds at "
            "least daily so the window stays accurate."
        )
    if t.required:
        notes.append(
            "Includes fields required by always_filter/conditionally_filter/access filters: "
            + ", ".join(sorted(t.required))
        )
    src = [shapes_by_id[s] for s in t.source_shapes if s in shapes_by_id]
    if any(s.measure_class == rules.CLASS_EXACT for s in src):
        notes.append(
            "Exact-match measures: Looker only uses this table when a query's dimensions, "
            "measures, filters and timezone match it exactly."
        )
    if _access_excluded(t, meta):
        notes.append(
            "Access filters (" + ", ".join(meta.access_filter_fields) + ") apply per user; an "
            "exact-match table can't bake in their values or add them as dimensions, so Looker "
            "will likely not use it. Not counted in strict coverage. Consider "
            "allow_approximate_optimization (HLL) so a wide table with the access-filter "
            "dimensions can serve these queries, or build one table per attribute value."
        )
    if any("fanout" in s.reasons for s in src):
        notes.append(
            "Join fan-out: some measures use symmetric aggregates; they are kept exact-match."
        )
    ignored = sorted(
        {
            p
            for s in src
            for r in s.reasons
            if r.startswith("ignored_parameter:")
            for p in r.split(":", 1)[1].split(",")
        }
    )
    if ignored:
        baked = sorted(p for p in ignored if p in t.filters)
        notes.append(
            "Queries also pass parameter(s) " + ", ".join(ignored) + " that none of their "
            "fields read"
            + (" (their observed values are baked into the filters)" if baked else "")
            + "; confirm on a dev branch that Looker still picks this table "
            "(SQL tab comment) when they are present."
        )
    derived = sorted(
        {m for s in src for m in s.queried_measures if meta.get(m) and meta.get(m).type == "number"}
    )
    blocks = sorted(
        {b for m in derived for b in meta.measure_class(m).leaves if b != m and b in t.measures}
    )
    if blocks:
        notes.append(
            "Includes building-block measures "
            + ", ".join(blocks)
            + " (for number measures "
            + ", ".join(derived)
            + ")"
        )
    return notes


def build_plan(
    shapes: list[Shape],
    excluded: list[Excluded],
    meta: ExploreMeta,
    cfg: Config,
    use_runtime: bool,
    queries_count: int,
    totals: dict,
    timezones: list[str],
    cards: dict[str, int] | None = None,
    est_rows: dict[str, int] | None = None,
    base_rows: int | None = None,
    wide_exclusions: dict[str, list[str]] | None = None,
    warehouse: dict | None = None,
    sampled: set[str] | None = None,
    tz_distribution: list[dict] | None = None,
    window: dict | None = None,
    near_misses: list[Shape] | None = None,
    costs: dict | None = None,
    sources: dict[str, list[tuple]] | None = None,
) -> Plan:
    """`sources`: query id -> [(kind, id, title, db_runs, db_runtime_s)] for attribution."""
    warehouse = warehouse or {}
    window = window or {}
    window_days = window.get("window_days")
    costs = costs or {}
    sampled = sampled or set()
    cards = dict(cards or {})
    est_rows = est_rows or {}
    if base_rows:
        cards["__base_rows__"] = base_rows
    cap = row_cap(cfg, base_rows)
    required = [f for f in meta.required_fields if meta.get(f)]
    total_db_runs = totals.get("db_runs", 0)
    scoped_min = max(
        cfg.thresholds.min_runs_scoped,
        math.ceil(total_db_runs * cfg.thresholds.min_scoped_pct / 100.0),
    )
    total_weight = totals["db_runtime_s"] if use_runtime else float(total_db_runs)

    pending: dict[str, tuple[float, list[str]]] = {}
    rt_min = (
        totals["db_runtime_s"] * cfg.thresholds.min_scoped_runtime_pct / 100.0
        if use_runtime and cfg.thresholds.min_scoped_runtime_pct > 0
        else None
    )
    wide = build_wide(
        shapes, meta, cfg, cards, required, cap, wide_exclusions, est_rows, pending, use_runtime
    )
    wide = assign_timezones(wide, shapes, meta, use_runtime, scoped_min, rt_min)
    scoped = build_scoped(shapes, meta, cfg, required, scoped_min, wide, cards, rt_min)
    scoped = assign_timezones(scoped, shapes, meta, use_runtime, scoped_min, rt_min)
    chosen, unit_cov = select_tables(wide + scoped, shapes, meta, cfg, use_runtime, total_weight)

    shapes_by_id = {s.shape_id: s for s in shapes}
    # How heavily each field is filtered on (DB runtime or runs) -> cluster_keys order.
    filter_weight: dict[str, float] = defaultdict(float)
    for s in shapes:
        for v in s.variants:
            for f in v.filters:
                filter_weight[f] += v.runtime_db if use_runtime else v.runs_db
    used: set[str] = set()
    tables: list[AggTable] = []
    attributed: dict[tuple, list] = {}  # source -> [marginal runs, runtime, tables]
    covered_units: set = set()  # strict, counted (summary)
    optimistic_units: set = set()
    for prio, t in enumerate(chosen, start=1):
        t.name = _name(t, meta.name or cfg.explore or "explore", meta, used, shapes_by_id)
        excluded_strict = _access_excluded(t, meta)
        cov, marg, sup = Coverage(), Coverage(), Coverage()
        seen_s, seen_m, seen_x = set(), set(), set()
        examples = []
        marg_units: list = []
        cov_units: list = []
        reasons: set[str] = set()
        sup_units = set()
        for s, vi, v in _units(shapes):
            u = (s.shape_id, vi)
            strict = u in unit_cov[id(t)]
            if strict or covers(t, s, v, meta, mode="superset"):
                sup_units.add(u)
                _cov_add(sup, s, v, s.shape_id not in seen_x)
                seen_x.add(s.shape_id)
                if v.params:
                    reasons.add("ignored_parameter")
                if (
                    not strict
                    and s.measure_class == rules.CLASS_EXACT
                    and set(s.measures) != t.measures
                ):
                    reasons.add("exact_measure_subset")
            if not strict:
                continue
            _cov_add(cov, s, v, s.shape_id not in seen_s)
            seen_s.add(s.shape_id)
            cov_units.append((s, v))
            if not excluded_strict and u not in covered_units:
                _cov_add(marg, s, v, s.shape_id not in seen_m)
                seen_m.add(s.shape_id)
                marg_units.append((s, v))
            if len(examples) < 5:
                examples.extend(v.query_ids[:1])
        if not excluded_strict:
            covered_units |= unit_cov[id(t)]
        optimistic_units |= sup_units
        split = _tz_split(t, shapes, meta, use_runtime) if t.time_bearing(meta) else {}
        if any(tz != t.timezone for tz in split):
            reasons.add("multi_timezone")
        if excluded_strict:
            reasons.add("access_filter")
        grain = _grain_label(t, meta)
        n_est = est_rows.get(spec_key(sorted(t.dims), t.filters))
        est = (
            n_est
            if n_est is not None
            else (
                _est_rows(
                    {d for d in t.dims if not meta.time_info(d)},
                    {
                        meta.time_info(d)[0]: meta.time_info(d)[1]
                        for d in t.dims
                        if meta.time_info(d)
                    },
                    cards,
                    base_rows,
                )
            )
        )
        key = spec_key(sorted(t.dims), t.filters)
        src = (
            ("sampled" if key in sampled else "estimate")
            if n_est is not None
            else ("probe" if est is not None else "unknown")
        )
        if not t.dims:
            est, src = 1, "estimate"
        notes = _tz_notes(t, meta, split) + _notes(t, shapes_by_id, meta, cards)
        mat = _materialization(t, est, meta, cfg, warehouse, filter_weight, notes)
        if est is None:
            notes.append("Size unknown: run `aggplan estimate` to get a real row count.")
        elif t.kind == "wide" and est > cap:
            notes.append(
                f"Estimated {est:,} rows exceeds the wide-table cap ({cap:,}"
                + (
                    f" = base {base_rows:,} / {cfg.thresholds.min_reduction_factor:g}"
                    if base_rows and cap < cfg.thresholds.max_rows_wide
                    else ""
                )
                + "): run `aggplan estimate --yes` to trim the highest-cardinality dimension."
            )
        rpd = round(marg.db_runs / window_days, 2) if window_days else None
        low = rpd is not None and rpd < cfg.thresholds.min_runs_per_day
        if low:
            notes.append(
                f"Low usage: adds ~{rpd:g} DB runs/day (< thresholds.min_runs_per_day = "
                f"{cfg.thresholds.min_runs_per_day:g}); consider skipping it or a rarely "
                "firing datagroup."
            )
        tcost = _table_cost(t, est, mat, meta, cfg, warehouse, marg_units, costs, window_days)
        total_attr = _attribute(cov_units, sources) if sources is not None else {}
        marg_attr = _attribute(marg_units, sources) if sources is not None else {}
        for k, (r, rt_, _) in marg_attr.items():
            agg = attributed.setdefault(k, [0.0, 0.0, set()])
            agg[0] += r
            agg[1] += rt_
        for k, (r, _, _) in total_attr.items():
            if r > 0:
                attributed.setdefault(k, [0.0, 0.0, set()])[2].add(t.name)
        serves = _serves(total_attr, marg_attr, cfg.thresholds.max_serves, use_runtime)
        rf = round(base_rows / est, 1) if (base_rows and est) else None
        if rf is not None and t.kind == "scoped" and rf < cfg.thresholds.min_reduction_factor:
            notes.append(
                f"Only {rf:g}x smaller than the base table; the filters may not reduce data enough "
                "to be worth materializing."
            )
        tables.append(
            AggTable(
                name=t.name,
                type=t.kind,
                domain=t.domain,
                priority=prio,
                dimensions=sorted(t.dims),
                measures=sorted(t.measures),
                filters=dict(sorted(t.filters.items())),
                time_grain=None if grain == "none" else grain,
                timezone=(t.timezone or None) if t.time_bearing(meta) else None,
                coverage=cov,
                marginal_coverage=marg,
                superset_coverage=sup,
                runs_per_day=rpd,
                avg_db_runtime_s=round(marg.db_runtime_s / marg.db_runs, 2)
                if marg.db_runs
                else None,
                low_usage=low,
                serves=serves,
                why=_why(serves, cov, tcost, window_days),
                cost=tcost,
                match_confidence="needs_dev_check" if reasons else "high",
                confidence_reasons=sorted(reasons),
                est_rows=est,
                est_rows_source=src,
                reduction_factor=rf,
                materialization=mat,
                notes=notes,
                example_query_ids=examples[:5],
            )
        )

    weights = {(s.shape_id, vi): v for s, vi, v in _units(shapes)}
    weights_by_unit = weights
    cov_runs = sum(weights[u].runs_db for u in covered_units)
    cov_rt = sum(weights[u].runtime_db for u in covered_units)
    running: set = set()
    for t, at in zip(chosen, tables, strict=True):
        if not _access_excluded(t, meta):
            running |= unit_cov[id(t)]
        rr = sum(weights_by_unit[u].runs_db for u in running)
        rt = sum(weights_by_unit[u].runtime_db for u in running)
        at.cumulative_db_runs_pct = round(100.0 * rr / total_db_runs, 1) if total_db_runs else 0.0
        tot = totals.get("db_runtime_s") or 0.0
        at.cumulative_db_runtime_pct = round(100.0 * rt / tot, 1) if tot else 0.0
    opt = covered_units | optimistic_units
    opt_runs = sum(weights[u].runs_db for u in opt)
    opt_rt = sum(weights[u].runtime_db for u in opt)
    tot_rt = totals.get("db_runtime_s") or 0.0
    summary = Summary(
        queries=queries_count,
        shapes=len(shapes),
        total_runs=int(totals.get("runs_total", 0)),
        db_runs=int(total_db_runs),
        db_runtime_s=round(float(totals.get("db_runtime_s", 0.0)), 3),
        eligible_db_runs=sum(s.runs_db for s in shapes),
        eligible_db_runtime_s=round(sum(s.runtime_db for s in shapes), 3),
        covered_db_runs=int(cov_runs),
        covered_db_runtime_s=round(cov_rt, 3),
        covered_db_runs_pct=round(100.0 * cov_runs / total_db_runs, 1) if total_db_runs else 0.0,
        covered_db_runtime_pct=round(100.0 * cov_rt / tot_rt, 1) if tot_rt else 0.0,
        optimistic_covered_db_runs=int(opt_runs),
        optimistic_covered_db_runtime_s=round(opt_rt, 3),
        optimistic_covered_db_runs_pct=round(100.0 * opt_runs / total_db_runs, 1)
        if total_db_runs
        else 0.0,
        optimistic_covered_db_runtime_pct=round(100.0 * opt_rt / tot_rt, 1) if tot_rt else 0.0,
    )

    return Plan(
        model=cfg.model or meta.model or "",
        explore=cfg.explore or meta.name or "",
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        window_days=window.get("window_days"),
        window_start=window.get("start"),
        window_end=window.get("end"),
        dialect=meta.dialect,
        query_timezones=timezones,
        timezone_distribution=[TimezoneShare(**d) for d in (tz_distribution or [])],
        required_fields=required,
        base_rows=base_rows,
        row_cap_wide=cap,
        warehouse=_warehouse_summary(warehouse),
        wide_exclusions={k: sorted(v) for k, v in (wide_exclusions or {}).items()},
        pending_size_checks=[
            dims for _, dims in sorted(pending.values(), key=lambda wd: (-wd[0], wd[1]))
        ],
        thresholds={
            **cfg.thresholds.model_dump(),
            "effective_min_runs_scoped": scoped_min,
            "effective_min_runtime_scoped_s": round(rt_min, 1) if rt_min is not None else None,
        },
        summary=summary,
        aggregate_tables=tables,
        approx_opportunities=_approx(shapes, covered_units, meta, use_runtime),
        uncovered_top_shapes=_uncovered(
            shapes, covered_units, scoped_min, use_runtime, rt_min, chosen=chosen, meta=meta
        ),
        excluded=_excluded_groups(excluded),
        nearest_misses=_near_misses(near_misses or [], use_runtime),
        cost_summary=_cost_summary(tables, costs, cfg, window_days),
        dashboards_affected=[
            DashboardImpact(
                id=k[1],
                kind=k[0],
                title=k[2],
                tables=sorted(v[2], key=lambda n: [t.name for t in tables].index(n)),
                covered_db_runs=round(v[0], 1),
                covered_db_runtime_s=round(v[1], 1),
            )
            for k, v in sorted(attributed.items(), key=lambda kv: (-kv[1][1], -kv[1][0], kv[0]))
            if k[0] in ("dashboard", "lookml_dashboard") and v[0] > 0
        ],
        attribution_note=_attribution_note(sources, window),
    )


UNATTRIBUTED = ("other", "", "unattributed")


def _attribution_note(sources, window: dict) -> str:
    if sources is None:
        return (
            "No per-query source data (history came from a file without dashboard, look "
            "or source columns), so `serves` is empty."
        )
    info = window.get("sources") or {}
    if info.get("truncated"):
        chunks = ", ".join(info.get("truncated_chunks") or []) or "the window"
        return (
            f"The sources query hit ingest.chunk_row_limit ({chunks}), so some queries have "
            "no source data and count as `unattributed`; lower --chunk-days and re-ingest."
        )
    return ""


def _attribute(units, sources: dict[str, list[tuple]] | None) -> dict[tuple, list]:
    """Split each variant's DB runs/runtime over the sources of its query ids, in
    proportion to their DB runs (runtime by DB runtime), so the parts add up to the
    variant's coverage. Variants without source data go to `unattributed`."""
    out: dict[tuple, list] = {}

    def add(key, runs, rt, qid=None):
        acc = out.setdefault(key, [0.0, 0.0, set()])
        acc[0] += runs
        acc[1] += rt
        if qid:
            acc[2].add(qid)

    for _, v in units:
        rows = [(q, r) for q in v.query_ids for r in (sources or {}).get(q, [])]
        tot_r = sum(r[3] for _, r in rows)
        tot_t = sum(r[4] for _, r in rows)
        if not rows or (tot_r <= 0 and tot_t <= 0):
            add(UNATTRIBUTED, v.runs_db, v.runtime_db)
            continue
        for q, (kind, sid, title, runs, rt) in rows:
            sr = runs / tot_r if tot_r > 0 else 0.0
            st = rt / tot_t if tot_t > 0 else sr
            add((kind, sid, title), v.runs_db * sr, v.runtime_db * st, q)
    return out


def _serves(total: dict, marginal: dict, n: int, use_runtime: bool) -> list[Served]:
    ranked = sorted(total.items(), key=lambda kv: (-(kv[1][1] if use_runtime else kv[1][0]), kv[0]))
    out = []
    # Sources whose runs were all cache hits get no DB runs: not worth listing.
    ranked = [kv for kv in ranked if kv[1][0] > 0]
    for (kind, sid, title), (runs, rt, qids) in ranked[: max(n, 0)]:
        m = marginal.get((kind, sid, title), [0.0, 0.0, set()])
        out.append(
            Served(
                kind=kind,
                id=sid,
                title=title,
                queries=len(qids),
                db_runs=round(runs, 1),
                db_runtime_s=round(rt, 1),
                marginal_db_runs=round(m[0], 1),
                marginal_db_runtime_s=round(m[1], 1),
            )
        )
    return out


def _fmt_bytes(n: float) -> str:
    for unit, div in (("TB", 1024**4), ("GB", 1024**3), ("MB", 1024**2), ("KB", 1024)):
        if n >= div:
            return f"{n / div:,.1f} {unit}"
    return f"{n:,.0f} B"


def _source_label(s: Served) -> str:
    if s.kind in ("dashboard", "lookml_dashboard"):
        return f"*{s.title or 'dashboard ' + s.id}*"
    if s.kind == "look":
        return f"Look *{s.title or s.id}*"
    if s.kind == "explore":
        return "ad-hoc Explore"
    if s.kind == "api":
        return f"API ({s.title or s.id})"
    return s.title or "other sources"


def _why(serves: list[Served], cov: Coverage, cost: TableCost | None, window_days) -> str:
    parts = []
    named = [s for s in serves if s.kind != "other" or s.title != "unattributed"][:2]
    if named:
        bits = []
        for s in named:
            rate = (
                f"{s.db_runs / window_days:.2g} runs/day"
                if window_days
                else f"{s.db_runs:g} DB run{'' if s.db_runs == 1 else 's'}"
            )
            q = f"{s.queries} quer{'y' if s.queries == 1 else 'ies'} on " if s.queries else ""
            bits.append(f"{q}{_source_label(s)} ({rate})")
        more = len([s for s in serves if s not in named])
        parts.append(
            "Serves " + " and ".join(bits) + (f", plus {more} more source(s)" if more else "")
        )
    if cov.db_runs:
        avg = cov.db_runtime_s / cov.db_runs
        parts.append(f"avg {avg:,.0f} s per DB run" if avg >= 10 else f"avg {avg:.1f} s per DB run")
    if cost and cost.bytes_per_run_before is not None and cost.bytes_per_run_after is not None:
        parts.append(
            f"replaces ~{_fmt_bytes(cost.bytes_per_run_before)}/run with "
            f"~{_fmt_bytes(cost.bytes_per_run_after)}"
        )
    if not parts:
        return ""
    text = "; ".join(parts)
    return text[0].upper() + text[1:] + "."


BQ_MIN_BYTES = 10 * 1024**2  # BigQuery on-demand bills at least 10 MB per table read


def builds_per_window(freq: str, days: float) -> float:
    return {"hourly": 24.0 * days, "daily": float(days), "weekly": days / 7.0, "static": 1.0}.get(
        freq, float(days)
    )


def _row_width(t: TableSpec, meta: ExploreMeta) -> int:
    w = 0
    for d in t.dims:
        f = meta.get(d)
        w += 32 if (f and (f.type or "string") == "string") else 8
    return w + 8 * len(t.measures)


def _table_cost(t, est, mat, meta, cfg: Config, wh: dict, marg_units, costs, window_days):
    if not costs.get("supported"):
        return None
    shape_bytes = costs.get("shape_bytes") or {}
    build_bytes = costs.get("build_bytes") or {}
    c = TableCost()
    notes = []
    priced = [(s, v) for s, v in marg_units if s.shape_id in shape_bytes]
    c.priced_db_runs = sum(v.runs_db for _, v in priced)
    c.unpriced_db_runs = sum(v.runs_db for _, v in marg_units) - c.priced_db_runs
    if c.priced_db_runs:
        before_total = sum(shape_bytes[s.shape_id] * v.runs_db for s, v in priced)
        c.bytes_per_run_before = int(before_total / c.priced_db_runs)
    if est is not None:
        after = est * _row_width(t, meta)
        c.bytes_per_run_after = (
            max(after, BQ_MIN_BYTES) if meta.dialect and "bigquery" in (meta.dialect) else after
        )
    if c.bytes_per_run_before is not None and c.bytes_per_run_after is not None:
        c.query_bytes_avoided = sum(
            max(shape_bytes[s.shape_id] - c.bytes_per_run_after, 0) * v.runs_db for s, v in priced
        )
    full = build_bytes.get(build_key(t.dims, t.measures, t.filters))
    days = window_days or cfg.ingest.days
    freq = cfg.warehouse.build_frequency
    first = partition_date(wh.get("first_partition"))
    last = partition_date(wh.get("last_partition"))
    if _static_filters(t, meta, last):
        # Closed past range: the materialization advice is to build it once.
        freq = "static"
        notes.append("closed past-range filters: costed as a single build")
    if full is not None:
        c.build_bytes_full = int(full)
        builds = builds_per_window(freq, days)
        c.builds_per_window = round(builds, 2)
        span = ((last - first).days + 1) if (first and last) else None
        if mat.increment_key and span and freq != "static":
            g = grain_days((meta.time_info(mat.increment_key) or (None, "date"))[1])
            window_frac = min(1.0, ((mat.increment_offset or 0) + 1) * g / span)
            c.build_bytes_incremental = int(full * window_frac)
            c.build_bytes = int(full + max(builds - 1, 0) * c.build_bytes_incremental)
        else:
            c.build_bytes = int(full * builds)
        runs = sum(v.runs_db for _, v in marg_units)
        c.runs_per_build = round(runs / builds, 2) if builds else None
        if c.query_bytes_avoided is not None:
            c.net_bytes = int(c.query_bytes_avoided - c.build_bytes)
            per_run = c.query_bytes_avoided / c.priced_db_runs if c.priced_db_runs else 0
            if per_run > 0:
                c.payback_runs_per_build = math.ceil((c.build_bytes / builds) / per_run)
    if c.unpriced_db_runs:
        notes.append(f"{c.unpriced_db_runs} DB runs unpriced (re-run `aggplan estimate`)")
    if full is None:
        notes.append("build not priced")
    if window_days is None:
        notes.append(f"window unknown (file input): assumed {days} days")
    c.note = "; ".join(notes)
    return c


def _cost_summary(
    tables: list[AggTable], costs: dict, cfg: Config, window_days
) -> CostSummary | None:
    if not costs:
        return None
    s = CostSummary(
        supported=bool(costs.get("supported")),
        window_days=window_days or cfg.ingest.days,
        build_frequency=cfg.warehouse.build_frequency,
        dry_runs=int(costs.get("dry_runs") or 0),
        note=costs.get("note") or "",
    )
    for t in tables:
        if t.cost is None:
            continue
        s.query_bytes_avoided += t.cost.query_bytes_avoided or 0
        s.build_bytes += t.cost.build_bytes or 0
    s.net_bytes = s.query_bytes_avoided - s.build_bytes
    return s


def _near_misses(below: list[Shape], use_runtime: bool, limit: int = 10) -> list[NearMiss]:
    ranked = sorted(below, key=lambda s: (-s.weight(use_runtime), -s.runs_db, s.shape_id))
    return [
        NearMiss(
            shape_id=s.shape_id,
            dimensions=sorted(s.dims),
            measures=sorted(s.queried_measures),
            filter_fields=sorted(s.filter_fields),
            measure_class=s.measure_class,
            db_runs=int(s.runs_db),
            db_runtime_s=round(s.runtime_db, 3),
            min_runs_any_to_admit=max(int(s.runs_db), 1),
        )
        for s in ranked[:limit]
    ]


def _partition_dim(t: TableSpec, meta: ExploreMeta, pf: dict) -> str | None:
    fields, group = set(pf.get("fields") or []), pf.get("group")
    for d in sorted(t.dims):
        ti = meta.time_info(d)
        if d in fields or (group and ti and ti[0] == group):
            return d
    return None


def _partition_filtered(t: TableSpec, meta: ExploreMeta, pf: dict) -> bool:
    fields, group = set(pf.get("fields") or []), pf.get("group")
    for f in t.filters:
        ti = meta.time_info(f)
        if f in fields or (group and ti and ti[0] == group):
            return True
    return False


# Approximate days per timeframe unit (for increment_offset and partition counts).
GRAIN_DAYS = {
    "hour": 1 / 24,
    "time": 1 / 24,
    "date": 1,
    "day": 1,
    "week": 7,
    "month": 30,
    "fiscal_month": 30,
    "quarter": 91,
    "fiscal_quarter": 91,
    "year": 365,
    "fiscal_year": 365,
}
_DATE_RE = re.compile(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})")


def grain_days(tf: str | None) -> float:
    if not tf:
        return 1.0
    if tf.startswith("minute"):
        return 1 / 1440
    return GRAIN_DAYS.get(tf, 1.0)


def _closed_range_end(expr: str):
    """Exclusive end date of an absolute Looker date filter, or None when the range
    is relative or open-ended ("after ...", "7 days")."""
    from datetime import date, timedelta

    e = expr.strip().lower()
    if _RELATIVE_RE.search(e) or "after" in e or "," in e or not e:
        return None
    dates = [date(int(y), int(m), int(d)) for y, m, d in _DATE_RE.findall(e)]
    if not dates:
        return None
    if " to " in e or e.startswith("before"):
        return dates[-1]
    if len(dates) == 1:
        return dates[0] + timedelta(days=1)
    return None


def _static_filters(t: TableSpec, meta: ExploreMeta, last) -> bool:
    """Every baked time filter is an absolute range that ends before the newest
    partition: the table's data never changes."""
    if last is None:
        return False
    tfs = [v for k, v in t.filters.items() if meta.time_info(k)]
    if not tfs:
        return False
    ends = [_closed_range_end(v) for v in tfs]
    return all(e is not None and e <= last for e in ends)


def _materialization(t, est, meta, cfg: Config, wh: dict, filter_weight, notes) -> Materialization:
    """Suggested materialization (BigQuery partition metadata required)."""
    mat = Materialization()
    if not wh.get("supported"):
        return mat
    pf = wh.get("partition_field") or {}
    if wh.get("require_partition_filter") and not _partition_filtered(t, meta, pf):
        notes.append(
            "BLOCKER: the base table requires a partition filter, but this table's build "
            "query has none, so the PDT build will fail. Options: bake a partition filter "
            "that matching queries also carry (e.g. the explore's always_filter value; the "
            "table then only serves those queries), relax require_partition_filter on the "
            "base table, or validate an incremental build on a dev branch."
        )
    if not pf:
        return mat
    part = _partition_dim(t, meta, pf)
    if part is None:
        return mat
    tf = (meta.time_info(part) or (None, "date"))[1]
    gdays = grain_days(tf)
    first = partition_date(wh.get("first_partition"))
    last = partition_date(wh.get("last_partition"))
    if _static_filters(t, meta, last):
        notes.append(
            "Baked time filter(s) cover a closed past range that ends before the newest "
            f"partition ({last}): the table's data never changes, so no increment_key; "
            "build it once (a rarely firing datagroup is enough)."
        )
    else:
        mat.increment_key = part
        if cfg.warehouse.increment_offset is not None:
            mat.increment_offset = cfg.warehouse.increment_offset
        else:
            mat.increment_offset = max(math.ceil(cfg.warehouse.late_arrival_days / gdays), 0)
    span_days = ((last - first).days + 1) if (first and last) else None
    rows, size = wh.get("total_rows"), wh.get("total_logical_bytes")
    row_bytes = (size / rows) if (rows and size) else None
    if est is None or row_bytes is None or not span_days:
        reason = "size unknown" if est is None else "base table bytes/rows unknown"
        notes.append(
            f"No partition_keys/cluster_keys suggested ({reason})"
            + (
                f"; increment_key {mat.increment_key} still lets Looker rebuild only recent data."
                if mat.increment_key
                else "."
            )
        )
        return mat
    n_parts = max(span_days / gdays, 1.0)
    per_part = est * row_bytes / n_parts
    if per_part >= cfg.warehouse.partition_min_gb * GB_BYTES:
        mat.partition_keys = [part]
        others = [d for d in t.dims if d != part and not meta.time_info(d)]
        mat.cluster_keys = sorted(others, key=lambda d: (-filter_weight.get(d, 0.0), d))[:4]
    else:
        notes.append(
            f"Small partitions (~{per_part / 1024**2:,.1f} MB per {tf} partition, from {est:,} "
            "rows x the base table's average row size): no partition_keys/cluster_keys "
            f"(below warehouse.partition_min_gb = {cfg.warehouse.partition_min_gb:g} GB; "
            "BigQuery recommends clustering over partitioning for small partitions, and "
            "Looker can only cluster BigQuery aggregate tables that are partitioned)"
            + (
                f". increment_key {mat.increment_key} still lets Looker rebuild only recent data."
                if mat.increment_key
                else "."
            )
        )
    return mat


def _warehouse_summary(wh: dict) -> dict:
    if not wh:
        return {}
    # Deliberately excludes the fully qualified table name (project/dataset) so plans
    # can be shared; it stays in the local warehouse_meta.json artifact.
    keys = (
        "supported",
        "partition_column",
        "partition_by",
        "partition_granularity",
        "partition_field",
        "cluster_columns",
        "require_partition_filter",
        "partitions",
        "first_partition",
        "last_partition",
        "total_rows",
        "total_logical_bytes",
        "note",
    )
    return {k: wh.get(k) for k in keys if wh.get(k) is not None}


def _approx(shapes, covered_units, meta: ExploreMeta, use_runtime) -> list[ApproxOpportunity]:
    if not meta.hll:
        return []
    agg: dict[str, list[float]] = defaultdict(lambda: [0, 0.0])
    for s in shapes:
        if s.measure_class != rules.CLASS_EXACT or not s.approx_candidates:
            continue
        unc = [v for vi, v in enumerate(s.variants) if (s.shape_id, vi) not in covered_units]
        for m in s.approx_candidates:
            agg[m][0] += sum(v.runs_db for v in unc)
            agg[m][1] += sum(v.runtime_db for v in unc)
    out = []
    for m, (runs, rt) in sorted(
        agg.items(), key=lambda kv: -(kv[1][1] if use_runtime else kv[1][0])
    ):
        if runs <= 0:
            continue
        out.append(
            ApproxOpportunity(
                measure=m,
                measure_type=meta.get(m).type,
                db_runs=int(runs),
                db_runtime_s=round(rt, 3),
                message=(
                    f"{meta.dialect} supports HyperLogLog: setting allow_approximate_optimization: "
                    f"yes on {m} would let wide tables roll it up (~2% error), covering up to "
                    f"{int(runs)} more DB runs. Then add it to aggplan.yaml "
                    f"analyze.approximate_measures and re-run propose."
                ),
            )
        )
    return out


def _blocker(s, v, chosen, meta) -> str | None:
    """Why a chosen table that structurally serves this variant doesn't count it."""
    for t in chosen:
        if not covers(t, s, v, meta, check_tz=False):
            continue
        if not covers(t, s, v, meta):
            if v.timezone == USER_TIMEZONE:
                return "per-user time zone (user_timezone): needs one table per user timezone"
            return (
                f"query timezone {_tz_label(v.timezone)} differs from {t.name} "
                f"({_tz_label(t.timezone)})"
            )
        if _access_excluded(t, meta):
            return (
                f"served by {t.name} only if access filters allow it (needs dev check; "
                "not counted in strict coverage)"
            )
    return None


def _uncovered(
    shapes, covered_units, scoped_min, use_runtime, rt_min=None, limit=15, chosen=(), meta=None
):
    out = []
    for s in shapes:
        unc = [v for vi, v in enumerate(s.variants) if (s.shape_id, vi) not in covered_units]
        if not unc:
            continue
        runs = sum(v.runs_db for v in unc)
        rt = sum(v.runtime_db for v in unc)
        blocked = [(v, b) for v in unc if meta and (b := _blocker(s, v, chosen, meta))]
        if blocked and len(blocked) == len(unc):
            reason = blocked[0][1]
        elif s.measure_class == rules.CLASS_EXACT and not any(
            _scoped_ok(v, scoped_min, rt_min) for v in unc
        ):
            rt_txt = f" / {rt_min:,.0f}s DB runtime" if rt_min is not None else ""
            reason = (
                "exact-match measures; each filter variant below scoped threshold "
                f"({scoped_min} DB runs{rt_txt})"
            )
        elif s.finer_than_cap:
            reason = "needs a time grain finer than max_time_grain"
        elif s.measure_class == rules.CLASS_EXACT:
            reason = "exact-match; not selected within max_tables / target_coverage"
        else:
            reason = (
                "did not fit in a wide table (dims/rows caps) or not selected within max_tables"
            )
        if blocked and len(blocked) < len(unc):
            n = sum(v.runs_db for v, _ in blocked)
            reason += f"; {n} of these DB runs: {blocked[0][1]}"
        out.append(
            UncoveredShape(
                shape_id=s.shape_id,
                dimensions=sorted(s.dims),
                measures=sorted(s.queried_measures),
                filter_fields=sorted(s.filter_fields),
                measure_class=s.measure_class,
                db_runs=int(runs),
                db_runtime_s=round(rt, 3),
                reason=reason,
            )
        )
    out.sort(key=lambda u: -(u.db_runtime_s if use_runtime else u.db_runs))
    return out[:limit]


def _excluded_groups(excluded: list[Excluded]) -> list[ExcludedGroup]:
    groups: dict[str, ExcludedGroup] = {}
    for e in excluded:
        g = groups.setdefault(
            e.reason, ExcludedGroup(reason=e.reason, queries=0, db_runs=0, db_runtime_s=0.0)
        )
        g.queries += 1
        g.db_runs += int(e.runs_db)
        g.db_runtime_s = round(g.db_runtime_s + float(e.runtime_db), 3)
        if len(g.examples) < 5:
            g.examples.append(f"{e.query_id}{' (' + e.detail + ')' if e.detail else ''}")
    return sorted(groups.values(), key=lambda g: -g.db_runs)
