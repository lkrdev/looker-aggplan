import json
from pathlib import Path

import pytest

from aggplan.config import Config
from aggplan.core.classify import ExploreMeta

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def thelook_raw() -> dict:
    return json.loads((FIX / "thelook_order_items_meta.json").read_text())


@pytest.fixture(scope="session")
def thelook_meta(thelook_raw) -> ExploreMeta:
    cfg = Config()
    return ExploreMeta(thelook_raw, [], cfg.analyze.hll_dialects)


def low_config(tmp_path, model="thelook", explore="order_items") -> Config:
    cfg = Config(model=model, explore=explore, out_dir=str(tmp_path))
    cfg.thresholds.min_runs_any = 1
    cfg.thresholds.min_runs_scoped = 2
    cfg.thresholds.min_scoped_pct = 0
    return cfg


def synthetic_meta(**over) -> dict:
    """Small explore: orders (base) many_to_one customers, one_to_many items."""

    def dim(name, type_="string", **kw):
        return {"name": name, "view": name.split(".")[0], "type": type_, **kw}

    def tf(group, t):
        return dim(f"{group}_{t}", f"date_{t}", dimension_group=group)

    raw = {
        "name": "orders",
        "model_name": "m",
        "view_name": "orders",
        "dialect_name": "bigquery_standard_sql",
        "connection_name": "c",
        "always_filter": [],
        "conditionally_filter": [],
        "access_filters": [],
        "fields": {
            "dimensions": [
                dim("orders.id", "number", primary_key=True),
                dim("orders.status"),
                tf("orders.created", "raw"),
                tf("orders.created", "time"),
                tf("orders.created", "hour"),
                tf("orders.created", "date"),
                tf("orders.created", "week"),
                tf("orders.created", "month"),
                tf("orders.created", "year"),
                tf("orders.created", "hour_of_day"),
                dim("customers.region"),
                dim("customers.tier"),
                dim("items.sku"),
                dim("orders.liquid_dim", sql="{% if x %}a{% endif %}"),
            ],
            "measures": [
                {"name": "orders.count", "view": "orders", "type": "count", "sql": None},
                {"name": "orders.revenue", "view": "orders", "type": "sum", "sql": "${TABLE}.r"},
                {"name": "orders.avg_rev", "view": "orders", "type": "average", "sql": "x"},
                {
                    "name": "orders.customers",
                    "view": "orders",
                    "type": "count_distinct",
                    "sql": "${TABLE}.cid",
                },
                {
                    "name": "orders.rev_per_order",
                    "view": "orders",
                    "type": "number",
                    "sql": "${revenue} / NULLIF(${count},0)",
                },
                {
                    "name": "orders.rev_per_customer",
                    "view": "orders",
                    "type": "number",
                    "sql": "${revenue} / NULLIF(${customers},0)",
                },
                {
                    "name": "orders.raw_number",
                    "view": "orders",
                    "type": "number",
                    "sql": "SUM(${TABLE}.x)",
                },
                {"name": "customers.total_ltv", "view": "customers", "type": "sum", "sql": "l"},
                {"name": "items.count", "view": "items", "type": "count", "sql": None},
            ],
            "filters": [],
            "parameters": [
                {
                    "name": "orders.metric_picker",
                    "view": "orders",
                    "type": "string",
                    "parameter": True,
                }
            ],
        },
        "joins": [
            {
                "name": "customers",
                "relationship": "many_to_one",
                "sql_on": "${orders.customer_id} = ${customers.id}",
            },
            {
                "name": "items",
                "relationship": "one_to_many",
                "sql_on": "${orders.id} = ${items.order_id}",
            },
        ],
    }
    raw.update(over)
    return raw
