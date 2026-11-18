"""Stage implementations shared by the CLI. Reads/writes artifacts in the work dir."""

from __future__ import annotations

import json
import re
import shutil
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from pathlib import Path

import pandas as pd

from aggplan.config import Config
from aggplan.core.classify import ExploreMeta
from aggplan.core.coverage import TableSpec, covers
from aggplan.core.domains import assign_domains
from aggplan.core.estimate import (
    GB,
    PriceOnly,
    Sizer,
    SizingBudgetExceeded,
    build_key,
    count_rows,
    estimate_tables,
    probe_cardinality,
    sizing_filters,
    spec_key,
)
from aggplan.core.normalize import (
    extract_sources,
    merge_normalized,
    normalize_parallel,
    read_table,
)
from aggplan.core.propose import build_plan
from aggplan.core.shapes import Excluded, Shape, build_shapes, norm_tz
from aggplan.core.triage import rank_explores
from aggplan.core.warehouse import (
    is_bigquery,
    map_partition_field,
    metadata_sql,
    parse_metadata,
    parse_table_ref,
    partition_date,
)
from aggplan.looker.cli import LookerClient, LookerCliError
from aggplan.looker.queries import (
    HISTORY_FIELDS,
    HISTORY_FILTER_FIELDS,
    date_chunks,
    history_body,
    sizing_body,
    sources_body,
    triage_bodies,
)
from aggplan.models import Plan
from aggplan.report.csvout import write_csv
from aggplan.report.markdown import render_markdown, render_triage

Log = Callable[[str], None]


def _noop(_: str) -> None:
    pass


class Artifacts:
    def __init__(self, work: Path):
        self.work = work
        work.mkdir(parents=True, exist_ok=True)

    def __getattr__(self, name: str) -> Path:
        mapping = {
            "queries": "queries.parquet",
            "ingest_meta": "ingest_meta.json",
            "explore_meta": "explore_meta.json",
            "cardinality": "cardinality.json",
            "shapes": "shapes.parquet",
            "excluded": "excluded.parquet",
            "near_misses": "near_misses.json",
            "sources": "sources.parquet",
            "domains": "domains.json",
            "plan": "agg_plan.json",
            "estimates": "estimates.json",
            "costs": "cost.json",
            "validate": "validate.json",
            "warehouse": "warehouse_meta.json",
            "md": "agg_plan.md",
            "csv": "agg_plan.csv",
        }
        if name in mapping:
            return self.work / mapping[name]
        raise AttributeError(name)


def _write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2, default=str))


def _read_json(path: Path):
    return json.loads(path.read_text())


# ---- doctor -------------------------------------------------------------------------
def doctor(client: LookerClient, cfg: Config) -> list[dict]:
    checks: list[dict] = []

    def add(name, ok, detail="", fix="", kind=""):
        checks.append({"check": name, "ok": ok, "detail": detail, "fix": fix, "kind": kind})

    try:
        add("looker-cli installed", True, client.version())
    except Exception as e:  # noqa: BLE001
        add("looker-cli installed", False, str(e), "Install looker-cli and put it on PATH.")
        return checks
    try:
        s = client.session()
        add("auth / session", True, f"workspace={s.get('workspace_id')}")
    except Exception as e:  # noqa: BLE001
        kind = getattr(e, "kind", "error")
        fix = "looker-cli profile add <name> --host ... --client-id ... --client-secret ..."
        if kind == "network":
            fix = "Connection failed: Looker (Google Cloud core) usually needs --port 443."
        add("auth / session", False, str(e), fix, kind)
        return checks
    try:
        sa = client.explore("system__activity", "history")
        names = {f["name"] for k in ("dimensions", "measures") for f in sa["fields"].get(k, [])}
        missing = [f for f in HISTORY_FIELDS + HISTORY_FILTER_FIELDS if f not in names]
        add(
            "System Activity history fields",
            not missing,
            "all present" if not missing else f"missing: {missing}",
            "" if not missing else "Use --from-file with an export, or upgrade Looker.",
        )
    except Exception as e:  # noqa: BLE001
        add(
            "System Activity access",
            False,
            str(e),
            "Needs the see_system_activity permission.",
            getattr(e, "kind", "error"),
        )
    if cfg.model and cfg.explore:
        try:
            m = client.explore(cfg.model, cfg.explore)
            add(
                f"explore {cfg.model}/{cfg.explore}",
                True,
                f"dialect={m.get('dialect_name')} fields="
                f"{sum(len(m['fields'].get(k) or []) for k in ('dimensions', 'measures'))}",
            )
        except Exception as e:  # noqa: BLE001
            add(
                f"explore {cfg.model}/{cfg.explore}",
                False,
                str(e),
                "Check model/explore names and the user's model set access.",
                getattr(e, "kind", "error"),
            )
    return checks


# ---- ingest -------------------------------------------------------------------------
def ingest(cfg: Config, client: LookerClient | None, from_file: str | None, log: Log = _noop):
    art = Artifacts(cfg.work_dir())
    info: dict = {"mode": "file" if from_file else "api"}
    sources = None
    if from_file:
        raw = read_table(from_file)
        df = _normalize(raw, cfg)
        info["source"] = str(from_file)
        # The file's own date range is unknown; don't label it with --days.
        info["window_days"] = None
        sources = extract_sources(raw, cfg.ingest.db_result_sources, cfg.ingest.column_map)
        info["sources"] = {
            "rows": 0 if sources is None else len(sources),
            "note": "" if sources is not None else "no dashboard/look/source columns in the file",
        }
    else:
        assert client is not None
        chunks = date_chunks(cfg.ingest.days, cfg.ingest.chunk_days)
        info["window_days"] = cfg.ingest.days
        # Half-open [start, end): end is the day after the last day fetched.
        info["start"] = str(chunks[0][0]) if chunks else None
        info["end"] = str(chunks[-1][1]) if chunks else None
        tmpdir = art.work / "_chunks"
        tmpdir.mkdir(exist_ok=True)

        def fetch(i_ab):
            i, (a, b) = i_ab
            body = history_body(
                cfg.model,
                cfg.explore,
                a,
                b,
                cfg.ingest.exclude_sources,
                cfg.ingest.chunk_row_limit,
            )
            path = tmpdir / f"chunk_{i:04d}.csv"
            client.run_inline(body, fmt="csv", out_path=path)
            return i, a, b, path

        workers = max(1, min(cfg.ingest.concurrency, len(chunks)))
        fetched = []
        # 1) Fetch in a bounded thread pool (I/O bound: looker-cli subprocesses).
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futures = [ex.submit(fetch, (i, ab)) for i, ab in enumerate(chunks, 1)]
            for fut in as_completed(futures):
                i, a, b, path = fut.result()
                fetched.append((i, a, b, path))
                log(f"fetched chunk {i}/{len(chunks)} {a}..{b}")
        # 2) Normalize after the thread pool is closed (lets the process pool use fork).
        frames: dict[int, pd.DataFrame] = {}
        truncated = []
        for i, a, b, path in sorted(fetched):
            raw = read_table(path)
            path.unlink(missing_ok=True)
            if len(raw) >= cfg.ingest.chunk_row_limit:
                truncated.append(f"{a}..{b}")
            frames[i] = _normalize(raw, cfg) if len(raw) else pd.DataFrame()
            log(f"chunk {i}/{len(chunks)} {a}..{b}: {len(raw)} rows")
        shutil.rmtree(tmpdir, ignore_errors=True)
        # Merge in chunk order so output is identical regardless of completion order.
        df = merge_normalized([frames[i] for i in sorted(frames)])
        info["chunks"] = len(chunks)
        info["fetch_concurrency"] = workers
        info["truncated_chunks"] = sorted(truncated)
        # 3) One more System Activity query over the whole window: where each query
        # ran from (dashboard / look / source), for per-table attribution.
        sources, info["sources"] = _fetch_sources(cfg, client, chunks, log)
        info["sa_queries"] = 2 * len(chunks)
    df.to_parquet(art.queries, index=False)
    if sources is not None:
        sources.to_parquet(art.sources, index=False)
    else:
        art.sources.unlink(missing_ok=True)  # never attribute with stale data
    info["queries"] = len(df)
    info["totals"] = _totals(df)
    _write_json(art.ingest_meta, info)
    return info


def _fetch_sources(cfg: Config, client: LookerClient, chunks, log: Log):
    """Where each query ran from, chunked like the history query; chunk rows are
    concatenated and aggregated by query id x source (sums of runs and runtime)."""
    if not chunks:
        return None, {"rows": 0, "note": "empty window", "truncated": False}

    def fetch(ab):
        a, b = ab
        body = sources_body(
            cfg.model, cfg.explore, a, b, cfg.ingest.exclude_sources, cfg.ingest.chunk_row_limit
        )
        return a, b, json.loads(client.run_inline(body, fmt="json") or "[]")

    rows: list = []
    truncated: list[str] = []
    workers = max(1, min(cfg.ingest.concurrency, len(chunks)))
    try:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for a, b, part in ex.map(fetch, chunks):  # map keeps chunk order
                rows.extend(part)
                if len(part) >= cfg.ingest.chunk_row_limit:
                    truncated.append(f"{a}..{b}")
    except (LookerCliError, ValueError) as e:
        log(f"sources query failed ({e}); plans will have no per-dashboard attribution")
        return None, {"rows": 0, "note": f"sources query failed: {e}", "truncated": False}
    src = extract_sources(pd.DataFrame(rows), cfg.ingest.db_result_sources, require_fields=False)
    tail = f" (truncated: {', '.join(truncated)})" if truncated else ""
    log(f"sources: {len(rows)} rows in {len(chunks)} chunks{tail}")
    return src, {
        "rows": len(rows),
        "chunks": len(chunks),
        "truncated": bool(truncated),
        "truncated_chunks": truncated,
        "note": "",
    }


def load_sources(art: Artifacts) -> dict[str, list[tuple]] | None:
    if not art.sources.exists():
        return None
    out: dict[str, list[tuple]] = {}
    for r in pd.read_parquet(art.sources).to_dict("records"):
        out.setdefault(str(r["query_id"]), []).append(
            (r["kind"], str(r["id"]), str(r["title"]), float(r["runs_db"]), float(r["runtime_db"]))
        )
    return out


def cached_window_mismatch(cfg: Config) -> str | None:
    """Why the cached history doesn't match the requested window (None if it does).

    Only API ingests are checked: file input has no window to compare."""
    art = Artifacts(cfg.work_dir())
    if not art.queries.exists() or not art.ingest_meta.exists():
        return None
    info = _read_json(art.ingest_meta)
    if info.get("mode") != "api":
        return None
    cached = info.get("window_days")
    if cached != cfg.ingest.days:
        return f"cached history covers {cached} days but {cfg.ingest.days} were requested"
    return None


def _normalize(raw: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    ic = cfg.ingest
    return normalize_parallel(
        raw,
        ic.db_result_sources,
        ic.column_map,
        threshold_rows=ic.parallel_threshold_rows,
        max_workers=ic.max_workers,
    )


def _totals(df: pd.DataFrame) -> dict:
    return {
        "runs_total": int(df["runs_total"].sum()) if len(df) else 0,
        "db_runs": int(df["runs_db"].sum()) if len(df) else 0,
        "db_runtime_s": float(df["runtime_db"].sum(min_count=1) or 0.0) if len(df) else 0.0,
        "has_runtime": bool(df["runtime_db"].notna().any()) if len(df) else False,
    }


# ---- enrich -------------------------------------------------------------------------
def enrich(
    cfg: Config,
    client: LookerClient | None,
    from_file: str | None,
    probe: bool = False,
    log: Log = _noop,
    price_only: bool = False,
) -> dict:
    art = Artifacts(cfg.work_dir())
    if from_file:
        raw = _read_json(Path(from_file))
    else:
        raw = client.explore(cfg.model, cfg.explore)
    _write_json(art.explore_meta, raw)
    meta = _meta(raw, cfg)
    info = {
        "dialect": meta.dialect,
        "hll_capable": meta.hll,
        "fields": len(meta.fields),
        "joins": len(meta.joins),
        "required_fields": meta.required_fields,
    }
    wm = _read_json(art.warehouse) if art.warehouse.exists() else {}
    if client is not None and not from_file and cfg.warehouse.metadata:
        wm = warehouse_metadata(cfg, client, meta, _usage(art), log)
        _write_json(art.warehouse, wm)
    if wm:
        info["warehouse"] = {
            k: wm.get(k)
            for k in (
                "supported",
                "partition_column",
                "partition_field",
                "cluster_columns",
                "require_partition_filter",
                "partitions",
                "total_rows",
                "note",
            )
            if wm.get(k) is not None
        }
    if probe:
        if client is None:
            raise ValueError("--probe-cardinality needs Looker access (not --from-file)")
        if not art.queries.exists():
            raise ValueError("run ingest before --probe-cardinality")
        df = pd.read_parquet(art.queries)
        if art.domains.exists():
            _apply_analyze_settings(cfg, _read_json(art.domains))
        shapes, _, _ = build_shapes(df, meta, cfg.analyze, cfg.thresholds)
        candidates = {f for s in shapes for f in (s.dims | s.filter_fields)}
        # Also probe each used dimension_group at the max grain (wide tables store it).
        for f in list(candidates):
            ti = meta.time_info(f)
            if ti and cfg.thresholds.max_time_grain in meta.groups.get(ti[0], {}):
                candidates.add(meta.groups[ti[0]][cfg.thresholds.max_time_grain])
        sizer = _sizer(cfg, client, meta, wm, log)
        sizer.price_only = price_only
        try:
            cards, errors = probe_cardinality(
                client, meta, cfg.model, cfg.explore, sorted(candidates), log, sizer=sizer
            )
        except PriceOnly as p:
            info.update(
                price_only=True,
                queries=p.n,
                unpriced_queries=p.unpriced,
                planned_gb=round(p.planned_bytes / GB, 2),
            )
            return info
        base = wm.get("total_rows") or _base_rows(client, meta, cfg, sizer)
        log(f"base rows ({meta.base_view}): {base:,}" if base else "base rows: unknown")
        _write_json(
            art.cardinality,
            {
                "cards": cards,
                "errors": errors,
                "base_rows": base,
                "sampled": sorted(sizer.sampled),
                "bytes": sizer.query_bytes,
            },
        )
        info["probed_fields"] = len(cards)
        info["probe_errors"] = len(errors)
        info["base_rows"] = base
        info["scan_gb"] = round(sizer.spent_bytes / GB, 2)
        if sizer.unpriced:
            info["unpriced_queries"] = sizer.unpriced
    return info


def _apply_analyze_settings(cfg: Config, domains_doc: dict) -> None:
    """Reuse the thresholds `analyze` classified shapes with (e.g. a CLI-only
    `--max-time-grain`), so propose/estimate/probe stay consistent with it."""
    for k, v in (domains_doc.get("analyze_settings") or {}).items():
        setattr(cfg.thresholds, k, v)


def _usage(art: Artifacts) -> Counter:
    """DB runs per field (selected or filtered), to break partition-mapping ties."""
    c: Counter = Counter()
    if not art.queries.exists():
        return c
    for r in pd.read_parquet(art.queries).to_dict("records"):
        for f in json.loads(r["fields"]) + list(json.loads(r["filters"])):
            c[f] += int(r["runs_db"])
    return c


def warehouse_metadata(
    cfg: Config, client: LookerClient, meta: ExploreMeta, usage: Counter, log: Log = _noop
) -> dict:
    """BigQuery partition/cluster/size metadata for the base table, via SQL Runner."""
    if not is_bigquery(meta.dialect):
        return {
            "supported": False,
            "note": f"partition metadata not supported for {meta.dialect or 'this dialect'}",
        }
    ref = parse_table_ref(meta.raw.get("sql_table_name"))
    if not ref:
        return {
            "supported": False,
            "note": "base view is a derived or templated table; partition metadata skipped",
        }
    results = {}
    for key, sql in metadata_sql(ref).items():
        try:
            results[key] = client.run_sql(sql, model=cfg.model, fmt="json")
        except LookerCliError as e:
            return {"supported": False, "note": f"INFORMATION_SCHEMA query failed: {e}"}
    wm = parse_metadata(ref, results)
    wm["supported"] = True
    if cfg.warehouse.partition_field:
        f = cfg.warehouse.partition_field
        ti = meta.time_info(f)
        wm["partition_field"] = {
            "group": ti[0] if ti else None,
            "field": f,
            "fields": [f],
            "source": "config",
        }
    else:
        wm["partition_field"] = map_partition_field(meta, wm["partition_column"], usage)
    if wm["partition_column"] and not wm["partition_field"]:
        wm["note"] = (
            f"partition column `{wm['partition_column']}` is not exposed by any base-view "
            "field; add a dimension_group on it (or set warehouse.partition_field) so "
            "aggregate tables can filter and build incrementally on it"
        )
    pf = wm.get("partition_field") or {}
    log(
        f"warehouse: partition={wm['partition_column']} -> {pf.get('group') or pf.get('field')}, "
        f"clustered by {wm['cluster_columns']}, require_partition_filter="
        f"{wm['require_partition_filter']}, partitions={wm['partitions']}, "
        f"rows={wm['total_rows']}"
    )
    return wm


def _sizer(cfg: Config, client: LookerClient, meta: ExploreMeta, wm: dict, log: Log) -> Sizer:
    base_filters = sizing_filters(meta)
    pf = (wm or {}).get("partition_field") or {}
    if wm.get("require_partition_filter") and pf.get("field"):
        # Sizing queries must carry a partition filter or BigQuery rejects them.
        base_filters.setdefault(pf["field"], "NOT NULL")
    sizer = Sizer(
        client,
        cfg.model,
        cfg.explore,
        connection=meta.connection,
        base_filters=base_filters,
        budget_bytes=int(cfg.warehouse.max_scan_gb * GB) if cfg.warehouse.max_scan_gb > 0 else None,
        supports_cost=bool(meta.raw.get("supports_cost_estimate")),
        meta=meta,
    )
    if wm.get("total_logical_bytes"):
        # Worst case (whole table): used when dry runs are unsupported or fail.
        sizer.fallback_bytes = int(wm["total_logical_bytes"])
    n = cfg.warehouse.sizing_window_days
    if n:
        first = partition_date(wm.get("first_partition"))
        last = partition_date(wm.get("last_partition"))
        if pf.get("field") and first and last:
            start = max(first, last - timedelta(days=n - 1))
            sizer.sample_filter = {
                pf["field"]: f"{start:%Y/%m/%d} to {last + timedelta(days=1):%Y/%m/%d}"
            }
            sizer.sample_group = pf.get("group")
            total_days = (last - first).days + 1
            sizer.scale = total_days / max((last - start).days + 1, 1)
            log(f"sampling: latest {n} days of {total_days}; date-grain counts x{sizer.scale:.1f}")
        else:
            log("sampling skipped: needs a mapped partition field and partition range")
    return sizer


def _meta(raw: dict, cfg: Config) -> ExploreMeta:
    return ExploreMeta(raw, cfg.analyze.approximate_measures, cfg.analyze.hll_dialects)


# ---- analyze ------------------------------------------------------------------------
def analyze(cfg: Config) -> dict:
    art = Artifacts(cfg.work_dir())
    df = pd.read_parquet(art.queries)
    meta = _meta(_read_json(art.explore_meta), cfg)
    below: list[Shape] = []
    shapes, excluded, use_rt = build_shapes(df, meta, cfg.analyze, cfg.thresholds, below)
    _write_json(art.near_misses, [s.to_record() for s in below])
    domains = assign_domains(shapes, meta, cfg.analyze, cfg.thresholds.max_dims_wide, use_rt)
    pd.DataFrame([s.to_record() for s in shapes]).to_parquet(art.shapes, index=False)
    pd.DataFrame(
        [e.__dict__ for e in excluded]
        or [{"query_id": "", "reason": "", "runs_db": 0, "runtime_db": 0.0, "detail": ""}]
    ).to_parquet(art.excluded, index=False)
    _write_json(
        art.domains,
        {
            "use_runtime": use_rt,
            "domains": domains,
            # Shapes were classified with these; later stages must agree.
            "analyze_settings": {
                "max_time_grain": cfg.thresholds.max_time_grain,
                "min_runs_any": cfg.thresholds.min_runs_any,
            },
        },
    )
    by_class: dict[str, int] = {}
    for s in shapes:
        by_class[s.measure_class] = by_class.get(s.measure_class, 0) + 1
    return {
        "shapes": len(shapes),
        "by_class": by_class,
        "excluded_queries": len(excluded),
        "domains": {k: v["shapes"] for k, v in domains.items()},
        "weight": "db_runtime" if use_rt else "db_runs",
    }


def no_shapes_details(cfg: Config, limit: int = 5) -> dict:
    """Top exclusion reasons and nearest misses, for the exit-5 error payload."""
    from aggplan.core.propose import _excluded_groups, _near_misses

    art = Artifacts(cfg.work_dir())
    excl = _excluded_groups(_load_excluded(art)) if art.excluded.exists() else []
    below = (
        [Shape.from_record(r) for r in _read_json(art.near_misses)]
        if art.near_misses.exists()
        else []
    )
    use_rt = any(s.runtime_db for s in below)
    return {
        "excluded": [
            {"reason": g.reason, "queries": g.queries, "db_runs": g.db_runs} for g in excl[:limit]
        ],
        "nearest_misses": [
            {
                "dimensions": n.dimensions,
                "measures": n.measures,
                "db_runs": n.db_runs,
                "min_runs_any_to_admit": n.min_runs_any_to_admit,
            }
            for n in _near_misses(below, use_rt, limit)
        ],
    }


def _load_shapes(art: Artifacts) -> list[Shape]:
    if not art.shapes.exists():
        return []
    df = pd.read_parquet(art.shapes)
    return [Shape.from_record(r) for r in df.to_dict("records")]


def _load_excluded(art: Artifacts) -> list[Excluded]:
    df = pd.read_parquet(art.excluded)
    return [Excluded(**r) for r in df.to_dict("records") if r["reason"]]


# ---- propose ------------------------------------------------------------------------
def propose(cfg: Config) -> Plan:
    art = Artifacts(cfg.work_dir())
    df = pd.read_parquet(art.queries)
    meta = _meta(_read_json(art.explore_meta), cfg)
    shapes = _load_shapes(art)
    excluded = _load_excluded(art)
    dom = _read_json(art.domains)
    use_rt = dom["use_runtime"]
    _apply_analyze_settings(cfg, dom)
    card_doc = _read_json(art.cardinality) if art.cardinality.exists() else {}
    est_doc = _read_json(art.estimates) if art.estimates.exists() else {}
    cards = card_doc.get("cards", {})
    wm = _read_json(art.warehouse) if art.warehouse.exists() else {}
    base_rows = est_doc.get("base_rows") or card_doc.get("base_rows") or wm.get("total_rows")
    tzs = sorted({t for t in df["timezone"].dropna().unique() if t})
    ingest_info = _read_json(art.ingest_meta) if art.ingest_meta.exists() else {}
    below = (
        [Shape.from_record(r) for r in _read_json(art.near_misses)]
        if art.near_misses.exists()
        else []
    )
    plan = build_plan(
        shapes,
        excluded,
        meta,
        cfg,
        use_rt,
        len(df),
        _totals(df),
        tzs,
        cards,
        est_doc.get("rows", {}),
        base_rows,
        est_doc.get("wide_exclusions", {}),
        warehouse=wm,
        sampled=set(est_doc.get("sampled", [])),
        tz_distribution=timezone_distribution(df),
        window=ingest_info,
        near_misses=below,
        costs=_read_json(art.costs) if art.costs.exists() else None,
        sources=load_sources(art),
    )
    if art.validate.exists():
        plan.validation = _read_json(art.validate)
    art.plan.write_text(plan.model_dump_json(indent=2))
    # Keep the human-readable handoff files in sync with the plan.
    art.md.write_text(render_markdown(plan))
    write_csv(plan, art.csv)
    return plan


def timezone_distribution(df: pd.DataFrame) -> list[dict]:
    """Queries, DB runs and DB runtime per query timezone ("" = connection default)."""
    if not len(df):
        return []
    tz = df["timezone"].map(norm_tz)
    g = (
        df.assign(_tz=tz)
        .groupby("_tz", sort=True)
        .agg(queries=("query_id", "size"), db_runs=("runs_db", "sum"), rt=("runtime_db", "sum"))
    )
    total = float(g["rt"].sum()) or 0.0
    out = [
        {
            "timezone": str(k),
            "queries": int(r["queries"]),
            "db_runs": int(r["db_runs"]),
            "db_runtime_s": round(float(r["rt"]), 3),
            "db_runtime_pct": round(100.0 * float(r["rt"]) / total, 1) if total else 0.0,
        }
        for k, r in g.iterrows()
    ]
    return sorted(out, key=lambda d: (-d["db_runtime_s"], -d["db_runs"], d["timezone"]))


def _base_rows(
    client: LookerClient, meta: ExploreMeta, cfg: Config, sizer: Sizer | None = None
) -> int | None:
    """Row count of the explore's base view (distinct primary key)."""
    pks = [f.name for f in meta.fields.values() if f.view == meta.base_view and f.primary_key]
    if not pks:
        return None
    return count_rows(
        client, cfg.model, cfg.explore, [pks[0]], {}, sizing_filters(meta), sizer=sizer
    )


# ---- estimate -----------------------------------------------------------------------
def estimate(
    cfg: Config,
    client: LookerClient,
    max_candidates: int | None,
    log: Log = _noop,
    max_rounds: int = 12,
    max_queries: int = 60,
    checks_per_round: int = 10,
    price_only: bool = False,
):
    """Real row counts; trims oversized wide tables and grows undersized ones.

    Each round:
      1. COUNT(*) every planned table not yet counted.
      2. Trim: a wide table above the cap (min(max_rows_wide, base_rows /
         min_reduction_factor)) loses its highest-cardinality non-time dimension
         for that domain's wide tables.
      3. Grow: propose records dimension sets it rejected only because the
         cardinality-product upper bound exceeded the cap (`pending_size_checks`).
         Count the most valuable ones for real; propose then accepts those that fit.
    Stops when nothing changes, after `max_rounds`, or when `max_queries` is spent.
    """
    art = Artifacts(cfg.work_dir())
    meta = _meta(_read_json(art.explore_meta), cfg)
    doc = _read_json(art.estimates) if art.estimates.exists() else {}
    rows: dict = doc.get("rows", {})
    exclusions: dict[str, list[str]] = doc.get("wide_exclusions", {})
    card_doc = _read_json(art.cardinality) if art.cardinality.exists() else {}
    cards: dict = dict(card_doc.get("cards", {}))
    wm = _read_json(art.warehouse) if art.warehouse.exists() else {}
    base = doc.get("base_rows") or card_doc.get("base_rows") or wm.get("total_rows")
    sizer = _sizer(cfg, client, meta, wm, log)
    sizer.sample_scope = "partition"  # table counts drive the row cap: never undercount
    sizer.price_only = price_only
    sizer.sampled = set(doc.get("sampled", []))
    sizer.query_bytes = dict(doc.get("bytes", {}))
    errors: dict = {}
    trimmed: list[dict] = []
    grown: list[dict] = []
    budget = {"left": max_queries}

    def save():
        _write_json(
            art.estimates,
            {
                "rows": rows,
                "errors": errors,
                "base_rows": base,
                "wide_exclusions": exclusions,
                "sampled": sorted(sizer.sampled),
                "bytes": sizer.query_bytes,
            },
        )

    def count(items: list[dict]) -> None:
        items = items[: max(budget["left"], 0)]
        if not items:
            return
        got, errs = estimate_tables(client, cfg.model, cfg.explore, items, log, sizer=sizer)
        # Zero-dimension tables are 1 row by definition; no query is run for them.
        budget["left"] -= sum(1 for it in items if it["dimensions"])
        rows.update(got)
        errors.update(errs)

    if base is None:
        base = _base_rows(client, meta, cfg, sizer)
        if base is not None:  # no primary key -> no query was run
            budget["left"] -= 1
        log(f"base rows ({meta.base_view}): {base:,}" if base else "base rows: unknown")
    save()
    plan = propose(cfg)
    start_cov = plan.summary.covered_db_runtime_pct
    try:
        plan = _estimate_rounds(
            cfg,
            client,
            meta,
            plan,
            rows,
            cards,
            card_doc,
            exclusions,
            errors,
            trimmed,
            grown,
            budget,
            count,
            save,
            base,
            sizer,
            log,
            max_candidates,
            max_rounds,
            checks_per_round,
        )
    except PriceOnly as p:
        return {
            "price_only": True,
            "queries": p.n,
            "planned_gb": round(p.planned_bytes / GB, 2),
            "unpriced_queries": p.unpriced,
            "dry_runs_planned": sum(map(len, _cost_targets(cfg, plan, _load_shapes(art))))
            if sizer.supports_cost and meta.connection
            else 0,
            "note": "first batch only (counting the current plan); trim/grow checks may "
            "add up to --max-queries more. Cost-model dry runs are free (no data scanned)",
        }
    except SizingBudgetExceeded:
        save()  # keep everything counted so far
        raise
    cost_doc = cost_model(cfg, client, meta, plan, _load_shapes(art), sizer, log)
    _write_json(art.costs, cost_doc)
    plan = propose(cfg)
    return {
        "dry_runs": cost_doc.get("dry_runs", 0),
        "cost_note": cost_doc.get("note", ""),
        "queries_used": max_queries - budget["left"],
        "budget_exhausted": budget["left"] <= 0,
        "scan_gb": round(sizer.spent_bytes / GB, 2),
        "unpriced_queries": sizer.unpriced,
        "sampled_tables": len(sizer.sampled),
        "base_rows": base,
        "row_cap_wide": plan.row_cap_wide,
        "coverage_runtime_pct": {"before": start_cov, "after": plan.summary.covered_db_runtime_pct},
        "trimmed": trimmed,
        "size_checks": grown,
        "wide_exclusions": exclusions,
        "errors": errors,
    }


def _estimate_rounds(
    cfg,
    client,
    meta,
    plan,
    rows,
    cards,
    card_doc,
    exclusions,
    errors,
    trimmed,
    grown,
    budget,
    count,
    save,
    base,
    sizer,
    log,
    max_candidates,
    max_rounds,
    checks_per_round,
):
    art = Artifacts(cfg.work_dir())
    for rnd in range(1, max_rounds + 1):
        # 1) count planned tables. A real count can itself change the plan (packing
        # rejects a verified-too-big merge), so new counts mean "not converged yet".
        n_before = len(rows)
        count(
            [
                t.model_dump()
                for t in plan.aggregate_tables[: max_candidates or None]
                if spec_key(t.dimensions, t.filters) not in rows
            ]
        )
        save()
        plan = propose(cfg)
        cap = plan.row_cap_wide or cfg.thresholds.max_rows_wide
        changed = len(rows) > n_before
        # 2) trim oversized wide tables
        for t in plan.aggregate_tables:
            if t.type != "wide" or t.est_rows is None or t.est_rows <= cap:
                continue
            plain = [d for d in t.dimensions if not meta.time_info(d)]
            missing = [d for d in plain if d not in cards][: max(budget["left"], 0)]
            if missing:
                got, errs = probe_cardinality(
                    client, meta, cfg.model, cfg.explore, missing, log, sizer=sizer
                )
                budget["left"] -= len(missing)
                cards.update(got)
                errors.update(errs)
            known = [d for d in plain if d in cards]
            if not known:
                continue
            drop = max(known, key=lambda d: (cards[d], d))
            if drop not in exclusions.setdefault(t.domain, []):
                exclusions[t.domain].append(drop)
                trimmed.append(
                    {
                        "round": rnd,
                        "table": t.name,
                        "rows": t.est_rows,
                        "cap": cap,
                        "dropped": drop,
                        "cardinality": cards[drop],
                    }
                )
                log(
                    f"trim {t.name}: {t.est_rows:,} rows > cap {cap:,}; "
                    f"excluding {drop} ({cards[drop]:,} distinct)"
                )
                changed = True
        # 3) grow: verify the most valuable combinations rejected by the upper bound
        checks = [d for d in plan.pending_size_checks if spec_key(d, {}) not in rows][
            :checks_per_round
        ]
        if checks and budget["left"] > 0:
            before = dict(rows)
            count(
                [
                    {"name": f"size-check({len(d)} dims)", "dimensions": d, "filters": {}}
                    for d in checks
                ]
            )
            for d in checks:
                k = spec_key(d, {})
                if k in rows and k not in before:
                    fits = rows[k] <= cap
                    grown.append({"round": rnd, "dimensions": d, "rows": rows[k], "fits": fits})
                    log(
                        f"size-check {len(d)} dims: {rows[k]:,} rows "
                        f"({'fits' if fits else 'over'} cap {cap:,})"
                    )
                    changed = True
        if cards != card_doc.get("cards", {}):
            _write_json(art.cardinality, {**card_doc, "cards": cards, "base_rows": base})
        save()
        plan = propose(cfg)
        if not changed or budget["left"] <= 0:
            break
    # Make sure the final plan's tables are all counted (within budget).
    count(
        [
            t.model_dump()
            for t in plan.aggregate_tables[: max_candidates or None]
            if spec_key(t.dimensions, t.filters) not in rows
        ]
    )
    save()
    return propose(cfg)


# ---- cost model ---------------------------------------------------------------------
def _cost_targets(cfg: Config, plan: Plan, shapes: list[Shape]):
    """Tables to price (all planned), then shapes by DB runtime, capped at
    warehouse.max_dry_runs dry runs in total."""
    cap = max(cfg.warehouse.max_dry_runs, 0)
    tables = plan.aggregate_tables[:cap]
    ranked = sorted(shapes, key=lambda s: (-s.runtime_db, -s.runs_db, s.shape_id))
    return tables, ranked[: max(cap - len(tables), 0)]


def cost_model(
    cfg: Config,
    client: LookerClient,
    meta: ExploreMeta,
    plan: Plan,
    shapes: list[Shape],
    sizer: Sizer,
    log: Log = _noop,
) -> dict:
    """Free BigQuery dry runs: bytes per run of one representative query per shape
    (its heaviest filter variant) and the full build bytes of every planned table."""
    if not (sizer.supports_cost and meta.connection):
        return {
            "supported": False,
            "note": "dry-run pricing is not supported for this connection; no cost model",
        }
    tables, rep_shapes = _cost_targets(cfg, plan, shapes)
    doc: dict = {"supported": True, "shape_bytes": {}, "build_bytes": {}, "errors": {}}
    n = 0

    def price(body: dict) -> int:
        nonlocal n
        sql = client.run_inline(body, fmt="sql")
        n += 1  # one dry run (free: BigQuery prices it without scanning data)
        est = client.cost_estimate(meta.connection, sql)
        if est.get("cost_unit"):
            doc["cost_unit"] = est["cost_unit"]
        if est.get("cache_hit"):
            doc["cache_hits"] = doc.get("cache_hits", 0) + 1
        return int(est.get("cost") or 0)

    for t in tables:
        body = sizing_body(
            cfg.model, cfg.explore, t.dimensions + t.measures, {**sizer.base_filters, **t.filters}
        )
        if t.timezone:
            body["query_timezone"] = t.timezone
        try:
            doc["build_bytes"][build_key(t.dimensions, t.measures, t.filters)] = price(body)
        except (LookerCliError, ValueError, AttributeError) as e:
            doc["errors"][t.name] = str(e)
    for s in rep_shapes:
        v = s.variants[0]
        body = sizing_body(
            cfg.model,
            cfg.explore,
            sorted(set(s.dims) | set(s.queried_measures)),
            {**v.filters, **v.params},
        )
        if v.timezone:
            body["query_timezone"] = v.timezone
        try:
            doc["shape_bytes"][s.shape_id] = price(body)
        except (LookerCliError, ValueError, AttributeError) as e:
            doc["errors"][s.shape_id] = str(e)
    doc["dry_runs"] = n
    if n and not (doc["build_bytes"] or doc["shape_bytes"]):
        first = next(iter(doc["errors"].values()), "")
        doc["supported"] = False
        doc["note"] = f"all {n} dry runs failed ({first}); no cost model"
        log(f"cost model: {doc['note']}")
        return doc
    doc["note"] = (
        f"{n} dry runs (free, no data scanned): {len(doc['build_bytes'])} table builds, "
        f"{len(doc['shape_bytes'])} representative queries (one per shape, heaviest variant)"
    )
    log(f"cost model: {doc['note']}")
    return doc


# ---- triage -------------------------------------------------------------------------
TRIAGE_ROW_LIMIT = 50_000


def triage(
    cfg: Config,
    client: LookerClient,
    days: int = 30,
    top: int = 20,
    model: str | None = None,
    log: Log = _noop,
    include_system_activity: bool = False,
) -> dict:
    """Rank explores by DB runtime from System Activity (3 queries, no warehouse)."""
    chunks = date_chunks(days, days)
    start, end = chunks[0][0], chunks[-1][1]
    bodies = triage_bodies(
        start,
        end,
        cfg.ingest.exclude_sources,
        model,
        cfg.ingest.db_result_sources,
        TRIAGE_ROW_LIMIT,
        include_system_activity,
    )
    rows: dict[str, list] = {}
    for key, body in bodies.items():
        rows[key] = json.loads(client.run_inline(body, fmt="json") or "[]")
        log(f"triage {key}: {len(rows[key])} rows")
    explores = rank_explores(
        rows["runs"], rows["distinct"], rows["dashboards"], cfg.ingest.db_result_sources, top
    )
    port = f" --port {cfg.looker.port}" if cfg.looker.port else ""
    prof = f" --profile {cfg.looker.profile}" if cfg.looker.profile else " --profile <profile>"
    for e in explores:
        e["next_command"] = f"aggplan run{prof}{port} -m {e['model']} -e {e['explore']} --days 90"
    doc = {
        "window_days": days,
        "window_start": str(start),
        "window_end": str(end),
        "model": model,
        "include_system_activity": include_system_activity or bool(model),
        "sa_queries": len(bodies),
        "warehouse_queries": 0,
        "truncated": [k for k, r in rows.items() if len(r) >= TRIAGE_ROW_LIMIT],
        "explores": explores,
    }
    out = Path(cfg.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    _write_json(out / "triage.json", doc)
    (out / "triage.md").write_text(render_triage(doc))
    doc["files"] = [str(out / "triage.json"), str(out / "triage.md")]
    return doc


# ---- validate -----------------------------------------------------------------------
# Best-effort: the comments Looker writes into generated SQL when aggregate awareness
# picks a table, e.g.
#   -- use existing order_items::daily_sales in my_scratch.LR$...
#   -- Did not use order_items::monthly_sales; it does not include ... fields ...
# The formats are not a documented contract; unknown lines are ignored.
_USE_RE = re.compile(r"^\s*--\s*use existing\s+([\w.]+)::(\w+)", re.IGNORECASE | re.MULTILINE)
_SKIP_RE = re.compile(
    r"^\s*--\s*Did not use\s+([\w.]+)::(\w+)\s*[;:,]?\s*(.*)$", re.IGNORECASE | re.MULTILINE
)
COMMENT_FORMATS = [
    "-- use existing <explore>::<aggregate_table> [in <schema.table>]",
    "-- Did not use <explore>::<aggregate_table>; <reason>",
]


def parse_aa_comments(sql: str) -> dict:
    """{"used": table or None, "skipped": {table: reason}} from Looker's SQL comments."""
    used = _USE_RE.search(sql or "")
    return {
        "used": used.group(2).lower() if used else None,
        "skipped": {m.group(2).lower(): m.group(3).strip() for m in _SKIP_RE.finditer(sql or "")},
    }


def _verdict(table: str, parsed: dict) -> tuple[str, str]:
    name = table.lower()
    if parsed["used"] == name:
        return "PASS", ""
    if parsed["used"]:
        return "OTHER", f"served by {parsed['used']}"
    if name in parsed["skipped"]:
        return "FAIL", parsed["skipped"][name] or "Looker did not use it"
    return "NOT_FOUND", "no aggregate-awareness comment for this table (not in the LookML yet?)"


def _table_spec(t, plan: Plan) -> TableSpec:
    return TableSpec(
        t.type,
        t.domain,
        set(t.dimensions),
        set(t.measures),
        dict(t.filters),
        set(plan.required_fields) & set(t.dimensions),
        timezone=t.timezone or "",
    )


def validate(
    cfg: Config, client: LookerClient, dev: bool = True, per_table: int = 3, log: Log = _noop
) -> dict:
    """Generate SQL (never run it) for each table's example and representative
    queries, in the dev workspace when possible, and read Looker's aggregate-awareness
    comments into PASS / FAIL / NOT_FOUND / OTHER per table. No warehouse queries."""
    art = Artifacts(cfg.work_dir())
    plan = Plan.model_validate_json(art.plan.read_text())
    meta = _meta(_read_json(art.explore_meta), cfg)
    shapes = _load_shapes(art)
    workspace, switched, note = "production", False, ""
    if dev:
        try:
            client.update_session("dev")
            switched = True
            workspace = client.session().get("workspace_id") or "production"
        except LookerCliError as e:
            note = f"switching to dev failed: {e}. "
        if workspace != "dev":
            note += (
                "Could not keep the API session in the dev workspace (each looker-cli call "
                "starts a new session unless the token is reused: looker.token_file); "
                "validated against production LookML."
            )
        else:
            note += (
                "Dev mode checks the branch the API user has checked out: the API user must "
                "be the LookML developer, or have the branch with the aggregate tables "
                "checked out. "
            )
    if workspace != "dev":
        note += (
            " Outside Development Mode Looker may only print `-- use existing`; the "
            "`-- Did not use …` reasons are dev-mode comments. Only PASS is conclusive "
            "here, and NOT_FOUND is expected for tables Looker didn't pick."
        )
    out_tables, n_queries = [], 0
    try:
        for t in plan.aggregate_tables:
            items: list[dict] = []
            for qid in t.example_query_ids[:per_table]:
                items.append({"source": "example_query", "query_id": qid})
            spec = _table_spec(t, plan)
            seen = {i["query_id"] for i in items}
            reps = sorted(
                (
                    (s, v)
                    for s in shapes
                    for v in s.variants
                    if covers(spec, s, v, meta) and not (set(v.query_ids) & seen)
                ),
                key=lambda sv: (-sv[1].runtime_db, -sv[1].runs_db),
            )[:per_table]
            for s, v in reps:
                items.append({"source": "representative", "shape": s, "variant": v})
            results, counts, reasons = [], {}, []
            for it in items:
                try:
                    if it["source"] == "example_query":
                        sql = client.query_sql(it["query_id"])
                        ref = {"query_id": it["query_id"]}
                    else:
                        s, v = it["shape"], it["variant"]
                        body = sizing_body(
                            cfg.model,
                            cfg.explore,
                            sorted(set(s.dims) | set(s.queried_measures)),
                            {**v.filters, **v.params},
                        )
                        body["limit"] = "500"
                        if v.timezone:
                            body["query_timezone"] = v.timezone
                        sql = client.run_inline(body, fmt="sql")
                        ref = {"shape_id": s.shape_id, "timezone": v.timezone}
                except LookerCliError as e:
                    if e.kind in ("auth", "permission", "network", "missing"):
                        raise
                    results.append({"source": it["source"], "verdict": "ERROR", "reason": str(e)})
                    continue
                n_queries += 1
                parsed = parse_aa_comments(sql)
                verdict, reason = _verdict(t.name, parsed)
                counts[verdict] = counts.get(verdict, 0) + 1
                if reason and verdict in ("FAIL", "OTHER") and reason not in reasons:
                    reasons.append(reason)
                results.append(
                    {
                        "source": it["source"],
                        **ref,
                        "verdict": verdict,
                        "used": parsed["used"],
                        "reason": reason,
                    }
                )
            if counts.get("FAIL"):
                verdict = "FAIL"
            elif counts.get("PASS"):
                verdict = "PASS"
            elif counts.get("OTHER"):
                verdict = "OTHER"
            else:
                verdict = "NOT_FOUND"
            log(f"validate {t.name}: {verdict} {counts}")
            out_tables.append(
                {
                    "name": t.name,
                    "verdict": verdict,
                    "counts": counts,
                    "reasons": reasons,
                    "queries": results,
                }
            )
    finally:
        if switched:
            try:
                client.update_session("production")
            except LookerCliError as e:
                note += f" Could not switch the session back to production: {e}."
    doc = {
        "workspace": workspace,
        "dev_requested": dev,
        "queries": n_queries,
        "warehouse_queries": 0,
        "note": note.strip() or "SQL generated only; nothing ran on the warehouse.",
        "comment_formats": COMMENT_FORMATS,
        "tables": out_tables,
    }
    _write_json(art.validate, doc)
    plan.validation = doc
    art.plan.write_text(plan.model_dump_json(indent=2))
    art.md.write_text(render_markdown(plan))
    write_csv(plan, art.csv)
    return doc


# ---- report -------------------------------------------------------------------------
def report(cfg: Config, formats: list[str]) -> dict:
    art = Artifacts(cfg.work_dir())
    plan = Plan.model_validate_json(art.plan.read_text())
    written = [str(art.plan)]
    if "md" in formats:
        art.md.write_text(render_markdown(plan))
        written.append(str(art.md))
    if "csv" in formats:
        write_csv(plan, art.csv)
        written.append(str(art.csv))
    return {"written": written}
