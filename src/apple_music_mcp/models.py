from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 500


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ApiResult(StrictModel):
    ok: bool = True
    data: Any = None
    warnings: list[str] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)


class TrackFilters(StrictModel):
    artist: str | None = None
    album: str | None = None
    genre: str | None = None
    year_min: int | None = None
    year_max: int | None = None
    rating_min: int | None = Field(default=None, ge=0, le=100)
    played_count_min: int | None = Field(default=None, ge=0)
    played_count_max: int | None = Field(default=None, ge=0)
    unplayed: bool | None = None
    favorited: bool | None = None


class CreatePlaylistOperation(StrictModel):
    type: Literal["playlist.create"]
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=4000)
    parent_id: str | None = None
    track_ids: list[str] = Field(default_factory=list, max_length=500)


class CreateFolderOperation(StrictModel):
    type: Literal["folder.create"]
    name: str = Field(min_length=1, max_length=255)
    parent_id: str | None = None


class UpdatePlaylistOperation(StrictModel):
    type: Literal["playlist.update"]
    playlist_id: str
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    parent_id: str | None = None
    move_to_root: bool = False


class AddTracksOperation(StrictModel):
    type: Literal["playlist.add_tracks"]
    playlist_id: str
    track_ids: list[str] = Field(min_length=1, max_length=500)
    skip_existing: bool = True


class RemoveTracksOperation(StrictModel):
    type: Literal["playlist.remove_tracks"]
    playlist_id: str
    track_ids: list[str] = Field(min_length=1, max_length=500)
    remove_all_occurrences: bool = True


class RebuildPlaylistOperation(StrictModel):
    type: Literal["playlist.rebuild"]
    playlist_id: str
    track_ids: list[str] = Field(max_length=500)


class PlaylistIdOperation(StrictModel):
    playlist_id: str


class ArchivePlaylistOperation(PlaylistIdOperation):
    type: Literal["playlist.archive"]


class RestorePlaylistOperation(PlaylistIdOperation):
    type: Literal["playlist.restore"]


class PurgePlaylistOperation(PlaylistIdOperation):
    type: Literal["playlist.purge"]


class UpdateTrackOperation(StrictModel):
    type: Literal["track.update"]
    track_id: str
    fields: dict[str, str | int | float | bool | None]

    @field_validator("fields")
    @classmethod
    def fields_must_not_be_empty(
        cls, value: dict[str, str | int | float | bool | None]
    ) -> dict[str, str | int | float | bool | None]:
        if not value:
            raise ValueError("fields must not be empty")
        return value


class DownloadOperation(StrictModel):
    type: Literal["track.download"]
    track_ids: list[str] = Field(default_factory=list, max_length=500)
    playlist_id: str | None = None

    @field_validator("track_ids")
    @classmethod
    def deduplicate_ids(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


class ImportFilesOperation(StrictModel):
    type: Literal["file.import"]
    paths: list[str] = Field(min_length=1, max_length=100)
    playlist_id: str | None = None


class ExportPlaylistOperation(StrictModel):
    type: Literal["playlist.export"]
    playlist_id: str
    format: Literal["m3u", "xml", "text"]
    path: str
    overwrite: bool = False


ChangeOperation = Annotated[
    CreatePlaylistOperation
    | CreateFolderOperation
    | UpdatePlaylistOperation
    | AddTracksOperation
    | RemoveTracksOperation
    | RebuildPlaylistOperation
    | ArchivePlaylistOperation
    | RestorePlaylistOperation
    | PurgePlaylistOperation
    | UpdateTrackOperation
    | DownloadOperation
    | ImportFilesOperation
    | ExportPlaylistOperation,
    Field(discriminator="type"),
]


class ChangePlanInput(StrictModel):
    operations: list[ChangeOperation] = Field(min_length=1, max_length=100)


class PlaybackOptions(StrictModel):
    volume: int | None = Field(default=None, ge=0, le=100)
    mute: bool | None = None
    shuffle_enabled: bool | None = None
    shuffle_mode: Literal["songs", "albums", "groupings"] | None = None
    repeat_mode: Literal["off", "one", "all"] | None = None
    eq_enabled: bool | None = None
    eq_preset_id: str | None = None
    airplay_device_ids: list[str] | None = None
