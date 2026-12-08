"""TG Member Manager - grow your own Telegram group with people who agreed to join."""
import sys

from PySide6.QtCore import QLockFile
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from tgmanager.paths import DATA_DIR
from tgmanager.store import DailyUsage, Settings
from tgmanager.ui.main_window import MainWindow
from tgmanager.ui.theme import QSS
from tgmanager.ui.widgets import avatar_pixmap
from tgmanager.worker import Worker


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("TG Member Manager")
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    app.setWindowIcon(QIcon(avatar_pixmap(None, "TG", 64)))

    # one copy at a time: two copies would share the login and the daily counter
    lock = QLockFile(str(DATA_DIR / "app.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(200):
        QMessageBox.information(None, "Already open", "TG Member Manager is already running.")
        return 0

    settings, usage = Settings(), DailyUsage()
    worker = Worker(settings, usage)
    win = MainWindow(worker, settings, usage)
    win.show()
    code = app.exec()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
