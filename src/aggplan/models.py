"""Output schema for agg_plan.json (schema_version 1)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SCHEMA_VERSION = 1


class Coverage(BaseModel):
    shapes: int = 0
    variants: int = 0
    runs_total: int = 0
    db_runs: int = 0
    db_runtime_s: float = 0.0


class Materialization(BaseModel):
    """Suggested aggregate_table materialization settings (developer decides)."""

    increment_key: str | None = None
    increment_offset: int | None = None
    partition_keys: list[str] = Field(default_factory=list)
    cluster_keys: list[str] = Field(default_factory=list)


class TableCost(BaseModel):
    """Bytes (BigQuery dry runs, free) attributed to the table's marginal coverage."""

    bytes_per_run_before: int | None = Field(
        default=None, description="DB-run-weighted dry-run bytes of the queries it takes over."
    )
    bytes_per_run_after: int | None = Field(
        default=None,
        description="Rough bytes to scan the table per query: est_rows x column widths "
        "(strings 32 B, others 8 B), at least BigQuery's 10 MB per-table minimum.",
    )
    query_bytes_avoided: int | None = Field(
        default=None, description="(before - after) x marginal DB runs in the window."
    )
    priced_db_runs: int = 0
    unpriced_db_runs: int = 0
    build_bytes_full: int | None = None
    build_bytes_incremental: int | None = Field(
        default=None,
        description="build_bytes_full x (increment_offset + 1 periods) / partition range.",
    )
    builds_per_window: float | None = None
    build_bytes: int | None = Field(
        default=None, description="Bytes to build the table over the window (first build full)."
    )
    net_bytes: int | None = Field(default=None, description="query_bytes_avoided - build_bytes.")
    runs_per_build: float | None = Field(
        default=None, description="Marginal DB runs per build at the build frequency."
    )
    payback_runs_per_build: int | None = Field(
        default=None, description="DB runs per build needed for one build to pay for itself."
    )
    note: str = ""


class CostSummary(BaseModel):
    supported: bool = False
    window_days: int | None = None
    build_frequency: str = "daily"
    query_bytes_avoided: int = 0
    build_bytes: int = 0
    net_bytes: int = 0
    dry_runs: int = 0
    note: str = ""


class Served(BaseModel):
    """Where a table's covered queries come from (attributed by query id)."""

    kind: Literal["dashboard", "lookml_dashboard", "look", "explore", "api", "other"]
    id: str = ""
    title: str = ""
    queries: int = Field(default=0, description="Distinct query ids (≈ tiles) attributed.")
    db_runs: float = Field(default=0.0, description="Strict covered DB runs attributed.")
    db_runtime_s: float = 0.0
    marginal_db_runs: float = 0.0
    marginal_db_runtime_s: float = 0.0


class DashboardImpact(BaseModel):
    id: str
    kind: Literal["dashboard", "lookml_dashboard"] = "dashboard"
    title: str = ""
    tables: list[str] = Field(default_factory=list)
    covered_db_runs: float = Field(
        default=0.0, description="Sum of the tables' marginal DB runs from this dashboard."
    )
    covered_db_runtime_s: float = 0.0


class AggTable(BaseModel):
    name: str
    type: Literal["wide", "scoped"]
    domain: str
    priority: int = 0
    dimensions: list[str]
    measures: list[str]
    filters: dict[str, str] = Field(default_factory=dict)
    time_grain: str | None = None
    timezone: str | None = Field(
        default=None,
        description="Query timezone to set on the aggregate table (null = leave unset: the "
        "connection default, or the table has no time fields and any timezone matches).",
    )
    coverage: Coverage = Field(
        default_factory=Coverage,
        description="Strict coverage: queries this table matches under the documented rules "
        "(same timezone; exact-match queries need identical dimensions, measures and filters).",
    )
    marginal_coverage: Coverage = Field(
        default_factory=Coverage,
        description="Strict coverage not already provided by higher-priority tables (0 when "
        "the table is excluded from the strict total, e.g. reason access_filter).",
    )
    superset_coverage: Coverage = Field(
        default_factory=Coverage,
        description="Optimistic coverage: also exact-match queries using a subset of the "
        "table's measures or other values of parameters no selected field reads.",
    )
    runs_per_day: float | None = Field(
        default=None, description="Marginal DB runs per day of the history window."
    )
    avg_db_runtime_s: float | None = Field(
        default=None, description="Average DB runtime per marginal DB run."
    )
    cumulative_db_runtime_pct: float = Field(
        default=0.0, description="Strict covered DB runtime % of this and all higher tables."
    )
    cumulative_db_runs_pct: float = 0.0
    low_usage: bool = Field(
        default=False, description="Marginal runs/day below thresholds.min_runs_per_day."
    )
    serves: list[Served] = Field(
        default_factory=list,
        description="Top dashboards / looks / sources of the covered queries (by DB runtime).",
    )
    why: str = Field(default="", description="One-sentence stakeholder summary.")
    cost: TableCost | None = Field(
        default=None, description="Bytes cost/benefit (after `aggplan estimate` on BigQuery)."
    )
    match_confidence: Literal["high", "needs_dev_check"] = "high"
    confidence_reasons: list[str] = Field(
        default_factory=list,
        description="multi_timezone, ignored_parameter, exact_measure_subset, access_filter.",
    )
    est_rows: int | None = None
    est_rows_source: Literal["estimate", "sampled", "probe", "unknown"] = "unknown"
    reduction_factor: float | None = Field(
        default=None,
        description="base_rows / est_rows: rows vs the full base table, not a speed-up.",
    )
    materialization: Materialization = Field(default_factory=Materialization)
    notes: list[str] = Field(default_factory=list)
    example_query_ids: list[str] = Field(default_factory=list)


class Summary(BaseModel):
    queries: int = 0
    shapes: int = 0
    total_runs: int = 0
    db_runs: int = 0
    db_runtime_s: float = 0.0
    eligible_db_runs: int = 0
    eligible_db_runtime_s: float = 0.0
    covered_db_runs: int = 0
    covered_db_runtime_s: float = 0.0
    covered_db_runs_pct: float = 0.0
    covered_db_runtime_pct: float = 0.0
    optimistic_covered_db_runs: int = 0
    optimistic_covered_db_runtime_s: float = 0.0
    optimistic_covered_db_runs_pct: float = 0.0
    optimistic_covered_db_runtime_pct: float = 0.0


class TimezoneShare(BaseModel):
    timezone: str = Field(description='"" = connection default; "user_timezone" = per-user.')
    queries: int = 0
    db_runs: int = 0
    db_runtime_s: float = 0.0
    db_runtime_pct: float = 0.0


class NearMiss(BaseModel):
    shape_id: str
    dimensions: list[str]
    measures: list[str]
    filter_fields: list[str]
    measure_class: str
    db_runs: int
    db_runtime_s: float
    min_runs_any_to_admit: int


class ApproxOpportunity(BaseModel):
    measure: str
    measure_type: str
    db_runs: int
    db_runtime_s: float
    message: str


class UncoveredShape(BaseModel):
    shape_id: str
    dimensions: list[str]
    measures: list[str]
    filter_fields: list[str]
    measure_class: str
    db_runs: int
    db_runtime_s: float
    reason: str


class ExcludedGroup(BaseModel):
    reason: str
    queries: int
    db_runs: int
    db_runtime_s: float
    examples: list[str] = Field(default_factory=list)


class Plan(BaseModel):
    schema_version: int = SCHEMA_VERSION
    model: str
    explore: str
    generated_at: str
    window_days: int | None = Field(
        default=None, description="History window of the ingested data (null for file input)."
    )
    window_start: str | None = None
    window_end: str | None = None
    dialect: str | None = None
    query_timezones: list[str] = Field(default_factory=list)
    timezone_distribution: list[TimezoneShare] = Field(default_factory=list)
    required_fields: list[str] = Field(default_factory=list)
    base_rows: int | None = None
    row_cap_wide: int | None = None
    wide_exclusions: dict[str, list[str]] = Field(default_factory=dict)
    warehouse: dict = Field(
        default_factory=dict,
        description="Base-table partition/cluster metadata (BigQuery) and mapped fields.",
    )
    pending_size_checks: list[list[str]] = Field(
        default_factory=list,
        description="Wide-table dimension sets rejected only by the cardinality-product "
        "upper bound; `aggplan estimate` verifies them with real counts (highest value first).",
    )
    thresholds: dict = Field(default_factory=dict)
    summary: Summary = Field(default_factory=Summary)
    aggregate_tables: list[AggTable] = Field(default_factory=list)
    approx_opportunities: list[ApproxOpportunity] = Field(default_factory=list)
    uncovered_top_shapes: list[UncoveredShape] = Field(default_factory=list)
    excluded: list[ExcludedGroup] = Field(default_factory=list)
    cost_summary: CostSummary | None = None
    dashboards_affected: list[DashboardImpact] = Field(default_factory=list)
    attribution_note: str = Field(
        default="", description="Why `serves` is empty or partial (e.g. history from a file)."
    )
    validation: dict | None = Field(
        default=None, description="Result of `aggplan validate` (also in validate.json)."
    )
    nearest_misses: list[NearMiss] = Field(
        default_factory=list,
        description="Top shapes below min_runs_any, with the threshold that would admit them.",
    )
