import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.matcher import match_tracks, STATUS_DUPLICATE, STATUS_DRM, STATUS_MISSING
from app.playlist_parser import PlaylistTrack, parse_playlist
from app.scanner import AudioFileRecord
from app.usb_builder import build_usb


class PipelineTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.song = PlaylistTrack("Night Bus", "Test Artist")
        self.source = AudioFileRecord(
            self.root / "one.wav", "Night Bus", "Test Artist", is_wav=True
        )

    def test_close_versions_require_review(self):
        other = AudioFileRecord(self.root / "two.wav", "Night Bus", "Test Artist", is_wav=True)
        (match,) = match_tracks([self.song], [self.source, other])
        self.assertEqual(match.status, STATUS_DUPLICATE)
        self.assertTrue(match.needs_confirmation)
        self.assertFalse(match.approved)

    def test_threshold_is_consistent_with_review(self):
        (match,) = match_tracks([self.song], [self.source], low_confidence_score=99)
        self.assertFalse(match.approved)
        self.assertTrue(match.needs_confirmation)

    def test_unicode_metadata(self):
        track = PlaylistTrack("東京", "楽団")
        source = AudioFileRecord(Path("test.wav"), track.title, track.artist)
        self.assertTrue(match_tracks([track], [source])[0].approved)

    @patch("app.usb_builder.ensure_wav")
    def test_drm_and_missing_do_not_export(self, export):
        self.source.is_drm_protected = True
        matches = match_tracks([self.song, PlaylistTrack("=123")], [self.source])
        self.assertEqual([m.status for m in matches], [STATUS_DRM, STATUS_MISSING])
        result = build_usb(matches, self.root)
        export.assert_not_called()
        with result["report_path"].open() as report:
            self.assertEqual(list(csv.DictReader(report))[1]["Title"], "'=123")

    @patch("app.usb_builder.ensure_wav")
    def test_repeated_track_and_rebuild(self, export):
        playlist = self.root / "demo.csv"
        playlist.write_text("Title,Artist\nNight Bus,Test Artist\nNight Bus,Test Artist\n")
        matches = match_tracks(parse_playlist(playlist), [self.source])
        first = build_usb(matches, self.root)
        export.assert_called_once()
        self.assertEqual(first["playlist_path"].read_text().count("../WAV/"), 2)
        for match in matches:
            match.approved = False
        second = build_usb(matches, self.root)
        self.assertEqual(second["exported_count"], 0)
        export.assert_called_once()

    def test_xml_preserves_order_repeats_and_short_durations(self):
        import plistlib

        export = self.root / "playlist.xml"
        export.write_bytes(
            plistlib.dumps(
                {
                    "Tracks": {"1": {"Name": "Intro", "Total Time": 8500}, "2": {"Name": "Theme"}},
                    "Playlists": [
                        {"Name": "Set", "Playlist Items": [{"Track ID": i} for i in [1, 2, 1]]}
                    ],
                }
            )
        )
        tracks = parse_playlist(export)
        self.assertEqual([track.title for track in tracks], ["Intro", "Theme", "Intro"])
        self.assertEqual(tracks[0].duration, 8.5)
