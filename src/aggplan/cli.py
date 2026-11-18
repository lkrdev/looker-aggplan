"""aggplan CLI (typer)."""

from __future__ import annotations

import json
import shutil
import sys
from importlib import resources
from pathlib import Path
from typing import Annotated

import typer

from aggplan import __version__, pipeline
from aggplan.config import Config, load_config
from aggplan.core.estimate import SizingBudgetExceeded
from aggplan.looker.cli import LookerCli, LookerCliError
from aggplan.models import Plan

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Profile Looker explore query history and recommend aggregate table specs.",
)
skill_app = typer.Typer(help="Manage the bundled agent skill.")
app.add_typer(skill_app, name="skill")

EXIT_CONFIG, EXIT_LOOKER, EXIT_PERMISSION, EXIT_NO_SHAPES = 2, 3, 4, 5

ConfigOpt = Annotated[str | None, typer.Option("--config", "-c", help="aggplan.yaml path")]
ModelOpt = Annotated[str | None, typer.Option("--model", "-m", help="LookML model")]
ExploreOpt = Annotated[str | None, typer.Option("--explore", "-e", help="Explore name")]
ProfileOpt = Annotated[str | None, typer.Option("--profile", help="looker-cli profile")]
PortOpt = Annotated[str | None, typer.Option("--port", help="Looker API port (e.g. 443)")]
OutOpt = Annotated[str | None, typer.Option("--out-dir", help="Artifacts root")]
JsonOpt = Annotated[bool, typer.Option("--json", help="Machine-readable JSON on stdout")]
ScanOpt = Annotated[
    float | None,
    typer.Option(help="Max GB that sizing queries may scan (priced by dry run first)"),
]
WindowOpt = Annotated[
    int | None,
    typer.Option(help="Size on only the latest N days of partitions; scale date-grain counts"),
]
PriceOpt = Annotated[
    bool,
    typer.Option(
        "--price-only",
        help="Price the sizing queries by dry run and exit without running them",
    ),
]
NoWhOpt = Annotated[
    bool,
    typer.Option(
        "--no-warehouse-metadata",
        help="Skip BigQuery partition/cluster metadata (INFORMATION_SCHEMA via SQL Runner)",
    ),
]
FileOpt = Annotated[str | None, typer.Option("--from-file", help="Use a local file instead")]
FREQS = ("hourly", "daily", "weekly", "static")
FreqOpt = Annotated[
    str | None,
    typer.Option(
        "--build-frequency",
        help="Assumed aggregate-table rebuild frequency for build-cost math: "
        "hourly, daily, weekly or static",
    ),
]


def _freq(cfg: Config, freq: str | None, as_json: bool) -> None:
    if freq is None:
        return
    if freq not in FREQS:
        _fail(as_json, EXIT_CONFIG, f"unknown --build-frequency {freq!r}", f"Use one of {FREQS}.")
    cfg.warehouse.build_frequency = freq


def _log(msg: str) -> None:
    print(msg, file=sys.stderr)


def _wh(cfg: Config, max_scan_gb=None, window=None, no_wh=False) -> Config:
    if max_scan_gb is not None:
        cfg.warehouse.max_scan_gb = max_scan_gb
    if window is not None:
        cfg.warehouse.sizing_window_days = window
    if no_wh:
        cfg.warehouse.metadata = False
    return cfg


def _cfg(config, model, explore, profile, port, out_dir, **overrides) -> Config:
    cfg = load_config(config)
    if model:
        cfg.model = model
    if explore:
        cfg.explore = explore
    if profile:
        cfg.looker.profile = profile
    if port:
        cfg.looker.port = port
    if out_dir:
        cfg.out_dir = out_dir
    for k, v in overrides.items():
        if v is None:
            continue
        if k == "days":
            cfg.ingest.days = v
        elif k == "chunk_days":
            cfg.ingest.chunk_days = v
        else:
            setattr(cfg.thresholds, k, v)
    return cfg


def _client(cfg: Config) -> LookerCli:
    lc = cfg.looker
    return LookerCli(lc.profile, lc.port, lc.binary, lc.timeout, lc.token_file)


def _emit(as_json: bool, data: dict, human: str | None = None) -> None:
    if as_json:
        typer.echo(json.dumps(data, indent=2, default=str))
    else:
        typer.echo(human if human is not None else json.dumps(data, indent=2, default=str))


def _fail(as_json: bool, code: int, msg: str, fix: str = "", extra: dict | None = None) -> None:
    if as_json:
        typer.echo(json.dumps({"ok": False, "error": msg, "fix": fix, **(extra or {})}))
    else:
        _log(f"ERROR: {msg}" + (f"\nFix: {fix}" if fix else ""))
        if extra:
            _log(_no_shapes_human(extra))
    raise typer.Exit(code)


def _no_shapes_human(extra: dict) -> str:
    lines = []
    if extra.get("excluded"):
        lines.append("Top excluded reasons:")
        lines += [
            f"  {e['reason']}: {e['queries']} queries, {e['db_runs']} DB runs"
            for e in extra["excluded"]
        ]
    if extra.get("nearest_misses"):
        lines.append("Nearest misses (min_runs_any that would admit them):")
        lines += [
            f"  {n['min_runs_any_to_admit']}: {', '.join(n['dimensions'] + n['measures'])}"
            for n in extra["nearest_misses"]
        ]
    if extra.get("files"):
        lines.append("Partial report: " + ", ".join(extra["files"]))
    return "\n".join(lines)


def _guard(as_json: bool, fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except LookerCliError as e:
        code = EXIT_PERMISSION if e.kind == "permission" else EXIT_LOOKER
        fix = {
            "missing": "Install looker-cli and ensure it is on PATH.",
            "auth": "Re-authenticate: looker-cli profile add <name> ... (or pick --profile).",
            "permission": "The API user needs see_system_activity / explore / use_sql_runner.",
            "network": "Check host/port; Google Cloud core instances usually need --port 443.",
            "not_found": "Check --model/--explore names and model set access.",
        }.get(e.kind, "Re-run with LOG detail: see stderr above.")
        _fail(as_json, code, str(e), fix)
    except SizingBudgetExceeded as e:
        _fail(
            as_json,
            EXIT_CONFIG,
            str(e),
            "Raise the budget (--max-scan-gb), size on a recent window "
            "(--sizing-window-days N), or lower --max-queries. Progress so far is saved.",
        )
    except (ValueError, FileNotFoundError) as e:
        _fail(as_json, EXIT_CONFIG, str(e))


# ---- commands -----------------------------------------------------------------------
@app.command()
def version() -> None:
    """Print the aggplan version."""
    typer.echo(__version__)


@app.command()
def doctor(
    config: ConfigOpt = None,
    model: ModelOpt = None,
    explore: ExploreOpt = None,
    profile: ProfileOpt = None,
    port: PortOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Check looker-cli, auth, System Activity access and the target explore."""
    cfg = _cfg(config, model, explore, profile, port, None)
    checks = pipeline.doctor(_client(cfg), cfg)
    ok = all(c["ok"] for c in checks)
    human = "\n".join(
        f"[{'OK' if c['ok'] else 'FAIL'}] {c['check']}: {c['detail']}"
        + (f"\n       fix: {c['fix']}" if c["fix"] and not c["ok"] else "")
        for c in checks
    )
    _emit(as_json, {"ok": ok, "checks": checks}, human)
    if not ok:
        perm = any(c.get("kind") == "permission" for c in checks if not c["ok"])
        raise typer.Exit(EXIT_PERMISSION if perm else EXIT_LOOKER)


@app.command()
def ingest(
    config: ConfigOpt = None,
    model: ModelOpt = None,
    explore: ExploreOpt = None,
    profile: ProfileOpt = None,
    port: PortOpt = None,
    out_dir: OutOpt = None,
    from_file: FileOpt = None,
    days: Annotated[int | None, typer.Option(help="History window")] = None,
    chunk_days: Annotated[int | None, typer.Option(help="Days per API chunk")] = None,
    column_map: Annotated[
        list[str] | None, typer.Option(help="canonical=Header override, repeatable")
    ] = None,
    as_json: JsonOpt = False,
) -> None:
    """Load query history (System Activity via looker-cli, or --from-file CSV/JSON)."""
    cfg = _cfg(config, model, explore, profile, port, out_dir, days=days, chunk_days=chunk_days)
    for item in column_map or []:
        k, _, v = item.partition("=")
        cfg.ingest.column_map[k.strip()] = v.strip()
    _guard(as_json, cfg.work_dir)
    client = None if from_file else _client(cfg)
    info = _guard(as_json, pipeline.ingest, cfg, client, from_file, _log)
    _emit(
        as_json,
        {"ok": True, **info},
        f"Ingested {info['queries']:,} distinct queries · totals {info['totals']}",
    )


@app.command()
def enrich(
    config: ConfigOpt = None,
    model: ModelOpt = None,
    explore: ExploreOpt = None,
    profile: ProfileOpt = None,
    port: PortOpt = None,
    out_dir: OutOpt = None,
    from_file: FileOpt = None,
    probe_cardinality: Annotated[
        bool,
        typer.Option(
            help="Distinct-value count per candidate dimension (COUNT(*) over Looker's "
            "GROUP BY SQL via SQL Runner; runs warehouse queries)"
        ),
    ] = False,
    no_warehouse_metadata: NoWhOpt = False,
    max_scan_gb: ScanOpt = None,
    sizing_window_days: WindowOpt = None,
    price_only: PriceOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """Fetch explore metadata (lookml_model_explore), BigQuery partition metadata, and
    optionally probe cardinality."""
    cfg = _cfg(config, model, explore, profile, port, out_dir)
    _wh(cfg, max_scan_gb, sizing_window_days, no_warehouse_metadata)
    _guard(as_json, cfg.work_dir)
    client = None if (from_file and not probe_cardinality) else _client(cfg)
    info = _guard(
        as_json,
        pipeline.enrich,
        cfg,
        client,
        from_file,
        probe_cardinality,
        _log,
        price_only=price_only,
    )
    _emit(as_json, {"ok": True, **info})


@app.command()
def analyze(
    config: ConfigOpt = None,
    model: ModelOpt = None,
    explore: ExploreOpt = None,
    out_dir: OutOpt = None,
    min_runs_any: Annotated[int | None, typer.Option()] = None,
    max_time_grain: Annotated[str | None, typer.Option()] = None,
    as_json: JsonOpt = False,
) -> None:
    """Group queries into shapes, classify measures, assign domains."""
    cfg = _cfg(
        config,
        model,
        explore,
        None,
        None,
        out_dir,
        min_runs_any=min_runs_any,
        max_time_grain=max_time_grain,
    )
    info = _guard(as_json, pipeline.analyze, cfg)
    if info["shapes"] == 0:
        _fail(
            as_json,
            EXIT_NO_SHAPES,
            "No eligible query shapes found.",
            "Lower --min-runs-any, widen --days, or check excluded reasons.",
            pipeline.no_shapes_details(cfg),
        )
    _emit(as_json, {"ok": True, **info})


def _propose_overrides(**kw):
    return {k: v for k, v in kw.items() if v is not None}


@app.command()
def propose(
    config: ConfigOpt = None,
    model: ModelOpt = None,
    explore: ExploreOpt = None,
    out_dir: OutOpt = None,
    min_runs_scoped: Annotated[int | None, typer.Option()] = None,
    max_tables: Annotated[int | None, typer.Option()] = None,
    max_dims_wide: Annotated[int | None, typer.Option()] = None,
    max_rows_wide: Annotated[int | None, typer.Option()] = None,
    target_coverage: Annotated[float | None, typer.Option()] = None,
    build_frequency: FreqOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Build wide + scoped aggregate table candidates and write agg_plan.json."""
    cfg = _cfg(
        config,
        model,
        explore,
        None,
        None,
        out_dir,
        **_propose_overrides(
            min_runs_scoped=min_runs_scoped,
            max_tables=max_tables,
            max_dims_wide=max_dims_wide,
            max_rows_wide=max_rows_wide,
            target_coverage=target_coverage,
        ),
    )
    _freq(cfg, build_frequency, as_json)
    plan = _guard(as_json, pipeline.propose, cfg)
    _emit(as_json, _plan_summary(plan, cfg), _plan_human(plan))


@app.command()
def estimate(
    config: ConfigOpt = None,
    model: ModelOpt = None,
    explore: ExploreOpt = None,
    profile: ProfileOpt = None,
    port: PortOpt = None,
    out_dir: OutOpt = None,
    max_candidates: Annotated[int | None, typer.Option()] = None,
    max_queries: Annotated[
        int, typer.Option(help="Warehouse COUNT query budget (sizing, trim and grow)")
    ] = 60,
    max_scan_gb: ScanOpt = None,
    sizing_window_days: WindowOpt = None,
    price_only: PriceOpt = False,
    build_frequency: FreqOpt = None,
    yes: Annotated[bool, typer.Option("--yes", help="Confirm running DB queries")] = False,
    as_json: JsonOpt = False,
) -> None:
    """Real row counts per table via SQL Runner (runs warehouse queries), then re-propose.
    Each batch is priced by dry run first and stops if it would exceed --max-scan-gb."""
    if not yes and not price_only:
        _fail(
            as_json,
            EXIT_CONFIG,
            "estimate runs COUNT(*) queries on the warehouse.",
            "Re-run with --yes once the user has agreed.",
        )
    cfg = _cfg(config, model, explore, profile, port, out_dir)
    _wh(cfg, max_scan_gb, sizing_window_days)
    _freq(cfg, build_frequency, as_json)
    info = _guard(
        as_json,
        pipeline.estimate,
        cfg,
        _client(cfg),
        max_candidates,
        _log,
        max_queries=max_queries,
        price_only=price_only,
    )
    if info.get("price_only"):
        _emit(
            as_json,
            {"ok": True, **info},
            f"Would run {info['queries']} warehouse queries, ~{info['planned_gb']} GB "
            f"(dry run; {info['note']}).",
        )
        return
    plan = _guard(as_json, pipeline.propose, cfg)
    _emit(as_json, {"ok": True, **info, **_plan_summary(plan, cfg)}, _plan_human(plan))


@app.command()
def report(
    config: ConfigOpt = None,
    model: ModelOpt = None,
    explore: ExploreOpt = None,
    out_dir: OutOpt = None,
    formats: Annotated[str, typer.Option(help="Comma list: json,md,csv")] = "json,md,csv",
    as_json: JsonOpt = False,
) -> None:
    """Write agg_plan.md / agg_plan.csv from agg_plan.json."""
    cfg = _cfg(config, model, explore, None, None, out_dir)
    info = _guard(as_json, pipeline.report, cfg, [f.strip() for f in formats.split(",")])
    _emit(as_json, {"ok": True, **info}, "\n".join(info["written"]))


@app.command()
def run(
    config: ConfigOpt = None,
    model: ModelOpt = None,
    explore: ExploreOpt = None,
    profile: ProfileOpt = None,
    port: PortOpt = None,
    out_dir: OutOpt = None,
    history_file: Annotated[str | None, typer.Option(help="History CSV/JSON")] = None,
    explore_file: Annotated[str | None, typer.Option(help="Explore metadata JSON")] = None,
    days: Annotated[int | None, typer.Option()] = None,
    refresh: Annotated[
        bool, typer.Option("--refresh", help="Re-fetch history/metadata even if cached")
    ] = False,
    min_runs_scoped: Annotated[int | None, typer.Option()] = None,
    max_tables: Annotated[int | None, typer.Option()] = None,
    target_coverage: Annotated[float | None, typer.Option()] = None,
    no_warehouse_metadata: NoWhOpt = False,
    as_json: JsonOpt = False,
) -> None:
    """ingest -> enrich -> analyze -> propose -> report (cached ingest/enrich unless --refresh)."""
    cfg = _cfg(
        config,
        model,
        explore,
        profile,
        port,
        out_dir,
        days=days,
        **_propose_overrides(
            min_runs_scoped=min_runs_scoped, max_tables=max_tables, target_coverage=target_coverage
        ),
    )
    _wh(cfg, no_wh=no_warehouse_metadata)
    work = _guard(as_json, cfg.work_dir)
    art = pipeline.Artifacts(work)
    # A cached API ingest for a different --days window would silently mislabel
    # the plan: re-fetch it.
    stale = None if (history_file or refresh) else pipeline.cached_window_mismatch(cfg)
    if stale:
        _log(f"{stale}; re-fetching history")
    need_api = (not history_file and (refresh or stale or not art.queries.exists())) or (
        not explore_file and (refresh or not art.explore_meta.exists())
    )
    client = _client(cfg) if need_api else None
    if history_file or refresh or stale or not art.queries.exists():
        _guard(as_json, pipeline.ingest, cfg, client, history_file, _log)
    else:
        _log(f"using cached {art.queries} (pass --refresh to re-fetch)")
    if explore_file or refresh or not art.explore_meta.exists():
        _guard(as_json, pipeline.enrich, cfg, client, explore_file, False, _log)
    a = _guard(as_json, pipeline.analyze, cfg)
    if a["shapes"] == 0:
        # Still write the report (summary, excluded reasons, nearest misses).
        _guard(as_json, pipeline.propose, cfg)
        rep = pipeline.report(cfg, ["json", "md", "csv"])
        _fail(
            as_json,
            EXIT_NO_SHAPES,
            "No eligible query shapes found.",
            "Lower min_runs_any (see nearest_misses), widen --days, or inspect excluded "
            "reasons in agg_plan.md.",
            {
                "plan": str(cfg.work_dir() / "agg_plan.json"),
                "files": rep["written"],
                **pipeline.no_shapes_details(cfg),
            },
        )
    plan = _guard(as_json, pipeline.propose, cfg)
    rep = pipeline.report(cfg, ["json", "md", "csv"])
    _emit(
        as_json,
        {**_plan_summary(plan, cfg), "analyze": a, "files": rep["written"]},
        _plan_human(plan) + "\n\nFiles:\n" + "\n".join(rep["written"]),
    )


@app.command()
def triage(
    config: ConfigOpt = None,
    model: ModelOpt = None,
    profile: ProfileOpt = None,
    port: PortOpt = None,
    out_dir: OutOpt = None,
    days: Annotated[int, typer.Option(help="History window in days")] = 30,
    top: Annotated[int, typer.Option(help="Explores to list")] = 20,
    include_system_activity: Annotated[
        bool,
        typer.Option(
            "--include-system-activity",
            help="Also rank the system__activity model (excluded by default)",
        ),
    ] = False,
    as_json: JsonOpt = False,
) -> None:
    """Rank explores by DB runtime (System Activity only) to pick what to plan."""
    cfg = load_config(config)
    if profile:
        cfg.looker.profile = profile
    if port:
        cfg.looker.port = port
    if out_dir:
        cfg.out_dir = out_dir
    info = _guard(
        as_json,
        pipeline.triage,
        cfg,
        _client(cfg),
        days,
        top,
        model,
        _log,
        include_system_activity,
    )
    lines = [
        f"{e['rank']:>2}. {e['model']}/{e['explore']}: {e['db_runtime_s']:,.0f}s DB runtime, "
        f"{e['db_runs']:,} DB runs, cache {e['cache_hit_pct']}%"
        for e in info["explores"]
    ]
    if info["explores"]:
        lines += ["", "Next:"] + [f"  {e['next_command']}" for e in info["explores"][:3]]
    _emit(as_json, {"ok": True, **info}, "\n".join(lines) or "No queries in the window.")


@app.command()
def validate(
    config: ConfigOpt = None,
    model: ModelOpt = None,
    explore: ExploreOpt = None,
    profile: ProfileOpt = None,
    port: PortOpt = None,
    out_dir: OutOpt = None,
    dev: Annotated[
        bool,
        typer.Option(
            "--dev/--production",
            help="Generate SQL in the dev workspace (reuses the token via --token-file) or "
            "against production LookML",
        ),
    ] = True,
    per_table: Annotated[
        int, typer.Option(help="Example + representative queries checked per table (each)")
    ] = 3,
    as_json: JsonOpt = False,
) -> None:
    """Check that Looker picks each planned table: generates SQL only (no warehouse
    queries) and reads its aggregate-awareness comments. Writes validate.json and a
    Validation section in agg_plan.md."""
    cfg = _cfg(config, model, explore, profile, port, out_dir)
    if dev:
        # The session workspace only sticks if every looker-cli call reuses one token.
        cfg.looker.token_file = True
    info = _guard(as_json, pipeline.validate, cfg, _client(cfg), dev, per_table, _log)
    human = "\n".join(
        [f"workspace={info['workspace']} queries={info['queries']} (no warehouse queries)"]
        + [f"  {t['verdict']:<9} {t['name']} {t['counts']}" for t in info["tables"]]
        + ([f"note: {info['note']}"] if info.get("note") else [])
    )
    _emit(as_json, {"ok": True, **info}, human)


@app.command()
def schema() -> None:
    """Print the JSON Schema of agg_plan.json."""
    typer.echo(json.dumps(Plan.model_json_schema(), indent=2))


@skill_app.command("install")
def skill_install(
    dest: Annotated[
        str,
        typer.Option(
            help="Your agent's skills directory (the skill is copied into "
            "<dest>/looker-aggregate-awareness).",
        ),
    ] = "./skills",
    force: Annotated[bool, typer.Option()] = False,
) -> None:
    """Copy the looker-aggregate-awareness skill bundle into an agent skills directory."""
    src = resources.files("aggplan") / "skills" / "looker-aggregate-awareness"
    target = Path(dest).expanduser() / "looker-aggregate-awareness"
    if target.exists() and not force:
        _log(f"{target} exists; pass --force to overwrite")
        raise typer.Exit(EXIT_CONFIG)
    if target.exists():
        shutil.rmtree(target)
    with resources.as_file(src) as p:
        shutil.copytree(p, target)
    typer.echo(str(target))


# ---- helpers ------------------------------------------------------------------------
def _plan_summary(plan: Plan, cfg: Config) -> dict:
    return {
        "ok": True,
        "plan": str(cfg.work_dir() / "agg_plan.json"),
        "summary": plan.summary.model_dump(),
        "tables": [
            {
                "priority": t.priority,
                "name": t.name,
                "type": t.type,
                "dims": len(t.dimensions),
                "measures": len(t.measures),
                "filters": t.filters,
                "marginal_db_runs": t.marginal_coverage.db_runs,
                "marginal_db_runtime_s": round(t.marginal_coverage.db_runtime_s, 2),
                "est_rows": t.est_rows,
                "runs_per_day": t.runs_per_day,
                "low_usage": t.low_usage,
                "net_bytes": t.cost.net_bytes if t.cost else None,
                "timezone": t.timezone,
                "match_confidence": t.match_confidence,
                "confidence_reasons": t.confidence_reasons,
            }
            for t in plan.aggregate_tables
        ],
        "cost_summary": plan.cost_summary.model_dump() if plan.cost_summary else None,
        "approx_opportunities": len(plan.approx_opportunities),
        "uncovered_top_shapes": len(plan.uncovered_top_shapes),
    }


def _plan_human(plan: Plan) -> str:
    s = plan.summary
    lines = [
        (
            f"{plan.model}/{plan.explore}: {len(plan.aggregate_tables)} tables cover "
            f"{s.covered_db_runs_pct}% of DB runs, {s.covered_db_runtime_pct}% of DB runtime "
            f"(strict; optimistic {s.optimistic_covered_db_runtime_pct}%)"
        ),
    ]
    for t in plan.aggregate_tables:
        lines.append(
            f"  {t.priority:>2}. {t.name} [{t.type}] dims={len(t.dimensions)} "
            f"measures={len(t.measures)} filters={len(t.filters)} "
            f"+{t.marginal_coverage.db_runs} runs"
            + (f" tz={t.timezone}" if t.timezone else "")
            + (f" [{', '.join(t.confidence_reasons)}]" if t.confidence_reasons else "")
        )
    return "\n".join(lines)


if __name__ == "__main__":
    app()
