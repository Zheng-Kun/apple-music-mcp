from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from platformdirs import user_data_path

from apple_music_mcp.errors import AppleMusicMcpError, NotFoundError


def utc_now() -> datetime:
    return datetime.now(UTC)


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _load(value: str | None, default: Any) -> Any:
    return json.loads(value) if value else default


class AuditStore:
    """Persistent plan and change journal stored with owner-only permissions."""

    def __init__(
        self,
        path: Path | None = None,
        *,
        retention_days: int = 30,
        max_changes: int = 500,
    ) -> None:
        self.path: Path = path or Path(user_data_path("apple-music-mcp")) / "state.sqlite3"
        self.retention_days = retention_days
        self.max_changes = max_changes
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._initialize()

    @contextmanager
    def _connection(self) -> Generator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;
                CREATE TABLE IF NOT EXISTS plans (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    token_hash TEXT NOT NULL,
                    irreversible_hash TEXT,
                    fingerprint TEXT NOT NULL,
                    operations_json TEXT NOT NULL,
                    before_json TEXT NOT NULL,
                    summary_json TEXT NOT NULL,
                    warnings_json TEXT NOT NULL,
                    error_json TEXT
                );
                CREATE TABLE IF NOT EXISTS changes (
                    id TEXT PRIMARY KEY,
                    plan_id TEXT NOT NULL,
                    applied_at TEXT NOT NULL,
                    operations_json TEXT NOT NULL,
                    before_json TEXT NOT NULL,
                    after_json TEXT NOT NULL,
                    results_json TEXT NOT NULL,
                    inverse_json TEXT NOT NULL,
                    warnings_json TEXT NOT NULL,
                    reversible INTEGER NOT NULL,
                    undone_by TEXT,
                    FOREIGN KEY(plan_id) REFERENCES plans(id)
                );
                CREATE INDEX IF NOT EXISTS changes_applied_at_idx ON changes(applied_at DESC);
                """
            )
        os.chmod(self.path, 0o600)
        self.prune()

    def create_plan(self, record: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO plans (
                    id, created_at, expires_at, status, token_hash, irreversible_hash,
                    fingerprint, operations_json, before_json, summary_json, warnings_json
                ) VALUES (?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["id"],
                    record["created_at"],
                    record["expires_at"],
                    record["token_hash"],
                    record.get("irreversible_hash"),
                    record["fingerprint"],
                    _dump(record["operations"]),
                    _dump(record["before"]),
                    _dump(record["summary"]),
                    _dump(record.get("warnings", [])),
                ),
            )

    def get_plan(self, plan_id: str) -> dict[str, Any]:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
        if row is None:
            raise NotFoundError("change plan", plan_id)
        return {
            "id": row["id"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "status": row["status"],
            "token_hash": row["token_hash"],
            "irreversible_hash": row["irreversible_hash"],
            "fingerprint": row["fingerprint"],
            "operations": _load(row["operations_json"], []),
            "before": _load(row["before_json"], {}),
            "summary": _load(row["summary_json"], {}),
            "warnings": _load(row["warnings_json"], []),
            "error": _load(row["error_json"], None),
        }

    def public_plan(self, plan_id: str) -> dict[str, Any]:
        plan = self.get_plan(plan_id)
        for field in ("token_hash", "irreversible_hash", "fingerprint", "before"):
            plan.pop(field, None)
        return plan

    def set_plan_status(
        self, plan_id: str, status: str, error: dict[str, Any] | None = None
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                "UPDATE plans SET status = ?, error_json = ? WHERE id = ?",
                (status, _dump(error) if error else None, plan_id),
            )

    def record_change(self, record: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO changes (
                    id, plan_id, applied_at, operations_json, before_json, after_json,
                    results_json, inverse_json, warnings_json, reversible
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["id"],
                    record["plan_id"],
                    record["applied_at"],
                    _dump(record["operations"]),
                    _dump(record["before"]),
                    _dump(record.get("after", {})),
                    _dump(record["results"]),
                    _dump(record.get("inverse_operations", [])),
                    _dump(record.get("warnings", [])),
                    int(bool(record.get("reversible"))),
                ),
            )
            connection.execute(
                "UPDATE plans SET status = 'applied' WHERE id = ?", (record["plan_id"],)
            )
        self.prune()

    def get_change(self, change_id: str) -> dict[str, Any]:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM changes WHERE id = ?", (change_id,)).fetchone()
        if row is None:
            raise NotFoundError("change", change_id)
        return self._change_row(row)

    def list_changes(self, *, limit: int, offset: int) -> dict[str, Any]:
        with self._connection() as connection:
            total = int(connection.execute("SELECT COUNT(*) FROM changes").fetchone()[0])
            rows = connection.execute(
                "SELECT * FROM changes ORDER BY applied_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return {"items": [self._change_row(row) for row in rows], "total": total}

    def _change_row(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "plan_id": row["plan_id"],
            "applied_at": row["applied_at"],
            "operations": _load(row["operations_json"], []),
            "before": _load(row["before_json"], {}),
            "after": _load(row["after_json"], {}),
            "results": _load(row["results_json"], []),
            "inverse_operations": _load(row["inverse_json"], []),
            "warnings": _load(row["warnings_json"], []),
            "reversible": bool(row["reversible"]),
            "undone_by": row["undone_by"],
        }

    def find_archive_snapshot(self, playlist_id: str) -> dict[str, Any]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT before_json, operations_json FROM changes ORDER BY applied_at DESC"
            ).fetchall()
        for row in rows:
            operations = _load(row["operations_json"], [])
            if any(
                op.get("type") in {"playlist.archive", "playlist.rebuild"}
                and op.get("playlist_id") == playlist_id
                for op in operations
            ):
                before = _load(row["before_json"], {})
                snapshot = before.get("playlists", {}).get(playlist_id)
                if snapshot:
                    return snapshot
        raise AppleMusicMcpError(
            "RESTORE_SNAPSHOT_NOT_FOUND",
            "No restorable archive history was found for this playlist",
            details={"playlist_id": playlist_id},
        )

    def mark_undone(self, original_change_id: str, undo_change_id: str) -> None:
        with self._connection() as connection:
            connection.execute(
                "UPDATE changes SET undone_by = ? WHERE id = ?",
                (undo_change_id, original_change_id),
            )

    def prune(self) -> None:
        cutoff = (utc_now() - timedelta(days=self.retention_days)).isoformat()
        with self._connection() as connection:
            connection.execute("DELETE FROM changes WHERE applied_at < ?", (cutoff,))
            connection.execute(
                """
                DELETE FROM changes WHERE id IN (
                    SELECT id FROM changes ORDER BY applied_at DESC LIMIT -1 OFFSET ?
                )
                """,
                (self.max_changes,),
            )
            connection.execute(
                """
                DELETE FROM plans
                WHERE status != 'pending' AND created_at < ?
                  AND id NOT IN (SELECT plan_id FROM changes)
                """,
                (cutoff,),
            )
