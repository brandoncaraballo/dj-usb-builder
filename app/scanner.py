"""Local audio scanner and metadata extraction."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from mutagen import File as MutagenFile


SUPPORTED_AUDIO_EXTENSIONS = {".wav", ".aiff", ".aif", ".flac", ".mp3", ".m4a"}
DRM_HINT_EXTENSIONS = {".m4p"}
SCAN_EXTENSIONS = SUPPORTED_AUDIO_EXTENSIONS | DRM_HINT_EXTENSIONS


@dataclass
class AudioFileRecord:
    path: Path
    title: str = ""
    artist: str = ""
    album: str = ""
    duration: Optional[float] = None
    extension: str = ""
    is_wav: bool = False
    is_drm_protected: bool = False
    metadata_error: str = ""

    @property
    def display_name(self) -> str:
        if self.artist and self.title:
            return f"{self.artist} - {self.title}"
        return self.path.stem


ProgressCallback = Callable[[int, str], None]


def default_scan_folders() -> List[Path]:
    home = Path.home()
    return [home / "Music", home / "Downloads", home / "Desktop"]


def external_drive_folders() -> List[Path]:
    volumes = Path("/Volumes")
    if not volumes.exists():
        return []

    folders: List[Path] = []
    for path in volumes.iterdir():
        try:
            if path.is_dir() and not path.name.startswith("."):
                folders.append(path)
        except OSError:
            continue
    return folders


def scan_audio_files(
    folders: Iterable[Path],
    progress_callback: Optional[ProgressCallback] = None,
) -> List[AudioFileRecord]:
    records: List[AudioFileRecord] = []
    seen_paths = set()
    count = 0

    for folder in _unique_existing_folders(folders):
        for root, dirs, files in os.walk(folder, onerror=lambda _: None):
            # Avoid obvious app/system bundles that are noisy and slow to walk.
            dirs[:] = [
                name
                for name in dirs
                if not name.startswith(".")
                and name not in {"Applications", "Library", "System", "node_modules", ".venv"}
                and not name.endswith(".app")
            ]
            for filename in files:
                suffix = Path(filename).suffix.lower()
                if suffix not in SCAN_EXTENSIONS:
                    continue
                path = Path(root) / filename
                if path.is_symlink() or path in seen_paths:
                    continue
                seen_paths.add(path)
                records.append(read_audio_file(path))
                count += 1
                if progress_callback and count % 25 == 0:
                    progress_callback(count, str(path))

    if progress_callback:
        progress_callback(count, "Scan complete")
    return records


def read_audio_file(path: Path) -> AudioFileRecord:
    path = Path(path)
    suffix = path.suffix.lower()
    record = AudioFileRecord(
        path=path,
        extension=suffix,
        is_wav=suffix == ".wav",
        is_drm_protected=is_drm_protected(path),
    )

    try:
        audio = MutagenFile(str(path), easy=True)
        if audio is not None:
            tags: Dict[str, object] = audio.tags or {}
            record.title = _first_tag(tags, ["title"]) or ""
            record.artist = _first_tag(tags, ["artist", "albumartist", "composer"]) or ""
            record.album = _first_tag(tags, ["album"]) or ""
            record.duration = getattr(getattr(audio, "info", None), "length", None)
    except Exception as exc:
        record.metadata_error = str(exc)

    if not record.title or not record.artist:
        artist, title = _split_stem(path.stem)
        record.artist = record.artist or artist
        record.title = record.title or title
    return record


def is_drm_protected(path: Path) -> bool:
    suffix = path.suffix.lower()
    if suffix in DRM_HINT_EXTENSIONS:
        return True
    if suffix not in {".m4a", ".mp4"}:
        return False

    try:
        with path.open("rb") as handle:
            head = handle.read(4 * 1024 * 1024).lower()
    except OSError:
        return False

    # FairPlay-protected MPEG-4 files commonly contain these atoms/markers.
    return any(marker in head for marker in (b"drms", b"fairplay", b"skcr", b"schi"))


def _first_tag(tags: Dict[str, object], keys: List[str]) -> str:
    for key in keys:
        value = tags.get(key)
        if isinstance(value, list) and value:
            return str(value[0]).strip()
        if isinstance(value, str):
            return value.strip()
    return ""


def _split_stem(stem: str) -> tuple[str, str]:
    if " - " in stem:
        artist, title = stem.split(" - ", 1)
        return artist.strip(), title.strip()
    return "", stem.strip()


def _unique_existing_folders(folders: Iterable[Path]) -> List[Path]:
    unique: List[Path] = []
    seen = set()
    for folder in folders:
        path = Path(folder).expanduser()
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved in seen or not resolved.exists() or not resolved.is_dir():
            continue
        seen.add(resolved)
        unique.append(resolved)
    return unique
