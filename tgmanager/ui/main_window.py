"""Main window: header, tabs and the shared log panel."""
import datetime

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QSplitter, QTabWidget, QTextEdit, QToolButton, QVBoxLayout, QWidget)

from .account_tab import AccountTab
from .appicon import app_icon_pixmap
from .autoreply_tab import AutoReplyTab
from .group_members_tab import GroupMembersTab
from .links_tab import LinksTab
from .members_tab import MembersTab
from .referrals_tab import ReferralsTab
from .requests_tab import RequestsTab
from .settings_tab import SettingsTab
from .store_posts_tab import StorePostsTab
from .widgets import account_avatar, avatar_pixmap, log_html


class MainWindow(QMainWindow):
    def __init__(self, worker, settings, usage):
        super().__init__()
        self.worker = worker
        self.settings = settings
        self.setWindowTitle("TG Member Manager")
        self.resize(1180, 860)

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(10)

        # --- header
        head = QHBoxLayout()
        head.setSpacing(12)
        logo = QLabel()
        dpr = self.devicePixelRatioF() or 1.0
        pm = app_icon_pixmap(round(44 * dpr))     # drawn at screen resolution so it stays sharp
        pm.setDevicePixelRatio(dpr)
        logo.setPixmap(pm)
        logo.setFixedSize(44, 44)
        head.addWidget(logo, 0, Qt.AlignVCenter)
        title = QLabel("TG Member Manager")
        title.setObjectName("title")
        sub = QLabel("Grow your group with people who want to join")
        sub.setObjectName("muted")
        tl = QVBoxLayout()
        tl.setSpacing(0)
        tl.addWidget(title)
        tl.addWidget(sub)
        head.addLayout(tl, 1)
        # account chip: click to switch between your accounts or add one
        self.chip = QToolButton()
        self.chip.setObjectName("chip")
        self.chip.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.chip.setIconSize(QSize(30, 30))
        self.chip.setPopupMode(QToolButton.InstantPopup)
        self.chip.setCursor(Qt.PointingHandCursor)
        self.chip.setToolTip("Switch account or add another")
        self.chip_menu = QMenu(self)
        self.chip_menu.aboutToShow.connect(self._fill_account_menu)
        self.chip.setMenu(self.chip_menu)
        self._set_chip(None, "Not logged in")
        head.addWidget(self.chip)
        lay.addLayout(head)

        # --- tabs
        self.tabs = QTabWidget()
        self.members = MembersTab(worker, settings, usage)
        self.account = AccountTab(worker, settings)
        self.requests = RequestsTab(worker)
        self.links = LinksTab(worker)
        self.referrals = ReferralsTab(worker)
        self.group_members = GroupMembersTab(worker)
        self.autoreply = AutoReplyTab(worker, settings)
        self.store_posts = StorePostsTab(settings, lambda text, level="info": self.append_log(text, level))
        self.settings_tab = SettingsTab(worker, settings, self.members)
        self.tabs.addTab(self.members, "Members")
        self.tabs.addTab(self.requests, "Join Requests")
        self.tabs.addTab(self.links, "Invite Links")
        self.tabs.addTab(self.referrals, "Referrals")
        self.tabs.addTab(self.group_members, "Group Members")
        self.tabs.addTab(self.autoreply, "Auto Reply")
        self.tabs.addTab(self.store_posts, "Store Posts")
        self.tabs.addTab(self.account, "Account")
        self.tabs.addTab(self.settings_tab, "Settings")

        # --- log
        logbox = QWidget()
        ll = QVBoxLayout(logbox)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(4)
        lh = QHBoxLayout()
        lt = QLabel("Log")
        lt.setObjectName("h2")
        clear = QPushButton("Clear")
        clear.setFixedHeight(26)
        lh.addWidget(lt)
        lh.addStretch(1)
        lh.addWidget(clear)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setStyleSheet("font-family: Consolas, 'Cascadia Mono', monospace; font-size: 9.5pt;")
        self.log.document().setMaximumBlockCount(3000)
        ll.addLayout(lh)
        ll.addWidget(self.log)
        clear.clicked.connect(self.log.clear)

        split = QSplitter(Qt.Vertical)
        split.addWidget(self.tabs)
        split.addWidget(logbox)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        split.setSizes([640, 170])
        lay.addWidget(split, 1)

        worker.log.connect(self.append_log)
        worker.chats.connect(self.on_chats)
        worker.account.connect(self.on_account)
        worker.auth_state.connect(self.on_auth_state)
        self._last_state = None
        worker.notice.connect(lambda t, m: QMessageBox.information(self, t, m))
        # auto-delete old invite-link posts: after login, then every 30 minutes while the app is open
        worker.cleanup_done.connect(self._cleanup_done)
        worker.daily_done.connect(self._daily_done)
        self._cleanup_timer = QTimer(self)
        self._cleanup_timer.setInterval(30 * 60 * 1000)
        self._cleanup_timer.timeout.connect(self.run_cleanup)
        self._cleanup_timer.start()

        self.account.try_resume()
        self.append_log("Ready. Log in on the Account tab, then import a list of people who agreed to join.", "info")

    def append_log(self, text, level="info"):
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        self.log.append(f'<span style="color:#5f6d84">{stamp}</span> {log_html(text, level)}')
        sb = self.log.verticalScrollBar()
        sb.setValue(sb.maximum())

    def on_chats(self, chats):
        logged_in = self.worker.me is not None
        for combo in (self.members.chat, self.requests.chat, self.links.chat, self.referrals.chat,
                      self.group_members.chat):
            combo.fill(chats, logged_in)
        self.autoreply.set_chats(chats, logged_in)
        if logged_in:
            QTimer.singleShot(5000, self.run_cleanup)   # the chats are known now

    def run_cleanup(self):
        """Background upkeep: top up daily posts in Telegram, and delete old posts with auto-delete."""
        daily = self.settings.get("daily_posts") or []
        if daily:
            self.worker.run_daily(daily)
        rules = self.settings.get("auto_delete") or []
        if rules:
            self.worker.run_cleanup(rules)

    def _daily_done(self, updates, _count, _problem):
        if not updates:
            return
        daily = [dict(r) for r in (self.settings.get("daily_posts") or [])]
        auto = [dict(r) for r in (self.settings.get("auto_delete") or [])]
        for r in daily:
            if r["id"] not in updates:
                continue
            r["scheduled_until"] = updates[r["id"]]
            if r.get("delete_days"):
                # one auto-delete rule per daily post, stretched to its newest scheduled post
                rid = "del:" + r["id"]
                rule = next((a for a in auto if a["id"] == rid), None)
                if rule is None:
                    rule = {"id": rid, "account_id": r["account_id"], "chat_id": r["chat_id"],
                            "chat_title": r["chat_title"], "link": r["link"], "days": r["delete_days"],
                            "created": r["created"]}
                    auto.append(rule)
                rule["last_post"] = r["scheduled_until"]
        self.settings.set(daily_posts=daily, auto_delete=auto)
        self.settings_tab.load_rules()

    def _cleanup_done(self, finished, _deleted):
        if finished:
            done = set(finished)
            self.settings.set(auto_delete=[r for r in (self.settings.get("auto_delete") or []) if r["id"] not in done])
        self.settings_tab.load_rules()

    # ------------------------------------------------------------------ account chip
    def _set_chip(self, pixmap, text):
        self.chip.setIcon(QIcon(pixmap if pixmap is not None else avatar_pixmap(None, "?", 30)))
        self.chip.setText("  " + text)

    def _fill_account_menu(self):
        menu = self.chip_menu
        menu.clear()
        active = self.worker.session if self.worker.me is not None else None
        accounts = self.worker.accounts()
        for a in accounts:
            label = a.get("name") or a.get("phone") or "Account"
            if a.get("phone"):
                label += f"   {a['phone']}"
            act = menu.addAction(QIcon(account_avatar(a, 28)), label)
            act.setCheckable(True)
            act.setChecked(a["session"] == active)
            act.triggered.connect(lambda _=False, s=a["session"]: self._switch(s))
        if accounts:
            menu.addSeparator()
        from ..worker import MAX_ACCOUNTS
        add = menu.addAction("+ Add account")
        add.setEnabled(len(accounts) < MAX_ACCOUNTS)
        if len(accounts) >= MAX_ACCOUNTS:
            add.setText(f"+ Add account (up to {MAX_ACCOUNTS})")
        add.triggered.connect(self._add_account)
        menu.addAction("Manage accounts…").triggered.connect(lambda: self.tabs.setCurrentWidget(self.account))

    def _switch(self, session):
        if self.members.job:
            QMessageBox.information(self, "Job running", "Stop the running job before switching accounts.")
            return
        self.worker.switch_account(session)

    def _add_account(self):
        if self.members.job:
            QMessageBox.information(self, "Job running", "Stop the running job before adding an account.")
            return
        self.tabs.setCurrentWidget(self.account)
        self.worker.add_account()

    def on_account(self, info):
        self._set_chip(avatar_pixmap(info.get("avatar"), info["name"], 30),
                       info["name"] + (f"  @{info['username']}" if info["username"] else ""))
        self.members.set_account(info["id"])

    def on_auth_state(self, state, _msg):
        if state == "authorized":
            # jump to Members only after a fresh login, not after switching accounts from the Account tab
            if self.tabs.currentWidget() is self.account and self._last_state in ("login", "need_code", "need_password"):
                self.tabs.setCurrentWidget(self.members)
        elif state != "connecting":
            adding = state in ("login", "need_code", "need_password") and self.worker._return_to
            self._set_chip(None, "Adding an account…" if adding else "Not logged in")
            if state in ("login", "need_setup"):
                self.members.set_account(None)
                self.tabs.setCurrentWidget(self.account)
        if state != "connecting":
            self._last_state = state

    def closeEvent(self, event):
        if self.members.job and QMessageBox.question(
                self, "Job running", "A job is still running. Stop it and quit?") != QMessageBox.Yes:
            event.ignore()
            return
        poster = self.store_posts.poster
        if not poster.wait_idle(5) and QMessageBox.question(
                self, "Store post being sent", "A store post is still being sent to your channel. Quit anyway? "
                "(It may or may not appear.)") != QMessageBox.Yes:
            event.ignore()
            return
        self.worker.shutdown()
        event.accept()
