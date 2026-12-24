"""PySide6 user interface for DJ USB Builder."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QObject, QThread, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.converter import ffmpeg_path
from app.legal_search import best_legal_source
from app.matcher import (
    LOW_CONFIDENCE_SCORE,
    MatchResult,
    STATUS_DRM,
    STATUS_ERROR,
    STATUS_MISSING,
    match_tracks,
)
from app.playlist_parser import PlaylistTrack, parse_playlist
from app.reports import (
    build_progress_summary,
    write_csv_report,
    write_final_summary_reports,
    write_legal_source_csv,
    write_missing_html,
    write_split_reports,
)
from app.scanner import (
    default_scan_folders,
    external_drive_folders,
    scan_audio_files,
)
from app.usb_builder import build_usb


class DropArea(QFrame):
    file_dropped = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        self.setObjectName("DropArea")
        self.setMinimumHeight(130)

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt override
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.file_dropped.emit(url.toLocalFile())
                event.acceptProposedAction()
                return


class ScanMatchWorker(QObject):
    progress = Signal(str)
    finished = Signal(object)
    error = Signal(str)

    def __init__(self, tracks: List[PlaylistTrack], folders: List[Path]) -> None:
        super().__init__()
        self.tracks = tracks
        self.folders = folders

    @Slot()
    def run(self) -> None:
        try:

            def on_scan_progress(count: int, current_path: str) -> None:
                label = f"Scanned {count} audio files"
                if current_path and current_path != "Scan complete":
                    label += f" - {Path(current_path).name}"
                self.progress.emit(label)

            records = scan_audio_files(self.folders, on_scan_progress)
            self.progress.emit(
                f"Matching {len(self.tracks)} playlist rows against {len(records)} files"
            )
            matches = match_tracks(self.tracks, records)
            self.finished.emit({"records": records, "matches": matches})
        except Exception as exc:
            self.error.emit(str(exc))


class BuildWorker(QObject):
    progress = Signal(int, str)
    finished = Signal(object)
    error = Signal(str)

    def __init__(self, matches: List[MatchResult], usb_path: Path) -> None:
        super().__init__()
        self.matches = matches
        self.usb_path = usb_path

    @Slot()
    def run(self) -> None:
        try:

            def on_progress(current: int, total: int, message: str) -> None:
                percent = int((current / max(total, 1)) * 100)
                self.progress.emit(percent, message)

            result = build_usb(self.matches, self.usb_path, on_progress)
            self.finished.emit(result)
        except Exception as exc:
            self.error.emit(str(exc))


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DJ USB Builder")
        self.resize(1280, 820)

        self.tracks: List[PlaylistTrack] = []
        self.matches: List[MatchResult] = []
        self.custom_folders: List[Path] = []
        self.last_build_result: Optional[dict] = None
        self.scan_thread: Optional[QThread] = None
        self.build_thread: Optional[QThread] = None
        self._busy_cursor_active = False

        self._build_ui()
        self._connect_signals()
        self.refresh_usb_drives()

    def _build_ui(self) -> None:
        self.setStyleSheet(STYLESHEET)
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(18)
        central.setMinimumSize(1180, 1050)

        title = QLabel("DJ USB Builder")
        title.setObjectName("HeroTitle")
        subtitle = QLabel(
            "Upload an Apple Music playlist export, choose your plugged-in USB, and build WAV files for Rekordbox."
        )
        subtitle.setObjectName("HeroSubtitle")
        warning = QLabel(
            "Apple Music streaming songs cannot be turned into WAV files. The app can copy or convert local, "
            "DRM-free audio files you own in the selected scan folders."
        )
        warning.setObjectName("WarningPill")
        warning.setWordWrap(True)

        header = QVBoxLayout()
        header.addWidget(title)
        header.addWidget(subtitle)
        header.addWidget(warning)
        root.addLayout(header)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter, 1)

        left_panel = self._build_left_panel()
        right_panel = self._build_right_panel()
        splitter.addWidget(left_panel)
        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([380, 900])

        scroll_area = QScrollArea()
        scroll_area.setObjectName("PageScrollArea")
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.NoFrame)
        scroll_area.setWidget(central)
        self.setCentralWidget(scroll_area)

    def _build_left_panel(self) -> QWidget:
        panel = QWidget()
        panel.setMinimumWidth(360)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        upload_card = self._card()
        upload_layout = QVBoxLayout(upload_card)
        upload_layout.addWidget(self._section_label("1. Upload Apple Music Playlist"))

        self.drop_area = DropArea()
        drop_layout = QVBoxLayout(self.drop_area)
        drop_layout.setAlignment(Qt.AlignCenter)
        self.playlist_label = QLabel("Drop an Apple Music XML export, CSV, or TXT playlist here")
        self.playlist_label.setAlignment(Qt.AlignCenter)
        self.playlist_label.setWordWrap(True)
        self.playlist_label.setObjectName("DropTitle")
        self.browse_playlist_button = QPushButton("Upload Playlist")
        self.apple_music_help_button = QPushButton("How to Export from Music")
        drop_layout.addWidget(self.playlist_label)
        drop_layout.addWidget(self.browse_playlist_button, alignment=Qt.AlignCenter)
        drop_layout.addWidget(self.apple_music_help_button, alignment=Qt.AlignCenter)
        upload_layout.addWidget(self.drop_area)
        layout.addWidget(upload_card)

        usb_card = self._card()
        usb_layout = QVBoxLayout(usb_card)
        usb_layout.addWidget(self._section_label("2. Select Plugged-In USB"))
        self.usb_combo = QComboBox()
        usb_buttons = QHBoxLayout()
        self.refresh_usb_button = QPushButton("Refresh")
        self.choose_usb_button = QPushButton("Choose Folder")
        usb_buttons.addWidget(self.refresh_usb_button)
        usb_buttons.addWidget(self.choose_usb_button)
        usb_layout.addWidget(self.usb_combo)
        usb_layout.addLayout(usb_buttons)
        layout.addWidget(usb_card)

        scan_card = self._card()
        scan_layout = QVBoxLayout(scan_card)
        scan_layout.addWidget(self._section_label("3. Scan Folders"))
        self.music_checkbox = QCheckBox("~/Music")
        self.downloads_checkbox = QCheckBox("~/Downloads")
        self.desktop_checkbox = QCheckBox("~/Desktop")
        self.external_checkbox = QCheckBox("External drives")
        for checkbox in (
            self.music_checkbox,
            self.downloads_checkbox,
            self.desktop_checkbox,
            self.external_checkbox,
        ):
            checkbox.setChecked(True)
            scan_layout.addWidget(checkbox)

        self.custom_folder_list = QListWidget()
        self.custom_folder_list.setMaximumHeight(92)
        self.custom_folder_list.setObjectName("FolderList")
        folder_buttons = QHBoxLayout()
        self.add_folder_button = QPushButton("Add Folder")
        self.remove_folder_button = QPushButton("Remove")
        folder_buttons.addWidget(self.add_folder_button)
        folder_buttons.addWidget(self.remove_folder_button)
        scan_layout.addWidget(self.custom_folder_list)
        scan_layout.addLayout(folder_buttons)
        layout.addWidget(scan_card)

        actions_card = self._card()
        actions_layout = QVBoxLayout(actions_card)
        actions_layout.addWidget(self._section_label("One Click Fix Center"))
        self.scan_button = QPushButton("Preview Apple Music Matches")
        self.scan_button.setObjectName("PrimaryButton")
        self.review_low_confidence_button = QPushButton("Review Low Confidence Matches")
        self.open_missing_dashboard_button = QPushButton("Open Missing Legal Search Dashboard")
        self.rescan_downloads_button = QPushButton("Rescan After Downloads")
        self.build_button = QPushButton("Build / Rebuild WAV USB")
        self.build_button.setObjectName("BuildButton")
        self.build_button.setEnabled(False)
        self.export_full_report_button = QPushButton("Export Full Report")
        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)
        self.status_label = QLabel("Upload a playlist to begin.")
        self.status_label.setWordWrap(True)
        actions_layout.addWidget(self.scan_button)
        actions_layout.addWidget(self.review_low_confidence_button)
        actions_layout.addWidget(self.open_missing_dashboard_button)
        actions_layout.addWidget(self.rescan_downloads_button)
        actions_layout.addWidget(self.build_button)
        actions_layout.addWidget(self.export_full_report_button)
        actions_layout.addWidget(self.progress_bar)
        actions_layout.addWidget(self.status_label)
        layout.addWidget(actions_card)
        layout.addStretch(1)
        return panel

    def _build_right_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        progress_card = self._card()
        progress_layout = QVBoxLayout(progress_card)
        progress_layout.addWidget(self._section_label("Progress Summary"))
        self.summary_grid = QGridLayout()
        self.summary_values = {}
        summary_items = [
            ("total_songs", "Playlist"),
            ("matched_on_computer", "Matched"),
            ("copied_to_usb", "On USB"),
            ("converted_to_wav", "Converted"),
            ("already_wav", "Already WAV"),
            ("missing", "Missing"),
            ("drm_protected", "DRM"),
            ("duplicate_matches", "Duplicates"),
            ("low_confidence", "Low Confidence"),
            ("playlist_completion", "Playlist %"),
            ("usb_ready", "Exported %"),
            ("missing_percent", "Missing %"),
            ("drm_blocked", "DRM %"),
        ]
        for index, (key, label) in enumerate(summary_items):
            tile = self._summary_tile(label, "0")
            self.summary_values[key] = tile.findChild(QLabel, "SummaryValue")
            self.summary_grid.addWidget(tile, index // 4, index % 4)
        progress_layout.addLayout(self.summary_grid)
        self.next_steps_label = QLabel(
            "Upload a playlist, scan your music folders, then preview matches."
        )
        self.next_steps_label.setObjectName("NextSteps")
        self.next_steps_label.setWordWrap(True)
        progress_layout.addWidget(self._section_label("What should I do next?"))
        progress_layout.addWidget(self.next_steps_label)
        layout.addWidget(progress_card)

        matched_card = self._card()
        matched_layout = QVBoxLayout(matched_card)
        matched_layout.addWidget(self._section_label("Matched Songs"))
        self.matched_table = QTableWidget(0, 7)
        self.matched_table.setHorizontalHeaderLabels(
            ["Approve", "Title", "Artist", "Status", "Confidence", "Source Path", "Notes"]
        )
        self._prepare_table(self.matched_table)
        matched_layout.addWidget(self.matched_table)
        layout.addWidget(matched_card, 2)

        missing_card = self._card()
        missing_layout = QVBoxLayout(missing_card)
        missing_layout.addWidget(self._section_label("Missing Songs / DRM"))
        self.missing_table = QTableWidget(0, 6)
        self.missing_table.setHorizontalHeaderLabels(
            ["Title", "Artist", "Status", "Confidence", "Best Local Candidate", "Notes"]
        )
        self._prepare_table(self.missing_table)
        missing_layout.addWidget(self.missing_table)
        layout.addWidget(missing_card, 1)

        legal_card = self._card()
        legal_layout = QVBoxLayout(legal_card)
        legal_header = QHBoxLayout()
        legal_header.addWidget(self._section_label("Legal Source Dashboard"))
        legal_header.addStretch(1)
        self.open_selected_source_button = QPushButton("Open Best Source")
        self.open_all_sources_button = QPushButton("Open All Missing Search Links")
        legal_header.addWidget(self.open_selected_source_button)
        legal_header.addWidget(self.open_all_sources_button)
        legal_layout.addLayout(legal_header)
        self.legal_table = QTableWidget(0, 7)
        self.legal_table.setHorizontalHeaderLabels(
            ["Title", "Artist", "Best Source", "Free/Paid", "Format", "URL", "Notes"]
        )
        self._prepare_table(self.legal_table)
        legal_layout.addWidget(self.legal_table)
        layout.addWidget(legal_card, 1)
        return panel

    def _connect_signals(self) -> None:
        self.browse_playlist_button.clicked.connect(self.choose_playlist)
        self.apple_music_help_button.clicked.connect(self.show_apple_music_help)
        self.drop_area.file_dropped.connect(self.load_playlist)
        self.refresh_usb_button.clicked.connect(self.refresh_usb_drives)
        self.choose_usb_button.clicked.connect(self.choose_usb_folder)
        self.add_folder_button.clicked.connect(self.add_custom_folder)
        self.remove_folder_button.clicked.connect(self.remove_custom_folder)
        self.scan_button.clicked.connect(self.start_scan_and_match)
        self.review_low_confidence_button.clicked.connect(self.review_low_confidence_matches)
        self.open_missing_dashboard_button.clicked.connect(self.open_all_missing_search_links)
        self.rescan_downloads_button.clicked.connect(self.rescan_after_downloads)
        self.build_button.clicked.connect(self.start_build)
        self.export_full_report_button.clicked.connect(self.export_full_report)
        self.open_selected_source_button.clicked.connect(self.open_selected_legal_source)
        self.open_all_sources_button.clicked.connect(self.open_all_missing_search_links)
        self.usb_combo.currentIndexChanged.connect(self._update_build_enabled)

    def choose_playlist(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose playlist export",
            str(Path.home()),
            "Playlist exports (*.xml *.csv *.txt);;All files (*)",
        )
        if path:
            self.load_playlist(path)

    def show_apple_music_help(self) -> None:
        QMessageBox.information(
            self,
            "Export from Apple Music",
            "In the Music app on macOS:\n\n"
            "1. Select your playlist.\n"
            "2. Choose File > Library > Export Playlist.\n"
            "3. Save it as XML.\n"
            "4. Drag that XML file into DJ USB Builder.\n\n"
            "Only local DRM-free files you own can be copied or converted to WAV. "
            "Apple Music streaming downloads will be marked DRM Protected or Missing.",
        )

    @Slot(str)
    def load_playlist(self, path: str) -> None:
        try:
            self.tracks = parse_playlist(Path(path))
            self.matches = []
            self.playlist_label.setText(f"{Path(path).name}\n{len(self.tracks)} songs loaded")
            hinted = sum(1 for track in self.tracks if track.source_hint)
            if hinted:
                self.status_label.setText(
                    f"Playlist loaded with {hinted} local file hints from Music. Preview matches before building."
                )
            else:
                self.status_label.setText(
                    "Playlist loaded. Preview matches to find local DRM-free files before building WAVs."
                )
            self.total_stat.findChild(QLabel, "StatValue").setText(str(len(self.tracks)))
            self.matched_stat.findChild(QLabel, "StatValue").setText("0")
            self.missing_stat.findChild(QLabel, "StatValue").setText("0")
            self.matched_table.setRowCount(0)
            self.missing_table.setRowCount(0)
            self.legal_table.setRowCount(0)
            self.last_build_result = None
            self._refresh_progress_summary()
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            self._update_build_enabled()
        except Exception as exc:
            self._show_error("Playlist import failed", str(exc))

    def refresh_usb_drives(self) -> None:
        current = self.usb_combo.currentData()
        self.usb_combo.clear()
        drives = external_drive_folders()
        for drive in drives:
            self.usb_combo.addItem(f"{drive.name}  ({drive})", str(drive))
        if not drives:
            self.usb_combo.addItem("No mounted USB/external drive found", "")
        if current:
            index = self.usb_combo.findData(current)
            if index >= 0:
                self.usb_combo.setCurrentIndex(index)
        self._update_build_enabled()

    def choose_usb_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Choose USB or destination folder", "/Volumes"
        )
        if path:
            index = self.usb_combo.findData(path)
            if index < 0:
                self.usb_combo.addItem(f"{Path(path).name}  ({path})", path)
                index = self.usb_combo.findData(path)
            self.usb_combo.setCurrentIndex(index)
            self._update_build_enabled()

    def add_custom_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Add scan folder", str(Path.home()))
        if not path:
            return
        folder = Path(path)
        if folder not in self.custom_folders:
            self.custom_folders.append(folder)
            self.custom_folder_list.addItem(str(folder))

    def remove_custom_folder(self) -> None:
        row = self.custom_folder_list.currentRow()
        if row < 0:
            return
        self.custom_folder_list.takeItem(row)
        if row < len(self.custom_folders):
            self.custom_folders.pop(row)

    def rescan_after_downloads(self) -> None:
        """Rescan common download/music folders plus the selected USB."""
        self.music_checkbox.setChecked(True)
        self.downloads_checkbox.setChecked(True)
        self.desktop_checkbox.setChecked(True)
        self.external_checkbox.setChecked(True)
        usb_path = self._selected_usb_path()
        if usb_path and usb_path not in self.custom_folders:
            self.custom_folders.append(usb_path)
            self.custom_folder_list.addItem(str(usb_path))
        self.start_scan_and_match()

    def start_scan_and_match(self) -> None:
        if not self.tracks:
            self._show_error("Playlist required", "Upload an XML, CSV, or TXT playlist first.")
            return

        folders = self._selected_scan_folders()
        if not folders:
            self._show_error("Scan folders required", "Choose at least one folder to scan.")
            return

        self._set_busy(True, "Scanning local audio files...")
        self.progress_bar.setRange(0, 0)
        self.scan_thread = QThread(self)
        self.scan_worker = ScanMatchWorker(self.tracks, folders)
        self.scan_worker.moveToThread(self.scan_thread)
        self.scan_thread.started.connect(self.scan_worker.run)
        self.scan_worker.progress.connect(self.status_label.setText)
        self.scan_worker.finished.connect(self._scan_finished)
        self.scan_worker.error.connect(self._worker_error)
        self.scan_worker.finished.connect(self.scan_thread.quit)
        self.scan_worker.error.connect(self.scan_thread.quit)
        self.scan_thread.finished.connect(self.scan_worker.deleteLater)
        self.scan_thread.finished.connect(self.scan_thread.deleteLater)
        self.scan_thread.start()

    @Slot(object)
    def _scan_finished(self, payload: object) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.matches = payload["matches"]
        record_count = len(payload["records"])
        self._populate_tables()
        self.last_build_result = None
        self._refresh_progress_summary()
        self.status_label.setText(
            f"Preview ready. Scanned {record_count} audio files. "
            f"Low-confidence matches under {LOW_CONFIDENCE_SCORE:.0f}% need approval."
        )
        self._set_busy(False)
        self._update_build_enabled()

    def start_build(self) -> None:
        usb_path = self._selected_usb_path()
        if usb_path is None:
            self._show_error("USB required", "Choose a mounted USB drive or destination folder.")
            return
        if not self.matches:
            self._show_error("Preview required", "Run Preview Matches before building the USB.")
            return

        self._collect_approvals()
        needs_ffmpeg = any(
            match.approved
            and match.source
            and not match.source.is_wav
            and not match.source.is_drm_protected
            for match in self.matches
        )
        if needs_ffmpeg and ffmpeg_path() is None:
            self._show_error(
                "ffmpeg required",
                "At least one approved file needs conversion. Install ffmpeg with: brew install ffmpeg",
            )
            return

        response = QMessageBox.question(
            self,
            "Build DJ USB?",
            "DJ USB Builder will copy WAV files and convert approved DRM-free files only. "
            "Unapproved matches will be skipped and listed in the report.",
        )
        if response != QMessageBox.Yes:
            return

        self._set_busy(True, "Building USB...")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.build_thread = QThread(self)
        self.build_worker = BuildWorker(self.matches, usb_path)
        self.build_worker.moveToThread(self.build_thread)
        self.build_thread.started.connect(self.build_worker.run)
        self.build_worker.progress.connect(self._build_progress)
        self.build_worker.finished.connect(self._build_finished)
        self.build_worker.error.connect(self._worker_error)
        self.build_worker.finished.connect(self.build_thread.quit)
        self.build_worker.error.connect(self.build_thread.quit)
        self.build_thread.finished.connect(self.build_worker.deleteLater)
        self.build_thread.finished.connect(self.build_thread.deleteLater)
        self.build_thread.start()

    @Slot(int, str)
    def _build_progress(self, value: int, message: str) -> None:
        self.progress_bar.setValue(value)
        self.status_label.setText(message)

    @Slot(object)
    def _build_finished(self, result: object) -> None:
        self.progress_bar.setValue(100)
        self._set_busy(False)
        self.last_build_result = result
        self._refresh_progress_summary(result["rows"], result.get("final_summary"))
        project_root = Path(result["project_root"])
        self.status_label.setText(result["status_message"])
        QMessageBox.information(
            self,
            "USB build complete",
            "DJ USB Builder finished.\n\n"
            f"{result['status_message']}\n\n"
            f"Exported files: {result['exported_count']}\n"
            f"Missing/DRM rows: {result['missing_count']}\n\n"
            f"Report: {result['report_path']}\n"
            f"Final summary: {result['final_summary_html_path']}\n"
            f"Legal sources: {result['legal_source_csv_path']}\n"
            f"Playlist: {result['playlist_path']}",
        )
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(project_root)))

    @Slot(str)
    def _worker_error(self, message: str) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self._set_busy(False)
        self._show_error("Something went wrong", message)

    def _populate_tables(self) -> None:
        self.matched_table.setRowCount(0)
        self.missing_table.setRowCount(0)
        self.legal_table.setRowCount(0)

        for index, match in enumerate(self.matches):
            if match.source and match.status not in {STATUS_MISSING, STATUS_DRM}:
                self._add_matched_row(index, match)
            else:
                self._add_missing_row(match)
                self._add_legal_source_row(match)

        self.matched_table.resizeColumnsToContents()
        self.missing_table.resizeColumnsToContents()
        self.legal_table.resizeColumnsToContents()

    def _add_matched_row(self, index: int, match: MatchResult) -> None:
        row = self.matched_table.rowCount()
        self.matched_table.insertRow(row)

        approve = QTableWidgetItem("")
        approve.setData(Qt.UserRole, index)
        approve.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
        approve.setCheckState(Qt.Checked if match.approved else Qt.Unchecked)
        self.matched_table.setItem(row, 0, approve)

        values = [
            match.track.title,
            match.track.artist,
            match.status,
            f"{match.confidence:.1f}%",
            str(match.source.path if match.source else ""),
            match.notes,
        ]
        for column, value in enumerate(values, start=1):
            item = QTableWidgetItem(value)
            item.setToolTip(value)
            self.matched_table.setItem(row, column, item)
        self._tint_row(self.matched_table, row, match)

    def _add_missing_row(self, match: MatchResult) -> None:
        row = self.missing_table.rowCount()
        self.missing_table.insertRow(row)
        best_source = str(match.source.path) if match.source else ""
        if not best_source and match.candidates:
            best_source = str(match.candidates[0].source.path)
        values = [
            match.track.title,
            match.track.artist,
            match.status,
            f"{match.confidence:.1f}%",
            best_source,
            match.notes,
        ]
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setToolTip(value)
            self.missing_table.setItem(row, column, item)
        self._tint_row(self.missing_table, row, match)

    def _add_legal_source_row(self, match: MatchResult) -> None:
        row = self.legal_table.rowCount()
        self.legal_table.insertRow(row)
        source = best_legal_source(match.track)
        values = [
            match.track.title,
            match.track.artist,
            source.provider,
            source.free_paid,
            source.format_hint,
            source.url,
            source.notes,
        ]
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setToolTip(value)
            if column == 5:
                item.setData(Qt.UserRole, source.url)
            self.legal_table.setItem(row, column, item)

    def _collect_approvals(self) -> None:
        for row in range(self.matched_table.rowCount()):
            item = self.matched_table.item(row, 0)
            if item is None:
                continue
            index = item.data(Qt.UserRole)
            if index is not None and 0 <= index < len(self.matches):
                self.matches[index].approved = item.checkState() == Qt.Checked

    def review_low_confidence_matches(self) -> None:
        for row in range(self.matched_table.rowCount()):
            item = self.matched_table.item(row, 0)
            if item is None:
                continue
            index = item.data(Qt.UserRole)
            if index is None or not (0 <= index < len(self.matches)):
                continue
            if self.matches[index].needs_confirmation and item.checkState() != Qt.Checked:
                self.matched_table.selectRow(row)
                self.matched_table.scrollToItem(item)
                self.status_label.setText("Review the selected uncertain match before building.")
                return
        self.status_label.setText("No uncertain matches need review right now.")

    def export_full_report(self) -> None:
        usb_path = self._selected_usb_path()
        if usb_path is None:
            self._show_error(
                "USB required", "Choose a mounted USB drive or destination folder first."
            )
            return
        if not self.tracks:
            self._show_error("Playlist required", "Upload a playlist before exporting reports.")
            return

        rows = (
            self.last_build_result["rows"]
            if self.last_build_result
            else self._preview_rows_from_matches()
        )
        project_root = usb_path / "DJ_USB_Builder"
        reports_dir = project_root / "Reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        missing_tracks = [match.track for match in self._missing_or_blocked_matches()]
        if not missing_tracks and self.tracks and not self.matches:
            missing_tracks = self.tracks

        report_path = reports_dir / "DJ_USB_Builder_Report.csv"
        write_csv_report(rows, report_path)
        write_split_reports(rows, reports_dir)
        missing_html_path = reports_dir / "Missing_Songs_Legal_Search.html"
        legal_csv_path = reports_dir / "Legal_Source_Search_Links.csv"
        write_missing_html(missing_tracks, missing_html_path)
        write_legal_source_csv(missing_tracks, legal_csv_path)
        playlist_path = project_root / "Playlists" / "DJ_USB_Builder_Playlist.m3u8"
        summary = write_final_summary_reports(rows, reports_dir, project_root, playlist_path)
        self._refresh_progress_summary(rows, summary)
        self.status_label.setText(f"Full report exported: {summary['html_path']}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(reports_dir)))

    def open_selected_legal_source(self) -> None:
        row = self.legal_table.currentRow()
        if row < 0:
            self._show_error("Select a source", "Choose a row in the legal source dashboard first.")
            return
        item = self.legal_table.item(row, 5)
        url = item.data(Qt.UserRole) if item else ""
        if not url:
            self._show_error("Missing URL", "This legal source row does not have a URL.")
            return
        QDesktopServices.openUrl(QUrl(str(url)))

    def open_all_missing_search_links(self) -> None:
        tracks = [match.track for match in self._missing_or_blocked_matches()]
        if not tracks and self.tracks:
            tracks = self.tracks
        if not tracks:
            self._show_error("No missing songs", "Upload and preview a playlist first.")
            return

        usb_path = self._selected_usb_path()
        if usb_path is None:
            self._show_error(
                "USB required",
                "Choose a USB or destination folder so reports can be saved in DJ_USB_Builder/Reports.",
            )
            return
        dashboard_path = usb_path / "DJ_USB_Builder" / "Reports" / "Missing_Songs_Legal_Search.html"
        write_missing_html(tracks, dashboard_path)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(dashboard_path)))

    def _missing_or_blocked_matches(self) -> List[MatchResult]:
        return [
            match
            for match in self.matches
            if match.status in {STATUS_MISSING, STATUS_DRM, STATUS_ERROR} or match.source is None
        ]

    def _preview_rows_from_matches(self) -> List[dict]:
        if not self.matches:
            return [
                {
                    "Title": track.title,
                    "Artist": track.artist,
                    "Status": STATUS_MISSING,
                    "Confidence": "0.0",
                    "Source Path": "",
                    "USB Path": "",
                    "Notes": "Playlist row has not been scanned yet.",
                }
                for track in self.tracks
            ]
        rows = []
        for match in self.matches:
            rows.append(
                {
                    "Title": match.track.title,
                    "Artist": match.track.artist,
                    "Status": match.status,
                    "Confidence": f"{match.confidence:.1f}",
                    "Source Path": str(match.source.path) if match.source else "",
                    "USB Path": match.usb_path,
                    "Notes": match.notes,
                }
            )
        return rows

    def _refresh_progress_summary(
        self, rows: Optional[List[dict]] = None, summary: Optional[dict] = None
    ) -> None:
        rows = rows if rows is not None else self._preview_rows_from_matches()
        summary = summary or build_progress_summary(rows)
        counts = summary["counts"]
        percentages = summary["percentages"]
        values = {
            "total_songs": str(counts["total_songs"]),
            "matched_on_computer": str(counts["matched_on_computer"]),
            "copied_to_usb": str(counts["copied_to_usb"]),
            "converted_to_wav": str(counts["converted_to_wav"]),
            "already_wav": str(counts["already_wav"]),
            "missing": str(counts["missing"]),
            "drm_protected": str(counts["drm_protected"]),
            "duplicate_matches": str(counts["duplicate_matches"]),
            "low_confidence": str(counts["low_confidence"]),
            "playlist_completion": f"{percentages['playlist_completion']:.0f}%",
            "usb_ready": f"{percentages['usb_ready']:.0f}%",
            "missing_percent": f"{percentages['missing']:.0f}%",
            "drm_blocked": f"{percentages['drm_blocked']:.0f}%",
        }
        for key, value in values.items():
            label = self.summary_values.get(key)
            if label:
                label.setText(value)
        self.next_steps_label.setText("\n".join(f"- {step}" for step in summary["recommendations"]))

    def _selected_scan_folders(self) -> List[Path]:
        defaults = default_scan_folders()
        folders: List[Path] = []
        if self.music_checkbox.isChecked():
            folders.append(defaults[0])
        if self.downloads_checkbox.isChecked():
            folders.append(defaults[1])
        if self.desktop_checkbox.isChecked():
            folders.append(defaults[2])
        if self.external_checkbox.isChecked():
            folders.extend(external_drive_folders())
        folders.extend(self.custom_folders)

        unique: List[Path] = []
        seen = set()
        for folder in folders:
            path = Path(folder).expanduser()
            try:
                resolved = path.resolve()
            except OSError:
                continue
            if resolved.exists() and resolved.is_dir() and resolved not in seen:
                seen.add(resolved)
                unique.append(resolved)
        return unique

    def _selected_usb_path(self) -> Optional[Path]:
        value = self.usb_combo.currentData()
        if not value:
            return None
        path = Path(value)
        return path if path.exists() and path.is_dir() else None

    def _update_build_enabled(self) -> None:
        self.build_button.setEnabled(bool(self.matches and self._selected_usb_path()))
        self.scan_button.setEnabled(bool(self.tracks))
        self.review_low_confidence_button.setEnabled(bool(self.matches))
        self.open_missing_dashboard_button.setEnabled(bool(self.tracks))
        self.rescan_downloads_button.setEnabled(bool(self.tracks))
        self.export_full_report_button.setEnabled(bool(self.tracks and self._selected_usb_path()))
        self.open_selected_source_button.setEnabled(self.legal_table.rowCount() > 0)
        self.open_all_sources_button.setEnabled(bool(self.tracks))

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self.scan_button.setEnabled(not busy and bool(self.tracks))
        self.review_low_confidence_button.setEnabled(not busy and bool(self.matches))
        self.open_missing_dashboard_button.setEnabled(not busy and bool(self.tracks))
        self.rescan_downloads_button.setEnabled(not busy and bool(self.tracks))
        self.build_button.setEnabled(not busy and bool(self.matches and self._selected_usb_path()))
        self.export_full_report_button.setEnabled(
            not busy and bool(self.tracks and self._selected_usb_path())
        )
        self.browse_playlist_button.setEnabled(not busy)
        self.apple_music_help_button.setEnabled(not busy)
        self.refresh_usb_button.setEnabled(not busy)
        self.choose_usb_button.setEnabled(not busy)
        self.add_folder_button.setEnabled(not busy)
        self.remove_folder_button.setEnabled(not busy)
        self.open_selected_source_button.setEnabled(not busy and self.legal_table.rowCount() > 0)
        self.open_all_sources_button.setEnabled(not busy and bool(self.tracks))
        if message:
            self.status_label.setText(message)
        if busy and not self._busy_cursor_active:
            QApplication.setOverrideCursor(QCursor(Qt.WaitCursor))
            self._busy_cursor_active = True
        elif not busy and self._busy_cursor_active:
            QApplication.restoreOverrideCursor()
            self._busy_cursor_active = False

    def _prepare_table(self, table: QTableWidget) -> None:
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        table.setWordWrap(False)

    def _tint_row(self, table: QTableWidget, row: int, match: MatchResult) -> None:
        if match.status == STATUS_DRM:
            background = QColor("#f4d9d0")
        elif match.status == STATUS_MISSING:
            background = QColor("#f7e5d6")
        elif match.status == STATUS_ERROR:
            background = QColor("#f0c8c0")
        elif match.needs_confirmation:
            background = QColor("#fff2cf")
        else:
            background = QColor("#fffaf7")

        for column in range(table.columnCount()):
            item = table.item(row, column)
            if item:
                item.setBackground(background)

    def _card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        return card

    def _section_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("SectionLabel")
        return label

    def _stat_card(self, title: str, value: str) -> QFrame:
        frame = QFrame()
        frame.setObjectName("StatCard")
        layout = QVBoxLayout(frame)
        title_label = QLabel(title)
        title_label.setObjectName("StatTitle")
        value_label = QLabel(value)
        value_label.setObjectName("StatValue")
        value_label.setFont(QFont("Arial", 24, QFont.Bold))
        layout.addWidget(title_label)
        layout.addWidget(value_label)
        return frame

    def _summary_tile(self, title: str, value: str) -> QFrame:
        frame = QFrame()
        frame.setObjectName("SummaryTile")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(10, 8, 10, 8)
        title_label = QLabel(title)
        title_label.setObjectName("SummaryTitle")
        value_label = QLabel(value)
        value_label.setObjectName("SummaryValue")
        value_label.setFont(QFont("Arial", 18, QFont.Bold))
        layout.addWidget(title_label)
        layout.addWidget(value_label)
        return frame

    def _show_error(self, title: str, message: str) -> None:
        QMessageBox.critical(self, title, message)


STYLESHEET = """
QMainWindow, QWidget {
    background: #f5eee9;
    color: #2f2623;
    font-family: "SF Pro Display", "Helvetica Neue", Arial, sans-serif;
    font-size: 14px;
}
#HeroTitle {
    font-size: 42px;
    font-weight: 900;
    color: #241c1a;
}
#HeroSubtitle {
    font-size: 16px;
    color: #7b6256;
}
#WarningPill {
    background: #fff6ef;
    border: 1px solid #e4cbbf;
    border-radius: 18px;
    padding: 12px 16px;
    color: #67483d;
    font-weight: 650;
}
#Card, #StatCard {
    background: #fffaf7;
    border: 1px solid #ead9cf;
    border-radius: 24px;
}
#SummaryTile {
    background: #fbefe7;
    border: 1px solid #ead9cf;
    border-radius: 16px;
}
#SummaryTitle {
    color: #7b6256;
    font-size: 12px;
    font-weight: 850;
}
#SummaryValue {
    color: #2f2623;
}
#NextSteps {
    background: #fbefe7;
    border: 1px solid #ead9cf;
    border-radius: 16px;
    padding: 10px;
    color: #4a3832;
    font-weight: 650;
}
#SectionLabel {
    color: #342723;
    font-weight: 850;
    font-size: 15px;
}
#DropArea {
    border: 2px dashed #d4ad9a;
    border-radius: 22px;
    background: #fbefe7;
}
#DropTitle {
    font-size: 18px;
    font-weight: 850;
    color: #5f453b;
}
QPushButton {
    background: #e6c8b9;
    color: #2f2623;
    border: 0;
    border-radius: 17px;
    padding: 10px 14px;
    font-weight: 800;
}
QPushButton:hover {
    background: #d9b49f;
}
QPushButton:disabled {
    background: #e9ddd7;
    color: #a39087;
}
#PrimaryButton {
    background: #2f2623;
    color: #fff8f4;
}
#PrimaryButton:hover {
    background: #4a3832;
}
#BuildButton {
    background: #b88772;
    color: #fffaf7;
    font-size: 16px;
}
#BuildButton:hover {
    background: #9f705d;
}
QComboBox, QListWidget {
    background: #fffdfb;
    border: 1px solid #e2ccbf;
    border-radius: 14px;
    padding: 8px;
}
QCheckBox {
    spacing: 8px;
    color: #4a3832;
    font-weight: 650;
}
QProgressBar {
    background: #ead9cf;
    border: 0;
    border-radius: 12px;
    height: 16px;
    text-align: center;
    color: #2f2623;
}
QProgressBar::chunk {
    background: #b88772;
    border-radius: 12px;
}
QTableWidget {
    background: #fffdfb;
    alternate-background-color: #fbf2ec;
    border: 1px solid #ead9cf;
    border-radius: 16px;
    gridline-color: #eeded5;
    selection-background-color: #2f2623;
    selection-color: #fff8f4;
}
QHeaderView::section {
    background: #2f2623;
    color: #fff8f4;
    border: 0;
    padding: 8px;
    font-weight: 850;
}
#StatTitle {
    color: #7b6256;
    font-weight: 800;
}
#StatValue {
    color: #2f2623;
}
"""
