"""Copy and convert audio files into Rekordbox-friendly WAV files."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
from typing import Optional

from app.scanner import AudioFileRecord


class ConversionError(RuntimeError):
    pass


def ffmpeg_path() -> Optional[str]:
    return shutil.which("ffmpeg")


def ensure_wav(source: AudioFileRecord, destination: Path) -> None:
    """Copy existing WAV files or convert supported DRM-free files to WAV."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    if source.is_drm_protected:
        raise ConversionError("Apple Music/FairPlay DRM-protected files cannot be converted.")

    if source.is_wav:
        shutil.copy2(source.path, destination)
        return

    executable = ffmpeg_path()
    if executable is None:
        raise ConversionError("ffmpeg is not installed. Install it with: brew install ffmpeg")

    command = [
        executable,
        "-y",
        "-i",
        str(source.path),
        "-vn",
        "-map_metadata",
        "0",
        "-codec:a",
        "pcm_s16le",
        "-ar",
        "44100",
        str(destination),
    ]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode != 0:
        message = (
            completed.stderr.strip() or completed.stdout.strip() or "ffmpeg conversion failed."
        )
        raise ConversionError(message)
