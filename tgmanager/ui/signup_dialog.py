"""Sign-up form helper: walks you through making the Google Form people use to ask to join your group.

The form itself is made by signup_form/create_signup_form.gs, run once in your own Google account. This
dialog fills in your group's name, copies the script, opens Google Apps Script, and imports the answers.
"""
import re
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout)

NEW_SCRIPT_URL = "https://script.new"   # opens a new Google Apps Script project
GUIDE_URL = "https://github.com/hengcoder9/addmember-tg/blob/main/signup_form/README.md"


def script_path():
    """The bundled create_signup_form.gs (next to the package when run from source, in _MEIPASS when built)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return base / "signup_form" / "create_signup_form.gs"


def _js(text):
    """A JavaScript single-quoted string literal."""
    text = " ".join(str(text).split())   # one line
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def filled_script(group, by):
    """The form script with GROUP_NAME and FROM set."""
    src = script_path().read_text(encoding="utf-8")
    src = re.sub(r"^const GROUP_NAME = .*?;", lambda m: f"const GROUP_NAME = {_js(group)};", src, count=1, flags=re.M)
    src = re.sub(r"^const FROM = .*?;", lambda m: f"const FROM = {_js(by)};", src, count=1, flags=re.M)
    return src


def _label(text, name=None):
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setTextFormat(Qt.RichText)
    lbl.setOpenExternalLinks(True)
    if name:
        lbl.setObjectName(name)
    return lbl


def _step(number, title):
    card = QFrame()
    card.setObjectName("card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(16, 12, 16, 14)
    lay.setSpacing(8)
    lay.addWidget(_label(f"{number}. {title}", "h2"))
    return card, lay


class SignupFormDialog(QDialog):
    def __init__(self, parent, settings, group_name, on_import):
        super().__init__(parent)
        self.settings = settings
        self.on_import = on_import
        self.setWindowTitle("Sign-up form")
        self.resize(660, 700)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)
        root.addWidget(_label("Sign-up form", "h1"))
        root.addWidget(_label(
            "Make a Google Form where people ask to join your group. Everyone who fills it in ticks "
            "<i>“Yes, add me”</i>, so the list you import is people who agreed. It's free and takes about two "
            "minutes, once.", "lead"))

        # 1. names
        card, lay = _step(1, "Your group")
        self.group = QLineEdit(settings.get("signup_group") or group_name or "")
        self.group.setPlaceholderText("Your group's name, as people know it")
        self.by = QLineEdit(settings.get("signup_from") or "")
        self.by.setPlaceholderText("Who adds them, e.g. your shop or page name")
        for text, field in (("Group name", self.group), ("Run by", self.by)):
            row = QHBoxLayout()
            name = QLabel(text)
            name.setFixedWidth(90)
            row.addWidget(name)
            row.addWidget(field, 1)
            lay.addLayout(row)
        root.addWidget(card)

        # 2. script
        card, lay = _step(2, "Make the form in your Google account")
        lay.addWidget(_label(
            "Press <b>Copy script</b>, then <b>Open Google Apps Script</b> (sign in to Google if asked). "
            "Select all the sample code there, paste (Ctrl+V), press <b>Save</b>, then <b>Run</b>.", "muted"))
        lay.addWidget(_label(
            "The first time, Google asks for permission: <b>Review permissions</b> → your account → "
            "<b>Allow</b>. If it says <i>“Google hasn't verified this app”</i>, click <b>Advanced → Go to … "
            "(unsafe)</b>: it's your own script, running in your own account.", "muted"))
        row = QHBoxLayout()
        self.btn_copy = QPushButton("Copy script")
        self.btn_copy.setObjectName("primary")
        self.btn_open = QPushButton("Open Google Apps Script")
        self.copied = QLabel("")
        self.copied.setObjectName("muted")
        row.addWidget(self.btn_copy)
        row.addWidget(self.btn_open)
        row.addWidget(self.copied, 1)
        lay.addLayout(row)
        root.addWidget(card)

        # 3. share
        card, lay = _step(3, "Share the form")
        lay.addWidget(_label(
            "When it finishes, the <b>Execution log</b> at the bottom shows three links. Post <b>Share this "
            "link</b> on your Facebook page, TikTok, ads, channel and chats. Sign-ups arrive in the "
            "<b>Answers</b> sheet. Run the script only once: each run makes another form.", "muted"))
        root.addWidget(card)

        # 4. import
        card, lay = _step(4, "Add the people who signed up")
        lay.addWidget(_label(
            "Open the <b>Answers</b> sheet → <b>File → Download → Microsoft Excel (.xlsx)</b>. Then press "
            "<b>Import answers…</b> and pick that file. Check that <b>Local numbers</b> is the country of "
            "the phone numbers.", "muted"))
        row = QHBoxLayout()
        self.btn_import = QPushButton("Import answers…")
        row.addWidget(self.btn_import)
        row.addStretch(1)
        lay.addLayout(row)
        root.addWidget(card)

        bottom = QHBoxLayout()
        bottom.addWidget(_label(f"<a href='{GUIDE_URL}' style='color:#93c5fd'>Full guide</a>", "muted"))
        bottom.addStretch(1)
        close = QPushButton("Close")
        bottom.addWidget(close)
        root.addStretch(1)
        root.addLayout(bottom)

        self.btn_copy.clicked.connect(self.copy_script)
        self.btn_open.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(NEW_SCRIPT_URL)))
        self.btn_import.clicked.connect(self.import_answers)
        close.clicked.connect(self.accept)
        self.finished.connect(lambda *_: self._save())

    def _save(self):
        self.settings.set(signup_group=self.group.text().strip(), signup_from=self.by.text().strip())

    def copy_script(self):
        group = self.group.text().strip()
        if not group:
            self.copied.setText("Type your group's name first.")
            self.group.setFocus()
            return
        try:
            text = filled_script(group, self.by.text().strip() or "us")
        except OSError as e:
            self.copied.setText(f"Couldn't read the script ({e}).")
            return
        QGuiApplication.clipboard().setText(text)
        self._save()
        self.copied.setText("Copied. Now open Google Apps Script and paste it.")
        QTimer.singleShot(8000, lambda: self.copied.setText(""))

    def import_answers(self):
        self.accept()
        self.on_import()
