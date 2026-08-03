from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest

from apple_music_mcp.audit import AuditStore
from apple_music_mcp.changes import ChangeService
from apple_music_mcp.repository import MusicRepository

pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or os.environ.get("APPLE_MUSIC_MCP_RUN_INTEGRATION") != "1",
    reason="set APPLE_MUSIC_MCP_RUN_INTEGRATION=1 on macOS to run real Music tests",
)


@pytest.mark.integration
def test_real_music_readonly_bridge() -> None:
    repository = MusicRepository()
    health = repository.call("health")
    summary = repository.call("library_summary")
    page = repository.paged_call("list_playlists", {}, limit=1)
    no_match = repository.paged_call(
        "search_tracks",
        {
            "query": "__apple_music_mcp_no_such_track__",
            "filters": None,
            "sort": "name",
            "direction": "asc",
            "fields": ["persistent_id"],
        },
        limit=1,
    )
    targets = repository.call("playback_targets")
    player = repository.call("player_state")

    assert health["platform"] == "macOS"
    assert isinstance(summary["track_count"], int)
    assert page["total"] >= len(page["items"])
    assert no_match["total"] == 0
    assert isinstance(targets["airplay_devices"], list)
    assert isinstance(targets["eq_presets"], list)
    if player["current_track"]:
        assert "lyrics" not in player["current_track"]


@pytest.mark.integration_write
def test_real_music_temporary_playlist_lifecycle(tmp_path: Path) -> None:
    if os.environ.get("APPLE_MUSIC_MCP_RUN_WRITE_TESTS") != "1":
        pytest.skip("set APPLE_MUSIC_MCP_RUN_WRITE_TESTS=1 to allow isolated Music writes")

    repository = MusicRepository()
    service = ChangeService(repository, AuditStore(tmp_path / "integration.sqlite3"))
    prefix = f"Apple Music MCP Test {uuid.uuid4().hex[:8]}"
    created_id: str | None = None

    first = repository.paged_call(
        "search_tracks",
        {
            "query": None,
            "filters": None,
            "sort": "name",
            "direction": "asc",
            "fields": ["persistent_id"],
        },
        limit=1,
    )
    track_ids = [first["items"][0]["persistent_id"]] if first["items"] else []
    try:
        planned = service.create_plan(
            [
                {
                    "type": "playlist.create",
                    "name": prefix,
                    "description": "Isolated integration test",
                    "track_ids": track_ids,
                }
            ]
        )
        applied = service.apply_plan(planned["plan"]["id"], planned["approval_token"])
        created_id = applied["results"][0]["playlist"]["persistent_id"]

        update = service.create_plan(
            [
                {
                    "type": "playlist.update",
                    "playlist_id": created_id,
                    "name": prefix + " Renamed",
                }
            ]
        )
        service.apply_plan(update["plan"]["id"], update["approval_token"])

        if track_ids:
            remove = service.create_plan(
                [
                    {
                        "type": "playlist.remove_tracks",
                        "playlist_id": created_id,
                        "track_ids": track_ids,
                    }
                ]
            )
            service.apply_plan(remove["plan"]["id"], remove["approval_token"])
            add = service.create_plan(
                [
                    {
                        "type": "playlist.add_tracks",
                        "playlist_id": created_id,
                        "track_ids": track_ids,
                    }
                ]
            )
            service.apply_plan(add["plan"]["id"], add["approval_token"])

        archive = service.create_plan([{"type": "playlist.archive", "playlist_id": created_id}])
        service.apply_plan(archive["plan"]["id"], archive["approval_token"])
        restore = service.create_plan([{"type": "playlist.restore", "playlist_id": created_id}])
        service.apply_plan(restore["plan"]["id"], restore["approval_token"])
    finally:
        if created_id:
            current = repository.call("get_playlist", {"playlist_id": created_id})
            if not current["parent_is_managed_trash"]:
                archive = service.create_plan(
                    [{"type": "playlist.archive", "playlist_id": created_id}]
                )
                service.apply_plan(archive["plan"]["id"], archive["approval_token"])
            purge = service.create_plan([{"type": "playlist.purge", "playlist_id": created_id}])
            service.apply_plan(
                purge["plan"]["id"],
                purge["approval_token"],
                irreversible_confirmation=purge["irreversible_confirmation"],
            )

    remaining = repository.paged_call("list_playlists", {}, limit=500)["items"]
    assert not any(
        playlist["name"].startswith(prefix) or playlist["name"] == "MCP Trash"
        for playlist in remaining
    )
