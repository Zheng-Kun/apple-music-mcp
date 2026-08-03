from __future__ import annotations

import pytest

from apple_music_mcp.errors import ValidationError
from apple_music_mcp.repository import decode_cursor, encode_cursor, request_key


def test_cursor_round_trip_and_request_binding() -> None:
    key = request_key("tracks", {"query": "hello"})
    cursor = encode_cursor(123, key)
    assert decode_cursor(cursor, key) == 123
    with pytest.raises(ValidationError):
        decode_cursor(cursor, request_key("tracks", {"query": "different"}))


@pytest.mark.parametrize("cursor", ["bad", "e30", "%%%%"])
def test_invalid_cursor(cursor: str) -> None:
    with pytest.raises(ValidationError):
        decode_cursor(cursor, "key")
