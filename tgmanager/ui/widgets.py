"""Small shared widgets and helpers."""
import html

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QComboBox, QFrame, QLabel, QVBoxLayout

from .theme import LOG_COLORS

# (name, calling code) for phone-number pickers; Cambodia first
COUNTRIES = [
    ("Cambodia", "+855"), ("Thailand", "+66"), ("Vietnam", "+84"), ("Laos", "+856"), ("Myanmar", "+95"),
    ("Malaysia", "+60"), ("Singapore", "+65"), ("Indonesia", "+62"), ("Philippines", "+63"), ("China", "+86"),
    ("Hong Kong", "+852"), ("Taiwan", "+886"), ("Japan", "+81"), ("South Korea", "+82"), ("India", "+91"),
    ("Bangladesh", "+880"), ("Pakistan", "+92"), ("UAE", "+971"), ("Saudi Arabia", "+966"), ("Turkey", "+90"),
    ("Russia", "+7"), ("Ukraine", "+380"), ("United Kingdom", "+44"), ("France", "+33"), ("Germany", "+49"),
    ("Italy", "+39"), ("Spain", "+34"), ("Netherlands", "+31"), ("United States / Canada", "+1"),
    ("Brazil", "+55"), ("Mexico", "+52"), ("Australia", "+61"), ("New Zealand", "+64"), ("Nigeria", "+234"),
    ("Egypt", "+20"), ("South Africa", "+27"),
]

_AVATAR_COLORS = ["#e57373", "#f06292", "#ba68c8", "#7986cb", "#4fc3f7", "#4db6ac", "#81c784", "#ffb74d", "#a1887f"]


def avatar_pixmap(data, text, size=34):
    """Round avatar from image bytes, or coloured initials when there is no photo."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addEllipse(0, 0, size, size)
    p.setClipPath(path)
    img = QPixmap()
    if data and img.loadFromData(bytes(data)):
        img = img.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        p.drawPixmap((size - img.width()) // 2, (size - img.height()) // 2, img)
    else:
        text = (text or "?").strip()
        color = _AVATAR_COLORS[sum(map(ord, text)) % len(_AVATAR_COLORS)] if text else "#64748b"
        p.fillRect(0, 0, size, size, QColor(color))
        p.setPen(QColor("white"))
        f = QFont("Segoe UI", max(7, size // 3))
        f.setBold(True)
        p.setFont(f)
        initials = "".join(w[0] for w in text.split()[:2]).upper() or "?"
        p.drawText(pm.rect(), Qt.AlignCenter, initials)
    p.end()
    return pm


def account_avatar(account, size=32):
    """Avatar of a saved account (photo cached at login in data/sessions/<session>.jpg)."""
    from ..paths import SESSIONS_DIR
    data = None
    try:
        data = (SESSIONS_DIR / f"{account['session']}.jpg").read_bytes()
    except (OSError, KeyError):
        pass
    return avatar_pixmap(data, account.get("name") or account.get("phone") or "?", size)


class Counter(QFrame):
    """Outlined number box like the counters in the reference app."""

    def __init__(self, title, value="0"):
        super().__init__()
        self.setObjectName("counter")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 5, 12, 5)
        lay.setSpacing(0)
        self.value = QLabel(value)
        self.value.setObjectName("counterValue")
        self.value.setAlignment(Qt.AlignCenter)
        t = QLabel(title)
        t.setObjectName("counterTitle")
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.value)
        lay.addWidget(t)

    def set(self, value, color=None):
        self.value.setText(str(value))
        if color:
            self.value.setStyleSheet(f"color: {color};")


class ChatCombo(QComboBox):
    """Group/channel picker that keeps the selection when the list is refreshed."""

    NOT_LOGGED_IN = "Log in to see your groups"

    def __init__(self, predicate, empty_text="No groups where you're an admin allowed to invite users"):
        super().__init__()
        self.predicate = predicate
        self.empty_text = empty_text   # shown when you're logged in but no group fits this tab
        self.setMinimumWidth(260)
        self.setPlaceholderText(self.NOT_LOGGED_IN)

    def fill(self, chats, logged_in=True):
        current = self.currentData()
        self.setPlaceholderText(self.empty_text if logged_in else self.NOT_LOGGED_IN)
        self.setToolTip("" if not logged_in or any(map(self.predicate, chats)) else
                        "Your account isn't an admin with the “Invite users” right in any group or channel. "
                        "Ask the owner to make you an admin with that right, or create your own group, "
                        "then press Refresh groups on the Account tab.")
        self.blockSignals(True)
        self.clear()
        for c in chats:
            if self.predicate(c):
                extra = f" · {c['members']:,} members" if c.get("members") else ""
                self.addItem(f"{c['title']}  ({c['kind']}{extra})", c["id"])
        idx = self.findData(current) if current is not None else -1
        self.setCurrentIndex(idx if idx >= 0 else (0 if self.count() else -1))
        self.blockSignals(False)
        self.currentIndexChanged.emit(self.currentIndex())


def log_html(text, level):
    color = LOG_COLORS.get(level, LOG_COLORS["info"])
    body = html.escape(text).replace("\n", "<br>").replace("  ", "&nbsp;&nbsp;")
    return f'<span style="color:{color}">{body}</span>'
