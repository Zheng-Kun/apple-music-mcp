from __future__ import annotations

import anyio
from conftest import FakeRepository
from mcp.client import Client

from apple_music_mcp.audit import AuditStore
from apple_music_mcp.server import create_server


def test_mcp_tools_resources_prompts_and_structured_call(
    fake_repository: FakeRepository, audit_store: AuditStore
) -> None:
    async def exercise() -> None:
        server = create_server(repository=fake_repository, audit=audit_store)
        async with Client(server) as client:
            tools = await client.list_tools()
            names = {tool.name for tool in tools.tools}
            assert len(names) == 18
            assert "music_plan_changes" in names
            assert "music_apply_changes" in names
            apply_tool = next(tool for tool in tools.tools if tool.name == "music_apply_changes")
            assert apply_tool.annotations is not None
            assert apply_tool.annotations.destructive_hint is True

            result = await client.call_tool("music_health")
            assert result.is_error is False
            assert result.structured_content is not None
            assert result.structured_content["ok"] is True
            assert result.structured_content["data"]["platform"] == "test"

            resources = await client.list_resources()
            assert {str(item.uri) for item in resources.resources} == {
                "music://capabilities",
                "music://safety",
            }
            prompts = await client.list_prompts()
            assert {item.name for item in prompts.prompts} == {
                "organize_library",
                "clean_playlist",
                "build_playlist",
            }

    anyio.run(exercise)
