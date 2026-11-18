import json

import pandas as pd
from conftest import synthetic_meta

from aggplan.config import Config
from aggplan.core import rules
from aggplan.core.classify import ExploreMeta
from aggplan.core.coverage import TableSpec, covers
from aggplan.core.shapes import Variant, build_shapes


def _meta(**kw):
    cfg = Config()
    return ExploreMeta(synthetic_meta(), kw.get("approx", []), cfg.analyze.hll_dialects)


# ---- classification ------------------------------------------------------------------
def test_measure_classes():
    m = _meta()
    assert m.measure_class("orders.count").cls == rules.CLASS_ROLLUP
    assert m.measure_class("orders.avg_rev").cls == rules.CLASS_ROLLUP
    assert m.measure_class("orders.customers").cls == rules.CLASS_EXACT
    rpo = m.measure_class("orders.rev_per_order")
    assert rpo.cls == rules.CLASS_ROLLUP and rpo.leaves == {"orders.revenue", "orders.count"}
    rpc = m.measure_class("orders.rev_per_customer")
    assert rpc.cls == rules.CLASS_EXACT and rpc.approx_candidates == {"orders.customers"}
    assert m.measure_class("orders.raw_number").cls == rules.CLASS_EXACT
    # customers joined many_to_one -> symmetric aggregates -> exact
    assert m.measure_class("customers.total_ltv").reasons == ("fanout",)
    # one_to_many joined view's own measures are not fanned
    assert m.measure_class("items.count").cls == rules.CLASS_ROLLUP


def test_approx_measure_becomes_rollup():
    m = _meta(approx=["orders.customers"])
    assert m.measure_class("orders.customers").cls == rules.CLASS_ROLLUP


def test_thelook_classification(thelook_meta):
    m = thelook_meta
    assert m.measure_class("order_items.count").cls == rules.CLASS_ROLLUP
    assert m.measure_class("users.count").cls == rules.CLASS_EXACT
    assert m.measure_class("order_items.total_gross_margin_percentage").cls == rules.CLASS_ROLLUP
    assert m.groups["order_items.created"]["date"] == "order_items.created_date"
    assert m.dialect == "bigquery_standard_sql" and m.hll


# ---- shapes --------------------------------------------------------------------------
def _queries(rows):
    recs = []
    for i, (fields, filters, runs) in enumerate(rows):
        recs.append(
            {
                "query_id": str(i),
                "fields": json.dumps(sorted(fields)),
                "pivots": "[]",
                "filters": json.dumps(filters),
                "dynamic_fields": False,
                "timezone": "",
                "runs_total": runs,
                "runs_db": runs,
                "runtime_db": float(runs),
            }
        )
    return pd.DataFrame(recs)


def test_shapes_exclusions_and_variants():
    m = _meta()
    cfg = Config()
    cfg.thresholds.min_runs_any = 1
    q = _queries(
        [
            (["orders.status", "orders.count"], {"orders.created_date": "7 days"}, 5),
            (["orders.status", "orders.count"], {"orders.created_date": "30 days"}, 3),
            (["orders.id", "orders.count"], {}, 9),  # pk -> detail
            (["orders.liquid_dim", "orders.count"], {}, 9),  # liquid
            (["orders.metric_picker", "orders.count"], {}, 9),  # parameter
            (["custom_thing", "orders.count"], {}, 9),  # unknown/custom
            (["orders.status"], {}, 9),  # dimension only
            (["items.sku", "orders.revenue"], {}, 4),  # fan-out -> exact
        ]
    )
    shapes, excl, _ = build_shapes(q, m, cfg.analyze, cfg.thresholds)
    reasons = sorted(e.reason for e in excl)
    assert reasons == [
        "custom_field_or_unknown",
        "detail_level",
        "dimension_only",
        "liquid",
        "parameter_or_templated_filter",
    ]
    by_dims = {tuple(sorted(s.dims)): s for s in shapes}
    s1 = by_dims[("orders.status",)]
    assert len(s1.variants) == 2 and s1.runs_db == 8
    assert s1.filter_fields == {"orders.created_date"}
    assert by_dims[("items.sku",)].measure_class == rules.CLASS_EXACT


# ---- coverage ------------------------------------------------------------------------
def _shape(m, dims, measures, filters, cls=None):
    cfg = Config()
    cfg.thresholds.min_runs_any = 0
    q = _queries([(list(dims) + list(measures), filters, 1)])
    shapes, _, _ = build_shapes(q, m, cfg.analyze, cfg.thresholds)
    return shapes[0]


def test_coverage_rollup_and_exact():
    m = _meta()
    wide = TableSpec(
        "wide", "d", {"orders.created_date", "orders.status"}, {"orders.count", "orders.revenue"}
    )
    s = _shape(m, ["orders.created_month"], ["orders.count"], {"orders.status": "a"})
    assert covers(wide, s, s.variants[0], m)
    s_week = _shape(m, ["orders.created_week"], ["orders.count"], {})
    assert covers(wide, s_week, s_week.variants[0], m)
    month_tbl = TableSpec("wide", "d", {"orders.created_month"}, {"orders.count"})
    assert not covers(month_tbl, s_week, s_week.variants[0], m)  # week !<- month
    s_reg = _shape(m, ["customers.region"], ["orders.count"], {})
    assert not covers(wide, s_reg, s_reg.variants[0], m)

    ex = _shape(m, ["orders.status"], ["orders.customers"], {"orders.created_date": "7 days"})
    scoped = TableSpec(
        "scoped", "d", {"orders.status"}, {"orders.customers"}, {"orders.created_date": "7 days"}
    )
    assert covers(scoped, ex, ex.variants[0], m)
    other = Variant(filters={"orders.created_date": "30 days"})
    assert not covers(scoped, ex, other, m)
    wide2 = TableSpec("wide", "d", {"orders.created_date", "orders.status"}, {"orders.customers"})
    assert not covers(wide2, ex, ex.variants[0], m)  # exact needs identical dims+filters


def test_baked_filter_must_be_in_query():
    m = _meta()
    t = TableSpec(
        "scoped", "d", {"orders.status"}, {"orders.count"}, {"orders.created_date": "7 days"}
    )
    s = _shape(m, ["orders.status"], ["orders.count"], {})
    assert not covers(t, s, s.variants[0], m)


def test_inert_parameter_filter_is_ignored_but_used_one_excludes():
    raw = synthetic_meta()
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
    m = ExploreMeta(raw, [], Config().analyze.hll_dialects)
    assert m.parameter_is_inert("orders.drill_by", {"orders.status", "orders.count"})
    assert not m.parameter_is_inert("orders.drill_by", {"orders.drill_field"})
    cfg = Config()
    cfg.thresholds.min_runs_any = 1
    q = _queries(
        [
            (["orders.status", "orders.count"], {"orders.drill_by": "country"}, 5),
            (["orders.drill_field", "orders.count"], {"orders.drill_by": "country"}, 5),
        ]
    )
    shapes, excl, _ = build_shapes(q, m, cfg.analyze, cfg.thresholds)
    assert len(shapes) == 1 and shapes[0].filter_fields == frozenset()
    assert any(r.startswith("ignored_parameter:") for r in shapes[0].reasons)
    assert [e.reason for e in excl] == ["liquid"]  # drill_field reads the parameter

    cfg.analyze.ignore_unused_parameters = False
    shapes, excl, _ = build_shapes(q, m, cfg.analyze, cfg.thresholds)
    assert not shapes


def test_always_filter_api_shape_and_sizing_filters():
    from aggplan.core.estimate import sizing_filters

    raw = synthetic_meta(
        always_filter=[{"name": "orders.created_date", "value": "7 days"}],
        access_filters=[{"field": "customers.region", "user_attribute": "r"}],
    )
    m = ExploreMeta(raw, [], Config().analyze.hll_dialects)
    assert "orders.created_date" in m.required_fields
    assert "customers.region" in m.required_fields
    # Sizing neutralizes the always_filter default, but never touches access filters.
    assert sizing_filters(m) == {"orders.created_date": "NOT NULL"}


def test_exact_scoped_table_has_no_extra_required_dims(tmp_path):
    import pandas as pd  # noqa: F401

    from aggplan.core.propose import build_plan

    raw = synthetic_meta(always_filter=[{"name": "orders.created_date", "value": "7 days"}])
    m = ExploreMeta(raw, [], Config().analyze.hll_dialects)
    cfg = Config(model="m", explore="orders")
    cfg.thresholds.min_runs_any = 1
    cfg.thresholds.min_runs_scoped = 1
    q = _queries([(["orders.status", "orders.customers"], {"orders.created_date": "7 days"}, 9)])
    shapes, excl, use_rt = build_shapes(q, m, cfg.analyze, cfg.thresholds)
    plan = build_plan(
        shapes, excl, m, cfg, use_rt, 1, {"runs_total": 9, "db_runs": 9, "db_runtime_s": 9.0}, []
    )
    t = plan.aggregate_tables[0]
    assert t.type == "scoped" and t.dimensions == ["orders.status"]
    assert t.filters == {"orders.created_date": "7 days"}
    assert plan.summary.covered_db_runs == 9
