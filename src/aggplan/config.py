"""Configuration (aggplan.yaml + CLI overrides)."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class LookerConfig(BaseModel):
    profile: str | None = None
    port: str | None = None
    binary: str = "looker-cli"
    timeout: int = 120
    token_file: bool = False


class IngestConfig(BaseModel):
    days: int = 90
    chunk_days: int = 7
    chunk_row_limit: int = 500_000
    # Parallel chunk fetches (looker-cli subprocesses). Bounded to protect Looker/warehouse.
    concurrency: int = 4
    # Above this many raw rows, normalization runs in a process pool.
    parallel_threshold_rows: int = 1_000_000
    max_workers: int = 8
    # history.source values that are not user/analytic workload.
    exclude_sources: list[str] = Field(
        default_factory=lambda: ["regenerator", "suggest", "__lookml_test__", "sqlrunner"]
    )
    # history.result_source values that mean the database was hit.
    db_result_sources: list[str] = Field(default_factory=lambda: ["query"])
    column_map: dict[str, str] = Field(default_factory=dict)


class Thresholds(BaseModel):
    min_runs_any: int = 5
    min_runs_scoped: int = 50
    min_scoped_pct: float = 1.0  # % of total DB runs
    # ...or a variant qualifies by DB runtime: at least this % of total DB runtime.
    min_scoped_runtime_pct: float = 1.0
    max_dims_wide: int = 15
    max_rows_wide: int = 5_000_000
    # An aggregate table must be at least this many times smaller than the explore's
    # base table (needs base row count from `enrich --probe-cardinality` or `estimate`).
    min_reduction_factor: float = 10.0
    max_time_grain: str = "date"
    max_tables: int = 10
    target_coverage: float = 80.0  # % of DB runtime
    max_filter_dim_cardinality: int = 1000
    top_shapes: int = 5000
    # Tables adding fewer marginal DB runs per day than this are flagged low_usage.
    min_runs_per_day: float = 0.5
    # Dashboards / looks / sources listed per table in `serves`.
    max_serves: int = 5


class AnalyzeConfig(BaseModel):
    include_dimension_only: bool = False
    # Drop parameter / templated-filter values that no field in the query reads
    # (e.g. a dashboard-wide parameter); otherwise such queries are excluded.
    ignore_unused_parameters: bool = True
    exclude_fields_regex: list[str] = Field(default_factory=list)
    domain_overrides: dict[str, str] = Field(default_factory=dict)  # view -> domain label
    louvain_seed: int = 42
    # Measures the user has (or will) set allow_approximate_optimization: yes on.
    approximate_measures: list[str] = Field(default_factory=list)
    hll_dialects: list[str] = Field(
        default_factory=lambda: [
            "bigquery_standard_sql",
            "snowflake",
            "redshift",
            "presto",
            "trino",
            "databricks",
            "spark3",
            "starburst",
            "athena",
        ]
    )


class WarehouseConfig(BaseModel):
    # BigQuery only: read partition/cluster metadata of the base table during enrich
    # (INFORMATION_SCHEMA via Looker SQL Runner; tiny metadata queries).
    metadata: bool = True
    # Override the LookML field mapped to the partition column (e.g. "events.event_date").
    partition_field: str | None = None
    # Total bytes probe/estimate may scan, priced by dry run before running.
    max_scan_gb: float = 1000.0
    # Size using only the latest N days of partitions; date-grain counts are scaled up.
    sizing_window_days: int | None = None
    # Suggest partition_keys/cluster_keys only when the table's estimated bytes per
    # partition (at the partition dimension's grain) reach this many GB. BigQuery
    # recommends clustering over partitioning for small partitions.
    partition_min_gb: float = 1.0
    # How many days late data can arrive; converted to increment_offset units of the
    # increment_key's grain (ceil(days / grain days)).
    late_arrival_days: int = 3
    # Explicit increment_offset override (in increment units); None = derive it.
    increment_offset: int | None = None
    # Assumed PDT rebuild frequency for build-cost math: hourly, daily, weekly, static.
    build_frequency: str = "daily"
    # Max free dry runs (BigQuery cost estimates) `estimate` makes for the cost model.
    max_dry_runs: int = 200


class Config(BaseModel):
    model: str | None = None
    explore: str | None = None
    out_dir: str = "./aggplan_out"
    looker: LookerConfig = Field(default_factory=LookerConfig)
    ingest: IngestConfig = Field(default_factory=IngestConfig)
    thresholds: Thresholds = Field(default_factory=Thresholds)
    analyze: AnalyzeConfig = Field(default_factory=AnalyzeConfig)
    warehouse: WarehouseConfig = Field(default_factory=WarehouseConfig)

    def work_dir(self) -> Path:
        if not self.model or not self.explore:
            raise ValueError("model and explore are required (flags or aggplan.yaml)")
        return Path(self.out_dir) / f"{self.model}__{self.explore}"


def load_config(path: str | None) -> Config:
    if path is None:
        default = Path("aggplan.yaml")
        if not default.exists():
            return Config()
        path = str(default)
    data = yaml.safe_load(Path(path).read_text()) or {}
    return Config.model_validate(data)
