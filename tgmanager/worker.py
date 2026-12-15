"""Telegram side of the app.

All Telethon work runs on one asyncio loop in a background thread. The UI calls the
public methods (they return immediately) and listens to the Qt signals below.

What this worker does NOT do, on purpose: scrape members of other groups, rotate
several accounts, or pick people by online status. It works with one account and
with a list of people who agreed to join.
"""
import asyncio
import collections
import datetime
import html
import random
import re
import threading
import time

from PySide6.QtCore import QObject, Signal
from telethon import TelegramClient, errors, events, functions, types, utils

from .appkeys import api_credentials
from .paths import SESSIONS_DIR
from .store import section

MAX_ACCOUNTS = 3       # like Telegram Desktop: a few of your own accounts, one active at a time
LEGACY_SESSION = "account"

# Auto Reply tab
AUTO_REPLY_PER_HOUR = 30        # at most this many private auto-replies an hour, whatever comes in
AUTO_REPLY_DELAY = (2.0, 6.0)   # wait a few seconds before replying, like a person would
AUTO_REPLY_KEEP_DAYS = 30       # forget who got a reply after this long
TELEGRAM_SERVICE_ID = 777000    # login codes and notices from Telegram itself: never reply
WELCOME_BATCH_SECONDS = 10      # people who join within this time get one welcome together
WELCOME_MAX_NAMES = 10          # name at most this many in one welcome ("… and 5 others")

# Telegram error code -> (row status, explanation, stop the whole run?)
# Errors about the account or group (stop=True) leave the person Ready, so they are tried next run.
ADD_ERRORS = {
    "PEER_FLOOD": ("Ready", "Not tried: Telegram has limited adding on this account (PEER_FLOOD). Stop for today.", True),
    "USER_PRIVACY_RESTRICTED": ("Privacy", "Their privacy settings don't allow being added", False),
    "USER_NOT_MUTUAL_CONTACT": ("Skipped", "Not a mutual contact (or recently left the group)", False),
    "USER_ALREADY_PARTICIPANT": ("Already member", "", False),
    "USER_CHANNELS_TOO_MUCH": ("Skipped", "This person is in too many groups", False),
    "USER_KICKED": ("Skipped", "This person was removed from the group", False),
    "USER_BANNED_IN_CHANNEL": ("Skipped", "This person is banned from the group", False),
    "USER_BLOCKED": ("Skipped", "This person has blocked you", False),
    "USER_BOT": ("Skipped", "Bots can only be added as admins", False),
    "BOT_GROUPS_BLOCKED": ("Skipped", "This bot can't be added to groups", False),
    "INPUT_USER_DEACTIVATED": ("Skipped", "Account deleted", False),
    "USER_ID_INVALID": ("Skipped", "Account not valid", False),
    "CHAT_MEMBER_ADD_FAILED": ("Failed", "Telegram refused this add", False),
    "USERS_TOO_MUCH": ("Ready", "Not tried: the group is full", True),
    "CHAT_ADMIN_REQUIRED": ("Ready", "Not tried: you need admin rights to add people here", True),
    "CHAT_WRITE_FORBIDDEN": ("Ready", "Not tried: you can't add people to this group", True),
    "CHANNEL_PRIVATE": ("Ready", "Not tried: you are no longer in this group", True),
    "CHAT_INVITE_PERMISSION_REQUIRED": ("Ready", "Not tried: you don't have the permission to invite here", True),
}


# Telethon builds known errors as their own class (PeerFloodError, ...) whose .message is only the base name
# ("BAD_REQUEST", "FORBIDDEN"), so the Telegram code has to come from the class.
_CODE_BY_CLASS = {cls: code for code, cls in errors.rpcerrorlist.rpc_errors_dict.items()}


def _rpc_code(e):
    """The Telegram error code of an RPCError, e.g. "PEER_FLOOD"."""
    return (_CODE_BY_CLASS.get(type(e)) or e.message or "").upper()


def _utf16_len(text):
    return len(text.encode("utf-16-le")) // 2   # Telegram counts message length in UTF-16 units


# Telegram error code when sending a chat message -> (outcome, note for the row, stop the whole run?)
# Errors about your account stop the run; the person is left un-messaged so a later run can try again.
MESSAGE_ERRORS = {
    "PEER_FLOOD": ("not_tried", "Not messaged: Telegram has limited messages from this account (PEER_FLOOD). "
                                "Stop for today.", True),
    "USER_BANNED_IN_CHANNEL": ("not_tried", "Not messaged: Telegram has restricted this account from messaging "
                                            "people it doesn't know.", True),
    "USER_IS_BLOCKED": ("skipped", "Not messaged: this person blocked you", False),
    "YOU_BLOCKED_USER": ("skipped", "Not messaged: you blocked this person", False),
    "USER_PRIVACY_RESTRICTED": ("skipped", "Not messaged: their privacy settings don't allow it", False),
    "PRIVACY_PREMIUM_REQUIRED": ("skipped", "Not messaged: they accept messages only from contacts or Premium users",
                                 False),
    "INPUT_USER_DEACTIVATED": ("skipped", "Not messaged: account deleted", False),
    "USER_ID_INVALID": ("skipped", "Not messaged: account not valid", False),
    "PEER_ID_INVALID": ("skipped", "Not messaged: account not valid", False),
    "CHAT_WRITE_FORBIDDEN": ("skipped", "Not messaged: you can't write to this person", False),
    "MESSAGE_TOO_LONG": ("not_tried", "Not messaged: the message is too long (max 4096 characters)", True),
    "MESSAGE_EMPTY": ("not_tried", "Not messaged: the message is empty", True),
}


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _fmt_date(d):
    if not d:
        return ""
    return d.astimezone().strftime("%Y-%m-%d %H:%M")


def _display_name(user):
    name = " ".join(x for x in (getattr(user, "first_name", None), getattr(user, "last_name", None)) if x)
    return name or getattr(user, "username", None) or str(getattr(user, "id", ""))


REF_PREFIX = "Ref: "                       # title prefix that marks a referral link
REF_NAME_MAX = 32 - len(REF_PREFIX)        # Telegram allows 32 characters in a link title


def _invite_row(inv):
    expired = bool(inv.expire_date and inv.expire_date < datetime.datetime.now(datetime.timezone.utc))
    return {
        "link": inv.link, "title": inv.title or ("Primary link" if inv.permanent else ""),
        "joined": inv.usage or 0, "pending": inv.requested or 0,
        "limit": inv.usage_limit or 0, "approval": bool(inv.request_needed),
        "expires": _fmt_date(inv.expire_date) or "Never",
        "state": "Revoked" if inv.revoked else ("Expired" if expired else "Active"),
        "permanent": bool(inv.permanent), "created": _fmt_date(inv.date),
    }


DAILY_AHEAD_DAYS = 7   # daily posts: keep this many days scheduled in Telegram (it sends them even if the app is off)


def daily_times(hhmm, after, until):
    """Every day at hhmm (local time on this computer) strictly after `after` and up to `until` (aware datetimes)."""
    hour, minute = (int(x) for x in hhmm.split(":"))
    local = after.astimezone()
    t = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    out = []
    while t <= until:
        if t > after:
            out.append(t)
        t = (t + datetime.timedelta(days=1)).replace(hour=hour, minute=minute)
    return out


def _member_row(user):
    """One person in your own group, from iter_participants (which sets user.participant)."""
    p = getattr(user, "participant", None)
    if isinstance(p, (types.ChannelParticipantCreator, types.ChatParticipantCreator)):
        role = "Owner"
    elif isinstance(p, (types.ChannelParticipantAdmin, types.ChatParticipantAdmin)):
        role = "Admin"
    elif isinstance(p, types.ChannelParticipantBanned):
        role = "Restricted"
    else:
        role = "Member"
    if user.bot:
        role = "Bot" if role == "Member" else f"{role} (bot)"
    username = user.username or next((u.username for u in (getattr(user, "usernames", None) or []) if u.active), "")
    return {
        "user_id": user.id, "name": "Deleted account" if user.deleted else _display_name(user),
        "username": username or "", "role": role, "joined": _fmt_date(getattr(p, "date", None)),
        "deleted": bool(user.deleted), "bot": bool(user.bot),
    }


def _session_file(name):
    return SESSIONS_DIR / f"{name}.session"


def _avatar_file(name):
    return SESSIONS_DIR / f"{name}.jpg"


def _remove_session_files(name):
    for f in (_session_file(name), SESSIONS_DIR / f"{name}.session-journal", _avatar_file(name)):
        try:
            f.unlink()
        except OSError:
            pass


def _adopt_legacy_session(phone):
    """Older versions named the session after the phone number; reuse it so nobody has to log in again."""
    digits = re.sub(r"[^\d]", "", phone or "")
    old = SESSIONS_DIR / f"{digits}.session"
    target = _session_file(LEGACY_SESSION)
    if digits and old.exists() and not target.exists():
        try:
            old.replace(target)
        except OSError:
            pass


_INVITE_RE = re.compile(r"^(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/(?:\+|joinchat/)([\w-]+)", re.I)
_TG_JOIN_RE = re.compile(r"^tg://join\?invite=([\w-]+)", re.I)
_TME = r"^(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/"
_PRIVATE_POST_RE = re.compile(_TME + r"c/(\d+)(?:[/?#].*)?$", re.I)          # t.me/c/<channel id>/<msg>
_BOOST_RE = re.compile(_TME + r"boost/([A-Za-z]\w{3,31})(?:[/?#].*)?$", re.I)  # t.me/boost/<name>
_PUBLIC_RE = re.compile(_TME + r"(?:s/)?([A-Za-z]\w{3,31})(?:[/?#].*)?$", re.I)
_SUBDOMAIN_RE = re.compile(r"^(?:https?://)?([A-Za-z]\w{3,31})\.t\.me/?$", re.I)  # name.t.me
_TG_RESOLVE_RE = re.compile(r"^tg://resolve\?(?:.*&)?domain=([A-Za-z]\w{3,31})", re.I)
_AT_RE = re.compile(r"^@([A-Za-z]\w{3,31})$")
# t.me paths that are Telegram features, not usernames
_RESERVED = {"joinchat", "addlist", "share", "proxy", "socks", "boost", "addstickers", "addemoji", "addtheme",
             "setlanguage", "bg", "giftcode", "invoice", "login", "confirmphone", "iv", "contact", "m", "c"}


def parse_chat_link(text):
    """("invite", hash) for t.me/+… links, ("username", name) for public links/@names,
    ("channel_id", -100…) for t.me/c/<id>/… message links, else (None, None).
    Plain words without @ are not looked up (a group title would waste Telegram's lookup limit)."""
    t = (text or "").strip()
    m = _PRIVATE_POST_RE.match(t)
    if m:
        return "channel_id", utils.get_peer_id(types.PeerChannel(int(m.group(1))))  # -(10**12 + id)
    for rx, kind in ((_INVITE_RE, "invite"), (_TG_JOIN_RE, "invite"), (_BOOST_RE, "username"),
                     (_PUBLIC_RE, "username"), (_SUBDOMAIN_RE, "username"), (_TG_RESOLVE_RE, "username"),
                     (_AT_RE, "username")):
        m = rx.match(t)
        if m:
            if kind == "username" and m.group(1).lower() in _RESERVED:
                return None, None
            return kind, m.group(1)
    return None, None


def _human_wait(seconds):
    seconds = int(seconds or 0)
    if seconds < 90:
        return f"{seconds} seconds"
    minutes = round(seconds / 60)
    if minutes < 90:
        return f"{minutes} minutes"
    return f"about {round(minutes / 60)} hours"


class LookupLimited(Exception):
    """Telegram is throttling phone-number lookups (contacts.importContacts retry_contacts)."""


class Worker(QObject):
    log = Signal(str, str)               # text, level: info | ok | warn | err | step
    auth_state = Signal(str, str)        # connecting | need_setup | login | need_code | need_password | authorized, problem
    qr_code = Signal(str)                # tg://login URL to show as a QR code
    code_sent = Signal(str, str, int)    # phone, where the code went, code length (0 = unknown)
    password_hint = Signal(str)          # two-step verification hint
    account = Signal(dict)               # logged-in account info
    chats = Signal(list)                 # groups/channels you can manage
    target_resolved = Signal(int, object, str)  # lookup token, chat id from a pasted link (None = no), message
    row_update = Signal(int, dict)       # row index, changed fields
    progress = Signal(dict)              # counters for the running job
    job_state = Signal(str, str)         # job kind (check|add), state (running|paused|stopped|finished)
    join_requests = Signal(object, object)  # chat id, rows (None = failed to load)
    invite_links = Signal(object, object)   # chat id, rows (None = failed to load)
    referrals = Signal(object, object)   # chat id, referral link rows (None = failed to load)
    contacts = Signal(object)            # your saved Telegram contacts (None = failed to load)
    accounts_changed = Signal(list)      # saved accounts [{session, id, name, username, phone}], active session
    importers = Signal(str, object)      # link, people who joined with it (None = failed to load)
    notice = Signal(str, str)            # title, text (shown as a message box)
    posted = Signal(bool, str)           # posting an invite link to your group: ok, what happened
    cleanup_done = Signal(list, int)     # auto-delete: ids of rules that are finished, posts deleted this pass
    daily_done = Signal(dict, int, str)  # daily posts: {rule id: scheduled_until ISO}, posts scheduled, problem
    group_members = Signal(object, object)  # chat id, {"rows": [...], "total": n} (None = failed to load)
    members_hidden = Signal(object, object, str)  # chat id, "Hide members" now on/off (None = not changed), problem

    def __init__(self, settings, usage):
        super().__init__()
        self.settings = settings
        self.usage = usage
        self.client = None
        self.me = None
        self._phone = None
        self._code_hash = None
        self._qr_future = None
        self.session = settings.get("active_session") or LEGACY_SESSION   # session file in use
        self._client_session = None   # session the current client was opened with
        self._return_to = None        # account to go back to if adding another one is cancelled
        self._chats = {}          # peer id -> entity
        self.chat_list = []       # the same chats as dicts (what the chats signal sent)
        self._people = {}         # row index -> resolved User
        self._contacts = {}       # user id -> User, from your own contact list
        self._req_users = {}      # chat id -> {user id: User}
        self._link_cache = {}     # chat id -> invite link used for privacy fallback
        self._job = None
        self._stop = False
        self._paused = False
        self._reply_times = collections.deque()   # when recent auto-replies went out (hourly cap)
        self._reply_capped = False                # the "hourly cap reached" note was logged
        self._welcome_pending = {}                # chat id -> users waiting for the next welcome
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, name="telegram", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------------ plumbing
    def _run_loop(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def _submit(self, coro, quiet=False):
        """Run a coroutine on the Telegram loop. quiet=True: errors go to the log only, no pop-up."""
        return asyncio.run_coroutine_threadsafe(self._guard(coro, quiet), self.loop)

    async def _guard(self, coro, quiet=False):
        try:
            return await coro
        except errors.FloodWaitError as e:
            self.log.emit(f"Telegram asks to wait {e.seconds} seconds before trying this again.", "warn")
            if not quiet:
                self.notice.emit("Please wait", f"Telegram asks you to wait {e.seconds} seconds before trying this again.")
        except errors.RPCError as e:
            self.log.emit(f"Telegram error: {e.message or e}", "err")
            if not quiet:
                self.notice.emit("Telegram error", str(e))
        except Exception as e:  # keep the loop alive whatever happens
            self.log.emit(f"{type(e).__name__}: {e}", "err")
            if not quiet:
                self.notice.emit("Error", f"{type(e).__name__}: {e}")

    def _authorized(self, quiet=False):
        if self.client is None or self.me is None:
            if not quiet:
                self.notice.emit("Not logged in", "Log in on the Account tab first.")
            return False
        return True

    async def _sleep(self, seconds):
        """Interruptible sleep. Returns False if the job was stopped meanwhile."""
        end = self.loop.time() + seconds
        while self.loop.time() < end:
            if self._stop:
                return False
            await asyncio.sleep(min(0.5, end - self.loop.time()))
        return not self._stop

    async def _wait_if_paused(self):
        while self._paused and not self._stop:
            await asyncio.sleep(0.3)
        return not self._stop

    def shutdown(self):
        async def _close():
            self._stop = True
            if self._qr_future is not None:
                self._qr_future.cancel()
            if self.client is not None:
                await self.client.disconnect()
        try:
            asyncio.run_coroutine_threadsafe(_close(), self.loop).result(timeout=5)
        except Exception:
            pass
        self.loop.call_soon_threadsafe(self.loop.stop)

    # ------------------------------------------------------------------ account
    # auth_state: connecting | need_setup | login | need_code | need_password | authorized.
    # The message is empty, or a problem to show the user.
    def resume(self):
        """Log back in silently if this computer already has a session."""
        self._submit(self._resume())

    def start_qr(self):
        self.cancel_qr()
        self._qr_future = self._submit(self._qr_login())

    def cancel_qr(self):
        fut, self._qr_future = self._qr_future, None
        if fut is not None and not fut.done():
            fut.cancel()

    def send_code(self, phone):
        self.cancel_qr()
        self._submit(self._send_code(phone))

    def resend_code(self):
        if self._phone:
            self._submit(self._send_code(self._phone, resend=True))

    def submit_code(self, code):
        self._submit(self._submit_code(code))

    def submit_password(self, password):
        self._submit(self._submit_password(password))

    # --- several accounts (yours), one active at a time
    def accounts(self):
        return [a for a in (self.settings.get("accounts") or []) if isinstance(a, dict) and a.get("session")]

    def switch_account(self, session):
        if self._job:
            self.notice.emit("Job running", "Stop the running job before switching accounts.")
            return
        if session == self.session and self.me is not None:
            return
        self.cancel_qr()
        self._submit(self._switch(session))

    def add_account(self):
        if self._job:
            self.notice.emit("Job running", "Stop the running job before adding an account.")
            return
        if len(self.accounts()) >= MAX_ACCOUNTS:
            self.notice.emit("Account limit", f"You can keep up to {MAX_ACCOUNTS} accounts. Log out of one first.")
            return
        self.cancel_qr()
        self._submit(self._add_account())

    def cancel_add_account(self):
        if self._return_to:
            self.switch_account(self._return_to)

    async def _reset_connection(self):
        """Disconnect and forget everything that belongs to the current account."""
        self._stop = True
        if self.client is not None:
            try:
                await self.client.disconnect()
            except Exception:
                pass
        self.client = None
        self._client_session = None
        self.me = None
        self._phone = self._code_hash = None
        self._chats = {}
        self.chat_list = []
        self._people.clear()
        self._contacts = {}
        self._link_cache.clear()
        self._req_users.clear()
        self.chats.emit([])
        self._stop = False

    async def _switch(self, session):
        await self._reset_connection()
        self._return_to = None
        self.session = session
        self.settings.set(active_session=session)
        self._emit_accounts()
        await self._resume()

    async def _add_account(self):
        known = {a["session"] for a in self.accounts()}
        self._return_to = self.session if (self.me is not None and self.session in known) else self._return_to
        await self._reset_connection()
        n = 1
        while f"acc{n}" in known or _session_file(f"acc{n}").exists():
            n += 1
        self.session = f"acc{n}"   # becomes active (and saved) once the login succeeds
        self._emit_accounts()
        self.auth_state.emit("login", "")

    def _emit_accounts(self):
        self.accounts_changed.emit(self.accounts())

    def _remember_account(self, avatar):
        """Save the logged-in account in the account list (one entry per Telegram user)."""
        me = self.me
        accounts = []
        for a in self.accounts():
            if a.get("id") == me.id and a["session"] != self.session:
                _remove_session_files(a["session"])   # same person logged in twice: keep the new login
                continue
            if a["session"] != self.session:
                accounts.append(a)
        entry = {"session": self.session, "id": me.id, "name": _display_name(me),
                 "username": me.username or "", "phone": f"+{me.phone}" if me.phone else ""}
        old_index = next((i for i, a in enumerate(self.accounts()) if a["session"] == self.session), None)
        accounts.insert(old_index if old_index is not None else len(accounts), entry)
        self.settings.set(accounts=accounts, active_session=self.session)
        self._return_to = None
        if avatar:
            try:
                _avatar_file(self.session).write_bytes(avatar)
            except OSError:
                pass
        else:
            try:
                _avatar_file(self.session).unlink()
            except OSError:
                pass
        self._emit_accounts()

    def keys_changed(self):
        """App keys were edited: drop the client so the next login uses the new ones."""
        self.cancel_qr()
        self._submit(self._drop_client())

    def logout(self):
        self.cancel_qr()
        self._submit(self._logout())

    async def _drop_client(self):
        if self.client is not None:
            await self.client.disconnect()
        self.client = None
        self.me = None
        self._chats = {}
        self.chat_list = []
        self._people.clear()
        self._link_cache.clear()
        self._req_users.clear()
        self.chats.emit([])
        self.auth_state.emit("login", "")

    async def _ensure_client(self):
        """Create and connect the client. False (and need_setup emitted) when there are no app keys."""
        creds = api_credentials(self.settings)
        if creds is None:
            self.auth_state.emit("need_setup", "")
            return False
        api_id, api_hash = creds
        if self.client is not None and (self.client.api_id != api_id or self.client.api_hash != api_hash
                                        or self._client_session != self.session):
            await self.client.disconnect()
            self.client = None
        if self.client is None:
            if self.session == LEGACY_SESSION:
                _adopt_legacy_session(self.settings.get("phone"))
            self._client_session = self.session
            self.client = TelegramClient(
                str(SESSIONS_DIR / self.session), api_id, api_hash,
                device_model="TG Member Manager", system_version="Windows", app_version="1.1",
                flood_sleep_threshold=0,  # every FLOOD_WAIT reaches our own logged, cancellable wait
            )
            # Auto Reply tab: both handlers read their settings on every event, so changes apply at once
            self.client.add_event_handler(self._on_private_message, events.NewMessage(incoming=True))
            self.client.add_event_handler(self._on_chat_action, events.ChatAction())
        if not self.client.is_connected():
            await self.client.connect()
        return True

    async def _auth_errors(self, coro, state="login"):
        """Run a login step; turn the usual failures into a friendly message. True on success."""
        try:
            await coro
            return True
        except errors.ApiIdInvalidError:
            self.auth_state.emit("need_setup", "Telegram didn't accept these app keys. Copy them again from my.telegram.org.")
        except errors.PhoneNumberInvalidError:
            self.auth_state.emit("login", "That phone number isn't valid. Check the country code and number.")
        except errors.PhoneNumberBannedError:
            self.auth_state.emit("login", "Telegram has banned this phone number.")
        except errors.PhoneNumberUnoccupiedError:
            self.auth_state.emit("login", "No Telegram account uses this number. Create one in the Telegram app first.")
        except (errors.FloodWaitError, errors.PhoneNumberFloodError) as e:
            wait = getattr(e, "seconds", 0)
            self.auth_state.emit(state, f"Too many tries. Telegram asks you to wait {_human_wait(wait)}." if wait
                                 else "Too many tries. Wait a while and try again.")
        except (OSError, ConnectionError) as e:
            self.auth_state.emit(state, f"Can't reach Telegram. Check your internet connection. ({e})")
        except errors.SessionPasswordNeededError:
            raise
        except Exception as e:  # never leave the Account tab stuck on "Connecting…"
            self.log.emit(f"Login problem: {type(e).__name__}: {e}", "err")
            self.auth_state.emit(state, f"Login failed: {getattr(e, 'message', None) or e}")
        return False

    async def _resume(self):
        if api_credentials(self.settings) is None:
            self.auth_state.emit("need_setup", "")
            return
        if self.session == LEGACY_SESSION:
            _adopt_legacy_session(self.settings.get("phone"))
        self._emit_accounts()
        if not _session_file(self.session).exists():
            self.auth_state.emit("login", "")
            return
        self.auth_state.emit("connecting", "Logging you back in…")
        authorized = []

        async def check():
            if await self._ensure_client():
                authorized.append(await self.client.is_user_authorized())
        if not await self._auth_errors(check()) or not authorized:
            return
        if authorized[0]:
            await self._after_login_safe()
        else:
            self.auth_state.emit("login", "")

    async def _qr_login(self):
        state = {}

        async def run():
            if not await self._ensure_client():
                state["stop"] = True
                return
            if await self.client.is_user_authorized():
                return
            qr = await self.client.qr_login()
            while True:
                self.qr_code.emit(qr.url)
                left = (qr.expires - datetime.datetime.now(datetime.timezone.utc)).total_seconds()
                try:
                    await qr.wait(timeout=max(5.0, left))
                    return
                except asyncio.TimeoutError:
                    await qr.recreate()   # codes last about 30 s; show a fresh one
        try:
            if not await self._auth_errors(run()) or state.get("stop"):
                return
        except errors.SessionPasswordNeededError:
            await self._password_needed()
            return
        await self._after_login_safe()

    async def _send_code(self, phone, resend=False):
        self.auth_state.emit("connecting", "Sending a new code…" if resend else "Sending your login code…")
        sent = []

        async def run():
            if not await self._ensure_client():
                return
            if await self.client.is_user_authorized():
                sent.append(None)
                return
            sent.append(await self.client.send_code_request(phone))
        if not await self._auth_errors(run(), "need_code" if resend else "login") or not sent:
            return
        if sent[0] is None:
            await self._after_login_safe()
            return
        result = sent[0]
        self._phone = phone
        self._code_hash = result.phone_code_hash
        self.settings.set(phone=phone)
        kind = type(result.type).__name__
        if kind == "SentCodeTypeApp":
            where = "Telegram sent the code to your Telegram app (look for a message from “Telegram”)."
        elif kind == "SentCodeTypeSms":
            where = "Telegram sent the code by SMS."
        elif kind in ("SentCodeTypeCall", "SentCodeTypeFlashCall", "SentCodeTypeMissedCall"):
            where = "Telegram is calling you with the code."
        else:
            where = "Telegram sent you a login code."
        self.code_sent.emit(phone, where, int(getattr(result.type, "length", 0) or 0))
        self.auth_state.emit("need_code", "")

    async def _submit_code(self, code):
        if self.client is None or not self._code_hash:
            self.auth_state.emit("login", "Ask for a code first.")
            return
        self.auth_state.emit("connecting", "Checking the code…")
        try:
            await self.client.sign_in(phone=self._phone, code=code.strip(), phone_code_hash=self._code_hash)
        except errors.SessionPasswordNeededError:
            await self._password_needed()
            return
        except errors.PhoneCodeInvalidError:
            self.auth_state.emit("need_code", "That code is wrong. Try again.")
            return
        except errors.PhoneCodeExpiredError:
            self.auth_state.emit("need_code", "That code expired. Press “Send a new code”.")
            return
        except errors.PhoneNumberUnoccupiedError:
            self.auth_state.emit("login", "No Telegram account uses this number. Create one in the Telegram app first.")
            return
        except errors.FloodWaitError as e:
            self.auth_state.emit("need_code", f"Too many tries. Telegram asks you to wait {_human_wait(e.seconds)}.")
            return
        except (OSError, ConnectionError) as e:
            self.auth_state.emit("need_code", f"Can't reach Telegram. Check your internet connection. ({e})")
            return
        except Exception as e:
            self.log.emit(f"Login problem: {type(e).__name__}: {e}", "err")
            self.auth_state.emit("need_code", f"Login failed: {getattr(e, 'message', None) or e}")
            return
        await self._after_login_safe("need_code")

    async def _password_needed(self, problem=""):
        hint = ""
        try:
            pw = await self.client(functions.account.GetPasswordRequest())
            hint = pw.hint or ""
        except Exception:
            pass
        self.password_hint.emit(hint)
        self.auth_state.emit("need_password", problem)

    async def _submit_password(self, password):
        if self.client is None:
            self.auth_state.emit("login", "Start the login again.")
            return
        self.auth_state.emit("connecting", "Checking your password…")
        try:
            await self.client.sign_in(password=password)
        except errors.PasswordHashInvalidError:
            self.auth_state.emit("need_password", "Wrong password. Try again.")
            return
        except errors.FloodWaitError as e:
            self.auth_state.emit("need_password", f"Too many tries. Telegram asks you to wait {_human_wait(e.seconds)}.")
            return
        except (OSError, ConnectionError) as e:
            self.auth_state.emit("need_password", f"Can't reach Telegram. Check your internet connection. ({e})")
            return
        except Exception as e:
            self.log.emit(f"Login problem: {type(e).__name__}: {e}", "err")
            self.auth_state.emit("need_password", f"Login failed: {getattr(e, 'message', None) or e}")
            return
        await self._after_login_safe("need_password")

    async def _after_login_safe(self, state="login"):
        """_after_login, but a failure returns the Account tab to `state` instead of leaving it stuck."""
        try:
            await self._after_login()
        except Exception as e:
            self.me = None
            self.log.emit(f"Login problem: {type(e).__name__}: {e}", "err")
            self.auth_state.emit("login", f"Loading your account failed: {getattr(e, 'message', None) or e}")

    async def _after_login(self):
        self.me = await self.client.get_me()
        self._code_hash = None
        avatar = None
        try:
            avatar = await self.client.download_profile_photo(self.me, file=bytes, download_big=False)
        except Exception:
            pass
        self._remember_account(avatar)
        self.account.emit({
            "id": self.me.id, "name": _display_name(self.me), "username": self.me.username or "",
            "phone": self.me.phone or "", "avatar": avatar, "session": self.session,
        })
        self.auth_state.emit("authorized", "")
        self.log.emit(f"Logged in as {_display_name(self.me)}", "ok")
        await self._load_chats()

    async def _logout(self):
        self._stop = True
        ok = False
        if self.client is not None:
            try:
                ok = await self.client.log_out()   # False (no exception) when Telegram refused
            except Exception:
                ok = False
            if not ok:
                try:
                    await self.client.disconnect()
                except Exception:
                    pass
        if not ok:
            # make sure this computer is logged out even if Telegram didn't confirm it
            f = _session_file(self.session)
            for f in (f, f.with_name(f.name + "-journal")):
                try:
                    f.unlink()
                except FileNotFoundError:
                    pass
                except OSError as e:
                    self.log.emit(f"Couldn't delete {f.name}: {e}", "err")
            self.log.emit("Telegram didn't confirm the logout; the login was removed from this computer. "
                          "You can also end the session in Telegram → Settings → Devices.", "warn")
        self.client = None
        self.me = None
        self._phone = self._code_hash = None
        self._chats = {}
        self.chat_list = []
        self._people.clear()
        self._link_cache.clear()
        self._req_users.clear()
        self.chats.emit([])
        self._client_session = None
        self.log.emit("Logged out.", "info")
        gone = self.session
        _remove_session_files(gone)
        rest = [a for a in self.accounts() if a["session"] != gone]
        self.settings.set(accounts=rest)
        self._stop = False
        if rest:   # carry on with another of your saved accounts
            await self._switch(rest[0]["session"])
            return
        self._emit_accounts()
        self.auth_state.emit("login", "")

    # ------------------------------------------------------------------ chats
    def load_chats(self):
        if self._authorized():
            self._submit(self._load_chats())

    @staticmethod
    def _chat_entry(e):
        """What you may do in a group/channel you're in: a chat-list entry, or None if it's not usable."""
        if isinstance(e, types.Channel):
            if e.left:
                return None
            is_admin = bool(e.creator or e.admin_rights)
            admin_invite = bool(e.creator or (e.admin_rights and e.admin_rights.invite_users))
            members_invite = bool(e.megagroup
                                  and not (e.default_banned_rights and e.default_banned_rights.invite_users)
                                  and not (e.banned_rights and e.banned_rights.invite_users))
            kind = "Group" if e.megagroup else "Channel"
        elif isinstance(e, types.Chat):
            if e.left or e.deactivated or getattr(e, "migrated_to", None):
                return None
            is_admin = bool(e.creator or e.admin_rights)
            admin_invite = bool(e.creator or (e.admin_rights and e.admin_rights.invite_users))
            members_invite = not (e.default_banned_rights and e.default_banned_rights.invite_users)
            kind = "Basic group"
        else:
            return None
        can_add = admin_invite or members_invite
        return {
            "id": utils.get_peer_id(e), "title": e.title, "kind": kind, "is_admin": is_admin,
            "can_add": can_add, "can_manage_links": admin_invite,
            "username": getattr(e, "username", None) or "",
            "members": getattr(e, "participants_count", None),
        }

    async def _load_chats(self):
        out, chats = [], {}
        async for d in self.client.iter_dialogs():
            entry = self._chat_entry(d.entity)
            if entry is None or not (entry["can_add"] or entry["is_admin"]):
                continue
            chats[entry["id"]] = d.entity
            out.append(entry)
        out.sort(key=lambda c: (not c["is_admin"], c["title"].lower()))
        self._chats = chats
        self.chat_list = out
        self.chats.emit(out)
        self.log.emit(f"Found {len(out)} groups/channels you can add people to or manage.", "info")

    # --- pick the "Add to" group from a pasted link or @username
    def resolve_target(self, text, token=0):
        """Look up a pasted link/@username; answers with target_resolved(token, chat id or None, message)."""
        if self._authorized(quiet=True):
            self._submit(self._resolve_target(text, token), quiet=True)
        else:
            self.target_resolved.emit(token, None, "Log in first (Account tab).")

    async def _resolve_target(self, text, token=0):
        try:
            chat_id, msg = await self._resolve_target_inner(text)
        except errors.FloodWaitError as e:
            chat_id, msg = None, f"Telegram asks to wait {_human_wait(e.seconds)} before looking up another link."
        except (errors.InviteHashExpiredError, errors.InviteHashInvalidError):
            chat_id, msg = None, "That invite link has expired or is not valid."
        except (ValueError, errors.UsernameInvalidError, errors.UsernameNotOccupiedError):
            chat_id, msg = None, "No group or channel found for that link or username."
        except errors.ChannelPrivateError:
            chat_id, msg = None, "You can't access this group or channel (you were removed or it's private)."
        except errors.RPCError as e:
            chat_id, msg = None, f"Telegram error: {e}"
        except Exception as e:  # connection lost, timeout… never leave the note on "Looking it up…"
            self.log.emit(f"Link lookup failed: {type(e).__name__}: {e}", "err")
            chat_id, msg = None, "Couldn't look it up. Check your connection and try again."
        self.target_resolved.emit(token, chat_id, msg)

    async def _resolve_target_inner(self, text):
        """Returns (chat id, message); chat id is None when the group can't be used."""
        kind, value = parse_chat_link(text)
        if not kind:
            return None, "Paste a group link (t.me/name or t.me/+…) or a @username."
        not_in = ("You're not in this group or channel. Join it in Telegram with this link first; "
                  "you can only add people to a group you're in.")
        if kind == "invite":
            res = await self.client(functions.messages.CheckChatInviteRequest(value))
            if not isinstance(res, types.ChatInviteAlready):
                return None, not_in
            entity = res.chat
        elif kind == "channel_id":   # t.me/c/<id>/<msg>: only works for groups this account is in
            entity = self._chats.get(value)
            if entity is None:
                try:
                    entity = await self.client.get_entity(value)
                except ValueError:
                    return None, ("That message link is from a private group or channel this account "
                                  "isn't in (or hasn't opened yet).")
            entity = await self.client.get_entity(utils.get_input_peer(entity))
        else:
            entity = await self.client.get_entity(value)
            if isinstance(entity, types.User):
                return None, "That's a person's username, not a group or channel."
            # get_entity may return a cached copy; ask again so rights are current
            entity = await self.client.get_entity(utils.get_input_peer(entity))
        if isinstance(entity, (types.ChatForbidden, types.ChannelForbidden)):
            return None, "You can't access this group or channel (you were removed or it's private)."
        entry = self._chat_entry(entity)
        if entry is None:
            return None, not_in
        if not entry["can_add"]:
            what = "channel" if entry["kind"] == "Channel" else "group"
            return None, (f"You're in “{entry['title']}”, but you're not allowed to add people to this {what}. "
                          f"Ask an admin for the “Add members” (invite users) right.")
        # store the fresh entity, and refresh the lists if this group is new or its rights changed
        self._chats[entry["id"]] = entity
        current = getattr(self, "chat_list", None) or []
        old = next((c for c in current if c["id"] == entry["id"]), None)
        if old != entry:
            lst = [c for c in current if c["id"] != entry["id"]] + [entry]
            lst.sort(key=lambda c: (not c["is_admin"], c["title"].lower()))
            self.chat_list = lst
            self.chats.emit(lst)
        self.log.emit(f"Picked “{entry['title']}” from the pasted link.", "info")
        return entry["id"], f"Adding to “{entry['title']}”."

    # ------------------------------------------------------------------ jobs
    def pause(self, paused):
        self._paused = paused
        if self._job:
            self.job_state.emit(self._job, "paused" if paused else "running")

    def stop(self):
        self._stop = True
        self._paused = False

    def busy(self):
        return self._job is not None

    # --- your own contacts
    def load_contacts(self):
        if self._authorized(quiet=True):
            self._submit(self._load_contacts(), quiet=True)
        else:
            self.contacts.emit(None)

    async def _load_contacts(self):
        try:
            res = await self.client(functions.contacts.GetContactsRequest(hash=0))
        except Exception:
            self.contacts.emit(None)
            raise
        users = [u for u in getattr(res, "users", [])
                 if isinstance(u, types.User) and not (u.deleted or u.bot or u.is_self)]
        self._contacts = {u.id: u for u in users}
        rows = [{"id": u.id, "name": _display_name(u), "username": u.username or "",
                 "phone": f"+{u.phone}" if u.phone else "", "mutual": bool(u.mutual_contact)} for u in users]
        rows.sort(key=lambda r: (not r["mutual"], r["name"].lower()))
        self.log.emit(f"Loaded {len(rows)} contacts ({sum(r['mutual'] for r in rows)} mutual).", "info")
        self.contacts.emit(rows)

    def use_contacts(self, pairs):
        """pairs: [(row index, user id)] for rows picked from your contacts: mark them Ready."""
        async def run():
            for idx, uid in pairs:
                u = self._contacts.get(uid)
                if u is None:
                    continue
                self._people[idx] = u
                self.row_update.emit(idx, {
                    "status": "Ready", "user_id": u.id, "tg_name": _display_name(u),
                    "detail": "Mutual contact" if u.mutual_contact else "In your contacts",
                })
        self._submit(run())

    def forget_people(self):
        """Called when the UI list is replaced."""
        self._people.clear()

    def check_people(self, rows):
        """rows: list of (row index, {username, phone, name})."""
        if self._authorized() and not self.busy():
            self._job = "check"
            self._submit(self._run_job("check", self._check_people(rows)))

    def start_adding(self, chat_id, indices, options):
        if self._authorized() and not self.busy():
            self._job = "add"
            self._submit(self._run_job("add", self._add_people(chat_id, indices, options)))

    async def _run_job(self, kind, coro):
        self._stop = False
        self._paused = False
        self.job_state.emit(kind, "running")
        try:
            await coro
        finally:
            state = "stopped" if self._stop else "finished"
            self._job = None
            self._stop = False
            self._paused = False
            self.job_state.emit(kind, state)

    # --- check list: look people up so you can see who they are before adding
    async def _check_people(self, rows):
        total = len(rows)
        found = missing = 0
        self.log.emit(f"[*] Checking {total} people…", "step")
        for n, (idx, person) in enumerate(rows, 1):
            if not await self._wait_if_paused():
                break
            self.row_update.emit(idx, {"status": "Checking", "detail": ""})
            user = None
            while True:
                try:
                    user = await self._resolve(person)
                    break
                except errors.FloodWaitError as e:
                    if e.seconds > int(self.settings.get("max_flood_wait")):
                        self.log.emit(f"Telegram asks to wait {e.seconds}s for lookups. Stopping; try again later.", "err")
                        self.row_update.emit(idx, {"status": "Pending", "detail": "Not checked yet"})
                        return
                    self.log.emit(f"[~] Telegram asks to wait {e.seconds}s before the next lookup.", "warn")
                    if not await self._sleep(e.seconds + 1):
                        self.row_update.emit(idx, {"status": "Pending", "detail": "Not checked yet"})
                        return
                except LookupLimited:
                    self.log.emit("[!] Telegram is limiting phone-number lookups right now. Stopped; "
                                  "press Check list again later (rows not checked stay Pending).", "err")
                    self.row_update.emit(idx, {"status": "Pending", "detail": "Telegram limited phone lookups; try later"})
                    self.notice.emit("Lookups limited", "Telegram is limiting phone-number lookups for this account. "
                                     "Try Check list again in a few hours.")
                    return
                except (ValueError, TypeError, errors.UsernameInvalidError, errors.UsernameNotOccupiedError):
                    break
                except errors.RPCError as e:
                    self.log.emit(f"Lookup failed for row {idx + 1}: {e.message}", "warn")
                    break
            if user is None:
                missing += 1
                self.row_update.emit(idx, {"status": "Not found", "detail": "No Telegram account for this username/phone", "time": _now()})
            elif not isinstance(user, types.User):
                missing += 1
                self.row_update.emit(idx, {"status": "Skipped", "detail": "This is a group or channel, not a person", "time": _now()})
            elif user.deleted or user.bot:
                missing += 1
                self.row_update.emit(idx, {"status": "Skipped", "detail": "Deleted account" if user.deleted else "Bot",
                                           "user_id": user.id, "time": _now()})
            else:
                found += 1
                self._people[idx] = user
                avatar = None
                if user.photo:
                    try:
                        avatar = await self.client.download_profile_photo(user, file=bytes, download_big=False)
                    except Exception:
                        avatar = None
                fields = {"status": "Ready", "detail": "", "user_id": user.id,
                          "tg_name": _display_name(user), "avatar": avatar}
                if user.username:
                    fields["username"] = user.username
                self.row_update.emit(idx, fields)
            self.progress.emit({"kind": "check", "processed": n, "total": total, "found": found, "missing": missing})
            from_contacts = person.get("user_id") in self._contacts
            if n < total and not from_contacts and not await self._sleep(1.5):  # gentle pace for lookups
                break
        self.log.emit(f"[*] Check done: {found} found, {missing} not usable.", "ok")

    async def _resolve(self, person):
        uid = person.get("user_id")
        if uid and uid in self._contacts:  # picked from your contacts: already known, no lookup
            return self._contacts[uid]
        if person.get("username"):
            return await self.client.get_entity(person["username"])
        phone = person.get("phone")
        if not phone:
            return None
        name = (person.get("name") or "").strip() or phone
        first, _, last = name.partition(" ")
        res = await self.client(functions.contacts.ImportContactsRequest([
            types.InputPhoneContact(client_id=random.randrange(1, 2 ** 62), phone=phone,
                                    first_name=first[:64], last_name=last[:64]),
        ]))
        if getattr(res, "retry_contacts", None):
            raise LookupLimited()
        return res.users[0] if res.users else None

    # --- add people to the chosen group
    async def _add_people(self, chat_id, indices, opts):
        entity = self._chats.get(chat_id)
        if entity is None:
            self.notice.emit("Pick a group", "Choose the group or channel to add people to.")
            return
        account = self.me.id
        limit = int(opts["daily_limit"])
        self._link_cache.clear()  # make/reuse a fresh link each run
        delay = max(10, int(opts["delay"]))
        stats = {"kind": "add", "total": len(indices), "processed": 0, "added": 0, "already": 0,
                 "skipped": 0, "failed": 0, "link_sent": 0}
        self.log.emit(f"[*] Adding {len(indices)} people to “{entity.title}” "
                      f"(one every {delay}s, max {limit} today).", "step")
        link_ok = bool(opts.get("send_link"))
        no_link = set(opts.get("no_link") or ())   # rows already sent a chat message from this list
        for n, idx in enumerate(indices, 1):
            if not await self._wait_if_paused():
                break
            today = self.usage.today_total()   # shared by all your accounts on this computer
            if today >= limit:
                self.log.emit(f"[!] Daily limit reached ({today}/{limit} adds and links today). "
                              f"The rest stay Ready for tomorrow.", "warn")
                self.notice.emit("Daily limit reached", f"{today} adds and invite links today. "
                                 f"The rest stay Ready for tomorrow.")
                break
            user = self._people.get(idx)
            if user is None:
                self.row_update.emit(idx, {"status": "Pending", "detail": "Press Check list first"})
                continue
            self.row_update.emit(idx, {"status": "Adding", "detail": ""})
            status, detail, fatal, attempted = await self._add_one(entity, user)
            # every invite request counts toward the daily cap, whether or not it worked
            if attempted and status not in ("Already member", "Ready"):
                self.usage.add(account)
            if (status == "Privacy" and link_ok and idx not in no_link   # never a 2nd private message to one row
                    and self.usage.today_total() < limit):
                sent, why, stop_links = await self._send_link(entity, user, opts.get("link_message", ""))
                if sent:
                    status, detail = "Link sent", "Couldn't add (privacy); sent them the invite link instead"
                    stats["link_sent"] += 1
                    self.usage.add(account)
                else:
                    detail = f"{detail}. Link not sent: {why}"
                if stop_links:
                    link_ok = False
            if status == "Done":
                stats["added"] += 1
            elif status == "Already member":
                stats["already"] += 1
            elif status in ("Failed",):
                stats["failed"] += 1
            elif status == "Ready":  # not tried yet (stopped / long wait); stays Ready for next run
                pass
            elif status != "Link sent":
                stats["skipped"] += 1
            stats["processed"] = n
            stats["today"] = self.usage.today_total()
            stats["limit"] = limit
            self.row_update.emit(idx, {"status": status, "detail": detail, "time": _now()})
            self.progress.emit(dict(stats))
            level = {"Done": "ok", "Already member": "info", "Link sent": "ok", "Failed": "err"}.get(status, "warn")
            self.log.emit(
                f"[+] Adding\n   - Index : {idx + 1}\n   - Name : {_display_name(user)}\n"
                f"   - Username : {user.username or '-'}\n   - Result : {status}{(' - ' + detail) if detail else ''}\n"
                f"   - Used today : {stats['today']}/{limit}", level)
            if fatal:
                self.log.emit(f"[!] Stopped: {detail}", "err")
                self.notice.emit("Stopped", detail)
                break
            if n < len(indices):
                wait = delay if attempted else 2
                if attempted:
                    self.log.emit(f"[~] Waiting {wait} seconds", "info")
                if not await self._sleep(wait):
                    break
        self.log.emit(
            f"[*] Finished: {stats['added']} added, {stats['already']} already members, "
            f"{stats['link_sent']} links sent, {stats['skipped']} skipped, {stats['failed']} failed.", "ok")

    async def _add_one(self, entity, user):
        """Returns (status, detail, stop_run, made_an_invite_call)."""
        input_user = utils.get_input_user(user)
        max_wait = int(self.settings.get("max_flood_wait"))
        while True:
            try:
                if isinstance(entity, types.Channel):
                    try:
                        part = (await self.client(functions.channels.GetParticipantRequest(entity, input_user))).participant
                        if isinstance(part, types.ChannelParticipantBanned):
                            return "Skipped", "This person was removed or banned from the group", False, False
                        if not isinstance(part, types.ChannelParticipantLeft):
                            return "Already member", "", False, False
                    except errors.UserNotParticipantError:
                        pass
                    except errors.FloodWaitError:
                        raise
                    except errors.RPCError:
                        pass  # can't check (e.g. not admin) - just try to add
                    res = await self.client(functions.channels.InviteToChannelRequest(entity, [input_user]))
                else:
                    res = await self.client(functions.messages.AddChatUserRequest(entity.id, input_user, fwd_limit=50))
                missing = getattr(res, "missing_invitees", None) or []
                if any(getattr(m, "user_id", None) == user.id for m in missing):
                    return "Privacy", ADD_ERRORS["USER_PRIVACY_RESTRICTED"][1], False, True
                return "Done", "", False, True
            except errors.FloodWaitError as e:
                if e.seconds > max_wait:
                    return "Ready", f"Telegram asks to wait {e.seconds // 60} min. Try again later", True, True
                self.log.emit(f"[~] Telegram asks to wait {e.seconds}s. Waiting, then retrying.", "warn")
                if not await self._sleep(e.seconds + 2):
                    return "Ready", "Stopped while waiting", False, False
            except errors.RPCError as e:
                code = _rpc_code(e)
                status, detail, fatal = ADD_ERRORS.get(code, ("Failed", f"Telegram error: {code or e}", False))
                return status, detail, fatal, True

    async def _invite_link_for(self, entity):
        pid = utils.get_peer_id(entity)
        if pid in self._link_cache:
            return self._link_cache[pid]
        if getattr(entity, "username", None):
            link = f"https://t.me/{entity.username}"
        else:
            res = await self.client(functions.messages.ExportChatInviteRequest(peer=entity, title="Direct invite"))
            link = res.link
        self._link_cache[pid] = link
        return link

    async def _send_link(self, entity, user, template):
        """Returns (sent, reason if not sent, stop sending links for this run)."""
        try:
            link = await self._invite_link_for(entity)
        except errors.RPCError as e:
            return False, f"can't create an invite link ({_rpc_code(e)})", True
        values = {"name": user.first_name or "", "group": entity.title, "link": link}
        text = re.sub(r"\{(name|group|link)\}", lambda m: values[m.group(1)], template or "{link}")
        if link not in text:
            text = f"{text}\n{link}"
        try:
            await self.client.send_message(user, text, link_preview=True, parse_mode=None)
            return True, "", False
        except errors.FloodWaitError as e:
            return False, f"Telegram asks to wait {e.seconds}s for messages", True
        except errors.RPCError as e:
            code = _rpc_code(e)
            if code in ("PEER_FLOOD", "USER_BANNED_IN_CHANNEL"):
                self.log.emit("[!] Telegram limited messages from this account; stopped sending links.", "err")
                return False, "Telegram limited messages from this account", True
            return False, code or str(e), False

    # --- chat message to people on your list (who agreed), one at a time
    def start_messaging(self, chat_id, rows, options):
        """Send options["text"] privately to `rows`: list of (row index, {user_id, username, phone, name})."""
        if self._authorized() and not self.busy():
            self._job = "message"
            self._submit(self._run_job("message", self._message_people(chat_id, rows, options)))

    async def _message_people(self, chat_id, rows, opts):
        template = (opts.get("text") or "").strip()
        if not template:
            self.notice.emit("No message", "Write the message first (Edit chat message…).")
            return
        entity = self._chats.get(chat_id) if chat_id is not None else None
        needs_group = bool(re.search(r"\{(group|link)\}", template))
        if needs_group and entity is None:
            self.notice.emit("Pick a group", "The message uses {group} or {link}: choose the group in “Add to” first.")
            return
        link = ""
        if "{link}" in template:
            self._link_cache.clear()   # a link revoked in Telegram since the last run must not be sent
            try:
                link = await self._invite_link_for(entity)
            except errors.RPCError as e:
                self.notice.emit("No invite link", f"Couldn't get the group's invite link ({_rpc_code(e)}).")
                return
        account = self.me.id
        limit = int(opts["daily_limit"])
        delay = max(10, int(opts["delay"]))
        max_wait = int(self.settings.get("max_flood_wait"))
        stats = {"kind": "message", "total": len(rows), "processed": 0, "sent": 0, "skipped": 0, "failed": 0}
        self.log.emit(f"[*] Sending a chat message to {len(rows)} people (one every {delay}s, "
                      f"max {limit} adds + messages today).", "step")
        indices = [idx for idx, _ in rows]
        for n, (idx, person) in enumerate(rows, 1):
            if not await self._wait_if_paused():
                break
            today = self.usage.today_total()
            if today >= limit:
                self.log.emit(f"[!] Daily limit reached ({today}/{limit} today). The rest weren't messaged.", "warn")
                self.notice.emit("Daily limit reached", f"{today} adds and messages today. "
                                 f"The rest can be messaged tomorrow.")
                break
            self.row_update.emit(idx, {"detail": "Sending message…"})
            looked_up = idx not in self._people
            user, problem, stop = await self._person_for_message(idx, person, max_wait)
            if user is None:
                fields = {"detail": problem, "time": _now()}
                if not stop:
                    fields["message_tried"] = True   # no such account: don't try again from this list
                    stats["skipped"] += 1
                self.row_update.emit(idx, fields)
                if stop:
                    self.log.emit(f"[!] Stopped: {problem}", "err")
                    self.notice.emit("Stopped", problem)
                    break
                if looked_up and not await self._sleep(1.5):   # gentle pace for lookups, as in Check list
                    break
                continue
            values = {"name": user.first_name or _display_name(user),
                      "group": entity.title if entity is not None else "", "link": link}
            text = re.sub(r"\{(name|group|link)\}", lambda m: values[m.group(1)], template)
            if _utf16_len(text) > 4096:
                outcome, detail, fatal, attempted = ("not_tried", "Not messaged: with the name and link filled in, the "
                                                     "message is longer than Telegram allows (4096). Shorten it.", True, False)
            else:
                outcome, detail, fatal, attempted = await self._message_one(user, text, max_wait)
            if attempted and outcome != "not_tried":
                self.usage.add(account)   # every send Telegram handled counts toward the daily maximum
            fields = {"detail": detail, "time": _now()}
            if outcome == "sent":
                stats["sent"] += 1
                fields["messaged"] = True
            elif outcome == "skipped":
                stats["skipped"] += 1
                fields["message_tried"] = True   # blocked / privacy / deleted: don't try again from this list
            elif outcome == "failed":
                stats["failed"] += 1
                fields["message_tried"] = True
            stats["processed"] = n
            stats["today"] = self.usage.today_total()
            stats["limit"] = limit
            self.row_update.emit(idx, fields)
            self.progress.emit(dict(stats))
            self.log.emit(
                f"[+] Message\n   - Index : {idx + 1}\n   - Name : {_display_name(user)}\n"
                f"   - Username : {user.username or '-'}\n   - Result : {detail}\n"
                f"   - Used today : {stats['today']}/{limit}",
                {"sent": "ok", "failed": "err"}.get(outcome, "warn"))
            if fatal:
                self.log.emit(f"[!] Stopped: {detail}", "err")
                self.notice.emit("Stopped", detail)
                break
            if n < len(indices):
                wait = delay if attempted else 2
                if attempted:
                    self.log.emit(f"[~] Waiting {wait} seconds", "info")
                if not await self._sleep(wait):
                    break
        self.log.emit(f"[*] Messages finished: {stats['sent']} sent, {stats['skipped']} skipped, "
                      f"{stats['failed']} failed.", "ok")

    async def _person_for_message(self, idx, person, max_wait):
        """The Telegram user for a row: (user or None, note if None, stop the run?). Looks them up if needed,
        e.g. after the list was edited or the account switched (that forgets earlier lookups)."""
        user = self._people.get(idx)
        while user is None:
            try:
                user = await self._resolve(person)
            except errors.FloodWaitError as e:
                if e.seconds > max_wait:
                    return None, f"Not messaged: Telegram asks to wait {_human_wait(e.seconds)} for lookups", True
                self.log.emit(f"[~] Telegram asks to wait {e.seconds}s before the next lookup.", "warn")
                if not await self._sleep(e.seconds + 1):
                    return None, "Not messaged: stopped while waiting", True
                continue
            except LookupLimited:
                return None, "Not messaged: Telegram is limiting phone-number lookups; try later", True
            except (ValueError, TypeError, errors.UsernameInvalidError, errors.UsernameNotOccupiedError):
                return None, "Not messaged: no Telegram account for this username/phone", False
            except errors.RPCError as e:
                return None, f"Not messaged: lookup failed ({_rpc_code(e)})", False
            if user is None:
                return None, "Not messaged: no Telegram account for this username/phone", False
        if not isinstance(user, types.User) or user.deleted or user.bot:
            return None, "Not messaged: not a person's account (group, bot or deleted)", False
        self._people[idx] = user
        return user, "", False

    async def _message_one(self, user, text, max_wait):
        """Returns (sent | skipped | failed | not_tried, note for the row, stop the run, made a send call)."""
        while True:
            try:
                await self.client.send_message(user, text, link_preview=True, parse_mode=None)  # plain text
                return "sent", f"Message sent {datetime.datetime.now().strftime('%H:%M')}", False, True
            except errors.FloodWaitError as e:
                if e.seconds > max_wait:
                    return ("not_tried", f"Not messaged: Telegram asks to wait {_human_wait(e.seconds)}",
                            True, False)
                self.log.emit(f"[~] Telegram asks to wait {e.seconds}s before the next message. Waiting.", "warn")
                if not await self._sleep(e.seconds + 2):
                    return "not_tried", "Not messaged: stopped while waiting", False, False
            except errors.RPCError as e:
                code = _rpc_code(e)
                outcome, detail, fatal = MESSAGE_ERRORS.get(code, ("failed", f"Message failed: {code or e}", False))
                return outcome, detail, fatal, True

    # ------------------------------------------------------------------ join requests
    def load_join_requests(self, chat_id):
        if self._authorized(quiet=True):
            self._submit(self._load_join_requests(chat_id), quiet=True)
        else:
            self.join_requests.emit(chat_id, None)

    def decide_join_requests(self, chat_id, user_ids, approve):
        if self._authorized():
            self._submit(self._decide(chat_id, user_ids, approve))

    def decide_all_join_requests(self, chat_id, approve):
        if self._authorized():
            self._submit(self._decide_all(chat_id, approve))

    async def _load_join_requests(self, chat_id):
        try:
            await self._load_join_requests_inner(chat_id)
        except Exception:
            self.join_requests.emit(chat_id, None)
            raise

    async def _load_join_requests_inner(self, chat_id):
        entity = self._chats[chat_id]
        users, rows = {}, []
        offset_date, offset_user = None, types.InputUserEmpty()
        while len(rows) < 2000:
            res = await self.client(functions.messages.GetChatInviteImportersRequest(
                peer=entity, offset_date=offset_date, offset_user=offset_user, limit=100, requested=True))
            batch_users = {u.id: u for u in res.users}
            users.update(batch_users)
            for imp in res.importers:
                u = batch_users.get(imp.user_id)
                rows.append({
                    "user_id": imp.user_id, "name": _display_name(u) if u else str(imp.user_id),
                    "username": (u.username or "") if u else "", "date": _fmt_date(imp.date),
                    "about": imp.about or "",
                })
            if len(res.importers) < 100:
                break
            last = res.importers[-1]
            offset_date = last.date
            offset_user = utils.get_input_user(users[last.user_id]) if last.user_id in users else types.InputUserEmpty()
        self._req_users[chat_id] = users
        self.join_requests.emit(chat_id, rows)
        self.log.emit(f"{len(rows)} pending join requests in “{entity.title}”.", "info")

    async def _decide(self, chat_id, user_ids, approve):
        entity = self._chats[chat_id]
        users = self._req_users.get(chat_id, {})
        done = 0
        for uid in user_ids:
            u = users.get(uid)
            if u is None:
                continue
            try:
                await self.client(functions.messages.HideChatJoinRequestRequest(
                    peer=entity, user_id=utils.get_input_user(u), approved=approve))
                done += 1
            except errors.FloodWaitError as e:
                self.log.emit(f"Telegram asks to wait {e.seconds}s; stopped after {done}.", "warn")
                break
            except errors.RPCError as e:
                self.log.emit(f"{_display_name(u)}: {e.message}", "warn")
            await asyncio.sleep(0.4)
        self.log.emit(f"{'Approved' if approve else 'Declined'} {done} join requests.", "ok")
        await self._load_join_requests(chat_id)

    async def _decide_all(self, chat_id, approve):
        entity = self._chats[chat_id]
        await self.client(functions.messages.HideAllChatJoinRequestsRequest(peer=entity, approved=approve))
        self.log.emit(f"{'Approved' if approve else 'Declined'} all join requests in “{entity.title}”.", "ok")
        await self._load_join_requests(chat_id)

    # ------------------------------------------------------------------ invite links
    def load_links(self, chat_id):
        if self._authorized(quiet=True):
            self._submit(self._load_links(chat_id), quiet=True)
        else:
            self.invite_links.emit(chat_id, None)

    def create_link(self, chat_id, title, usage_limit, expire_days, request_needed):
        if self._authorized():
            self._submit(self._create_link(chat_id, title, usage_limit, expire_days, request_needed))

    def revoke_link(self, chat_id, link):
        if self._authorized():
            self._submit(self._revoke_link(chat_id, link))

    def delete_link(self, chat_id, link, revoke_first):
        """Delete an invite link. Telegram only deletes revoked links, so an active one is revoked first."""
        if self._authorized():
            self._submit(self._delete_link(chat_id, link, revoke_first))

    async def _load_links(self, chat_id):
        try:
            await self._load_links_inner(chat_id)
        except Exception:
            self.invite_links.emit(chat_id, None)
            raise

    async def _fetch_invites(self, entity):
        """All invite links you made for this chat: active ones, then revoked ones."""
        out = []
        for revoked in (False, True):
            offset_date, offset_link = None, None
            while True:
                res = await self.client(functions.messages.GetExportedChatInvitesRequest(
                    peer=entity, admin_id=types.InputUserSelf(), limit=100, revoked=revoked,
                    offset_date=offset_date, offset_link=offset_link))
                invites = [i for i in res.invites if isinstance(i, types.ChatInviteExported)]
                out.extend(invites)
                if len(invites) < 100:
                    break
                offset_date, offset_link = invites[-1].date, invites[-1].link
        return out

    async def _load_links_inner(self, chat_id):
        rows = [_invite_row(inv) for inv in await self._fetch_invites(self._chats[chat_id])]
        self.invite_links.emit(chat_id, rows)

    async def _create_link(self, chat_id, title, usage_limit, expire_days, request_needed):
        entity = self._chats[chat_id]
        expire = None
        if expire_days:
            expire = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=int(expire_days))
        res = await self.client(functions.messages.ExportChatInviteRequest(
            peer=entity, title=title or None, expire_date=expire,
            usage_limit=None if (request_needed or not usage_limit) else int(usage_limit),
            request_needed=bool(request_needed) or None,
        ))
        self.log.emit(f"Created invite link {res.link}", "ok")
        await self._load_links(chat_id)

    async def _revoke_link(self, chat_id, link):
        entity = self._chats[chat_id]
        # Revoking the primary link this way makes Telegram create a new primary link;
        # the legacy_revoke_permanent flag would revoke ALL links, so it is not used.
        await self.client(functions.messages.EditExportedChatInviteRequest(peer=entity, link=link, revoked=True))
        self._link_cache.pop(chat_id, None)
        self.log.emit(f"Revoked {link}", "ok")
        await self._load_links(chat_id)

    # ------------------------------------------------------------------ post a link to your own group
    def post_link(self, chat_id, text, pin, notify, schedule=None):
        """Send one message (your invite link) to a group/channel you're an admin of, and pin it if asked.

        schedule: list of timezone-aware datetimes. Telegram keeps those as scheduled messages and posts them
        itself at that time, even when this app is closed. Scheduled posts can't be pinned in advance.
        """
        if not self._authorized():
            self.posted.emit(False, "Log in first.")
        elif schedule:
            self._submit(self._schedule_posts(chat_id, text, schedule), quiet=True)
        else:
            self._submit(self._post_link(chat_id, text, pin, notify), quiet=True)

    async def _schedule_posts(self, chat_id, text, times):
        entity = self._chats.get(chat_id)
        title = getattr(entity, "title", "the group")
        if entity is None:
            self.posted.emit(False, "That group isn't in your list any more. Press Refresh groups and try again.")
            return
        done = 0
        problem = ""
        for when in times:
            try:
                await self.client.send_message(entity, text, link_preview=True, schedule=when)
                done += 1
            except errors.FloodWaitError as e:
                problem = f"Telegram asks to wait {_human_wait(e.seconds)} before scheduling more"
            except errors.ScheduleTooMuchError:
                problem = "Telegram allows up to 100 scheduled messages per chat, and that limit is reached"
            except errors.ScheduleDateTooLateError:
                problem = "Telegram can't schedule that far ahead (at most a year)"
            except errors.ScheduleDateInvalidError:
                problem = "that time is in the past or too close to now"
            except (errors.ChatWriteForbiddenError, errors.ChatAdminRequiredError, errors.UserBannedInChannelError,
                    errors.ChannelPrivateError):
                problem = f"you aren't allowed to post in {title}"
            except errors.RPCError as e:
                problem = f"Telegram refused: {e.message or e}"
            if problem:
                break
            if len(times) > 1:
                await asyncio.sleep(0.5)   # gentle pace for several at once
        first = times[0].astimezone().strftime("%d %b %Y %H:%M")
        if done == len(times):
            msg = (f"Scheduled your invite link in {title} for {first}." if done == 1 else
                   f"Scheduled {done} posts of your invite link in {title}, daily from {first}.")
            msg += " Telegram posts them even when this app is closed; see them in the chat's Scheduled messages."
            self.log.emit(msg, "ok")
            self.posted.emit(True, msg)
        elif done:
            msg = f"Scheduled {done} of {len(times)} posts in {title}, then stopped: {problem}."
            self.log.emit(msg, "warn")
            self.posted.emit(True, msg)
        else:
            self.posted.emit(False, f"Nothing scheduled: {problem}.")

    async def _post_link(self, chat_id, text, pin, notify):
        entity = self._chats.get(chat_id)
        title = getattr(entity, "title", "the group")
        if entity is None:
            self.posted.emit(False, "That group isn't in your list any more. Press Refresh groups and try again.")
            return
        try:
            msg = await self.client.send_message(entity, text, link_preview=True)
        except errors.FloodWaitError as e:
            self.posted.emit(False, f"Telegram asks to wait {_human_wait(e.seconds)} before posting there again.")
            return
        except errors.SlowModeWaitError as e:
            self.posted.emit(False, f"Slow mode is on in {title}: you can post again in {_human_wait(e.seconds)}.")
            return
        except (errors.ChatWriteForbiddenError, errors.ChatAdminRequiredError, errors.UserBannedInChannelError,
                errors.ChannelPrivateError):
            self.posted.emit(False, f"You aren't allowed to post in {title}. In a channel you need the "
                                    "admin right “Post messages”.")
            return
        except errors.RPCError as e:
            self.posted.emit(False, f"Telegram didn't post it: {e.message or e}")
            return
        except Exception:
            self.posted.emit(False, "Couldn't post it (see the log).")
            raise
        done = f"Posted your invite link in {title}."
        if pin:
            try:
                await self.client.pin_message(entity, msg, notify=bool(notify))
                done = f"Posted and pinned your invite link in {title}."
            except errors.RPCError as e:
                reason = ("you need the admin right “Pin messages”"
                          if isinstance(e, errors.ChatAdminRequiredError) or "ADMIN" in _rpc_code(e)
                          else (e.message or str(e)))
                done = f"Posted your invite link in {title}, but couldn't pin it: {reason}."
        self.log.emit(done, "ok")
        self.posted.emit(True, done)

    async def _delete_link(self, chat_id, link, revoke_first):
        entity = self._chats[chat_id]
        try:
            if revoke_first:
                await self.client(functions.messages.EditExportedChatInviteRequest(peer=entity, link=link, revoked=True))
            await self.client(functions.messages.DeleteExportedChatInviteRequest(peer=entity, link=link))
        finally:
            self._link_cache.pop(chat_id, None)
            await self._load_links(chat_id)
        self.log.emit(f"Deleted {link}", "ok")

    # ------------------------------------------------------------------ daily posts
    # A daily post is kept as Telegram scheduled messages for the next DAILY_AHEAD_DAYS days; the app tops them
    # up whenever it runs, so posting carries on for a week even when the app or computer is off.
    def run_daily(self, rules):
        """rules: [{id, account_id, chat_id, link, text, time "HH:MM", scheduled_until ISO or ""}]."""
        if rules and self._authorized(quiet=True):
            self._submit(self._run_daily([dict(r) for r in rules]), quiet=True)

    async def _run_daily(self, rules):
        now = datetime.datetime.now(datetime.timezone.utc)
        horizon = now + datetime.timedelta(days=DAILY_AHEAD_DAYS)
        updates, total, problem = {}, 0, ""
        for r in rules:
            if self.me is None or r.get("account_id") != self.me.id:
                continue
            entity = self._chats.get(r["chat_id"])
            if entity is None:
                continue
            start = now + datetime.timedelta(minutes=2)          # Telegram wants scheduled times in the future
            if r.get("scheduled_until"):
                start = max(start, datetime.datetime.fromisoformat(r["scheduled_until"]))
            made_until = None
            for when in daily_times(r["time"], start, horizon):
                try:
                    await self.client.send_message(entity, r["text"], link_preview=True, schedule=when)
                except errors.ScheduleTooMuchError:
                    problem = f"{entity.title} already has 100 scheduled messages, Telegram's maximum"
                except (errors.ChatWriteForbiddenError, errors.ChatAdminRequiredError,
                        errors.UserBannedInChannelError, errors.ChannelPrivateError):
                    problem = f"you aren't allowed to post in {entity.title} any more"
                except errors.FloodWaitError as e:
                    problem = f"Telegram asks to wait {_human_wait(e.seconds)} before scheduling more"
                except errors.RPCError as e:
                    problem = f"Telegram refused a post for {entity.title}: {e.message or e}"
                if problem:
                    break
                made_until = when
                total += 1
                await asyncio.sleep(0.5)
            if made_until is not None:
                updates[r["id"]] = made_until.astimezone(datetime.timezone.utc).isoformat()
            if problem:
                self.log.emit(f"Daily post: {problem}.", "warn")
                break
        if total:
            self.log.emit(f"Daily posts: scheduled {total} more post(s) in Telegram.", "ok")
        self.daily_done.emit(updates, total, problem)

    def cancel_scheduled(self, chat_id, link):
        """Remove posts of this link still waiting in the chat's Telegram "Scheduled messages"."""
        if self._authorized(quiet=True):
            self._submit(self._cancel_scheduled(chat_id, link), quiet=True)

    async def _cancel_scheduled(self, chat_id, link):
        entity = self._chats.get(chat_id)
        if entity is None:
            return
        res = await self.client(functions.messages.GetScheduledHistoryRequest(peer=entity, hash=0))
        ids = [m.id for m in getattr(res, "messages", []) if link in (getattr(m, "message", "") or "")]
        if ids:
            await self.client(functions.messages.DeleteScheduledMessagesRequest(peer=entity, id=ids))
        self.log.emit(f"Cancelled {len(ids)} scheduled post(s) of {link} in {entity.title}.", "ok")

    # ------------------------------------------------------------------ auto-delete old posts
    # Telegram can schedule a post but not its deletion, so the app deletes them itself: your own messages in
    # that chat that contain the link and are older than the rule's days. It needs the app to be open.
    CLEANUP_SCAN = 3000   # most messages looked at per rule and pass

    def run_cleanup(self, rules):
        """rules: [{id, account_id, chat_id, link, days, created, last_post}] (times as ISO strings, UTC)."""
        if rules and self._authorized(quiet=True) and not self.busy():
            self._submit(self._run_cleanup([dict(r) for r in rules]), quiet=True)

    async def _run_cleanup(self, rules):
        now = datetime.datetime.now(datetime.timezone.utc)
        finished, total = [], 0
        for r in rules:
            if self.me is None or r.get("account_id") != self.me.id:
                continue                                   # belongs to another of your accounts
            entity = self._chats.get(r["chat_id"])
            days = datetime.timedelta(days=int(r["days"]))
            created = datetime.datetime.fromisoformat(r["created"])
            last_post = datetime.datetime.fromisoformat(r["last_post"])
            if entity is None:
                if now > last_post + days + datetime.timedelta(days=7):
                    finished.append(r["id"])               # the chat is gone for good: drop the rule
                continue
            cutoff = now - days
            ids = []
            if cutoff > created:
                try:
                    async for m in self.client.iter_messages(entity, offset_date=cutoff, limit=self.CLEANUP_SCAN):
                        if m.date < created:
                            break                          # older than the rule: not ours to touch
                        if m.out and r["link"] in (m.message or ""):
                            ids.append(m.id)
                    if ids:
                        await self.client.delete_messages(entity, ids, revoke=True)
                except errors.RPCError as e:
                    self.log.emit(f"Auto-delete in {getattr(entity, 'title', 'a chat')}: {e.message or e}", "warn")
                    continue
            if ids:
                total += len(ids)
                self.log.emit(f"Auto-delete: removed {len(ids)} post(s) older than {r['days']} day(s) "
                              f"in {getattr(entity, 'title', 'the chat')}.", "ok")
            if now > last_post + days + datetime.timedelta(hours=1):
                finished.append(r["id"])                   # its last post is past its deletion time
        self.cleanup_done.emit(finished, total)

    # ------------------------------------------------------------------ referrals
    # A referral link is an ordinary invite link whose title starts with REF_PREFIX. Telegram keeps
    # the list and the join counts, so nothing is lost if this computer's data folder is deleted.
    def load_referrals(self, chat_id):
        if self._authorized(quiet=True):
            self._submit(self._load_referrals(chat_id), quiet=True)
        else:
            self.referrals.emit(chat_id, None)

    def create_referrals(self, chat_id, names, approval):
        if self._authorized():
            self._submit(self._create_referrals(chat_id, names, approval))

    def revoke_referral(self, chat_id, link):
        if self._authorized():
            self._submit(self._revoke_referral(chat_id, link))

    def delete_referral(self, chat_id, link):
        if self._authorized():
            self._submit(self._delete_referral(chat_id, link))

    def load_importers(self, chat_id, link):
        if self._authorized(quiet=True):
            self._submit(self._load_importers(chat_id, link), quiet=True)

    async def _load_referrals(self, chat_id):
        try:
            entity = self._chats[chat_id]
            rows = []
            for inv in await self._fetch_invites(entity):
                if (inv.title or "").startswith(REF_PREFIX):
                    row = _invite_row(inv)
                    row["name"] = inv.title[len(REF_PREFIX):].strip()
                    rows.append(row)
        except Exception:
            self.referrals.emit(chat_id, None)
            raise
        self.referrals.emit(chat_id, rows)

    async def _create_referrals(self, chat_id, names, approval):
        entity = self._chats[chat_id]
        taken = {(inv.title or "").lower() for inv in await self._fetch_invites(entity) if not inv.revoked}
        made = 0
        for n, name in enumerate(names):
            title = REF_PREFIX + name.strip()[:REF_NAME_MAX]
            if title.lower() in taken:
                self.log.emit(f"{name}: already has a referral link, skipped.", "warn")
                continue
            for attempt in range(2):
                try:
                    res = await self.client(functions.messages.ExportChatInviteRequest(
                        peer=entity, title=title, request_needed=bool(approval) or None))
                    break
                except errors.FloodWaitError as e:
                    if attempt or e.seconds > 120:
                        self.log.emit(f"Telegram asks to wait {_human_wait(e.seconds)} before making more links. "
                                      f"Made {made} so far; add the rest later.", "warn")
                        await self._load_referrals(chat_id)
                        return
                    self.log.emit(f"Telegram asks to wait {e.seconds} seconds…", "warn")
                    await asyncio.sleep(e.seconds + 1)
            made += 1
            taken.add(title.lower())
            self.log.emit(f"Referral link for {name}: {res.link}", "ok")
            if n < len(names) - 1:
                await asyncio.sleep(1.5)  # gentle pace when making many links
        if len(names) > 1:
            self.log.emit(f"Made {made} referral link(s).", "ok")
        await self._load_referrals(chat_id)

    async def _revoke_referral(self, chat_id, link):
        await self.client(functions.messages.EditExportedChatInviteRequest(
            peer=self._chats[chat_id], link=link, revoked=True))
        self.log.emit(f"Revoked {link}", "ok")
        await self._load_referrals(chat_id)

    async def _delete_referral(self, chat_id, link):
        await self.client(functions.messages.DeleteExportedChatInviteRequest(peer=self._chats[chat_id], link=link))
        self.log.emit(f"Deleted {link}", "ok")
        await self._load_referrals(chat_id)

    async def _load_importers(self, chat_id, link):
        try:
            entity = self._chats[chat_id]
            rows, offset_date, offset_user = [], None, types.InputUserEmpty()
            while True:
                res = await self.client(functions.messages.GetChatInviteImportersRequest(
                    peer=entity, offset_date=offset_date, offset_user=offset_user, limit=100, link=link))
                users = {u.id: u for u in res.users}
                for imp in res.importers:
                    u = users.get(imp.user_id)
                    rows.append({"name": _display_name(u) if u else str(imp.user_id),
                                 "username": (getattr(u, "username", None) or "") if u else "",
                                 "date": _fmt_date(imp.date)})
                if len(res.importers) < 100 or len(rows) >= res.count:
                    break
                last = res.importers[-1]
                offset_date = last.date
                offset_user = utils.get_input_user(users[last.user_id]) if last.user_id in users else types.InputUserEmpty()
        except Exception:
            self.importers.emit(link, None)
            raise
        self.importers.emit(link, rows)

    # ------------------------------------------------------------------ your group's member list
    # Only for groups and channels where you are an admin: a list of the people already in YOUR group,
    # to save or check. It never feeds the adding list: these people joined your group, not another one.
    def load_members(self, chat_id):
        if self._authorized(quiet=True):
            self._submit(self._load_members(chat_id), quiet=True)
        else:
            self.group_members.emit(chat_id, None)

    async def _full_info(self, entity):
        """(member count, members hidden) from the chat's full info. The count is 0 if Telegram won't say;
        "hidden" is True/False for a supergroup and None where Telegram has no such setting."""
        try:
            if isinstance(entity, types.Channel):
                full = await self.client(functions.channels.GetFullChannelRequest(entity))
            else:
                full = await self.client(functions.messages.GetFullChatRequest(entity.id))
            fc = full.full_chat
            n = getattr(fc, "participants_count", None)
            if n is None and getattr(fc, "participants", None) is not None:
                n = len(getattr(fc.participants, "participants", []) or [])
            hidden = bool(getattr(fc, "participants_hidden", False)) if getattr(entity, "megagroup", False) else None
            return n or 0, hidden
        except Exception:
            return 0, None

    # Telegram's "Hide members" setting of a supergroup you administer: when on, members only see the admins.
    def set_members_hidden(self, chat_id, hidden):
        if self._authorized():
            self._submit(self._set_members_hidden(chat_id, bool(hidden)))
        else:
            self.members_hidden.emit(chat_id, None, "Log in first.")

    async def _set_members_hidden(self, chat_id, hidden):
        entity = self._chats.get(chat_id)
        if entity is None or not getattr(entity, "megagroup", False) or not (entity.creator or entity.admin_rights):
            self.members_hidden.emit(chat_id, None, "This only works in a group where you're an admin.")
            return
        try:
            await self.client(functions.channels.ToggleParticipantsHiddenRequest(entity, hidden))
        except errors.ChatNotModifiedError:
            pass   # it was already set that way
        except errors.ChatAdminRequiredError:
            self.members_hidden.emit(chat_id, None, "Telegram says your admin rights in this group don't allow "
                                                    "changing this. Ask the owner.")
            return
        except errors.RPCError as e:
            text = e.message or type(e).__name__
            if "TOO_FEW" in text.upper():
                text = "Telegram allows hiding members only in groups with at least 100 members."
            self.members_hidden.emit(chat_id, None, f"Telegram didn't change it: {text}")
            return
        state = "hidden from other members" if hidden else "visible to all members"
        self.log.emit(f"Members of “{entity.title}” are now {state}.", "ok")
        self.members_hidden.emit(chat_id, hidden, "")

    async def _load_members(self, chat_id):
        try:
            entity = self._chats[chat_id]
            if not (entity.creator or entity.admin_rights):
                raise PermissionError(f"You need to be an admin of “{entity.title}” to list its members.")
            rows = []
            it = self.client.iter_participants(entity)
            async for user in it:
                rows.append(_member_row(user))
                if len(rows) % 1000 == 0:
                    self.log.emit(f"Loaded {len(rows):,} members of “{entity.title}”…", "info")
            # For channels Telegram reports the listed count (at most 200) as the total, so also ask for the
            # chat's real member count.
            count, hidden = await self._full_info(entity)
            total = max(it.total or 0, len(rows), getattr(entity, "participants_count", None) or 0, count)
        except Exception:
            self.group_members.emit(chat_id, None)
            raise
        rows.sort(key=lambda r: ({"Owner": 0, "Admin": 1}.get(r["role"], 2), r["name"].lower()))
        channel = bool(getattr(entity, "broadcast", False))
        self.group_members.emit(chat_id, {"rows": rows, "total": total, "channel": channel, "hidden": hidden})
        if len(rows) < total:
            why = ("Telegram lists at most 200 subscribers of a channel." if channel
                   else "Telegram only lists part of very large groups.")
            self.log.emit(f"Loaded {len(rows):,} of {total:,} members of “{entity.title}”. {why}", "warn")
        else:
            self.log.emit(f"Loaded {len(rows):,} members of “{entity.title}”.", "info")

    # ------------------------------------------------------------------ Auto Reply tab
    # Both only answer people who came to you: someone who messaged your account, or joined your group.
    async def _on_private_message(self, event):
        try:
            if self.me is None or not event.is_private or event.message.out:
                return
            cfg = section(self.settings, "auto_reply")
            if not cfg["enabled"] or not str(cfg["text"]).strip():
                return
            if event.sender_id in (None, self.me.id, TELEGRAM_SERVICE_ID):
                return
            sender = await event.get_sender()
            if (not isinstance(sender, types.User) or sender.bot or sender.is_self or sender.support
                    or sender.deleted):
                return
            if cfg["skip_contacts"] and sender.contact:
                return
            keywords = [str(k).strip().lower() for k in cfg["keywords"] if str(k).strip()]
            if keywords and not any(k in (event.message.message or "").lower() for k in keywords):
                return
            now = time.time()
            key = f"{self.me.id}:{sender.id}"
            seen = dict(self.settings.get("auto_reply_seen") or {})
            if now - float(seen.get(key, 0)) < float(cfg["cooldown_hours"]) * 3600:
                return
            while self._reply_times and now - self._reply_times[0] > 3600:
                self._reply_times.popleft()
            if len(self._reply_times) >= AUTO_REPLY_PER_HOUR:
                if not self._reply_capped:
                    self._reply_capped = True
                    self.log.emit(f"Auto-reply paused: {AUTO_REPLY_PER_HOUR} replies sent in the last hour. "
                                  "It starts again by itself.", "warn")
                return
            self._reply_capped = False
            # mark them now, so a few quick messages in a row get one reply
            keep = now - AUTO_REPLY_KEEP_DAYS * 86400
            seen = {k: v for k, v in seen.items() if float(v) > keep}
            seen[key] = now
            self.settings.set(auto_reply_seen=seen)
            self._reply_times.append(now)
            text = str(cfg["text"]).replace("{name}", sender.first_name or "there")
            await asyncio.sleep(random.uniform(*AUTO_REPLY_DELAY))
            try:
                await self.client.send_message(sender, text)
            except errors.FloodWaitError as e:
                self.log.emit(f"Auto-reply to {_display_name(sender)} not sent: Telegram asks to wait "
                              f"{_human_wait(e.seconds)}.", "warn")
                return
            except errors.RPCError as e:
                self.log.emit(f"Auto-reply to {_display_name(sender)} not sent: {e.message or e}", "warn")
                return
            self.log.emit(f"Auto-replied to {_display_name(sender)}.", "info")
        except Exception as e:   # never let a reply problem disturb the rest of the app
            self.log.emit(f"Auto-reply problem: {type(e).__name__}: {e}", "err")

    async def _on_chat_action(self, event):
        try:
            if self.me is None or not (event.user_joined or event.user_added):
                return
            cfg = section(self.settings, "welcome")
            chat_id = event.chat_id
            if not cfg["enabled"] or chat_id not in {int(c) for c in cfg["chats"]}:
                return
            users = [u for u in (await event.get_users() or [])
                     if isinstance(u, types.User) and not u.bot and not u.is_self and not u.deleted]
            if not users:
                return
            if chat_id in self._welcome_pending:      # a welcome is already waiting: join it
                self._welcome_pending[chat_id].extend(users)
            else:
                self._welcome_pending[chat_id] = list(users)
                asyncio.ensure_future(self._send_welcome(chat_id))
        except Exception as e:
            self.log.emit(f"Welcome problem: {type(e).__name__}: {e}", "err")

    async def _send_welcome(self, chat_id):
        try:
            await asyncio.sleep(WELCOME_BATCH_SECONDS)
            users = self._welcome_pending.pop(chat_id, [])
            cfg = section(self.settings, "welcome")
            if (not users or self.client is None or self.me is None or not cfg["enabled"]
                    or chat_id not in {int(c) for c in cfg["chats"]}):
                return
            unique = list({u.id: u for u in users}.values())
            names = ", ".join(f'<a href="tg://user?id={u.id}">{html.escape(u.first_name or _display_name(u))}</a>'
                              for u in unique[:WELCOME_MAX_NAMES])
            if len(unique) > WELCOME_MAX_NAMES:
                names += f" and {len(unique) - WELCOME_MAX_NAMES} others"
            entity = self._chats.get(chat_id) or await self.client.get_entity(chat_id)
            title = getattr(entity, "title", "") or ""
            body = html.escape(str(cfg["text"])).replace("{name}", names).replace("{group}", html.escape(title))
            try:
                msg = await self.client.send_message(entity, body, parse_mode="html", link_preview=False)
            except errors.SlowModeWaitError:
                self.log.emit(f"Welcome in “{title}” skipped: slow mode is on in that group.", "warn")
                return
            except (errors.ChatWriteForbiddenError, errors.ChatAdminRequiredError, errors.UserBannedInChannelError,
                    errors.ChannelPrivateError):
                self.log.emit(f"Couldn't post the welcome in “{title}”: you can't send messages there.", "warn")
                return
            except errors.FloodWaitError as e:
                self.log.emit(f"Welcome in “{title}” skipped: Telegram asks to wait {_human_wait(e.seconds)}.", "warn")
                return
            last = dict(self.settings.get("welcome_last") or {})
            previous = last.get(str(chat_id))
            if cfg["delete_previous"] and previous:
                try:
                    await self.client.delete_messages(entity, [int(previous)], revoke=True)
                except Exception:
                    pass   # already gone, or too old to delete
            last[str(chat_id)] = msg.id
            self.settings.set(welcome_last=last)
            who = "1 new member" if len(unique) == 1 else f"{len(unique)} new members"
            self.log.emit(f"Welcomed {who} in “{title}”.", "ok")
        except Exception as e:
            self.log.emit(f"Welcome problem: {type(e).__name__}: {e}", "err")
