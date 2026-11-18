"""Propose wide (no filters) and scoped (filters baked in) aggregate tables."""

from __future__ import annotations

import hashlib
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

from aggplan.config import Config
from aggplan.core import rules
from aggplan.core.classify import ExploreMeta
from aggplan.core.coverage import TableSpec, covers
from aggplan.core.domains import slug
from aggplan.core.estimate import spec_key
from aggplan.core.shapes import Excluded, Shape
from aggplan.core.timeframes import coarsest_common_source, finer_than, spine_rank
from aggplan.models import (
    AggTable,
    ApproxOpportunity,
    Coverage,
    ExcludedGroup,
    Materialization,
    Plan,
    Summary,
    UncoveredShape,
)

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


def build_scoped(
    shapes, meta, cfg: Config, required, scoped_min: int, wide, cards, rt_min=None
) -> list[TableSpec]:
    out: list[TableSpec] = []
    req_dims = set(required)
    for s in shapes:
        good = [v for v in s.variants if _scoped_ok(v, scoped_min, rt_min)]
        if not good:
            continue
        if s.measure_class == rules.CLASS_EXACT:
            # Exact-match tables must mirror the query: no extra dimensions. Required
            # (always_filter) fields are already in the query's filters, so they are
            # baked in as filters rather than added as dimensions.
            for v in good:
                out.append(
                    TableSpec(
                        "scoped",
                        s.domain,
                        set(s.dims),
                        set(s.measures),
                        dict(v.filters),
                        set(),
                        [s.shape_id],
                    )
                )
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
    if slug(t.domain) == slug(explore):
        parts.pop(1)
    base = "__".join(slug(p, 60) for p in parts)
    if len(base) > 64:
        h = hashlib.sha1(base.encode()).hexdigest()[:6]
        base = base[:57].rstrip("_") + "_" + h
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


def select_tables(cands, shapes, meta, cfg: Config, use_runtime, total_weight):
    """Greedy by marginal covered weight until max_tables / target coverage."""
    unit_cov = {
        id(t): {(s.shape_id, vi) for s, vi, v in _units(shapes) if covers(t, s, v, meta)}
        for t in cands
    }
    weights = {
        (s.shape_id, vi): (v.runtime_db if use_runtime else v.runs_db)
        for s, vi, v in _units(shapes)
    }
    chosen, covered = [], set()
    remaining = list(cands)
    while remaining and len(chosen) < cfg.thresholds.max_tables:
        best = max(
            remaining,
            key=lambda t: (
                sum(weights[u] for u in unit_cov[id(t)] - covered),
                t.kind == "wide",
                -len(t.dims),
            ),
        )
        gain = sum(weights[u] for u in unit_cov[id(best)] - covered)
        if gain <= 0:
            break
        chosen.append(best)
        covered |= unit_cov[id(best)]
        remaining.remove(best)
        if total_weight and 100.0 * sum(weights[u] for u in covered) / total_weight >= (
            cfg.thresholds.target_coverage
        ):
            break
    return chosen, unit_cov


def _notes(t: TableSpec, shapes_by_id, meta: ExploreMeta, timezones, cards) -> list[str]:
    notes = []
    rel = [f"{k}: {v}" for k, v in t.filters.items() if _RELATIVE_RE.search(v)]
    if rel:
        notes.append(
            "Relative date filter (" + "; ".join(rel) + "): use a datagroup that rebuilds at "
            "least daily so the window stays accurate."
        )
    if t.time_columns(meta):
        tz = ", ".join(timezones) if timezones else "the explore/connection default"
        notes.append(f"Time dimensions: set the aggregate table timezone to match queries ({tz}).")
    if t.time_columns(meta) and len(timezones) > 1:
        notes.append(
            "Queries use several timezones (" + ", ".join(timezones) + "); an aggregate table "
            "only matches queries in its own timezone. Standardize or add per-timezone tables."
        )
    if t.required:
        notes.append(
            "Includes fields required by always_filter/conditionally_filter/access filters: "
            + ", ".join(sorted(t.required))
        )
    src = [shapes_by_id[s] for s in t.source_shapes if s in shapes_by_id]
    if any(s.measure_class == rules.CLASS_EXACT for s in src):
        notes.append(
            "Exact-match measures: Looker only uses this table when a query's dimensions and "
            "filters match it exactly."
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
        notes.append(
            "Queries also pass parameter(s) " + ", ".join(ignored) + " that none of their "
            "fields read; confirm on a dev branch that Looker still picks this table "
            "(SQL tab comment) when they are present."
        )
    derived = sorted(
        {m for s in src for m in s.queried_measures if meta.get(m) and meta.get(m).type == "number"}
    )
    if derived:
        notes.append("Includes building-block measures for number measures: " + ", ".join(derived))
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
) -> Plan:
    warehouse = warehouse or {}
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
    wide = build_wide(
        shapes, meta, cfg, cards, required, cap, wide_exclusions, est_rows, pending, use_runtime
    )
    rt_min = (
        totals["db_runtime_s"] * cfg.thresholds.min_scoped_runtime_pct / 100.0
        if use_runtime and cfg.thresholds.min_scoped_runtime_pct > 0
        else None
    )
    scoped = build_scoped(shapes, meta, cfg, required, scoped_min, wide, cards, rt_min)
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
    covered_units: set = set()
    for prio, t in enumerate(chosen, start=1):
        t.name = _name(t, meta.name or cfg.explore or "explore", meta, used, shapes_by_id)
        cov, marg = Coverage(), Coverage()
        seen_s, seen_m = set(), set()
        examples = []
        for s, vi, v in _units(shapes):
            u = (s.shape_id, vi)
            if u not in unit_cov[id(t)]:
                continue
            _cov_add(cov, s, v, s.shape_id not in seen_s)
            seen_s.add(s.shape_id)
            if u not in covered_units:
                _cov_add(marg, s, v, s.shape_id not in seen_m)
                seen_m.add(s.shape_id)
            if len(examples) < 5:
                examples.extend(v.query_ids[:1])
        covered_units |= unit_cov[id(t)]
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
        notes = _notes(t, shapes_by_id, meta, timezones, cards)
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
                coverage=cov,
                marginal_coverage=marg,
                est_rows=est,
                est_rows_source=src,
                reduction_factor=rf,
                materialization=mat,
                notes=notes,
                example_query_ids=examples[:5],
            )
        )

    weights = {(s.shape_id, vi): v for s, vi, v in _units(shapes)}
    cov_runs = sum(weights[u].runs_db for u in covered_units)
    cov_rt = sum(weights[u].runtime_db for u in covered_units)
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
        covered_db_runtime_pct=round(100.0 * cov_rt / totals["db_runtime_s"], 1)
        if totals.get("db_runtime_s")
        else 0.0,
    )

    return Plan(
        model=cfg.model or meta.model or "",
        explore=cfg.explore or meta.name or "",
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        window_days=cfg.ingest.days,
        dialect=meta.dialect,
        query_timezones=timezones,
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
        uncovered_top_shapes=_uncovered(shapes, covered_units, scoped_min, use_runtime, rt_min),
        excluded=_excluded_groups(excluded),
    )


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
    mat.increment_key = part
    mat.increment_offset = cfg.warehouse.increment_offset
    if est is not None and est >= cfg.warehouse.partition_min_rows:
        mat.partition_keys = [part]
        others = [d for d in t.dims if d != part and not meta.time_info(d)]
        mat.cluster_keys = sorted(others, key=lambda d: (-filter_weight.get(d, 0.0), d))[:4]
    else:
        size = f"{est:,} rows" if est is not None else "size unknown"
        notes.append(
            f"Small table ({size}): no partition_keys/cluster_keys needed; increment_key "
            f"{part} still lets Looker rebuild only recent data."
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


def _uncovered(shapes, covered_units, scoped_min, use_runtime, rt_min=None, limit=15):
    out = []
    for s in shapes:
        unc = [v for vi, v in enumerate(s.variants) if (s.shape_id, vi) not in covered_units]
        if not unc:
            continue
        runs = sum(v.runs_db for v in unc)
        rt = sum(v.runtime_db for v in unc)
        if s.measure_class == rules.CLASS_EXACT and not any(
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
