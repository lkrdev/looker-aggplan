from datetime import date

import pandas as pd
import pytest

from aggplan.core import timeframes as tfm
from aggplan.core.normalize import (
    canonical_expr,
    detect_columns,
    merge_normalized,
    normalize,
    parse_filters,
    parse_list,
)
from aggplan.looker.queries import count_sql, date_chunks, history_body


# ---- timeframes ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "src,dst,ok",
    [
        ("date", "month", True),
        ("date", "week", True),
        ("week", "month", False),
        ("month", "year", True),
        ("month", "week", False),
        ("hour", "day_of_week", True),
        ("date", "hour_of_day", False),
        ("month", "month_name", True),
        ("date", "date", True),
    ],
)
def test_can_derive(src, dst, ok):
    assert tfm.can_derive(src, dst) is ok


def test_coarsest_common_source():
    avail = {"raw", "time", "hour", "date", "week", "month", "year"}
    assert tfm.coarsest_common_source({"month", "year"}, avail) == "month"
    assert tfm.coarsest_common_source({"week", "month"}, avail) == "date"
    assert tfm.coarsest_common_source({"hour_of_day"}, avail) == "hour"
    assert tfm.finer_than("hour", "date") and not tfm.finer_than("month", "date")


# ---- normalize -----------------------------------------------------------------------
def test_parse_list_and_filters():
    assert parse_list('["b","a"]') == ["b", "a"]
    assert parse_list("a, b") == ["a", "b"]
    assert parse_list(None) == [] and parse_list("") == []
    f = parse_filters('{"x.a":"", "x.b":" 90 days ", "x.c":"z,y"}')
    assert f == {"x.b": "90 days", "x.c": "y,z"}
    assert canonical_expr("b^,c,a") == "a,b^,c"


def test_detect_columns_from_looker_labels():
    headers = [
        "Query ID",
        "Query Fields",
        "Query Filters",
        "History Result Source",
        "History Query Run Count",
        "History Total Runtime in Seconds",
    ]
    cols = detect_columns(headers)
    assert cols["fields"] == "Query Fields" and cols["runs"] == "History Query Run Count"
    with pytest.raises(ValueError):
        detect_columns(["foo"])


def _raw(rows):
    return pd.DataFrame(
        rows,
        columns=[
            "Query ID",
            "Query Fields",
            "Query Filters",
            "History Result Source",
            "History Query Run Count",
            "History Total Runtime in Seconds",
        ],
    )


def test_normalize_splits_db_and_cache():
    df = _raw(
        [
            ["1", '["v.a","v.m"]', '{"v.a":"x"}', "query", "3", "6.0"],
            ["1", '["v.a","v.m"]', '{"v.a":"x"}', "cache", "5", "0"],
            ["2", '["v.m"]', "", "query", "1", "1.5"],
        ]
    )
    out = normalize(df, ["query"]).set_index("query_id")
    assert out.loc["1", "runs_total"] == 8 and out.loc["1", "runs_db"] == 3
    assert out.loc["1", "runtime_db"] == 6.0
    merged = merge_normalized([out.reset_index(), out.reset_index()]).set_index("query_id")
    assert merged.loc["1", "runs_db"] == 6


# ---- queries -------------------------------------------------------------------------
def test_history_body_and_chunks():
    chunks = date_chunks(14, 7, today=date(2026, 1, 15))
    assert len(chunks) == 2 and chunks[-1][1] == date(2026, 1, 16)
    body = history_body("my_model", "my_explore", *chunks[0], ["suggest"], 1000)
    assert body["filters"]["query.model"] == "my^_model"
    assert body["filters"]["history.source"] == "-suggest"
    assert " to " in body["filters"]["history.created_date"]


def test_count_sql_strips_limit():
    sql = count_sql("SELECT a FROM t GROUP BY 1\nLIMIT 500")
    assert "LIMIT" not in sql and sql.startswith("SELECT COUNT(*)")


def test_canonical_expr_keeps_ranges():
    assert canonical_expr("[0,12]") == "[0,12]"
    assert canonical_expr("(1, 5]") == "(1, 5]"
    assert canonical_expr("Texas,Florida") == "Florida,Texas"
