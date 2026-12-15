"""Store Posts tab: your bot posts your sale posts into your channel at set times, one post after another.

The bot (from @BotFather) must be an admin of the channel with "Post messages" on. Posting is done by
botposter.BotPoster through the Bot API, only while this app is open; it doesn't need the Account tab login.
"""
import datetime
import shutil
import uuid
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from ..botposter import (CAPTION_MAX, GRACE_MINUTES, PHOTO_MAX_BYTES, TEXT_MAX, BotPoster, due_slot, next_time,
                         parse_channel, parse_times, token_ok, utf16_len)
from ..paths import DATA_DIR
from ..store import section
from .theme import STATUS_COLORS

PHOTO_DIR = DATA_DIR / "store_photos"
TICK_MS = 20 * 1000
RETRY_MINUTES = 2      # a post that couldn't reach Telegram is tried again after this, within the grace time


def _thumb(path, size):
    """A small pixmap of a photo, decoded at that size (big photos aren't loaded whole)."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    full = reader.size()
    if full.isValid() and full.width() > 0 and full.height() > 0:
        reader.setScaledSize(full.scaled(size, size, Qt.KeepAspectRatio))
    image = reader.read()
    return QPixmap.fromImage(image) if not image.isNull() else QPixmap()


def _photo_problem(path):
    """Why Telegram would refuse this photo, or ""."""
    size = QImageReader(path).size()
    if not size.isValid():
        return "This file can't be read as a photo."
    w, h = size.width(), size.height()
    if w + h > 10000:
        return "The photo is too big (width + height must be at most 10000 pixels)."
    if max(w, h) > 20 * min(w, h):
        return "The photo is too long and thin for Telegram (sides at most 20 : 1)."
    return ""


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


def _own_photo(path):
    """True if `path` is a copy this tab made (safe to delete)."""
    try:
        return bool(path) and Path(path).resolve().parent == PHOTO_DIR.resolve()
    except OSError:
        return False


class PostDialog(QDialog):
    """Write or change one store post: text and an optional photo."""

    def __init__(self, parent, post=None):
        super().__init__(parent)
        self.setWindowTitle("Store post")
        self.resize(560, 480)
        post = post or {}
        self.photo = post.get("photo") or ""      # path kept by the tab (data/store_photos) or newly chosen
        self.new_photo = None                      # a file the user just picked (copied on OK)
        lay = QVBoxLayout(self)
        lay.addWidget(_label("Text of the post (prices, what you sell, how to order). Links and @usernames "
                             "become clickable."))
        self.text = QPlainTextEdit(post.get("text", ""))
        self.text.setPlaceholderText("🔥 New stock!\nItem name – $10\nOrder: @yourshop")
        lay.addWidget(self.text, 1)
        self.count = _label("", "muted")
        lay.addWidget(self.count)
        row = QHBoxLayout()
        self.thumb = QLabel()
        self.thumb.setFixedSize(96, 96)
        self.thumb.setAlignment(Qt.AlignCenter)
        self.thumb.setStyleSheet("border: 1px solid #2a3446; border-radius: 6px;")
        row.addWidget(self.thumb)
        col = QVBoxLayout()
        self.btn_photo = QPushButton("Choose photo…")
        self.btn_no_photo = QPushButton("No photo")
        col.addWidget(self.btn_photo)
        col.addWidget(self.btn_no_photo)
        col.addStretch(1)
        row.addLayout(col)
        row.addStretch(1)
        lay.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        lay.addWidget(buttons)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        self.btn_photo.clicked.connect(self._choose)
        self.btn_no_photo.clicked.connect(self._clear_photo)
        self.text.textChanged.connect(self._update)
        self._update_thumb()

    def _current_photo(self):
        return self.new_photo if self.new_photo is not None else self.photo

    def _choose(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a photo", "", "Photos (*.jpg *.jpeg *.png *.webp)")
        if not path:
            return
        try:
            size = Path(path).stat().st_size
        except OSError:
            return
        if size > PHOTO_MAX_BYTES:
            QMessageBox.warning(self, "Photo too large", "Telegram bots can send photos up to 10 MB.")
            return
        problem = _photo_problem(path)
        if problem:
            QMessageBox.warning(self, "Photo not usable", problem)
            return
        self.new_photo = path
        self._update_thumb()

    def _clear_photo(self):
        self.new_photo = ""
        self._update_thumb()

    def _update_thumb(self):
        photo = self._current_photo()
        pix = _thumb(photo, 94) if photo else QPixmap()
        self.thumb.setPixmap(pix)
        self.thumb.setText("" if not pix.isNull() else ("Photo" if photo else "No photo"))
        self.btn_no_photo.setEnabled(bool(photo))
        self._update()

    def _update(self):
        photo = self._current_photo()
        n = utf16_len(self.text.toPlainText().strip())
        if photo:
            note = (f"{n}/{CAPTION_MAX} characters under the photo" if n <= CAPTION_MAX else
                    f"{n} characters: longer than a photo caption ({CAPTION_MAX}), so the text is posted as its "
                    f"own message right after the photo")
        else:
            note = f"{n}/{TEXT_MAX} characters"
        over = n > TEXT_MAX
        self.count.setText(note if not over else f"{n}/{TEXT_MAX} characters: too long for Telegram")
        self.count.setStyleSheet(f"color: {STATUS_COLORS['Failed']};" if over else "")

    def _ok(self):
        text = self.text.toPlainText().strip()
        if not text and not self._current_photo():
            QMessageBox.warning(self, "Empty post", "Write some text or choose a photo.")
            return
        if utf16_len(text) > TEXT_MAX:
            QMessageBox.warning(self, "Too long", f"Telegram allows {TEXT_MAX} characters in a post.")
            return
        self.accept()

    def result_post(self, post_id):
        """The post after OK; copies a newly chosen photo into data/store_photos."""
        photo = self.photo
        if self.new_photo is not None:
            photo = ""
            if self.new_photo:
                PHOTO_DIR.mkdir(parents=True, exist_ok=True)
                dest = PHOTO_DIR / f"{uuid.uuid4().hex}{Path(self.new_photo).suffix.lower()}"
                shutil.copyfile(self.new_photo, dest)
                photo = str(dest)
        return {"id": post_id, "text": self.text.toPlainText().strip(), "photo": photo}


class StorePostsTab(QWidget):
    def __init__(self, settings, log, poster=None):
        super().__init__()
        self.settings = settings
        self.log = log                       # log(text, level) into the window's log
        self.poster = poster or BotPoster()
        self._loading = True
        self._inflight = None     # scheduled time being posted right now
        self._retry_at = {}       # scheduled time -> don't try again before this (couldn't reach Telegram)
        self._thumbs = {}         # (path, mtime) -> list icon
        cfg = section(settings, "store_posts")
        self._saved_schedule = (bool(cfg["enabled"]), list(cfg["times"]))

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

        # --- bot and channel
        card, lay = _card("Your bot and channel",
                          "Create a bot with @BotFather and copy its token. In your channel, add the bot as an "
                          "admin with “Post messages” on. Then paste both here and press Test.")
        row = QHBoxLayout()
        name = QLabel("Bot token")
        name.setFixedWidth(110)
        self.token = QLineEdit(cfg["token"])
        self.token.setEchoMode(QLineEdit.Password)
        self.token.setPlaceholderText("123456789:AA… from @BotFather")
        self.btn_show = QPushButton("Show")
        self.btn_show.setCheckable(True)
        row.addWidget(name)
        row.addWidget(self.token, 1)
        row.addWidget(self.btn_show)
        lay.addLayout(row)
        row = QHBoxLayout()
        name = QLabel("Channel")
        name.setFixedWidth(110)
        self.channel = QLineEdit(cfg["channel"])
        self.channel.setPlaceholderText("@yourchannel, t.me/yourchannel or -100… id")
        self.btn_test = QPushButton("Test")
        row.addWidget(name)
        row.addWidget(self.channel, 1)
        row.addWidget(self.btn_test)
        lay.addLayout(row)
        self.test_note = _label("", "muted")
        lay.addWidget(self.test_note)
        lay.addWidget(_label("The token stays on this computer (in the app's data folder). Anyone who has it can "
                             "post as your bot: if it was shared, use /revoke in @BotFather and paste the new one.",
                             "muted"))
        inner.addWidget(card)

        # --- posts
        card, lay = _card("Posts",
                          "Your sale posts. At each time below the bot posts the next one, in order, then starts "
                          "again from the first.")
        self.list = QListWidget()
        self.list.setIconSize(QSize(40, 40))
        self.list.setMinimumHeight(200)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        self.btn_add = QPushButton("+ Add post")
        self.btn_add.setObjectName("primary")
        self.btn_edit = QPushButton("Edit…")
        self.btn_remove = QPushButton("Remove")
        self.btn_up = QPushButton("Move up")
        self.btn_down = QPushButton("Move down")
        self.btn_next = QPushButton("Use as next")
        self.btn_now = QPushButton("Post now")
        self.btn_now.setToolTip("Post the selected post to the channel right away (the order doesn't change)")
        for b in (self.btn_add, self.btn_edit, self.btn_remove, self.btn_up, self.btn_down, self.btn_next):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.btn_now)
        lay.addLayout(row)
        inner.addWidget(card)

        # --- schedule
        card, lay = _card("Schedule",
                          "Posts go out while this app is open. If the app was closed at a time, that post is "
                          f"still sent when you open it within an hour; otherwise it waits for the next time.")
        self.enabled = QCheckBox("Post automatically at these times every day")
        self.enabled.setChecked(bool(cfg["enabled"]))
        lay.addWidget(self.enabled)
        row = QHBoxLayout()
        name = QLabel("Times")
        name.setFixedWidth(110)
        self.times = QLineEdit(", ".join(cfg["times"]))
        self.times.setPlaceholderText("e.g. 09:00, 13:00, 19:00 (24-hour, this computer's clock)")
        row.addWidget(name)
        row.addWidget(self.times, 1)
        lay.addLayout(row)
        self.silent = QCheckBox("Post silently (followers get no sound)")
        self.silent.setChecked(bool(cfg["silent"]))
        self.pin = QCheckBox("Pin each new post")
        self.pin.setChecked(bool(cfg["pin"]))
        self.delete_prev = QCheckBox("Delete the bot's previous post when a new one is posted (keeps one sale post "
                                     "at a time)")
        self.delete_prev.setChecked(bool(cfg["delete_previous"]))
        for b in (self.silent, self.pin, self.delete_prev):
            lay.addWidget(b)
        self.status = _label("", "muted")
        lay.addWidget(self.status)
        inner.addWidget(card)
        inner.addStretch(1)

        # --- wiring
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self.save)
        for edit in (self.token, self.channel, self.times):
            edit.textChanged.connect(self._save_timer.start)
        for box in (self.enabled, self.silent, self.pin, self.delete_prev):
            box.toggled.connect(lambda *_: self.save())
        self.btn_show.toggled.connect(lambda on: (self.token.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password),
                                                  self.btn_show.setText("Hide" if on else "Show")))
        self.btn_test.clicked.connect(self.test)
        self.btn_add.clicked.connect(self.add_post)
        self.btn_edit.clicked.connect(self.edit_post)
        self.list.itemDoubleClicked.connect(lambda *_: self.edit_post())
        self.btn_remove.clicked.connect(self.remove_post)
        self.btn_up.clicked.connect(lambda: self.move_post(-1))
        self.btn_down.clicked.connect(lambda: self.move_post(1))
        self.btn_next.clicked.connect(self.use_as_next)
        self.btn_now.clicked.connect(self.post_now)
        self.list.currentRowChanged.connect(lambda *_: self._update_buttons())
        self.poster.tested.connect(self.on_tested)
        self.poster.posted.connect(self.on_posted)

        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)
        self._timer.start()
        self._loading = False
        self._fill_list()

    # ------------------------------------------------------------------ settings
    def cfg(self):
        return section(self.settings, "store_posts")

    def _state(self):
        return section(self.settings, "store_posts_state")

    def save(self):
        if self._loading:
            return
        self._save_timer.stop()
        cfg = self.cfg()
        times, _bad = parse_times(self.times.text())
        cfg.update(token=self.token.text().strip(), channel=self.channel.text().strip(), times=times,
                   enabled=self.enabled.isChecked(), silent=self.silent.isChecked(), pin=self.pin.isChecked(),
                   delete_previous=self.delete_prev.isChecked())
        schedule = (cfg["enabled"], list(times))
        if schedule != self._saved_schedule:
            # turning posting on or changing the times must not post at once for a time that just passed:
            # only times still to come count (a time missed while the app was closed is still caught up)
            self._saved_schedule = schedule
            self._mark_passed(times)
        self.settings.set(store_posts=cfg)
        self._update_status()

    def _mark_passed(self, times, now=None):
        now = now or datetime.datetime.now()
        state = self._state()
        done = set(state["posted_slots"])
        for day in (now.date() - datetime.timedelta(days=1), now.date()):
            for t in times:
                h, m = map(int, t.split(":"))
                at = datetime.datetime.combine(day, datetime.time(h, m))
                if at <= now <= at + datetime.timedelta(minutes=GRACE_MINUTES):
                    done.add(at.strftime("%Y-%m-%d %H:%M"))
        state["posted_slots"] = sorted(done)[-50:]
        self.settings.set(store_posts_state=state)

    def _set_posts(self, posts, nxt=None):
        cfg = self.cfg()
        cfg["posts"] = posts
        if nxt is not None:
            cfg["next"] = nxt
        cfg["next"] = cfg["next"] % len(posts) if posts else 0
        self.settings.set(store_posts=cfg)
        self._fill_list()

    # ------------------------------------------------------------------ list
    def _fill_list(self, select=None):
        cfg = self.cfg()
        row = self.list.currentRow() if select is None else select
        self.list.clear()
        for i, p in enumerate(cfg["posts"]):
            first = (p.get("text") or "").strip().splitlines()[0] if (p.get("text") or "").strip() else "(photo only)"
            mark = "▶ next   " if i == cfg["next"] else ""
            item = QListWidgetItem(f"{mark}#{i + 1}  {first[:90]}" + ("  📷" if p.get("photo") else ""))
            item.setToolTip(p.get("text") or "")
            if p.get("photo"):
                icon = self._icon(p["photo"])
                if icon is not None:
                    item.setIcon(icon)
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(min(max(row, 0), self.list.count() - 1))
        self._update_buttons()
        self._update_status()

    def _icon(self, path):
        try:
            key = (path, Path(path).stat().st_mtime)
        except OSError:
            return None
        if key not in self._thumbs:
            pix = _thumb(path, 40)
            self._thumbs[key] = QIcon(pix) if not pix.isNull() else None
        return self._thumbs[key]

    def _update_buttons(self):
        n, row = self.list.count(), self.list.currentRow()
        has = 0 <= row < n
        for b in (self.btn_edit, self.btn_remove, self.btn_next):
            b.setEnabled(has)
        self.btn_up.setEnabled(has and row > 0)
        self.btn_down.setEnabled(has and row < n - 1)
        self.btn_now.setEnabled(has and not self.poster.busy())
        self.btn_test.setEnabled(not self.poster.busy())

    def add_post(self):
        dlg = PostDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        posts = self.cfg()["posts"]
        posts.append(dlg.result_post(uuid.uuid4().hex))
        self._set_posts(posts)
        self._fill_list(select=len(posts) - 1)

    def edit_post(self):
        posts, row = self.cfg()["posts"], self.list.currentRow()
        if not 0 <= row < len(posts):
            return
        old = posts[row]
        dlg = PostDialog(self, old)
        if dlg.exec() != QDialog.Accepted:
            return
        posts[row] = dlg.result_post(old.get("id") or uuid.uuid4().hex)
        if old.get("photo") != posts[row]["photo"] and _own_photo(old.get("photo")):
            Path(old["photo"]).unlink(missing_ok=True)
        self._set_posts(posts)

    def remove_post(self):
        cfg, row = self.cfg(), self.list.currentRow()
        posts = cfg["posts"]
        if not 0 <= row < len(posts):
            return
        post_id = posts[row]["id"]
        if QMessageBox.question(self, "Remove post", f"Remove post #{row + 1}?") != QMessageBox.Yes:
            return
        cfg = self.cfg()   # read again: a post may have gone out while the question was open
        posts = cfg["posts"]
        row = next((i for i, p in enumerate(posts) if p["id"] == post_id), None)
        if row is None:
            return
        nxt = cfg["next"] % len(posts)
        old = posts.pop(row)
        if _own_photo(old.get("photo")) and not any(p.get("photo") == old["photo"] for p in posts):
            Path(old["photo"]).unlink(missing_ok=True)
        if row < nxt:
            nxt -= 1
        self._set_posts(posts, nxt)

    def move_post(self, step):
        cfg, row = self.cfg(), self.list.currentRow()
        posts = cfg["posts"]
        to = row + step
        if not (0 <= row < len(posts) and 0 <= to < len(posts)):
            return
        next_id = posts[cfg["next"]]["id"] if posts else None
        posts[row], posts[to] = posts[to], posts[row]
        nxt = next((i for i, p in enumerate(posts) if p["id"] == next_id), 0)
        self._set_posts(posts, nxt)
        self._fill_list(select=to)

    def use_as_next(self):
        row = self.list.currentRow()
        if 0 <= row < self.list.count():
            self._set_posts(self.cfg()["posts"], row)

    # ------------------------------------------------------------------ test and post
    def _target(self, quiet=False):
        """(token, channel) if both look right, else None (with a note unless quiet)."""
        token, channel = self.token.text().strip(), parse_channel(self.channel.text())
        problem = None
        if not token_ok(token):
            problem = "Paste the bot token from @BotFather (it looks like 123456789:AA…)."
        elif channel is None:
            problem = "Enter the channel: @username, t.me/username or its -100… id."
        if problem:
            if not quiet:
                self._note(problem, "Skipped")
            return None
        return token, channel

    def _note(self, text, status=None):
        self.test_note.setStyleSheet(f"color: {STATUS_COLORS[status]};" if status else "")
        self.test_note.setText(text)

    def test(self):
        target = self._target()
        if target and self.poster.test(*target, need_pin=self.pin.isChecked()):
            self._note("Checking…")
            self._update_buttons()

    def on_tested(self, ok, message):
        self._note(message, "Done" if ok else "Failed")
        self.log(f"[Store Posts] Test: {message}", "ok" if ok else "warn")
        self._update_buttons()

    def _options(self, target):
        cfg = self.cfg()
        last = self._state()["last_posted"]
        token, channel = target
        same_place = last.get("chat") == str(channel) and last.get("bot") == token.split(":")[0]
        return {"silent": cfg["silent"], "pin": cfg["pin"],
                "delete_ids": list(last.get("ids") or []) if cfg["delete_previous"] and same_place else []}

    def post_now(self):
        posts, row = self.cfg()["posts"], self.list.currentRow()
        target = self._target()
        if not target or not 0 <= row < len(posts):
            return
        post = posts[row]
        if QMessageBox.question(self, "Post now", f"Post #{row + 1} to the channel now?") != QMessageBox.Yes:
            return
        if self.poster.post(*target, post, self._options(target)):
            self.log(f"[Store Posts] Posting #{row + 1} now…", "step")
            self._update_buttons()
        else:
            QMessageBox.information(self, "Busy", "A post is being sent right now. Try again in a moment.")

    def tick(self, now=None):
        """Every 20 s: post the next post if a scheduled time has come."""
        self._update_status()
        cfg = self.cfg()
        if not cfg["enabled"] or not cfg["posts"] or self.poster.busy():
            return
        now = now or datetime.datetime.now()
        slot = due_slot(cfg["times"], now, set(self._state()["posted_slots"]))
        if not slot or slot == self._inflight or now < self._retry_at.get(slot, now):
            return
        target = self._target(quiet=True)
        if not target:
            self._slot_done(slot)
            self.log(f"[Store Posts] Skipped the {slot[-5:]} post: set the bot token and channel first.", "warn")
            return
        idx = cfg["next"] % len(cfg["posts"])
        if self.poster.post(*target, cfg["posts"][idx], self._options(target), slot=slot):
            self._inflight = slot
            self._retry_at[slot] = now + datetime.timedelta(minutes=RETRY_MINUTES)
            self.log(f"[Store Posts] {slot[-5:]}: posting #{idx + 1}…", "step")
        self._update_buttons()

    def _slot_done(self, slot):
        state = self._state()
        state["posted_slots"] = (state["posted_slots"] + [slot])[-50:]   # never the same time twice
        self.settings.set(store_posts_state=state)
        self._retry_at.pop(slot, None)

    def on_posted(self, ok, message, info):
        cfg, state = self.cfg(), self._state()
        posts = cfg["posts"]
        idx = next((i for i, p in enumerate(posts) if p["id"] == info.get("post_id")), None)
        label = f"#{idx + 1}" if idx is not None else "a post"
        if info.get("message_ids"):   # remember the new post (and old ones not deleted yet) for "delete previous"
            state["last_posted"] = {"chat": info["chat"], "bot": info["bot"],
                                    "ids": info["message_ids"] + list(info.get("undeleted") or [])}
            self.settings.set(store_posts_state=state)
        slot = info.get("slot")
        if slot:
            self._inflight = None
            if not (info.get("retry") and not ok):   # done, unless Telegram couldn't be reached (tried again)
                self._slot_done(slot)
            # move on to the next post when this one went out (or may have), or can't ever be posted as it is
            if (ok or info.get("maybe") or info.get("post_problem")) and idx is not None and posts:
                cfg["next"] = (idx + 1) % len(posts)
                self.settings.set(store_posts=cfg)
                self._fill_list()
            if info.get("retry") and not ok:
                message += f" Trying again in {RETRY_MINUTES} minutes."
            elif info.get("post_problem") and not ok:
                message += " Moved on to the next post; edit this one."
        self.log(f"[Store Posts] {label}: {message}", "ok" if ok else "err")
        if not ok and not info.get("slot"):
            QMessageBox.warning(self, "Not posted", message)
        self._update_buttons()
        self._update_status()

    def _update_status(self):
        cfg = self.cfg()
        times, bad = parse_times(self.times.text())
        parts = []
        if bad:
            parts.append(f"Not understood: {', '.join(bad)} (use 24-hour times like 09:00).")
        if not cfg["enabled"]:
            parts.append("Automatic posting is off.")
        elif not cfg["posts"]:
            parts.append("Add a post first.")
        elif not times:
            parts.append("Add at least one time.")
        else:
            at = next_time(times, datetime.datetime.now())
            when = at.strftime("%H:%M") + (" today" if at.date() == datetime.date.today() else " tomorrow")
            parts.append(f"Next: post #{cfg['next'] % len(cfg['posts']) + 1} at {when}.")
        self.status.setText(" ".join(parts))
