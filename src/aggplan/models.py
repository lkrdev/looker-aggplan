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


class AggTable(BaseModel):
    name: str
    type: Literal["wide", "scoped"]
    domain: str
    priority: int = 0
    dimensions: list[str]
    measures: list[str]
    filters: dict[str, str] = Field(default_factory=dict)
    time_grain: str | None = None
    coverage: Coverage = Field(default_factory=Coverage)
    marginal_coverage: Coverage = Field(
        default_factory=Coverage,
        description="Coverage not already provided by higher-priority tables.",
    )
    est_rows: int | None = None
    est_rows_source: Literal["estimate", "sampled", "probe", "unknown"] = "unknown"
    reduction_factor: float | None = Field(
        default=None, description="base_rows / est_rows (higher is better)."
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
    window_days: int | None = None
    dialect: str | None = None
    query_timezones: list[str] = Field(default_factory=list)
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
