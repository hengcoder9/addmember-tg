"""Auto Reply tab: answer private messages, and welcome people who join your groups.

Both only reach people who came to you (they messaged your account, or joined your group), and only while the
app is open and logged in. The worker does the sending (see Worker._on_private_message / _on_chat_action).
"""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from ..store import DEFAULTS, section
from ..worker import AUTO_REPLY_PER_HOUR, WELCOME_BATCH_SECONDS


def _label(text, name=None):
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    if name:
        lbl.setObjectName(name)
    return lbl


def _card(title, lead):
    card = QFrame()
    card.setObjectName("card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(18, 14, 18, 16)
    lay.setSpacing(10)
    lay.addWidget(_label(title, "h2"))
    lay.addWidget(_label(lead, "muted"))
    return card, lay


def _text_box(text, placeholder):
    box = QPlainTextEdit(text)
    box.setPlaceholderText(placeholder)
    box.setFixedHeight(84)
    return box


class AutoReplyTab(QWidget):
    def __init__(self, worker, settings):
        super().__init__()
        self.worker = worker
        self.settings = settings
        self._loading = True

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        inner = QVBoxLayout(body)
        inner.setContentsMargins(14, 14, 14, 14)
        inner.setSpacing(14)

        ar = section(settings, "auto_reply")
        wl = section(settings, "welcome")

        # --- private messages
        card, lay = _card("Reply to private messages",
                          "When someone sends your account a private message, reply once with your text, for "
                          "example your group link or opening hours. It replies from the account in use, while "
                          "this app is open and logged in.")
        self.ar_on = QCheckBox("Turn on auto-reply")
        self.ar_on.setChecked(bool(ar["enabled"]))
        lay.addWidget(self.ar_on)
        self.ar_text = _text_box(ar["text"], DEFAULTS["auto_reply"]["text"])
        lay.addWidget(self.ar_text)
        lay.addWidget(_label("Use {name} for their first name.", "muted"))
        row = QHBoxLayout()
        name = QLabel("Only when the message has")
        name.setFixedWidth(220)
        self.ar_keywords = QLineEdit(", ".join(ar["keywords"]))
        self.ar_keywords.setPlaceholderText("words, separated by commas, e.g. price, join, link (empty = any message)")
        row.addWidget(name)
        row.addWidget(self.ar_keywords, 1)
        lay.addLayout(row)
        row = QHBoxLayout()
        name = QLabel("Same person at most once every")
        name.setFixedWidth(220)
        self.ar_cooldown = QSpinBox()
        self.ar_cooldown.setRange(1, 168)
        self.ar_cooldown.setSuffix(" hours")
        self.ar_cooldown.setValue(int(ar["cooldown_hours"]))
        row.addWidget(name)
        row.addWidget(self.ar_cooldown)
        row.addStretch(1)
        lay.addLayout(row)
        self.ar_skip_contacts = QCheckBox("Don't auto-reply to people in my contacts")
        self.ar_skip_contacts.setChecked(bool(ar["skip_contacts"]))
        lay.addWidget(self.ar_skip_contacts)
        lay.addWidget(_label(f"It never answers bots, groups or Telegram's own messages, waits a few seconds before "
                             f"replying, and sends at most {AUTO_REPLY_PER_HOUR} replies an hour.", "muted"))
        inner.addWidget(card)

        # --- welcome
        card, lay = _card("Welcome new members",
                          "When people join one of your groups, post a welcome that mentions them. People who "
                          f"join within {WELCOME_BATCH_SECONDS} seconds of each other get one welcome together.")
        self.w_on = QCheckBox("Turn on welcome messages")
        self.w_on.setChecked(bool(wl["enabled"]))
        lay.addWidget(self.w_on)
        lay.addWidget(_label("In these groups (groups where you're an admin):"))
        self.w_chats = QListWidget()
        self.w_chats.setFixedHeight(130)
        lay.addWidget(self.w_chats)
        self.w_text = _text_box(wl["text"], DEFAULTS["welcome"]["text"])
        lay.addWidget(self.w_text)
        lay.addWidget(_label("Use {name} for the new members' names (they're tagged) and {group} for the group's "
                             "name.", "muted"))
        self.w_delete = QCheckBox("Delete the previous welcome when a new one is posted (keeps the group tidy)")
        self.w_delete.setChecked(bool(wl["delete_previous"]))
        lay.addWidget(self.w_delete)
        lay.addWidget(_label("Telegram tells the app about joins only when the group shows join messages. Like "
                             "auto-reply, it works while the app is open and logged in.", "muted"))
        inner.addWidget(card)
        inner.addStretch(1)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self.save)
        for box in (self.ar_on, self.ar_skip_contacts, self.w_on, self.w_delete):
            box.toggled.connect(lambda *_: self.save())
        self.ar_cooldown.valueChanged.connect(lambda *_: self.save())
        for edit in (self.ar_text, self.w_text):
            edit.textChanged.connect(self._save_timer.start)
        self.ar_keywords.textChanged.connect(self._save_timer.start)
        self.w_chats.itemChanged.connect(lambda *_: self.save())
        self.set_chats([], False)
        self._loading = False

    def set_chats(self, chats, logged_in=True):
        """Fill the welcome list with your groups (not channels: nobody joins those to chat)."""
        chosen = {int(c) for c in section(self.settings, "welcome")["chats"]}
        self._loading = True
        self.w_chats.clear()
        groups = [c for c in chats if c.get("is_admin") and c.get("kind") != "Channel"]
        for c in groups:
            extra = f"  ({c['members']:,} members)" if c.get("members") else ""
            item = QListWidgetItem(f"{c['title']}{extra}")
            item.setData(Qt.UserRole, c["id"])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if c["id"] in chosen else Qt.Unchecked)
            self.w_chats.addItem(item)
        if not groups:
            item = QListWidgetItem("Log in to see your groups" if not logged_in else
                                   "No groups where you're an admin")
            item.setFlags(Qt.NoItemFlags)
            self.w_chats.addItem(item)
        self._loading = False

    def _checked_chats(self):
        shown, ticked = set(), []
        for i in range(self.w_chats.count()):
            item = self.w_chats.item(i)
            cid = item.data(Qt.UserRole)
            if cid is None:
                continue
            shown.add(cid)
            if item.checkState() == Qt.Checked:
                ticked.append(cid)
        # keep groups of your other accounts, which aren't in this list right now
        others = [c for c in section(self.settings, "welcome")["chats"] if int(c) not in shown]
        return ticked + others

    def save(self):
        if self._loading:
            return
        self._save_timer.stop()
        keywords = [k.strip() for k in self.ar_keywords.text().split(",") if k.strip()]
        self.settings.set(
            auto_reply={"enabled": self.ar_on.isChecked(), "keywords": keywords,
                        "cooldown_hours": self.ar_cooldown.value(), "skip_contacts": self.ar_skip_contacts.isChecked(),
                        "text": self.ar_text.toPlainText().strip() or DEFAULTS["auto_reply"]["text"]},
            welcome={"enabled": self.w_on.isChecked(), "chats": self._checked_chats(),
                     "delete_previous": self.w_delete.isChecked(),
                     "text": self.w_text.toPlainText().strip() or DEFAULTS["welcome"]["text"]})

    def hideEvent(self, event):
        if self._save_timer.isActive():
            self.save()
        super().hideEvent(event)
