"""Settings tab: adding pace and limits, local numbers, invite message, data folder, app keys, version.

The adding options are the same ones shown on the Members tab: changing them here changes them there.
"""
import datetime
import json
import threading
import urllib.request

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from .. import __version__, updater
from ..appkeys import API_HASH, API_ID
from ..paths import BASE_DIR, DATA_DIR
from ..store import DEFAULTS, MAX_DAILY, SAFE_DAILY
from .widgets import COUNTRIES

REPO = "hengcoder9/addmember-tg"
RELEASES_URL = f"https://github.com/{REPO}/releases/latest"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"


def _label(text, name=None, wrap=False):
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


def _card(title, lead=None):
    card = QFrame()
    card.setObjectName("card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(18, 14, 18, 16)
    lay.setSpacing(10)
    lay.addWidget(_label(title, "h2"))
    if lead:
        lay.addWidget(_label(lead, "muted", wrap=True))
    return card, lay


def _row(lay, label, widget, hint=None):
    row = QHBoxLayout()
    row.setSpacing(12)
    name = QLabel(label)
    name.setFixedWidth(250)
    row.addWidget(name)
    row.addWidget(widget)
    if hint:
        row.addWidget(_label(hint, "muted", wrap=True), 1)
    else:
        row.addStretch(1)
    lay.addLayout(row)


def _version_tuple(text):
    parts = []
    for p in str(text).lstrip("vV").split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


class SettingsTab(QWidget):
    _update_result = Signal(str, bool)   # (message, newer version available); sent from the check thread
    _download_progress = Signal(int, int)   # bytes done, total; sent from the download thread
    _download_done = Signal(str, str)       # installer path, error ("" = ok); sent from the download thread

    def __init__(self, worker, settings, members):
        super().__init__()
        self.worker = worker
        self.settings = settings
        self.members = members
        self._loading = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        col = QVBoxLayout(body)
        col.setContentsMargins(14, 14, 14, 14)
        col.setSpacing(14)
        holder = QHBoxLayout()
        holder.addStretch(1)
        inner = QVBoxLayout()
        inner.setSpacing(14)
        holder.addLayout(inner, 4)
        holder.addStretch(1)
        col.addLayout(holder)
        col.addStretch(1)

        # --- adding people
        card, lay = _card("Adding people", "Also shown on the Members tab. A slower pace and a smaller daily "
                                           "maximum keep your accounts safer.")
        self.delay = QSpinBox()
        self.delay.setRange(10, 3600)
        self.delay.setSuffix(" s")
        self.delay.setFixedWidth(120)
        _row(lay, "Wait between adds", self.delay, "Minimum 10 seconds. 30 s or more is safer.")
        self.limit = QSpinBox()
        self.limit.setRange(1, MAX_DAILY)
        self.limit.setFixedWidth(120)
        _row(lay, "Max per day (adds + links)", self.limit,
             f"Shared by all your accounts, up to {MAX_DAILY}. Telegram usually limits an account after "
             f"about 50 adds a day (new accounts sooner); {SAFE_DAILY} or less is safer.")
        self.flood = QSpinBox()
        self.flood.setRange(1, 60)
        self.flood.setSuffix(" min")
        self.flood.setFixedWidth(120)
        _row(lay, "Stop if Telegram asks to wait over", self.flood,
             "Shorter waits are waited out automatically; longer ones stop the run and keep the rest Ready.")
        self.adding_controls = (self.delay, self.limit, self.flood)
        inner.addWidget(card)

        # --- numbers
        card, lay = _card("Phone numbers")
        self.country = QComboBox()
        for name, code in COUNTRIES:
            self.country.addItem(f"{code}  {name}", code)
        self.country.addItem("None (need +code)", "")
        self.country.setFixedWidth(220)
        self.country.view().setMinimumWidth(240)
        _row(lay, "Local numbers", self.country,
             "Added to numbers written without a country code, e.g. 012 345 678 → +855 12 345 678.")
        inner.addWidget(card)

        # --- invite link message
        card, lay = _card("When privacy settings block adding",
                          "Some people's Telegram settings don't allow being added to groups. The app can send "
                          "them your group's invite link instead. It counts toward the daily maximum.")
        self.send_link = QCheckBox("Send them the invite link instead")
        lay.addWidget(self.send_link)
        self.message = QPlainTextEdit()
        self.message.setFixedHeight(90)
        lay.addWidget(self.message)
        msg_row = QHBoxLayout()
        msg_row.addWidget(_label("Use {name}, {group} and {link}. Saved as you type.", "muted"))
        msg_row.addStretch(1)
        self.btn_default_msg = QPushButton("Restore default")
        msg_row.addWidget(self.btn_default_msg)
        lay.addLayout(msg_row)
        inner.addWidget(card)

        # --- daily posts
        card, lay = _card("Daily posts",
                          "Invite links you post “Every day” with Post to my group. Telegram keeps the next 7 days "
                          "scheduled and sends them even when this app is closed; the app adds more days whenever it "
                          "runs. Stop one to end it and cancel its posts still waiting in Telegram.")
        self.daily = QListWidget()
        self.daily.setFixedHeight(90)
        lay.addWidget(self.daily)
        daily_row = QHBoxLayout()
        self.daily_empty = _label("", "muted")
        daily_row.addWidget(self.daily_empty, 1)
        self.btn_stop_daily = QPushButton("Stop daily post")
        self.btn_stop_daily.setObjectName("danger")
        daily_row.addWidget(self.btn_stop_daily)
        lay.addLayout(daily_row)
        inner.addWidget(card)

        # --- auto-delete posts
        card, lay = _card("Auto-delete posts",
                          "Invite-link posts you made with “Delete each post after” in Post to my group. This app "
                          "deletes them when they're older than the days you chose: it checks when you log in and "
                          "every 30 minutes while it's open. A rule ends by itself after its last post is deleted.")
        self.rules = QListWidget()
        self.rules.setFixedHeight(110)
        lay.addWidget(self.rules)
        rule_row = QHBoxLayout()
        self.rules_empty = _label("", "muted")
        rule_row.addWidget(self.rules_empty, 1)
        self.btn_check_rules = QPushButton("Check now")
        self.btn_stop_rule = QPushButton("Stop auto-delete")
        self.btn_stop_rule.setObjectName("danger")
        rule_row.addWidget(self.btn_check_rules)
        rule_row.addWidget(self.btn_stop_rule)
        lay.addLayout(rule_row)
        inner.addWidget(card)

        # --- data folder
        card, lay = _card("Data on this computer",
                          "Settings, logins and daily counters are kept in this folder. Don't share its "
                          "sessions folder: anyone with it is logged in as you.")
        path_row = QHBoxLayout()
        self.path = _label(str(DATA_DIR))
        self.path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        path_row.addWidget(self.path, 1)
        self.btn_folder = QPushButton("Open data folder")
        path_row.addWidget(self.btn_folder)
        lay.addLayout(path_row)
        inner.addWidget(card)

        # --- app keys
        card, lay = _card("Telegram app keys")
        self.keys = _label("", wrap=True)
        lay.addWidget(self.keys)
        lay.addWidget(_label("To change them, log out on the Account tab, then press App keys on the login screen.",
                             "muted", wrap=True))
        inner.addWidget(card)

        # --- about
        card, lay = _card("About")
        ver_row = QHBoxLayout()
        ver_row.addWidget(_label(f"TG Member Manager {__version__}"))
        ver_row.addStretch(1)
        self.btn_update = QPushButton("Check for updates")
        self.btn_download = QPushButton("Install update" if updater.can_self_install() else "Download update")
        self.btn_download.setObjectName("primary")
        self.btn_download.hide()
        ver_row.addWidget(self.btn_update)
        ver_row.addWidget(self.btn_download)
        lay.addLayout(ver_row)
        self.update_status = _label("", "muted", wrap=True)
        self.update_status.hide()
        lay.addWidget(self.update_status)
        inner.addWidget(card)

        # --- wiring
        self._msg_timer = QTimer(self)
        self._msg_timer.setSingleShot(True)
        self._msg_timer.setInterval(600)
        self._msg_timer.timeout.connect(self._save_message)
        self.delay.valueChanged.connect(self._delay_changed)
        self.limit.valueChanged.connect(self._limit_changed)
        self.flood.valueChanged.connect(self._flood_changed)
        self.country.currentIndexChanged.connect(self._country_changed)
        self.send_link.toggled.connect(self._send_link_changed)
        self.message.textChanged.connect(self._message_edited)
        self.btn_default_msg.clicked.connect(lambda: self.message.setPlainText(DEFAULTS["link_message"]))
        self.btn_folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA_DIR))))
        self.btn_update.clicked.connect(self.check_updates)
        self.btn_download.clicked.connect(self.install_update)
        self._update_result.connect(self._show_update_result)
        self._download_progress.connect(self._show_download_progress)
        self._download_done.connect(self._downloaded)
        self._release = None      # latest release JSON from the last check
        self._installer = None    # its installer file entry, if the app can install it by itself
        self.btn_stop_rule.clicked.connect(self._stop_rule)
        self.btn_stop_daily.clicked.connect(self._stop_daily)
        self.daily.currentRowChanged.connect(lambda *_: self._rule_buttons())
        self.btn_check_rules.clicked.connect(lambda: self.worker.run_cleanup(self.settings.get("auto_delete") or []))
        self.rules.currentRowChanged.connect(lambda *_: self._rule_buttons())
        worker.job_state.connect(lambda *_: self._update_enabled())
        self.reload()

    # ------------------------------------------------------------------ load / save
    def showEvent(self, event):
        self.reload()   # the Members tab may have changed the same options
        super().showEvent(event)

    def reload(self):
        self._loading = True
        m = self.members
        self.delay.setValue(m.delay.value())
        self.limit.setValue(m.limit.value())
        self.flood.setValue(max(1, min(60, round(int(self.settings.get("max_flood_wait")) / 60))))
        self.country.setCurrentIndex(m.country.currentIndex())
        self.send_link.setChecked(m.send_link.isChecked())
        if not self.message.hasFocus():
            self.message.setPlainText(self.settings.get("link_message"))
        self.keys.setText(self._keys_text())
        self.load_rules()
        self._loading = False
        self._update_enabled()

    def load_rules(self):
        daily = self.settings.get("daily_posts") or []
        self.daily.clear()
        for r in daily:
            until = (datetime.datetime.fromisoformat(r["scheduled_until"]).astimezone().strftime("%d %b")
                     if r.get("scheduled_until") else "—")
            extra = f"  ·  delete after {r['delete_days']} day(s)" if r.get("delete_days") else ""
            item = QListWidgetItem(f"{r['chat_title']}  ·  {r['link']}  ·  every day at {r['time']}"
                                   f"  ·  scheduled up to {until}{extra}")
            item.setData(Qt.UserRole, r["id"])
            self.daily.addItem(item)
        self.daily_empty.setText("No daily posts." if not daily else
                                 f"{len(daily)} daily post{'s' if len(daily) > 1 else ''}. Select one to stop it.")
        rules = self.settings.get("auto_delete") or []
        self.rules.clear()
        for r in rules:
            last = datetime.datetime.fromisoformat(r["last_post"]).astimezone()
            ends = last + datetime.timedelta(days=int(r["days"]))
            days = int(r["days"])
            item = QListWidgetItem(f"{r['chat_title']}  ·  {r['link']}  ·  delete after {days} day{'s' if days > 1 else ''}"
                                   f"  ·  until {ends.strftime('%d %b %Y %H:%M')}")
            item.setData(Qt.UserRole, r["id"])
            self.rules.addItem(item)
        self.rules_empty.setText("No auto-delete rules." if not rules else
                                 f"{len(rules)} rule{'s' if len(rules) > 1 else ''}. Select one to stop it.")
        self._rule_buttons()

    def _rule_buttons(self):
        self.btn_stop_daily.setEnabled(self.daily.currentItem() is not None)
        self.btn_stop_rule.setEnabled(self.rules.currentItem() is not None)
        self.btn_check_rules.setEnabled(self.rules.count() > 0)

    def _stop_rule(self):
        item = self.rules.currentItem()
        if item is None:
            return
        if QMessageBox.question(self, "Stop auto-delete",
                                "Stop deleting these posts? Posts already made stay in the chat until you delete "
                                "them yourself.") != QMessageBox.Yes:
            return
        rid = item.data(Qt.UserRole)
        self.settings.set(auto_delete=[r for r in (self.settings.get("auto_delete") or []) if r["id"] != rid])
        self.load_rules()

    def _stop_daily(self):
        item = self.daily.currentItem()
        if item is None:
            return
        rid = item.data(Qt.UserRole)
        rule = next((r for r in (self.settings.get("daily_posts") or []) if r["id"] == rid), None)
        if rule is None:
            return
        if QMessageBox.question(self, "Stop daily post",
                                f"Stop posting {rule['link']} in {rule['chat_title']} every day?\n\nIts posts still "
                                "waiting in Telegram's Scheduled messages are cancelled too. Posts already made stay "
                                "(or are deleted later, if auto-delete is on).") != QMessageBox.Yes:
            return
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        auto = [dict(a) for a in (self.settings.get("auto_delete") or [])]
        for a in auto:
            if a["id"] == "del:" + rid:
                a["last_post"] = now            # nothing more will be posted: the rule ends after the last one
        self.settings.set(daily_posts=[r for r in (self.settings.get("daily_posts") or []) if r["id"] != rid],
                          auto_delete=auto)
        self.worker.cancel_scheduled(rule["chat_id"], rule["link"])
        self.load_rules()

    def _keys_text(self):
        sid = str(self.settings.get("api_id") or "").strip()
        shash = str(self.settings.get("api_hash") or "").strip()
        if sid.isdigit() and len(shash) >= 20:
            return "In use: <b>your own keys</b>, saved on the App keys screen."
        if API_ID and len(API_HASH) >= 20:
            return "In use: <b>keys built into this copy of the app</b>. You don't need to enter any."
        return "<b>Not set yet.</b> The Account tab asks for them before you log in."

    def _update_enabled(self):
        busy = self.members.job is not None
        for w in self.adding_controls + (self.send_link,):
            w.setEnabled(not busy)
            w.setToolTip("Can't be changed while adding is running" if busy else "")

    def _delay_changed(self, v):
        if not self._loading:
            self.members.delay.setValue(v)       # the Members tab saves it

    def _limit_changed(self, v):
        if not self._loading:
            self.members.limit.setValue(v)

    def _flood_changed(self, v):
        if not self._loading:
            self.settings.set(max_flood_wait=v * 60)

    def _country_changed(self, i):
        if not self._loading:
            self.members.country.setCurrentIndex(i)

    def _send_link_changed(self, on):
        if not self._loading:
            self.members.send_link.setChecked(on)

    def _message_edited(self):
        if not self._loading:
            self._msg_timer.start()

    def _save_message(self):
        text = self.message.toPlainText().strip()
        if text:
            self.settings.set(link_message=text)

    def hideEvent(self, event):
        if self._msg_timer.isActive():
            self._save_message()
            self._msg_timer.stop()
        super().hideEvent(event)

    # ------------------------------------------------------------------ updates
    def check_updates(self):
        self.btn_update.setEnabled(False)
        self.btn_update.setText("Checking…")
        threading.Thread(target=self._fetch_latest, daemon=True).start()

    def _fetch_latest(self):
        try:
            req = urllib.request.Request(LATEST_API, headers={"User-Agent": "TG-Member-Manager",
                                                              "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                release = json.loads(resp.read().decode("utf-8"))
            tag = release.get("tag_name") or ""
        except Exception:
            self._release = self._installer = None
            self._update_result.emit("Couldn't check for updates. Are you online? You can also open the "
                                     "releases page with Download update.", True)
            return
        latest = tag.lstrip("vV")
        if latest and _version_tuple(latest) > _version_tuple(__version__):
            self._release = release
            self._installer = updater.pick_installer(release) if updater.can_self_install() else None
            if self._installer:
                how = ("Install update downloads it, installs it and opens the app again. "
                       "Your logins and settings are kept.")
            else:
                how = "Download the installer and run it: your logins and settings are kept."
            self._update_result.emit(f"Version {latest} is available (you have {__version__}). {how}", True)
        else:
            self._update_result.emit(f"You have the latest version ({__version__}).", False)

    def _show_update_result(self, text, offer_download):
        self.btn_update.setEnabled(True)
        self.btn_update.setText("Check for updates")
        self.update_status.setText(text)
        self.update_status.show()
        self.btn_download.setText("Install update" if self._installer else "Download update")
        self.btn_download.setVisible(offer_download)

    def install_update(self):
        """Download the new installer, check it, run it silently and close; it opens the app again."""
        asset = self._installer
        if not asset:
            QDesktopServices.openUrl(QUrl(RELEASES_URL))
            return
        if self.members.job is not None:
            QMessageBox.information(self, "Adding is running",
                                    "Stop adding people on the Members tab first, then install the update.")
            return
        version = (self._release.get("tag_name") or "").lstrip("vV")
        size_mb = int(asset.get("size") or 0) / 1_000_000
        if QMessageBox.question(
                self, "Install update",
                f"Download TG Member Manager {version} ({size_mb:.0f} MB) and install it?\n\n"
                "The app closes while it installs and opens again by itself. Your logins, settings and "
                "daily counters are kept.") != QMessageBox.Yes:
            return
        self.btn_download.setEnabled(False)
        self.btn_update.setEnabled(False)
        self.btn_download.setText("Downloading…")
        self.update_status.setText("Downloading the update… 0%")
        self.update_status.show()
        threading.Thread(target=self._download_thread, args=(asset,), daemon=True).start()

    def _download_thread(self, asset):
        last = [-1]

        def progress(done, total):
            pct = done * 100 // total if total else 0
            if pct != last[0]:
                last[0] = pct
                self._download_progress.emit(done, total)
        try:
            path = updater.download(asset, progress)
        except updater.UpdateError as e:
            self._download_done.emit("", str(e))
            return
        except Exception as e:   # never leave the buttons disabled
            self._download_done.emit("", f"Couldn't download the update ({e}).")
            return
        self._download_done.emit(str(path), "")

    def _show_download_progress(self, done, total):
        pct = done * 100 // total if total else 0
        self.update_status.setText(f"Downloading the update… {pct}%  ({done / 1e6:.1f} of {total / 1e6:.1f} MB)")

    def _downloaded(self, path, error):
        if not error:
            try:
                updater.launch_installer(path, BASE_DIR)
            except OSError as e:
                error = f"Couldn't start the installer ({e})."
        if error:
            self.btn_download.setEnabled(True)
            self.btn_update.setEnabled(True)
            self.btn_download.setText("Install update")
            self.update_status.setText(f"{error} You can also download it from the releases page: "
                                       f"<a href='{RELEASES_URL}'>{RELEASES_URL}</a>")
            self.update_status.setOpenExternalLinks(True)
            return
        self.update_status.setText("Installing the update. The app will close now and open again in a moment.")
        QTimer.singleShot(800, self.window().close)
