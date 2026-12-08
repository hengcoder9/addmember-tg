"""Join Requests tab: approve or decline people who asked to join your group."""
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .widgets import ChatCombo

COLS = ["Name", "Username", "Asked on", "Message / bio"]


class RequestsTab(QWidget):
    def __init__(self, worker):
        super().__init__()
        self.worker = worker
        self.rows = []
        self.shown_chat = None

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

        hint = QLabel("People who opened an invite link that needs approval show up here. "
                      "Make such a link on the Invite Links tab (tick “Needs admin approval”).")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.Stretch)
        root.addWidget(self.table, 1)

        act = QHBoxLayout()
        self.count = QLabel("")
        self.count.setObjectName("muted")
        self.btn_approve = QPushButton("Approve selected")
        self.btn_approve.setObjectName("primary")
        self.btn_decline = QPushButton("Decline selected")
        self.btn_decline.setObjectName("danger")
        self.btn_approve_all = QPushButton("Approve all")
        self.btn_decline_all = QPushButton("Decline all")
        act.addWidget(self.count, 1)
        for b in (self.btn_decline_all, self.btn_approve_all, self.btn_decline, self.btn_approve):
            act.addWidget(b)
        root.addLayout(act)

        self.loaded_for = None  # chat id whose data is on screen
        self.btn_refresh.clicked.connect(lambda: self.refresh(force=True))
        self.chat.currentIndexChanged.connect(lambda *_: self.refresh())
        self.btn_approve.clicked.connect(lambda: self.decide(True))
        self.btn_decline.clicked.connect(lambda: self.decide(False))
        self.btn_approve_all.clicked.connect(lambda: self.decide_all(True))
        self.btn_decline_all.clicked.connect(lambda: self.decide_all(False))
        worker.join_requests.connect(self.on_rows)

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
        self.count.setText("")
        if chat_id is not None:
            self.count.setText("Loading…")
            self.worker.load_join_requests(chat_id)

    def _set_status(self, text):
        self.count.setText(text)

    def on_rows(self, chat_id, rows):
        if chat_id != self.chat.currentData():
            return
        if rows is None:
            self.loaded_for = None  # retry next time
            self._set_status("Couldn't load join requests (see the log). Press Refresh to try again.")
            return
        self.rows = rows
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            vals = [r["name"], f"@{r['username']}" if r["username"] else "", r["date"], r["about"]]
            for c, v in enumerate(vals):
                self.table.setItem(i, c, QTableWidgetItem(v))
        self.count.setText(f"{len(rows)} waiting for approval")

    def _selected_ids(self):
        return [self.rows[i]["user_id"] for i in sorted({x.row() for x in self.table.selectedIndexes()})
                if i < len(self.rows)]

    def decide(self, approve):
        ids = self._selected_ids()
        if not ids:
            QMessageBox.information(self, "Select people", "Select one or more rows first.")
            return
        verb = "Approve" if approve else "Decline"
        if QMessageBox.question(self, verb, f"{verb} {len(ids)} join request(s)?") == QMessageBox.Yes:
            self.worker.decide_join_requests(self.chat.currentData(), ids, approve)

    def decide_all(self, approve):
        if not self.rows or self.chat.currentData() is None:
            return
        verb = "Approve" if approve else "Decline"
        if QMessageBox.question(self, f"{verb} all", f"{verb} ALL pending join requests for\n“{self.chat.currentText()}”?") == QMessageBox.Yes:
            self.worker.decide_all_join_requests(self.chat.currentData(), approve)
