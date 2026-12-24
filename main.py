"""Application entry point for DJ USB Builder."""

from __future__ import annotations

import os
from pathlib import Path
import sys

import PySide6
from PySide6.QtWidgets import QApplication

from app.ui import MainWindow


def configure_qt_plugins() -> None:
    """Point Qt at PySide6's bundled macOS platform plugins.

    Some launch contexts do not discover the virtualenv plugin directory on
    their own, which causes the app to fail with "Could not find the Qt platform
    plugin cocoa". Setting this before QApplication is created keeps Terminal,
    VS Code, and Codex launches consistent.
    """
    pyside_root = Path(PySide6.__file__).resolve().parent
    plugins_dir = pyside_root / "Qt" / "plugins"
    platforms_dir = plugins_dir / "platforms"
    if platforms_dir.exists():
        os.environ.setdefault("QT_PLUGIN_PATH", str(plugins_dir))
        os.environ.setdefault("QT_QPA_PLATFORM_PLUGIN_PATH", str(platforms_dir))


def main() -> int:
    configure_qt_plugins()
    app = QApplication(sys.argv)
    app.setApplicationName("DJ USB Builder")
    app.setOrganizationName("DJ USB Builder")
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
