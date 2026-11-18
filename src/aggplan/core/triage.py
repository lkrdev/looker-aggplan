"""Rank explores by the database time they cause (System Activity rows in, report out).

Pure: takes the JSON rows of the three `aggplan triage` System Activity queries.
Distinct counts (users, dashboards, looks) come from their own query grouped by
explore only, because count-distinct values can't be summed across result sources.
"""

from __future__ import annotations

import math
from collections import defaultdict

from aggplan.core.normalize import dashboard_kind, dashboard_title


def _num(v) -> float:
    try:
        x = float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if math.isnan(x) else x


def _key(r: dict) -> tuple[str, str]:
    return str(r.get("query.model") or ""), str(r.get("query.view") or "")


def rank_explores(
    runs_rows: list[dict],
    distinct_rows: list[dict],
    dashboard_rows: list[dict],
    db_result_sources: list[str],
    top: int = 20,
    top_dashboards: int = 3,
) -> list[dict]:
    db = {s.lower() for s in db_result_sources}
    acc: dict[tuple[str, str], dict] = defaultdict(
        lambda: {"total_runs": 0, "db_runs": 0, "db_runtime_s": 0.0, "cache_runs": 0}
    )
    for r in runs_rows:
        k = _key(r)
        if not k[0] or not k[1]:
            continue
        a = acc[k]
        n = int(_num(r.get("history.query_run_count")))
        src = str(r.get("history.result_source") or "").strip().lower()
        a["total_runs"] += n
        if src in db:
            a["db_runs"] += n
            a["db_runtime_s"] += _num(r.get("history.total_runtime"))
        elif src == "cache":
            a["cache_runs"] += n
    distinct = {_key(r): r for r in distinct_rows}
    dashes: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in dashboard_rows:
        did = str(r.get("history.dashboard_id") or r.get("dashboard.id") or "").strip()
        if not did:
            continue  # runs not from a dashboard
        dashes[_key(r)].append(
            {
                "id": did,
                "kind": dashboard_kind(did),
                "title": dashboard_title(did, str(r.get("dashboard.title") or "").strip()),
                "db_runs": int(_num(r.get("history.query_run_count"))),
                "db_runtime_s": round(_num(r.get("history.total_runtime")), 1),
            }
        )
    out = []
    for (model, view), a in acc.items():
        d = distinct.get((model, view), {})
        top_d = sorted(dashes.get((model, view), []), key=lambda x: (-x["db_runtime_s"], x["id"]))
        out.append(
            {
                "model": model,
                "explore": view,
                "db_runs": a["db_runs"],
                "db_runtime_s": round(a["db_runtime_s"], 1),
                "avg_db_runtime_s": round(a["db_runtime_s"] / a["db_runs"], 2)
                if a["db_runs"]
                else None,
                "total_runs": a["total_runs"],
                "cache_hit_pct": round(100.0 * a["cache_runs"] / a["total_runs"], 1)
                if a["total_runs"]
                else None,
                "distinct_users": int(_num(d.get("user.count"))) if d else None,
                "dashboards": int(_num(d.get("dashboard.count"))) if d else None,
                "looks": int(_num(d.get("look.count"))) if d else None,
                "top_dashboards": top_d[:top_dashboards],
            }
        )
    out.sort(key=lambda e: (-e["db_runtime_s"], -e["db_runs"], e["model"], e["explore"]))
    for i, e in enumerate(out, 1):
        e["rank"] = i
    return out[:top]
