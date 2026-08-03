from __future__ import annotations

import base64
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from apple_music_mcp.errors import AppleMusicMcpError, PermissionDeniedError
from apple_music_mcp.jxa import JxaRunner


def test_runner_passes_json_as_base64_argument(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured: list[str] = []

    def run(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        captured.extend(args)
        return subprocess.CompletedProcess(args, 0, '{"ok":true,"data":{"value":1}}', "")

    monkeypatch.setattr("apple_music_mcp.jxa.platform.system", lambda: "Darwin")
    monkeypatch.setattr("apple_music_mcp.jxa.subprocess.run", run)
    result = JxaRunner(script_path=tmp_path / "bridge.js").call(
        "probe", {"text": 'quotes " commas, newlines\n and 中文'}
    )

    assert result == {"value": 1}
    assert len(captured) == 5
    decoded = json.loads(base64.b64decode(captured[-1]))
    assert decoded["payload"]["text"] == 'quotes " commas, newlines\n and 中文'
    assert decoded["payload"]["text"] not in " ".join(captured[:-1])


def test_runner_maps_permission_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def failed_run(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 1, "", "Not authorized -1743")

    monkeypatch.setattr("apple_music_mcp.jxa.platform.system", lambda: "Darwin")
    monkeypatch.setattr("apple_music_mcp.jxa.subprocess.run", failed_run)
    with pytest.raises(PermissionDeniedError):
        JxaRunner(script_path=tmp_path / "bridge.js").call("health")


def test_runner_rejects_non_macos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("apple_music_mcp.jxa.platform.system", lambda: "Linux")
    with pytest.raises(AppleMusicMcpError, match="requires macOS"):
        JxaRunner().call("health")
