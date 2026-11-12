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
    _last_body: dict = field(default_factory=dict, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def version(self) -> str:
        return "looker-cli fake"

    def session(self) -> dict:
        self.calls.append(("session",))
        if self.fail_session:
            raise LookerCliError("401 Unauthorized", "auth")
        return {"workspace_id": "production"}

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
                text = "[]"
        elif fmt == "sql":
            self._last_body = body
            text = self.sql_for_body
        else:
            text = "[]"
        if out_path is not None:
            Path(out_path).write_text(text)
            return ""
        return text

    def run_sql(self, sql: str, model: str, fmt: str = "json") -> str:
        self.calls.append(("run_sql", sql))
        if self.count_fn is not None:
            n = self.count_fn(self._last_body)
        else:
            n = self.row_counts.pop(0) if self.row_counts else 0
        return json.dumps([{"row_count": n}])
