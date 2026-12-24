"""Legal source discovery links for missing tracks.

This module intentionally creates legal search links only. It does not download
music, scrape private media, bypass DRM, or claim that a search result is safe.
The user must verify the provider page and download only files they are legally
allowed to use.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List
from urllib.parse import quote_plus

from app.playlist_parser import PlaylistTrack


@dataclass(frozen=True)
class LegalSource:
    provider: str
    url: str
    free_paid: str
    format_hint: str
    priority: int
    notes: str


def build_legal_sources(track: PlaylistTrack) -> List[LegalSource]:
    """Return legal source searches ordered by DJ usefulness and cost.

    Priority follows the app policy:
    free WAV, free AIFF, free FLAC, free MP3/M4A, paid WAV/AIFF, paid MP3/M4A.
    Most providers do not expose exact format/price from a generic search URL,
    so notes call out what the user should verify before downloading.
    """
    query = f"{track.artist} {track.title}".strip()
    encoded = quote_plus(query)
    official_encoded = quote_plus(f"{query} official free download")
    label_encoded = quote_plus(f"{query} label free download")
    cc_encoded = quote_plus(f"{query} creative commons")

    sources = [
        LegalSource(
            "Bandcamp free/name-your-price",
            f"https://bandcamp.com/search?q={encoded}",
            "Free / NYP / Paid",
            "WAV / AIFF / FLAC / MP3 if download is enabled",
            10,
            "Best legal first stop for lossless artist-controlled downloads; verify the track/version.",
        ),
        LegalSource(
            "SoundCloud official free download",
            f"https://soundcloud.com/search?q={encoded}",
            "Free if artist enables download",
            "Provider-dependent",
            20,
            "Use only official artist/label uploads with an enabled free download or official buy link.",
        ),
        LegalSource(
            "Hypeddit",
            f"https://hypeddit.com/search/{encoded}",
            "Free / gated free",
            "Provider-dependent",
            30,
            "Artist/label promo downloads can be legal; avoid reupload mirrors.",
        ),
        LegalSource(
            "The Artist Union",
            f"https://theartistunion.com/search?query={encoded}",
            "Free / gated free",
            "Provider-dependent",
            40,
            "Check that the upload is from the artist, label, or authorized distributor.",
        ),
        LegalSource(
            "Official artist website",
            f"https://www.google.com/search?q={official_encoded}",
            "Free / Paid",
            "Provider-dependent",
            50,
            "Searches for official artist pages, mailing-list downloads, and direct stores.",
        ),
        LegalSource(
            "Label free download page",
            f"https://www.google.com/search?q={label_encoded}",
            "Free / Paid",
            "Provider-dependent",
            60,
            "Searches for label-hosted promo/free-download pages.",
        ),
        LegalSource(
            "Creative Commons libraries",
            f"https://www.google.com/search?q={cc_encoded}",
            "Free",
            "WAV / FLAC / MP3 varies",
            70,
            "Only use tracks whose license allows your intended DJ/performance use.",
        ),
        LegalSource(
            "Beatport",
            f"https://www.beatport.com/search?q={encoded}",
            "Paid",
            "WAV / AIFF / MP3 store-dependent",
            100,
            "DJ-focused store; verify exact mix/version before purchase.",
        ),
        LegalSource(
            "Traxsource",
            f"https://www.traxsource.com/search?term={encoded}",
            "Paid",
            "WAV / AIFF / MP3 store-dependent",
            110,
            "DJ-focused store; verify exact mix/version before purchase.",
        ),
        LegalSource(
            "Juno Download",
            f"https://www.junodownload.com/search/?q%5Ball%5D%5B%5D={encoded}",
            "Paid",
            "WAV / AIFF / FLAC / MP3 store-dependent",
            120,
            "DJ-focused store; verify exact mix/version before purchase.",
        ),
        LegalSource(
            "Qobuz",
            f"https://www.qobuz.com/us-en/search?q={encoded}",
            "Paid",
            "FLAC / high-resolution store-dependent",
            130,
            "Good for lossless consumer downloads; catalog may vary by region.",
        ),
        LegalSource(
            "7digital",
            f"https://us.7digital.com/search?q={encoded}",
            "Paid",
            "MP3 / FLAC store-dependent",
            140,
            "Legal download store; verify exact version and format.",
        ),
        LegalSource(
            "iTunes / Apple",
            f"https://music.apple.com/us/search?term={encoded}",
            "Paid",
            "AAC / M4A",
            150,
            "Purchased iTunes files may be DRM-free, but Apple Music streams are not convertible.",
        ),
        LegalSource(
            "Amazon Music",
            f"https://www.amazon.com/s?k={encoded}",
            "Paid",
            "MP3 store-dependent",
            160,
            "Legal purchase search; verify it is a music download, not streaming-only.",
        ),
    ]
    return sorted(sources, key=lambda source: source.priority)


def best_legal_source(track: PlaylistTrack) -> LegalSource:
    return build_legal_sources(track)[0]


def search_urls(track: PlaylistTrack) -> dict[str, str]:
    """Backward-compatible label to URL mapping used by older UI/report code."""
    return {source.provider: source.url for source in build_legal_sources(track)}


def legal_source_row(track: PlaylistTrack) -> dict[str, str]:
    best = best_legal_source(track)
    return {
        "Title": track.title,
        "Artist": track.artist,
        "Best Source": best.provider,
        "Free/Paid": best.free_paid,
        "Format": best.format_hint,
        "URL": best.url,
        "Notes": best.notes,
    }
