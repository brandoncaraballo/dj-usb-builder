"""Playlist import helpers for Apple Music XML, CSV, and TXT exports."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import plistlib
import math
import re
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import unquote, urlparse

import pandas as pd


@dataclass
class PlaylistTrack:
    title: str
    artist: str = ""
    album: str = ""
    duration: Optional[float] = None
    playlist: str = ""
    source_hint: str = ""
    raw: Dict[str, Any] = field(default_factory=dict)

    @property
    def display_name(self) -> str:
        artist = self.artist.strip() or "Unknown Artist"
        title = self.title.strip() or "Unknown Title"
        return f"{artist} - {title}"


TITLE_COLUMNS = {"title", "song", "name", "track name", "track_title"}
FALLBACK_TITLE_COLUMNS = {"track"}
ARTIST_COLUMNS = {"artist", "artists", "artist name", "creator", "performer"}
ALBUM_COLUMNS = {"album", "album name", "release", "record"}
DURATION_COLUMNS = {"duration", "time", "length", "total time", "track time"}


def parse_playlist(path: Path) -> List[PlaylistTrack]:
    """Parse a playlist export from XML, CSV, or TXT."""
    path = Path(path).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"Playlist file does not exist: {path}")

    suffix = path.suffix.lower()
    if suffix == ".xml":
        tracks = _parse_apple_music_xml(path)
    elif suffix == ".csv":
        tracks = _parse_csv(path)
    elif suffix in {".txt", ".text"}:
        tracks = _parse_txt(path)
    else:
        raise ValueError("Supported playlist formats are XML, CSV, and TXT.")

    cleaned = [track for track in tracks if track.title.strip()]
    if not cleaned:
        raise ValueError("No usable songs were found in this playlist export.")
    return cleaned


def _parse_apple_music_xml(path: Path) -> List[PlaylistTrack]:
    with path.open("rb") as handle:
        data = plistlib.load(handle)

    tracks_by_id: Dict[int, Dict[str, Any]] = {}
    for key, value in data.get("Tracks", {}).items():
        if not isinstance(value, dict):
            continue
        track_id = value.get("Track ID", key)
        try:
            tracks_by_id[int(track_id)] = value
        except (TypeError, ValueError):
            continue

    playlist_rows: List[PlaylistTrack] = []
    for playlist in data.get("Playlists", []):
        if playlist.get("Master") or playlist.get("Folder"):
            continue
        items = playlist.get("Playlist Items") or []
        if not items:
            continue

        playlist_name = str(playlist.get("Name") or "")
        for item in items:
            try:
                track_id = int(item.get("Track ID"))
            except (TypeError, ValueError):
                continue
            raw = tracks_by_id.get(track_id)
            if raw is None:
                continue
            playlist_rows.append(_track_from_music_xml(raw, playlist_name))

    if playlist_rows:
        return playlist_rows

    # A full library export can omit explicit playlist rows. Fall back to tracks.
    return [_track_from_music_xml(raw, "") for raw in tracks_by_id.values()]


def _track_from_music_xml(raw: Dict[str, Any], playlist_name: str) -> PlaylistTrack:
    location = str(raw.get("Location") or "")
    source_hint = _file_url_to_path(location)
    return PlaylistTrack(
        title=str(raw.get("Name") or "").strip(),
        artist=str(raw.get("Artist") or raw.get("Album Artist") or "").strip(),
        album=str(raw.get("Album") or "").strip(),
        duration=_duration_to_seconds(raw.get("Total Time"), milliseconds=True),
        playlist=playlist_name,
        source_hint=source_hint,
        raw=raw,
    )


def _parse_csv(path: Path) -> List[PlaylistTrack]:
    try:
        frame = pd.read_csv(path)
    except Exception:
        # Some simple playlist exports have no header row.
        frame = pd.read_csv(path, header=None)

    if frame.empty:
        return []

    column_map = _infer_csv_columns(frame.columns)
    tracks: List[PlaylistTrack] = []
    for _, row in frame.iterrows():
        title = _safe_cell(row, column_map.get("title"))
        artist = _safe_cell(row, column_map.get("artist"))

        if not title and not artist and len(row.index) >= 1:
            parsed_artist, parsed_title = _split_artist_title(str(row.iloc[0]))
            artist = artist or parsed_artist
            title = title or parsed_title

        tracks.append(
            PlaylistTrack(
                title=title,
                artist=artist,
                album=_safe_cell(row, column_map.get("album")),
                duration=_duration_to_seconds(_safe_cell(row, column_map.get("duration"))),
                raw={str(key): _safe_cell(row, key) for key in row.index},
            )
        )
    return tracks


def _infer_csv_columns(columns: Iterable[Any]) -> Dict[str, Any]:
    columns = list(columns)
    if columns and all(isinstance(column, int) for column in columns):
        result: Dict[str, Any] = {"title": columns[0]}
        if len(columns) >= 2:
            result = {"artist": columns[0], "title": columns[1]}
        if len(columns) >= 3:
            result["album"] = columns[2]
        if len(columns) >= 4:
            result["duration"] = columns[3]
        return result

    normalized = {str(column).strip().lower(): column for column in columns}
    result: Dict[str, Any] = {}

    for normalized_name, original in normalized.items():
        if "title" not in result and normalized_name in TITLE_COLUMNS:
            result["title"] = original
        elif "artist" not in result and normalized_name in ARTIST_COLUMNS:
            result["artist"] = original
        elif "album" not in result and normalized_name in ALBUM_COLUMNS:
            result["album"] = original
        elif "duration" not in result and normalized_name in DURATION_COLUMNS:
            result["duration"] = original

    if "title" not in result:
        for normalized_name, original in normalized.items():
            if normalized_name in FALLBACK_TITLE_COLUMNS:
                result["title"] = original
                break

    if "title" not in result:
        first = next(iter(columns), None)
        if first is not None:
            result["title"] = first
    return result


def _parse_txt(path: Path) -> List[PlaylistTrack]:
    tracks: List[PlaylistTrack] = []
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line in handle:
            text = line.strip()
            if not text or text.startswith("#"):
                continue
            text = re.sub(r"^\s*\d+[\).\-\s]+", "", text).strip()
            artist, title = _split_artist_title(text)
            tracks.append(PlaylistTrack(title=title, artist=artist, raw={"line": line.rstrip()}))
    return tracks


def _split_artist_title(text: str) -> tuple[str, str]:
    text = text.strip()
    if " - " in text:
        artist, title = text.split(" - ", 1)
        return artist.strip(), title.strip()
    by_match = re.match(r"(.+?)\s+by\s+(.+)$", text, flags=re.IGNORECASE)
    if by_match:
        return by_match.group(2).strip(), by_match.group(1).strip()
    return "", text


def _safe_cell(row: Any, key: Any) -> str:
    if key is None:
        return ""
    try:
        value = row[key]
    except Exception:
        return ""
    if pd.isna(value):
        return ""
    return str(value).strip()


def _duration_to_seconds(value: Any, *, milliseconds: bool = False) -> Optional[float]:
    if value is None:
        return None
    text = str(value).strip()
    try:
        if ":" in text:
            seconds = 0.0
            for part in text.split(":"):
                seconds = seconds * 60 + float(part)
        else:
            seconds = float(text)
            if milliseconds or seconds > 10000:
                seconds /= 1000
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def _file_url_to_path(value: str) -> str:
    if not value:
        return ""
    if value.startswith("file://"):
        parsed = urlparse(value)
        return unquote(parsed.path)
    return value
