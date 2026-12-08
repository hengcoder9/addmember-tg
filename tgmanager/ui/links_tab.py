"""Invite Links tab: one tracked link per ad / source, with join counts."""
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from .post_dialog import PostLinkDialog
from .theme import MUTED, STATUS_COLORS
from .widgets import ChatCombo

COLS = ["Name", "Link", "Joined", "Waiting", "Limit", "Approval", "Expires", "State"]


class LinksTab(QWidget):
    def __init__(self, worker):
        super().__init__()
        self.worker = worker
        self.rows = []

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 10)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("Group / channel:"))
        self.chat = ChatCombo(lambda c: c["can_manage_links"])
        top.addWidget(self.chat, 1)
        self.btn_refresh = QPushButton("Refresh")
        top.addWidget(self.btn_refresh)
        root.addLayout(top)

        hint = QLabel("Make one link per place you share it (Facebook ad, TikTok, page post…). "
                      "“Joined” shows how many people came from each one.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        root.addWidget(self.table, 1)

        act = QHBoxLayout()
        self.status = QLabel("")
        self.status.setObjectName("muted")
        act.addWidget(self.status)
        self.btn_copy = QPushButton("Copy link")
        self.btn_post = QPushButton("Post to my group…")
        self.btn_post.setToolTip("Post the selected link as a message in a group or channel you run, and pin it")
        self.btn_revoke = QPushButton("Revoke")
        self.btn_revoke.setObjectName("danger")
        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setObjectName("danger")
        self.btn_delete.setToolTip("Remove the selected link from the list for good (an active link is revoked first)")
        act.addStretch(1)
        act.addWidget(self.btn_copy)
        act.addWidget(self.btn_post)
        act.addWidget(self.btn_revoke)
        act.addWidget(self.btn_delete)
        root.addLayout(act)

        new = QHBoxLayout()
        new.addWidget(QLabel("New link:"))
        self.title = QLineEdit()
        self.title.setPlaceholderText("Name, e.g. Facebook ad December")
        self.title.setMaxLength(32)
        new.addWidget(self.title, 1)
        new.addWidget(QLabel("Max joins"))
        self.limit = QSpinBox()
        self.limit.setRange(0, 99999)
        self.limit.setSpecialValueText("No limit")
        new.addWidget(self.limit)
        new.addWidget(QLabel("Expires in"))
        self.days = QSpinBox()
        self.days.setRange(0, 365)
        self.days.setSuffix(" days")
        self.days.setSpecialValueText("Never")
        new.addWidget(self.days)
        self.approval = QCheckBox("Needs admin approval")
        new.addWidget(self.approval)
        self.btn_create = QPushButton("Create link")
        self.btn_create.setObjectName("primary")
        new.addWidget(self.btn_create)
        root.addLayout(new)

        self.loaded_for = None  # chat id whose data is on screen
        self.btn_refresh.clicked.connect(lambda: self.refresh(force=True))
        self.chat.currentIndexChanged.connect(lambda *_: self.refresh())
        self.btn_create.clicked.connect(self.create)
        self.btn_copy.clicked.connect(self.copy)
        self.btn_post.clicked.connect(self.post)
        self.btn_revoke.clicked.connect(self.revoke)
        self.btn_delete.clicked.connect(self.delete)
        self.approval.toggled.connect(lambda v: self.limit.setEnabled(not v))
        worker.invite_links.connect(self.on_rows)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def refresh(self, force=False):
        """Load data for the chosen chat, but only while this tab is on screen."""
        chat_id = self.chat.currentData()
        if chat_id is None:  # logged out / no groups: clear, so the next login reloads
            self.loaded_for = None
            self.table.setRowCount(0)
            self.rows = []
            self._set_status("")
            return
        if not self.isVisible() or (chat_id == self.loaded_for and not force):
            return
        self.loaded_for = chat_id
        self.table.setRowCount(0)
        self.rows = []
        if chat_id is not None:
            self.worker.load_links(chat_id)

    def _set_status(self, text):
        self.status.setText(text)

    def on_rows(self, chat_id, rows):
        if chat_id != self.chat.currentData():
            return
        if rows is None:
            self.loaded_for = None
            self._set_status("Couldn't load invite links (see the log). Press Refresh to try again.")
            return
        self._set_status("")
        rows = sorted(rows, key=lambda r: (r["state"] != "Active", not r["permanent"], -r["joined"]))
        self.rows = rows
        self.table.setRowCount(len(rows))
        colors = {"Active": STATUS_COLORS["Done"], "Expired": STATUS_COLORS["Skipped"], "Revoked": STATUS_COLORS["Failed"]}
        for i, r in enumerate(rows):
            vals = [r["title"], r["link"], str(r["joined"]), str(r["pending"]) if r["approval"] else "",
                    str(r["limit"]) if r["limit"] else "—", "Yes" if r["approval"] else "No", r["expires"], r["state"]]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c == 7:
                    item.setForeground(QColor(colors.get(v, MUTED)))
                self.table.setItem(i, c, item)

    def _current(self):
        rows = {x.row() for x in self.table.selectedIndexes()}
        return self.rows[min(rows)] if rows and min(rows) < len(self.rows) else None

    def create(self):
        chat_id = self.chat.currentData()
        if chat_id is None:
            QMessageBox.warning(self, "Pick a group", "Choose a group or channel first.")
            return
        self.worker.create_link(chat_id, self.title.text().strip(), self.limit.value(), self.days.value(),
                                self.approval.isChecked())
        self.title.clear()

    def copy(self):
        r = self._current()
        if r:
            QGuiApplication.clipboard().setText(r["link"])

    def post(self):
        r = self._current()
        if not r:
            QMessageBox.information(self, "Pick a link", "Select the invite link to post first.")
            return
        if r["state"] != "Active":
            QMessageBox.warning(self, "Link not active", f"This link is {r['state'].lower()}. Pick an active one.")
            return
        group = self.chat.currentText().rsplit("  (", 1)[0]
        PostLinkDialog(self, self.worker, self.worker.settings, r["link"], group,
                       self.chat.currentData(), r["title"]).exec()

    def revoke(self):
        r = self._current()
        if not r or r["state"] == "Revoked":
            return
        extra = "\n\nThis is the primary link; Telegram will make a new primary link." if r["permanent"] else ""
        if QMessageBox.question(self, "Revoke link", f"Revoke {r['link']}?\nPeople can no longer join with it.{extra}") == QMessageBox.Yes:
            self.worker.revoke_link(self.chat.currentData(), r["link"])

    def delete(self):
        r = self._current()
        if not r:
            QMessageBox.information(self, "Pick a link", "Select the invite link to delete first.")
            return
        if r["permanent"] and r["state"] == "Active":
            QMessageBox.information(self, "Primary link", "The primary link can't be deleted. Press Revoke to "
                                    "replace it with a new primary link; the old one can then be deleted.")
            return
        active = r["state"] != "Revoked"
        name = f"“{r['title']}”  " if r["title"] else ""
        text = (f"Delete {name}{r['link']}?\n\n" +
                ("It's still working: it will be revoked first, so nobody can join with it any more. " if active else "") +
                "The link and its join count disappear from this list. This can't be undone.")
        if QMessageBox.question(self, "Delete link", text) == QMessageBox.Yes:
            self.worker.delete_link(self.chat.currentData(), r["link"], revoke_first=active)
