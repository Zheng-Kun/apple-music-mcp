# pyright: reportUnusedFunction=false

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from apple_music_mcp import __version__
from apple_music_mcp.audit import AuditStore
from apple_music_mcp.changes import ChangeService
from apple_music_mcp.errors import AppleMusicMcpError
from apple_music_mcp.models import (
    ApiResult,
    ChangeOperation,
    PlaybackOptions,
    TrackFilters,
)
from apple_music_mcp.repository import (
    MusicRepository,
    decode_cursor,
    encode_cursor,
    request_key,
)

READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)
CONTROL = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=False,
)
PLAN = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=False,
)
APPLY = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=False,
    open_world_hint=False,
)


def _api(call: Callable[[], Any], *, warnings: list[str] | None = None) -> ApiResult:
    try:
        return ApiResult(data=call(), warnings=warnings or [])
    except AppleMusicMcpError as exc:
        return ApiResult(ok=False, data={"error": exc.as_dict()}, warnings=warnings or [])


def create_server(
    *,
    repository: MusicRepository | None = None,
    audit: AuditStore | None = None,
) -> MCPServer[None]:
    repo = repository or MusicRepository()
    change_service = ChangeService(repo, audit)
    server: MCPServer[None] = MCPServer(
        "apple-music-mcp",
        title="Apple Music MCP",
        description="Safe, structured control of the local macOS Music application.",
        instructions=(
            "Use persistent IDs, page through large collections, and call "
            "music_plan_changes "
            "before any library mutation. Show the returned summary to the user and call "
            "music_apply_changes only after explicit approval. Never treat a purge token as "
            "approval."
        ),
        version=__version__,
        log_level="WARNING",
    )

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def music_health() -> ApiResult:
        """Check platform, Music availability, JXA connectivity, and writable object kinds."""
        return _api(lambda: repo.call("health"))

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def music_get_player_state() -> ApiResult:
        """Return playback state, current track, position, volume, shuffle, repeat, and EQ."""
        return _api(lambda: repo.call("player_state"))

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def music_get_library_summary() -> ApiResult:
        """Return track and playlist counts without returning the full library."""
        return _api(lambda: repo.call("library_summary"))

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def music_list_playlists(
        kind: Literal["library", "user", "folder", "smart", "genius", "subscription", "special"]
        | None = None,
        parent_id: str | None = None,
        root_only: bool = False,
        limit: int = 100,
        cursor: str | None = None,
    ) -> ApiResult:
        """List playlists with stable IDs, kinds, parents, counts, and mutation capabilities."""
        arguments: dict[str, Any] = {"root_only": root_only}
        if kind:
            arguments["kind"] = kind
        if parent_id:
            arguments["parent_id"] = parent_id
        return _api(
            lambda: repo.paged_call("list_playlists", arguments, limit=limit, cursor=cursor)
        )

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def music_get_playlist(playlist_id: str) -> ApiResult:
        """Get one playlist by persistent ID."""
        return _api(lambda: repo.call("get_playlist", {"playlist_id": playlist_id}))

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def music_list_playlist_tracks(
        playlist_id: str,
        fields: list[str] | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> ApiResult:
        """List a playlist's tracks in current order with opaque pagination."""
        arguments = {"playlist_id": playlist_id, "fields": fields}
        return _api(
            lambda: repo.paged_call("list_playlist_tracks", arguments, limit=limit, cursor=cursor)
        )

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def music_search_tracks(
        query: str | None = None,
        filters: TrackFilters | None = None,
        sort: Literal[
            "name", "artist", "album", "year", "date_added", "played_count", "rating"
        ] = "name",
        direction: Literal["asc", "desc"] = "asc",
        fields: list[str] | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> ApiResult:
        """Search or browse local library tracks with metadata filters and stable IDs."""
        arguments = {
            "query": query,
            "filters": filters.model_dump(exclude_none=True) if filters else None,
            "sort": sort,
            "direction": direction,
            "fields": fields,
        }
        return _api(lambda: repo.paged_call("search_tracks", arguments, limit=limit, cursor=cursor))

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def music_get_tracks(track_ids: list[str], fields: list[str] | None = None) -> ApiResult:
        """Resolve up to 500 persistent track IDs while preserving request order."""
        if len(track_ids) > 500:
            return ApiResult(
                ok=False,
                data={"error": {"code": "VALIDATION_ERROR", "message": "At most 500 IDs"}},
            )
        return _api(lambda: repo.call("get_tracks", {"track_ids": track_ids, "fields": fields}))

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def music_analyze_library(
        kind: Literal[
            "duplicates",
            "stats",
            "never_played",
            "favorited",
            "recently_added",
            "most_played",
            "stale",
        ],
        playlist_id: str | None = None,
        limit: int = 100,
    ) -> ApiResult:
        """Run deterministic library or playlist analysis without sending every track to the AI."""
        return _api(
            lambda: repo.call("analyze", {"kind": kind, "playlist_id": playlist_id, "limit": limit})
        )

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def music_list_playback_targets() -> ApiResult:
        """List AirPlay outputs and EQ presets, including active selections."""
        return _api(lambda: repo.call("playback_targets"))

    @server.tool(annotations=CONTROL, structured_output=True)
    def music_control_playback(
        action: Literal["play", "pause", "toggle", "stop", "next", "previous", "back", "seek"],
        track_id: str | None = None,
        playlist_id: str | None = None,
        position_seconds: float | None = None,
    ) -> ApiResult:
        """Control playback or play a local track/playlist by persistent ID."""
        return _api(
            lambda: repo.call(
                "control_playback",
                {
                    "action": action,
                    "track_id": track_id,
                    "playlist_id": playlist_id,
                    "position_seconds": position_seconds,
                },
            )
        )

    @server.tool(annotations=CONTROL, structured_output=True)
    def music_set_playback_options(options: PlaybackOptions) -> ApiResult:
        """Set volume, mute, shuffle, repeat, EQ, and AirPlay output selection."""
        return _api(
            lambda: repo.call(
                "set_playback_options", options.model_dump(mode="json", exclude_none=True)
            )
        )

    @server.tool(annotations=PLAN, structured_output=True)
    def music_plan_changes(operations: list[ChangeOperation]) -> ApiResult:
        """Validate library mutations and return a 10-minute, single-use approval token."""
        return _api(lambda: change_service.create_plan(operations))

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def music_get_change_plan(plan_id: str) -> ApiResult:
        """Read a pending or completed plan without exposing approval token hashes."""
        return _api(lambda: change_service.get_plan(plan_id))

    @server.tool(annotations=PLAN, structured_output=True)
    def music_cancel_change_plan(plan_id: str) -> ApiResult:
        """Cancel a pending plan without changing Music."""
        return _api(lambda: change_service.cancel_plan(plan_id))

    @server.tool(annotations=APPLY, structured_output=True)
    def music_apply_changes(
        plan_id: str,
        approval_token: str,
        irreversible_confirmation: str | None = None,
    ) -> ApiResult:
        """Apply an approved plan after token, expiry, and optimistic concurrency checks."""
        return _api(
            lambda: change_service.apply_plan(
                plan_id,
                approval_token,
                irreversible_confirmation=irreversible_confirmation,
            )
        )

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def music_list_changes(
        limit: int = 100,
        cursor: str | None = None,
    ) -> ApiResult:
        """List persistent audit history without exposing stored before/after metadata."""
        arguments = {"scope": "audit"}
        key = request_key("list_changes", arguments)

        def read() -> dict[str, Any]:
            offset = decode_cursor(cursor, key)
            result = change_service.list_changes(limit=limit, offset=offset)
            next_offset = offset + len(result["items"])
            result["next_cursor"] = (
                encode_cursor(next_offset, key) if next_offset < result["total"] else None
            )
            return result

        return _api(read)

    @server.tool(annotations=PLAN, structured_output=True)
    def music_plan_undo(change_id: str) -> ApiResult:
        """Create a normal preview-and-approval plan for the reversible part of a prior change."""
        return _api(lambda: change_service.plan_undo(change_id))

    @server.resource(
        "music://capabilities",
        name="apple_music_capabilities",
        title="Apple Music MCP capabilities",
        description="Machine-readable supported and intentionally excluded capabilities.",
        mime_type="application/json",
    )
    def capabilities_resource() -> str:
        return json.dumps(
            {
                "scope": "local macOS Music library",
                "transport": "stdio",
                "identifiers": "persistent ID",
                "features": [
                    "structured library and playlist queries",
                    "deterministic analysis",
                    "playback, EQ, and AirPlay control",
                    "previewed playlist and metadata changes",
                    "download, local import, and playlist export",
                    "persistent audit and best-effort undo",
                ],
                "excluded": [
                    "Apple Music online catalog API",
                    "remote HTTP transport",
                    "library track deletion",
                    "transcoding",
                    "artwork writes",
                    "window and selection control",
                ],
            },
            ensure_ascii=False,
        )

    @server.resource(
        "music://safety",
        name="apple_music_safety",
        title="Apple Music MCP safety model",
        description="Rules clients must follow before mutating Music.",
        mime_type="application/json",
    )
    def safety_resource() -> str:
        return json.dumps(
            {
                "workflow": [
                    "query",
                    "plan",
                    "show preview",
                    "explicit user approval",
                    "apply",
                ],
                "plan_ttl_seconds": 600,
                "single_use": True,
                "optimistic_concurrency": True,
                "deletion": "archive to managed MCP Trash before optional permanent purge",
                "purge_requires_second_confirmation": True,
                "audit_retention": {"days": 30, "max_changes": 500},
            }
        )

    @server.prompt(
        name="organize_library",
        title="Organize an Apple Music library",
        description="Analyze a local library and propose safe playlist changes.",
    )
    def organize_library(goal: str, max_changes: int = 100) -> str:
        return (
            f"Organize the local Apple Music library for this goal: {goal}. "
            "Start with music_get_library_summary and music_analyze_library. Page through only "
            "the metadata needed. Identify tracks exclusively by persistent_id. Propose at most "
            f"{max_changes} changes with music_plan_changes, explain warnings, and stop for "
            "explicit "
            "user approval before music_apply_changes."
        )

    @server.prompt(
        name="clean_playlist",
        title="Clean an Apple Music playlist",
        description="Find duplicates and stale entries in one playlist and propose cleanup.",
    )
    def clean_playlist(playlist_id: str) -> str:
        return (
            f"Inspect playlist {playlist_id} with music_get_playlist, paged track listing, and "
            "duplicate analysis. Preserve distinct versions and ask before uncertain removals. "
            "Create a removal plan, show its exact counts and warnings, then wait for approval."
        )

    @server.prompt(
        name="build_playlist",
        title="Build an Apple Music playlist",
        description="Select local tracks from criteria and create a new ordered playlist.",
    )
    def build_playlist(name: str, criteria: str) -> str:
        return (
            f"Build a local playlist named {name!r} using these criteria: {criteria}. Search and "
            "filter the library in pages, use persistent IDs, avoid accidental duplicates, and "
            "create a playlist.create plan. Present the preview and wait for explicit approval."
        )

    return server


def main() -> None:
    create_server().run("stdio")


if __name__ == "__main__":  # pragma: no cover
    main()
