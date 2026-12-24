"""CSV and HTML report writers."""

from __future__ import annotations

from html import escape
from pathlib import Path
from collections import Counter
from typing import Dict, List, Optional

import pandas as pd

from app.legal_search import build_legal_sources, legal_source_row
from app.playlist_parser import PlaylistTrack


REPORT_COLUMNS = ["Title", "Artist", "Status", "Confidence", "Source Path", "USB Path", "Notes"]
LEGAL_SOURCE_COLUMNS = ["Title", "Artist", "Best Source", "Free/Paid", "Format", "URL", "Notes"]
SUMMARY_COLUMNS = ["Metric", "Count", "Percentage", "Notes"]


def _safe_rows(rows: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Keep spreadsheet readers from evaluating untrusted playlist fields."""

    def literal(value: str) -> str:
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    return [{key: literal(value) for key, value in row.items()} for row in rows]


def write_csv_report(rows: List[Dict[str, str]], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(_safe_rows(rows), columns=REPORT_COLUMNS)
    frame.to_csv(path, index=False)
    return path


def build_progress_summary(
    rows: List[Dict[str, str]],
    project_root: Optional[Path] = None,
    playlist_path: Optional[Path] = None,
) -> Dict[str, object]:
    """Return progress counts, percentages, recommendations, and readiness checks."""
    total = len(rows)
    status_counts = Counter(row.get("Status", "") for row in rows)
    copied_to_usb = sum(1 for row in rows if row.get("USB Path"))
    converted = status_counts.get("Converted to WAV", 0)
    already_wav = status_counts.get("Found WAV", 0)
    missing = status_counts.get("Missing", 0)
    drm = status_counts.get("DRM Protected", 0)
    duplicates = status_counts.get("Duplicate Found", 0)
    errors = status_counts.get("Error", 0)
    low_confidence = sum(1 for row in rows if _is_low_confidence_row(row))
    matched_on_computer = sum(
        1
        for row in rows
        if row.get("Source Path") and row.get("Status") not in {"Missing", "DRM Protected"}
    )

    counts = {
        "total_songs": total,
        "matched_on_computer": matched_on_computer,
        "copied_to_usb": copied_to_usb,
        "converted_to_wav": converted,
        "already_wav": already_wav,
        "missing": missing,
        "drm_protected": drm,
        "duplicate_matches": duplicates,
        "low_confidence": low_confidence,
        "errors": errors,
    }
    percentages = {
        "playlist_completion": _percent(matched_on_computer, total),
        "usb_ready": _percent(copied_to_usb, total),
        "missing": _percent(missing, total),
        "drm_blocked": _percent(drm, total),
    }
    recommendations = recommended_next_steps(counts)
    readiness = rekordbox_readiness_check(rows, project_root, playlist_path)
    return {
        "counts": counts,
        "percentages": percentages,
        "recommendations": recommendations,
        "readiness": readiness,
        "status_message": final_status_message(counts, percentages),
    }


def final_status_message(counts: Dict[str, int], percentages: Dict[str, float]) -> str:
    total = counts.get("total_songs", 0)
    complete = counts.get("copied_to_usb", 0)
    missing_needs_files = counts.get("missing", 0) + counts.get("drm_protected", 0)
    ready = percentages.get("usb_ready", 0.0)
    if total and complete == total:
        return f"Exported {complete}/{total} playlist entries. Verify playback before your set."
    return (
        f"Exported {ready:.0f}% of playlist entries. "
        f"{complete}/{total} songs are complete. "
        f"{missing_needs_files} songs still need legal DRM-free files."
    )


def recommended_next_steps(counts: Dict[str, int]) -> List[str]:
    steps: List[str] = []
    if counts.get("missing", 0):
        steps.append(
            "Download legal free or paid DRM-free files for missing songs, then rescan Downloads, Music, Desktop, and the USB."
        )
    if counts.get("low_confidence", 0):
        steps.append(
            "Review low-confidence matches before building so the wrong remix, edit, mashup, or sample is not copied."
        )
    if counts.get("drm_protected", 0):
        steps.append("Replace DRM-protected Apple Music files with DRM-free versions you own.")
    if counts.get("copied_to_usb", 0) and counts.get("copied_to_usb", 0) == counts.get(
        "total_songs", 0
    ):
        steps.append("USB build is complete. It is ready to test in Rekordbox.")
    if not steps:
        steps.append(
            "Upload a playlist, scan your music folders, preview matches, then build the USB."
        )
    return steps


def rekordbox_readiness_check(
    rows: List[Dict[str, str]],
    project_root: Optional[Path],
    playlist_path: Optional[Path],
) -> Dict[str, Dict[str, object]]:
    project_root = Path(project_root) if project_root else None
    playlist_path = Path(playlist_path) if playlist_path else None
    wav_dir = project_root / "WAV" if project_root else None
    playlist_dir = project_root / "Playlists" if project_root else None
    missing_dir = project_root / "Missing Songs" if project_root else None
    reports_dir = project_root / "Reports" if project_root else None

    wav_files = [
        path
        for path in (wav_dir.iterdir() if wav_dir and wav_dir.exists() else [])
        if path.is_file() and not path.name.startswith("._")
    ]
    exported_non_wavs = [path for path in wav_files if path.suffix.lower() != ".wav"]
    duplicate_names = len([path.name.lower() for path in wav_files]) != len(
        {path.name.lower() for path in wav_files}
    )
    missing_reported = not rows or any(
        row.get("Status") in {"Missing", "DRM Protected", "Error"} for row in rows
    )
    missing_report_exists = bool(
        reports_dir
        and (reports_dir / "Missing_Songs_Legal_Search.html").exists()
        and (reports_dir / "Missing_Report.csv").exists()
    )
    required_folders = [wav_dir, playlist_dir, missing_dir, reports_dir]
    folder_structure_exists = all(
        folder and folder.exists() and folder.is_dir() for folder in required_folders
    )

    return {
        "all_usb_files_wav": {
            "passed": bool(wav_files) and not exported_non_wavs,
            "notes": "No audio files found."
            if not wav_files
            else "All files have a WAV extension."
            if not exported_non_wavs
            else f"{len(exported_non_wavs)} exported audio files are not WAV.",
        },
        "playlist_file_exists": {
            "passed": bool(playlist_path and playlist_path.exists()),
            "notes": "M3U8 playlist file exists."
            if playlist_path and playlist_path.exists()
            else "M3U8 playlist file is missing.",
        },
        "duplicate_filenames_handled": {
            "passed": not duplicate_names,
            "notes": "No duplicate WAV filenames detected."
            if not duplicate_names
            else "Duplicate WAV filenames were detected.",
        },
        "missing_songs_reported": {
            "passed": missing_report_exists if missing_reported else True,
            "notes": "Missing/blocked songs are clearly reported."
            if (missing_report_exists or not missing_reported)
            else "Missing report files are incomplete.",
        },
        "usb_folder_structure_exists": {
            "passed": folder_structure_exists,
            "notes": "USB folder structure exists."
            if folder_structure_exists
            else "USB folder structure is incomplete.",
        },
    }


def write_final_summary_reports(
    rows: List[Dict[str, str]],
    reports_dir: Path,
    project_root: Path,
    playlist_path: Path,
) -> Dict[str, object]:
    reports_dir = Path(reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    summary = build_progress_summary(rows, project_root, playlist_path)
    csv_path = reports_dir / "DJ_USB_Builder_Final_Summary.csv"
    html_path = reports_dir / "DJ_USB_Builder_Final_Summary.html"
    _summary_rows(summary).to_csv(csv_path, index=False)
    _write_summary_html(summary, html_path)
    summary["csv_path"] = csv_path
    summary["html_path"] = html_path
    return summary


def write_split_reports(rows: List[Dict[str, str]], reports_dir: Path) -> Dict[str, Path]:
    """Write focused CSVs for the build review workflow."""
    reports_dir = Path(reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)

    groups = {
        "matched": ("Matched_Report.csv", lambda row: row.get("USB Path", "") != ""),
        "missing": ("Missing_Report.csv", lambda row: row.get("Status") == "Missing"),
        "drm": ("DRM_Protected_Report.csv", lambda row: row.get("Status") == "DRM Protected"),
        "duplicates": ("Duplicate_Report.csv", lambda row: row.get("Status") == "Duplicate Found"),
        "low_confidence_review": (
            "Low_Confidence_Review_Report.csv",
            lambda row: _is_low_confidence_row(row),
        ),
    }
    paths: Dict[str, Path] = {}
    for name, (filename, predicate) in groups.items():
        path = reports_dir / filename
        filtered_rows = [row for row in rows if predicate(row)]
        write_csv_report(filtered_rows, path)
        paths[name] = path
    return paths


def write_legal_source_csv(tracks: List[PlaylistTrack], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [legal_source_row(track) for track in tracks]
    pd.DataFrame(_safe_rows(rows), columns=LEGAL_SOURCE_COLUMNS).to_csv(path, index=False)
    return path


def write_missing_html(tracks: List[PlaylistTrack], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    rows = []
    for track in tracks:
        sources = build_legal_sources(track)
        best = sources[0]
        buttons = []
        for source in sources:
            buttons.append(
                f'<a class="button" href="{escape(source.url)}">{escape(source.provider)}</a>'
            )
        rows.append(
            f"""
            <article class="song-card">
              <h2>{escape(track.title or "Unknown Title")}</h2>
              <p>{escape(track.artist or "Unknown Artist")}</p>
              <dl>
                <dt>Best legal starting point</dt>
                <dd>{escape(best.provider)}</dd>
                <dt>Free/Paid</dt>
                <dd>{escape(best.free_paid)}</dd>
                <dt>Format</dt>
                <dd>{escape(best.format_hint)}</dd>
              </dl>
              <div class="buttons">{"".join(buttons)}</div>
            </article>
            """
        )

    body = "\n".join(rows) or "<p>No missing songs. You are ready to DJ.</p>"
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>DJ USB Builder Missing Songs</title>
  <style>
    :root {{
      --ink: #2f2623;
      --muted: #7d665b;
      --cream: #f7eee8;
      --card: #fffaf7;
      --clay: #b88772;
      --line: #ead7cc;
    }}
    body {{
      margin: 0;
      background: var(--cream);
      color: var(--ink);
      font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Helvetica Neue", sans-serif;
    }}
    header {{
      padding: 40px 7vw 20px;
    }}
    h1 {{
      margin: 0 0 8px;
      font-size: clamp(32px, 5vw, 56px);
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
      gap: 18px;
      padding: 20px 7vw 48px;
    }}
    .song-card {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 24px;
      padding: 22px;
      box-shadow: 0 18px 45px rgba(92, 64, 51, 0.10);
    }}
    .song-card h2 {{
      margin: 0 0 6px;
      font-size: 22px;
    }}
    .song-card p {{
      margin: 0 0 18px;
      color: var(--muted);
    }}
    dl {{
      display: grid;
      grid-template-columns: 110px 1fr;
      gap: 6px 12px;
      margin: 0 0 18px;
      font-size: 13px;
    }}
    dt {{
      color: var(--muted);
      font-weight: 700;
    }}
    dd {{
      margin: 0;
    }}
    .buttons {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
    }}
    .button {{
      border-radius: 999px;
      background: var(--ink);
      color: #fff8f4;
      padding: 9px 13px;
      text-decoration: none;
      font-size: 13px;
      font-weight: 700;
    }}
  </style>
</head>
<body>
  <header>
    <h1>Missing Songs</h1>
    <p>Use these links to find legal, DRM-free copies for your DJ USB. Do not use stream rips, DRM bypasses, or unauthorized uploads.</p>
  </header>
  <main class="grid">{body}</main>
</body>
</html>
"""
    path.write_text(html, encoding="utf-8")
    return path


def _is_low_confidence_row(row: Dict[str, str]) -> bool:
    try:
        confidence = float(str(row.get("Confidence", "0")).replace("%", ""))
    except ValueError:
        confidence = 0.0
    notes = row.get("Notes", "").lower()
    return confidence and confidence < 82.0 or "low-confidence" in notes or "not approved" in notes


def _summary_rows(summary: Dict[str, object]) -> pd.DataFrame:
    counts = summary["counts"]
    percentages = summary["percentages"]
    readiness = summary["readiness"]
    rows = [
        (
            "Total songs in playlist",
            counts["total_songs"],
            "100.0%" if counts["total_songs"] else "0.0%",
            "Imported playlist rows.",
        ),
        (
            "Songs matched on computer",
            counts["matched_on_computer"],
            f"{percentages['playlist_completion']:.1f}%",
            "Rows with a local source candidate.",
        ),
        (
            "Songs copied to USB",
            counts["copied_to_usb"],
            f"{percentages['usb_ready']:.1f}%",
            "Rows with a WAV destination on the USB.",
        ),
        (
            "Songs converted to WAV",
            counts["converted_to_wav"],
            f"{_percent(counts['converted_to_wav'], counts['total_songs']):.1f}%",
            "DRM-free non-WAV files converted with ffmpeg.",
        ),
        (
            "Songs already WAV",
            counts["already_wav"],
            f"{_percent(counts['already_wav'], counts['total_songs']):.1f}%",
            "Existing WAV files copied directly.",
        ),
        (
            "Songs missing",
            counts["missing"],
            f"{percentages['missing']:.1f}%",
            "Need legal DRM-free source files.",
        ),
        (
            "Songs DRM protected",
            counts["drm_protected"],
            f"{percentages['drm_blocked']:.1f}%",
            "Must be replaced with DRM-free versions.",
        ),
        (
            "Duplicate matches",
            counts["duplicate_matches"],
            f"{_percent(counts['duplicate_matches'], counts['total_songs']):.1f}%",
            "Duplicate source/candidate rows detected.",
        ),
        (
            "Low-confidence matches",
            counts["low_confidence"],
            f"{_percent(counts['low_confidence'], counts['total_songs']):.1f}%",
            "Review before copying.",
        ),
    ]
    for label, result in readiness.items():
        rows.append(
            (
                f"Readiness: {label.replace('_', ' ').title()}",
                1 if result["passed"] else 0,
                "100.0%" if result["passed"] else "0.0%",
                str(result["notes"]),
            )
        )
    return pd.DataFrame(rows, columns=SUMMARY_COLUMNS)


def _write_summary_html(summary: Dict[str, object], path: Path) -> Path:
    counts = summary["counts"]
    percentages = summary["percentages"]
    readiness = summary["readiness"]
    steps = summary["recommendations"]
    completion = percentages["usb_ready"]
    step_items = "".join(f"<li>{escape(step)}</li>" for step in steps)
    readiness_items = "".join(
        f"<li><strong>{escape(name.replace('_', ' ').title())}</strong>: "
        f"{'Passed' if result['passed'] else 'Needs attention'} - {escape(str(result['notes']))}</li>"
        for name, result in readiness.items()
    )
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>DJ USB Builder Final Summary</title>
  <style>
    :root {{
      --ink: #2f2623;
      --muted: #7d665b;
      --cream: #f7eee8;
      --card: #fffaf7;
      --clay: #b88772;
      --line: #ead7cc;
      --rose: #f0d3c6;
    }}
    body {{
      margin: 0;
      background: var(--cream);
      color: var(--ink);
      font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Helvetica Neue", sans-serif;
    }}
    main {{
      max-width: 1080px;
      margin: 0 auto;
      padding: 42px 24px 56px;
    }}
    h1 {{
      margin: 0 0 8px;
      font-size: clamp(34px, 6vw, 64px);
    }}
    .lead {{
      color: var(--muted);
      font-size: 18px;
      margin: 0 0 26px;
    }}
    .bar {{
      height: 18px;
      border-radius: 999px;
      background: var(--rose);
      overflow: hidden;
      border: 1px solid var(--line);
    }}
    .bar span {{
      display: block;
      height: 100%;
      width: {completion:.1f}%;
      background: var(--ink);
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
      gap: 14px;
      margin: 24px 0;
    }}
    .card {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 22px;
      padding: 18px;
      box-shadow: 0 18px 45px rgba(92, 64, 51, 0.10);
    }}
    .metric {{
      color: var(--muted);
      font-weight: 800;
      font-size: 13px;
      text-transform: uppercase;
    }}
    .value {{
      margin-top: 8px;
      font-size: 34px;
      font-weight: 900;
    }}
    section {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 22px;
      padding: 22px;
      margin-top: 18px;
    }}
    li {{
      margin: 9px 0;
    }}
  </style>
</head>
<body>
  <main>
    <h1>DJ USB Builder Final Summary</h1>
    <p class="lead">{escape(summary["status_message"])}</p>
    <div class="bar" aria-label="USB readiness"><span></span></div>
    <div class="grid">
      <div class="card"><div class="metric">Completion</div><div class="value">{completion:.0f}%</div></div>
      <div class="card"><div class="metric">Matched Songs</div><div class="value">{counts["matched_on_computer"]}</div></div>
      <div class="card"><div class="metric">Missing Songs</div><div class="value">{counts["missing"]}</div></div>
      <div class="card"><div class="metric">DRM Protected</div><div class="value">{counts["drm_protected"]}</div></div>
    </div>
    <section>
      <h2>Recommended Next Steps</h2>
      <ul>{step_items}</ul>
    </section>
    <section>
      <h2>Rekordbox Readiness Check</h2>
      <ul>{readiness_items}</ul>
    </section>
  </main>
</body>
</html>
"""
    path.write_text(html, encoding="utf-8")
    return path


def _percent(value: int, total: int) -> float:
    if not total:
        return 0.0
    return round((value / total) * 100, 1)
