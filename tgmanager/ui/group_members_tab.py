"""Group Members tab: see and export the member list of a group or channel you run."""
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ..listio import export_table
from .widgets import ChatCombo

COLS = ["Name", "Username", "User ID", "Role", "Joined"]


class GroupMembersTab(QWidget):
    def __init__(self, worker):
        super().__init__()
        self.worker = worker
        self.rows = []
        self.total = 0
        self.is_channel = False
        self.shown = []
        self.loaded_for = None  # chat id whose data is on screen (or loading)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 10)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("Group / channel:"))
        self.chat = ChatCombo(lambda c: c["is_admin"], "No groups or channels where you're an admin")
        top.addWidget(self.chat, 1)
        self.btn_refresh = QPushButton("Refresh")
        top.addWidget(self.btn_refresh)
        root.addLayout(top)

        hint = QLabel("The people in a group or channel you're an admin of. Save the list to Excel as a backup "
                      "or to see who joined when. Telegram may list only part of very large groups and channels.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        root.addWidget(hint)

        filt = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name, @username or ID")
        self.search.setClearButtonEnabled(True)
        self.hide_bots = QCheckBox("Hide bots")
        self.hide_deleted = QCheckBox("Hide deleted accounts")
        filt.addWidget(self.search, 1)
        filt.addWidget(self.hide_bots)
        filt.addWidget(self.hide_deleted)
        root.addLayout(filt)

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
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        root.addWidget(self.table, 1)

        act = QHBoxLayout()
        self.status = QLabel("")
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        self.btn_export = QPushButton("Export to Excel…")
        self.btn_export.setObjectName("primary")
        self.btn_export.setEnabled(False)
        act.addWidget(self.status, 1)
        act.addWidget(self.btn_export)
        root.addLayout(act)

        self.btn_refresh.clicked.connect(lambda: self.refresh(force=True))
        self.chat.currentIndexChanged.connect(lambda *_: self.refresh())
        self.search.textChanged.connect(self._render)
        self.hide_bots.toggled.connect(self._render)
        self.hide_deleted.toggled.connect(self._render)
        self.btn_export.clicked.connect(self.export)
        worker.group_members.connect(self.on_rows)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def _clear(self, text=""):
        self.rows, self.total, self.shown = [], 0, []
        self.table.setRowCount(0)
        self.btn_export.setEnabled(False)
        self.status.setText(text)

    def refresh(self, force=False):
        """Load the list for the chosen chat, but only while this tab is on screen."""
        chat_id = self.chat.currentData()
        if chat_id is None:  # logged out / no groups: clear, so the next login reloads
            self.loaded_for = None
            self.btn_refresh.setEnabled(True)
            self._clear()
            return
        if not self.isVisible() or (chat_id == self.loaded_for and not force):
            return
        self.loaded_for = chat_id
        self._clear("Loading members… (a big group can take a minute)")
        self.btn_refresh.setEnabled(False)
        self.worker.load_members(chat_id)

    def on_rows(self, chat_id, data):
        if chat_id != self.chat.currentData():
            return
        self.btn_refresh.setEnabled(True)
        if data is None:
            self.loaded_for = None  # retry next time
            self._clear("Couldn't load the members (see the log). Press Refresh to try again.")
            return
        self.rows, self.total, self.is_channel = data["rows"], data["total"], data.get("channel", False)
        self._render()

    def _visible_rows(self):
        q = self.search.text().strip().lower().lstrip("@")
        out = []
        for r in self.rows:
            if self.hide_bots.isChecked() and r["bot"]:
                continue
            if self.hide_deleted.isChecked() and r["deleted"]:
                continue
            if q and q not in r["name"].lower() and q not in r["username"].lower() and q != str(r["user_id"]):
                continue
            out.append(r)
        return out

    def _render(self):
        self.shown = self._visible_rows()
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(self.shown))
        for i, r in enumerate(self.shown):
            vals = [r["name"], f"@{r['username']}" if r["username"] else "", str(r["user_id"]), r["role"], r["joined"]]
            for c, v in enumerate(vals):
                self.table.setItem(i, c, QTableWidgetItem(v))
        self.table.setUpdatesEnabled(True)

        bots = sum(r["bot"] for r in self.rows)
        deleted = sum(r["deleted"] for r in self.rows)
        parts = [f"{len(self.rows):,} members"]
        if self.total > len(self.rows):
            why = ("Telegram lists at most 200 subscribers of a channel" if self.is_channel
                   else "Telegram listed only part of this group")
            parts[0] = f"{len(self.rows):,} of {self.total:,} members ({why})"
        if bots:
            parts.append(f"{bots} bot{'s' * (bots != 1)}")
        if deleted:
            parts.append(f"{deleted} deleted account{'s' * (deleted != 1)}")
        if len(self.shown) != len(self.rows):
            parts.append(f"showing {len(self.shown):,}")
        self.status.setText(" · ".join(parts))
        self.btn_export.setEnabled(bool(self.shown))

    def export(self):
        if not self.shown:
            return
        title = self.chat.currentText().rsplit("  (", 1)[0]
        safe = "".join(ch for ch in title if ch.isalnum() or ch in " -_").strip() or "group"
        path, _ = QFileDialog.getSaveFileName(self, "Export members", f"members - {safe}.xlsx",
                                              "Excel (*.xlsx);;CSV (*.csv)")
        if not path:
            return
        # username without "@": a CSV cell starting with "@" would get a "'" in front (formula guard)
        rows = [[r["name"], r["username"], r["user_id"], r["role"], r["joined"]] for r in self.shown]
        try:
            export_table(path, "Members", COLS, rows, widths=(32, 24, 14, 12, 18))
        except Exception as e:
            QMessageBox.warning(self, "Export failed", f"{type(e).__name__}: {e}")
            return
        self.status.setText(f"Saved {len(rows):,} members to {path}")
