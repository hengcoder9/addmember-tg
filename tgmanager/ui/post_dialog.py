"""Post an invite link as a message in a group or channel you run: now (and pin it), or scheduled.

Scheduled posts are Telegram's own scheduled messages: Telegram sends them at that time, even when this app
or the computer is off. They're listed in the chat's "Scheduled messages", where you can edit or delete them.
"""
import datetime

from PySide6.QtCore import QDateTime, Qt, QTime
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDateTimeEdit, QDialog, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QRadioButton, QSpinBox, QTimeEdit, QVBoxLayout)

from ..store import DEFAULTS


MAX_DAYS = 30   # "repeat daily" up to this many posts (Telegram keeps at most 100 scheduled per chat)


def schedule_times(start, days):
    """Timezone-aware datetimes: start (local time), then the same time on the following days."""
    first = start.astimezone()   # naive = local time on this computer
    return [first + datetime.timedelta(days=i) for i in range(days)]


def render_post(template, link, group):
    """The message as it will be posted: {link} and {group} filled in; the link is added if it's missing."""
    text = (template or "").strip() or DEFAULTS["post_message"]
    if "{link}" not in text:
        text = text + "\n" + "{link}"
    return text.replace("{group}", group or "our group").replace("{link}", link)


def _muted(text):
    lbl = QLabel(text)
    lbl.setObjectName("muted")
    lbl.setWordWrap(True)
    return lbl


class PostLinkDialog(QDialog):
    def __init__(self, parent, worker, settings, link, group, link_chat_id=None, link_name=""):
        super().__init__(parent)
        self.setWindowTitle("Post invite link to my group")
        self.resize(640, 760)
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

        # --- when
        when = QHBoxLayout()
        when.addWidget(QLabel("When:"))
        self.now = QRadioButton("Post now")
        self.later = QRadioButton("Schedule")
        self.now.setChecked(True)
        self.daily = QRadioButton("Every day")
        grp = QButtonGroup(self)
        grp.addButton(self.now)
        grp.addButton(self.later)
        grp.addButton(self.daily)
        self.when_at = QDateTimeEdit()
        self.when_at.setDisplayFormat("dd MMM yyyy  HH:mm")
        self.when_at.setCalendarPopup(True)
        nxt = QDateTime.currentDateTime().addSecs(3600)
        nxt.setTime(QTime(nxt.time().hour(), 0))   # next full hour
        self.when_at.setDateTime(nxt)
        self.when_at.setMinimumDateTime(QDateTime.currentDateTime())
        self.when_at.setMaximumDateTime(QDateTime.currentDateTime().addDays(360))
        self.days = QSpinBox()
        self.days.setRange(1, MAX_DAYS)
        self.days.setPrefix("post on ")
        self.days.setSuffix(" day(s) in a row")
        self.days.setToolTip("1 = once. More = the same message at the same time every day.")
        for w in (self.now, self.later, self.when_at, self.days):
            when.addWidget(w)
        when.addStretch(1)
        lay.addLayout(when)
        every = QHBoxLayout()
        spacer = QLabel("When:")
        spacer.setStyleSheet("color: transparent;")   # line up under the first row's options
        every.addWidget(spacer)
        every.addWidget(self.daily)
        every.addWidget(QLabel("at"))
        self.daily_at = QTimeEdit()
        self.daily_at.setDisplayFormat("HH:mm")
        hh, mm = (int(x) for x in (settings.get("post_time") or "09:00").split(":"))
        self.daily_at.setTime(QTime(hh, mm))
        every.addWidget(self.daily_at)
        until = _muted("until you stop it in Settings → Daily posts")
        until.setWordWrap(False)
        every.addWidget(until)
        every.addStretch(1)
        lay.addLayout(every)
        self.daily_note = _muted("Telegram always has the next 7 days scheduled, so posts go out even when this app "
                                 "is closed. The app adds more days whenever it runs (at login and every 30 "
                                 "minutes). Daily posts can't be pinned in advance.")
        lay.addWidget(self.daily_note)
        self.when_note = QLabel("Telegram sends scheduled posts itself, even when this app is closed. You'll find "
                                "them in the chat under “Scheduled messages”, where you can change or delete them. "
                                "They can't be pinned in advance.")
        self.when_note.setObjectName("muted")
        self.when_note.setWordWrap(True)
        lay.addWidget(self.when_note)

        self.pin = QCheckBox("Pin it in the group (needs the admin right “Pin messages”)")
        self.pin.setChecked(bool(settings.get("post_pin")))
        self.notify = QCheckBox("Notify all members about the pinned message")
        self.notify.setChecked(bool(settings.get("post_notify")))
        lay.addWidget(self.pin)
        lay.addWidget(self.notify)

        # --- auto-delete
        dele = QHBoxLayout()
        self.auto_delete = QCheckBox("Delete each post after")
        self.delete_days = QSpinBox()
        self.delete_days.setRange(1, 30)
        self.delete_days.setSuffix(" day(s)")
        saved = int(settings.get("post_delete_days") or 0)
        self.auto_delete.setChecked(saved > 0)
        self.delete_days.setValue(saved or 1)
        dele.addWidget(self.auto_delete)
        dele.addWidget(self.delete_days)
        dele.addStretch(1)
        lay.addLayout(dele)
        self.delete_note = QLabel("This app deletes them: it checks when you log in and every 30 minutes while it's "
                                  "open, so a post may stay a little longer if the app is closed. See or stop it in "
                                  "Settings → Auto-delete posts.")
        self.delete_note.setObjectName("muted")
        self.delete_note.setWordWrap(True)
        lay.addWidget(self.delete_note)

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
        self.later.toggled.connect(self._update)
        self.daily.toggled.connect(self._update)
        self.when_at.dateTimeChanged.connect(self._update)
        self.days.valueChanged.connect(self._update)
        self.auto_delete.toggled.connect(self._update)
        self.target.currentIndexChanged.connect(self._update)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_post.clicked.connect(self.post)
        worker.posted.connect(self._posted)
        self._update()

    def done(self, result):
        for signal, slot in ((self.worker.posted, self._posted), (self.worker.daily_done, self._daily_done)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        super().done(result)

    def text(self):
        return render_post(self.message.toPlainText(), self.link, self.group)

    def _update(self, *_):
        self.preview.setText(self.text())
        later = self.later.isChecked()
        daily = self.daily.isChecked()
        self.when_at.setEnabled(later)
        self.days.setEnabled(later)
        self.when_note.setVisible(later)
        self.daily_at.setEnabled(daily)
        self.daily_note.setVisible(daily)
        self.delete_days.setEnabled(self.auto_delete.isChecked())
        self.delete_note.setVisible(self.auto_delete.isChecked())
        self.pin.setVisible(not (later or daily))    # scheduled posts can't be pinned in advance
        self.notify.setVisible(not (later or daily))
        self.notify.setEnabled(self.pin.isChecked())
        if daily:
            self.btn_post.setText("Start daily posts")
        elif later:
            n = self.days.value()
            self.btn_post.setText("Schedule" if n == 1 else f"Schedule {n} posts")
        else:
            self.btn_post.setText("Post")
        self.btn_post.setEnabled(not self.posting and self.target.currentData() is not None)

    def post(self):
        chat_id = self.target.currentData()
        if chat_id is None or self.posting:
            return
        self.settings.set(post_message=self.message.toPlainText().strip() or DEFAULTS["post_message"],
                          post_pin=self.pin.isChecked(), post_notify=self.notify.isChecked())
        if self.daily.isChecked():
            self._start_daily(chat_id)
            return
        schedule = None
        if self.later.isChecked():
            start = self.when_at.dateTime().toPython()
            if start <= datetime.datetime.now() + datetime.timedelta(minutes=1):
                self.status.setStyleSheet("color: #fca5a5;")
                self.status.setText("Pick a time at least a minute from now.")
                return
            schedule = schedule_times(start, self.days.value())
        self.settings.set(post_delete_days=self.delete_days.value() if self.auto_delete.isChecked() else 0)
        self._sent = (chat_id, schedule)
        self.posting = True
        self._update()
        self.status.setStyleSheet("")
        self.status.setText("Scheduling…" if schedule else "Posting…")
        pin = self.pin.isChecked() and not schedule
        self.worker.post_link(chat_id, self.text(), pin, pin and self.notify.isChecked(), schedule)

    def _posted(self, ok, text):
        self.posting = False
        self.status.setText(text)
        self.status.setStyleSheet("color: #34d399;" if ok else "color: #fca5a5;")
        if ok:   # posted once: no second click by accident
            self.btn_post.hide()
            self.btn_cancel.setText("Close")
            if self.auto_delete.isChecked():
                self._add_delete_rule()
        else:
            self._update()

    # ------------------------------------------------------------------ every day
    def _start_daily(self, chat_id):
        me = getattr(self.worker, "me", None)
        if me is None:
            return
        hhmm = self.daily_at.time().toString("HH:mm")
        delete_days = self.delete_days.value() if self.auto_delete.isChecked() else 0
        self.settings.set(post_time=hhmm, post_delete_days=delete_days)
        title = next((c["title"] for c in (self.worker.chat_list or []) if c["id"] == chat_id), "the group")
        now = datetime.datetime.now(datetime.timezone.utc)
        rule = {"id": f"daily:{chat_id}:{self.link}:{int(now.timestamp())}", "account_id": me.id,
                "chat_id": chat_id, "chat_title": title, "link": self.link, "text": self.text(), "time": hhmm,
                "scheduled_until": "", "delete_days": delete_days,
                "created": (now - datetime.timedelta(minutes=2)).isoformat()}
        self.settings.set(daily_posts=list(self.settings.get("daily_posts") or []) + [rule])
        self._daily_id = rule["id"]
        self.posting = True
        self._update()
        self.status.setStyleSheet("")
        self.status.setText("Scheduling the next 7 days…")
        self.worker.daily_done.connect(self._daily_done)
        self.worker.run_daily([rule])

    def _daily_done(self, updates, count, problem):
        if self._daily_id not in updates and not problem:
            return    # a top-up for other daily posts
        try:
            self.worker.daily_done.disconnect(self._daily_done)
        except (RuntimeError, TypeError):
            pass
        self.posting = False
        if self._daily_id in updates:
            until = datetime.datetime.fromisoformat(updates[self._daily_id]).astimezone()
            text = (f"Daily posts started: every day at {self.daily_at.time().toString('HH:mm')}. Telegram has "
                    f"{count} post(s) scheduled up to {until.strftime('%d %b')}, and the app keeps adding more.")
            if self.auto_delete.isChecked():
                text += f" Each post is deleted after {self.delete_days.value()} day(s)."
            self.status.setStyleSheet("color: #34d399;")
            self.status.setText(text)
            self.btn_post.hide()
            self.btn_cancel.setText("Close")
        else:   # nothing scheduled: undo the rule so it doesn't linger
            self.settings.set(daily_posts=[r for r in (self.settings.get("daily_posts") or [])
                                           if r["id"] != self._daily_id])
            self.status.setStyleSheet("color: #fca5a5;")
            self.status.setText(f"Couldn't start daily posts: {problem}.")
            self._update()

    def _add_delete_rule(self):
        """Remember to delete this link's posts in that chat after the chosen days (see Worker.run_cleanup)."""
        chat_id, schedule = self._sent
        me = getattr(self.worker, "me", None)
        if me is None:
            return
        utc = datetime.timezone.utc
        now = datetime.datetime.now(utc)
        last = max(schedule).astimezone(utc) if schedule else now
        title = next((c["title"] for c in (self.worker.chat_list or []) if c["id"] == chat_id), "the group")
        rule = {"id": f"{chat_id}:{self.link}:{int(now.timestamp())}", "account_id": me.id, "chat_id": chat_id,
                "chat_title": title, "link": self.link, "days": self.delete_days.value(),
                "created": (now - datetime.timedelta(minutes=2)).isoformat(), "last_post": last.isoformat()}
        self.settings.set(auto_delete=list(self.settings.get("auto_delete") or []) + [rule])
        days = self.delete_days.value()
        self.status.setText(self.status.text() + f" Each post will be deleted after {days} day{'s' if days > 1 else ''}.")
