"""USB folder creation, WAV export, playlist export, and report orchestration."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Callable, Dict, List, Optional

from app.converter import ConversionError, ensure_wav
from app.matcher import (
    MatchResult,
    STATUS_DRM,
    STATUS_DUPLICATE,
    STATUS_ERROR,
    STATUS_FOUND_WAV,
    STATUS_MISSING,
)
from app.playlist_parser import PlaylistTrack
from app.reports import (
    write_csv_report,
    write_final_summary_reports,
    write_legal_source_csv,
    write_missing_html,
    write_split_reports,
)


BuildProgressCallback = Callable[[int, int, str], None]


def build_usb(
    matches: List[MatchResult],
    usb_root: Path,
    progress_callback: Optional[BuildProgressCallback] = None,
) -> Dict[str, object]:
    """Create the DJ_USB_Builder folder structure and export approved matches."""
    usb_root = Path(usb_root).expanduser()
    if not usb_root.exists() or not usb_root.is_dir():
        raise FileNotFoundError(f"USB destination does not exist: {usb_root}")

    project_root = usb_root / "DJ_USB_Builder"
    wav_dir = project_root / "WAV"
    playlist_dir = project_root / "Playlists"
    missing_dir = project_root / "Missing Songs"
    reports_dir = project_root / "Reports"
    for folder in (wav_dir, playlist_dir, missing_dir, reports_dir):
        folder.mkdir(parents=True, exist_ok=True)

    rows: List[Dict[str, str]] = []
    playlist_entries: List[str] = ["#EXTM3U"]
    missing_tracks: List[PlaylistTrack] = []
    used_sources: Dict[Path, Path] = {}

    total = max(len(matches), 1)
    for index, match in enumerate(matches, start=1):
        if progress_callback:
            progress_callback(index, total, f"Processing {match.track.display_name}")

        match.usb_path = ""
        row = _build_row(match)
        source = match.source
        if match.status == STATUS_MISSING or source is None:
            missing_tracks.append(match.track)
            rows.append(row)
            continue

        if match.status == STATUS_DRM or source.is_drm_protected:
            row["Status"] = STATUS_DRM
            row["Notes"] = row["Notes"] or "DRM protected / cannot convert."
            missing_tracks.append(match.track)
            rows.append(row)
            continue

        if not match.approved:
            row["Status"] = STATUS_ERROR
            row["Notes"] = _append_note(
                row["Notes"],
                "Skipped because the match was not approved in the preview step.",
            )
            missing_tracks.append(match.track)
            rows.append(row)
            continue

        resolved_source = source.path.resolve()
        try:
            if resolved_source in used_sources:
                destination = used_sources[resolved_source]
                row["Status"] = STATUS_DUPLICATE
                row["USB Path"] = str(destination)
                row["Notes"] = "Duplicate playlist row; file was already copied once."
            else:
                destination = _unique_destination(
                    wav_dir, _rekordbox_filename(match.track.artist, match.track.title)
                )
                ensure_wav(source, destination)
                used_sources[resolved_source] = destination
                row["Status"] = _final_success_status(match)
                row["USB Path"] = str(destination)
                if match.status == STATUS_DUPLICATE:
                    row["Notes"] = _append_note(
                        row["Notes"],
                        "Duplicate candidates existed; highest-confidence source was used.",
                    )

            match.usb_path = row["USB Path"]
            _append_playlist_entry(
                playlist_entries, playlist_dir, Path(row["USB Path"]), match.track
            )
        except (ConversionError, OSError) as exc:
            row["Status"] = STATUS_ERROR
            row["Notes"] = str(exc)
            missing_tracks.append(match.track)

        rows.append(row)

    m3u_path = playlist_dir / "DJ_USB_Builder_Playlist.m3u8"
    m3u_path.write_text("\n".join(playlist_entries) + "\n", encoding="utf-8")

    report_path = reports_dir / "DJ_USB_Builder_Report.csv"
    write_csv_report(rows, report_path)
    split_report_paths = write_split_reports(rows, reports_dir)

    missing_html_path = reports_dir / "Missing_Songs_Legal_Search.html"
    write_missing_html(missing_tracks, missing_html_path)
    legal_source_csv_path = reports_dir / "Legal_Source_Search_Links.csv"
    write_legal_source_csv(missing_tracks, legal_source_csv_path)
    final_summary = write_final_summary_reports(rows, reports_dir, project_root, m3u_path)

    return {
        "project_root": project_root,
        "wav_dir": wav_dir,
        "playlist_path": m3u_path,
        "report_path": report_path,
        "split_report_paths": split_report_paths,
        "missing_html_path": missing_html_path,
        "legal_source_csv_path": legal_source_csv_path,
        "final_summary": final_summary,
        "final_summary_csv_path": final_summary["csv_path"],
        "final_summary_html_path": final_summary["html_path"],
        "status_message": final_summary["status_message"],
        "rows": rows,
        "exported_count": sum(1 for row in rows if row["USB Path"]),
        "missing_count": len(missing_tracks),
    }


def _build_row(match: MatchResult) -> Dict[str, str]:
    return {
        "Title": match.track.title,
        "Artist": match.track.artist,
        "Status": match.status,
        "Confidence": f"{match.confidence:.1f}",
        "Source Path": str(match.source.path) if match.source else "",
        "USB Path": match.usb_path,
        "Notes": match.notes,
    }


def _final_success_status(match: MatchResult) -> str:
    if match.status == STATUS_DUPLICATE:
        return STATUS_DUPLICATE
    if match.source and match.source.is_wav:
        return STATUS_FOUND_WAV
    return "Converted to WAV"


def _append_playlist_entry(
    entries: List[str], playlist_dir: Path, destination: Path, track: PlaylistTrack
) -> None:
    if not destination:
        return
    try:
        relative = destination.relative_to(playlist_dir)
    except ValueError:
        relative = Path("..") / "WAV" / destination.name

    duration = int(track.duration or -1)
    title = f"{track.artist} - {track.title}".strip(" -")
    title = " ".join(title.splitlines())
    entries.append(f"#EXTINF:{duration},{title}")
    entries.append(relative.as_posix())


def _rekordbox_filename(artist: str, title: str) -> str:
    artist_part = _safe_filename_part(artist or "Unknown Artist")
    title_part = _safe_filename_part(title or "Unknown Title")
    return f"{artist_part} - {title_part}.wav"


def _safe_filename_part(value: str) -> str:
    value = re.sub(r"[\\/:*?\"<>|]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value[:120] or "Unknown"


def _unique_destination(folder: Path, filename: str) -> Path:
    destination = folder / filename
    if not destination.exists():
        return destination

    stem = destination.stem
    suffix = destination.suffix
    counter = 2
    while True:
        candidate = folder / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def _append_note(existing: str, note: str) -> str:
    if not existing:
        return note
    return f"{existing} {note}"
