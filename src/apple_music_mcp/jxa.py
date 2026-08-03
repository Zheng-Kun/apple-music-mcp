from __future__ import annotations

import base64
import json
import platform
import subprocess
from importlib.resources import files
from pathlib import Path
from typing import Any, cast

from apple_music_mcp.errors import AppleMusicMcpError, PermissionDeniedError

MAX_REQUEST_BYTES = 256 * 1024


class JxaRunner:
    """Execute the packaged JXA bridge without interpolating user input into code."""

    def __init__(self, *, timeout_seconds: float = 30.0, script_path: Path | None = None) -> None:
        self.timeout_seconds = timeout_seconds
        self.script_path = script_path or Path(
            str(files("apple_music_mcp.scripts").joinpath("bridge.js"))
        )

    def call(
        self,
        action: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout_seconds: float | None = None,
    ) -> Any:
        if platform.system() != "Darwin":
            raise AppleMusicMcpError("UNSUPPORTED_PLATFORM", "Apple Music MCP requires macOS")

        request = json.dumps(
            {"action": action, "payload": payload or {}},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        if len(request) > MAX_REQUEST_BYTES:
            raise AppleMusicMcpError(
                "REQUEST_TOO_LARGE",
                f"JXA request exceeds {MAX_REQUEST_BYTES} bytes",
                details={"size": len(request), "limit": MAX_REQUEST_BYTES},
            )

        encoded = base64.b64encode(request).decode("ascii")
        try:
            completed = subprocess.run(
                ["osascript", "-l", "JavaScript", str(self.script_path), encoded],
                capture_output=True,
                text=True,
                timeout=timeout_seconds or self.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise AppleMusicMcpError(
                "MUSIC_TIMEOUT", "Music did not respond before the operation timed out"
            ) from exc
        except OSError as exc:
            raise AppleMusicMcpError(
                "JXA_UNAVAILABLE", "Unable to start osascript", details={"reason": str(exc)}
            ) from exc

        if completed.returncode != 0:
            message = completed.stderr.strip() or "JXA bridge failed"
            if "not authorized" in message.lower() or "-1743" in message:
                raise PermissionDeniedError(message)
            raise AppleMusicMcpError(
                "JXA_PROCESS_ERROR",
                "Music automation failed",
                details={"returncode": completed.returncode, "reason": message},
            )

        try:
            decoded: object = json.loads(completed.stdout.strip())
        except json.JSONDecodeError as exc:
            raise AppleMusicMcpError(
                "INVALID_JXA_RESPONSE",
                "Music returned an invalid bridge response",
                details={"stdout": completed.stdout[-500:]},
            ) from exc

        if not isinstance(decoded, dict):
            raise AppleMusicMcpError(
                "INVALID_JXA_RESPONSE", "Music bridge response must be a JSON object"
            )
        response = cast(dict[str, Any], decoded)
        if not response.get("ok", False):
            error_value = response.get("error")
            error = cast(dict[str, Any], error_value) if isinstance(error_value, dict) else {}
            code = str(error.get("code") or "MUSIC_ERROR")
            message = str(error.get("message") or "Music operation failed")
            if code == "AUTOMATION_PERMISSION_DENIED":
                raise PermissionDeniedError(message)
            details_value = error.get("details")
            details = cast(dict[str, Any], details_value) if isinstance(details_value, dict) else {}
            raise AppleMusicMcpError(code, message, details=details)
        return response.get("data")
