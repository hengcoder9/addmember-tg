"""Dark navy theme, close to the look in the reference screenshots."""

BG = "#151b26"
PANEL = "#1b2331"
FIELD = "#212a3a"
BORDER = "#3a4659"
GRID = "#4a5871"
TEXT = "#e7ecf4"
MUTED = "#8f9cb2"
ACCENT = "#3d8bfd"

from pathlib import Path as _Path

CHECK_IMG = (_Path(__file__).resolve().parent / "assets" / "check.svg").as_posix()   # tick inside checked boxes

STATUS_COLORS = {
    "Pending": "#94a3b8",
    "Checking": "#93c5fd",
    "Ready": "#60a5fa",
    "Adding": "#93c5fd",
    "Done": "#34d399",
    "Already member": "#2dd4bf",
    "Link sent": "#c084fc",
    "Privacy": "#fbbf24",
    "Skipped": "#fbbf24",
    "Not found": "#fbbf24",
    "Failed": "#f87171",
}

LOG_COLORS = {"info": "#c9d3e3", "ok": "#34d399", "warn": "#fbbf24", "err": "#f87171", "step": "#7cb4ff"}

QSS = f"""
* {{ font-family: "Segoe UI", "Khmer OS System", sans-serif; font-size: 10pt; color: {TEXT}; }}
QMainWindow, QWidget#root {{ background: {BG}; }}
QWidget {{ background: transparent; }}
QDialog, QMessageBox, QInputDialog {{ background: {PANEL}; }}
QToolTip {{ background: {FIELD}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 8px; background: {PANEL}; top: -1px; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 9px 18px; margin-right: 4px;
               border-bottom: 3px solid transparent; font-weight: 600; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 3px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {TEXT}; }}

QLabel#muted {{ color: {MUTED}; }}
QLabel#title {{ font-size: 15pt; font-weight: 700; }}
QLabel#h2 {{ font-size: 11pt; font-weight: 700; }}
QFrame#card {{ background: {FIELD}; border: 1px solid {BORDER}; border-radius: 8px; }}
QFrame#counter {{ background: transparent; border: 1px solid {GRID}; border-radius: 4px; }}
QLabel#counterValue {{ font-size: 12pt; font-weight: 700; }}
QLabel#counterTitle {{ color: {MUTED}; font-size: 8.5pt; }}

QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {FIELD}; border: 1px solid {BORDER}; border-radius: 4px; padding: 5px 8px;
    selection-background-color: {ACCENT};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border: 1px solid {ACCENT}; }}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color: {MUTED}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {FIELD}; border: 1px solid {BORDER}; selection-background-color: {ACCENT}; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 16px; border: none; }}

QPushButton {{ background: transparent; border: 1px solid {GRID}; border-radius: 4px; padding: 6px 14px; }}
QPushButton:hover {{ background: #253045; border-color: {ACCENT}; }}
QPushButton:pressed {{ background: #2c3950; }}
QPushButton:disabled {{ color: #5c687c; border-color: #2c3647; }}
QPushButton#primary {{ background: {ACCENT}; border: 1px solid {ACCENT}; color: white; font-weight: 600; }}
QPushButton#primary:hover {{ background: #5a9dff; }}
QPushButton#primary:disabled {{ background: #2a3a55; border-color: #2a3a55; color: #7d8aa0; }}
QPushButton#danger {{ border-color: #7f3b45; color: #fca5a5; }}
QPushButton#danger:hover {{ background: #3a2229; border-color: #f87171; }}
QPushButton#pill {{ border-radius: 12px; padding: 5px 22px; background: #2a3a55; border-color: #2a3a55; }}

QCheckBox {{ spacing: 7px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {GRID}; border-radius: 3px; background: {FIELD}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{CHECK_IMG}"); }}
QRadioButton::indicator {{ width: 14px; height: 14px; border: 1px solid {GRID}; border-radius: 8px; background: {FIELD}; }}
QRadioButton::indicator:checked {{ border: 4px solid {ACCENT}; width: 8px; height: 8px; background: white; }}
QTableView::indicator {{ width: 18px; height: 18px; border: 1px solid #6b7a94; border-radius: 4px; background: {BG}; }}
QTableView::indicator:hover {{ border-color: {ACCENT}; }}
QTableView::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{CHECK_IMG}"); }}

QTableView {{ background: {PANEL}; border: 1px solid {GRID}; border-radius: 6px; gridline-color: {GRID};
               selection-background-color: #26406a; alternate-background-color: #1f2837; }}
QTableView::item {{ padding: 2px 6px; }}
QHeaderView::section {{ background: {FIELD}; color: {MUTED}; border: none; border-right: 1px solid {BORDER};
                        border-bottom: 1px solid {GRID}; padding: 6px; font-weight: 600; }}
QTableCornerButton::section {{ background: {FIELD}; border: none; }}

QProgressBar {{ background: {FIELD}; border: none; border-radius: 2px; max-height: 4px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 2px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #3a4659; border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #3a4659; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QSplitter::handle {{ background: {BG}; }}

QFrame#accRow {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 10px; }}
QToolButton#chip {{ border: none; border-radius: 16px; padding: 3px 10px 3px 4px; color: {MUTED}; }}
QToolButton#chip:hover {{ background: #253045; color: {TEXT}; }}
QToolButton#chip::menu-indicator {{ image: none; width: 0; }}
QMenu {{ background: {PANEL}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 7px 18px 7px 10px; border-radius: 4px; }}
QMenu::item:selected {{ background: #26406a; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}
QFrame#loginCard {{ background: {FIELD}; border: 1px solid {BORDER}; border-radius: 16px; }}
QLabel#h1 {{ font-size: 16pt; font-weight: 700; }}
QLabel#lead {{ color: {MUTED}; font-size: 10.5pt; }}
QLabel#problem {{ color: #fca5a5; background: #3a2229; border: 1px solid #7f3b45; border-radius: 8px; padding: 8px 10px; }}
QLabel#note {{ color: #bfdbfe; background: #17263d; border: 1px solid #2f4f7f; border-radius: 8px; padding: 8px 10px; }}
QLabel#okPill {{ color: #34d399; background: #123329; border-radius: 10px; padding: 3px 12px; font-weight: 600; }}
QFrame#seg {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 10px; }}
QPushButton#segBtn {{ border: none; border-radius: 8px; padding: 7px 10px; color: {MUTED}; font-weight: 600; }}
QPushButton#segBtn:hover {{ color: {TEXT}; background: transparent; }}
QPushButton#segBtn:checked {{ background: {ACCENT}; color: white; }}
QPushButton#link {{ border: none; background: transparent; color: #7cb4ff; padding: 4px 6px; }}
QPushButton#link:hover {{ color: #a9cdff; text-decoration: underline; background: transparent; }}
QPushButton[big="true"] {{ padding: 10px 14px; font-size: 10.5pt; border-radius: 8px; }}
QLineEdit#bigField, QComboBox#bigField {{ padding: 9px 12px; font-size: 11pt; border-radius: 8px; background: {BG}; }}
QLineEdit#codeField {{ padding: 10px; font-size: 20pt; font-weight: 700; border-radius: 10px; background: {BG}; }}
"""
