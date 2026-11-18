"""Aggregate awareness matching rules, as data. Each rule cites the Looker docs.

Docs: https://cloud.google.com/looker/docs/aggregate_awareness
      https://cloud.google.com/looker/docs/best-practices/aggregate-awareness-tutorial
"""

from __future__ import annotations

DOC_AA = "https://cloud.google.com/looker/docs/aggregate_awareness"

# Measures Looker can re-aggregate from a finer aggregate table.
ROLLUP_MEASURE_TYPES = {"count", "sum", "average", "min", "max"}

# Measures that only match when the aggregate table query exactly matches the user
# query (same dimensions and filters), unless approximate optimization applies.
EXACT_MEASURE_TYPES = {
    "count_distinct",
    "sum_distinct",
    "average_distinct",
    "median",
    "median_distinct",
    "percentile",
    "percentile_distinct",
    "list",
    "percent_of_total",
    "running_total",
    "period_over_period",
    "date",
    "string",
    "yesno",
}

# Types eligible for HLL approximate optimization (allow_approximate_optimization: yes).
APPROX_ELIGIBLE_TYPES = {"count_distinct"}

# Composite measure types whose class is derived from referenced measures.
DERIVED_MEASURE_TYPES = {"number"}

LIQUID_MARKERS = ("{%", "{{", "_parameter_value", "_filters[", "_user_attributes[")

CLASS_ROLLUP = "rollup"
CLASS_EXACT = "exact"
CLASS_INELIGIBLE = "ineligible"

RULE_TEXT = {
    "rollup": f"count/sum/average/min/max (and number measures built only from them) roll up "
    f"from a finer aggregate table ({DOC_AA}).",
    "exact": f"count_distinct, *_distinct, median, percentile, list etc. only use an aggregate "
    f"table with the same dimensions, measures, filters (including parameter values) and "
    f"timezone as the query ({DOC_AA}). Strict coverage requires exactly that.",
    "approx": f"count_distinct with allow_approximate_optimization: yes on an HLL dialect can roll "
    f"up ({DOC_AA}).",
    "fanout": "Measures affected by join fan-out (symmetric aggregates) are treated as exact-match.",
    "timeframe": "The aggregate table timeframe must be equal or finer than the query's "
    "(week does not roll up to month).",
    "filters": "Every filtered field must be a table dimension, or an identical filter baked "
    "into the table; every baked-in filter must be present in the query.",
    "timezone": "A time-bearing aggregate table (time dimensions or time filters) only serves "
    "queries in its own timezone; per-user time zones need one table per user timezone "
    f"({DOC_AA}, Time zone factors). Tables without time fields match any timezone.",
}


def strictest(classes: list[str]) -> str:
    if CLASS_INELIGIBLE in classes:
        return CLASS_INELIGIBLE
    if CLASS_EXACT in classes:
        return CLASS_EXACT
    return CLASS_ROLLUP


def has_liquid(sql: str | None) -> bool:
    return bool(sql) and any(m in sql for m in LIQUID_MARKERS)
