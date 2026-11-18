"""Thin subprocess adapter around looker-cli. The ONLY module that talks to Looker."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


class LookerCliError(RuntimeError):
    def __init__(self, msg: str, kind: str = "error", stderr: str = ""):
        super().__init__(msg)
        self.kind = kind  # "missing" | "auth" | "permission" | "network" | "not_found" | "error"
        self.stderr = stderr


class LookerClient(Protocol):
    def version(self) -> str: ...
    def session(self) -> dict: ...
    def explore(self, model: str, explore: str) -> dict: ...
    def lookml_model(self, model: str) -> dict: ...
    def cost_estimate(self, connection: str, sql: str) -> dict: ...
    def run_inline(self, body: dict, fmt: str = "json", out_path: Path | None = None) -> str: ...
    def run_sql(self, sql: str, model: str, fmt: str = "json") -> str: ...
    def update_session(self, workspace_id: str) -> dict: ...
    def query_sql(self, query_id: str) -> str: ...


def _classify(stderr: str) -> str:
    s = stderr.lower()
    if "401" in s or "unauthorized" in s or "invalid token" in s:
        return "auth"
    if "403" in s or "forbidden" in s or "permission" in s:
        return "permission"
    if "404" in s or "not found" in s:
        return "not_found"
    if "timed out" in s or "timeout" in s or "connection refused" in s or "no such host" in s:
        return "network"
    return "error"


@dataclass
class LookerCli:
    profile: str | None = None
    port: str | None = None
    binary: str = "looker-cli"
    timeout: int = 120
    token_file: bool = False
    extra_args: list[str] = field(default_factory=list)

    def _base(self) -> list[str]:
        if shutil.which(self.binary) is None:
            raise LookerCliError(f"'{self.binary}' not found on PATH", kind="missing")
        args = [self.binary, "--timeout", str(self.timeout)]
        if self.profile:
            args += ["--profile", self.profile]
        if self.port:
            args += ["--port", str(self.port)]
        if self.token_file:
            args += ["--token-file"]
        return args + list(self.extra_args)

    def _run(self, args: list[str], stdout_path: Path | None = None) -> str:
        cmd = self._base() + args
        try:
            if stdout_path is not None:
                with open(stdout_path, "wb") as fh:
                    proc = subprocess.run(
                        cmd,
                        stdout=fh,
                        stderr=subprocess.PIPE,
                        timeout=self.timeout + 30,
                        check=False,
                    )
                out = ""
            else:
                proc = subprocess.run(
                    cmd, capture_output=True, timeout=self.timeout + 30, check=False
                )
                out = proc.stdout.decode("utf-8", errors="replace")
        except subprocess.TimeoutExpired as e:
            raise LookerCliError(f"looker-cli timed out: {' '.join(args[:4])}", "network") from e
        err = proc.stderr.decode("utf-8", errors="replace")
        # looker-cli sometimes prints errors on stdout with exit 0 ("Error: ...").
        head = out.lstrip()[:200]
        if proc.returncode != 0 or head.startswith("Error:"):
            text = (err + "\n" + out).strip()
            raise LookerCliError(
                f"looker-cli {' '.join(args[:4])} failed: {text.splitlines()[0] if text else ''}",
                _classify(text),
                text,
            )
        return out

    def _json(self, args: list[str]) -> Any:
        return json.loads(self._run(args))

    # ---- API surface -------------------------------------------------------------
    def version(self) -> str:
        return self._run(["version"]).strip()

    def session(self) -> dict:
        return self._json(["api", "session", "session"])

    def explore(self, model: str, explore: str) -> dict:
        return self._json(["api", "lookmlmodel", "lookml_model_explore", model, explore])

    def lookml_model(self, model: str) -> dict:
        return self._json(["api", "lookmlmodel", "lookml_model", model])

    def update_session(self, workspace_id: str) -> dict:
        """Switch the API session's workspace ("dev" or "production"). Only persists
        across looker-cli calls when the token is reused (`--token-file`)."""
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump({"workspace_id": workspace_id}, fh)
            body_path = fh.name
        try:
            return self._json(["api", "session", "update_session", body_path])
        finally:
            Path(body_path).unlink(missing_ok=True)

    def query_sql(self, query_id: str) -> str:
        """Looker-generated SQL of a saved query (result format `sql`: nothing runs)."""
        return self._run(["api", "query", "run_query", str(query_id), "sql"])

    def run_inline(self, body: dict, fmt: str = "json", out_path: Path | None = None) -> str:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(body, fh)
            body_path = fh.name
        try:
            return self._run(["api", "query", "run_inline_query", fmt, body_path], out_path)
        finally:
            Path(body_path).unlink(missing_ok=True)

    def cost_estimate(self, connection: str, sql: str) -> dict:
        """Dry-run price of a SQL statement (BigQuery: bytes processed). No data scanned."""
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump({"sql": sql}, fh)
            body_path = fh.name
        try:
            return self._json(
                ["api", "metadata", "connection_cost_estimate", connection, body_path]
            )
        finally:
            Path(body_path).unlink(missing_ok=True)

    def run_sql(self, sql: str, model: str, fmt: str = "json") -> str:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump({"model_name": model, "sql": sql}, fh)
            body_path = fh.name
        try:
            created = self._json(["api", "query", "create_sql_query", body_path])
        finally:
            Path(body_path).unlink(missing_ok=True)
        return self._run(["api", "query", "run_sql_query", created["slug"], fmt])
