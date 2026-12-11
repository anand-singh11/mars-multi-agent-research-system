"""Persistence for run traces and scoped cross-run research memory."""

import hashlib
import json
import os
from datetime import UTC, datetime

from sqlalchemy import (
    Column,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    select,
)
from sqlalchemy.engine import Engine


def _normalize_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


class ResearchStore:
    """Store run history and memory records in SQLite or managed PostgreSQL."""

    def __init__(self, database_url: str | None = None):
        configured_url = database_url or os.environ.get("DATABASE_URL")
        self.is_remote = bool(configured_url and configured_url.startswith(
            ("postgres://", "postgresql://", "postgresql+psycopg://")
        ))
        url = _normalize_database_url(configured_url) if configured_url else (
            "sqlite:///mars_research.db"
        )
        engine_options = {"pool_pre_ping": True}
        if url.startswith("sqlite:"):
            engine_options["connect_args"] = {"check_same_thread": False}
        self.engine: Engine = create_engine(url, **engine_options)

        metadata = MetaData()
        self.runs = Table(
            "mars_runs",
            metadata,
            Column("run_id", String(36), primary_key=True),
            Column("scope_id", String(64), nullable=False, index=True),
            Column("task", Text, nullable=False),
            Column("status", String(24), nullable=False),
            Column("report", Text, nullable=False),
            Column("sources_json", Text, nullable=False),
            Column("trace_json", Text, nullable=False),
            Column("created_at", String(32), nullable=False),
        )
        metadata.create_all(self.engine)

    @staticmethod
    def scope_id(scope: str) -> str:
        return hashlib.sha256(scope.encode("utf-8")).hexdigest()

    def save_run(
        self,
        *,
        run_id: str,
        scope: str,
        task: str,
        status: str,
        report: str,
        sources: list[dict],
        trace: dict,
    ) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                self.runs.insert().values(
                    run_id=run_id,
                    scope_id=self.scope_id(scope),
                    task=task,
                    status=status,
                    report=report,
                    sources_json=json.dumps(sources),
                    trace_json=json.dumps(trace),
                    created_at=datetime.now(UTC).isoformat(),
                )
            )

    def recent_memory(self, scope: str, limit: int = 2) -> list[dict]:
        statement = (
            select(self.runs.c.task, self.runs.c.report, self.runs.c.sources_json)
            .where(
                self.runs.c.scope_id == self.scope_id(scope),
                self.runs.c.status == "completed",
                self.runs.c.report != "",
            )
            .order_by(self.runs.c.created_at.desc())
            .limit(min(max(limit, 1), 5))
        )
        with self.engine.connect() as connection:
            rows = connection.execute(statement).mappings().all()
        return [
            {
                "task": row["task"],
                "report": row["report"][:2000],
                "sources": json.loads(row["sources_json"]),
            }
            for row in rows
        ]

    def close(self) -> None:
        self.engine.dispose()
