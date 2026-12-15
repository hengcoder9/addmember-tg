"""Store Posts: your own Telegram bot posts your sale posts into your channel on a schedule.

Uses the Telegram Bot API over HTTPS (no extra packages). The bot must be an admin of the channel with the
"Post messages" right. Posting happens only while the app is open. The bot token is kept in data/settings.json
on this computer and never written to the log.
"""
import datetime
import http.client
import json
import mimetypes
import re
import threading
import time
import urllib.error
import urllib.request
import uuid

from PySide6.QtCore import QObject, Signal

API = "https://api.telegram.org/bot{token}/{method}"
TEXT_MAX = 4096        # Bot API limits, in UTF-16 units
CAPTION_MAX = 1024
PHOTO_MAX_BYTES = 10 * 1024 * 1024
GRACE_MINUTES = 60     # a time missed while the app was closed is still posted if it's at most this late
MAX_RETRY_AFTER = 60   # if Telegram asks to wait longer than this, give up on this post

_TOKEN_RE = re.compile(r"^\d{5,12}:[A-Za-z0-9_-]{30,}$")
_TIME_RE = re.compile(r"^([01]?\d|2[0-3])[:.]([0-5]\d)$")


def utf16_len(text):
    return len(text.encode("utf-16-le")) // 2


def token_ok(token):
    return bool(_TOKEN_RE.match((token or "").strip()))


def parse_channel(text):
    """-100123… / @name / t.me/name -> chat id (int) or "@name"; None if it doesn't look like a channel."""
    t = (text or "").strip()
    if re.fullmatch(r"-?\d{5,20}", t):
        return int(t)
    m = re.fullmatch(r"(?:https?://)?(?:t\.me|telegram\.me)/c/(\d{5,15})(?:/\d+)?/?", t, re.I)
    if m:                                    # a private channel's post link: t.me/c/<id>/<post>
        return int("-100" + m.group(1))
    m = re.fullmatch(r"(?:https?://)?(?:t\.me|telegram\.me)/(?:s/)?([A-Za-z]\w{3,31})(?:/\d+)?/?", t, re.I) or \
        re.fullmatch(r"@?([A-Za-z]\w{3,31})", t)
    return f"@{m.group(1)}" if m else None


def parse_times(text):
    """"9:00, 13:30 19:00" -> (["09:00", "13:30", "19:00"], [bad parts])."""
    good, bad = [], []
    for part in re.split(r"[,\s;]+", text or ""):
        if not part:
            continue
        m = _TIME_RE.match(part)
        if m:
            t = f"{int(m.group(1)):02d}:{m.group(2)}"
            if t not in good:
                good.append(t)
        else:
            bad.append(part)
    return sorted(good), bad


def due_slot(times, now, posted, grace=GRACE_MINUTES):
    """The slot ("YYYY-MM-DD HH:MM") to post now, or None. Only the latest missed time counts, so opening the app
    late posts once, not once per missed time. `posted` holds slots already done."""
    best = None
    for day in (now.date() - datetime.timedelta(days=1), now.date()):   # a 23:50 slot seen at 00:10
        for t in times:
            h, m = map(int, t.split(":"))
            at = datetime.datetime.combine(day, datetime.time(h, m))
            if at <= now <= at + datetime.timedelta(minutes=grace):
                key = at.strftime("%Y-%m-%d %H:%M")
                if best is None or key > best:
                    best = key
    return best if best and best not in posted else None


def next_time(times, now):
    """The next scheduled datetime after now, or None."""
    for day in (now.date(), now.date() + datetime.timedelta(days=1)):
        for t in sorted(times):
            h, m = map(int, t.split(":"))
            at = datetime.datetime.combine(day, datetime.time(h, m))
            if at > now:
                return at
    return None


class BotApiError(Exception):
    def __init__(self, description, code=0, retry_after=0, network=False, ambiguous=False):
        super().__init__(description)
        self.description, self.code, self.retry_after = description, code, retry_after
        self.network = network       # no usable answer from Telegram (try again later)
        self.ambiguous = ambiguous   # the request may have reached Telegram: a post may have gone out


class BotApi:
    def __init__(self, token, timeout=60):
        self.token = (token or "").strip()
        self.timeout = timeout

    def _scrub(self, text):
        return str(text).replace(self.token, "<token>") if self.token else str(text)

    def call(self, method, params=None, photo=None):
        """photo: (filename, bytes) to upload as "photo"."""
        url = API.format(token=self.token, method=method)
        params = {k: v for k, v in (params or {}).items() if v is not None}
        if photo:
            boundary = uuid.uuid4().hex
            parts = []
            for k, v in params.items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n'.encode()
                             + (v if isinstance(v, str) else json.dumps(v)).encode("utf-8") + b"\r\n")
            name, data = photo
            ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="photo"\r\n'
                         f'Content-Type: {ctype}\r\n\r\n'.encode() + data + b"\r\n")
            parts.append(f"--{boundary}--\r\n".encode())
            body, ctype = b"".join(parts), f"multipart/form-data; boundary={boundary}"
        else:
            body, ctype = json.dumps(params).encode("utf-8"), "application/json"
        req = urllib.request.Request(url, data=body, headers={"Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                answer = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                answer = json.loads(e.read().decode("utf-8"))
            except (ValueError, OSError, http.client.HTTPException):
                raise BotApiError(self._scrub(f"Telegram answered HTTP {e.code}"), e.code,
                                  network=e.code >= 500, ambiguous=e.code >= 500) from None
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
            reason = getattr(e, "reason", e)
            # a timeout or a connection cut mid-answer may come after Telegram already took the request;
            # "can't connect" (no internet, DNS, refused) means nothing was sent
            ambiguous = isinstance(reason, (TimeoutError, ConnectionResetError, ConnectionAbortedError,
                                            http.client.HTTPException, ValueError))
            raise BotApiError(self._scrub(f"Couldn't reach Telegram ({reason}). Check your internet."),
                              network=True, ambiguous=ambiguous) from None
        if not answer.get("ok"):
            params_ = answer.get("parameters") or {}
            raise BotApiError(self._scrub(answer.get("description") or "Telegram refused"),
                              answer.get("error_code", 0), int(params_.get("retry_after") or 0))
        return answer.get("result")


def explain(e):
    """A plain-words reason for a Bot API error."""
    d = (e.description or "").lower()
    if e.network:
        return e.description
    if "pin" in d and ("right" in d or "admin" in d):
        return "Not pinned: give the bot the “Edit messages of others” admin right in the channel to pin posts."
    if "can't be deleted" in d or "can not be deleted" in d:
        return "Telegram lets bots delete only posts younger than 48 hours; delete the old one by hand."
    if any(k in d for k in ("photo_invalid", "image_process_failed", "wrong file", "photo_ext", "too big",
                            "photo_save_file_invalid", "wrong type of the web page content")):
        return "Telegram didn't accept this photo (size or shape). Use a normal JPG/PNG photo."
    if e.code == 401 or "unauthorized" in d:
        return "The bot token is wrong or was revoked. Copy it again from @BotFather."
    if "chat not found" in d:
        return "Channel not found. Use the channel's @username or its -100… id, and add the bot to the channel."
    if "not enough rights" in d or "need administrator rights" in d or "have no rights" in d or e.code == 403:
        return ("The bot can't post there. In the channel: Administrators → Add admin → your bot, "
                "with “Post messages” on.")
    if e.code == 429:
        return f"Telegram asks the bot to wait {e.retry_after}s before posting again."
    return e.description


# post problems that won't go away by trying the same post again (the rotation moves on to the next post)
_POST_PROBLEMS = ("photo", "image", "message is too long", "text is too long", "caption is too long",
                  "message text is empty", "wrong file", "too big")


class BotPoster(QObject):
    """Talks to the Bot API on a background thread; results come back as signals (queued to the GUI).
    Every job ends with exactly one tested/posted signal, sent after the job counts as finished (busy() False)."""
    log = Signal(str, str)              # text, level
    tested = Signal(bool, str)          # ok, message
    posted = Signal(bool, str, object)  # ok, message, {slot, post_id, message_ids, undeleted, chat, bot,
                                        #                maybe (sent with no answer), post_problem}

    def __init__(self, api_factory=BotApi):
        super().__init__()
        self._api_factory = api_factory
        self._busy = threading.Lock()

    def busy(self):
        return self._busy.locked()

    def wait_idle(self, seconds):
        """Wait up to `seconds` for a running job (used when the window closes)."""
        if self._busy.acquire(timeout=seconds):
            self._busy.release()
            return True
        return False

    def _start(self, fn, on_crash, *args):
        if not self._busy.acquire(blocking=False):
            return False

        def run():
            try:
                result = fn(*args)
            except Exception as e:   # never leave the window waiting for an answer
                result = on_crash(type(e).__name__)
            finally:
                self._busy.release()
            signal, values = result
            signal.emit(*values)
        threading.Thread(target=run, daemon=True).start()
        return True

    # --- check the token and channel
    def test(self, token, channel, need_pin=False):
        return self._start(self._test, lambda err: (self.tested, (False, f"Unexpected error ({err}).")),
                           token, channel, need_pin)

    def _test(self, token, channel, need_pin):
        api = self._api_factory(token)
        try:
            me = api.call("getMe")
            chat = api.call("getChat", {"chat_id": channel})
            member = api.call("getChatMember", {"chat_id": channel, "user_id": me["id"]})
        except BotApiError as e:
            return self.tested, (False, explain(e))
        title = chat.get("title") or chat.get("username") or str(channel)
        status = member.get("status")
        if chat.get("type") == "channel":
            ok = status == "creator" or (status == "administrator" and member.get("can_post_messages", False))
            pin_ok = status == "creator" or member.get("can_edit_messages", False)
        else:
            if status in ("creator", "administrator"):
                ok = True
            elif status == "restricted":
                ok = bool(member.get("can_send_messages"))
            else:
                ok = status == "member" and (chat.get("permissions") or {}).get("can_send_messages", True)
            pin_ok = status == "creator" or member.get("can_pin_messages", False)
        name = f"@{me.get('username')}"
        if not ok:
            return self.tested, (False, f"{name} is in “{title}” but can't post. Make it an admin with "
                                        f"“Post messages” on.")
        if need_pin and not pin_ok:
            return self.tested, (True, f"{name} can post in “{title}”, but can't pin: give it the “Edit messages "
                                       f"of others” (pin) right, or turn off “Pin each new post”.")
        return self.tested, (True, f"{name} can post in “{title}”.")

    # --- post one store post
    def post(self, token, channel, post, options, slot=None):
        """post: {"id", "text", "photo" (path or "")}. options: silent, pin, delete_ids (old message ids)."""
        info = {"slot": slot, "post_id": post.get("id"), "message_ids": [], "undeleted": [],
                "chat": str(channel), "bot": token.split(":")[0], "maybe": False, "post_problem": False,
                "retry": False}
        return self._start(self._post, lambda err: (self.posted, (False, f"Unexpected error ({err}).", info)),
                           token, channel, dict(post), dict(options), info)

    def _post(self, token, channel, post, options, info):
        api = self._api_factory(token)
        text = (post.get("text") or "").strip()
        photo = post.get("photo") or ""
        old_ids = [int(m) for m in options.get("delete_ids") or []]
        info["undeleted"] = list(old_ids)   # until deleted
        data = None
        if photo:
            try:
                with open(photo, "rb") as f:
                    data = f.read(PHOTO_MAX_BYTES + 1)
            except OSError:
                info["post_problem"] = True
                return self.posted, (False, "The post's photo file is missing. Edit the post and choose it again.",
                                     info)
            if len(data) > PHOTO_MAX_BYTES:
                info["post_problem"] = True
                return self.posted, (False, "The photo is larger than 10 MB. Choose a smaller one.", info)
        if not text and data is None:
            info["post_problem"] = True
            return self.posted, (False, "This post is empty.", info)
        common = {"chat_id": channel, "disable_notification": bool(options.get("silent"))}
        try:
            if data is not None:
                caption_fits = utf16_len(text) <= CAPTION_MAX
                msg = self._send(api, "sendPhoto", {**common, "caption": text if caption_fits else None},
                                 photo=(photo, data))
                info["message_ids"].append(msg["message_id"])
                if text and not caption_fits:     # long text: photo first, then the text as its own message
                    msg2 = self._send(api, "sendMessage", {**common, "text": text})
                    info["message_ids"].append(msg2["message_id"])
            else:
                msg = self._send(api, "sendMessage", {**common, "text": text})
                info["message_ids"].append(msg["message_id"])
        except BotApiError as e:
            if e.ambiguous or (e.network and info["message_ids"]):
                info["maybe"] = True   # it may be in the channel already, so don't send it again
                return self.posted, (False, f"{explain(e)} The post may have gone out; check the channel.", info)
            if e.network:
                info["retry"] = True   # nothing was sent: try again in a few minutes
                return self.posted, (False, explain(e), info)
            info["post_problem"] = any(k in (e.description or "").lower() for k in _POST_PROBLEMS)
            if info["message_ids"]:   # the photo went out but its text didn't
                return self.posted, (True, f"Posted the photo, but not its text: {explain(e)}", info)
            return self.posted, (False, explain(e), info)
        notes = []
        for mid in old_ids:
            try:
                self._send(api, "deleteMessage", {"chat_id": channel, "message_id": mid})
                info["undeleted"].remove(mid)
            except BotApiError as e:
                d = (e.description or "").lower()
                if "not found" in d or "can't be deleted" in d or "can not be deleted" in d:
                    info["undeleted"].remove(mid)   # gone already, or too old for a bot: stop trying
                if "not found" not in d:
                    notes.append(f"previous post not deleted ({explain(e)})")
        if options.get("pin"):
            try:
                self._send(api, "pinChatMessage", {"chat_id": channel, "message_id": info["message_ids"][0],
                                                   "disable_notification": True})
            except BotApiError as e:
                notes.append(explain(e) if "pin" in explain(e).lower() else f"not pinned ({explain(e)})")
        return self.posted, (True, "Posted" + (f"; {'; '.join(dict.fromkeys(notes))}" if notes else "") + ".", info)

    @staticmethod
    def _send(api, method, params, photo=None):
        """Sends, waiting once if Telegram asks for a short pause (429)."""
        try:
            return api.call(method, params, photo=photo)
        except BotApiError as e:
            if e.code == 429 and 0 < e.retry_after <= MAX_RETRY_AFTER:
                time.sleep(e.retry_after + 1)
                return api.call(method, params, photo=photo)
            raise
