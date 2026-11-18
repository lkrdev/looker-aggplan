"""Timezone-correct and strict exact-match coverage, access filters, journey traps."""

import json
from pathlib import Path

import pandas as pd
from conftest import FIX, synthetic_meta
from typer.testing import CliRunner

from aggplan import cli, pipeline
from aggplan.config import Config
from aggplan.core import rules
from aggplan.core.classify import ExploreMeta
from aggplan.core.coverage import TableSpec, covers
from aggplan.core.propose import build_plan
from aggplan.core.shapes import Variant, build_shapes
from aggplan.looker.fake import FakeLookerCli
from aggplan.models import Plan

runner = CliRunner()
LA = "America/Los_Angeles"


def _meta(raw=None):
    return ExploreMeta(raw or synthetic_meta(), [], Config().analyze.hll_dialects)


def _queries(rows):
    """rows: (fields, filters, runs, timezone)."""
    return pd.DataFrame(
        [
            {
                "query_id": str(i),
                "fields": json.dumps(sorted(fields)),
                "pivots": "[]",
                "filters": json.dumps(filters),
                "dynamic_fields": False,
                "timezone": tz,
                "runs_total": runs,
                "runs_db": runs,
                "runtime_db": float(runs),
            }
            for i, (fields, filters, runs, tz) in enumerate(rows)
        ]
    )


def _cfg(**th):
    cfg = Config(model="m", explore="orders")
    cfg.thresholds.min_runs_any = 1
    cfg.thresholds.min_runs_scoped = 1
    cfg.thresholds.min_scoped_pct = 0
    cfg.thresholds.target_coverage = 100
    cfg.thresholds.min_scoped_runtime_pct = 0
    for k, v in th.items():
        setattr(cfg.thresholds, k, v)
    return cfg


def _plan(meta, rows, **th):
    cfg = _cfg(**th)
    q = _queries(rows)
    shapes, excl, use_rt = build_shapes(q, meta, cfg.analyze, cfg.thresholds)
    totals = {
        "runs_total": int(q["runs_total"].sum()),
        "db_runs": int(q["runs_db"].sum()),
        "db_runtime_s": float(q["runtime_db"].sum()),
    }
    plan = build_plan(
        shapes,
        excl,
        meta,
        cfg,
        use_rt,
        len(q),
        totals,
        [],
        tz_distribution=pipeline.timezone_distribution(q),
    )
    assert sum(t.marginal_coverage.db_runs for t in plan.aggregate_tables) == (
        plan.summary.covered_db_runs
    )
    return plan


# ---- timezone ------------------------------------------------------------------------
def test_timezone_is_part_of_the_variant_and_the_match():
    m = _meta()
    rows = [
        (["orders.created_date", "orders.count"], {}, 10, ""),
        (["orders.created_date", "orders.count"], {}, 4, LA),
        (["orders.created_date", "orders.count"], {}, 3, "user_timezone"),
        (["orders.created_date", "orders.count"], {}, 1, None),  # null == connection default
    ]
    cfg = _cfg()
    shapes, _, _ = build_shapes(_queries(rows), m, cfg.analyze, cfg.thresholds)
    assert len(shapes) == 1
    assert sorted(v.timezone for v in shapes[0].variants) == ["", LA, "user_timezone"]
    s = shapes[0]
    by_tz = {v.timezone: v for v in s.variants}
    t_default = TableSpec("wide", "d", {"orders.created_date"}, {"orders.count"})
    t_la = TableSpec("wide", "d", {"orders.created_date"}, {"orders.count"}, timezone=LA)
    assert covers(t_default, s, by_tz[""], m) and not covers(t_default, s, by_tz[LA], m)
    assert covers(t_la, s, by_tz[LA], m) and not covers(t_la, s, by_tz[""], m)
    assert not any(covers(t, s, by_tz["user_timezone"], m) for t in (t_default, t_la))
    assert covers(t_la, s, by_tz[""], m, check_tz=False)
    # No time dimension or time filter: any timezone matches.
    s2 = _shape_tz(m, ["orders.status", "orders.count"], {}, LA)
    assert covers(
        TableSpec("wide", "d", {"orders.status"}, {"orders.count"}), s2, s2.variants[0], m
    )
    # A baked time filter makes a table timezone-sensitive.
    s3 = _shape_tz(m, ["orders.status", "orders.count"], {"orders.created_date": "7 days"}, LA)
    t3 = TableSpec(
        "scoped", "d", {"orders.status"}, {"orders.count"}, {"orders.created_date": "7 days"}
    )
    assert t3.time_bearing(m) and not covers(t3, s3, s3.variants[0], m)


def _shape_tz(m, fields, filters, tz):
    cfg = _cfg()
    shapes, _, _ = build_shapes(
        _queries([(fields, filters, 1, tz)]), m, cfg.analyze, cfg.thresholds
    )
    return shapes[0]


def test_one_timezone_per_table_with_per_timezone_duplicate():
    m = _meta()
    rows = [
        (["orders.created_date", "orders.count"], {}, 10, ""),
        (["orders.created_date", "orders.count"], {}, 4, LA),
        (["orders.created_date", "orders.count"], {}, 3, "user_timezone"),
    ]
    plan = _plan(m, rows, min_runs_scoped=3)
    tz = [t.timezone for t in plan.aggregate_tables]
    assert tz == [None, LA]  # dominant (connection default) first, then the LA copy
    t0, t1 = plan.aggregate_tables
    assert t0.dimensions == t1.dimensions and t0.name != t1.name
    assert t0.coverage.db_runs == 10 and t1.coverage.db_runs == 4
    assert plan.summary.covered_db_runs == 14  # user_timezone runs are never covered
    assert "multi_timezone" in t0.confidence_reasons
    assert any("leave `timezone` unset" in n for n in t0.notes)
    assert any("7 runs / 7.0s use other timezones" in n for n in t0.notes)
    assert any("one aggregate table per user time zone" in n for n in t0.notes)
    assert any(f'`timezone: "{LA}"`' in n for n in t1.notes)
    # Contradictory multi-timezone instruction is gone.
    assert not any("match queries (" in n for t in plan.aggregate_tables for n in t.notes)
    dist = {d.timezone: d.db_runtime_pct for d in plan.timezone_distribution}
    assert dist == {"": 58.8, LA: 23.5, "user_timezone": 17.6}

    # The duplicate must pass the scoped thresholds and fit in max_tables.
    assert [t.timezone for t in _plan(m, rows, min_runs_scoped=5).aggregate_tables] == [None]
    assert len(_plan(m, rows, min_runs_scoped=3, max_tables=1).aggregate_tables) == 1


def test_only_user_timezone_queries_get_no_time_table():
    m = _meta()
    plan = _plan(m, [(["orders.created_date", "orders.count"], {}, 10, "user_timezone")])
    assert plan.aggregate_tables == [] and plan.summary.covered_db_runs == 0


# ---- strict exact match --------------------------------------------------------------
def test_exact_strict_requires_identical_measures():
    m = _meta()
    s = _shape_tz(m, ["orders.status", "orders.customers"], {}, "")
    v = s.variants[0]
    same = TableSpec("scoped", "d", {"orders.status"}, {"orders.customers"}, exact=True)
    more = TableSpec(
        "scoped", "d", {"orders.status"}, {"orders.customers", "orders.count"}, exact=True
    )
    assert covers(same, s, v, m) and covers(same, s, v, m, mode="superset")
    assert not covers(more, s, v, m) and covers(more, s, v, m, mode="superset")


def test_plan_strict_vs_optimistic_coverage():
    m = _meta()
    rows = [
        (["orders.status", "orders.customers"], {}, 5, ""),
        (["orders.status", "orders.customers", "orders.count"], {}, 6, ""),
    ]
    plan = _plan(m, rows, max_tables=1)
    (t,) = plan.aggregate_tables
    assert set(t.measures) == {"orders.customers", "orders.count"}
    assert t.coverage.db_runs == 6 and t.superset_coverage.db_runs == 11
    assert t.match_confidence == "needs_dev_check"
    assert t.confidence_reasons == ["exact_measure_subset"]
    s = plan.summary
    assert (s.covered_db_runs, s.optimistic_covered_db_runs) == (6, 11)
    # With room for both, strict coverage selects the exact twin as well.
    assert _plan(m, rows).summary.covered_db_runs == 11


def _drill_meta(**over):
    raw = synthetic_meta(**over)
    raw["fields"]["parameters"].append(
        {"name": "orders.drill_by", "view": "orders", "type": "string", "parameter": True}
    )
    raw["fields"]["dimensions"].append(
        {
            "name": "orders.drill_field",
            "view": "orders",
            "type": "string",
            "sql": "{% case drill_by._parameter_value %}{% when 'x' %}${status}{% endcase %}",
        }
    )
    return _meta(raw)


def test_ignored_parameter_value_is_baked_into_exact_table():
    m = _drill_meta()
    rows = [
        (["orders.status", "orders.customers"], {"orders.drill_by": "country"}, 5, ""),
        (["orders.status", "orders.customers"], {"orders.drill_by": "city"}, 2, ""),
    ]
    plan = _plan(m, rows, min_runs_scoped=3)
    (t,) = plan.aggregate_tables
    assert t.filters == {"orders.drill_by": "country"}
    assert t.coverage.db_runs == 5 and t.superset_coverage.db_runs == 7
    assert "ignored_parameter" in t.confidence_reasons
    assert any("baked into the filters" in n for n in t.notes)


# ---- access filters ------------------------------------------------------------------
def test_access_filter_exact_tables_are_excluded_from_strict_coverage():
    m = _meta(synthetic_meta(access_filters=[{"field": "customers.region", "user_attribute": "r"}]))
    rows = [
        (["orders.status", "orders.customers"], {}, 5, ""),
        (["orders.status", "orders.count"], {}, 4, ""),
    ]
    plan = _plan(m, rows)
    wide, exact = plan.aggregate_tables  # strict-counting tables rank first
    assert wide.type == "wide" and "customers.region" in wide.dimensions
    assert wide.match_confidence == "high" and wide.marginal_coverage.db_runs == 4
    assert exact.confidence_reasons == ["access_filter"]
    assert exact.coverage.db_runs == 5 and exact.marginal_coverage.db_runs == 0
    assert any("Access filters (customers.region)" in n for n in exact.notes)
    assert plan.summary.covered_db_runs == 4
    assert plan.summary.optimistic_covered_db_runs == 9


# ---- small rule fixes ----------------------------------------------------------------
def test_fanout_counts_views_of_measures():
    m = _meta()
    s = _shape_tz(m, ["orders.status", "orders.count", "items.count"], {}, "")
    assert s.measure_class == rules.CLASS_EXACT and "fanout" in s.reasons
    s2 = _shape_tz(m, ["orders.status", "items.count"], {}, "")
    assert s2.measure_class == rules.CLASS_ROLLUP


def test_building_block_note_lists_the_blocks():
    m = _meta()
    plan = _plan(m, [(["orders.status", "orders.rev_per_order"], {}, 5, "")])
    notes = plan.aggregate_tables[0].notes
    assert (
        "Includes building-block measures orders.count, orders.revenue "
        "(for number measures orders.rev_per_order)"
    ) in notes


def test_variant_roundtrip_keeps_timezone_and_params():
    from aggplan.core.shapes import Shape

    m = _drill_meta()
    s = _shape_tz(m, ["orders.status", "orders.customers"], {"orders.drill_by": "x"}, LA)
    assert s.variants[0] == Variant(
        filters={},
        runs_total=1,
        runs_db=1,
        runtime_db=1.0,
        query_ids=["0"],
        timezone=LA,
        params={"orders.drill_by": "x"},
    )
    assert Shape.from_record(s.to_record()) == s


# ---- journey traps -------------------------------------------------------------------
def _fake():
    return FakeLookerCli(
        explores={
            ("thelook", "order_items"): json.loads(
                (FIX / "thelook_order_items_meta.json").read_text()
            )
        },
        history_csv=(FIX / "thelook_order_items_history.csv").read_text(),
    )


def _run(tmp_path, *extra):
    cfg_file = tmp_path / "aggplan.yaml"
    cfg_file.write_text("thresholds: {min_runs_any: 1, min_runs_scoped: 2, min_scoped_pct: 0}\n")
    args = ["run", "-c", str(cfg_file), "-m", "thelook", "-e", "order_items"]
    args += ["--out-dir", str(tmp_path), "--no-warehouse-metadata", *extra]
    return runner.invoke(cli.app, args)


def test_run_refreshes_cache_when_days_change(tmp_path, monkeypatch):
    fakes = []
    monkeypatch.setattr(cli, "_client", lambda cfg: fakes.append(_fake()) or fakes[-1])
    work = tmp_path / "thelook__order_items"
    res = _run(tmp_path, "--days", "14")
    assert res.exit_code == 0, res.output
    meta = json.loads((work / "ingest_meta.json").read_text())
    assert meta["window_days"] == 14 and meta["start"] < meta["end"]
    assert Plan.model_validate_json((work / "agg_plan.json").read_text()).window_days == 14

    res = _run(tmp_path, "--days", "7")
    assert res.exit_code == 0, res.output
    assert "cached history covers 14 days but 7 were requested" in res.output
    assert json.loads((work / "ingest_meta.json").read_text())["window_days"] == 7
    plan = Plan.model_validate_json((work / "agg_plan.json").read_text())
    assert plan.window_days == 7 and plan.window_start and plan.window_end

    n = len(fakes)
    res = _run(tmp_path, "--days", "7")
    assert res.exit_code == 0 and "using cached" in res.output
    assert len(fakes) == n  # same window: no Looker client needed


def test_file_ingest_has_no_window(tmp_path):
    from conftest import low_config

    cfg = low_config(tmp_path)
    info = pipeline.ingest(cfg, None, str(FIX / "thelook_order_items_history.csv"))
    assert info["window_days"] is None
    assert pipeline.cached_window_mismatch(cfg) is None


def test_exit_5_still_writes_a_report(tmp_path):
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
    err = json.loads(res.stdout[res.stdout.index("{") :])
    assert err["ok"] is False
    assert err["excluded"][0]["reason"] == "below_threshold"
    assert err["nearest_misses"] and all(
        n["min_runs_any_to_admit"] < 5 for n in err["nearest_misses"]
    )
    plan = Plan.model_validate_json(Path(err["plan"]).read_text())
    assert plan.aggregate_tables == [] and plan.summary.db_runs > 0
    assert plan.nearest_misses and plan.excluded
    md = (tmp_path / "thelook__order_items" / "agg_plan.md").read_text()
    assert "## Nearest misses" in md and "## Excluded queries" in md


def test_time_free_queries_match_any_timezone():
    m = _meta()
    rows = [
        (["orders.created_date", "orders.count"], {}, 10, ""),
        (["orders.status", "orders.count"], {}, 6, LA),
    ]
    plan = _plan(m, rows, min_runs_scoped=50)
    (t,) = plan.aggregate_tables
    assert set(t.dimensions) == {"orders.created_date", "orders.status"}
    assert t.timezone is None and t.coverage.db_runs == 16
    assert plan.summary.covered_db_runs == 16 and plan.uncovered_top_shapes == []
    assert "multi_timezone" not in t.confidence_reasons
    assert not any("other timezones" in n for n in t.notes)


def test_uncovered_reason_names_the_timezone():
    m = _meta()
    rows = [
        (["orders.created_date", "orders.count"], {}, 10, ""),
        (["orders.created_date", "orders.count"], {}, 4, LA),
        (["orders.created_date", "orders.count"], {}, 3, "user_timezone"),
    ]
    plan = _plan(m, rows, min_runs_scoped=5)
    (t,) = plan.aggregate_tables
    (u,) = plan.uncovered_top_shapes
    assert u.db_runs == 7
    assert u.reason == f"query timezone {LA} differs from {t.name} (connection default)"
    plan = _plan(m, rows, min_runs_scoped=3)
    (u,) = plan.uncovered_top_shapes
    assert u.reason.startswith("per-user time zone (user_timezone)")
    assert plan.aggregate_tables[1].name.endswith("__tz_los_angeles")


def test_access_filter_field_grouped_by_keeps_exact_table_strict():
    m = _meta(synthetic_meta(access_filters=[{"field": "customers.region", "user_attribute": "r"}]))
    plan = _plan(m, [(["customers.region", "orders.customers"], {}, 5, "")])
    (t,) = plan.aggregate_tables
    assert t.match_confidence == "high" and plan.summary.covered_db_runs == 5


def test_uncovered_reason_for_access_filter_table():
    m = _meta(synthetic_meta(access_filters=[{"field": "customers.region", "user_attribute": "r"}]))
    plan = _plan(m, [(["orders.status", "orders.customers"], {}, 5, "")])
    (u,) = plan.uncovered_top_shapes
    assert "access filters" in u.reason and plan.aggregate_tables[0].name in u.reason
