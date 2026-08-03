from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from apple_music_mcp.audit import AuditStore
from apple_music_mcp.errors import AppleMusicMcpError
from apple_music_mcp.repository import MusicRepository


class FakeRepository(MusicRepository):
    def __init__(self) -> None:
        self.playlists: dict[str, dict[str, Any]] = {
            "USER1": {
                "persistent_id": "USER1",
                "name": "Existing",
                "description": "",
                "kind": "user",
                "parent_id": None,
                "parent_is_managed_trash": False,
                "mutable": True,
                "track_ids": ["TRACK1"],
                "track_count": 1,
            },
            "SMART1": {
                "persistent_id": "SMART1",
                "name": "Smart",
                "description": "",
                "kind": "smart",
                "parent_id": None,
                "parent_is_managed_trash": False,
                "mutable": False,
                "track_ids": ["TRACK1"],
                "track_count": 1,
            },
            "FOLDER1": {
                "persistent_id": "FOLDER1",
                "name": "Folder",
                "description": "",
                "kind": "folder",
                "parent_id": None,
                "parent_is_managed_trash": False,
                "mutable": True,
                "track_ids": [],
                "track_count": 0,
            },
        }
        self.tracks: dict[str, dict[str, Any]] = {
            "TRACK1": {
                "persistent_id": "TRACK1",
                "name": "One",
                "artist": "Artist",
                "rating": 20,
            },
            "TRACK2": {
                "persistent_id": "TRACK2",
                "name": "Two",
                "artist": "Artist",
                "rating": 0,
            },
        }
        self.counter = 0
        self.fail_on_type: str | None = None

    def call(self, action: str, payload: dict[str, Any] | None = None) -> Any:
        payload = payload or {}
        if action == "health":
            return {"platform": "test", "music_running": True}
        if action == "library_summary":
            return {"track_count": len(self.tracks), "playlist_count": len(self.playlists)}
        if action == "player_state":
            return {"state": "stopped"}
        if action == "get_playlist":
            return copy.deepcopy(self.playlists[payload["playlist_id"]])
        if action == "get_tracks":
            ids = payload.get("track_ids", [])
            return {
                "items": [copy.deepcopy(self.tracks[item]) for item in ids if item in self.tracks],
                "missing_ids": [item for item in ids if item not in self.tracks],
            }
        if action in {"playback_targets", "control_playback", "set_playback_options"}:
            return {"state": "stopped"}
        if action == "analyze":
            return {"kind": payload["kind"], "items": []}
        raise AssertionError(f"Unexpected action: {action}")

    def paged_call(
        self,
        action: str,
        arguments: dict[str, Any],
        *,
        limit: int = 100,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        del cursor
        if action == "list_playlists":
            values = list(self.playlists.values())
        elif action in {"list_playlist_tracks", "search_tracks"}:
            values = list(self.tracks.values())
        else:
            raise AssertionError(f"Unexpected paged action: {action}")
        return {"items": copy.deepcopy(values[:limit]), "total": len(values), "next_cursor": None}

    def snapshot(self, operations: list[dict[str, Any]]) -> dict[str, Any]:
        playlist_ids: set[str] = set()
        track_ids: set[str] = set()
        track_fields: dict[str, set[str]] = {}
        for operation in operations:
            if operation.get("playlist_id"):
                playlist_ids.add(operation["playlist_id"])
            if operation.get("parent_id"):
                playlist_ids.add(operation["parent_id"])
            if operation.get("track_id"):
                track_ids.add(operation["track_id"])
                track_fields[operation["track_id"]] = set(operation.get("fields", {}))
            track_ids.update(operation.get("track_ids", []))

        missing_playlists = playlist_ids - self.playlists.keys()
        missing_tracks = track_ids - self.tracks.keys()
        if missing_playlists:
            raise AppleMusicMcpError("NOT_FOUND", "Playlist missing")
        if missing_tracks:
            raise AppleMusicMcpError("NOT_FOUND", "Track missing")
        tracks: dict[str, dict[str, Any]] = {}
        for item in track_ids:
            fields = track_fields.get(item, set())
            tracks[item] = {"persistent_id": item}
            tracks[item].update({field: self.tracks[item].get(field) for field in fields})
        return {
            "playlists": {item: copy.deepcopy(self.playlists[item]) for item in playlist_ids},
            "tracks": tracks,
        }

    def execute_operation(self, operation: dict[str, Any]) -> dict[str, Any]:
        kind = operation["type"]
        if self.fail_on_type == kind:
            raise AppleMusicMcpError("SIMULATED", "Simulated failure")
        if kind in {"playlist.create", "folder.create"}:
            self.counter += 1
            playlist_id = f"NEW{self.counter}"
            track_ids = list(operation.get("track_ids", []))
            playlist = {
                "persistent_id": playlist_id,
                "name": operation["name"],
                "description": operation.get("description", ""),
                "kind": "folder" if kind == "folder.create" else "user",
                "parent_id": operation.get("parent_id"),
                "parent_is_managed_trash": False,
                "mutable": True,
                "track_ids": track_ids,
                "track_count": len(track_ids),
            }
            self.playlists[playlist_id] = playlist
            return {"playlist": copy.deepcopy(playlist), "tracks": {"added_ids": track_ids}}
        playlist_id = operation.get("playlist_id")
        if kind == "playlist.update":
            assert isinstance(playlist_id, str)
            playlist = self.playlists[playlist_id]
            for field in ("name", "description"):
                if field in operation:
                    playlist[field] = operation[field]
            if operation.get("parent_id"):
                playlist["parent_id"] = operation["parent_id"]
            elif operation.get("move_to_root"):
                playlist["parent_id"] = None
            return {"playlist": copy.deepcopy(playlist)}
        if kind == "playlist.add_tracks":
            assert isinstance(playlist_id, str)
            playlist = self.playlists[playlist_id]
            added: list[str] = []
            for track_id in operation["track_ids"]:
                if operation.get("skip_existing") and track_id in playlist["track_ids"]:
                    continue
                playlist["track_ids"].append(track_id)
                added.append(track_id)
            playlist["track_count"] = len(playlist["track_ids"])
            return {"added_ids": added, "missing_ids": []}
        if kind == "playlist.remove_tracks":
            assert isinstance(playlist_id, str)
            playlist = self.playlists[playlist_id]
            removed: list[str] = []
            for track_id in operation["track_ids"]:
                while track_id in playlist["track_ids"]:
                    playlist["track_ids"].remove(track_id)
                    removed.append(track_id)
                    if not operation.get("remove_all_occurrences", True):
                        break
            playlist["track_count"] = len(playlist["track_ids"])
            return {"removed_ids": removed}
        if kind == "playlist.archive":
            assert isinstance(playlist_id, str)
            playlist = self.playlists[playlist_id]
            playlist["name"] = operation.get("archived_name", playlist["name"] + " [Archived]")
            playlist["parent_id"] = "TRASH"
            playlist["parent_is_managed_trash"] = True
            return {"playlist": copy.deepcopy(playlist), "trash_id": "TRASH"}
        if kind == "playlist.restore":
            assert isinstance(playlist_id, str)
            playlist = self.playlists[playlist_id]
            playlist["name"] = operation["original_name"]
            playlist["parent_id"] = operation.get("original_parent_id")
            playlist["parent_is_managed_trash"] = False
            return {"playlist": copy.deepcopy(playlist)}
        if kind == "playlist.purge":
            assert isinstance(playlist_id, str)
            del self.playlists[playlist_id]
            return {"purged_id": playlist_id, "reversible": False}
        if kind == "track.update":
            self.tracks[operation["track_id"]].update(operation["fields"])
            return {"track": copy.deepcopy(self.tracks[operation["track_id"]])}
        if kind in {"track.download", "playlist.export", "file.import"}:
            return {"reversible": False}
        raise AssertionError(f"Unexpected operation: {kind}")


@pytest.fixture
def fake_repository() -> FakeRepository:
    return FakeRepository()


@pytest.fixture
def audit_store(tmp_path: Path) -> AuditStore:
    return AuditStore(tmp_path / "state.sqlite3")
