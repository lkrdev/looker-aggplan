"""Human-readable Markdown report for the developer handoff."""

from __future__ import annotations

from aggplan.core.rules import RULE_TEXT
from aggplan.models import Plan


def _fmt_s(x: float) -> str:
    return f"{x:,.1f}s"


def _fmt_b(n: float | None) -> str:
    """Bytes in binary units (GB = 1024^3), signed."""
    if n is None:
        return "—"
    sign = "-" if n < 0 else ""
    n = abs(float(n))
    for unit, div in (("TB", 1024**4), ("GB", 1024**3), ("MB", 1024**2), ("KB", 1024)):
        if n >= div:
            return f"{sign}{n / div:,.1f} {unit}"
    return f"{sign}{n:,.0f} B"


def _size_cell(t) -> str:
    c = t.cost
    if c and c.bytes_per_run_before is not None and c.bytes_per_run_after is not None:
        return f"{_fmt_b(c.bytes_per_run_before)} → {_fmt_b(c.bytes_per_run_after)}"
    return f"{t.reduction_factor:,.0f}x rows" if t.reduction_factor else "—"


def _list(items: list[str]) -> str:
    return "<br>".join(f"`{i}`" for i in items) if items else "—"


def _tz_cell(t) -> str:
    # null = leave `timezone` unset (connection default, or no time fields).
    return f"`{t.timezone}`" if t.timezone else "unset"


def _conf(t) -> str:
    if t.match_confidence == "high":
        return "high"
    return "needs dev check (" + ", ".join(t.confidence_reasons) + ")"


def render_triage(doc: dict) -> str:
    out = ["# aggplan triage: explores by DB runtime\n"]
    out.append(
        f"Window {doc['window_days']} days ({doc['window_start']} → {doc['window_end']}, end "
        f"exclusive)" + (f" · model `{doc['model']}`" if doc.get("model") else "") + " · "
        f"{doc['sa_queries']} System Activity queries, no warehouse queries\n"
    )
    out.append(
        "| # | Model | Explore | DB runtime | DB runs | Avg s / DB run | Total runs | Cache hit % "
        "| Users | Dashboards | Looks | Top dashboards (DB runtime) |"
    )
    out.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    na = "—"
    for e in doc["explores"]:
        tops = "<br>".join(
            f"{d['title'] or d['id']} ({_fmt_s(d['db_runtime_s'])})" for d in e["top_dashboards"]
        )
        out.append(
            f"| {e['rank']} | `{e['model']}` | `{e['explore']}` | {_fmt_s(e['db_runtime_s'])} | "
            f"{e['db_runs']:,} | {na if e['avg_db_runtime_s'] is None else e['avg_db_runtime_s']} "
            f"| {e['total_runs']:,} | {na if e['cache_hit_pct'] is None else e['cache_hit_pct']} | "
            f"{na if e['distinct_users'] is None else e['distinct_users']} | "
            f"{na if e['dashboards'] is None else e['dashboards']} | "
            f"{na if e['looks'] is None else e['looks']} | {tops or na} |"
        )
    if doc["explores"]:
        out.append("\n## Suggested next commands\n")
        out.append("```bash")
        out.extend(e["next_command"] for e in doc["explores"][:3])
        out.append("```")
    if doc.get("truncated"):
        out.append(
            f"\n> Row limit reached for: {', '.join(doc['truncated'])}; narrow with -m or --days."
        )
    return "\n".join(out) + "\n"


def _validation_md(v: dict) -> str:
    out = ["## Validation (generated SQL, no warehouse queries)\n"]
    out.append(
        f"Workspace: `{v.get('workspace')}` · {v.get('queries', 0)} queries checked · "
        f"{v.get('note', '')}\n"
    )
    out.append("| Table | Verdict | Queries (pass / fail / not found / other) | Reasons |")
    out.append("|---|---|---|---|")
    for t in v.get("tables", []):
        c = t.get("counts", {})
        reasons = "<br>".join(t.get("reasons", [])[:3]) or "—"
        out.append(
            f"| `{t['name']}` | **{t['verdict']}** | {c.get('PASS', 0)} / {c.get('FAIL', 0)} / "
            f"{c.get('NOT_FOUND', 0)} / {c.get('OTHER', 0)} | {reasons} |"
        )
    return "\n".join(out) + "\n"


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
    out.append(f"| Recommended tables | {len(plan.aggregate_tables)} |")
    cs = plan.cost_summary
    if cs and cs.supported:
        out.append(
            f"| Query bytes avoided / build bytes / net ({cs.window_days} days, "
            f"{cs.build_frequency} builds) | {_fmt_b(cs.query_bytes_avoided)} / "
            f"{_fmt_b(cs.build_bytes)} / **{_fmt_b(cs.net_bytes)}** |"
        )
    elif cs:
        out.append(f"| Cost model | {cs.note or 'not available'} |")
    out.append("")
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
        "| Marginal DB runs | Marginal DB runtime | Runs/day | Est. rows "
        "| Bytes/run → table (or rows vs base) | Confidence |"
    )
    out.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for t in plan.aggregate_tables:
        out.append(
            f"| {t.priority} | `{t.name}` | {t.type} | {t.domain} | {t.time_grain or '—'} | "
            f"{_tz_cell(t)} | {len(t.dimensions)} | {len(t.measures)} | {len(t.filters)} | "
            f"{t.marginal_coverage.db_runs:,} | {_fmt_s(t.marginal_coverage.db_runtime_s)} | "
            f"{'—' if t.runs_per_day is None else f'{t.runs_per_day:g}'}"
            f"{' ⚠ low' if t.low_usage else ''} | "
            f"{f'{t.est_rows:,}' if t.est_rows is not None else 'unknown'} ({t.est_rows_source}) | "
            f"{_size_cell(t)} | {_conf(t)} |"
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
        if t.why:
            out.append(f"**Why:** {t.why}\n")
        out.append(f"Match confidence: **{_conf(t)}**\n")
        if t.runs_per_day is not None or t.avg_db_runtime_s is not None:
            out.append(
                f"Usage: {'—' if t.runs_per_day is None else f'{t.runs_per_day:g}'} marginal DB "
                f"runs/day · avg {_fmt_s(t.avg_db_runtime_s or 0.0)} DB runtime per run\n"
            )
        if t.reduction_factor:
            out.append(
                f"Rows vs full base table (not a speed-up): {t.reduction_factor:,.0f}x fewer\n"
            )
        if t.cost:
            c = t.cost
            na = "—"
            rows = [
                (
                    "Bytes per run before → after",
                    (f"{_fmt_b(c.bytes_per_run_before)} → {_fmt_b(c.bytes_per_run_after)}"),
                ),
                (
                    "Query bytes avoided (window)",
                    (f"{_fmt_b(c.query_bytes_avoided)} ({c.priced_db_runs:,} priced DB runs)"),
                ),
                (
                    "Build bytes: full / incremental",
                    (f"{_fmt_b(c.build_bytes_full)} / {_fmt_b(c.build_bytes_incremental)}"),
                ),
                (
                    "Builds in window / build bytes",
                    (f"{c.builds_per_window or na} / {_fmt_b(c.build_bytes)}"),
                ),
                ("**Net bytes**", f"**{_fmt_b(c.net_bytes)}**"),
                (
                    "Runs per build / runs needed to pay back a build",
                    (
                        f"{na if c.runs_per_build is None else c.runs_per_build} / "
                        f"{na if c.payback_runs_per_build is None else c.payback_runs_per_build}"
                    ),
                ),
            ]
            lines = [f"| {k} | {v} |" for k, v in rows]
            out.append(
                "**Cost / benefit (dry runs)**\n\n| | |\n|---|---|\n"
                + "\n".join(lines)
                + (f"\n\n_{c.note}_" if c.note else "")
                + "\n"
            )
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

    if plan.aggregate_tables:
        out.append("## Coverage curve\n")
        out.append(
            "Cumulative strict coverage as tables are added in priority order. Flat steps "
            "mean diminishing returns.\n"
        )
        out.append(
            "| # | Table | Marginal DB runtime | Cumulative DB runtime % | Cumulative DB runs % "
            "| Runs/day |"
        )
        out.append("|---|---|---|---|---|---|")
        for t in plan.aggregate_tables:
            out.append(
                f"| {t.priority} | `{t.name}` | {_fmt_s(t.marginal_coverage.db_runtime_s)} | "
                f"{t.cumulative_db_runtime_pct}% | {t.cumulative_db_runs_pct}% | "
                f"{'—' if t.runs_per_day is None else f'{t.runs_per_day:g}'}"
                f"{' ⚠ low usage' if t.low_usage else ''} |"
            )
        out.append("")

    if plan.dashboards_affected:
        out.append("## Dashboards affected\n")
        out.append(
            "DB runs and runtime from each dashboard that the plan covers (strict, summed over "
            "the tables' marginal coverage, so nothing is counted twice).\n"
        )
        out.append("| Dashboard | Tables | Covered DB runs | Covered DB runtime |")
        out.append("|---|---|---|---|")
        for d in plan.dashboards_affected:
            out.append(
                f"| {d.title or d.id}" + ("" if "::" in d.id else f" (id {d.id})") + " | "
                f"{', '.join(f'`{n}`' for n in d.tables)} | "
                f"{d.covered_db_runs:,.1f} | {_fmt_s(d.covered_db_runtime_s)} |"
            )
        out.append("")
    elif plan.attribution_note:
        out.append(f"> {plan.attribution_note}\n")

    if plan.validation:
        out.append(_validation_md(plan.validation))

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
