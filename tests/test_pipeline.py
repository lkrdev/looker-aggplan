import json
from pathlib import Path

import pytest
from conftest import FIX, low_config
from typer.testing import CliRunner

from aggplan import cli, pipeline
from aggplan.core.coverage import TableSpec, covers
from aggplan.core.shapes import Shape
from aggplan.looker.fake import FakeLookerCli
from aggplan.models import Plan

runner = CliRunner()


def _run_offline(cfg):
    pipeline.ingest(cfg, None, str(FIX / "thelook_order_items_history.csv"))
    pipeline.enrich(cfg, None, str(FIX / "thelook_order_items_meta.json"))
    pipeline.analyze(cfg)
    return pipeline.propose(cfg)


def test_plan_end_to_end_invariants(tmp_path):
    cfg = low_config(tmp_path)
    plan = _run_offline(cfg)
    assert plan.aggregate_tables, "expected at least one table"
    assert 0 < plan.summary.covered_db_runs <= plan.summary.db_runs
    assert len({t.name for t in plan.aggregate_tables}) == len(plan.aggregate_tables)
    assert all(len(t.name) <= 64 for t in plan.aggregate_tables)
    assert sum(t.marginal_coverage.db_runs for t in plan.aggregate_tables) == (
        plan.summary.covered_db_runs
    )
    # Wide tables have no baked filters and only rollup measures' shapes.
    for t in plan.aggregate_tables:
        if t.type == "wide":
            assert t.filters == {}
            assert len(t.dimensions) <= cfg.thresholds.max_dims_wide


def test_every_claimed_unit_satisfies_predicate(tmp_path):
    cfg = low_config(tmp_path)
    plan = _run_offline(cfg)
    art = pipeline.Artifacts(cfg.work_dir())
    shapes = pipeline._load_shapes(art)
    meta = pipeline._meta(json.loads(art.explore_meta.read_text()), cfg)
    for t in plan.aggregate_tables:
        spec = TableSpec(
            t.type,
            t.domain,
            set(t.dimensions),
            set(t.measures),
            dict(t.filters),
            set(plan.required_fields) & set(t.dimensions),
            timezone=t.timezone or "",
        )
        n = sum(1 for s in shapes for v in s.variants if covers(spec, s, v, meta))
        assert n == t.coverage.variants
        n_sup = sum(
            1 for s in shapes for v in s.variants if covers(spec, s, v, meta, mode="superset")
        )
        assert n_sup == t.superset_coverage.variants >= n


def test_deterministic(tmp_path):
    a = _run_offline(low_config(tmp_path / "a"))
    b = _run_offline(low_config(tmp_path / "b"))
    strip = lambda p: [t.model_dump() for t in p.aggregate_tables]
    assert strip(a) == strip(b)


def test_reports_written(tmp_path):
    cfg = low_config(tmp_path)
    _run_offline(cfg)
    info = pipeline.report(cfg, ["json", "md", "csv"])
    md = Path(info["written"][1]).read_text()
    assert "## Recommended aggregate tables" in md
    assert Path(info["written"][2]).read_text().startswith("priority,name")


def test_api_ingest_with_fake(tmp_path):
    cfg = low_config(tmp_path)
    cfg.ingest.days, cfg.ingest.chunk_days = 14, 7
    fake = FakeLookerCli(
        explores={
            ("thelook", "order_items"): json.loads(
                (FIX / "thelook_order_items_meta.json").read_text()
            )
        },
        history_csv=(FIX / "thelook_order_items_history.csv").read_text(),
    )
    info = pipeline.ingest(cfg, fake, None)
    assert info["chunks"] == 2 and info["queries"] > 0
    pipeline.enrich(cfg, fake, None)
    assert pipeline.analyze(cfg)["shapes"] > 0


def test_estimate_with_fake(tmp_path):
    cfg = low_config(tmp_path)
    plan = _run_offline(cfg)
    # base table (pk count) is huge; every aggregate is tiny -> no trimming.
    fake = FakeLookerCli(
        count_fn=lambda b: 10_000_000 if b["fields"] == ["order_items.id"] else 123
    )
    info = pipeline.estimate(cfg, fake, None)
    assert info["base_rows"] == 10_000_000 and info["trimmed"] == []
    plan2 = pipeline.propose(cfg)
    assert [t.name for t in plan2.aggregate_tables] == [t.name for t in plan.aggregate_tables]
    assert all(t.reduction_factor for t in plan2.aggregate_tables if t.dimensions)
    with_dims = [t for t in plan2.aggregate_tables if t.dimensions]
    assert with_dims and all(t.est_rows_source == "estimate" for t in with_dims)
    sql_calls = [c for c in fake.calls if c[0] == "run_sql"]
    assert all("LIMIT" not in c[1] for c in sql_calls)


def test_doctor_with_fake(tmp_path):
    sa = {
        "fields": {
            "dimensions": [
                {"name": n} for n in pipeline.HISTORY_FIELDS + pipeline.HISTORY_FILTER_FIELDS
            ],
            "measures": [],
        }
    }
    fake = FakeLookerCli(
        explores={
            ("system__activity", "history"): sa,
            ("thelook", "order_items"): json.loads(
                (FIX / "thelook_order_items_meta.json").read_text()
            ),
        }
    )
    checks = pipeline.doctor(fake, low_config(tmp_path))
    assert all(c["ok"] for c in checks)
    fake.fail_session = True
    checks = pipeline.doctor(fake, low_config(tmp_path))
    assert not checks[-1]["ok"] and "profile add" in checks[-1]["fix"]


def test_cli_run_json(tmp_path):
    cfg_file = tmp_path / "aggplan.yaml"
    cfg_file.write_text("thresholds: {min_runs_any: 1, min_runs_scoped: 2, min_scoped_pct: 0}\n")
    res = runner.invoke(
        cli.app,
        [
            "run",
            "-c",
            str(cfg_file),
            "-m",
            "thelook",
            "-e",
            "order_items",
            "--out-dir",
            str(tmp_path),
            "--json",
            "--history-file",
            str(FIX / "thelook_order_items_history.csv"),
            "--explore-file",
            str(FIX / "thelook_order_items_meta.json"),
        ],
    )
    assert res.exit_code == 0, res.output
    data = json.loads(res.stdout[res.stdout.index("{") :])
    assert data["ok"] and data["tables"]
    Plan.model_validate_json(Path(data["plan"]).read_text())


def test_cli_no_shapes_exit_code(tmp_path):
    res = runner.invoke(
        cli.app,
        [
            "run",
            "-m",
            "thelook",
            "-e",
            "order_items",
            "--out-dir",
            str(tmp_path),
            "--json",
            "--history-file",
            str(FIX / "thelook_order_items_history.csv"),
            "--explore-file",
            str(FIX / "thelook_order_items_meta.json"),
        ],
    )
    assert res.exit_code == cli.EXIT_NO_SHAPES


def test_estimate_requires_yes(tmp_path):
    res = runner.invoke(cli.app, ["estimate", "-m", "x", "-e", "y", "--json"])
    assert res.exit_code == cli.EXIT_CONFIG and "--yes" in res.stdout


def test_shape_roundtrip(tmp_path):
    cfg = low_config(tmp_path)
    _run_offline(cfg)
    shapes = pipeline._load_shapes(pipeline.Artifacts(cfg.work_dir()))
    s = shapes[0]
    assert Shape.from_record(s.to_record()) == s


@pytest.mark.parametrize("fixture", ["gaming_sessions"])
def test_second_explore(tmp_path, fixture):
    cfg = low_config(tmp_path, "mobile_gaming_analytics", "fct_game_sessions")
    pipeline.ingest(cfg, None, str(FIX / f"{fixture}_history.csv"))
    pipeline.enrich(cfg, None, str(FIX / f"{fixture}_meta.json"))
    pipeline.analyze(cfg)
    plan = pipeline.propose(cfg)
    assert plan.summary.covered_db_runtime_pct > 50


def test_estimate_trims_high_cardinality_dim(tmp_path):
    cfg = low_config(tmp_path)
    cfg.thresholds.min_reduction_factor = 10
    _run_offline(cfg)
    base = 100_000
    card = {
        "products.category": 26,
        "users.gender": 2,
        "users.traffic_source": 9_000,
        "order_items.created_date": 1500,
    }

    def count_fn(body):
        fields = body["fields"]
        if fields == ["order_items.id"]:
            return base
        if len(fields) == 1:
            return card.get(fields[0], 50)
        # A table with traffic_source is "too big" (> base/10); otherwise small.
        return 50_000 if "users.traffic_source" in fields else 900

    fake = FakeLookerCli(count_fn=count_fn)
    info = pipeline.estimate(cfg, fake, None)
    assert info["row_cap_wide"] == base // 10
    plan = pipeline.propose(cfg)
    wides = [t for t in plan.aggregate_tables if t.type == "wide"]
    assert wides
    for t in wides:
        # Verified-too-big combination (traffic_source with other dims) was split out.
        assert t.est_rows is not None and t.est_rows <= plan.row_cap_wide
        assert not ("users.traffic_source" in t.dimensions and len(t.dimensions) > 1)
    assert all(t.est_rows is not None for t in plan.aggregate_tables)


def test_estimate_grows_wide_table_with_real_counts(tmp_path):
    """Cardinality product says 'too big' but real data is sparse -> table grows."""
    cfg = low_config(tmp_path)
    _run_offline(cfg)
    base = 1_000_000  # cap = 100k
    card = {
        "order_items.created_date": 2000,
        "products.category": 30,
        "users.gender": 2,
        "users.traffic_source": 5,
        "order_items.created_month": 60,
    }
    art = pipeline.Artifacts(cfg.work_dir())
    art.cardinality.write_text(
        json.dumps(
            {
                "cards": {
                    **card,
                    "order_items.created:date": 2000,
                    "order_items.created:month": 60,
                },
                "base_rows": base,
            }
        )
    )
    before = pipeline.propose(cfg)
    assert before.pending_size_checks, "product bound should reject some merges"
    wide_before = max(
        (len(t.dimensions) for t in before.aggregate_tables if t.type == "wide"), default=0
    )

    fake = FakeLookerCli(count_fn=lambda b: 5_000)  # real data: everything is small
    info = pipeline.estimate(cfg, fake, None, max_queries=200)
    assert any(c["fits"] for c in info["size_checks"])
    after = pipeline.propose(cfg)
    wide_after = max(len(t.dimensions) for t in after.aggregate_tables if t.type == "wide")
    assert wide_after > wide_before
    assert after.summary.covered_db_runtime_s >= before.summary.covered_db_runtime_s
    assert info["queries_used"] <= 200
    for t in after.aggregate_tables:
        assert t.est_rows_source == "estimate" or not t.dimensions


def test_estimate_respects_query_budget(tmp_path):
    cfg = low_config(tmp_path)
    _run_offline(cfg)
    fake = FakeLookerCli(count_fn=lambda b: 10_000_000 if b["fields"] == ["order_items.id"] else 7)
    info = pipeline.estimate(cfg, fake, None, max_queries=3)
    assert info["queries_used"] <= 3 and info["budget_exhausted"]


# ---- regression tests for doc-audit quirks -------------------------------------------
def test_doctor_permission_exit_code(tmp_path, monkeypatch):
    from aggplan.looker.cli import LookerCliError

    class PermFake(FakeLookerCli):
        def explore(self, model, explore):
            raise LookerCliError("403 Forbidden", "permission")

    monkeypatch.setattr(cli, "_client", lambda cfg: PermFake())
    res = runner.invoke(cli.app, ["doctor", "-m", "thelook", "-e", "order_items", "--json"])
    assert res.exit_code == cli.EXIT_PERMISSION


def test_estimate_budget_not_charged_without_primary_key(tmp_path):
    cfg = low_config(tmp_path)
    _run_offline(cfg)
    art = pipeline.Artifacts(cfg.work_dir())
    raw = json.loads(art.explore_meta.read_text())
    for f in raw["fields"]["dimensions"]:
        if f.get("view") == raw["view_name"]:
            f["primary_key"] = False
    art.explore_meta.write_text(json.dumps(raw))
    fake = FakeLookerCli(count_fn=lambda b: 5)
    info = pipeline.estimate(cfg, fake, None, max_queries=500)
    n_sql = sum(1 for c in fake.calls if c[0] == "run_sql")
    assert info["base_rows"] is None and info["queries_used"] == n_sql


def test_analyze_grain_override_persists_to_propose(tmp_path):
    cfg = low_config(tmp_path)
    pipeline.ingest(cfg, None, str(FIX / "thelook_order_items_history.csv"))
    pipeline.enrich(cfg, None, str(FIX / "thelook_order_items_meta.json"))
    cfg.thresholds.max_time_grain = "month"  # CLI-only override at analyze time
    pipeline.analyze(cfg)
    fresh = low_config(tmp_path)  # propose run without the override
    plan = pipeline.propose(fresh)
    assert plan.thresholds["max_time_grain"] == "month"
    for t in plan.aggregate_tables:
        if t.type == "wide" and t.time_grain:
            assert t.time_grain in ("month", "quarter", "year", "month_name", "month_num")


def test_propose_refreshes_md_and_csv(tmp_path):
    cfg = low_config(tmp_path)
    _run_offline(cfg)
    art = pipeline.Artifacts(cfg.work_dir())
    assert art.md.exists() and art.csv.exists()
    assert art.md.stat().st_mtime >= art.plan.stat().st_mtime - 1
