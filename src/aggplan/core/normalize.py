"""Ingest + normalization of query history (CSV/JSON from Looker or user exports)."""

from __future__ import annotations

import hashlib
import io
import json
import multiprocessing as mp
import os
import re
import warnings
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import pandas as pd

CANONICAL_COLUMNS: dict[str, list[str]] = {
    "query_id": ["queryid", "historyqueryid", "id", "querysid"],
    "fields": ["queryfields", "fields", "queryformattedfields", "fieldsused", "queryfieldsused"],
    "filters": ["queryfilters", "filters", "queryformattedfilters", "filtersused"],
    "pivots": ["querypivots", "pivots", "queryformattedpivots", "pivotsused", "querypivotsused"],
    "dynamic_fields": ["querycustomfields", "querydynamicfields", "customfields", "dynamicfields"],
    "timezone": ["queryquerytimezone", "querytimezone", "timezone"],
    "result_source": ["historyresultsource", "resultsource"],
    "runs": ["historyqueryruncount", "queryruncount", "runcount", "runs", "historycount"],
    "total_runtime": [
        "historytotalruntimeinseconds",
        "totalruntimeinseconds",
        "historytotalruntime",
        "totalruntime",
    ],
    "avg_runtime": [
        "historyaverageruntimeinseconds",
        "averageruntimeinseconds",
        "historyaverageruntime",
        "averageruntime",
    ],
    # Optional attribution columns (System Activity sources query, or a user export).
    "dashboard_id": ["historydashboardid", "dashboardid"],
    "dashboard_title": ["dashboardtitle"],
    "look_id": ["historylookid", "lookid"],
    "look_title": ["looktitle"],
    "source": ["historysource", "source"],
}
REQUIRED = ["fields", "runs"]
SOURCE_COLUMNS = ["query_id", "kind", "id", "title", "runs_total", "runs_db", "runtime_db"]

NORMALIZED_COLUMNS = [
    "query_id",
    "fields",
    "pivots",
    "filters",
    "dynamic_fields",
    "timezone",
    "runs_total",
    "runs_db",
    "runtime_db",
]


def _key(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(header).lower())


def detect_columns(headers: list[str], overrides: dict[str, str] | None = None) -> dict[str, str]:
    """Map canonical name -> actual header."""
    overrides = overrides or {}
    by_key = {_key(h): h for h in headers}
    out: dict[str, str] = {}
    for canon, cands in CANONICAL_COLUMNS.items():
        if canon in overrides:
            if overrides[canon] not in headers:
                raise ValueError(f"column_map: '{overrides[canon]}' not in input headers")
            out[canon] = overrides[canon]
            continue
        for c in cands:
            if c in by_key:
                out[canon] = by_key[c]
                break
    missing = [r for r in REQUIRED if r not in out]
    if missing:
        raise ValueError(
            f"Could not detect required columns {missing} in headers {headers}. "
            f"Use ingest.column_map in aggplan.yaml or --column-map canonical=Header."
        )
    return out


def read_table(path: str | Path) -> pd.DataFrame:
    p = Path(path)
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() == ".json" or text.lstrip().startswith("["):
        return pd.DataFrame(json.loads(text) or [])
    return pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)


def _is_empty(v) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() in ("", "null")


def parse_list(v) -> list[str]:
    if _is_empty(v):
        return []
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    s = str(v).strip()
    if s.startswith("["):
        try:
            return [str(x).strip() for x in json.loads(s) if str(x).strip()]
        except json.JSONDecodeError:
            pass
    return [x.strip().strip('"') for x in re.split(r"[,\n]", s) if x.strip()]


_SPLIT = re.compile(r"(?<!\^),")


def canonical_expr(expr: str) -> str:
    """Trim spaces and sort comma-separated value lists (respecting ^, escapes)."""
    expr = str(expr).strip()
    # Only plain value lists are order-insensitive; ranges/intervals like "[0,12]",
    # "(1,5]" or functions must keep their commas and order.
    if any(c in expr for c in "[]()"):
        return expr
    parts = [p.strip() for p in _SPLIT.split(expr)]
    if len(parts) > 1:
        return ",".join(sorted(p for p in parts if p))
    return expr


def parse_filters(v) -> dict[str, str]:
    if _is_empty(v):
        return {}
    data: dict = {}
    if isinstance(v, dict):
        data = v
    else:
        s = str(v).strip()
        if s.startswith("{"):
            try:
                data = json.loads(s)
            except json.JSONDecodeError:
                data = {}
        else:
            for line in s.splitlines():
                if ":" in line:
                    k, _, val = line.partition(":")
                    data[k.strip()] = val.strip()
    out = {}
    for k, val in data.items():
        if _is_empty(val):
            continue
        out[str(k).strip()] = canonical_expr(val)
    return dict(sorted(out.items()))


def _num(v) -> float:
    if _is_empty(v):
        return float("nan")
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return float("nan")


def _memo_map(s: pd.Series, fn) -> pd.Series:
    """Apply `fn` once per distinct value (System Activity repeats strings heavily)."""
    keys = s.astype(str)
    uniq = keys.unique()
    table = {u: fn(u) for u in uniq}
    return keys.map(table)


def _fields_key(v) -> str:
    return json.dumps(sorted(set(parse_list(v))))


def _filters_key(v) -> str:
    return json.dumps(parse_filters(v), sort_keys=True)


def _num_series(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(",", "", regex=False), errors="coerce")


def _empty_mask(s: pd.Series) -> pd.Series:
    st = s.astype(str).str.strip()
    return s.isna() | st.isin(["", "null", "None", "nan"])


def normalize(
    df: pd.DataFrame,
    db_result_sources: list[str],
    column_map: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Raw history rows -> one row per distinct query with run/runtime totals.

    Vectorized: each distinct fields/pivots/filters string is parsed once, then the
    frame is aggregated with pandas group-bys.
    """
    if df.empty:
        return pd.DataFrame(columns=NORMALIZED_COLUMNS)
    cols = detect_columns(list(df.columns), column_map)
    out = pd.DataFrame(index=df.index)
    out["fields"] = _memo_map(df[cols["fields"]], _fields_key)
    keep = out["fields"] != "[]"
    if not keep.any():
        return pd.DataFrame(columns=NORMALIZED_COLUMNS)
    out["pivots"] = _memo_map(df[cols["pivots"]], _fields_key) if "pivots" in cols else "[]"
    out["filters"] = _memo_map(df[cols["filters"]], _filters_key) if "filters" in cols else "{}"
    out["dynamic_fields"] = (
        ~_empty_mask(df[cols["dynamic_fields"]]) if "dynamic_fields" in cols else False
    )
    if "timezone" in cols:
        tz = df[cols["timezone"]]
        out["timezone"] = tz.astype(str).where(~_empty_mask(tz), "")
    else:
        out["timezone"] = ""
    runs = _num_series(df[cols["runs"]]).fillna(0.0)
    if "result_source" in cols:
        db_sources = {x.lower() for x in db_result_sources}
        is_db = df[cols["result_source"]].astype(str).str.strip().str.lower().isin(db_sources)
    else:
        is_db = pd.Series(True, index=df.index)
    if "total_runtime" in cols:
        rt = _num_series(df[cols["total_runtime"]])
    elif "avg_runtime" in cols:
        rt = _num_series(df[cols["avg_runtime"]]) * runs
    else:
        rt = pd.Series(float("nan"), index=df.index)
    has_rt = bool(rt[keep].notna().any())
    out["runs_total"] = runs
    out["runs_db"] = runs.where(is_db, 0.0)
    out["runtime_db"] = rt.fillna(0.0).where(is_db, 0.0)
    if "query_id" in cols:
        qid = df[cols["query_id"]].astype(str).str.strip()
        missing = _empty_mask(df[cols["query_id"]])
    else:
        qid = pd.Series("", index=df.index)
        missing = pd.Series(True, index=df.index)
    if missing.any():
        sig = (
            "["
            + out["fields"]
            + ", "
            + out["pivots"].astype(str)
            + ", "
            + out["filters"].astype(str)
            + "]"
        )
        hashed = _memo_map(sig, lambda x: "h" + hashlib.sha1(x.encode()).hexdigest()[:10])
        qid = qid.where(~missing, hashed)
    out["query_id"] = qid
    out = out[keep]
    agg = (
        out.groupby("query_id", sort=True)
        .agg(
            fields=("fields", "first"),
            pivots=("pivots", "first"),
            filters=("filters", "first"),
            dynamic_fields=("dynamic_fields", "max"),
            timezone=("timezone", "first"),
            runs_total=("runs_total", "sum"),
            runs_db=("runs_db", "sum"),
            runtime_db=("runtime_db", "sum"),
        )
        .reset_index()
    )
    if not has_rt:
        agg["runtime_db"] = float("nan")
    agg["dynamic_fields"] = agg["dynamic_fields"].astype(bool)
    agg["runs_total"] = agg["runs_total"].astype(int)
    agg["runs_db"] = agg["runs_db"].astype(int)
    return agg[NORMALIZED_COLUMNS]


DASHBOARD_KINDS = ("dashboard", "lookml_dashboard")


def dashboard_kind(dash_id: str) -> str:
    """LookML dashboards are recorded as `model::name` string ids."""
    return "lookml_dashboard" if "::" in dash_id else "dashboard"


def dashboard_title(dash_id: str, title: str) -> str:
    """System Activity's dashboard.title only joins user-defined dashboards."""
    if title:
        return title
    if "::" in dash_id:
        return f"{dash_id} (LookML dashboard)"
    return f"Dashboard {dash_id} (untitled or deleted)"


def classify_source(dash_id: str, look_id: str, source: str) -> tuple[str, str]:
    """(kind, id): dashboard | lookml_dashboard | look | explore | api | other."""
    if dash_id:
        return dashboard_kind(dash_id), dash_id
    if look_id:
        return "look", look_id
    s = source.lower()
    if s == "explore":
        return "explore", ""
    if s.startswith("api") or s in ("embed", "sdk"):
        return "api", source
    return "other", source


def extract_sources(
    df: pd.DataFrame,
    db_result_sources: list[str],
    column_map: dict[str, str] | None = None,
    require_fields: bool = True,
) -> pd.DataFrame | None:
    """Runs and runtime per query id x where it ran from (dashboard / look / source).

    None when the input has no attribution columns or no query ids (rows without a
    query id can't be joined to shapes)."""
    if df.empty:
        return None
    if require_fields:
        cols = detect_columns(list(df.columns), column_map)
    else:
        by_key = {_key(h): h for h in df.columns}
        cols = {}
        for c, ks in CANONICAL_COLUMNS.items():
            hit = next((by_key[k] for k in ks if k in by_key), None)
            if hit is not None:
                cols[c] = hit
    if "query_id" not in cols or not any(c in cols for c in ("dashboard_id", "look_id", "source")):
        return None

    def col(name: str) -> pd.Series:
        if name not in cols:
            return pd.Series("", index=df.index)
        s = df[cols[name]]
        return s.astype(str).str.strip().where(~_empty_mask(s), "")

    qid = col("query_id")
    dash, dtitle, look, ltitle, src = (
        col("dashboard_id"),
        col("dashboard_title"),
        col("look_id"),
        col("look_title"),
        col("source"),
    )
    runs = _num_series(df[cols["runs"]]).fillna(0.0) if "runs" in cols else 0.0
    rt = _num_series(df[cols["total_runtime"]]).fillna(0.0) if "total_runtime" in cols else 0.0
    if "result_source" in cols:
        db_sources = {x.lower() for x in db_result_sources}
        is_db = df[cols["result_source"]].astype(str).str.strip().str.lower().isin(db_sources)
    else:
        is_db = pd.Series(True, index=df.index)
    kinds = [classify_source(d, lk, s) for d, lk, s in zip(dash, look, src, strict=True)]
    out = pd.DataFrame(
        {
            "query_id": qid,
            "kind": [k for k, _ in kinds],
            "id": [i for _, i in kinds],
            "title": [
                (
                    dashboard_title(i, dt)
                    if k in DASHBOARD_KINDS
                    else (lt or f"Look {i}")
                    if k == "look"
                    else (s or k)
                )
                for (k, i), dt, lt, s in zip(kinds, dtitle, ltitle, src, strict=True)
            ],
            "runs_total": runs,
            "runs_db": pd.Series(runs, index=df.index).where(is_db, 0.0),
            "runtime_db": pd.Series(rt, index=df.index).where(is_db, 0.0),
        }
    )
    out = out[out["query_id"] != ""]
    if out.empty:
        return None
    agg = (
        out.groupby(["query_id", "kind", "id", "title"], sort=True)[
            ["runs_total", "runs_db", "runtime_db"]
        ]
        .sum()
        .reset_index()
    )
    return agg[SOURCE_COLUMNS]


def _normalize_batch(args) -> pd.DataFrame:
    df, db_result_sources, column_map = args
    return normalize(df, db_result_sources, column_map)


def normalize_parallel(
    df: pd.DataFrame,
    db_result_sources: list[str],
    column_map: dict[str, str] | None = None,
    *,
    threshold_rows: int = 250_000,
    max_workers: int = 8,
) -> pd.DataFrame:
    """Normalize in a process pool when the frame is large; identical output otherwise."""
    workers = max(1, min(max_workers, os.cpu_count() or 1))
    if len(df) < threshold_rows or workers <= 1:
        return normalize(df, db_result_sources, column_map)
    n_batches = min(workers, max(2, len(df) // max(threshold_rows // 2, 1)))
    size = -(-len(df) // n_batches)
    batches = [df.iloc[i : i + size] for i in range(0, len(df), size)]
    # spawn: fork is unsafe here (pyarrow/numpy native thread pools can deadlock a
    # forked child). spawn re-imports __main__, so library callers need the usual
    # `if __name__ == "__main__":` guard; if the pool can't start we fall back.
    ctx = mp.get_context("spawn")
    try:
        with ProcessPoolExecutor(max_workers=len(batches), mp_context=ctx) as ex:
            parts = list(
                ex.map(_normalize_batch, [(b, db_result_sources, column_map) for b in batches])
            )
    except (BrokenProcessPool, RuntimeError, OSError) as e:
        warnings.warn(f"process pool unavailable ({e}); normalizing sequentially", stacklevel=2)
        return normalize(df, db_result_sources, column_map)
    return merge_normalized(parts)


def _normalize_rowwise(
    df: pd.DataFrame,
    db_result_sources: list[str],
    column_map: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Reference row-by-row implementation (kept for equivalence tests)."""
    if df.empty:
        return pd.DataFrame(columns=NORMALIZED_COLUMNS)
    cols = detect_columns(list(df.columns), column_map)
    db_sources = {s.lower() for s in db_result_sources}
    records = []
    for row in df.to_dict("records"):
        fields = sorted(set(parse_list(row[cols["fields"]])))
        if not fields:
            continue
        pivots = sorted(set(parse_list(row[cols["pivots"]]))) if "pivots" in cols else []
        filters = parse_filters(row[cols["filters"]]) if "filters" in cols else {}
        dyn = not _is_empty(row[cols["dynamic_fields"]]) if "dynamic_fields" in cols else False
        tz = (
            ""
            if "timezone" not in cols or _is_empty(row[cols["timezone"]])
            else str(row[cols["timezone"]])
        )
        runs = _num(row[cols["runs"]])
        runs = 0.0 if pd.isna(runs) else runs
        if "result_source" in cols:
            rs = str(row[cols["result_source"]]).strip().lower()
            is_db = rs in db_sources
        else:
            is_db = True
        if "total_runtime" in cols:
            rt = _num(row[cols["total_runtime"]])
        elif "avg_runtime" in cols:
            rt = _num(row[cols["avg_runtime"]]) * runs
        else:
            rt = float("nan")
        sig = json.dumps([fields, pivots, filters], sort_keys=True)
        qid = (
            str(row[cols["query_id"]]).strip()
            if "query_id" in cols and not _is_empty(row[cols["query_id"]])
            else "h" + hashlib.sha1(sig.encode()).hexdigest()[:10]
        )
        records.append(
            {
                "query_id": qid,
                "fields": json.dumps(fields),
                "pivots": json.dumps(pivots),
                "filters": json.dumps(filters, sort_keys=True),
                "dynamic_fields": dyn,
                "timezone": tz,
                "runs_total": runs,
                "runs_db": runs if is_db else 0.0,
                "runtime_db": (0.0 if pd.isna(rt) else rt) if is_db else 0.0,
                "_has_rt": not pd.isna(rt),
            }
        )
    if not records:
        return pd.DataFrame(columns=NORMALIZED_COLUMNS)
    raw = pd.DataFrame.from_records(records)
    agg = (
        raw.groupby("query_id", sort=True)
        .agg(
            fields=("fields", "first"),
            pivots=("pivots", "first"),
            filters=("filters", "first"),
            dynamic_fields=("dynamic_fields", "max"),
            timezone=("timezone", "first"),
            runs_total=("runs_total", "sum"),
            runs_db=("runs_db", "sum"),
            runtime_db=("runtime_db", "sum"),
            _has_rt=("_has_rt", "max"),
        )
        .reset_index()
    )
    if not agg["_has_rt"].any():
        agg["runtime_db"] = float("nan")
    agg = agg.drop(columns=["_has_rt"])
    agg["runs_total"] = agg["runs_total"].astype(int)
    agg["runs_db"] = agg["runs_db"].astype(int)
    return agg[NORMALIZED_COLUMNS]


def merge_normalized(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """Merge chunked normalized frames (same query id across date chunks)."""
    frames = [f for f in frames if not f.empty]
    if not frames:
        return pd.DataFrame(columns=NORMALIZED_COLUMNS)
    df = pd.concat(frames, ignore_index=True)
    has_rt = df["runtime_db"].notna().any()
    out = (
        df.groupby("query_id", sort=True)
        .agg(
            fields=("fields", "first"),
            pivots=("pivots", "first"),
            filters=("filters", "first"),
            dynamic_fields=("dynamic_fields", "max"),
            timezone=("timezone", "first"),
            runs_total=("runs_total", "sum"),
            runs_db=("runs_db", "sum"),
            runtime_db=("runtime_db", "sum"),
        )
        .reset_index()
    )
    if not has_rt:
        out["runtime_db"] = float("nan")
    return out[NORMALIZED_COLUMNS]
