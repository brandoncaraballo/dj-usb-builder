import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from app.matcher import match_tracks
from app.playlist_parser import PlaylistTrack
from app.scanner import AudioFileRecord
from app.ui import MainWindow


class PreviewTests(unittest.TestCase):
    def test_review_changes_only_the_selected_track(self):
        app = QApplication.instance() or QApplication([])
        window = MainWindow()
        self.addCleanup(window.close)
        files = [AudioFileRecord(Path(name), "Night Bus", "Example") for name in ("a.wav", "b.wav")]
        tracks = [PlaylistTrack("No Result"), PlaylistTrack("Night Bus", "Example")]
        window.matches = match_tracks(tracks, files)
        window._populate_tables()
        app.processEvents()
        self.assertEqual(window.matched_table.rowCount(), 1)
        choice = window.matched_table.item(0, 0)
        self.assertEqual(choice.checkState(), Qt.Unchecked)
        choice.setCheckState(Qt.Checked)
        window._collect_approvals()
        self.assertEqual([match.approved for match in window.matches], [False, True])
