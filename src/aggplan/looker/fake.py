"""In-memory fake LookerClient for tests and offline dry runs."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path

from aggplan.looker.cli import LookerCliError


@dataclass
class FakeLookerCli:
    explores: dict[tuple[str, str], dict] = field(default_factory=dict)
    models: dict[str, dict] = field(default_factory=dict)
    history_csv: str = ""
    sql_for_body: str = "SELECT 1 LIMIT 500"
    row_counts: list[int] = field(default_factory=list)
    calls: list[tuple] = field(default_factory=list)
    fail_session: bool = False
    # Optional: row count as a function of the sizing query body (fields/filters).
    count_fn: object = None
    # Optional: dry-run bytes for a SQL string; None -> cost_estimate unsupported.
    cost_fn: object = None
    # Optional: SQL Runner responses for non-COUNT SQL (e.g. INFORMATION_SCHEMA), by substring.
    sql_responses: dict = field(default_factory=dict)
    # Validate: current API workspace, whether switching to dev works, and canned
    # generated SQL (by saved query id, or as a function of an inline body).
    workspace: str = "production"
    dev_ok: bool = True
    saved_sql: dict = field(default_factory=dict)
    sql_fn: object = None
    # System Activity queries in JSON format (sources, triage): body -> list of rows.
    sa_json_fn: object = None
    _last_body: dict = field(default_factory=dict, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def version(self) -> str:
        return "looker-cli fake"

    def session(self) -> dict:
        self.calls.append(("session",))
        if self.fail_session:
            raise LookerCliError("401 Unauthorized", "auth")
        return {"workspace_id": self.workspace}

    def update_session(self, workspace_id: str) -> dict:
        self.calls.append(("update_session", workspace_id))
        if workspace_id == "production" or self.dev_ok:
            self.workspace = workspace_id
        return {"workspace_id": self.workspace}

    def query_sql(self, query_id: str) -> str:
        self.calls.append(("query_sql", str(query_id)))
        if str(query_id) not in self.saved_sql:
            raise LookerCliError("404 Not found", "not_found")
        sql = self.saved_sql[str(query_id)]
        return sql(self.workspace) if callable(sql) else sql

    def explore(self, model: str, explore: str) -> dict:
        self.calls.append(("explore", model, explore))
        try:
            return self.explores[(model, explore)]
        except KeyError as e:
            raise LookerCliError("404 Not found", "not_found") from e

    def lookml_model(self, model: str) -> dict:
        return self.models.get(model, {"name": model, "allowed_db_connection_names": []})

    def run_inline(self, body: dict, fmt: str = "json", out_path: Path | None = None) -> str:
        self.calls.append(("run_inline", body.get("model"), fmt))
        if body.get("model") == "system__activity":
            # Return everything in the first chunk served only (thread-safe).
            with self._lock:
                first = not any(c[0] == "history_served" for c in self.calls)
                self.calls.append(("history_served",))
            if fmt == "csv":
                text = self.history_csv if first else self.history_csv.splitlines()[0] + "\n"
            else:
                text = json.dumps(self.sa_json_fn(body) if self.sa_json_fn else [])
        elif fmt == "sql" and self.sql_fn is not None:
            text = self.sql_fn(body, self.workspace)
        elif fmt == "sql":
            self._last_body = body
            # Embed the body so run_sql can recover it even when SQL is batched.
            text = self.sql_for_body.replace(
                "SELECT 1", "SELECT 1 /*aggplan-body:" + json.dumps(body) + ":end*/", 1
            )
        else:
            text = "[]"
        if out_path is not None:
            Path(out_path).write_text(text)
            return ""
        return text

    def cost_estimate(self, connection: str, sql: str) -> dict:
        self.calls.append(("cost_estimate", sql))
        if self.cost_fn is None:
            raise LookerCliError("cost estimate not supported", "error")
        return {"cost": self.cost_fn(sql), "cost_unit": "bytes"}

    def run_sql(self, sql: str, model: str, fmt: str = "json") -> str:
        for needle, resp in self.sql_responses.items():
            if needle in sql:
                self.calls.append(("run_sql_meta", sql))
                return json.dumps(resp)
        self.calls.append(("run_sql", sql))
        if self.count_fn is not None:
            body = self._last_body
            if "/*aggplan-body:" in sql:
                body = json.loads(sql.split("/*aggplan-body:", 1)[1].split(":end*/", 1)[0])
            n = self.count_fn(body)
        else:
            n = self.row_counts.pop(0) if self.row_counts else 0
        return json.dumps([{"row_count": n}])
