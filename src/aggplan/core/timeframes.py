"""Timeframe rollup lattice for dimension_group timeframes.

`can_derive(src, dst)` is True when a column stored at timeframe `src` can answer a
query (dimension or filter) at timeframe `dst`. Per Looker docs the aggregate table
timeframe must be equal or finer than the query's; week and month do not nest.
"""

from __future__ import annotations

# Direct "finer -> coarser" edges.
_EDGES: dict[str, set[str]] = {
    "raw": {"time"},
    "time": {"minute", "time_of_day"},
    "minute": {
        "minute2",
        "minute3",
        "minute4",
        "minute5",
        "minute6",
        "minute10",
        "minute12",
        "minute15",
        "minute20",
        "minute30",
        "hour",
        "time_of_day",
    },
    "hour": {"hour2", "hour3", "hour4", "hour6", "hour8", "hour12", "date", "hour_of_day"},
    "date": {
        "week",
        "month",
        "day_of_week",
        "day_of_week_index",
        "day_of_month",
        "day_of_year",
        "week_of_year",
        "fiscal_month_num",
        "fiscal_quarter",
        "fiscal_quarter_of_year",
        "fiscal_year",
    },
    "month": {"quarter", "month_name", "month_num"},
    "quarter": {"year", "quarter_of_year"},
    "fiscal_quarter": {"fiscal_year"},
}
# minuteN/hourN roll up to the next level too.
for _m in [
    "minute2",
    "minute3",
    "minute4",
    "minute5",
    "minute6",
    "minute10",
    "minute12",
    "minute15",
    "minute20",
    "minute30",
]:
    _EDGES.setdefault(_m, set()).add("hour")
for _h in ["hour2", "hour3", "hour4", "hour6", "hour8", "hour12"]:
    _EDGES.setdefault(_h, set()).add("date")

# Canonical ordering of the "spine" grains, finest first (used for caps and naming).
SPINE = ["raw", "time", "minute", "hour", "date", "week", "month", "quarter", "year"]


def _closure() -> dict[str, set[str]]:
    nodes = set(_EDGES) | {v for vs in _EDGES.values() for v in vs}
    out: dict[str, set[str]] = {}
    for n in nodes:
        seen = {n}
        stack = [n]
        while stack:
            cur = stack.pop()
            for nxt in _EDGES.get(cur, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        out[n] = seen
    return out


_REACH = _closure()


def can_derive(src: str, dst: str) -> bool:
    return dst in _REACH.get(src, {src})


def spine_rank(tf: str) -> int:
    """Lower = finer. Non-spine timeframes get the rank of their finest spine source."""
    if tf in SPINE:
        return SPINE.index(tf)
    best = None
    for i, s in enumerate(SPINE):
        if can_derive(s, tf):
            best = i
    return best if best is not None else 0


def coarsest_common_source(needed: set[str], available: set[str]) -> str | None:
    """Pick the coarsest available timeframe that can derive every needed timeframe."""
    cands = [a for a in available if all(can_derive(a, n) for n in needed)]
    if not cands:
        return None
    # Coarsest = largest spine rank; tie-break by reachable set size (smaller = coarser).
    return max(cands, key=lambda a: (spine_rank(a), -len(_REACH.get(a, ()))))


def finer_than(tf: str, cap: str) -> bool:
    """True if `tf` must be stored finer than the configured cap (e.g. hour vs date)."""
    return spine_rank(tf) < spine_rank(cap)
