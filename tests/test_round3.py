"""`aggplan triage` and per-dashboard attribution (`serves`, `why`, dashboards affected)."""

import json

import pandas as pd
from conftest import FIX, low_config
from typer.testing import CliRunner

from aggplan import cli, pipeline
from aggplan.core.normalize import extract_sources
from aggplan.core.triage import rank_explores
from aggplan.looker.fake import FakeLookerCli
from aggplan.models import Plan

runner = CliRunner()
DB = ["query"]


# ---- triage ----------------------------------------------------------------------------
RUNS = [
    {"query.model": "m", "query.view": "a", "history.result_source": "query",
     "history.query_run_count": 10, "history.total_runtime": 100.0},
    {"query.model": "m", "query.view": "a", "history.result_source": "cache",
     "history.query_run_count": 30, "history.total_runtime": 1.0},
    {"query.model": "m", "query.view": "b", "history.result_source": "query",
     "history.query_run_count": 50, "history.total_runtime": 500.0},
    {"query.model": "m", "query.view": "b", "history.result_source": "pdt",
     "history.query_run_count": 10, "history.total_runtime": 5.0},
]  # fmt: skip
DISTINCT = [
    {"query.model": "m", "query.view": "a", "user.count": 7, "dashboard.count": 2,
     "look.count": 1},
    {"query.model": "m", "query.view": "b", "user.count": 3, "dashboard.count": 4,
     "look.count": 0},
]  # fmt: skip
DASHES = [
    {"query.model": "m", "query.view": "b", "history.dashboard_id": str(i), "dashboard.title": f"D{i}",
     "history.query_run_count": i, "history.total_runtime": 10.0 * i}
    for i in range(1, 6)
] + [
    {"query.model": "m", "query.view": "b", "history.dashboard_id": None, "dashboard.title": None,
     "history.query_run_count": 9, "history.total_runtime": 999.0}
]  # fmt: skip


def test_rank_explores():
    out = rank_explores(RUNS, DISTINCT, DASHES, DB, top=20)
    assert [e["explore"] for e in out] == ["b", "a"]
    b, a = out
    assert (b["db_runs"], b["db_runtime_s"], b["avg_db_runtime_s"]) == (50, 500.0, 10.0)
    assert b["total_runs"] == 60 and b["cache_hit_pct"] == 0.0
    assert a["cache_hit_pct"] == 75.0 and a["total_runs"] == 40
    # count-distinct values are taken as reported, never summed across result sources
    assert (a["distinct_users"], a["dashboards"], a["looks"]) == (7, 2, 1)
    assert [d["id"] for d in b["top_dashboards"]] == ["5", "4", "3"]
    assert a["top_dashboards"] == [] and b["rank"] == 1
    assert len(rank_explores(RUNS, DISTINCT, DASHES, DB, top=1)) == 1


def _triage_fake():
    def sa(body):
        f = body["fields"]
        if "user.count" in f:
            return DISTINCT
        if "history.dashboard_id" in f:
            return DASHES
        return RUNS

    return FakeLookerCli(sa_json_fn=sa)


def test_pipeline_triage_writes_files(tmp_path):
    cfg = low_config(tmp_path)
    fake = _triage_fake()
    doc = pipeline.triage(cfg, fake, days=30, top=5, model="m")
    assert doc["sa_queries"] == 3 and doc["warehouse_queries"] == 0
    assert doc["explores"][0]["next_command"].endswith("-m m -e b --days 90")
    bodies = [c for c in fake.calls if c[0] == "run_inline"]
    assert len(bodies) == 3 and all(c[1] == "system__activity" for c in bodies)
    saved = json.loads((tmp_path / "triage.json").read_text())
    assert saved["explores"][0]["explore"] == "b"
    md = (tmp_path / "triage.md").read_text()
    assert "Suggested next commands" in md and "D5 (50.0s)" in md


def test_triage_bodies_filters():
    from datetime import date

    from aggplan.looker.queries import triage_bodies

    b = triage_bodies(date(2026, 1, 1), date(2026, 1, 31), ["sqlrunner"], "my_model", DB, 10)
    # Without -m, aggplan's own System Activity model is excluded unless asked for.
    d = triage_bodies(date(2026, 1, 1), date(2026, 1, 31), [], None, DB, 10)
    assert all(x["filters"]["query.model"] == "-system^_^_activity" for x in d.values())
    k = triage_bodies(date(2026, 1, 1), date(2026, 1, 31), [], None, DB, 10, True)
    assert all("query.model" not in x["filters"] for x in k.values())
    assert b["dashboards"]["filters"]["history.result_source"] == "query"
    assert all(x["filters"]["query.model"] == "my^_model" for x in b.values())
    assert b["runs"]["filters"]["history.source"] == "-sqlrunner"
    assert "history.result_source" not in b["distinct"]["fields"]


def test_cli_triage(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_client", lambda cfg: _triage_fake())
    res = runner.invoke(cli.app, ["triage", "--out-dir", str(tmp_path), "--top", "2", "--json"])
    assert res.exit_code == 0, res.output
    data = json.loads(res.stdout[res.stdout.index("{") :])
    assert data["ok"] and [e["explore"] for e in data["explores"]] == ["b", "a"]


# ---- sources / attribution ------------------------------------------------------------
def test_extract_sources_kinds_and_db_runs():
    rows = [
        {"query.id": 1, "history.dashboard_id": "7", "dashboard.title": "KPIs",
         "history.look_id": None, "look.title": None, "history.source": "dashboard",
         "history.result_source": "query", "history.query_run_count": 3,
         "history.total_runtime": 30.0},
        {"query.id": 1, "history.dashboard_id": "7", "dashboard.title": "KPIs",
         "history.look_id": None, "look.title": None, "history.source": "dashboard",
         "history.result_source": "cache", "history.query_run_count": 5,
         "history.total_runtime": 0.0},
        {"query.id": 2, "history.dashboard_id": None, "dashboard.title": None,
         "history.look_id": "9", "look.title": "Weekly", "history.source": "look",
         "history.result_source": "query", "history.query_run_count": 1,
         "history.total_runtime": 4.0},
        {"query.id": 3, "history.dashboard_id": None, "dashboard.title": None,
         "history.look_id": None, "look.title": None, "history.source": "api4",
         "history.result_source": "query", "history.query_run_count": 2,
         "history.total_runtime": 2.0},
    ]  # fmt: skip
    src = extract_sources(pd.DataFrame(rows), DB, require_fields=False)
    by = {(r["query_id"], r["kind"]): r for r in src.to_dict("records")}
    assert by[("1", "dashboard")]["runs_db"] == 3 and by[("1", "dashboard")]["runs_total"] == 8
    assert by[("1", "dashboard")]["title"] == "KPIs"
    assert by[("2", "look")]["id"] == "9" and by[("2", "look")]["title"] == "Weekly"
    assert by[("3", "api")]["id"] == "api4"
    assert (
        extract_sources(pd.DataFrame([{"query.id": 1, "x": 2}]), DB, require_fields=False) is None
    )


def _history():
    return pd.read_csv(FIX / "thelook_order_items_history.csv", dtype=str, keep_default_na=False)


def _dash_for(qid: str) -> tuple[str, str]:
    return ("1", "Sales KPIs") if int(qid) % 2 == 0 else ("2", "Ops Board")


def _source_rows():
    rows = []
    for r in _history().to_dict("records"):
        did, title = _dash_for(r["Query ID"])
        rows.append(
            {
                "query.id": r["Query ID"],
                "history.dashboard_id": did,
                "dashboard.title": title,
                "history.look_id": None,
                "look.title": None,
                "history.source": "dashboard",
                "history.result_source": r["History Result Source"],
                "history.query_run_count": r["History Query Run Count"],
                "history.total_runtime": r["History Total Runtime in Seconds"],
            }
        )
    return rows


def _sources_fake():
    served = []

    def sa(body):
        # Like the chunked history fake: all rows in the first sources chunk.
        if "history.dashboard_id" not in body["fields"]:
            return []
        served.append(body["filters"]["history.created_date"])
        return _source_rows() if len(served) == 1 else []

    return FakeLookerCli(
        explores={
            ("thelook", "order_items"): json.loads(
                (FIX / "thelook_order_items_meta.json").read_text()
            )
        },
        history_csv=(FIX / "thelook_order_items_history.csv").read_text(),
        sa_json_fn=sa,
    )


def test_api_ingest_attributes_tables_to_dashboards(tmp_path):
    cfg = low_config(tmp_path)
    cfg.ingest.days, cfg.ingest.chunk_days = 14, 7
    fake = _sources_fake()
    info = pipeline.ingest(cfg, fake, None)
    # 2 history chunks + 2 sources chunks, each with its own date range
    assert info["sa_queries"] == 4 and info["sources"]["rows"] > 0
    assert info["sources"]["chunks"] == 2 and info["sources"]["truncated"] is False
    pipeline.enrich(cfg, fake, None)
    pipeline.analyze(cfg)
    plan = pipeline.propose(cfg)
    assert plan.attribution_note == ""
    t1 = plan.aggregate_tables[0]
    assert t1.serves and {s.kind for s in t1.serves} == {"dashboard"}
    assert abs(sum(s.db_runs for s in t1.serves) - t1.coverage.db_runs) < 0.2
    assert abs(sum(s.marginal_db_runs for s in t1.serves) - t1.marginal_coverage.db_runs) < 0.2
    assert t1.why.startswith("Serves ")
    assert "*Sales KPIs*" in t1.why or "*Ops Board*" in t1.why
    titles = {d.title for d in plan.dashboards_affected}
    assert titles == {"Sales KPIs", "Ops Board"}
    # Attribution adds up to strict coverage: nothing double counted.
    total = sum(d.covered_db_runs for d in plan.dashboards_affected)
    assert abs(total - plan.summary.covered_db_runs) < 0.5
    md = (cfg.work_dir() / "agg_plan.md").read_text()
    assert "**Why:** Serves" in md and "## Dashboards affected" in md


def test_file_ingest_with_dashboard_columns(tmp_path):
    cfg = low_config(tmp_path)
    h = _history()
    h["History Dashboard ID"] = [_dash_for(q)[0] for q in h["Query ID"]]
    h["Dashboard Title"] = [_dash_for(q)[1] for q in h["Query ID"]]
    h["History Source"] = "dashboard"
    path = tmp_path / "hist.csv"
    h.to_csv(path, index=False)
    info = pipeline.ingest(cfg, None, str(path))
    assert info["sources"]["rows"] > 0
    pipeline.enrich(cfg, None, str(FIX / "thelook_order_items_meta.json"))
    pipeline.analyze(cfg)
    plan = pipeline.propose(cfg)
    assert plan.aggregate_tables[0].serves and plan.dashboards_affected


def test_file_ingest_without_sources_explains(tmp_path):
    cfg = low_config(tmp_path)
    info = pipeline.ingest(cfg, None, str(FIX / "thelook_order_items_history.csv"))
    assert info["sources"]["rows"] == 0
    pipeline.enrich(cfg, None, str(FIX / "thelook_order_items_meta.json"))
    pipeline.analyze(cfg)
    plan = pipeline.propose(cfg)
    assert all(t.serves == [] for t in plan.aggregate_tables)
    assert "No per-query source data" in plan.attribution_note
    assert plan.aggregate_tables[0].why.startswith("Avg ")
    assert not (cfg.work_dir() / "sources.parquet").exists()
    Plan.model_validate_json((cfg.work_dir() / "agg_plan.json").read_text())


def test_sources_truncation_is_surfaced_in_the_plan(tmp_path):
    cfg = low_config(tmp_path)
    cfg.ingest.days, cfg.ingest.chunk_days = 14, 7
    cfg.ingest.chunk_row_limit = 5
    fake = _sources_fake()
    info = pipeline.ingest(cfg, fake, None)
    assert info["sources"]["truncated"] and len(info["sources"]["truncated_chunks"]) == 1
    pipeline.enrich(cfg, fake, None)
    pipeline.analyze(cfg)
    plan = pipeline.propose(cfg)
    assert "hit ingest.chunk_row_limit" in plan.attribution_note


def test_lookml_and_untitled_dashboards_get_labels():
    rows = [
        {"query.id": 1, "history.dashboard_id": "gaming::kpis", "dashboard.title": None,
         "history.source": "dashboard", "history.result_source": "query",
         "history.query_run_count": 2, "history.total_runtime": 4.0},
        {"query.id": 2, "history.dashboard_id": "12", "dashboard.title": "",
         "history.source": "dashboard", "history.result_source": "query",
         "history.query_run_count": 1, "history.total_runtime": 1.0},
    ]  # fmt: skip
    src = extract_sources(pd.DataFrame(rows), DB, require_fields=False)
    by = {r["query_id"]: r for r in src.to_dict("records")}
    assert by["1"]["kind"] == "lookml_dashboard"
    assert by["1"]["title"] == "gaming::kpis (LookML dashboard)"
    assert by["2"]["kind"] == "dashboard"
    assert by["2"]["title"] == "Dashboard 12 (untitled or deleted)"
    tri = rank_explores(
        RUNS,
        DISTINCT,
        [
            {"query.model": "m", "query.view": "a", "history.dashboard_id": "m::kpi",
             "dashboard.title": None, "history.query_run_count": 1,
             "history.total_runtime": 5.0},
        ],
        DB,
    )  # fmt: skip
    (d,) = next(e for e in tri if e["explore"] == "a")["top_dashboards"]
    assert d == {
        "id": "m::kpi",
        "kind": "lookml_dashboard",
        "title": "m::kpi (LookML dashboard)",
        "db_runs": 1,
        "db_runtime_s": 5.0,
    }


def test_sources_without_db_runs_are_not_listed():
    from aggplan.core.propose import _attribute, _serves, _why
    from aggplan.core.shapes import Variant
    from aggplan.models import Coverage

    v = Variant(filters={}, runs_db=10, runtime_db=20.0, query_ids=["1"])
    src = {
        "1": [
            ("lookml_dashboard", "g::kpis", "g::kpis (LookML dashboard)", 5.0, 10.0),
            ("api", "api4", "api4", 0.0, 0.0),  # cache hits only
        ]
    }
    attr = _attribute([(None, v)], src)
    assert attr[("api", "api4", "api4")][0] == 0.0
    serves = _serves(attr, attr, 5, True)
    assert [s.kind for s in serves] == ["lookml_dashboard"] and serves[0].db_runs == 10
    why = _why(serves, Coverage(db_runs=10, db_runtime_s=20.0), None, 10)
    assert (
        why == "Serves 1 query on *g::kpis (LookML dashboard)* (1 runs/day); avg 2.0 s per DB run."
    )
    assert "API" not in why
