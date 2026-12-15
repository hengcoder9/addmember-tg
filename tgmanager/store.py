"""Settings and per-account daily add counters, stored as JSON in data/."""
import datetime
import json
import threading
import time

from .paths import SETTINGS_FILE, USAGE_FILE

MAX_DAILY = 500   # highest "max per day" the app allows
SAFE_DAILY = 80   # above this, the app warns before adding

DEFAULTS = {
    "api_id": "",
    "api_hash": "",
    "phone": "",
    "accounts": [],             # your logged-in accounts: {session, id, name, username, phone}
    "active_session": "account",  # session file (data/sessions/<name>.session) in use
    "default_country": "+855",  # added to local numbers like 012 345 678 ("" = require +code)
    "delay": 30,              # seconds between adds
    "daily_limit": 40,        # adds + invite links per day, shared by all your accounts
    "max_flood_wait": 900,    # if Telegram asks to wait longer than this, stop the run
    "send_link_on_privacy": False,
    "link_message": "Hi {name}! As agreed, here is the link to join {group}: {link}",
    # Members tab "Send message": a private chat message to people on your list who agreed
    "chat_message": "Hi {name}! Thanks for signing up. Here is the link to our group {group}: {link}",
    "post_message": "Join {group} on Telegram 👉 {link}",   # posted in your own group/channel
    "post_pin": True,
    "post_notify": False,
    "post_delete_days": 0,      # 0 = keep posts; otherwise delete each post after this many days
    "post_time": "09:00",       # last time of day picked for daily posts
    "daily_posts": [],          # every-day posts: {id, account_id, chat_id, chat_title, link, text, time,
                                #                   scheduled_until, delete_days, created}
    "signup_group": "",         # sign-up form helper: group name and "run by" put into the Google Form script
    "signup_from": "",
    "auto_delete": [],          # rules for that: {id, account_id, chat_id, chat_title, link, days, created, last_post}
    # Auto Reply tab. Private messages: reply once per person per cooldown, only while the app is open.
    "auto_reply": {"enabled": False, "keywords": [], "cooldown_hours": 24, "skip_contacts": True,
                   "text": "Hi {name}! Thanks for your message. We'll answer you soon."},
    "auto_reply_seen": {},      # "<your id>:<their id>" -> unix time of the last auto-reply
    # New members of your groups: one welcome per batch of joins, the previous welcome deleted.
    "welcome": {"enabled": False, "chats": [], "delete_previous": True,
                "text": "Welcome {name} to {group}! 👋"},
    "welcome_last": {},
    # Store Posts tab: your bot posts your sale posts to your channel at set times, in turn, while the app is open.
    "store_posts": {"enabled": False, "token": "", "channel": "", "times": ["09:00", "13:00", "19:00"],
                    "posts": [],          # {id, text, photo (path in data/store_photos or "")}
                    "next": 0,            # index of the post to use next
                    "silent": False, "pin": False, "delete_previous": False},
    # what was posted: times done (never post twice) and the bot's last post (for "delete previous")
    "store_posts_state": {"posted_slots": [], "last_posted": {"chat": "", "bot": "", "ids": []}},         # chat id -> id of the last welcome message (deleted when the next is posted)
}


def section(settings, key):
    """A dict setting merged over its defaults (a copy: change it, then settings.set(key=...))."""
    value = settings.get(key)
    return {**DEFAULTS[key], **(value if isinstance(value, dict) else {})}


def _read(path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))  # tolerate a BOM from hand edits
    except (OSError, ValueError):
        return fallback


def _write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    for attempt in range(5):  # antivirus / backup tools can hold the file for a moment
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.1 * (attempt + 1))


class Settings:
    def __init__(self):
        self._lock = threading.Lock()   # the window and the Telegram thread both save settings
        self.data = dict(DEFAULTS)
        saved = _read(SETTINGS_FILE, {})
        if isinstance(saved, dict):
            self.data.update({k: v for k, v in saved.items() if k in DEFAULTS})

    def get(self, key):
        return self.data.get(key, DEFAULTS.get(key))

    def set(self, **values):
        with self._lock:
            self.data.update(values)
            _write(SETTINGS_FILE, self.data)


class DailyUsage:
    """Counts successful adds per account per calendar day (local time)."""

    def __init__(self):
        self._lock = threading.Lock()
        data = _read(USAGE_FILE, {})
        self._data = data if isinstance(data, dict) else {}

    @staticmethod
    def _today():
        return datetime.date.today().isoformat()

    def today(self, account):
        with self._lock:
            return int(self._data.get(str(account), {}).get(self._today(), 0))

    def today_total(self):
        """Adds + links today across every account on this computer (the daily cap is shared)."""
        with self._lock:
            day = self._today()
            return sum(int(v.get(day, 0)) for v in self._data.values() if isinstance(v, dict))

    def add(self, account, n=1):
        with self._lock:
            acc = self._data.setdefault(str(account), {})
            today = self._today()
            # keep only the last 14 days
            for day in sorted(acc)[:-13]:
                if day != today:
                    acc.pop(day, None)
            acc[today] = int(acc.get(today, 0)) + n
            try:
                _write(USAGE_FILE, self._data)
            except OSError:
                pass  # keep counting in memory; the next add writes the file again
            return acc[today]
