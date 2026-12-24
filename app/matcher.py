"""Fuzzy matching between playlist rows and local audio files."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
import unicodedata
from typing import List, Optional

from rapidfuzz import fuzz

from app.playlist_parser import PlaylistTrack
from app.scanner import AudioFileRecord


MIN_MATCH_SCORE = 75.0
LOW_CONFIDENCE_SCORE = 82.0
DUPLICATE_SCORE_GAP = 3.0

STATUS_FOUND_WAV = "Found WAV"
STATUS_CONVERTED = "Converted to WAV"
STATUS_MISSING = "Missing"
STATUS_DRM = "DRM Protected"
STATUS_DUPLICATE = "Duplicate Found"
STATUS_ERROR = "Error"


@dataclass
class MatchCandidate:
    source: AudioFileRecord
    score: float
    notes: str = ""


@dataclass
class MatchResult:
    track: PlaylistTrack
    status: str
    confidence: float = 0.0
    source: Optional[AudioFileRecord] = None
    candidates: List[MatchCandidate] = field(default_factory=list)
    notes: str = ""
    approved: bool = False
    usb_path: str = ""
    review_threshold: float = LOW_CONFIDENCE_SCORE

    @property
    def needs_confirmation(self) -> bool:
        return (
            self.source is not None
            and self.status not in {STATUS_MISSING, STATUS_DRM, STATUS_ERROR}
            and (self.status == STATUS_DUPLICATE or self.confidence < self.review_threshold)
        )


def match_tracks(
    tracks: List[PlaylistTrack],
    files: List[AudioFileRecord],
    min_score: float = MIN_MATCH_SCORE,
    low_confidence_score: float = LOW_CONFIDENCE_SCORE,
) -> List[MatchResult]:
    results: List[MatchResult] = []

    for track in tracks:
        candidates = _rank_candidates(track, files)
        strong_candidates = [candidate for candidate in candidates if candidate.score >= min_score]
        usable_candidates = [
            candidate for candidate in strong_candidates if not candidate.source.is_drm_protected
        ]
        drm_candidates = [
            candidate for candidate in strong_candidates if candidate.source.is_drm_protected
        ]

        if usable_candidates:
            best = usable_candidates[0]
            same_score_candidates = [
                candidate
                for candidate in usable_candidates[1:]
                if best.score - candidate.score <= DUPLICATE_SCORE_GAP
            ]
            duplicate_count = len(same_score_candidates)
            status = STATUS_DUPLICATE if duplicate_count else _operation_status(best.source)
            notes = ""
            if duplicate_count:
                notes = "Close matches. Verify the suggested source before approving."
            elif best.score < low_confidence_score:
                notes = "Low-confidence match; confirm before building."

            results.append(
                MatchResult(
                    track=track,
                    status=status,
                    confidence=best.score,
                    source=best.source,
                    candidates=usable_candidates[:5],
                    notes=notes,
                    approved=not duplicate_count and best.score >= low_confidence_score,
                    review_threshold=low_confidence_score,
                )
            )
            continue

        if drm_candidates:
            best_drm = drm_candidates[0]
            results.append(
                MatchResult(
                    track=track,
                    status=STATUS_DRM,
                    confidence=round(best_drm.score, 1),
                    source=best_drm.source,
                    candidates=drm_candidates[:5],
                    notes="Matched file appears to be Apple Music/FairPlay DRM protected.",
                    approved=False,
                )
            )
            continue

        results.append(
            MatchResult(
                track=track,
                status=STATUS_MISSING,
                confidence=round(strong_candidates[0].score, 1) if strong_candidates else 0.0,
                candidates=strong_candidates[:5],
                notes="No local DRM-free audio file matched this playlist row.",
                approved=False,
            )
        )

    return results


def _rank_candidates(track: PlaylistTrack, files: List[AudioFileRecord]) -> List[MatchCandidate]:
    candidates: List[MatchCandidate] = []
    for source in files:
        score = _score_track_against_file(track, source)
        candidates.append(MatchCandidate(source=source, score=score))
    candidates.sort(key=lambda candidate: candidate.score, reverse=True)
    return candidates


def _operation_status(source: AudioFileRecord) -> str:
    return STATUS_FOUND_WAV if source.is_wav else STATUS_CONVERTED


def _score_track_against_file(track: PlaylistTrack, source: AudioFileRecord) -> float:
    track_title = _normalize(track.title)
    track_artist = _normalize(track.artist)
    track_album = _normalize(track.album)
    source_title = _normalize(source.title or source.path.stem)
    source_artist = _normalize(source.artist)
    source_album = _normalize(source.album)
    stem = _normalize(source.path.stem)

    title_score = max(
        fuzz.token_set_ratio(track_title, source_title),
        fuzz.partial_ratio(track_title, source_title),
        fuzz.token_set_ratio(track_title, stem),
    )

    if track_artist and source_artist:
        artist_score = max(
            fuzz.token_set_ratio(track_artist, source_artist),
            fuzz.partial_ratio(track_artist, source_artist),
            fuzz.token_set_ratio(track_artist, stem),
        )
    elif track_artist:
        artist_score = fuzz.token_set_ratio(track_artist, stem)
    else:
        artist_score = 80.0

    combined = f"{track.artist} {track.title}".strip()
    source_combined = f"{source.artist} {source.title} {source.path.stem}".strip()
    combined_score = fuzz.WRatio(_normalize(combined), _normalize(source_combined))
    album_score = (
        fuzz.token_set_ratio(track_album, source_album) if track_album and source_album else 75.0
    )
    duration_score = _duration_score(track.duration, source.duration)

    return round(
        (title_score * 0.45)
        + (artist_score * 0.28)
        + (album_score * 0.10)
        + (duration_score * 0.07)
        + (combined_score * 0.10),
        2,
    )


def _normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.lower()
    value = re.sub(r"\b(feat|ft|featuring)\.?\b.*$", "", value)
    value = re.sub(r"\b(remaster(ed)?|radio edit|original mix|explicit|clean)\b", " ", value)
    value = re.sub(r"[\(\)\[\]\{\}]", " ", value)
    value = re.sub(r"[\W_]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _duration_score(track_duration: Optional[float], source_duration: Optional[float]) -> float:
    if not track_duration or not source_duration:
        return 75.0
    difference = abs(float(track_duration) - float(source_duration))
    if difference <= 2:
        return 100.0
    if difference <= 5:
        return 92.0
    if difference <= 10:
        return 75.0
    if difference <= 20:
        return 50.0
    return 20.0
