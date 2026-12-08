"""Pick people from your own saved Telegram contacts to put on the Members list."""
import re

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QPushButton, QTableView, QVBoxLayout)

from .theme import MUTED, STATUS_COLORS

COLS = ["", "Name", "Username", "Phone", "Mutual"]


def _digits(text):
    return re.sub(r"\D", "", text or "")


class ContactsModel(QAbstractTableModel):
    """Contact rows; r["_on"] = already on the list, r["_tick"] = ticked. Only visible rows are drawn."""

    def __init__(self, on_tick):
        super().__init__()
        self.rows = []
        self.on_tick = on_tick
        self._muted = QColor(MUTED)
        self._green = QColor(STATUS_COLORS["Done"])

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLS[section]
        return None

    def flags(self, index):
        if index.column() == 0 and not self.rows[index.row()]["_on"]:
            return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable

    def data(self, index, role=Qt.DisplayRole):
        r, c = self.rows[index.row()], index.column()
        if role == Qt.DisplayRole:
            if c == 0:
                return "On list" if r["_on"] else ""
            return (r["name"], f"@{r['username']}" if r["username"] else "", r["phone"],
                    "✓" if r["mutual"] else "")[c - 1]
        if role == Qt.CheckStateRole and c == 0 and not r["_on"]:
            return Qt.Checked if r["_tick"] else Qt.Unchecked
        if role == Qt.ForegroundRole:
            if c == 4:
                return self._green
            if r["_on"]:
                return self._muted
        if role == Qt.TextAlignmentRole and c == 4:
            return int(Qt.AlignCenter)
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.CheckStateRole or index.column() != 0 or self.rows[index.row()]["_on"]:
            return False
        self.rows[index.row()]["_tick"] = Qt.CheckState(value) == Qt.Checked
        self.dataChanged.emit(index, index, [Qt.CheckStateRole])
        self.on_tick()
        return True

    def ticks_changed(self):
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0), [Qt.CheckStateRole])


class ContactsFilter(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.q = self.qd = ""
        self.mutual = False

    def set_filter(self, text, mutual):
        self.q = text.strip().lower().lstrip("@")
        self.qd = _digits(self.q)
        self.mutual = mutual
        self.invalidateFilter()

    def filterAcceptsRow(self, i, _parent):
        r = self.sourceModel().rows[i]
        if self.mutual and not r["mutual"]:
            return False
        q = self.q
        return (not q or q in r["_name"] or q in r["_user"]
                or (len(self.qd) >= 3 and self.qd in r["_digits"]))


class ContactsDialog(QDialog):
    """Loads your contacts through the worker; selected() returns the ticked contact rows."""

    def __init__(self, parent, worker, on_list):
        super().__init__(parent)
        self.setWindowTitle("Pick from my contacts")
        self.resize(760, 620)
        self.worker = worker
        self.on_list = on_list      # (set of user ids, set of usernames, set of phones) already on the list
        self.rows = []

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        intro = QLabel("Your saved Telegram contacts. Tick the people who agreed to join, then press "
                       "<b>Add to list</b>. <i>Mutual</i> contacts (they saved your number too) can usually "
                       "be added even when their privacy setting is “My Contacts”.")
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        lay.addWidget(intro)

        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name, @username or number…")
        self.search.setClearButtonEnabled(True)
        self.only_mutual = QCheckBox("Only mutual")
        top.addWidget(self.search, 1)
        top.addWidget(self.only_mutual)
        lay.addLayout(top)

        self.model = ContactsModel(self._update_count)
        self.proxy = ContactsFilter()
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        v = self.table.verticalHeader()
        v.setVisible(False)
        v.setSectionResizeMode(QHeaderView.Fixed)
        v.setDefaultSectionSize(32)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        h = self.table.horizontalHeader()
        for col, width in ((0, 80), (2, 170), (3, 150), (4, 70)):
            h.setSectionResizeMode(col, QHeaderView.Interactive)
            self.table.setColumnWidth(col, width)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        lay.addWidget(self.table, 1)
        # search runs shortly after you stop typing, not on every key
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(200)
        self._search_timer.timeout.connect(self._filter)

        bottom = QHBoxLayout()
        self.btn_all = QPushButton("Tick all shown")
        self.btn_none = QPushButton("Untick all")
        self.count = QLabel("Loading your contacts…")
        self.count.setObjectName("muted")
        self.btn_add = QPushButton("Add to list")
        self.btn_add.setObjectName("primary")
        cancel = QPushButton("Cancel")
        for w in (self.btn_all, self.btn_none):
            bottom.addWidget(w)
        bottom.addWidget(self.count, 1)
        bottom.addWidget(cancel)
        bottom.addWidget(self.btn_add)
        lay.addLayout(bottom)

        self.search.textChanged.connect(lambda *_: self._search_timer.start())
        self.only_mutual.toggled.connect(self._filter)
        self.btn_all.clicked.connect(lambda: self._tick_shown(True))
        self.btn_none.clicked.connect(lambda: self._tick_all(False))
        self.table.doubleClicked.connect(self._toggle_row)
        self.btn_add.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        self.btn_add.setEnabled(False)

        worker.contacts.connect(self._loaded)
        worker.load_contacts()

    def done(self, result):
        try:
            self.worker.contacts.disconnect(self._loaded)
        except (RuntimeError, TypeError):
            pass
        super().done(result)

    # ------------------------------------------------------------------ data
    def _is_on_list(self, r):
        ids, usernames, phones = self.on_list
        return (r["id"] in ids or (r["username"] and r["username"].lower() in usernames)
                or (r["phone"] and r["phone"] in phones))

    def _loaded(self, rows):
        if rows is None:
            self.count.setText("Couldn't load your contacts (see the log). Are you logged in?")
            return
        for r in rows:
            r["_on"] = bool(self._is_on_list(r))
            r["_tick"] = False
            r["_name"] = r["name"].lower()
            r["_user"] = r["username"].lower()
            r["_digits"] = _digits(r["phone"])
        self.rows = rows
        self.model.set_rows(rows)
        self._filter()
        self.search.setFocus()

    def _filter(self, *_):
        self._search_timer.stop()
        self.proxy.set_filter(self.search.text(), self.only_mutual.isChecked())
        self._update_count()

    def _shown_rows(self):
        return [self.proxy.mapToSource(self.proxy.index(i, 0)).row() for i in range(self.proxy.rowCount())]

    def _tick_shown(self, on):
        for i in self._shown_rows():
            if not self.rows[i]["_on"]:
                self.rows[i]["_tick"] = on
        self.model.ticks_changed()
        self._update_count()

    def _tick_all(self, on):
        for r in self.rows:
            if not r["_on"]:
                r["_tick"] = on
        self.model.ticks_changed()
        self._update_count()

    def _toggle_row(self, proxy_index):
        i = self.proxy.mapToSource(proxy_index).row()
        if not self.rows[i]["_on"]:
            self.model.setData(self.model.index(i, 0), Qt.Unchecked if self.rows[i]["_tick"] else Qt.Checked,
                               Qt.CheckStateRole)

    def _update_count(self):
        if not self.rows:
            return
        picked = sum(1 for r in self.rows if r["_tick"])
        self.count.setText(f"{len(self.rows)} contacts · {self.proxy.rowCount()} shown · {picked} ticked")
        self.btn_add.setEnabled(picked > 0)
        self.btn_add.setText(f"Add {picked} to list" if picked else "Add to list")

    def selected(self):
        return [r for r in self.rows if r["_tick"] and not r["_on"]]
