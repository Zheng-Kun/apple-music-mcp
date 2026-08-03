from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from apple_music_mcp.audit import AuditStore
from apple_music_mcp.errors import AppleMusicMcpError, StalePlanError, ValidationError
from apple_music_mcp.repository import MusicRepository

PLAN_TTL = timedelta(minutes=10)
RESERVED_TRASH_NAME = "MCP Trash"

WRITABLE_TRACK_FIELDS = {
    "name",
    "artist",
    "album",
    "album_artist",
    "composer",
    "genre",
    "year",
    "bpm",
    "comment",
    "grouping",
    "lyrics",
    "track_number",
    "track_count",
    "disc_number",
    "disc_count",
    "sort_name",
    "sort_artist",
    "sort_album",
    "sort_album_artist",
    "sort_composer",
    "compilation",
    "rating",
    "favorited",
    "disliked",
    "enabled",
    "shufflable",
    "volume_adjustment",
    "start_seconds",
    "finish_seconds",
    "gapless",
    "eq",
    "work",
    "movement",
    "movement_number",
    "movement_count",
}

BOOLEAN_TRACK_FIELDS = {
    "compilation",
    "favorited",
    "disliked",
    "enabled",
    "shufflable",
    "gapless",
}
INTEGER_TRACK_FIELDS = {
    "year",
    "bpm",
    "track_number",
    "track_count",
    "disc_number",
    "disc_count",
    "rating",
    "volume_adjustment",
    "movement_number",
    "movement_count",
}


def _now() -> datetime:
    return datetime.now(UTC)


def _hash_text(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _fingerprint(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _operation_dict(operation: BaseModel | dict[str, Any]) -> dict[str, Any]:
    if isinstance(operation, BaseModel):
        return operation.model_dump(mode="json", exclude_none=True)
    return dict(operation)


class ChangeService:
    def __init__(
        self,
        repository: MusicRepository | None = None,
        audit: AuditStore | None = None,
    ) -> None:
        self.repository = repository or MusicRepository()
        self.audit = audit or AuditStore()

    def create_plan(
        self,
        operations: Sequence[BaseModel | dict[str, Any]],
        *,
        source_change_id: str | None = None,
    ) -> dict[str, Any]:
        raw = [_operation_dict(operation) for operation in operations]
        if not raw or len(raw) > 100:
            raise ValidationError("A plan must contain between 1 and 100 operations")
        prepared = self._validate_local(raw)
        before = self.repository.snapshot(prepared)
        self._validate_snapshot(prepared, before)
        prepared, warnings = self._enrich(prepared, before)
        snapshot = self.repository.snapshot(prepared)

        created_at = _now()
        expires_at = created_at + PLAN_TTL
        plan_id = uuid.uuid4().hex
        approval_token = secrets.token_urlsafe(24)
        irreversible = any(op["type"] == "playlist.purge" for op in prepared)
        irreversible_confirmation = f"PURGE {plan_id[-8:]}" if irreversible else None
        summary = {
            "operation_count": len(prepared),
            "operation_types": [operation["type"] for operation in prepared],
            "target_playlist_ids": sorted(
                {op["playlist_id"] for op in prepared if op.get("playlist_id")}
            ),
            "target_track_ids": sorted({op["track_id"] for op in prepared if op.get("track_id")}),
            "irreversible": irreversible,
            "source_change_id": source_change_id,
        }
        self.audit.create_plan(
            {
                "id": plan_id,
                "created_at": created_at.isoformat(),
                "expires_at": expires_at.isoformat(),
                "token_hash": _hash_text(approval_token),
                "irreversible_hash": (
                    _hash_text(irreversible_confirmation) if irreversible_confirmation else None
                ),
                "fingerprint": _fingerprint(snapshot),
                "operations": prepared,
                "before": snapshot,
                "summary": summary,
                "warnings": warnings,
            }
        )
        return {
            "plan": self.audit.public_plan(plan_id),
            "approval_token": approval_token,
            "irreversible_confirmation": irreversible_confirmation,
        }

    def get_plan(self, plan_id: str) -> dict[str, Any]:
        plan = self.audit.public_plan(plan_id)
        if plan["status"] == "pending" and datetime.fromisoformat(plan["expires_at"]) <= _now():
            self.audit.set_plan_status(plan_id, "expired")
            plan["status"] = "expired"
        return plan

    def cancel_plan(self, plan_id: str) -> dict[str, Any]:
        plan = self.audit.get_plan(plan_id)
        if plan["status"] != "pending":
            raise AppleMusicMcpError(
                "PLAN_NOT_PENDING",
                "Only pending plans can be cancelled",
                details={"plan_id": plan_id, "status": plan["status"]},
            )
        self.audit.set_plan_status(plan_id, "cancelled")
        return self.audit.public_plan(plan_id)

    def apply_plan(
        self,
        plan_id: str,
        approval_token: str,
        *,
        irreversible_confirmation: str | None = None,
    ) -> dict[str, Any]:
        plan = self.audit.get_plan(plan_id)
        self._validate_apply(plan, approval_token, irreversible_confirmation)
        current = self.repository.snapshot(plan["operations"])
        if not hmac.compare_digest(_fingerprint(current), plan["fingerprint"]):
            self.audit.set_plan_status(plan_id, "stale")
            raise StalePlanError(plan_id)

        results: list[dict[str, Any]] = []
        try:
            for operation in plan["operations"]:
                results.append(self.repository.execute_operation(operation))
        except AppleMusicMcpError as exc:
            rollback = self._rollback_partial(plan["operations"], plan["before"], results)
            error = {**exc.as_dict(), "rollback": rollback}
            self.audit.set_plan_status(plan_id, "failed", error)
            raise AppleMusicMcpError(
                "APPLY_FAILED",
                "A change failed; completed steps were rolled back where possible",
                details=error,
            ) from exc

        inverse, warnings = self._build_inverse(plan["operations"], plan["before"], results)
        after = self._after_snapshot(plan["operations"], results)
        change_id = uuid.uuid4().hex
        reversible = bool(inverse) and not any(
            operation["type"] in {"playlist.purge", "track.download", "playlist.export"}
            for operation in plan["operations"]
        )
        all_warnings = [*plan["warnings"], *warnings]
        self.audit.record_change(
            {
                "id": change_id,
                "plan_id": plan_id,
                "applied_at": _now().isoformat(),
                "operations": plan["operations"],
                "before": plan["before"],
                "after": after,
                "results": results,
                "inverse_operations": inverse,
                "warnings": all_warnings,
                "reversible": reversible,
            }
        )
        source_change_id = plan["summary"].get("source_change_id")
        if source_change_id:
            self.audit.mark_undone(source_change_id, change_id)
        return {
            "change_id": change_id,
            "plan_id": plan_id,
            "results": results,
            "reversible": reversible,
            "warnings": all_warnings,
        }

    def list_changes(self, *, limit: int, offset: int) -> dict[str, Any]:
        if limit < 1 or limit > 500 or offset < 0:
            raise ValidationError("limit must be 1..500 and offset must be non-negative")
        result = self.audit.list_changes(limit=limit, offset=offset)
        for item in result["items"]:
            item.pop("before", None)
            item.pop("after", None)
            item.pop("inverse_operations", None)
        return result

    def plan_undo(self, change_id: str) -> dict[str, Any]:
        change = self.audit.get_change(change_id)
        if change["undone_by"]:
            raise AppleMusicMcpError(
                "CHANGE_ALREADY_UNDONE",
                "This change already has a recorded undo",
                details={"change_id": change_id, "undone_by": change["undone_by"]},
            )
        inverse = change["inverse_operations"]
        if not inverse:
            raise AppleMusicMcpError(
                "CHANGE_NOT_REVERSIBLE",
                "This change has no reversible operations",
                details={"change_id": change_id},
            )
        result = self.create_plan(inverse, source_change_id=change_id)
        result["plan"]["warnings"] = [
            *result["plan"].get("warnings", []),
            *change.get("warnings", []),
        ]
        return result

    def _validate_apply(
        self,
        plan: dict[str, Any],
        approval_token: str,
        irreversible_confirmation: str | None,
    ) -> None:
        if plan["status"] != "pending":
            raise AppleMusicMcpError(
                "PLAN_NOT_PENDING",
                "The plan is no longer pending",
                details={"plan_id": plan["id"], "status": plan["status"]},
            )
        if datetime.fromisoformat(plan["expires_at"]) <= _now():
            self.audit.set_plan_status(plan["id"], "expired")
            raise AppleMusicMcpError("PLAN_EXPIRED", "The change plan has expired")
        if not hmac.compare_digest(_hash_text(approval_token), plan["token_hash"]):
            raise AppleMusicMcpError("INVALID_APPROVAL_TOKEN", "Approval token is invalid")
        if plan["irreversible_hash"]:
            supplied = _hash_text(irreversible_confirmation or "")
            if not hmac.compare_digest(supplied, plan["irreversible_hash"]):
                raise AppleMusicMcpError(
                    "IRREVERSIBLE_CONFIRMATION_REQUIRED",
                    "The permanent purge confirmation phrase is missing or invalid",
                )

    def _validate_local(self, operations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        prepared: list[dict[str, Any]] = []
        referenced_tracks = 0
        for source in operations:
            operation = dict(source)
            kind = operation.get("type")
            referenced_tracks += len(operation.get("track_ids", []))
            if operation.get("name") == RESERVED_TRASH_NAME:
                raise ValidationError(f"{RESERVED_TRASH_NAME!r} is reserved for managed archives")
            if kind == "track.update":
                self._validate_track_fields(operation["fields"])
            elif kind == "track.download" and not (
                operation.get("track_ids") or operation.get("playlist_id")
            ):
                raise ValidationError("track.download requires track_ids or playlist_id")
            elif (
                kind == "playlist.update"
                and operation.get("parent_id")
                and operation.get("move_to_root")
            ):
                raise ValidationError(
                    "playlist.update cannot set parent_id and move_to_root together"
                )
            elif kind == "file.import":
                resolved: list[str] = []
                for raw_path in operation["paths"]:
                    path = Path(raw_path).expanduser()
                    if not path.is_absolute() or not path.is_file():
                        raise ValidationError(
                            "Import paths must be existing absolute regular files",
                            details={"path": raw_path},
                        )
                    resolved.append(str(path.resolve()))
                operation["paths"] = resolved
            elif kind == "playlist.export":
                path = Path(operation["path"]).expanduser()
                if not path.is_absolute() or not path.parent.is_dir():
                    raise ValidationError(
                        "Export path must be absolute and its parent directory must exist",
                        details={"path": operation["path"]},
                    )
                if path.exists() and not operation.get("overwrite", False):
                    raise ValidationError(
                        "Export destination exists; set overwrite=true to replace it",
                        details={"path": str(path)},
                    )
                if not os.access(path.parent, os.W_OK):
                    raise ValidationError("Export destination directory is not writable")
                operation["path"] = str(path.resolve())
            prepared.append(operation)
        if referenced_tracks > 2000:
            raise ValidationError("A single plan may reference at most 2000 track entries")
        return prepared

    def _validate_track_fields(self, fields: dict[str, Any]) -> None:
        unknown = sorted(set(fields) - WRITABLE_TRACK_FIELDS)
        if unknown:
            raise ValidationError(
                "One or more track fields are not writable", details={"fields": unknown}
            )
        for name, value in fields.items():
            if value is None:
                continue
            if name in BOOLEAN_TRACK_FIELDS and not isinstance(value, bool):
                raise ValidationError(f"{name} must be a boolean")
            if name in INTEGER_TRACK_FIELDS and (
                not isinstance(value, int) or isinstance(value, bool)
            ):
                raise ValidationError(f"{name} must be an integer")
            if isinstance(value, str) and len(value) > (200_000 if name == "lyrics" else 10_000):
                raise ValidationError(f"{name} is too long")
        rating = fields.get("rating")
        if rating is not None and not 0 <= rating <= 100:
            raise ValidationError("rating must be between 0 and 100")
        adjustment = fields.get("volume_adjustment")
        if adjustment is not None and not -100 <= adjustment <= 100:
            raise ValidationError("volume_adjustment must be between -100 and 100")
        for name in {
            "year",
            "bpm",
            "track_number",
            "track_count",
            "disc_number",
            "disc_count",
            "movement_number",
            "movement_count",
        }:
            value = fields.get(name)
            if value is not None and value < 0:
                raise ValidationError(f"{name} must be non-negative")

    def _validate_snapshot(
        self, operations: list[dict[str, Any]], snapshot: dict[str, Any]
    ) -> None:
        playlists = snapshot.get("playlists", {})
        for operation in operations:
            kind = operation["type"]
            playlist_id = operation.get("playlist_id")
            playlist = playlists.get(playlist_id) if playlist_id else None
            if (
                kind
                in {
                    "playlist.update",
                    "playlist.archive",
                    "playlist.restore",
                    "playlist.purge",
                    "playlist.add_tracks",
                    "playlist.remove_tracks",
                    "playlist.rebuild",
                    "file.import",
                }
                and playlist_id
                and (not playlist or not playlist.get("mutable"))
            ):
                raise ValidationError(
                    "The target playlist is read-only",
                    details={"playlist_id": playlist_id},
                )
            if (
                playlist_id
                and kind
                in {
                    "playlist.add_tracks",
                    "playlist.remove_tracks",
                    "playlist.rebuild",
                    "file.import",
                }
                and (playlist is None or playlist.get("kind") != "user")
            ):
                raise ValidationError("This operation requires an ordinary user playlist")
            parent_id = operation.get("parent_id")
            if parent_id and playlists.get(parent_id, {}).get("kind") != "folder":
                raise ValidationError(
                    "parent_id must reference a folder playlist", details={"parent_id": parent_id}
                )
            if kind in {"playlist.restore", "playlist.purge"} and (
                playlist is None or not playlist.get("parent_is_managed_trash", False)
            ):
                raise ValidationError(f"{kind} requires a playlist inside the managed MCP Trash")

    def _enrich(
        self, operations: list[dict[str, Any]], before: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], list[str]]:
        warnings: list[str] = []
        enriched: list[dict[str, Any]] = []
        for source in operations:
            operation = dict(source)
            kind = operation["type"]
            if kind == "playlist.archive":
                current = before["playlists"][operation["playlist_id"]]
                stamp = _now().strftime("%Y-%m-%d %H%M%S")
                operation["archived_name"] = f"{current['name']} [Archived {stamp}]"
            elif kind == "playlist.restore" and not operation.get("original_name"):
                original = self.audit.find_archive_snapshot(operation["playlist_id"])
                operation["original_name"] = original["name"]
                operation["original_parent_id"] = original.get("parent_id")
            elif kind == "playlist.rebuild":
                warnings.append(
                    "Rebuilding replaces the playlist persistent ID and archives the original."
                )
            elif kind == "playlist.remove_tracks":
                warnings.append(
                    "Undo can restore membership but Music may append tracks in a new order."
                )
            elif kind == "playlist.purge":
                warnings.append(
                    "Permanent purge cannot be undone and changes the Music library immediately."
                )
            elif kind in {"track.download", "playlist.export"}:
                warnings.append(f"{kind} has no automatic undo operation.")
            elif kind == "file.import":
                warnings.append(
                    "Undo removes imported tracks from the target playlist only; "
                    "library items remain."
                )
            enriched.append(operation)
        return enriched, list(dict.fromkeys(warnings))

    def _build_inverse(
        self,
        operations: list[dict[str, Any]],
        before: dict[str, Any],
        results: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[str]]:
        inverse: list[dict[str, Any]] = []
        warnings: list[str] = []
        for operation, result in reversed(list(zip(operations, results, strict=True))):
            kind = operation["type"]
            playlist_id = operation.get("playlist_id")
            old_playlist = before.get("playlists", {}).get(playlist_id, {})
            if kind in {"playlist.create", "folder.create"}:
                created_id = result.get("playlist", {}).get("persistent_id")
                if created_id:
                    inverse.append({"type": "playlist.archive", "playlist_id": created_id})
            elif kind == "playlist.update":
                inverse.append(
                    {
                        "type": "playlist.update",
                        "playlist_id": playlist_id,
                        "name": old_playlist.get("name"),
                        "description": old_playlist.get("description", ""),
                        "parent_id": old_playlist.get("parent_id"),
                        "move_to_root": not bool(old_playlist.get("parent_id")),
                    }
                )
            elif kind == "playlist.add_tracks" and result.get("added_ids"):
                inverse.append(
                    {
                        "type": "playlist.remove_tracks",
                        "playlist_id": playlist_id,
                        "track_ids": result["added_ids"],
                        "remove_all_occurrences": False,
                    }
                )
            elif kind == "playlist.remove_tracks" and result.get("removed_ids"):
                inverse.append(
                    {
                        "type": "playlist.add_tracks",
                        "playlist_id": playlist_id,
                        "track_ids": result["removed_ids"],
                        "skip_existing": False,
                    }
                )
            elif kind == "playlist.archive":
                inverse.append(
                    {
                        "type": "playlist.restore",
                        "playlist_id": playlist_id,
                        "original_name": old_playlist.get("name"),
                        "original_parent_id": old_playlist.get("parent_id"),
                    }
                )
            elif kind == "playlist.restore":
                inverse.append({"type": "playlist.archive", "playlist_id": playlist_id})
            elif kind == "playlist.rebuild":
                replacement_id = result.get("playlist", {}).get("persistent_id")
                if replacement_id:
                    inverse.extend(
                        [
                            {"type": "playlist.archive", "playlist_id": replacement_id},
                            {
                                "type": "playlist.restore",
                                "playlist_id": playlist_id,
                                "original_name": old_playlist.get("name"),
                                "original_parent_id": old_playlist.get("parent_id"),
                            },
                        ]
                    )
            elif kind == "track.update":
                old_track = before.get("tracks", {}).get(operation["track_id"], {})
                old_fields = {key: old_track.get(key) for key in operation["fields"]}
                inverse.append(
                    {
                        "type": "track.update",
                        "track_id": operation["track_id"],
                        "fields": old_fields,
                    }
                )
            elif kind == "file.import" and playlist_id and result.get("imported_ids"):
                inverse.append(
                    {
                        "type": "playlist.remove_tracks",
                        "playlist_id": playlist_id,
                        "track_ids": result["imported_ids"],
                        "remove_all_occurrences": False,
                    }
                )
            else:
                warnings.append(f"{kind} is not automatically reversible.")
        return inverse, list(dict.fromkeys(warnings))

    def _rollback_partial(
        self,
        operations: list[dict[str, Any]],
        before: dict[str, Any],
        results: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        inverse, _ = self._build_inverse(operations[: len(results)], before, results)
        rollback: list[dict[str, Any]] = []
        for operation in inverse:
            try:
                result = self.repository.execute_operation(operation)
                rollback.append({"operation": operation["type"], "ok": True, "result": result})
            except AppleMusicMcpError as exc:
                rollback.append(
                    {"operation": operation["type"], "ok": False, "error": exc.as_dict()}
                )
        return rollback

    def _after_snapshot(
        self, operations: list[dict[str, Any]], results: list[dict[str, Any]]
    ) -> dict[str, Any]:
        targets = [operation for operation in operations if operation["type"] != "playlist.purge"]
        for result in results:
            created_id = result.get("playlist", {}).get("persistent_id")
            if created_id:
                targets.append({"type": "snapshot", "playlist_id": created_id})
        try:
            return self.repository.snapshot(targets)
        except AppleMusicMcpError:
            return {}
