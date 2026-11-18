"""Materialization tuning, cost/benefit model, coverage curve and `aggplan validate`."""

import json
import math

import pandas as pd
from conftest import FIX, low_config, synthetic_meta
from typer.testing import CliRunner

from aggplan import cli, pipeline
from aggplan.config import Config
from aggplan.core.classify import ExploreMeta
from aggplan.core.estimate import GB, build_key, spec_key
from aggplan.core.propose import BQ_MIN_BYTES, _closed_range_end, build_plan
from aggplan.core.shapes import build_shapes
from aggplan.looker.fake import FakeLookerCli
from aggplan.models import Plan

runner = CliRunner()


WH = {
    "supported": True,
    "partition_column": "created_at",
    "partition_field": {"group": "orders.created", "field": "orders.created_date"},
    "first_partition": "20230101",
    "last_partition": "20230401",  # 91 daily partitions
    "total_rows": 1_000_000,
    "total_logical_bytes": 100 * GB,  # ~107 KB per base row
}


def _meta():
    return ExploreMeta(synthetic_meta(), [], Config().analyze.hll_dialects)


def _queries(rows):
    return pd.DataFrame(
        [
            {
                "query_id": str(i),
                "fields": json.dumps(sorted(f)),
                "pivots": "[]",
                "filters": json.dumps(flt),
                "dynamic_fields": False,
                "timezone": "",
                "runs_total": runs,
                "runs_db": runs,
                "runtime_db": float(runs),
            }
            for i, (f, flt, runs) in enumerate(rows)
        ]
    )


def _plan(rows, est=None, costs=None, window_days=None, freq="daily", **wh):
    m = _meta()
    cfg = Config(model="m", explore="orders")
    cfg.thresholds.min_runs_any = 1
    cfg.thresholds.min_runs_scoped = 1
    cfg.thresholds.min_scoped_pct = 0
    cfg.thresholds.target_coverage = 100
    cfg.warehouse.build_frequency = freq
    q = _queries(rows)
    shapes, excl, use_rt = build_shapes(q, m, cfg.analyze, cfg.thresholds)
    totals = {
        "runs_total": int(q["runs_db"].sum()),
        "db_runs": int(q["runs_db"].sum()),
        "db_runtime_s": float(q["runtime_db"].sum()),
    }
    plan = build_plan(
        shapes,
        excl,
        m,
        cfg,
        use_rt,
        len(q),
        totals,
        [],
        est_rows=est or {},
        warehouse={**WH, **wh},
        window={"window_days": window_days} if window_days else None,
        costs=costs,
    )
    return plan, shapes


# ---- materialization (Q3-M7, Q3-M8) ---------------------------------------------------
def test_increment_offset_is_grain_aware():
    plan, _ = _plan([(["orders.created_week", "orders.count"], {}, 5)])
    (t,) = plan.aggregate_tables
    assert t.materialization.increment_key == "orders.created_week"
    assert t.materialization.increment_offset == 1  # ceil(3 late days / 7)
    plan, _ = _plan([(["orders.created_date", "orders.count"], {}, 5)])
    assert plan.aggregate_tables[0].materialization.increment_offset == 3


def test_partition_keys_follow_bytes_per_partition():
    dims = ["orders.created_week", "orders.status"]
    rows = [(dims + ["orders.count"], {}, 5)]
    # 1,000 rows x ~107 KB / 13 weekly partitions ~ 8 MB per partition: too small.
    plan, _ = _plan(rows, est={spec_key(dims, {}): 1000})
    t = plan.aggregate_tables[0]
    assert t.materialization.partition_keys == [] and t.materialization.cluster_keys == []
    assert any("Small partitions (~7.9 MB per week partition" in n for n in t.notes)
    # 500,000 rows -> ~4 GB per weekly partition.
    plan, _ = _plan(rows, est={spec_key(dims, {}): 500_000})
    t = plan.aggregate_tables[0]
    assert t.materialization.partition_keys == ["orders.created_week"]
    assert t.materialization.cluster_keys == ["orders.status"]


def test_closed_past_range_gets_no_increment_key():
    assert str(_closed_range_end("2023/01/01 to 2023/02/01")) == "2023-02-01"
    assert str(_closed_range_end("before 2023/02/01")) == "2023-02-01"
    assert str(_closed_range_end("2023/01/31")) == "2023-02-01"
    assert _closed_range_end("after 2023/01/01") is None
    assert _closed_range_end("7 days") is None
    rows = [
        (
            ["orders.created_date", "orders.customers"],
            {"orders.created_date": "2023/01/01 to 2023/02/01"},
            5,
        )
    ]
    t = _plan(rows)[0].aggregate_tables[0]
    assert t.materialization.increment_key is None
    assert any("closed past range" in n for n in t.notes)
    rows[0][1]["orders.created_date"] = "2023/03/01 to 2023/05/01"  # reaches the newest data
    t = _plan(rows)[0].aggregate_tables[0]
    assert t.materialization.increment_key == "orders.created_date"


# ---- cost / benefit (Q2-B1) ------------------------------------------------------------
def _cost_inputs():
    dims = ["orders.created_date", "orders.status"]
    rows = [(dims + ["orders.count"], {}, 20)]
    plan, shapes = _plan(rows, est={spec_key(dims, {}): 100})
    (t,) = plan.aggregate_tables
    costs = {
        "supported": True,
        "shape_bytes": {shapes[0].shape_id: 1 * GB},
        "build_bytes": {build_key(t.dimensions, t.measures, t.filters): 5 * GB},
        "dry_runs": 2,
    }
    return rows, dims, costs


def test_cost_model_math_daily_incremental():
    rows, dims, costs = _cost_inputs()
    plan, _ = _plan(rows, est={spec_key(dims, {}): 100}, costs=costs, window_days=10)
    c = plan.aggregate_tables[0].cost
    assert c.bytes_per_run_before == GB
    assert c.bytes_per_run_after == BQ_MIN_BYTES  # 100 rows x 72 B, raised to 10 MB
    assert c.query_bytes_avoided == (GB - BQ_MIN_BYTES) * 20
    incr = int(5 * GB * 4 / 91)  # (increment_offset 3 + 1) days of 91
    assert c.build_bytes_incremental == incr
    assert c.builds_per_window == 10
    assert c.build_bytes == 5 * GB + 9 * incr
    assert c.net_bytes == c.query_bytes_avoided - c.build_bytes
    assert c.runs_per_build == 2.0
    assert c.payback_runs_per_build == math.ceil((c.build_bytes / 10) / (GB - BQ_MIN_BYTES))
    s = plan.cost_summary
    assert s.supported and s.dry_runs == 2 and s.net_bytes == c.net_bytes
    assert s.window_days == 10 and s.build_frequency == "daily"


def test_cost_model_static_and_hourly():
    rows, dims, costs = _cost_inputs()
    est = {spec_key(dims, {}): 100}
    c = _plan(rows, est=est, costs=costs, window_days=10, freq="static")[0].aggregate_tables[0]
    assert c.cost.build_bytes == 5 * GB and c.cost.build_bytes_incremental is None
    c = _plan(rows, est=est, costs=costs, window_days=10, freq="hourly")[0].aggregate_tables[0]
    assert c.cost.builds_per_window == 240


def test_cost_model_unsupported_and_absent():
    rows, _dims, _ = _cost_inputs()
    plan, _ = _plan(rows, costs={"supported": False, "note": "no dry runs"})
    assert plan.aggregate_tables[0].cost is None
    assert plan.cost_summary.supported is False and plan.cost_summary.note == "no dry runs"
    assert _plan(rows)[0].cost_summary is None


# ---- coverage curve + low usage (Q2-M9) -----------------------------------------------
def test_coverage_curve_and_low_usage():
    rows = [
        (["orders.status", "orders.customers"], {}, 30),
        (["orders.status", "orders.customers", "orders.count"], {}, 6),
    ]
    plan, _ = _plan(rows, window_days=30)
    t1, t2 = plan.aggregate_tables
    assert (t1.runs_per_day, t1.low_usage) == (1.0, False)
    assert (t2.runs_per_day, t2.low_usage) == (0.2, True)
    assert any(n.startswith("Low usage: adds ~0.2 DB runs/day") for n in t2.notes)
    assert t1.cumulative_db_runs_pct == round(100 * 30 / 36, 1)
    assert t2.cumulative_db_runtime_pct == plan.summary.covered_db_runtime_pct == 100.0
    assert t1.avg_db_runtime_s == 1.0


# ---- estimate runs the dry-run cost model ---------------------------------------------
def _cost_fn(sql):
    body = json.loads(sql.split("/*aggplan-body:", 1)[1].split(":end*/", 1)[0])
    return (len(body["fields"]) + 1) * GB


def test_estimate_writes_cost_model(tmp_path):
    cfg = low_config(tmp_path)
    pipeline.ingest(cfg, None, str(FIX / "thelook_order_items_history.csv"))
    pipeline.enrich(cfg, None, str(FIX / "thelook_order_items_meta.json"))
    pipeline.analyze(cfg)
    pipeline.propose(cfg)
    fake = FakeLookerCli(count_fn=lambda b: 10_000_000 if b["fields"] == ["order_items.id"] else 50)
    fake.cost_fn = _cost_fn
    cfg.warehouse.max_dry_runs = 12
    info = pipeline.estimate(cfg, fake, None)
    assert info["dry_runs"] == 12
    plan = pipeline.propose(cfg)
    assert plan.cost_summary.supported and plan.cost_summary.dry_runs == 12
    assert all(t.cost is not None for t in plan.aggregate_tables)
    assert any(t.cost.build_bytes_full for t in plan.aggregate_tables)
    md = (cfg.work_dir() / "agg_plan.md").read_text()
    assert "Query bytes avoided / build bytes / net" in md and "## Coverage curve" in md


def test_estimate_cost_model_without_dry_run_support(tmp_path):
    cfg = low_config(tmp_path)
    pipeline.ingest(cfg, None, str(FIX / "thelook_order_items_history.csv"))
    pipeline.enrich(cfg, None, str(FIX / "thelook_order_items_meta.json"))
    pipeline.analyze(cfg)
    pipeline.propose(cfg)
    fake = FakeLookerCli(count_fn=lambda b: 123)  # cost_estimate raises "not supported"
    pipeline.estimate(cfg, fake, None)
    plan = pipeline.propose(cfg)
    assert plan.cost_summary.supported is False and "dry runs failed" in plan.cost_summary.note
    assert all(t.cost is None for t in plan.aggregate_tables)


# ---- validate (Q1-H2) ------------------------------------------------------------------
def test_parse_aa_comments():
    sql = (
        "-- use existing order_items::Daily_Sales in scratch.LR$X\n"
        "-- Did not use order_items::monthly; it does not include the following fields "
        "in the query: order_items.created_week\nSELECT 1"
    )
    p = pipeline.parse_aa_comments(sql)
    assert p["used"] == "daily_sales"
    assert p["skipped"] == {
        "monthly": "it does not include the following fields in the query: order_items.created_week"
    }
    assert pipeline.parse_aa_comments("SELECT 1") == {"used": None, "skipped": {}}


def _planned(tmp_path):
    cfg = low_config(tmp_path)
    pipeline.ingest(cfg, None, str(FIX / "thelook_order_items_history.csv"))
    pipeline.enrich(cfg, None, str(FIX / "thelook_order_items_meta.json"))
    pipeline.analyze(cfg)
    return cfg, pipeline.propose(cfg)


def _validate_fake(plan, **kw):
    first, second = plan.aggregate_tables[0].name, plan.aggregate_tables[1].name

    def inline(body, ws):
        if ws != "dev":
            return "SELECT 1"
        return (
            f"-- Did not use order_items::{second}; contained filters not in the query: x\nSELECT 1"
        )

    def saved_sql(name):
        def sql(ws):
            if ws != "dev":
                return "SELECT 1"
            if name == first:
                return f"-- use existing order_items::{first} in s.LR$1\nSELECT 1"
            return f"-- Did not use order_items::{name}; contained filters not in the query: x"

        return sql

    saved = {q: saved_sql(t.name) for t in plan.aggregate_tables for q in t.example_query_ids}
    return FakeLookerCli(saved_sql=saved, sql_fn=inline, **kw)


def test_validate_in_dev_workspace(tmp_path):
    cfg, plan = _planned(tmp_path)
    fake = _validate_fake(plan)
    doc = pipeline.validate(cfg, fake, dev=True, per_table=2)
    assert doc["workspace"] == "dev" and doc["warehouse_queries"] == 0
    by = {t["name"]: t for t in doc["tables"]}
    t1, t2 = plan.aggregate_tables[0].name, plan.aggregate_tables[1].name
    assert by[t1]["verdict"] == "PASS" and by[t1]["counts"].get("PASS")
    assert by[t2]["verdict"] == "FAIL"
    assert by[t2]["reasons"] == ["contained filters not in the query: x"]
    assert fake.workspace == "production"  # session switched back
    assert ("update_session", "dev") in fake.calls
    assert not any(c[0] in ("run_sql", "cost_estimate") for c in fake.calls)
    saved = Plan.model_validate_json((cfg.work_dir() / "agg_plan.json").read_text())
    assert saved.validation["tables"][0]["verdict"] == "PASS"
    assert "## Validation" in (cfg.work_dir() / "agg_plan.md").read_text()
    assert json.loads((cfg.work_dir() / "validate.json").read_text())["queries"] > 0
    # propose keeps the validation result in the plan
    assert pipeline.propose(cfg).validation["workspace"] == "dev"


def test_validate_falls_back_to_production(tmp_path):
    cfg, plan = _planned(tmp_path)
    doc = pipeline.validate(cfg, _validate_fake(plan, dev_ok=False), dev=True, per_table=1)
    assert doc["workspace"] == "production" and "validated against production" in doc["note"]
    assert {t["verdict"] for t in doc["tables"]} == {"NOT_FOUND"}


def test_cli_validate_forces_token_reuse(tmp_path, monkeypatch):
    _cfg, plan = _planned(tmp_path)
    seen = {}

    def client(c):
        seen["token_file"] = c.looker.token_file
        return _validate_fake(plan)

    monkeypatch.setattr(cli, "_client", client)
    args = ["validate", "-m", "thelook", "-e", "order_items", "--out-dir", str(tmp_path)]
    res = runner.invoke(cli.app, [*args, "--json"])
    assert res.exit_code == 0, res.output
    data = json.loads(res.stdout[res.stdout.index("{") :])
    assert data["ok"] and data["workspace"] == "dev" and seen["token_file"] is True
    res = runner.invoke(cli.app, [*args, "--production", "--json"])
    assert res.exit_code == 0 and seen["token_file"] is False


def test_build_frequency_flag_is_validated(tmp_path):
    res = runner.invoke(
        cli.app,
        ["propose", "-m", "a", "-e", "b", "--out-dir", str(tmp_path), "--build-frequency", "x"],
    )
    assert res.exit_code == cli.EXIT_CONFIG


def test_long_names_keep_the_timezone_suffix(tmp_path):
    _, plan = _planned(tmp_path)
    tz_tables = [t for t in plan.aggregate_tables if t.timezone]
    assert tz_tables and all(t.name.endswith("__tz_los_angeles") for t in tz_tables)
    assert all(len(t.name) <= 64 for t in plan.aggregate_tables)


def test_closed_range_table_is_costed_as_one_build():
    rows = [
        (
            ["orders.created_date", "orders.customers"],
            {"orders.created_date": "2023/01/01 to 2023/02/01"},
            5,
        )
    ]
    plan, shapes = _plan(rows)
    t = plan.aggregate_tables[0]
    costs = {
        "supported": True,
        "shape_bytes": {shapes[0].shape_id: GB},
        "build_bytes": {build_key(t.dimensions, t.measures, t.filters): 2 * GB},
    }
    c = _plan(rows, costs=costs, window_days=30)[0].aggregate_tables[0].cost
    assert c.builds_per_window == 1 and c.build_bytes == 2 * GB
    assert "single build" in c.note


def test_validate_notes_explain_workspace_limits(tmp_path):
    cfg, plan = _planned(tmp_path)
    doc = pipeline.validate(cfg, _validate_fake(plan), dev=True, per_table=1)
    assert "API user must be the LookML developer" in doc["note"]
    doc = pipeline.validate(cfg, _validate_fake(plan), dev=False, per_table=1)
    assert doc["workspace"] == "production" and "Only PASS is conclusive" in doc["note"]
