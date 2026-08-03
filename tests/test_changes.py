from __future__ import annotations

import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import FakeRepository

from apple_music_mcp.audit import AuditStore
from apple_music_mcp.changes import ChangeService
from apple_music_mcp.errors import AppleMusicMcpError, StalePlanError, ValidationError


def test_plan_apply_and_undo(fake_repository: FakeRepository, audit_store: AuditStore) -> None:
    service = ChangeService(fake_repository, audit_store)
    planned = service.create_plan(
        [
            {
                "type": "playlist.add_tracks",
                "playlist_id": "USER1",
                "track_ids": ["TRACK2"],
                "skip_existing": True,
            }
        ]
    )
    assert planned["plan"]["status"] == "pending"
    applied = service.apply_plan(planned["plan"]["id"], planned["approval_token"])
    assert fake_repository.playlists["USER1"]["track_ids"] == ["TRACK1", "TRACK2"]
    assert applied["reversible"] is True

    undo = service.plan_undo(applied["change_id"])
    service.apply_plan(undo["plan"]["id"], undo["approval_token"])
    assert fake_repository.playlists["USER1"]["track_ids"] == ["TRACK1"]


def test_stale_plan_is_rejected(fake_repository: FakeRepository, audit_store: AuditStore) -> None:
    service = ChangeService(fake_repository, audit_store)
    planned = service.create_plan([{"type": "playlist.archive", "playlist_id": "USER1"}])
    fake_repository.playlists["USER1"]["name"] = "Changed outside plan"
    with pytest.raises(StalePlanError):
        service.apply_plan(planned["plan"]["id"], planned["approval_token"])


def test_read_only_playlist_and_unwritable_fields_are_rejected(
    fake_repository: FakeRepository, audit_store: AuditStore
) -> None:
    service = ChangeService(fake_repository, audit_store)
    with pytest.raises(ValidationError, match="read-only"):
        service.create_plan(
            [
                {
                    "type": "playlist.add_tracks",
                    "playlist_id": "SMART1",
                    "track_ids": ["TRACK2"],
                }
            ]
        )
    with pytest.raises(ValidationError, match="not writable"):
        service.create_plan(
            [
                {
                    "type": "track.update",
                    "track_id": "TRACK1",
                    "fields": {"played_count": 0},
                }
            ]
        )


def test_cancel_and_expiration(fake_repository: FakeRepository, audit_store: AuditStore) -> None:
    service = ChangeService(fake_repository, audit_store)
    cancelled = service.create_plan([{"type": "playlist.archive", "playlist_id": "USER1"}])
    service.cancel_plan(cancelled["plan"]["id"])
    with pytest.raises(AppleMusicMcpError, match="no longer pending"):
        service.apply_plan(cancelled["plan"]["id"], cancelled["approval_token"])

    expired = service.create_plan([{"type": "playlist.archive", "playlist_id": "USER1"}])
    old = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    with sqlite3.connect(audit_store.path) as connection:
        connection.execute(
            "UPDATE plans SET expires_at = ? WHERE id = ?", (old, expired["plan"]["id"])
        )
    with pytest.raises(AppleMusicMcpError, match="expired"):
        service.apply_plan(expired["plan"]["id"], expired["approval_token"])


def test_purge_requires_trash_and_second_confirmation(
    fake_repository: FakeRepository, audit_store: AuditStore
) -> None:
    service = ChangeService(fake_repository, audit_store)
    with pytest.raises(ValidationError, match="managed MCP Trash"):
        service.create_plan([{"type": "playlist.purge", "playlist_id": "USER1"}])

    fake_repository.playlists["USER1"]["parent_is_managed_trash"] = True
    fake_repository.playlists["USER1"]["parent_id"] = "TRASH"
    planned = service.create_plan([{"type": "playlist.purge", "playlist_id": "USER1"}])
    with pytest.raises(AppleMusicMcpError, match="confirmation phrase"):
        service.apply_plan(planned["plan"]["id"], planned["approval_token"])
    result = service.apply_plan(
        planned["plan"]["id"],
        planned["approval_token"],
        irreversible_confirmation=planned["irreversible_confirmation"],
    )
    assert result["reversible"] is False
    assert "USER1" not in fake_repository.playlists


def test_partial_failure_rolls_back_completed_steps(
    fake_repository: FakeRepository, audit_store: AuditStore
) -> None:
    service = ChangeService(fake_repository, audit_store)
    planned = service.create_plan(
        [
            {
                "type": "playlist.add_tracks",
                "playlist_id": "USER1",
                "track_ids": ["TRACK2"],
                "skip_existing": True,
            },
            {
                "type": "track.update",
                "track_id": "TRACK1",
                "fields": {"rating": 80},
            },
        ]
    )
    fake_repository.fail_on_type = "track.update"
    with pytest.raises(AppleMusicMcpError, match="rolled back"):
        service.apply_plan(planned["plan"]["id"], planned["approval_token"])
    assert fake_repository.playlists["USER1"]["track_ids"] == ["TRACK1"]


def test_audit_database_has_owner_only_permissions(audit_store: AuditStore) -> None:
    assert os.stat(audit_store.path).st_mode & 0o777 == 0o600


def test_import_and_export_paths_are_validated(
    fake_repository: FakeRepository, audit_store: AuditStore, tmp_path: Path
) -> None:
    service = ChangeService(fake_repository, audit_store)
    with pytest.raises(ValidationError, match="existing absolute"):
        service.create_plan(
            [{"type": "file.import", "paths": ["missing.mp3"], "playlist_id": "USER1"}]
        )
    with pytest.raises(ValidationError, match="must be absolute"):
        service.create_plan(
            [
                {
                    "type": "playlist.export",
                    "playlist_id": "USER1",
                    "format": "m3u",
                    "path": "relative.m3u",
                }
            ]
        )

    destination = tmp_path / "existing.m3u"
    destination.write_text("existing", encoding="utf-8")
    with pytest.raises(ValidationError, match="exists"):
        service.create_plan(
            [
                {
                    "type": "playlist.export",
                    "playlist_id": "USER1",
                    "format": "m3u",
                    "path": str(destination),
                }
            ]
        )
