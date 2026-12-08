"""Post an invite link as a message in a group or channel you run, and pin it if you like."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QVBoxLayout)

from ..store import DEFAULTS


def render_post(template, link, group):
    """The message as it will be posted: {link} and {group} filled in; the link is added if it's missing."""
    text = (template or "").strip() or DEFAULTS["post_message"]
    if "{link}" not in text:
        text = text + "\n" + "{link}"
    return text.replace("{group}", group or "our group").replace("{link}", link)


class PostLinkDialog(QDialog):
    def __init__(self, parent, worker, settings, link, group, link_chat_id=None, link_name=""):
        super().__init__(parent)
        self.setWindowTitle("Post invite link to my group")
        self.resize(560, 470)
        self.worker = worker
        self.settings = settings
        self.link = link
        self.group = group
        self.posting = False

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        intro = QLabel("Post this link as a message in a group or channel <b>you run</b>, so its members can "
                       "join with one tap. Only groups and channels where you're an admin are listed.")
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        lay.addWidget(intro)

        link_lbl = QLabel(f"<b>Link:</b> {link}" + (f"  ({link_name})" if link_name else ""))
        link_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(link_lbl)

        row = QHBoxLayout()
        row.addWidget(QLabel("Post in:"))
        self.target = QComboBox()
        targets = [c for c in (getattr(worker, "chat_list", None) or []) if c.get("is_admin")]
        # the link's own group last: you usually post it somewhere else (an older group, your channel)
        targets.sort(key=lambda c: c["id"] == link_chat_id)
        for c in targets:
            members = f" · {c['members']} members" if c.get("members") else ""
            self.target.addItem(f"{c['title']}  ({c['kind']}{members})", c["id"])
        if not targets:
            self.target.addItem("You aren't an admin of any group or channel", None)
            self.target.setEnabled(False)
        row.addWidget(self.target, 1)
        lay.addLayout(row)

        lay.addWidget(QLabel("Message:"))
        self.message = QPlainTextEdit(settings.get("post_message") or DEFAULTS["post_message"])
        self.message.setFixedHeight(80)
        lay.addWidget(self.message)
        hint = QLabel("{link} is the invite link, {group} the group it opens.")
        hint.setObjectName("muted")
        lay.addWidget(hint)

        lay.addWidget(QLabel("It will look like this:"))
        self.preview = QLabel()
        self.preview.setObjectName("card")
        self.preview.setWordWrap(True)
        self.preview.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.preview.setStyleSheet("padding: 10px;")
        lay.addWidget(self.preview)

        self.pin = QCheckBox("Pin it in the group (needs the admin right “Pin messages”)")
        self.pin.setChecked(bool(settings.get("post_pin")))
        self.notify = QCheckBox("Notify all members about the pinned message")
        self.notify.setChecked(bool(settings.get("post_notify")))
        lay.addWidget(self.pin)
        lay.addWidget(self.notify)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        lay.addStretch(1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_post = QPushButton("Post")
        self.btn_post.setObjectName("primary")
        btns.addWidget(self.btn_cancel)
        btns.addWidget(self.btn_post)
        lay.addLayout(btns)

        self.message.textChanged.connect(self._update)
        self.pin.toggled.connect(self._update)
        self.target.currentIndexChanged.connect(self._update)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_post.clicked.connect(self.post)
        worker.posted.connect(self._posted)
        self._update()

    def done(self, result):
        try:
            self.worker.posted.disconnect(self._posted)
        except (RuntimeError, TypeError):
            pass
        super().done(result)

    def text(self):
        return render_post(self.message.toPlainText(), self.link, self.group)

    def _update(self, *_):
        self.preview.setText(self.text())
        self.notify.setEnabled(self.pin.isChecked())
        self.btn_post.setEnabled(not self.posting and self.target.currentData() is not None)

    def post(self):
        chat_id = self.target.currentData()
        if chat_id is None or self.posting:
            return
        self.settings.set(post_message=self.message.toPlainText().strip() or DEFAULTS["post_message"],
                          post_pin=self.pin.isChecked(), post_notify=self.notify.isChecked())
        self.posting = True
        self._update()
        self.status.setStyleSheet("")
        self.status.setText("Posting…")
        self.worker.post_link(chat_id, self.text(), self.pin.isChecked(),
                              self.pin.isChecked() and self.notify.isChecked())

    def _posted(self, ok, text):
        self.posting = False
        self.status.setText(text)
        self.status.setStyleSheet("color: #34d399;" if ok else "color: #fca5a5;")
        if ok:   # posted once: no second click by accident
            self.btn_post.hide()
            self.btn_cancel.setText("Close")
        else:
            self._update()
