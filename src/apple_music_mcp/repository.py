from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

from apple_music_mcp.errors import ValidationError
from apple_music_mcp.jxa import JxaRunner
from apple_music_mcp.models import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE


def encode_cursor(offset: int, request_key: str) -> str:
    raw = json.dumps({"offset": offset, "key": request_key}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None, request_key: str) -> int:
    if not cursor:
        return 0
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        value = json.loads(base64.urlsafe_b64decode(padded).decode())
        if value["key"] != request_key or int(value["offset"]) < 0:
            raise ValueError
        return int(value["offset"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValidationError("Invalid or mismatched pagination cursor") from exc


def request_key(name: str, arguments: dict[str, Any]) -> str:
    payload = json.dumps([name, arguments], sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


class MusicRepository:
    def __init__(self, runner: JxaRunner | None = None) -> None:
        self.runner = runner or JxaRunner()

    def call(self, action: str, payload: dict[str, Any] | None = None) -> Any:
        timeout = 300.0 if action in {"execute_operation"} else None
        return self.runner.call(action, payload, timeout_seconds=timeout)

    def paged_call(
        self,
        action: str,
        arguments: dict[str, Any],
        *,
        limit: int = DEFAULT_PAGE_SIZE,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        if limit < 1 or limit > MAX_PAGE_SIZE:
            raise ValidationError(f"limit must be between 1 and {MAX_PAGE_SIZE}")
        key = request_key(action, arguments)
        offset = decode_cursor(cursor, key)
        result = self.call(action, {**arguments, "offset": offset, "limit": limit})
        total = int(result.get("total", 0))
        next_offset = offset + len(result.get("items", []))
        result["next_cursor"] = encode_cursor(next_offset, key) if next_offset < total else None
        return result

    def snapshot(self, operations: list[dict[str, Any]]) -> dict[str, Any]:
        return self.call("snapshot", {"operations": operations})

    def execute_operation(self, operation: dict[str, Any]) -> dict[str, Any]:
        return self.call("execute_operation", {"operation": operation})
