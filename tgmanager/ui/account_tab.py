"""Account tab: log in to Telegram the easy way.

Scan a QR code with the Telegram app on your phone (fastest), or type your phone number
and the code Telegram sends you. Nobody has to type an API ID: the app keys live in
tgmanager/appkeys_local.py (or, once, on the hidden "App keys" screen).

You can keep a few of your own accounts and switch between them; one is active at a time.
"""
import qrcode
from PySide6.QtCore import QRectF, QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QMessageBox, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from ..appkeys import api_credentials
from ..worker import MAX_ACCOUNTS
from .theme import ACCENT
from .widgets import COUNTRIES, account_avatar, avatar_pixmap


QR_STEPS = ("<div style='line-height:150%'>"
            "<b>1.</b> Open <b>Telegram</b> on your phone<br>"
            "<b>2.</b> Go to <b>Settings → Devices → Link Desktop Device</b><br>"
            "<b>3.</b> Point your phone at this code</div>")

CARD_WIDTH = 470

KEYS_HELP = ("Telegram asks every program for a pair of <b>app keys</b>. This is done <b>once for this app</b>, "
             "not by each person who logs in. Get them at "
             "<a href='https://my.telegram.org/apps' style='color:#7cb4ff'>my.telegram.org/apps</a> "
             "(create an app with any name), then paste <b>App api_id</b> and <b>App api_hash</b> below. "
             "To ship them inside the app instead, put them in <i>tgmanager/appkeys_local.py</i>.")


# ---------------------------------------------------------------------------- small widgets
class QrView(QWidget):
    """White rounded tile with a QR code and a small Telegram-style plane in the middle."""

    def __init__(self, size=212):
        super().__init__()
        self.setFixedSize(size, size)
        self._matrix = None
        self._text = "Getting your QR code…"

    def set_url(self, url):
        q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_H, border=0)
        q.add_data(url)
        q.make(fit=True)
        self._matrix = q.get_matrix()
        self.update()

    def set_text(self, text):
        self._matrix = None
        self._text = text
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("white"))
        p.drawRoundedRect(QRectF(self.rect()), 16, 16)
        if not self._matrix:
            p.setPen(QColor("#64748b"))
            p.drawText(self.rect().adjusted(16, 16, -16, -16), Qt.AlignCenter | Qt.TextWordWrap, self._text)
            return
        n = len(self._matrix)
        cell = max(1, (self.width() - 24) // n)
        off = (self.width() - cell * n) // 2
        p.setRenderHint(QPainter.Antialiasing, False)
        p.setBrush(QColor("#0f172a"))
        for y, row in enumerate(self._matrix):
            for x, on in enumerate(row):
                if on:
                    p.drawRect(off + x * cell, off + y * cell, cell, cell)
        # centre badge (error correction H leaves room for it)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.width() * 0.10
        c = QPointF(self.width() / 2, self.height() / 2)
        p.setBrush(QColor("white"))
        p.drawEllipse(c, r + 4, r + 4)
        p.setBrush(QColor(ACCENT))
        p.drawEllipse(c, r, r)
        p.setBrush(QColor("white"))
        p.drawPolygon(QPolygonF([c + QPointF(-r * 0.55, -r * 0.05), c + QPointF(r * 0.55, -r * 0.45),
                                 c + QPointF(r * 0.25, r * 0.5), c + QPointF(-r * 0.05, r * 0.12)]))


class Spinner(QWidget):
    def __init__(self, size=40):
        super().__init__()
        self.setFixedSize(size, size)
        self._angle = 0
        self._timer = QTimer(self, interval=16, timeout=self._tick)

    def _tick(self):
        self._angle = (self._angle - 8) % 360
        self.update()

    def showEvent(self, e):
        self._timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        p.setPen(QPen(QColor("#2c3950"), 4))
        p.drawEllipse(rect)
        pen = QPen(QColor(ACCENT), 4)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(rect, self._angle * 16, 100 * 16)


def _label(text, name=None, center=True, wrap=True):
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    if center:
        lbl.setAlignment(Qt.AlignHCenter)
    return lbl


def _button(text, name="primary", big=True):
    b = QPushButton(text)
    b.setObjectName(name)
    b.setCursor(Qt.PointingHandCursor)
    if big:
        b.setProperty("big", True)
    return b


def _page(*widgets, spacing=12):
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for item in widgets:
        if item is None:
            lay.addStretch(1)
        elif isinstance(item, int):
            lay.addSpacing(item)
        elif isinstance(item, (QHBoxLayout, QVBoxLayout)):
            lay.addLayout(item)
        else:
            lay.addWidget(item)
    return w


class Pages(QWidget):
    """Shows one child page at a time. Unlike QStackedWidget, hidden pages take no space,
    so the card is always exactly as tall as the page on screen."""

    def __init__(self):
        super().__init__()
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._pages = []
        self._current = None

    def addWidget(self, page):
        self._pages.append(page)
        self._lay.addWidget(page)
        if self._current is None:
            self._current = page
        else:
            page.hide()

    def widget(self, i):
        return self._pages[i]

    def currentWidget(self):
        return self._current

    def currentIndex(self):
        return self._pages.index(self._current)

    def setCurrentWidget(self, page):
        self._current = page
        for w in self._pages:
            if w is not page:
                w.hide()
        page.show()


def _fit_stack(stack, page):
    stack.setCurrentWidget(page)


def _centered(*widgets):
    row = QHBoxLayout()
    row.addStretch(1)
    for w in widgets:
        row.addWidget(w)
    row.addStretch(1)
    return row


# ---------------------------------------------------------------------------- the tab
class AccountTab(QWidget):
    def __init__(self, worker, settings):
        super().__init__()
        self.worker = worker
        self.settings = settings
        self.state = None
        self._code_len = 0
        self._qr_running = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 16, 24, 12)
        self.card = QFrame()
        self.card.setObjectName("loginCard")
        self.card.setFixedWidth(CARD_WIDTH)
        cl = QVBoxLayout(self.card)
        cl.setContentsMargins(32, 26, 32, 24)
        cl.setSpacing(12)
        self.stack = Pages()
        cl.addWidget(self.stack)
        self.problem = _label("", "problem", center=False)
        self.problem.hide()
        cl.addWidget(self.problem)

        outer.addStretch(1)
        outer.addLayout(_centered(self.card))
        outer.addStretch(1)
        note = _label(f"Keep up to {MAX_ACCOUNTS} of your own accounts and switch between them. The daily add "
                      "limit is shared by all of them. The app doesn't copy members from other groups or "
                      "choose people by online status.", "muted")
        outer.addWidget(note)

        self._build_loading()
        self._build_login()
        self._build_code()
        self._build_password()
        self._build_keys()
        self._build_profile()

        self.accounts = []
        worker.accounts_changed.connect(self.on_accounts)
        worker.auth_state.connect(self.on_auth_state)
        worker.account.connect(self.on_account)
        worker.qr_code.connect(self.on_qr)
        worker.code_sent.connect(self.on_code_sent)
        worker.password_hint.connect(self.on_hint)
        self._show(self.p_loading)
        self.loading_text.setText("Starting…")

    # ------------------------------------------------------------------ pages
    def _build_loading(self):
        self.loading_text = _label("", "lead")
        self.p_loading = _page(None, _centered(Spinner()), self.loading_text, None)
        self.p_loading.setMinimumHeight(200)
        self.stack.addWidget(self.p_loading)

    def _build_login(self):
        title = _label("Log in to Telegram", "h1")
        lead = _label("Use the Telegram app on your phone. No API ID or setup needed.", "lead")

        seg = QFrame()
        seg.setObjectName("seg")
        sl = QHBoxLayout(seg)
        sl.setContentsMargins(3, 3, 3, 3)
        sl.setSpacing(3)
        self.btn_mode_qr = QPushButton("Scan QR code")
        self.btn_mode_phone = QPushButton("Phone number")
        self.mode_group = QButtonGroup(self)
        for b in (self.btn_mode_qr, self.btn_mode_phone):
            b.setObjectName("segBtn")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            self.mode_group.addButton(b)
            sl.addWidget(b)
        self.btn_mode_qr.setChecked(True)

        # QR panel
        self.qr = QrView()
        self.btn_qr_retry = _button("Show QR code", "primary", big=False)
        self.btn_qr_retry.hide()
        qr_hint = _label(QR_STEPS, center=False)
        qr_hint.setTextFormat(Qt.RichText)
        qr_panel = _page(_centered(self.qr), _centered(self.btn_qr_retry), qr_hint, spacing=10)

        # phone panel
        self.country = QComboBox()
        self.country.setObjectName("bigField")
        for name, code in COUNTRIES:
            self.country.addItem(f"{code}  {name}", code)
        self.country.setFixedWidth(178)
        self.country.view().setMinimumWidth(240)
        self.phone = QLineEdit()
        self.phone.setObjectName("bigField")
        self.phone.setPlaceholderText("Phone number")
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.country)
        row.addWidget(self.phone, 1)
        self.btn_send = _button("Send code")
        phone_hint = _label("Telegram sends the code to your Telegram app (or by SMS).", "muted")
        phone_panel = _page(row, phone_hint, 6, self.btn_send, spacing=10)
        self._fill_phone(self.settings.get("phone") or "")

        self.login_stack = Pages()
        self.login_stack.addWidget(qr_panel)
        self.login_stack.addWidget(phone_panel)
        _fit_stack(self.login_stack, qr_panel)

        self.btn_keys = _button("App keys", "link", big=False)
        self.btn_saved = _button("← Use a saved account", "link", big=False)
        self.btn_saved.hide()
        self.saved_menu = QMenu(self)
        self.btn_saved.setMenu(self.saved_menu)
        self.btn_saved.clicked.connect(self._saved_clicked)
        keys_row = QHBoxLayout()
        keys_row.addWidget(self.btn_saved)
        keys_row.addStretch(1)
        keys_row.addWidget(self.btn_keys)

        self.p_login = _page(title, lead, 4, seg, 4, self.login_stack, keys_row, spacing=8)
        self.stack.addWidget(self.p_login)

        self.mode_group.buttonClicked.connect(self._mode_changed)
        self.btn_qr_retry.clicked.connect(self._start_qr)
        self.btn_send.clicked.connect(self._send_code)
        self.phone.returnPressed.connect(self._send_code)
        self.btn_keys.clicked.connect(lambda: self._open_keys(back=True))

    def _build_code(self):
        title = _label("Enter the code", "h1")
        self.code_lead = _label("", "lead")
        self.code_lead.setTextFormat(Qt.RichText)
        self.code = QLineEdit()
        self.code.setObjectName("codeField")
        self.code.setAlignment(Qt.AlignCenter)
        self.code.setMaxLength(8)
        self.code.setPlaceholderText("•••••")
        f = self.code.font()
        f.setLetterSpacing(QFont.AbsoluteSpacing, 8)
        self.code.setFont(f)
        self.btn_code = _button("Continue")
        self.btn_resend = _button("Send a new code", "link", big=False)
        self.btn_change = _button("Change number", "link", big=False)
        links = QHBoxLayout()
        links.addWidget(self.btn_change)
        links.addStretch(1)
        links.addWidget(self.btn_resend)
        self.p_code = _page(title, self.code_lead, 6, self.code, self.btn_code, links, spacing=10)
        self.stack.addWidget(self.p_code)

        self.code.textChanged.connect(self._code_typed)
        self.code.returnPressed.connect(self._submit_code)
        self.btn_code.clicked.connect(self._submit_code)
        self.btn_resend.clicked.connect(self.worker.resend_code)
        self.btn_change.clicked.connect(self._back_to_login)

    def _build_password(self):
        title = _label("Two-step verification", "h1")
        lead = _label("Your account is protected with an extra password. Enter it to finish logging in.", "lead")
        self.hint = _label("", "muted")
        self.password = QLineEdit()
        self.password.setObjectName("bigField")
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText("Your password")
        self.btn_show_pw = QPushButton("Show")
        self.btn_show_pw.setCheckable(True)
        self.btn_show_pw.setFixedWidth(64)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.password, 1)
        row.addWidget(self.btn_show_pw)
        self.btn_pw = _button("Log in")
        back = _button("Start over", "link", big=False)
        self.p_password = _page(title, lead, self.hint, 4, row, self.btn_pw, _centered(back), spacing=10)
        self.stack.addWidget(self.p_password)

        self.btn_show_pw.toggled.connect(
            lambda on: (self.password.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password),
                        self.btn_show_pw.setText("Hide" if on else "Show")))
        self.password.returnPressed.connect(self._submit_password)
        self.btn_pw.clicked.connect(self._submit_password)
        back.clicked.connect(self._back_to_login)

    def _build_keys(self):
        title = _label("App keys", "h1")
        help_lbl = _label(KEYS_HELP, "lead", center=False)
        help_lbl.setTextFormat(Qt.RichText)
        help_lbl.setOpenExternalLinks(True)
        self.api_id = QLineEdit(str(self.settings.get("api_id") or ""))
        self.api_id.setObjectName("bigField")
        self.api_id.setPlaceholderText("App api_id (a number)")
        self.api_hash = QLineEdit(self.settings.get("api_hash") or "")
        self.api_hash.setObjectName("bigField")
        self.api_hash.setEchoMode(QLineEdit.Password)
        self.api_hash.setPlaceholderText("App api_hash (32 characters)")
        self.btn_keys_save = _button("Save and continue")
        self.btn_keys_back = _button("Back", "link", big=False)
        self.p_keys = _page(title, help_lbl, 4, self.api_id, self.api_hash, self.btn_keys_save,
                            _centered(self.btn_keys_back), spacing=10)
        self.stack.addWidget(self.p_keys)
        self.btn_keys_save.clicked.connect(self._save_keys)
        self.btn_keys_back.clicked.connect(self._back_to_login)

    def _build_profile(self):
        self.avatar = QLabel()
        self.avatar.setPixmap(avatar_pixmap(None, "?", 72))
        self.who = _label("", "h1")
        self.who_sub = _label("", "lead")
        pill = _label("● Connected", "okPill", wrap=False)
        pill.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_refresh = _button("Refresh groups", "", big=True)
        self.btn_logout = _button("Log out", "danger", big=True)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self.btn_refresh, 1)
        row.addWidget(self.btn_logout, 1)
        accounts_title = _label("Your accounts", "h2", center=False)
        self.acc_box = QVBoxLayout()
        self.acc_box.setSpacing(6)
        self.btn_add_acc = _button("+ Add account", "", big=False)
        self.btn_add_acc.clicked.connect(self._add_account)
        self.p_profile = _page(_centered(self.avatar), self.who, self.who_sub, _centered(pill), 8, row, 14,
                               accounts_title, self.acc_box, self.btn_add_acc, spacing=8)
        self.stack.addWidget(self.p_profile)
        self.btn_logout.clicked.connect(self._logout)
        self.btn_refresh.clicked.connect(self.worker.load_chats)

    # ------------------------------------------------------------------ helpers
    def _show(self, page, problem=""):
        if page is not self.p_login or self.login_stack.currentIndex() != 0:
            self._stop_qr()
        _fit_stack(self.stack, page)
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))

    def _fill_phone(self, phone):
        phone = phone.strip()
        for i in sorted(range(self.country.count()), key=lambda i: -len(self.country.itemData(i))):
            code = self.country.itemData(i)
            if phone.startswith(code):
                self.country.setCurrentIndex(i)
                self.phone.setText(phone[len(code):])
                return

    def _full_phone(self):
        raw = "".join(ch for ch in self.phone.text() if ch.isdigit() or ch == "+")
        if raw.startswith("+"):
            return raw
        if raw.startswith("00"):
            return "+" + raw[2:]
        return self.country.currentData() + raw.lstrip("0")

    def _start_qr(self):
        self.btn_qr_retry.hide()
        self.qr.set_text("Getting your QR code…")
        self._qr_running = True
        self.problem.hide()
        self.worker.start_qr()

    def _stop_qr(self):
        if self._qr_running:
            self._qr_running = False
            self.worker.cancel_qr()

    def _mode_changed(self, _btn=None):
        qr_mode = self.btn_mode_qr.isChecked()
        _fit_stack(self.login_stack, self.login_stack.widget(0 if qr_mode else 1))
        _fit_stack(self.stack, self.p_login)
        self.problem.hide()
        if qr_mode:
            self._start_qr()
        else:
            self._stop_qr()
            self.phone.setFocus()

    def _send_code(self):
        phone = self._full_phone()
        if len(phone) < 8:
            self._show(self.p_login, "Enter your phone number.")
            self.phone.setFocus()
            return
        self.worker.send_code(phone)

    def _code_typed(self, text):
        digits = "".join(ch for ch in text if ch.isdigit())
        if digits != text:
            self.code.setText(digits)
            return
        if self._code_len and len(digits) == self._code_len and self.state == "need_code":
            self._submit_code()

    def _submit_code(self):
        code = self.code.text().strip()
        if code:
            self.worker.submit_code(code)

    def _submit_password(self):
        pw = self.password.text()
        if pw:
            self.password.clear()
            self.worker.submit_password(pw)

    def _back_to_login(self):
        self._show(self.p_login)
        if self.btn_mode_qr.isChecked():
            self._start_qr()

    def _open_keys(self, back):
        self.btn_keys_back.setVisible(back)
        self._show(self.p_keys)
        self.api_id.setFocus()

    def _save_keys(self):
        api_id, api_hash = self.api_id.text().strip(), self.api_hash.text().strip()
        if not api_id and not api_hash:
            self.settings.set(api_id="", api_hash="")  # fall back to the built-in keys, if any
        elif not api_id.isdigit() or len(api_hash) < 20:
            self._show(self.p_keys, "api_id is a number and api_hash is 32 letters and digits. Copy both again.")
            return
        else:
            self.settings.set(api_id=api_id, api_hash=api_hash)
        if api_credentials(self.settings) is None:
            self._show(self.p_keys, "Enter the app keys to continue.")
            return
        self.worker.keys_changed()

    def _logout(self):
        if QMessageBox.question(self, "Log out", "Log out of Telegram on this computer?") == QMessageBox.Yes:
            self.worker.logout()

    # ------------------------------------------------------------------ worker signals
    def on_auth_state(self, state, problem):
        self.state = state
        if state == "connecting":
            self.loading_text.setText(problem or "Connecting…")
            self._show(self.p_loading)
        elif state == "need_setup":
            self._open_keys(back=False)
            self._show(self.p_keys, problem)
        elif state == "login":
            if self.btn_mode_qr.isChecked():
                _fit_stack(self.login_stack, self.login_stack.widget(0))
                if problem:
                    self._qr_running = False
                    self.qr.set_text("No QR code right now.")
                    self.btn_qr_retry.setText("Try again")
                    self.btn_qr_retry.show()
                    self._show(self.p_login, problem)
                else:
                    self._show(self.p_login)
                    self._start_qr()
            else:
                self._show(self.p_login, problem)
        elif state == "need_code":
            self._show(self.p_code, problem)
            self.code.clear()
            self.code.setFocus()
        elif state == "need_password":
            self._show(self.p_password, problem)
            self.password.setFocus()
        elif state == "authorized":
            self._qr_running = False
            self._show(self.p_profile)

    def on_qr(self, url):
        if self._qr_running:
            self.qr.set_url(url)

    def on_code_sent(self, phone, where, length):
        self._code_len = length
        self._fill_phone(phone)
        self.code_lead.setText(f"{where}<br>Logging in as <b>{phone}</b>")
        self.code.setPlaceholderText("•" * (length or 5))

    def on_hint(self, hint):
        self.hint.setText(f"Password hint: {hint}" if hint else "")
        self.hint.setVisible(bool(hint))

    def on_account(self, info):
        self.who.setText(info["name"])
        sub = " · ".join(x for x in (f"@{info['username']}" if info["username"] else "",
                                     f"+{info['phone']}" if info["phone"] else "") if x)
        self.who_sub.setText(sub)
        self.avatar.setPixmap(avatar_pixmap(info.get("avatar"), info["name"], 72))

    # ------------------------------------------------------------------ accounts
    def _add_account(self):
        self.worker.add_account()

    def on_accounts(self, accounts):
        self.accounts = accounts
        active = self.worker.session
        # list on the profile card
        while self.acc_box.count():
            w = self.acc_box.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        for a in accounts:
            row = QFrame()
            row.setObjectName("accRow")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 6, 10, 6)
            pic = QLabel()
            pic.setPixmap(account_avatar(a, 32))
            name = QLabel(a.get("name") or a.get("phone") or "Account")
            name.setObjectName("h2" if a["session"] == active else "")
            sub = QLabel(" · ".join(x for x in (f"@{a['username']}" if a.get("username") else "", a.get("phone", "")) if x))
            sub.setObjectName("muted")
            txt = QVBoxLayout()
            txt.setSpacing(0)
            txt.addWidget(name)
            txt.addWidget(sub)
            rl.addWidget(pic)
            rl.addSpacing(6)
            rl.addLayout(txt, 1)
            if a["session"] == active:
                tag = _label("Active", "okPill", wrap=False)
                tag.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
                rl.addWidget(tag)
            else:
                btn = _button("Switch", "", big=False)
                btn.clicked.connect(lambda _=False, s=a["session"]: self.worker.switch_account(s))
                rl.addWidget(btn)
            self.acc_box.addWidget(row)
        full = len(accounts) >= MAX_ACCOUNTS
        self.btn_add_acc.setEnabled(not full)
        self.btn_add_acc.setText(f"Up to {MAX_ACCOUNTS} accounts" if full else "+ Add account")
        # login page: while adding an account, a plain "Cancel, back to X"; otherwise (this login
        # expired) a menu of your other saved accounts
        self.saved_menu.clear()
        others = [a for a in accounts if a["session"] != active]
        back = next((a for a in accounts if a["session"] == self.worker._return_to), None)
        if back is not None:
            self.btn_saved.setMenu(None)
            self.btn_saved.setText(f"← Cancel, back to {back.get('name') or back.get('phone')}")
        else:
            for a in others:
                act = self.saved_menu.addAction(account_avatar(a, 24), f"{a.get('name') or a.get('phone')}  {a.get('phone', '')}")
                act.triggered.connect(lambda _=False, s=a["session"]: self.worker.switch_account(s))
            self.btn_saved.setMenu(self.saved_menu)
            self.btn_saved.setText("← Use a saved account")
        self.btn_saved.setVisible(bool(others))

    def _saved_clicked(self):
        if self.btn_saved.menu() is None:
            self.worker.cancel_add_account()

    def try_resume(self):
        self.worker.resume()
