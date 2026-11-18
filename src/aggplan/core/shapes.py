"""Turn normalized queries into shapes (structure) with filter variants (values)."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field

import pandas as pd

from aggplan.config import AnalyzeConfig, Thresholds
from aggplan.core import rules
from aggplan.core.classify import ExploreMeta
from aggplan.core.timeframes import finer_than

USER_TIMEZONE = "user_timezone"


def norm_tz(tz) -> str:
    """Query timezone as recorded by Looker; "" means the connection default.

    `user_timezone` is kept as its own sentinel (each user's own timezone)."""
    if tz is None or (isinstance(tz, float) and math.isnan(tz)):
        return ""
    t = str(tz).strip()
    return "" if t.lower() in ("", "nan", "none", "null") else t


@dataclass
class Variant:
    filters: dict[str, str]
    runs_total: int = 0
    runs_db: int = 0
    runtime_db: float = 0.0
    query_ids: list[str] = field(default_factory=list)
    timezone: str = ""
    # Values of parameters the query passed but no selected field reads (dropped
    # from `filters`); exact-match tables bake them in to mirror the query.
    params: dict[str, str] = field(default_factory=dict)


@dataclass
class Shape:
    shape_id: str
    dims: frozenset[str]
    measures: frozenset[str]
    queried_measures: frozenset[str]
    filter_fields: frozenset[str]
    measure_class: str
    reasons: tuple[str, ...]
    anchor: frozenset[str]
    approx_candidates: frozenset[str]
    finer_than_cap: bool
    variants: list[Variant]
    runs_total: int = 0
    runs_db: int = 0
    runtime_db: float = 0.0
    domain: str = ""

    def weight(self, use_runtime: bool) -> float:
        return self.runtime_db if use_runtime else float(self.runs_db)

    def to_record(self) -> dict:
        return {
            "shape_id": self.shape_id,
            "dims": json.dumps(sorted(self.dims)),
            "measures": json.dumps(sorted(self.measures)),
            "queried_measures": json.dumps(sorted(self.queried_measures)),
            "filter_fields": json.dumps(sorted(self.filter_fields)),
            "measure_class": self.measure_class,
            "reasons": json.dumps(list(self.reasons)),
            "anchor": json.dumps(sorted(self.anchor)),
            "approx_candidates": json.dumps(sorted(self.approx_candidates)),
            "finer_than_cap": self.finer_than_cap,
            "variants": json.dumps(
                [
                    {
                        "filters": v.filters,
                        "runs_total": v.runs_total,
                        "runs_db": v.runs_db,
                        "runtime_db": v.runtime_db,
                        # Enough ids for per-dashboard attribution (shares are
                        # scaled to the variant's totals, so a sample suffices).
                        "query_ids": v.query_ids[:200],
                        "timezone": v.timezone,
                        "params": v.params,
                    }
                    for v in self.variants
                ]
            ),
            "runs_total": self.runs_total,
            "runs_db": self.runs_db,
            "runtime_db": self.runtime_db,
            "domain": self.domain,
        }

    @classmethod
    def from_record(cls, r: dict) -> Shape:
        return cls(
            shape_id=r["shape_id"],
            dims=frozenset(json.loads(r["dims"])),
            measures=frozenset(json.loads(r["measures"])),
            queried_measures=frozenset(json.loads(r["queried_measures"])),
            filter_fields=frozenset(json.loads(r["filter_fields"])),
            measure_class=r["measure_class"],
            reasons=tuple(json.loads(r["reasons"])),
            anchor=frozenset(json.loads(r["anchor"])),
            approx_candidates=frozenset(json.loads(r["approx_candidates"])),
            finer_than_cap=bool(r["finer_than_cap"]),
            variants=[Variant(**v) for v in json.loads(r["variants"])],
            runs_total=int(r["runs_total"]),
            runs_db=int(r["runs_db"]),
            runtime_db=float(r["runtime_db"]),
            domain=r.get("domain") or "",
        )


@dataclass
class Excluded:
    query_id: str
    reason: str
    runs_db: int
    runtime_db: float
    detail: str = ""


def _shape_id(dims, measures, ffields) -> str:
    key = json.dumps([sorted(dims), sorted(measures), sorted(ffields)])
    return "s" + hashlib.sha1(key.encode()).hexdigest()[:10]


def build_shapes(
    queries: pd.DataFrame,
    meta: ExploreMeta,
    analyze: AnalyzeConfig,
    thresholds: Thresholds,
    below: list[Shape] | None = None,
) -> tuple[list[Shape], list[Excluded], bool]:
    """Returns (shapes, excluded, use_runtime). Shapes under `min_runs_any` are
    excluded; pass a list as `below` to receive them (for "nearest misses")."""
    use_runtime = bool(queries["runtime_db"].notna().any()) if len(queries) else False
    excl_res = [re.compile(p) for p in analyze.exclude_fields_regex]
    shapes: dict[str, Shape] = {}
    variants: dict[str, dict[str, Variant]] = {}
    excluded: list[Excluded] = []

    for q in queries.to_dict("records"):
        qid = str(q["query_id"])
        runs_db = int(q["runs_db"])
        rt = 0.0 if (q["runtime_db"] is None or math.isnan(q["runtime_db"])) else q["runtime_db"]
        fields = json.loads(q["fields"])
        filters: dict[str, str] = json.loads(q["filters"])

        def _excl(reason: str, detail: str = "", qid=qid, runs_db=runs_db, rt=rt) -> None:
            excluded.append(Excluded(qid, reason, runs_db, rt, detail))

        # Parameters/templated filters passed by a dashboard but read by no field in
        # this query don't change its SQL; drop them instead of excluding the query.
        ignored_params: list[str] = []
        ignored_vals: dict[str, str] = {}
        if analyze.ignore_unused_parameters:
            used = set(fields) | {
                k
                for k in filters
                if (meta.get(k) and meta.get(k).kind not in ("parameter", "filter"))
            }
            for k in list(filters):
                f = meta.get(k)
                if f and f.kind in ("parameter", "filter") and meta.parameter_is_inert(k, used):
                    ignored_params.append(k)
                    ignored_vals[k] = filters.pop(k)

        bad = None
        for name in list(fields) + list(filters):
            r = meta.field_ineligible_reason(name)
            if r:
                bad = (r, name)
                break
            if any(p.search(name) for p in excl_res):
                bad = ("excluded_by_regex", name)
                break
        if bad:
            _excl(*bad)
            continue

        dims = {f for f in fields if not meta.is_measure(f)}
        queried = {f for f in fields if meta.is_measure(f)}
        pk = [d for d in dims if meta.get(d).primary_key]
        if pk:
            _excl("detail_level", pk[0])
            continue
        if not queried and not analyze.include_dimension_only:
            _excl("dimension_only")
            continue

        dim_filters = {k: v for k, v in filters.items() if not meta.is_measure(k)}
        measure_filters = {k for k in filters if meta.is_measure(k)}
        all_measures = queried | measure_filters
        classes, reasons, leaves, approx = [], [], set(), set()
        for m in sorted(all_measures):
            mc = meta.measure_class(m)
            classes.append(mc.cls)
            reasons.extend(mc.reasons)
            leaves |= mc.leaves
            approx |= mc.approx_candidates
        if measure_filters:
            classes.append(rules.CLASS_EXACT)
            reasons.append("measure_filter")
        if ignored_params:
            reasons.append("ignored_parameter:" + ",".join(sorted(ignored_params)))
        cls = rules.strictest(classes)
        if cls == rules.CLASS_INELIGIBLE:
            _excl(next((r for r in reasons if r), "ineligible_measure"))
            continue

        # Shape-level fan-out: any selected/filtered field (dimensions *and* measures,
        # since a measure's view also gets joined) from a view that fans out its
        # ancestors makes Looker render the other measures as symmetric aggregates.
        touched = {meta.get(f).view for f in dims | set(dim_filters) | all_measures | leaves}
        fan_views = {v for v in touched if meta.view_fans_out(v)}
        if (
            fan_views
            and cls == rules.CLASS_ROLLUP
            and any(meta.get(m).view not in fan_views for m in leaves)
        ):
            cls = rules.CLASS_EXACT
            reasons.append("fanout")
            approx = set()

        measures = frozenset(all_measures | leaves)
        anchor = frozenset(meta.get(m).view for m in leaves) or frozenset(
            meta.get(d).view for d in dims
        )
        finer = any(
            (ti := meta.time_info(f)) and finer_than(ti[1], thresholds.max_time_grain)
            for f in dims | set(dim_filters)
        )
        sid = _shape_id(dims, measures, dim_filters)
        if sid not in shapes:
            shapes[sid] = Shape(
                shape_id=sid,
                dims=frozenset(dims),
                measures=measures,
                queried_measures=frozenset(queried),
                filter_fields=frozenset(dim_filters),
                measure_class=cls,
                reasons=tuple(dict.fromkeys(reasons)),
                anchor=anchor,
                approx_candidates=frozenset(approx),
                finer_than_cap=bool(finer),
                variants=[],
            )
            variants[sid] = {}
        s = shapes[sid]
        tz = norm_tz(q.get("timezone"))
        vkey = json.dumps([dim_filters, tz, ignored_vals], sort_keys=True)
        v = variants[sid].setdefault(
            vkey,
            Variant(filters=dim_filters, timezone=tz, params=dict(sorted(ignored_vals.items()))),
        )
        v.runs_total += int(q["runs_total"])
        v.runs_db += runs_db
        v.runtime_db += rt
        v.query_ids.append(qid)
        s.runs_total += int(q["runs_total"])
        s.runs_db += runs_db
        s.runtime_db += rt

    out: list[Shape] = []
    for sid, s in shapes.items():
        s.variants = sorted(
            variants[sid].values(), key=lambda v: (-v.runtime_db, -v.runs_db, -v.runs_total)
        )
        if s.runs_db < thresholds.min_runs_any:
            for v in s.variants:
                for qid in v.query_ids:
                    excluded.append(Excluded(qid, "below_threshold", 0, 0.0))
            # Attribute the runs once per shape to keep totals right.
            excluded[-1].runs_db = s.runs_db
            excluded[-1].runtime_db = s.runtime_db
            if below is not None:
                below.append(s)
            continue
        out.append(s)
    out.sort(key=lambda s: (-s.weight(use_runtime), -s.runs_db, s.shape_id))
    if len(out) > thresholds.top_shapes:
        for s in out[thresholds.top_shapes :]:
            excluded.append(
                Excluded(s.variants[0].query_ids[0], "beyond_top_shapes", s.runs_db, s.runtime_db)
            )
        out = out[: thresholds.top_shapes]
    return out, excluded, use_runtime
