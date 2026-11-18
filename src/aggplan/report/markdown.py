"""Human-readable Markdown report for the developer handoff."""

from __future__ import annotations

from aggplan.core.rules import RULE_TEXT
from aggplan.models import Plan


def _fmt_s(x: float) -> str:
    return f"{x:,.1f}s"


def _list(items: list[str]) -> str:
    return "<br>".join(f"`{i}`" for i in items) if items else "—"


def _tz_cell(t) -> str:
    # null = leave `timezone` unset (connection default, or no time fields).
    return f"`{t.timezone}`" if t.timezone else "unset"


def _conf(t) -> str:
    if t.match_confidence == "high":
        return "high"
    return "needs dev check (" + ", ".join(t.confidence_reasons) + ")"


def render_markdown(plan: Plan) -> str:
    s = plan.summary
    out: list[str] = []
    out.append(f"# Aggregate awareness plan: `{plan.model}/{plan.explore}`\n")
    if plan.window_days is not None:
        window = f"window {plan.window_days} days"
        if plan.window_start and plan.window_end:
            window += f" ({plan.window_start} → {plan.window_end}, end exclusive)"
    else:
        window = "window: from history file"
    out.append(
        f"Generated {plan.generated_at} · {window} · dialect "
        f"`{plan.dialect}` · schema v{plan.schema_version}\n"
    )
    out.append("## Summary\n")
    out.append("| Metric | Value |\n|---|---|")
    out.append(f"| Distinct queries | {s.queries:,} |")
    out.append(f"| Query shapes (eligible) | {s.shapes:,} |")
    out.append(f"| Total runs (incl. cache) | {s.total_runs:,} |")
    out.append(f"| DB runs / DB runtime | {s.db_runs:,} / {_fmt_s(s.db_runtime_s)} |")
    out.append(
        f"| Eligible DB runs / runtime | {s.eligible_db_runs:,} / "
        f"{_fmt_s(s.eligible_db_runtime_s)} |"
    )
    out.append(
        f"| **Covered by plan (strict)** | **{s.covered_db_runs:,} runs ({s.covered_db_runs_pct}%) · "
        f"{_fmt_s(s.covered_db_runtime_s)} ({s.covered_db_runtime_pct}%)** |"
    )
    out.append(
        f"| Covered (optimistic, if dev checks pass) | {s.optimistic_covered_db_runs:,} runs "
        f"({s.optimistic_covered_db_runs_pct}%) · {_fmt_s(s.optimistic_covered_db_runtime_s)} "
        f"({s.optimistic_covered_db_runtime_pct}%) |"
    )
    if plan.base_rows:
        out.append(f"| Base table rows | {plan.base_rows:,} |")
    if plan.row_cap_wide:
        out.append(f"| Wide-table row cap | {plan.row_cap_wide:,} |")
    out.append(f"| Recommended tables | {len(plan.aggregate_tables)} |\n")
    out.append(
        "> **Strict** coverage follows Looker's documented matching rules (same timezone; "
        "exact-match queries need identical dimensions, measures and filters) and leaves out "
        "tables that can't work with access filters. **Optimistic** also counts exact-match "
        "queries that use a subset of a table's measures or other values of unread "
        "parameters, plus access-filter tables: check those in Development Mode (SQL tab).\n"
    )
    if plan.timezone_distribution:
        out.append("### Query timezones (by DB runtime)\n")
        out.append("| Timezone | Queries | DB runs | DB runtime | Share |\n|---|---|---|---|---|")
        for z in plan.timezone_distribution:
            label = (
                "(connection default)"
                if not z.timezone
                else (
                    "`user_timezone` (per-user)"
                    if z.timezone == "user_timezone"
                    else f"`{z.timezone}`"
                )
            )
            out.append(
                f"| {label} | {z.queries:,} | {z.db_runs:,} | {_fmt_s(z.db_runtime_s)} | "
                f"{z.db_runtime_pct}% |"
            )
        out.append("")
    wh = plan.warehouse or {}
    if wh.get("supported"):
        pf = wh.get("partition_field") or {}
        gb = (wh.get("total_logical_bytes") or 0) / 1024**3
        out.append("## Warehouse partitioning (base table)\n")
        out.append("| Property | Value |\n|---|---|")
        out.append(
            f"| Partitioned by | `{wh.get('partition_by') or '—'}` "
            f"({wh.get('partition_granularity') or '—'}) |"
        )
        out.append(
            f"| Mapped LookML field | `{pf.get('group') or pf.get('field') or 'not exposed'}` |"
        )
        out.append(
            f"| Clustered by | {', '.join(f'`{c}`' for c in wh.get('cluster_columns') or []) or '—'} |"
        )
        out.append(f"| require_partition_filter | {wh.get('require_partition_filter')} |")
        out.append(
            f"| Partitions | {wh.get('partitions') or '—'} "
            f"({wh.get('first_partition') or '?'} → {wh.get('last_partition') or '?'}) |"
        )
        out.append(f"| Rows / size | {wh.get('total_rows') or 0:,} / {gb:,.1f} GB |\n")
        if wh.get("note"):
            out.append(f"> {wh['note']}\n")
    elif wh.get("note"):
        out.append(f"> Warehouse metadata: {wh['note']}\n")
    if plan.wide_exclusions:
        out.append(
            "> **Trimmed from wide tables** (too high-cardinality for the row cap): "
            + "; ".join(
                f"{d}: " + ", ".join(f"`{f}`" for f in fs) for d, fs in plan.wide_exclusions.items()
            )
            + "\n"
        )

    if plan.required_fields:
        out.append(
            "> **Required fields** (always_filter / access filters) are included in every "
            "table: " + ", ".join(f"`{f}`" for f in plan.required_fields) + "\n"
        )

    out.append("## Recommended aggregate tables\n")
    out.append(
        "| # | Name | Type | Domain | Grain | Timezone | Dims | Measures | Filters "
        "| Marginal DB runs | Marginal DB runtime | Est. rows | Reduction | Confidence |"
    )
    out.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for t in plan.aggregate_tables:
        out.append(
            f"| {t.priority} | `{t.name}` | {t.type} | {t.domain} | {t.time_grain or '—'} | "
            f"{_tz_cell(t)} | {len(t.dimensions)} | {len(t.measures)} | {len(t.filters)} | "
            f"{t.marginal_coverage.db_runs:,} | {_fmt_s(t.marginal_coverage.db_runtime_s)} | "
            f"{f'{t.est_rows:,}' if t.est_rows is not None else 'unknown'} ({t.est_rows_source}) | "
            f"{f'{t.reduction_factor:,.0f}x' if t.reduction_factor else '—'} | "
            f"{_conf(t)} |"
        )
    out.append("")
    for t in plan.aggregate_tables:
        out.append(f"### {t.priority}. `{t.name}` ({t.type})\n")
        out.append(
            f"Covers {t.coverage.shapes} shapes / {t.coverage.variants} filter variants · "
            f"{t.coverage.db_runs:,} DB runs · {_fmt_s(t.coverage.db_runtime_s)} DB runtime "
            f"(marginal: {t.marginal_coverage.db_runs:,} runs, "
            f"{_fmt_s(t.marginal_coverage.db_runtime_s)}; optimistic: "
            f"{t.superset_coverage.db_runs:,} runs, {_fmt_s(t.superset_coverage.db_runtime_s)})\n"
        )
        out.append(f"Match confidence: **{_conf(t)}**\n")
        out.append("**Dimensions**\n```\n" + ("\n".join(t.dimensions) or "(none)") + "\n```")
        out.append("**Measures**\n```\n" + "\n".join(t.measures) + "\n```")
        if t.filters:
            out.append(
                "**Filters (baked in)**\n```\n"
                + "\n".join(f'{k}: "{v}"' for k, v in t.filters.items())
                + "\n```"
            )
        m = t.materialization
        if m.increment_key or m.partition_keys or m.cluster_keys:
            lines = []
            if m.increment_key:
                lines.append(f'increment_key: "{m.increment_key}"')
                lines.append(f"increment_offset: {m.increment_offset}")
            if m.partition_keys:
                lines.append(
                    "partition_keys: [" + ", ".join(f'"{k}"' for k in m.partition_keys) + "]"
                )
            if m.cluster_keys:
                lines.append("cluster_keys: [" + ", ".join(f'"{k}"' for k in m.cluster_keys) + "]")
            out.append("**Suggested materialization**\n```\n" + "\n".join(lines) + "\n```")
        if t.notes:
            out.append("**Developer notes**\n" + "\n".join(f"- {n}" for n in t.notes))
        if t.example_query_ids:
            out.append("Example query ids: " + ", ".join(t.example_query_ids))
        out.append("")

    if plan.approx_opportunities:
        out.append("## Approximate count-distinct opportunities\n")
        for a in plan.approx_opportunities:
            out.append(f"- `{a.measure}` ({a.measure_type}): {a.message}")
        out.append("")

    if plan.uncovered_top_shapes:
        out.append("## Top uncovered shapes\n")
        out.append("| Dims | Measures | Filter fields | Class | DB runs | DB runtime | Why |")
        out.append("|---|---|---|---|---|---|---|")
        for u in plan.uncovered_top_shapes:
            out.append(
                f"| {_list(u.dimensions)} | {_list(u.measures)} | {_list(u.filter_fields)} | "
                f"{u.measure_class} | {u.db_runs:,} | {_fmt_s(u.db_runtime_s)} | {u.reason} |"
            )
        out.append("")

    if plan.nearest_misses:
        out.append("## Nearest misses (below min_runs_any)\n")
        out.append(
            f"Shapes with fewer than {plan.thresholds.get('min_runs_any', '?')} DB runs are not "
            "considered. Setting `min_runs_any` to the value shown would admit each one.\n"
        )
        out.append(
            "| Dims | Measures | Filter fields | Class | DB runs | DB runtime | min_runs_any |"
        )
        out.append("|---|---|---|---|---|---|---|")
        for n in plan.nearest_misses:
            out.append(
                f"| {_list(n.dimensions)} | {_list(n.measures)} | {_list(n.filter_fields)} | "
                f"{n.measure_class} | {n.db_runs:,} | {_fmt_s(n.db_runtime_s)} | "
                f"{n.min_runs_any_to_admit} |"
            )
        out.append("")

    if plan.excluded:
        out.append("## Excluded queries\n")
        out.append("| Reason | Queries | DB runs | DB runtime | Examples (query id) |")
        out.append("|---|---|---|---|---|")
        for e in plan.excluded:
            out.append(
                f"| {e.reason} | {e.queries:,} | {e.db_runs:,} | {_fmt_s(e.db_runtime_s)} | "
                f"{', '.join(e.examples)} |"
            )
        out.append("")

    out.append("## Developer checklist\n")
    out.append(
        "- [ ] Add each table as an `aggregate_table` in an explore refinement "
        f"(`explore: +{plan.explore} {{ ... }}`) using the dimensions, measures and filters above."
    )
    out.append("- [ ] Pick a `datagroup_trigger` (daily or faster for relative date filters).")
    out.append(
        "- [ ] Set each table's `timezone` as listed (leave it unset where the plan says "
        "connection default)."
    )
    out.append(
        "- [ ] Validate every `needs_dev_check` table in Development Mode before counting on "
        "its coverage."
    )
    out.append(
        "- [ ] On a dev branch, run a few example queries and check the SQL tab for the "
        "aggregate table comment (or why it was skipped)."
    )
    out.append("\n## Matching rules used\n")
    out.extend(f"- **{k}**: {v}" for k, v in RULE_TEXT.items())
    return "\n".join(out) + "\n"
