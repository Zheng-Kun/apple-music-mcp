ObjC.import("Foundation");

const music = Application("Music");
const TRASH_NAME = "MCP Trash";

function fail(code, message, details) {
  const error = new Error(message);
  error.mcpCode = code;
  error.mcpDetails = details || {};
  throw error;
}

function decodeRequest(value) {
  const data = $.NSData.alloc.initWithBase64EncodedStringOptions(value, 0);
  if (!data) fail("INVALID_REQUEST", "Request payload is not valid base64");
  const text = $.NSString.alloc.initWithDataEncoding(data, $.NSUTF8StringEncoding);
  return JSON.parse(ObjC.unwrap(text));
}

function safe(fn, fallback) {
  try {
    const value = fn();
    return value === undefined ? fallback : value;
  } catch (_) {
    return fallback;
  }
}

function text(value) {
  if (value === null || value === undefined) return null;
  return String(value);
}

function dateValue(value) {
  if (!value) return null;
  try {
    return value.toISOString();
  } catch (_) {
    return text(value);
  }
}

function properties(item) {
  return safe(() => item.properties(), {});
}

function librarySource() {
  const sources = music.sources();
  for (let i = 0; i < sources.length; i += 1) {
    if (text(safe(() => sources[i].kind(), "")) === "library") return sources[i];
  }
  fail("LIBRARY_NOT_FOUND", "Music library source was not found");
}

function libraryPlaylist() {
  const playlists = librarySource().libraryPlaylists();
  if (!playlists.length) fail("LIBRARY_NOT_FOUND", "Music library playlist was not found");
  return playlists[0];
}

function allLibraryTracks() {
  return libraryPlaylist().tracks();
}

function playlistById(id) {
  const playlists = music.playlists();
  for (let i = 0; i < playlists.length; i += 1) {
    if (text(safe(() => playlists[i].persistentID(), null)) === id) return playlists[i];
  }
  fail("NOT_FOUND", "Playlist was not found", {entity: "playlist", persistent_id: id});
}

function userPlaylistIds() {
  const result = {};
  const playlists = music.userPlaylists();
  for (let i = 0; i < playlists.length; i += 1) {
    result[text(safe(() => playlists[i].persistentID(), ""))] = true;
  }
  return result;
}

function playlistKind(item, p, userIds) {
  const className = text(p.class) || text(safe(() => item.class(), "unknown"));
  if (className === "libraryPlaylist") return "library";
  if (className === "subscriptionPlaylist") return "subscription";
  if (className === "folderPlaylist") return "folder";
  const id = text(p.persistentID);
  if (userIds[id]) {
    if (Boolean(p.smart)) return "smart";
    if (Boolean(p.genius)) return "genius";
    return "user";
  }
  return "special";
}

function playlistJson(item, includeCount) {
  const p = properties(item);
  const users = userPlaylistIds();
  const kind = playlistKind(item, p, users);
  const parent = safe(() => item.parent(), null);
  const parentIsFolder = parent
    ? text(safe(() => parent.class(), "")) === "folderPlaylist"
    : false;
  const mutable = kind === "user" || kind === "folder";
  const result = {
    persistent_id: text(p.persistentID),
    name: text(p.name) || "",
    description: text(p.description) || "",
    kind: kind,
    parent_id: parentIsFolder ? text(safe(() => parent.persistentID(), null)) : null,
    parent_is_managed_trash: parentIsFolder
      ? text(safe(() => parent.class(), "")) === "folderPlaylist"
        && text(safe(() => parent.name(), "")) === TRASH_NAME
      : false,
    duration_seconds: Number(p.duration || 0),
    size_bytes: Number(p.size || 0),
    special_kind: text(p.specialKind),
    favorited: Boolean(p.favorited),
    disliked: Boolean(p.disliked),
    shared: Boolean(p.shared),
    mutable: mutable,
    capabilities: {
      update: mutable,
      add_tracks: kind === "user",
      remove_tracks: kind === "user",
      archive: mutable,
      purge: mutable,
    },
  };
  if (includeCount) result.track_count = safe(() => item.tracks().length, 0);
  return result;
}

function trackJson(item, requestedFields) {
  const p = properties(item);
  const full = {
    persistent_id: text(p.persistentID),
    database_id: text(p.databaseID),
    name: text(p.name) || "",
    artist: text(p.artist) || "",
    album: text(p.album) || "",
    album_artist: text(p.albumArtist) || "",
    composer: text(p.composer) || "",
    genre: text(p.genre) || "",
    year: Number(p.year || 0),
    duration_seconds: Number(p.duration || 0),
    track_number: Number(p.trackNumber || 0),
    track_count: Number(p.trackCount || 0),
    disc_number: Number(p.discNumber || 0),
    disc_count: Number(p.discCount || 0),
    bpm: Number(p.bpm || 0),
    rating: Number(p.rating || 0),
    favorited: Boolean(p.favorited),
    disliked: Boolean(p.disliked),
    played_count: Number(p.playedCount || 0),
    skipped_count: Number(p.skippedCount || 0),
    unplayed: Boolean(p.unplayed),
    date_added: dateValue(p.dateAdded),
    release_date: dateValue(p.releaseDate),
    modification_date: dateValue(p.modificationDate),
    cloud_status: text(p.cloudStatus),
    media_kind: text(p.mediaKind),
    kind: text(p.kind),
    enabled: Boolean(p.enabled),
    shufflable: Boolean(p.shufflable),
    compilation: Boolean(p.compilation),
    comment: text(p.comment) || "",
    grouping: text(p.grouping) || "",
    sort_name: text(p.sortName) || "",
    sort_artist: text(p.sortArtist) || "",
    sort_album: text(p.sortAlbum) || "",
    sort_album_artist: text(p.sortAlbumArtist) || "",
    sort_composer: text(p.sortComposer) || "",
    volume_adjustment: Number(p.volumeAdjustment || 0),
    start_seconds: Number(p.start || 0),
    finish_seconds: Number(p.finish || 0),
    gapless: Boolean(p.gapless),
    eq: text(p.eq) || "",
    work: text(p.work) || "",
    movement: text(p.movement) || "",
    movement_number: Number(p.movementNumber || 0),
    movement_count: Number(p.movementCount || 0),
  };
  if (requestedFields && requestedFields.includes("lyrics")) full.lyrics = text(p.lyrics) || "";
  if (requestedFields === undefined || requestedFields === null) return full;
  const minimal = {persistent_id: full.persistent_id};
  requestedFields.forEach((field) => {
    if (Object.prototype.hasOwnProperty.call(full, field)) minimal[field] = full[field];
  });
  return minimal;
}

function tracksByIds(ids) {
  const wanted = {};
  ids.forEach((id) => { wanted[id] = true; });
  const found = {};
  const tracks = allLibraryTracks();
  for (let i = 0; i < tracks.length; i += 1) {
    const id = text(safe(() => tracks[i].persistentID(), null));
    if (wanted[id] && !found[id]) found[id] = tracks[i];
  }
  return found;
}

function mutablePlaylistById(id, allowFolder) {
  const item = playlistById(id);
  const summary = playlistJson(item, false);
  const allowed = summary.kind === "user" || (allowFolder && summary.kind === "folder");
  if (!allowed) {
    fail("READ_ONLY_PLAYLIST", "Only ordinary user playlists can be modified", {
      persistent_id: id,
      kind: summary.kind,
    });
  }
  return item;
}

function folderPlaylistById(id) {
  const item = mutablePlaylistById(id, true);
  if (playlistJson(item, false).kind !== "folder") {
    fail("INVALID_PARENT", "Playlist parent must be a folder playlist", {persistent_id: id});
  }
  return item;
}

function page(items, offset, limit) {
  return {items: items.slice(offset, offset + limit), total: items.length};
}

function health() {
  const running = music.running();
  return {
    platform: "macOS",
    music_running: running,
    music_version: running ? text(safe(() => music.version(), null)) : null,
    bridge: "JXA",
    writable_playlist_kinds: ["user", "folder"],
  };
}

function playerState() {
  const state = text(safe(() => music.playerState(), "stopped"));
  const current = state === "stopped" ? null : safe(() => trackJson(music.currentTrack()), null);
  const playlist = safe(() => music.currentPlaylist(), null);
  return {
    state: state,
    position_seconds: Number(safe(() => music.playerPosition(), 0)),
    volume: Number(safe(() => music.soundVolume(), 0)),
    mute: Boolean(safe(() => music.mute(), false)),
    shuffle_enabled: Boolean(safe(() => music.shuffleEnabled(), false)),
    shuffle_mode: text(safe(() => music.shuffleMode(), null)),
    repeat_mode: text(safe(() => music.songRepeat(), null)),
    eq_enabled: Boolean(safe(() => music.eqEnabled(), false)),
    current_track: current,
    current_playlist_id: playlist ? text(safe(() => playlist.persistentID(), null)) : null,
  };
}

function librarySummary() {
  const tracks = allLibraryTracks();
  const playlists = music.playlists();
  const counts = {library: 0, user: 0, folder: 0, smart: 0, genius: 0, subscription: 0, special: 0};
  for (let i = 0; i < playlists.length; i += 1) {
    const kind = playlistJson(playlists[i], false).kind;
    counts[kind] = (counts[kind] || 0) + 1;
  }
  return {track_count: tracks.length, playlist_count: playlists.length, playlists_by_kind: counts};
}

function listPlaylists(payload) {
  const raw = music.playlists();
  const values = [];
  for (let i = 0; i < raw.length; i += 1) {
    const value = playlistJson(raw[i], true);
    if (payload.kind && value.kind !== payload.kind) continue;
    if (payload.parent_id && value.parent_id !== payload.parent_id) continue;
    if (payload.root_only && value.parent_id !== null) continue;
    values.push(value);
  }
  values.sort((a, b) => a.name.localeCompare(b.name));
  return page(values, Number(payload.offset || 0), Number(payload.limit || 100));
}

function listPlaylistTracks(payload) {
  const playlist = playlistById(payload.playlist_id);
  const raw = playlist.tracks();
  const total = raw.length;
  const items = [];
  const start = Number(payload.offset || 0);
  const end = Math.min(total, start + Number(payload.limit || 100));
  for (let i = start; i < end; i += 1) items.push(trackJson(raw[i], payload.fields));
  return {items: items, total: total};
}

function matchesFilters(track, filters) {
  if (!filters) return true;
  if (filters.artist && !track.artist.toLowerCase().includes(filters.artist.toLowerCase())) return false;
  if (filters.album && !track.album.toLowerCase().includes(filters.album.toLowerCase())) return false;
  if (filters.genre && !track.genre.toLowerCase().includes(filters.genre.toLowerCase())) return false;
  if (filters.year_min !== undefined && track.year < filters.year_min) return false;
  if (filters.year_max !== undefined && track.year > filters.year_max) return false;
  if (filters.rating_min !== undefined && track.rating < filters.rating_min) return false;
  if (filters.played_count_min !== undefined && track.played_count < filters.played_count_min) return false;
  if (filters.played_count_max !== undefined && track.played_count > filters.played_count_max) return false;
  if (filters.unplayed !== undefined && track.unplayed !== filters.unplayed) return false;
  if (filters.favorited !== undefined && track.favorited !== filters.favorited) return false;
  return true;
}

function compareTracks(field, direction) {
  const factor = direction === "desc" ? -1 : 1;
  return (a, b) => {
    const av = a[field] === null ? "" : a[field];
    const bv = b[field] === null ? "" : b[field];
    if (typeof av === "string") return av.localeCompare(String(bv)) * factor;
    return (Number(av) - Number(bv)) * factor;
  };
}

function searchTracks(payload) {
  let raw = allLibraryTracks();
  if (payload.query) raw = music.search(libraryPlaylist(), {for: payload.query, only: "all"});
  const values = [];
  for (let i = 0; i < raw.length; i += 1) {
    const value = trackJson(raw[i], null);
    if (matchesFilters(value, payload.filters)) values.push(value);
  }
  const sort = payload.sort || "name";
  values.sort(compareTracks(sort, payload.direction || "asc"));
  const result = page(values, Number(payload.offset || 0), Number(payload.limit || 100));
  if (payload.fields && payload.fields.length) {
    result.items = result.items.map((item) => {
      const selected = {persistent_id: item.persistent_id};
      payload.fields.forEach((field) => {
        if (Object.prototype.hasOwnProperty.call(item, field)) selected[field] = item[field];
      });
      return selected;
    });
  }
  return result;
}

function getTracks(payload) {
  const found = tracksByIds(payload.track_ids || []);
  const items = [];
  const missing = [];
  (payload.track_ids || []).forEach((id) => {
    if (found[id]) items.push(trackJson(found[id], payload.fields));
    else missing.push(id);
  });
  return {items: items, missing_ids: missing};
}

function normalized(value) {
  return String(value || "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

function analyze(payload) {
  const raw = payload.playlist_id ? playlistById(payload.playlist_id).tracks() : allLibraryTracks();
  const tracks = [];
  for (let i = 0; i < raw.length; i += 1) tracks.push(trackJson(raw[i], null));
  const limit = Math.max(1, Math.min(Number(payload.limit || 100), 500));
  if (payload.kind === "duplicates") {
    const groups = {};
    tracks.forEach((track) => {
      const key = [normalized(track.name), normalized(track.artist), Math.round(track.duration_seconds)].join("|");
      if (!groups[key]) groups[key] = [];
      groups[key].push(track);
    });
    const duplicateGroups = Object.values(groups)
      .filter((group) => group.length > 1)
      .sort((a, b) => b.length - a.length)
      .slice(0, limit);
    return {kind: "duplicates", groups: duplicateGroups, group_count: duplicateGroups.length};
  }
  if (payload.kind === "stats") {
    const genres = {};
    const years = {};
    let duration = 0;
    let plays = 0;
    tracks.forEach((track) => {
      genres[track.genre || "Unknown"] = (genres[track.genre || "Unknown"] || 0) + 1;
      years[String(track.year || "Unknown")] = (years[String(track.year || "Unknown")] || 0) + 1;
      duration += track.duration_seconds;
      plays += track.played_count;
    });
    return {kind: "stats", track_count: tracks.length, duration_seconds: duration, total_plays: plays, genres: genres, years: years};
  }
  const predicates = {
    never_played: (track) => track.played_count === 0,
    favorited: (track) => track.favorited,
    recently_added: () => true,
    most_played: () => true,
    stale: () => true,
  };
  if (!predicates[payload.kind]) fail("VALIDATION_ERROR", "Unknown analysis kind");
  const sortConfig = {
    never_played: ["date_added", "desc"],
    favorited: ["name", "asc"],
    recently_added: ["date_added", "desc"],
    most_played: ["played_count", "desc"],
    stale: ["played_count", "asc"],
  }[payload.kind];
  const items = tracks.filter(predicates[payload.kind]).sort(compareTracks(sortConfig[0], sortConfig[1])).slice(0, limit);
  return {kind: payload.kind, items: items, total_considered: tracks.length};
}

function playbackTargets() {
  const devices = music.airplayDevices();
  const activeIds = {};
  safe(() => music.currentAirPlayDevices(), []).forEach((device) => {
    activeIds[text(safe(() => device.persistentID(), ""))] = true;
  });
  const outputs = [];
  for (let i = 0; i < devices.length; i += 1) {
    const p = properties(devices[i]);
    outputs.push({
      persistent_id: text(p.persistentID),
      name: text(p.name),
      kind: text(p.kind),
      available: Boolean(p.available),
      active: Boolean(p.active) || Boolean(activeIds[text(p.persistentID)]),
      supports_audio: Boolean(p.supportsAudio),
      supports_video: Boolean(p.supportsVideo),
      volume: Number(p.soundVolume || 0),
    });
  }
  const presets = music.eqPresets();
  const eq = [];
  const currentEq = safe(() => music.currentEQPreset(), null);
  const currentEqId = currentEq ? text(safe(() => currentEq.persistentID(), null)) : null;
  for (let i = 0; i < presets.length; i += 1) {
    const p = properties(presets[i]);
    eq.push({persistent_id: text(p.persistentID), name: text(p.name), active: text(p.persistentID) === currentEqId, modifiable: Boolean(p.modifiable)});
  }
  return {airplay_devices: outputs, eq_presets: eq};
}

function controlPlayback(payload) {
  const action = payload.action;
  if (action === "play") {
    if (payload.track_id) music.play(tracksByIds([payload.track_id])[payload.track_id] || fail("NOT_FOUND", "Track was not found"));
    else if (payload.playlist_id) music.play(playlistById(payload.playlist_id));
    else music.play();
  } else if (action === "pause") music.pause();
  else if (action === "toggle") music.playpause();
  else if (action === "stop") music.stop();
  else if (action === "next") music.nextTrack();
  else if (action === "previous") music.previousTrack();
  else if (action === "back") music.backTrack();
  else if (action === "seek") {
    if (payload.position_seconds === undefined) fail("VALIDATION_ERROR", "seek requires position_seconds");
    music.playerPosition = Number(payload.position_seconds);
  } else fail("VALIDATION_ERROR", "Unknown playback action", {action: action});
  return playerState();
}

function setPlaybackOptions(payload) {
  if (payload.volume !== undefined && payload.volume !== null) music.soundVolume = Number(payload.volume);
  if (payload.mute !== undefined && payload.mute !== null) music.mute = Boolean(payload.mute);
  if (payload.shuffle_enabled !== undefined && payload.shuffle_enabled !== null) music.shuffleEnabled = Boolean(payload.shuffle_enabled);
  if (payload.shuffle_mode) music.shuffleMode = payload.shuffle_mode;
  if (payload.repeat_mode) music.songRepeat = payload.repeat_mode;
  if (payload.eq_enabled !== undefined && payload.eq_enabled !== null) music.eqEnabled = Boolean(payload.eq_enabled);
  if (payload.eq_preset_id) {
    const presets = music.eqPresets();
    let found = null;
    for (let i = 0; i < presets.length; i += 1) {
      if (text(safe(() => presets[i].persistentID(), null)) === payload.eq_preset_id) found = presets[i];
    }
    if (!found) fail("NOT_FOUND", "EQ preset was not found");
    music.currentEQPreset = found;
  }
  if (payload.airplay_device_ids !== undefined && payload.airplay_device_ids !== null) {
    const wanted = {};
    payload.airplay_device_ids.forEach((id) => { wanted[id] = true; });
    const devices = music.airplayDevices();
    const selected = [];
    for (let i = 0; i < devices.length; i += 1) {
      const id = text(safe(() => devices[i].persistentID(), null));
      if (wanted[id]) selected.push(devices[i]);
    }
    if (selected.length !== payload.airplay_device_ids.length) fail("NOT_FOUND", "One or more AirPlay devices were not found");
    music.currentAirPlayDevices = selected;
  }
  return playerState();
}

function createPlaylist(name, description, folder, parentId) {
  const item = music.make({
    new: folder ? "folderPlaylist" : "userPlaylist",
    withProperties: {name: name},
  });
  if (description) item.description = description;
  if (parentId) music.move(item, {to: folderPlaylistById(parentId)});
  return item;
}

function addTracks(playlist, ids, skipExisting) {
  const found = tracksByIds(ids);
  const existing = {};
  if (skipExisting) {
    const current = playlist.tracks();
    for (let i = 0; i < current.length; i += 1) existing[text(safe(() => current[i].persistentID(), ""))] = true;
  }
  const added = [];
  const missing = [];
  ids.forEach((id) => {
    if (!found[id]) missing.push(id);
    else if (!skipExisting || !existing[id]) {
      music.duplicate(found[id], {to: playlist});
      added.push(id);
      existing[id] = true;
    }
  });
  return {added_ids: added, missing_ids: missing};
}

function managedTrash() {
  const playlists = music.playlists();
  for (let i = 0; i < playlists.length; i += 1) {
    if (
      text(safe(() => playlists[i].class(), "")) === "folderPlaylist"
      && text(safe(() => playlists[i].name(), "")) === TRASH_NAME
    ) return playlists[i];
  }
  return createPlaylist(TRASH_NAME, "", true, null);
}

function childPlaylists(parent) {
  const parentId = text(safe(() => parent.persistentID(), null));
  const playlists = music.playlists();
  const children = [];
  for (let i = 0; i < playlists.length; i += 1) {
    const candidateParent = safe(() => playlists[i].parent(), null);
    if (
      candidateParent
      && text(safe(() => candidateParent.persistentID(), null)) === parentId
    ) children.push(playlists[i]);
  }
  return children;
}

function removeManagedTrashIfEmpty(trash) {
  if (
    text(safe(() => trash.class(), "")) === "folderPlaylist"
    && text(safe(() => trash.name(), "")) === TRASH_NAME
    && childPlaylists(trash).length === 0
  ) {
    music.delete(trash);
    return true;
  }
  return false;
}

function updateTrack(track, fields) {
  const mapping = {
    name: "name", artist: "artist", album: "album", album_artist: "albumArtist", composer: "composer",
    genre: "genre", year: "year", bpm: "bpm", comment: "comment", grouping: "grouping", lyrics: "lyrics",
    track_number: "trackNumber", track_count: "trackCount", disc_number: "discNumber", disc_count: "discCount",
    sort_name: "sortName", sort_artist: "sortArtist", sort_album: "sortAlbum", sort_album_artist: "sortAlbumArtist",
    sort_composer: "sortComposer", compilation: "compilation", rating: "rating", favorited: "favorited",
    disliked: "disliked", enabled: "enabled", shufflable: "shufflable", volume_adjustment: "volumeAdjustment",
    start_seconds: "start", finish_seconds: "finish", gapless: "gapless", eq: "eq", work: "work",
    movement: "movement", movement_number: "movementNumber", movement_count: "movementCount",
  };
  Object.keys(fields).forEach((field) => {
    if (!mapping[field]) fail("FIELD_NOT_WRITABLE", "Track field is not writable", {field: field});
    track[mapping[field]] = fields[field] === null ? "" : fields[field];
  });
}

function snapshot(payload) {
  const playlistIds = {};
  const trackFields = {};
  (payload.operations || []).forEach((op) => {
    if (op.playlist_id) playlistIds[op.playlist_id] = true;
    if (op.parent_id) playlistIds[op.parent_id] = true;
    if (op.track_id) trackFields[op.track_id] = Object.keys(op.fields || {});
    (op.track_ids || []).forEach((id) => {
      if (!trackFields[id]) trackFields[id] = [];
    });
  });
  const playlists = {};
  Object.keys(playlistIds).forEach((id) => {
    const item = playlistById(id);
    const value = playlistJson(item, true);
    value.track_ids = [];
    const tracks = safe(() => item.tracks(), []);
    for (let i = 0; i < tracks.length; i += 1) value.track_ids.push(text(safe(() => tracks[i].persistentID(), null)));
    playlists[id] = value;
  });
  const found = tracksByIds(Object.keys(trackFields));
  const tracks = {};
  Object.keys(trackFields).forEach((id) => {
    if (!found[id]) fail("NOT_FOUND", "Track was not found", {persistent_id: id});
    tracks[id] = trackJson(found[id], trackFields[id]);
  });
  return {playlists: playlists, tracks: tracks};
}

function executeOperation(op) {
  if (op.type === "folder.create") {
    return {playlist: playlistJson(createPlaylist(op.name, "", true, op.parent_id), true)};
  }
  if (op.type === "playlist.create") {
    const playlist = createPlaylist(op.name, op.description, false, op.parent_id);
    const tracks = addTracks(playlist, op.track_ids || [], false);
    return {playlist: playlistJson(playlist, true), tracks: tracks};
  }
  if (op.type === "playlist.update") {
    const playlist = mutablePlaylistById(op.playlist_id, true);
    if (op.name !== undefined && op.name !== null) playlist.name = op.name;
    if (op.description !== undefined && op.description !== null) playlist.description = op.description;
    if (op.parent_id) music.move(playlist, {to: folderPlaylistById(op.parent_id)});
    else if (op.move_to_root) music.move(playlist, {to: librarySource()});
    return {playlist: playlistJson(playlist, true)};
  }
  if (op.type === "playlist.add_tracks") {
    const playlist = mutablePlaylistById(op.playlist_id, false);
    return addTracks(playlist, op.track_ids, op.skip_existing);
  }
  if (op.type === "playlist.remove_tracks") {
    const playlist = mutablePlaylistById(op.playlist_id, false);
    const wanted = {};
    op.track_ids.forEach((id) => { wanted[id] = true; });
    const removed = [];
    const tracks = playlist.tracks();
    for (let i = tracks.length - 1; i >= 0; i -= 1) {
      const id = text(safe(() => tracks[i].persistentID(), null));
      if (wanted[id] && (op.remove_all_occurrences || !removed.includes(id))) {
        music.delete(tracks[i]);
        removed.push(id);
      }
    }
    return {removed_ids: removed};
  }
  if (op.type === "playlist.archive") {
    const playlist = mutablePlaylistById(op.playlist_id, true);
    const trash = managedTrash();
    music.move(playlist, {to: trash});
    playlist.name = op.archived_name || (text(safe(() => playlist.name(), "Playlist")) + " [Archived]");
    return {playlist: playlistJson(playlist, true), trash_id: text(trash.persistentID())};
  }
  if (op.type === "playlist.restore") {
    const playlist = mutablePlaylistById(op.playlist_id, true);
    const previousParent = safe(() => playlist.parent(), null);
    playlist.name = op.original_name;
    if (op.original_parent_id) music.move(playlist, {to: folderPlaylistById(op.original_parent_id)});
    else music.move(playlist, {to: librarySource()});
    const trash_removed = previousParent ? removeManagedTrashIfEmpty(previousParent) : false;
    return {playlist: playlistJson(playlist, true), trash_removed: trash_removed};
  }
  if (op.type === "playlist.purge") {
    const playlist = mutablePlaylistById(op.playlist_id, true);
    const parent = safe(() => playlist.parent(), null);
    if (
      !parent
      || text(safe(() => parent.class(), "")) !== "folderPlaylist"
      || text(safe(() => parent.name(), "")) !== TRASH_NAME
    ) {
      fail("PURGE_REQUIRES_TRASH", "Only playlists inside the managed MCP Trash can be purged");
    }
    if (playlistJson(playlist, false).kind === "folder" && childPlaylists(playlist).length > 0) {
      fail("NONEMPTY_FOLDER", "A non-empty folder playlist cannot be purged");
    }
    music.delete(playlist);
    const trash_removed = removeManagedTrashIfEmpty(parent);
    return {purged_id: op.playlist_id, reversible: false, trash_removed: trash_removed};
  }
  if (op.type === "playlist.rebuild") {
    const original = mutablePlaylistById(op.playlist_id, false);
    const before = playlistJson(original, false);
    const replacement = createPlaylist(before.name + " [Rebuilding]", before.description, false, before.parent_id);
    const tracks = addTracks(replacement, op.track_ids, false);
    const trash = managedTrash();
    music.move(original, {to: trash});
    original.name = before.name + " [Archived]";
    replacement.name = before.name;
    return {playlist: playlistJson(replacement, true), archived_id: op.playlist_id, tracks: tracks, persistent_id_changed: true};
  }
  if (op.type === "track.update") {
    const found = tracksByIds([op.track_id]);
    if (!found[op.track_id]) fail("NOT_FOUND", "Track was not found", {persistent_id: op.track_id});
    updateTrack(found[op.track_id], op.fields);
    return {track: trackJson(found[op.track_id], Object.keys(op.fields))};
  }
  if (op.type === "track.download") {
    if (op.playlist_id) music.download(playlistById(op.playlist_id));
    const found = tracksByIds(op.track_ids || []);
    Object.keys(found).forEach((id) => music.download(found[id]));
    return {requested_track_ids: Object.keys(found), requested_playlist_id: op.playlist_id || null, reversible: false};
  }
  if (op.type === "file.import") {
    const destination = op.playlist_id ? mutablePlaylistById(op.playlist_id, false) : libraryPlaylist();
    const imported = music.add(op.paths.map((path) => Path(path)), {to: destination});
    const importedIds = [];
    for (let i = 0; i < imported.length; i += 1) importedIds.push(text(safe(() => imported[i].persistentID(), null)));
    return {imported_count: imported.length, imported_ids: importedIds, reversible: false};
  }
  if (op.type === "playlist.export") {
    const formats = {m3u: "M3U", xml: "XML", text: "Unicode text"};
    music.export(playlistById(op.playlist_id), {as: formats[op.format], to: Path(op.path)});
    return {path: op.path, format: op.format, reversible: false};
  }
  fail("VALIDATION_ERROR", "Unknown change operation", {type: op.type});
}

function dispatch(action, payload) {
  if (action === "health") return health();
  if (action === "player_state") return playerState();
  if (action === "library_summary") return librarySummary();
  if (action === "list_playlists") return listPlaylists(payload);
  if (action === "get_playlist") return playlistJson(playlistById(payload.playlist_id), true);
  if (action === "list_playlist_tracks") return listPlaylistTracks(payload);
  if (action === "search_tracks") return searchTracks(payload);
  if (action === "get_tracks") return getTracks(payload);
  if (action === "analyze") return analyze(payload);
  if (action === "playback_targets") return playbackTargets();
  if (action === "control_playback") return controlPlayback(payload);
  if (action === "set_playback_options") return setPlaybackOptions(payload);
  if (action === "snapshot") return snapshot(payload);
  if (action === "execute_operation") return executeOperation(payload.operation);
  fail("UNKNOWN_ACTION", "Unknown bridge action", {action: action});
}

function run(argv) {
  try {
    if (!argv.length) fail("INVALID_REQUEST", "Missing request payload");
    const request = decodeRequest(argv[0]);
    const data = dispatch(request.action, request.payload || {});
    return JSON.stringify({ok: true, data: data});
  } catch (error) {
    const message = text(error.message) || text(error) || "Music operation failed";
    const permissionDenied = message.toLowerCase().includes("not authorized") || message.includes("-1743");
    return JSON.stringify({
      ok: false,
      error: {
        code: permissionDenied ? "AUTOMATION_PERMISSION_DENIED" : (error.mcpCode || "MUSIC_ERROR"),
        message: message,
        details: error.mcpDetails || {},
      },
    });
  }
}
