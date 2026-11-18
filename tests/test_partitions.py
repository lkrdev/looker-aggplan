"""Partition awareness: BigQuery metadata, materialization hints, sizing cost guard."""

import json

import pytest
from conftest import FIX, low_config

from aggplan import pipeline
from aggplan.core.estimate import GB, SizingBudgetExceeded
from aggplan.core.warehouse import parse_metadata, parse_table_ref, partition_date
from aggplan.looker.fake import FakeLookerCli

META = json.loads((FIX / "thelook_order_items_meta.json").read_text())


def _meta_responses(require_filter=False, last="20230301", first="20220302"):
    return {
        ".PARTITIONS": [
            {
                "partitions": 365,
                "total_rows": 310412,
                "total_logical_bytes": 50 * GB,
                "first_partition": first,
                "last_partition": last,
            }
        ],
        ".TABLE_OPTIONS": [
            {
                "partition_by": "DATE(created_at)",
                "cluster_by": "status",
                "require_partition_filter": "true" if require_filter else "false",
            }
        ],
        ".COLUMNS": [
            {
                "column_name": "created_at",
                "data_type": "TIMESTAMP",
                "is_partitioning_column": "YES",
                "clustering_ordinal_position": None,
            },
            {
                "column_name": "status",
                "data_type": "STRING",
                "is_partitioning_column": "NO",
                "clustering_ordinal_position": 1,
            },
        ],
    }


def _fake(require_filter=False, cost=lambda sql: 1 * GB, count=lambda b: 500, **kw):
    return FakeLookerCli(
        explores={("thelook", "order_items"): META},
        history_csv=(FIX / "thelook_order_items_history.csv").read_text(),
        sql_responses=_meta_responses(require_filter, **kw),
        cost_fn=cost,
        count_fn=count,
    )


def _setup(tmp_path, fake):
    cfg = low_config(tmp_path)
    pipeline.ingest(cfg, None, str(FIX / "thelook_order_items_history.csv"))
    info = pipeline.enrich(cfg, fake, None)
    pipeline.analyze(cfg)
    return cfg, info


# ---- parsing -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("`proj.ds.tbl` AS t", {"project": "proj", "dataset": "ds", "table": "tbl"}),
        ("proj.ds.tbl  AS t", {"project": "proj", "dataset": "ds", "table": "tbl"}),
        (
            "`gaming.events_sessionized`  AS events",
            {"project": None, "dataset": "gaming", "table": "events_sessionized"},
        ),
        ("`my-proj`.`ds`.`tbl`", {"project": "my-proj", "dataset": "ds", "table": "tbl"}),
        ("{{ _user_attributes['ds'] }}.tbl", None),
        ("(SELECT * FROM x) AS t", None),
        (None, None),
    ],
)
def test_parse_table_ref(raw, expected):
    assert parse_table_ref(raw) == expected


def test_parse_metadata_and_partition_date():
    ref = {"project": "p", "dataset": "d", "table": "t"}
    res = {k.strip("."): json.dumps(v) for k, v in _meta_responses(True).items()}
    wm = parse_metadata(
        ref,
        {"columns": res["COLUMNS"], "table": res["TABLE_OPTIONS"], "partitions": res["PARTITIONS"]},
    )
    assert wm["partition_column"] == "created_at" and wm["cluster_columns"] == ["status"]
    assert wm["require_partition_filter"] is True and wm["partition_granularity"] == "day"
    assert wm["total_rows"] == 310412
    assert str(partition_date("20230301")) == "2023-03-01"
    assert partition_date("__NULL__") is None


# ---- enrich + propose ----------------------------------------------------------------------
def test_enrich_maps_partition_field_and_uses_metadata_rows(tmp_path):
    cfg, info = _setup(tmp_path, _fake())
    wh = info["warehouse"]
    assert wh["partition_column"] == "created_at"
    assert wh["partition_field"]["group"] == "order_items.created"
    plan = pipeline.propose(cfg)
    assert plan.base_rows == 310412  # from INFORMATION_SCHEMA.PARTITIONS, no COUNT
    assert plan.warehouse["partition_by"] == "DATE(created_at)"
    wide = [t for t in plan.aggregate_tables if t.type == "wide" and t.time_grain]
    assert wide and wide[0].materialization.increment_key == "order_items.created_date"
    assert wide[0].materialization.increment_offset == 3
    # Small table (size unknown here) -> no partition/cluster keys, with a note.
    assert wide[0].materialization.partition_keys == []
    assert any(
        "No partition_keys/cluster_keys suggested (size unknown)" in n for n in wide[0].notes
    )


def test_partition_and_cluster_keys_for_large_tables(tmp_path):
    cfg, _ = _setup(tmp_path, _fake())
    # 20,000 rows x (50 GB / 310,412 rows) over 365 daily partitions ~ 9.5 MB each.
    cfg.warehouse.partition_min_gb = 0.001
    art = pipeline.Artifacts(cfg.work_dir())
    art.cardinality.write_text(json.dumps({"cards": {}, "base_rows": 310412}))
    plan = pipeline.propose(cfg)
    wide = next(t for t in plan.aggregate_tables if t.type == "wide" and t.time_grain)
    # est unknown -> still no keys; give it an estimate
    from aggplan.core.estimate import spec_key

    art.estimates.write_text(json.dumps({"rows": {spec_key(wide.dimensions, {}): 20_000}}))
    plan = pipeline.propose(cfg)
    wide = next(t for t in plan.aggregate_tables if t.name == wide.name)
    assert wide.materialization.partition_keys == ["order_items.created_date"]
    assert 0 < len(wide.materialization.cluster_keys) <= 4
    assert "order_items.created_date" not in wide.materialization.cluster_keys


def test_require_partition_filter_blocker_and_sizing_filter(tmp_path):
    fake = _fake(require_filter=True)
    cfg, _ = _setup(tmp_path, fake)
    plan = pipeline.propose(cfg)
    wide = [t for t in plan.aggregate_tables if t.type == "wide"]
    assert any(any(n.startswith("BLOCKER") for n in t.notes) for t in wide)
    pipeline.estimate(cfg, fake, None, max_queries=5)
    bodies = [
        json.loads(c[1].split("/*aggplan-body:", 1)[1].split(":end*/", 1)[0])
        for c in fake.calls
        if c[0] == "run_sql" and "/*aggplan-body:" in c[1]
    ]
    assert bodies
    # Every sizing query carries a partition filter: match-all unless the table bakes one.
    assert all("order_items.created_date" in b["filters"] for b in bodies)
    assert any(b["filters"]["order_items.created_date"] == "NOT NULL" for b in bodies)


def test_no_warehouse_metadata_for_non_bigquery(tmp_path):
    raw = dict(META, dialect_name="snowflake")
    fake = _fake()
    fake.explores[("thelook", "order_items")] = raw
    _, info = _setup(tmp_path, fake)
    assert info["warehouse"]["supported"] is False
    assert "not supported" in info["warehouse"]["note"]
    assert not [c for c in fake.calls if c[0] == "run_sql_meta"]


# ---- cost guard ---------------------------------------------------------------------------
def test_budget_stops_before_running(tmp_path):
    fake = _fake(cost=lambda sql: 600 * GB)  # each query 600 GB; budget 1000 GB
    cfg, _ = _setup(tmp_path, fake)
    with pytest.raises(SizingBudgetExceeded):
        pipeline.estimate(cfg, fake, None)
    assert not [c for c in fake.calls if c[0] == "run_sql"], "nothing may run over budget"
    assert pipeline.Artifacts(cfg.work_dir()).estimates.exists()  # progress saved


def test_budget_tracks_dry_run_bytes(tmp_path):
    fake = _fake(cost=lambda sql: 2 * GB)
    cfg, _ = _setup(tmp_path, fake)
    info = pipeline.estimate(cfg, fake, None, max_queries=200)
    n_run = len([c for c in fake.calls if c[0] == "run_sql"])
    assert info["scan_gb"] == pytest.approx(2 * n_run)
    assert info["unpriced_queries"] == 0


def test_fallback_worst_case_without_cost_estimates(tmp_path):
    raw = dict(META, supports_cost_estimate=False)
    fake = _fake(cost=None)
    fake.explores[("thelook", "order_items")] = raw
    cfg, _ = _setup(tmp_path, fake)
    cfg.warehouse.max_scan_gb = 120  # table is 50 GB -> at most 2 queries fit
    with pytest.raises(SizingBudgetExceeded):
        pipeline.estimate(cfg, fake, None)


def test_sampling_window_scales_date_grain_counts(tmp_path):
    fake = _fake(count=lambda b: 100, first="20220302", last="20230301")
    cfg, _ = _setup(tmp_path, fake)
    cfg.warehouse.sizing_window_days = 73  # 365-day range -> scale x5
    pipeline.estimate(cfg, fake, None, max_queries=200)
    doc = json.loads(pipeline.Artifacts(cfg.work_dir()).estimates.read_text())
    assert doc["sampled"], "tables with the partition dimension should be sampled"
    for k in doc["sampled"]:
        assert doc["rows"][k] == 500
    plan = pipeline.propose(cfg)
    srcs = {t.est_rows_source for t in plan.aggregate_tables if t.dimensions}
    assert "sampled" in srcs
    sizing_bodies = [c for c in fake.calls if c[0] == "run_inline" and c[2] == "sql"]
    assert sizing_bodies


# ---- review fixes --------------------------------------------------------------------------
def test_plan_does_not_expose_fully_qualified_table(tmp_path):
    cfg, _ = _setup(tmp_path, _fake())
    plan = pipeline.propose(cfg)
    assert "table" not in plan.warehouse
    assert "example-gcp-project" not in plan.model_dump_json()
    # ...but the local artifact keeps it for debugging
    assert "table" in json.loads(pipeline.Artifacts(cfg.work_dir()).warehouse.read_text())


def test_estimate_samples_only_partition_tables(tmp_path):
    fake = _fake(count=lambda b: 100, first="20220302", last="20230301")
    cfg, _ = _setup(tmp_path, fake)
    cfg.warehouse.sizing_window_days = 73
    pipeline.estimate(cfg, fake, None, max_queries=200)
    for c in fake.calls:
        if c[0] != "run_sql" or "/*aggplan-body:" not in c[1]:
            continue
        body = json.loads(c[1].split("/*aggplan-body:", 1)[1].split(":end*/", 1)[0])
        has_part = any(f.startswith("order_items.created_") for f in body["fields"])
        windowed = " to " in body["filters"].get("order_items.created_date", "") and not any(
            f.startswith("order_items.created_") for f in body["fields"]
        )
        assert has_part or not windowed, "non-partition tables must be counted in full"


def test_failed_dry_run_falls_back_to_full_table_price(tmp_path):
    def flaky(sql):
        raise ValueError("dry run denied")

    fake = _fake(cost=flaky)
    cfg, _ = _setup(tmp_path, fake)
    cfg.warehouse.max_scan_gb = 120  # table is 50 GB -> budget protects
    with pytest.raises(SizingBudgetExceeded):
        pipeline.estimate(cfg, fake, None)


def test_price_only_runs_nothing(tmp_path):
    fake = _fake(cost=lambda sql: 3 * GB)
    cfg, _ = _setup(tmp_path, fake)
    info = pipeline.estimate(cfg, fake, None, price_only=True)
    assert info["price_only"] and info["queries"] > 0
    assert info["planned_gb"] == pytest.approx(3 * info["queries"])
    assert not [c for c in fake.calls if c[0] == "run_sql"]
    info = pipeline.enrich(cfg, fake, None, probe=True, price_only=True)
    assert info["price_only"] and info["planned_gb"] > 0
    assert not [c for c in fake.calls if c[0] == "run_sql"]
