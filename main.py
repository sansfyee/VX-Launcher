import sys
import traceback
from pathlib import Path

from PyQt6.QtCore import QLockFile, QStandardPaths
from PyQt6.QtWidgets import QApplication, QMessageBox

from version import VERSION
from database import Database
from ui import STYLE, Window


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("OfflineMinecraftLauncher")
    app.setApplicationVersion(VERSION)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    root = Path(
        QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation
        )
    )
    root.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(root / "launcher.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        QMessageBox.information(
            None, "Indítás", "A launcher már fut, vagy az adatmappa zárolt."
        )
        return 1

    def report(kind, exc, tb):
        details = "".join(traceback.format_exception(kind, exc, tb))
        dialog = QMessageBox(QMessageBox.Icon.Warning, "Műveleti hiba", str(exc))
        dialog.setDetailedText(details)
        dialog.exec()

    sys.excepthook = report
    try:
        window = Window(root, Database(root))
        window.show()
        return app.exec()
    finally:
        lock.unlock()


if __name__ == "__main__":
    sys.exit(main())
