"""Members tab: import a list of people who agreed to join, check it, add them."""
import re
from collections import Counter as Tally

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QSpinBox,
                               QStyle, QTableView, QVBoxLayout, QWidget)

from .. import listio
from ..store import MAX_DAILY, SAFE_DAILY
from .contacts_dialog import ContactsDialog
from .signup_dialog import SignupFormDialog
from .theme import MUTED, STATUS_COLORS
from .widgets import COUNTRIES, ChatCombo, Counter, avatar_pixmap

COLS = ["#", "Name", "Username / Phone", "Status", "Select", "Note"]
SEL, NOTE = 4, 5   # tick column (who to check / add) and note column
CHECKABLE = ("Pending", "Not found", "Checking")
# statuses of rows Telegram has looked up (the worker knows the person), so they can get a chat message
# ("Link sent" rows already got a private message: the invite link)
MESSAGEABLE = ("Ready", "Done", "Already member", "Privacy")


def _who(r):
    if r["username"] and r["phone"]:
        return f"@{r['username']}  ·  {r['phone']}"
    return f"@{r['username']}" if r["username"] else r["phone"]


class PeopleModel(QAbstractTableModel):
    """The Members list as a model: Qt asks only for the rows on screen, so thousands of rows stay smooth.

    Rows are the tab's own dicts; avatars are drawn the first time a row is shown and kept in r["_icon"].
    """
    picked_changed = Signal(int, bool)   # a tick box was clicked: (row, ticked)

    def __init__(self, rows):
        super().__init__()
        self.rows = rows
        self._bold = QFont()
        self._bold.setBold(True)
        self._muted = QColor(MUTED)
        self._colors = {k: QColor(v) for k, v in STATUS_COLORS.items()}

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rows_added(self, start):
        if start < len(self.rows):
            self.beginInsertRows(QModelIndex(), start, len(self.rows) - 1)
            self.endInsertRows()

    def changed(self, first=0, last=None, col_from=0, col_to=len(COLS) - 1):
        if not self.rows:
            return
        last = len(self.rows) - 1 if last is None else last
        self.dataChanged.emit(self.index(first, col_from), self.index(last, col_to))

    # --- Qt model API
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation != Qt.Horizontal:
            return None
        if role == Qt.DisplayRole:
            return COLS[section]
        if role == Qt.ToolTipRole and section == SEL:
            return "Click to tick or untick everyone"
        return None

    def flags(self, index):
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        return f | Qt.ItemIsUserCheckable if index.column() == SEL else f

    def data(self, index, role=Qt.DisplayRole):
        i, c = index.row(), index.column()
        if i >= len(self.rows):
            return None
        r = self.rows[i]
        if role == Qt.DisplayRole:
            if c == 0:
                return str(i + 1)
            if c == 1:
                return r["tg_name"] or r["name"] or "—"
            if c == 2:
                return _who(r)
            if c == 3:
                return r["status"]
            if c == NOTE:
                return r["detail"]
            return None
        if role == Qt.CheckStateRole and c == SEL:
            return Qt.Checked if r.get("picked", True) else Qt.Unchecked
        if role == Qt.DecorationRole and c == 1:
            if r.get("_icon") is None:
                name = r["tg_name"] or r["name"]
                r["_icon"] = QIcon(avatar_pixmap(r["avatar"], name or _who(r).lstrip("@")))
            return r["_icon"]
        if role == Qt.ForegroundRole:
            if c == 3:
                return self._colors.get(r["status"], self._muted)
            if c == NOTE:
                return self._muted
        if role == Qt.FontRole and c == 3:
            return self._bold
        if role == Qt.TextAlignmentRole and c == 0:
            return int(Qt.AlignCenter)
        if role == Qt.ToolTipRole and c == NOTE and r["detail"]:
            return r["detail"]
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.CheckStateRole or index.column() != SEL or index.row() >= len(self.rows):
            return False
        on = Qt.CheckState(value) == Qt.Checked
        self.rows[index.row()]["picked"] = on
        self.dataChanged.emit(index, index, [Qt.CheckStateRole])
        self.picked_changed.emit(index.row(), on)
        return True


class MembersTab(QWidget):
    def __init__(self, worker, settings, usage):
        super().__init__()
        self.worker = worker
        self.settings = settings
        self.usage = usage
        self.rows = []
        self.account_id = None
        self.job = None

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 10)
        root.setSpacing(10)

        # --- list toolbar
        bar = QHBoxLayout()
        st = self.style()
        self.btn_import = QPushButton(st.standardIcon(QStyle.SP_DirOpenIcon), " Import list")
        self.btn_import.setToolTip("Excel (.xlsx), CSV or TXT with usernames and/or phone numbers")
        self.btn_add_one = QPushButton("+ Add person")
        self.btn_contacts = QPushButton("From contacts")
        self.btn_contacts.setToolTip("Search your saved Telegram contacts and tick who to put on the list")
        self.btn_signup = QPushButton("Sign-up form…")
        self.btn_signup.setToolTip("Make a Google Form where people ask to join, then import their answers")
        self.btn_remove = QPushButton("Remove selected")
        self.btn_clear = QPushButton("Clear")
        self.btn_export = QPushButton(st.standardIcon(QStyle.SP_DialogSaveButton), " Export results")
        self.file_label = QLabel("No list loaded")
        self.file_label.setObjectName("muted")
        for b in (self.btn_import, self.btn_add_one, self.btn_contacts, self.btn_signup, self.btn_remove,
                  self.btn_clear):
            bar.addWidget(b)
        bar.addSpacing(10)
        bar.addWidget(QLabel("Local numbers:"))
        self.country = QComboBox()
        self.country.setToolTip("Country code added to numbers written without one, e.g. 012 345 678 → +855 12 345 678. "
                                "Applies to the next import or person you add.")
        for name, code in COUNTRIES:
            self.country.addItem(f"{code}  {name}", code)
        self.country.addItem("None (need +code)", "")
        self.country.setFixedWidth(170)
        self.country.view().setMinimumWidth(230)
        i = self.country.findData(settings.get("default_country") or "")
        self.country.setCurrentIndex(i if i >= 0 else 0)
        self.country.currentIndexChanged.connect(
            lambda *_: self.settings.set(default_country=self.country.currentData()))
        bar.addWidget(self.country)
        bar.addWidget(self.file_label, 1)
        bar.addWidget(self.btn_export)
        root.addLayout(bar)

        # --- table
        self.model = PeopleModel(self.rows)
        self.table = QTableView()
        self.table.setModel(self.model)
        v = self.table.verticalHeader()
        v.setVisible(False)
        v.setSectionResizeMode(QHeaderView.Fixed)   # every row the same height: no per-row measuring
        v.setDefaultSectionSize(44)
        self.table.setIconSize(QSize(34, 34))
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        h = self.table.horizontalHeader()
        # fixed/interactive widths only: "resize to contents" re-measures every row on each change
        for col, mode, width in ((0, QHeaderView.Fixed, 58), (1, QHeaderView.Interactive, 260),
                                 (2, QHeaderView.Interactive, 230), (3, QHeaderView.Interactive, 130),
                                 (SEL, QHeaderView.Fixed, 64)):
            h.setSectionResizeMode(col, mode)
            self.table.setColumnWidth(col, width)
        h.setSectionResizeMode(NOTE, QHeaderView.Stretch)
        h.setSectionsClickable(True)
        root.addWidget(self.table, 1)
        # counters are recounted at most a few times a second, not once per row update
        self._counter_timer = QTimer(self)
        self._counter_timer.setSingleShot(True)
        self._counter_timer.setInterval(150)
        self._counter_timer.timeout.connect(self._refresh_counters)

        # --- consent + options
        self.consent = QCheckBox("Everyone on this list agreed to be added to my group and to get messages from me (required)")
        root.addWidget(self.consent)

        opts = QHBoxLayout()
        opts.addWidget(QLabel("Add to:"))
        self.chat = ChatCombo(lambda c: c["can_add"], "No groups you're allowed to add people to")
        opts.addWidget(self.chat, 1)
        opts.addSpacing(10)
        opts.addWidget(QLabel("Wait between adds"))
        self.delay = QSpinBox()
        self.delay.setRange(10, 3600)
        self.delay.setSuffix(" s")
        self.delay.setValue(int(settings.get("delay")))
        opts.addWidget(self.delay)
        opts.addWidget(QLabel("Max per day (adds + links)"))
        self.limit = QSpinBox()
        self.limit.setRange(1, MAX_DAILY)
        self.limit.setValue(int(settings.get("daily_limit")))
        opts.addWidget(self.limit)
        root.addLayout(opts)

        # or pick the group by pasting its link / @username
        by_link = QHBoxLayout()
        by_link.addWidget(QLabel("Or by link:"))
        self.target_link = QLineEdit()
        self.target_link.setPlaceholderText("Paste a group/channel link (t.me/name, t.me/+…) or @username, then press Use")
        self.btn_use_link = QPushButton("Use")
        self.target_note = QLabel("")
        self.target_note.setObjectName("muted")
        self.target_note.setWordWrap(True)
        by_link.addWidget(self.target_link, 1)
        by_link.addWidget(self.btn_use_link)
        by_link.addWidget(self.target_note, 1)
        root.addLayout(by_link)

        opts2 = QHBoxLayout()
        self.send_link = QCheckBox("If privacy settings block adding, send them the invite link instead")
        self.send_link.setChecked(bool(settings.get("send_link_on_privacy")))
        self.btn_msg = QPushButton("Edit message…")
        opts2.addWidget(self.send_link)
        opts2.addWidget(self.btn_msg)
        opts2.addSpacing(24)
        opts2.addWidget(QLabel("Chat message:"))
        self.btn_chat_msg = QPushButton("Edit chat message…")
        self.btn_chat_msg.setToolTip("The private message “Send message” sends to the ticked people on your list")
        opts2.addWidget(self.btn_chat_msg)
        opts2.addStretch(1)
        root.addLayout(opts2)

        # --- counters
        cnt = QHBoxLayout()
        self.c_total = Counter("Total")
        self.c_ready = Counter("Ready")
        self.c_added = Counter("Added")
        self.c_already = Counter("Already in")
        self.c_link = Counter("Link sent")
        self.c_msg = Counter("Messaged")
        self.c_skip = Counter("Skipped / failed")
        self.c_today = Counter("Used today")
        self.c_today.setToolTip("Add requests, invite links and chat messages sent today by all your accounts on "
                                "this computer, out of the daily maximum (shared, so switching accounts doesn't raise it)")
        for c in (self.c_total, self.c_ready, self.c_added, self.c_already, self.c_link, self.c_msg, self.c_skip,
                  self.c_today):
            cnt.addWidget(c)
        root.addLayout(cnt)

        # --- actions
        act = QHBoxLayout()
        self.btn_check = QPushButton("Check list")
        self.btn_check.setToolTip("Look everyone up on Telegram so you can see who they are before adding")
        self.btn_start = QPushButton("Start adding")
        self.btn_start.setObjectName("primary")
        self.btn_pause = QPushButton("Pause")
        self.btn_stop = QPushButton("Cancel")
        self.btn_stop.setObjectName("pill")
        act.addWidget(self.btn_check)
        act.addSpacing(12)
        self.btn_sel_all = QPushButton("Select all")
        self.btn_sel_none = QPushButton("Unselect all")
        self.sel_label = QLabel("")
        self.sel_label.setObjectName("muted")
        act.addWidget(self.btn_sel_all)
        act.addWidget(self.btn_sel_none)
        act.addWidget(self.sel_label)
        act.addStretch(1)
        act.addWidget(self.btn_pause)
        act.addWidget(self.btn_stop)
        self.btn_send_msg = QPushButton("Send message")
        self.btn_send_msg.setToolTip("Send your chat message privately to the ticked people who were checked")
        act.addWidget(self.btn_send_msg)
        act.addWidget(self.btn_start)
        root.addLayout(act)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        root.addWidget(self.bar)

        # --- wiring
        self.btn_import.clicked.connect(self.import_list)
        self.btn_signup.clicked.connect(self.signup_form)
        self.btn_add_one.clicked.connect(self.add_one)
        self.btn_contacts.clicked.connect(self.pick_contacts)
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_clear.clicked.connect(self.clear)
        self.btn_export.clicked.connect(self.export)
        self.btn_check.clicked.connect(self.check)
        self.btn_start.clicked.connect(self.start)
        self.btn_pause.clicked.connect(self.toggle_pause)
        self.btn_stop.clicked.connect(self.worker.stop)
        self.btn_msg.clicked.connect(self.edit_message)
        self.btn_chat_msg.clicked.connect(self.edit_chat_message)
        self.btn_send_msg.clicked.connect(self.send_message)
        self.delay.valueChanged.connect(lambda v: self.settings.set(delay=v))
        self.limit.valueChanged.connect(self._limit_changed)
        self.send_link.toggled.connect(lambda v: self.settings.set(send_link_on_privacy=v))
        self.btn_sel_all.clicked.connect(lambda: self.set_picked(True))
        self.btn_sel_none.clicked.connect(lambda: self.set_picked(False))
        self.model.picked_changed.connect(self._tick_clicked)
        h.sectionClicked.connect(self._header_clicked)
        self.table.installEventFilter(self)
        self.consent.toggled.connect(self._update_buttons)
        self._lookup = 0               # number of the newest link lookup
        self._lookup_pending = False
        self._target_from_link = None  # group picked by the last successful link lookup
        self.chat.currentIndexChanged.connect(self._chat_changed)
        self.btn_use_link.clicked.connect(self.use_target_link)
        self.target_link.returnPressed.connect(self.use_target_link)
        self.target_link.textChanged.connect(self._update_buttons)
        worker.target_resolved.connect(self.on_target_resolved)
        worker.row_update.connect(self.on_row_update)
        worker.progress.connect(self.on_progress)
        worker.job_state.connect(self.on_job_state)
        self._update_buttons()
        self._refresh_counters()

    # ------------------------------------------------------------------ list editing
    def _set_rows(self, people, source):
        self.worker.forget_people()
        self.rows = [{"username": p["username"], "phone": p["phone"], "name": p.get("name", ""),
                      "tg_name": "", "user_id": "", "status": "Pending", "detail": "", "time": "",
                      "avatar": None, "picked": True} for p in people]
        self.consent.setChecked(False)
        self.file_label.setText(source)
        self.model.set_rows(self.rows)
        self._refresh_counters()
        self._update_buttons()

    def use_target_link(self):
        text = self.target_link.text().strip()
        if not text or not self.btn_use_link.isEnabled():
            return
        self._lookup += 1            # only the newest lookup's answer is used
        self._lookup_pending = True
        self._set_target_note("Looking it up…")
        self._update_buttons()
        self.worker.resolve_target(text, self._lookup)

    def _set_target_note(self, text, status=None):
        self.target_note.setStyleSheet(f"color: {STATUS_COLORS[status]};" if status else "")
        self.target_note.setText(text)

    def on_target_resolved(self, token, chat_id, message):
        if token != self._lookup:
            return                    # an older lookup, or one from before an account switch
        self._lookup_pending = False
        if self.job is not None:      # never change the group while people are being added
            self._set_target_note("Not changed: wait until the current run has finished.", "Skipped")
        elif chat_id is None:
            self._set_target_note(message, "Skipped")
        else:
            idx = self.chat.findData(chat_id)
            if idx >= 0:
                self._target_from_link = chat_id
                self.chat.setCurrentIndex(idx)
                self.target_link.clear()
                self._set_target_note(message, "Done")
            else:
                self._set_target_note("Couldn't select that group here. Press Refresh groups on the Account tab "
                                      "and try again.", "Skipped")
        self._update_buttons()

    def _chat_changed(self, *_):
        # a note about a group that is no longer selected would be misleading
        if self.chat.currentData() != self._target_from_link and not self._lookup_pending:
            self._target_from_link = None
            self._set_target_note("")
        self._update_buttons()

    def signup_form(self):
        group = self.chat.currentText().rsplit("  (", 1)[0] if self.chat.currentData() is not None else ""
        SignupFormDialog(self, self.settings, group, self._import_when_free).exec()

    def _import_when_free(self):
        if self.btn_import.isEnabled():     # not while adding is running
            self.import_list()

    def import_list(self):
        if self.job:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import people who agreed to join", "",
                                              "Lists (*.xlsx *.xlsm *.csv *.txt);;All files (*)")
        if not path:
            return
        try:
            people, problems = listio.read_people(path, self.country.currentData())
        except Exception as e:
            QMessageBox.warning(self, "Can't read file", f"{type(e).__name__}: {e}")
            return
        if problems:
            shown = "\n".join(problems[:15]) + (f"\n… and {len(problems) - 15} more" if len(problems) > 15 else "")
            QMessageBox.warning(self, "Some rows were skipped", f"{len(problems)} row(s) can't be used:\n\n{shown}")
        if not people:
            QMessageBox.information(self, "Nothing found",
                                    "No usernames or phone numbers found.\n\nUse a column named "
                                    "“username” or “phone” (and optionally “name”), or one value per line.")
            return
        if self.rows and QMessageBox.question(self, "Replace list?",
                                              f"Replace the current {len(self.rows)} rows with {len(people)} from this file?") != QMessageBox.Yes:
            return
        name = re.split(r"[\\/]", path)[-1]
        self._set_rows(people, f"{name} · {len(people)} people")

    def add_one(self):
        if self.job:
            return
        cc = self.country.currentData()
        text, ok = QInputDialog.getText(self, "Add person", f"Username (e.g. @name) or phone ({cc or '+'}… or 0…):"
                                        if cc else "Username (e.g. @name) or phone (+855…):")
        if not ok or not text.strip():
            return
        username, phone = listio.clean_username(text), ""
        if not username:
            phone = listio.clean_phone(text, cc)
        if not username and not phone:
            QMessageBox.warning(self, "Not valid", "Enter a Telegram username or a phone number " +
                                ("(local numbers get " + cc + ")." if cc else "in international format (+855…)."))
            return
        key = username.lower() or phone
        if any((r["username"].lower() or r["phone"]) == key for r in self.rows):
            QMessageBox.information(self, "Already on the list", "That person is already on the list.")
            return
        self.rows.append({"username": username, "phone": phone, "name": "", "tg_name": "", "user_id": "",
                          "status": "Pending", "detail": "", "time": "", "avatar": None, "picked": True})
        self.model.rows_added(len(self.rows) - 1)
        if self.file_label.text() == "No list loaded":
            self.file_label.setText("Typed in")
        self.consent.setChecked(False)  # the new person must be covered by the confirmation too
        self._refresh_counters()
        self._update_buttons()

    def pick_contacts(self):
        if self.job or self.account_id is None:
            return
        on_list = ({r["user_id"] for r in self.rows if r.get("user_id")},
                   {r["username"].lower() for r in self.rows if r["username"]},
                   {r["phone"] for r in self.rows if r["phone"]})
        dlg = ContactsDialog(self, self.worker, on_list)
        if dlg.exec() != ContactsDialog.Accepted:
            return
        picked = dlg.selected()
        if not picked:
            return
        start = len(self.rows)
        for c in picked:
            self.rows.append({"username": c["username"], "phone": c["phone"], "name": c["name"], "tg_name": "",
                              "user_id": c["id"], "status": "Pending", "detail": "", "time": "", "avatar": None,
                              "picked": True})
        self.model.rows_added(start)
        if self.file_label.text() == "No list loaded":
            self.file_label.setText("From contacts")
        self.consent.setChecked(False)  # new people must be covered by the confirmation too
        self.worker.use_contacts([(start + n, c["id"]) for n, c in enumerate(picked)])
        self._refresh_counters()
        self._update_buttons()

    def remove_selected(self):
        if self.job:
            return
        sel = self._highlighted()
        if not sel:
            return
        sel = set(sel)
        keep = [r for i, r in enumerate(self.rows) if i not in sel]
        # indices change, so resolved people must be looked up again
        for r in keep:
            if r["status"] in ("Ready", "Checking"):
                r["status"], r["detail"] = "Pending", ""
        self.worker.forget_people()
        src = self.file_label.text()
        self.rows = keep
        self.model.set_rows(self.rows)
        self.file_label.setText(src)
        self._refresh_counters()
        self._update_buttons()

    def clear(self):
        if self.job or not self.rows:
            return
        if QMessageBox.question(self, "Clear list", f"Remove all {len(self.rows)} rows?") == QMessageBox.Yes:
            self._set_rows([], "No list loaded")

    def export(self):
        if not self.rows:
            QMessageBox.information(self, "Nothing to export", "Import a list first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export results", "results.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        out = [{**r, "name": r["tg_name"] or r["name"]} for r in self.rows]
        try:
            listio.export_results(path, out)
        except Exception as e:
            QMessageBox.warning(self, "Export failed", f"{type(e).__name__}: {e}")
            return
        QMessageBox.information(self, "Exported", f"Saved {len(out)} rows to\n{path}")

    def edit_message(self):
        text, ok = QInputDialog.getMultiLineText(
            self, "Invite message",
            "Sent only to people on your list whose privacy settings block adding.\n"
            "Use {name}, {group} and {link}:", self.settings.get("link_message"))
        if ok and text.strip():
            self.settings.set(link_message=text.strip())

    def edit_chat_message(self):
        text, ok = QInputDialog.getMultiLineText(
            self, "Chat message",
            "Sent privately by “Send message” to the ticked people on your list.\n"
            "Use {name} (their first name), and {group} / {link} for the group chosen in “Add to”:",
            self.settings.get("chat_message"))
        if ok and text.strip():
            self.settings.set(chat_message=text.strip()[:4096])

    def _limit_changed(self, v):
        self.settings.set(daily_limit=v)
        self._refresh_counters()

    # ------------------------------------------------------------------ table rendering
    def _render(self, i):
        self.model.changed(i, i)

    def on_row_update(self, idx, fields):
        if idx >= len(self.rows):
            return
        r = self.rows[idx]
        if "avatar" in fields or "tg_name" in fields:
            r["_icon"] = None
        r.update(fields)
        self.model.changed(idx, idx)
        if fields.get("status") in ("Checking", "Adding"):
            self.table.scrollTo(self.model.index(idx, 0), QAbstractItemView.PositionAtCenter)
        self._counters_soon()

    def _counters_soon(self):
        if not self._counter_timer.isActive():
            self._counter_timer.start()

    def _refresh_counters(self):
        self._counter_timer.stop()
        tally = Tally(r["status"] for r in self.rows)
        count = lambda *s: sum(tally[x] for x in s)
        self.c_total.set(len(self.rows))
        picked = sum(1 for r in self.rows if r.get("picked", True))
        self.sel_label.setText(f"{picked} of {len(self.rows)} selected" if self.rows else "")
        self.c_ready.set(count("Ready"), STATUS_COLORS["Ready"])
        self.c_added.set(count("Done"), STATUS_COLORS["Done"])
        self.c_already.set(count("Already member"), STATUS_COLORS["Already member"])
        self.c_link.set(count("Link sent"), STATUS_COLORS["Link sent"])
        self.c_msg.set(sum(1 for r in self.rows if r.get("messaged")), STATUS_COLORS["Link sent"])
        self.c_skip.set(count("Skipped", "Privacy", "Not found", "Failed"), STATUS_COLORS["Skipped"])
        today = self.usage.today_total()
        self.c_today.set(f"{today}/{self.limit.value()}")

    # ------------------------------------------------------------------ jobs
    def set_account(self, account_id):
        if account_id != self.account_id:
            # a different (or no) account: the worker no longer knows who these rows are
            self.worker.forget_people()
            for r in self.rows:
                if r["status"] in ("Ready", "Checking", "Adding"):
                    r["status"], r["detail"] = "Pending", ""
            self.model.changed()
            # forget link lookups made for the previous account
            self._lookup += 1
            self._lookup_pending = False
            self._target_from_link = None
            self._set_target_note("")
        self.account_id = account_id
        self._refresh_counters()
        self._update_buttons()

    # ------------------------------------------------------------------ ticks
    def _picked(self):
        return [i for i, r in enumerate(self.rows) if r.get("picked", True)]

    def _highlighted(self):
        """Rows highlighted (selected) in the table, sorted."""
        return sorted(ix.row() for ix in self.table.selectionModel().selectedRows())

    def set_picked(self, on, rows=None):
        rows = range(len(self.rows)) if rows is None else rows
        for i in rows:
            self.rows[i]["picked"] = on
        if rows:
            self.model.changed(min(rows), max(rows), SEL, SEL)
        self._refresh_counters()

    def _tick_clicked(self, row, on):
        selected = self._highlighted()
        if row in selected and len(selected) > 1:   # ticking one of several highlighted rows ticks them all
            self.set_picked(on, selected)
        else:
            self._counters_soon()

    def _header_clicked(self, col):
        if col == SEL and self.rows:
            self.set_picked(not all(r.get("picked", True) for r in self.rows))

    def eventFilter(self, obj, event):
        # Space ticks/unticks the highlighted rows
        if obj is self.table and event.type() == event.Type.KeyPress and event.key() == Qt.Key_Space:
            rows = self._highlighted()
            if rows:
                self.set_picked(not all(self.rows[i].get("picked", True) for i in rows), rows)
                return True
        return super().eventFilter(obj, event)

    def _ready_indices(self):
        return [i for i in self._picked() if self.rows[i]["status"] == "Ready"]

    def check(self):
        todo = [(i, self.rows[i]) for i in self._picked() if self.rows[i]["status"] in CHECKABLE]
        if not todo:
            QMessageBox.information(self, "Nothing to check",
                                    "No selected rows need checking. Tick people in the Select column "
                                    "(rows already checked are skipped).")
            return
        self.bar.setRange(0, len(todo))
        self.bar.setValue(0)
        self.worker.check_people([(i, {"username": r["username"], "phone": r["phone"], "name": r["name"],
                                       "user_id": r.get("user_id") or None})
                                  for i, r in todo])

    def start(self):
        if not self.consent.isChecked():
            QMessageBox.warning(self, "Consent needed",
                                "Only add people who agreed to join. Tick the box to confirm that "
                                "everyone on this list agreed.")
            return
        chat_id = self.chat.currentData()
        if chat_id is None:
            QMessageBox.warning(self, "Pick a group", "Choose the group or channel to add people to.")
            return
        todo = self._ready_indices()
        if not todo:
            QMessageBox.information(self, "Nobody ready",
                                    "No selected rows are Ready. Tick people in the Select column and press "
                                    "“Check list” first (rows that were added, skipped or failed are not added again).")
            return
        today = self.usage.today_total()
        left = max(0, self.limit.value() - today)
        if left == 0:
            QMessageBox.information(self, "Daily limit reached",
                                    f"You already used {today} adds/links today. Try again tomorrow.")
            return
        n = min(left, len(todo))
        msg = (f"Add {n} of {len(todo)} selected Ready people to\n“{self.chat.currentText()}”?\n\n"
               f"One every {self.delay.value()} seconds (about {max(1, n * self.delay.value() // 60)} min). "
               f"{today}/{self.limit.value()} used today (adds + links).")
        if self.limit.value() > SAFE_DAILY:
            msg += (f"\n\nWarning: your daily maximum is {self.limit.value()}. Telegram usually limits an "
                    f"account after about 50 adds in a day. If it does (PEER_FLOOD), the app stops and the "
                    f"rest stay Ready, but the limit can last for days. {SAFE_DAILY} or less is safer.")
        if QMessageBox.question(self, "Start adding", msg) != QMessageBox.Yes:
            return
        self.bar.setRange(0, len(todo))
        self.bar.setValue(0)
        self.worker.start_adding(chat_id, todo, {
            "delay": self.delay.value(), "daily_limit": self.limit.value(),
            "send_link": self.send_link.isChecked(), "link_message": self.settings.get("link_message"),
            "no_link": [i for i in todo if self.rows[i].get("messaged")],
        })

    def _messageable(self):
        """Ticked rows that were checked (Telegram knows who they are) and weren't messaged, or tried and
        refused (blocked, privacy, deleted), from this list yet."""
        return [i for i in self._picked()
                if self.rows[i]["status"] in MESSAGEABLE
                and not self.rows[i].get("messaged") and not self.rows[i].get("message_tried")]

    def send_message(self):
        if not self.consent.isChecked():
            QMessageBox.warning(self, "Consent needed",
                                "Only message people who agreed to hear from you. Tick the box to confirm that "
                                "everyone on this list agreed.")
            return
        text = (self.settings.get("chat_message") or "").strip()
        if not text:
            self.edit_chat_message()
            text = (self.settings.get("chat_message") or "").strip()
            if not text:
                return
        chat_id = self.chat.currentData()
        if re.search(r"\{(group|link)\}", text) and chat_id is None:
            QMessageBox.warning(self, "Pick a group", "Your message uses {group} or {link}. Choose the group in "
                                                      "“Add to” first, or edit the message.")
            return
        todo = self._messageable()
        if not todo:
            QMessageBox.information(self, "Nobody to message",
                                    "No ticked rows can be messaged. Press “Check list” first; people already "
                                    "messaged from this list are not messaged again.")
            return
        today = self.usage.today_total()
        left = max(0, self.limit.value() - today)
        if left == 0:
            QMessageBox.information(self, "Daily limit reached",
                                    f"You already used {today} adds/messages today. Try again tomorrow.")
            return
        n = min(left, len(todo))
        group = self.chat.currentText().rsplit("  (", 1)[0] if chat_id is not None else ""
        preview = re.sub(r"\{(name|group|link)\}",
                         lambda m: {"name": "Dara", "group": group, "link": "https://t.me/…"}[m.group(1)], text)
        msg = (f"Send this chat message to {n} of {len(todo)} people?\n\n“{preview[:400]}”\n\n"
               f"One every {self.delay.value()} seconds (about {max(1, n * self.delay.value() // 60)} min). "
               f"{today}/{self.limit.value()} used today (adds + links + messages).\n\n"
               f"Telegram limits accounts that message many people who don't know them. If it does "
               f"(PEER_FLOOD), the app stops; messaging only people who asked for it keeps you safe.")
        if self.limit.value() > SAFE_DAILY:
            msg += (f"\n\nWarning: your daily maximum is {self.limit.value()}. Private messages to people who "
                    f"don't have you in their contacts get an account limited faster than adds. "
                    f"{SAFE_DAILY} or less a day is safer.")
        if QMessageBox.question(self, "Send message", msg) != QMessageBox.Yes:
            return
        self.bar.setRange(0, len(todo))
        self.bar.setValue(0)
        people = [(i, {k: self.rows[i].get(k) for k in ("user_id", "username", "phone", "name")}) for i in todo]
        self.worker.start_messaging(chat_id, people, {
            "delay": self.delay.value(), "daily_limit": self.limit.value(), "text": text,
        })

    def toggle_pause(self):
        paused = self.btn_pause.text() == "Pause"
        self.worker.pause(paused)

    def on_progress(self, p):
        if self.bar.maximum() != p.get("total", 0):
            self.bar.setRange(0, max(1, p.get("total", 0)))
        self.bar.setValue(p.get("processed", 0))
        if p.get("kind") in ("add", "message"):
            self.c_today.set(f"{p.get('today', 0)}/{p.get('limit', self.limit.value())}")

    def on_job_state(self, kind, state):
        self.job = kind if state in ("running", "paused") else None
        self.btn_pause.setText("Resume" if state == "paused" else "Pause")
        if state in ("finished", "stopped"):
            # rows left mid-flight go back to a sensible state
            for r in self.rows:
                if r["status"] == "Checking":
                    r["status"], r["detail"] = "Pending", ""
                elif r["status"] == "Adding":
                    r["status"], r["detail"] = "Ready", ""
                if r["detail"] == "Sending message…":
                    r["detail"] = ""
            self.model.changed()
            self._refresh_counters()
        self._update_buttons()

    def _update_buttons(self, *_):
        busy = self.job is not None
        logged = self.account_id is not None
        has_rows = bool(self.rows)
        for b in (self.btn_import, self.btn_add_one, self.btn_remove, self.btn_clear):
            b.setEnabled(not busy)
        for b in (self.btn_sel_all, self.btn_sel_none):
            b.setEnabled(has_rows and not busy)
        self.btn_contacts.setEnabled(logged and not busy)
        self.btn_check.setEnabled(logged and has_rows and not busy)
        looking = getattr(self, "_lookup_pending", False)   # a pasted link is still being looked up
        self.btn_start.setEnabled(logged and has_rows and not busy and not looking and self.consent.isChecked()
                                  and self.chat.currentData() is not None)
        self.btn_send_msg.setEnabled(logged and has_rows and not busy and not looking and self.consent.isChecked())
        self.btn_pause.setEnabled(busy)
        self.btn_stop.setEnabled(busy)
        self.chat.setEnabled(not busy)
        self.target_link.setEnabled(logged and not busy)
        self.btn_use_link.setEnabled(logged and not busy and not looking and bool(self.target_link.text().strip()))
        self.delay.setEnabled(not busy)
        self.limit.setEnabled(not busy)
        self.send_link.setEnabled(not busy)
