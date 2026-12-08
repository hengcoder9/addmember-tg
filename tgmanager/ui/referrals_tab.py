"""Referrals tab: give each person their own invite link and rank who brought in the most people.

Every referral link is a normal Telegram invite link titled "Ref: <name>", so the counts come
straight from Telegram and also show on the Invite Links tab.
"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSplitter,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..listio import export_table
from ..worker import REF_NAME_MAX
from .post_dialog import PostLinkDialog
from .theme import MUTED, STATUS_COLORS
from .widgets import ChatCombo, Counter

COLS = ["#", "Referrer", "Joined", "Waiting", "Link", "Created", "State"]
PEOPLE_COLS = ["Name", "Username", "Joined at"]
MEDALS = {1: "#fbbf24", 2: "#cbd5e1", 3: "#d97706"}
SHARE_TEXT = "Join {group} with my invite link: {link}"


def _table(cols):
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(32)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setAlternatingRowColors(True)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    return t


class AddManyDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Add many referrers")
        self.resize(420, 420)
        lay = QVBoxLayout(self)
        lbl = QLabel("One name per line, e.g. a member's name or @username. "
                     f"Names longer than {REF_NAME_MAX} characters are shortened.")
        lbl.setWordWrap(True)
        lbl.setObjectName("muted")
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("Dara\nSreyneang\n@sokha_kh")
        self.approval = QCheckBox("New members need admin approval")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Create links")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(lbl)
        lay.addWidget(self.text, 1)
        lay.addWidget(self.approval)
        lay.addWidget(buttons)

    def names(self):
        seen, out = set(), []
        for line in self.text.toPlainText().splitlines():
            name = line.strip().strip(",;")
            if name and name.lower() not in seen:
                seen.add(name.lower())
                out.append(name)
        return out


class ReferralsTab(QWidget):
    def __init__(self, worker):
        super().__init__()
        self.worker = worker
        self.rows = []
        self.loaded_for = None
        self.people_for = None

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 10)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("Group / channel:"))
        self.chat = ChatCombo(lambda c: c["can_manage_links"])
        top.addWidget(self.chat, 1)
        self.show_revoked = QCheckBox("Show revoked")
        top.addWidget(self.show_revoked)
        self.btn_refresh = QPushButton("Refresh")
        top.addWidget(self.btn_refresh)
        root.addLayout(top)

        hint = QLabel("Give each member their own invite link. Everyone who joins with it counts for them, "
                      "so you can see and reward your best inviters.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        root.addWidget(hint)

        stats = QHBoxLayout()
        self.c_refs = Counter("Referrers")
        self.c_joined = Counter("Joined with referral links")
        self.c_waiting = Counter("Waiting for approval")
        self.c_top = Counter("Top inviter", "—")
        for c in (self.c_refs, self.c_joined, self.c_waiting, self.c_top):
            stats.addWidget(c, 1)
        root.addLayout(stats)

        # leaderboard | who joined
        self.table = _table(COLS)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        self.people_title = QLabel("Who joined")
        self.people_title.setObjectName("h2")
        self.people = _table(PEOPLE_COLS)
        self.people.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.people_status = QLabel("Pick a referrer to see who joined with their link.")
        self.people_status.setObjectName("muted")
        self.people_status.setWordWrap(True)
        rl.addWidget(self.people_title)
        rl.addWidget(self.people, 1)
        rl.addWidget(self.people_status)
        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.table)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([680, 380])
        root.addWidget(split, 1)

        act = QHBoxLayout()
        self.status = QLabel("")
        self.status.setObjectName("muted")
        act.addWidget(self.status, 1)
        self.btn_copy = QPushButton("Copy link")
        self.btn_copy_msg = QPushButton("Copy invite message")
        self.btn_copy_msg.setToolTip("A ready-to-send message with the link, for the referrer to share.")
        self.btn_post = QPushButton("Post to my group…")
        self.btn_post.setToolTip("Post the selected referral link as a message in a group or channel you run")
        self.btn_export = QPushButton("Export leaderboard")
        self.btn_revoke = QPushButton("Revoke")
        self.btn_revoke.setObjectName("danger")
        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setObjectName("danger")
        for b in (self.btn_copy, self.btn_copy_msg, self.btn_post, self.btn_export, self.btn_revoke, self.btn_delete):
            act.addWidget(b)
        root.addLayout(act)

        new = QHBoxLayout()
        new.addWidget(QLabel("New referrer:"))
        self.name = QLineEdit()
        self.name.setPlaceholderText("Name or @username of the person who will share the link")
        self.name.setMaxLength(REF_NAME_MAX)
        new.addWidget(self.name, 1)
        self.approval = QCheckBox("Needs admin approval")
        new.addWidget(self.approval)
        self.btn_create = QPushButton("Create link")
        self.btn_create.setObjectName("primary")
        self.btn_many = QPushButton("Add many…")
        new.addWidget(self.btn_create)
        new.addWidget(self.btn_many)
        root.addLayout(new)

        self.btn_refresh.clicked.connect(lambda: self.refresh(force=True))
        self.chat.currentIndexChanged.connect(lambda *_: self.refresh())
        self.show_revoked.toggled.connect(lambda *_: self._render())
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.btn_create.clicked.connect(self.create_one)
        self.name.returnPressed.connect(self.create_one)
        self.btn_many.clicked.connect(self.create_many)
        self.btn_copy.clicked.connect(self.copy_link)
        self.btn_copy_msg.clicked.connect(self.copy_message)
        self.btn_post.clicked.connect(self.post)
        self.btn_export.clicked.connect(self.export)
        self.btn_revoke.clicked.connect(self.revoke)
        self.btn_delete.clicked.connect(self.delete)
        worker.referrals.connect(self.on_rows)
        worker.importers.connect(self.on_people)
        self._update_buttons()

    # ------------------------------------------------------------------ loading
    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def refresh(self, force=False):
        chat_id = self.chat.currentData()
        if chat_id is None:
            self.loaded_for = None
            self.rows = []
            self._render()
            self.status.setText("")
            return
        if not self.isVisible() or (chat_id == self.loaded_for and not force):
            return
        self.loaded_for = chat_id
        self.status.setText("Loading…")
        self.worker.load_referrals(chat_id)

    def on_rows(self, chat_id, rows):
        if chat_id != self.chat.currentData():
            return
        if rows is None:
            self.loaded_for = None
            self.status.setText("Couldn't load referral links (see the log). Press Refresh to try again.")
            return
        self.status.setText("")
        self.rows = rows
        self._render()

    def _visible_rows(self):
        rows = [r for r in self.rows if self.show_revoked.isChecked() or r["state"] != "Revoked"]
        return sorted(rows, key=lambda r: (r["state"] == "Revoked", -r["joined"], -r["pending"], r["name"].lower()))

    def _render(self):
        selected = self._current()
        keep = selected["link"] if selected else None
        active = [r for r in self.rows if r["state"] != "Revoked"]
        self.c_refs.set(len(active))
        self.c_joined.set(sum(r["joined"] for r in self.rows), STATUS_COLORS["Done"])
        self.c_waiting.set(sum(r["pending"] for r in self.rows), STATUS_COLORS["Privacy"])
        best = max(self.rows, key=lambda r: r["joined"], default=None)
        self.c_top.set(f"{best['name']} ({best['joined']})" if best and best["joined"] else "—", MEDALS[1])

        self.shown = self._visible_rows()
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.shown))
        colors = {"Active": STATUS_COLORS["Done"], "Expired": STATUS_COLORS["Skipped"], "Revoked": STATUS_COLORS["Failed"]}
        rank = 0
        select_row = -1
        for i, r in enumerate(self.shown):
            if r["state"] != "Revoked":
                rank += 1
            place = str(rank) if r["state"] != "Revoked" else "—"
            vals = [place, r["name"], str(r["joined"]), str(r["pending"]) if r["approval"] else "",
                    r["link"], r["created"], r["state"]]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c in (0, 2, 3):
                    item.setTextAlignment(Qt.AlignCenter)
                if c == 0 and r["state"] != "Revoked" and rank in MEDALS and r["joined"]:
                    item.setForeground(QColor(MEDALS[rank]))
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                if c == 2:
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                if c == 6:
                    item.setForeground(QColor(colors.get(v, MUTED)))
                self.table.setItem(i, c, item)
            if r["link"] == keep:
                select_row = i
        self.table.blockSignals(False)
        if select_row >= 0:
            self.table.selectRow(select_row)
        else:
            self.table.clearSelection()
            self._selection_changed()
        if not self.shown and self.chat.currentData() is not None and not self.status.text():
            self.status.setText("No referral links yet. Add a referrer below.")
        self._update_buttons()

    # ------------------------------------------------------------------ who joined
    def _current(self):
        rows = {x.row() for x in self.table.selectedIndexes()}
        shown = getattr(self, "shown", [])
        return shown[min(rows)] if rows and min(rows) < len(shown) else None

    def _selection_changed(self):
        r = self._current()
        self._update_buttons()
        self.people.setRowCount(0)
        if not r:
            self.people_for = None
            self.people_title.setText("Who joined")
            self.people_status.setText("Pick a referrer to see who joined with their link.")
            return
        self.people_title.setText(f"Who joined with {r['name']}'s link")
        if r["joined"] == 0:
            self.people_for = None
            self.people_status.setText("Nobody has joined with this link yet.")
            return
        self.people_for = r["link"]
        self.people_status.setText("Loading…")
        self.worker.load_importers(self.chat.currentData(), r["link"])

    def on_people(self, link, rows):
        if link != self.people_for:
            return
        if rows is None:
            self.people_status.setText("Couldn't load who joined (see the log).")
            return
        self.people.setRowCount(len(rows))
        for i, p in enumerate(rows):
            for c, v in enumerate((p["name"], f"@{p['username']}" if p["username"] else "", p["date"])):
                self.people.setItem(i, c, QTableWidgetItem(v))
        self.people_status.setText(f"{len(rows)} people joined with this link.")

    # ------------------------------------------------------------------ actions
    def _update_buttons(self):
        r = self._current()
        for b in (self.btn_copy, self.btn_copy_msg):
            b.setEnabled(bool(r) and r["state"] == "Active")
        self.btn_revoke.setEnabled(bool(r) and r["state"] != "Revoked")
        self.btn_revoke.setVisible(not (r and r["state"] == "Revoked"))
        self.btn_delete.setVisible(bool(r) and r["state"] == "Revoked")
        self.btn_export.setEnabled(bool(self.rows))
        has_chat = self.chat.currentData() is not None
        for w in (self.btn_create, self.btn_many, self.btn_refresh):
            w.setEnabled(has_chat)

    def _chat_title(self):
        return self.chat.currentText().rsplit("  (", 1)[0]

    def _need_chat(self):
        if self.chat.currentData() is None:
            QMessageBox.warning(self, "Pick a group", "Log in and choose a group or channel first.")
            return False
        return True

    def create_one(self):
        name = self.name.text().strip()
        if not name or not self._need_chat():
            return
        if any(r["name"].lower() == name.lower() and r["state"] != "Revoked" for r in self.rows):
            QMessageBox.information(self, "Already added", f"{name} already has a referral link.")
            return
        self.worker.create_referrals(self.chat.currentData(), [name], self.approval.isChecked())
        self.name.clear()
        self.status.setText(f"Creating a link for {name}…")

    def create_many(self):
        if not self._need_chat():
            return
        dlg = AddManyDialog(self)
        dlg.approval.setChecked(self.approval.isChecked())
        if dlg.exec() != QDialog.Accepted:
            return
        names = dlg.names()
        if not names:
            return
        if len(names) > 200:
            QMessageBox.warning(self, "Too many", "Add up to 200 referrers at a time.")
            return
        self.worker.create_referrals(self.chat.currentData(), names, dlg.approval.isChecked())
        self.status.setText(f"Creating {len(names)} links… (about {max(1, round(len(names) * 1.6 / 60))} min)")

    def copy_link(self):
        r = self._current()
        if r:
            QGuiApplication.clipboard().setText(r["link"])
            self.status.setText(f"Copied {r['name']}'s link.")

    def copy_message(self):
        r = self._current()
        if r:
            QGuiApplication.clipboard().setText(SHARE_TEXT.format(group=self._chat_title(), link=r["link"]))
            self.status.setText(f"Copied an invite message with {r['name']}'s link. Send it to them to share.")

    def post(self):
        r = self._current()
        if not r:
            QMessageBox.information(self, "Pick a referrer", "Select the referral link to post first.")
            return
        if r["state"] != "Active":
            QMessageBox.warning(self, "Link not active", f"This link is {r['state'].lower()}. Pick an active one.")
            return
        PostLinkDialog(self, self.worker, self.worker.settings, r["link"], self._chat_title(),
                       self.chat.currentData(), r["name"]).exec()

    def revoke(self):
        r = self._current()
        if r and QMessageBox.question(
                self, "Revoke link", f"Revoke {r['name']}'s link?\nNobody can join with it any more. "
                                     "Their count is kept.") == QMessageBox.Yes:
            self.worker.revoke_referral(self.chat.currentData(), r["link"])

    def delete(self):
        r = self._current()
        if r and QMessageBox.question(
                self, "Delete link", f"Delete {r['name']}'s revoked link and its count? This can't be undone."
        ) == QMessageBox.Yes:
            self.worker.delete_referral(self.chat.currentData(), r["link"])

    def export(self):
        if not self.rows:
            return
        safe = "".join(ch for ch in self._chat_title() if ch.isalnum() or ch in " -_").strip() or "group"
        path, _ = QFileDialog.getSaveFileName(self, "Export leaderboard", f"referrals - {safe}.xlsx",
                                              "Excel (*.xlsx);;CSV (*.csv)")
        if not path:
            return
        rows, rank = [], 0
        for r in self._visible_rows():
            rank += r["state"] != "Revoked"
            rows.append([rank if r["state"] != "Revoked" else "", r["name"], r["joined"],
                         r["pending"] if r["approval"] else "", r["link"], r["created"], r["state"]])
        try:
            export_table(path, "Referrals", COLS, rows, widths=(6, 28, 10, 10, 40, 18, 10))
        except Exception as e:
            QMessageBox.warning(self, "Export failed", f"{type(e).__name__}: {e}")
            return
        self.status.setText(f"Saved {len(rows)} rows to {path}")
