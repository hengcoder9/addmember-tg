"""Import a people list (xlsx / csv / txt) and export run results to xlsx."""
import csv
import locale
import re
import unicodedata
from pathlib import Path

# header words (matched as substrings of a normalised header cell)
USERNAME_WORDS = ("username", "user name", "user", "telegram", "handle", "tg")
PHONE_WORDS = ("phone", "mobile", "tel", "number", "contact")
NAME_WORDS = ("name", "customer", "full")
HEADER_HINTS = ("user", "phone", "name", "contact", "telegram", "handle", "mobile", "tel", "number", "customer")

_TME = re.compile(r"^(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/", re.I)
_USERNAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")
_SCI = re.compile(r"^\s*[+]?\d+(?:\.\d+)?[eE][+-]?\d+\s*$")


def _ascii_digits(text):
    """Khmer, Arabic-Indic and other Unicode digits -> 0-9."""
    return "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in text)


def clean_username(value):
    v = _TME.sub("", str(value or "").strip()).lstrip("@").strip().strip("/")
    return v if _USERNAME.match(v) else ""


def _localize(value, default_cc):
    """Local number (012 345 678) -> +855 12 345 678 when a default country code is set."""
    v = _ascii_digits(str(value or "").strip())
    cc = re.sub(r"[^0-9]", "", default_cc or "")
    if not cc or not v or v.startswith("+") or v.startswith("00") or _SCI.match(v):
        return v
    digits = re.sub(r"[^0-9]", "", v.removesuffix(".0"))
    if digits.startswith("0"):              # trunk prefix: 012 345 678
        return "+" + cc + digits.lstrip("0")
    if len(digits) < 10:                    # short local number written without the 0
        return "+" + cc + digits
    return v                                # long enough to already include a country code


def phone_problem(value, default_cc=""):
    """Why a phone value can't be used, or "" if it's fine."""
    v = _localize(value, default_cc)
    if not v:
        return "empty"
    if _SCI.match(v):
        return "Excel shortened this number (scientific notation); format the column as Text"
    digits = re.sub(r"[^0-9]", "", v.removesuffix(".0"))
    has_cc = v.startswith("+") or v.startswith("00")
    if v.startswith("00"):
        digits = digits[2:]
    if len(digits) < 8:
        return "too short"
    if not has_cc and (digits.startswith("0") or len(digits) < 10):
        return "no country code (write it like +855…, or pick a default country)"
    if len(digits) > 15:
        return "too long"
    return ""


def clean_phone(value, default_cc=""):
    """International phone as +digits, or "" if it isn't usable (see phone_problem)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(int(value))
    if phone_problem(value, default_cc):
        return ""
    v = _localize(value, default_cc)
    digits = re.sub(r"[^0-9]", "", v.removesuffix(".0"))
    if v.startswith("00"):
        digits = digits[2:]
    return "+" + digits


def _looks_like_phone(text):
    t = _ascii_digits(str(text or "").strip())
    return bool(t) and (bool(_SCI.match(t)) or bool(re.fullmatch(r"[+\d\s().-]+", t.removesuffix(".0"))))


def _norm(h):
    return re.sub(r"[_\-.:]+", " ", str(h or "").strip().lower()).strip()


def _pick(header, words, taken):
    for i, h in enumerate(header):
        if i in taken or not h:
            continue
        if any(w == h or (len(w) > 2 and w in h) for w in words):
            return i
    return None


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _rows_from_table(table, default_cc=""):
    """Returns (people, problems). problems: list of 'row N: reason'."""
    table = [[_cell(c) for c in row] for row in table]
    table = [r for r in table if any(r)]
    people, problems = [], []
    if not table:
        return people, problems

    # find a header row among the first 5 rows
    header_at = None
    for n, row in enumerate(table[:5]):
        cells = [_norm(c) for c in row]
        if any(any(h in c for h in HEADER_HINTS) for c in cells if c) and not any(
                _looks_like_phone(c) or c.startswith("@") or _TME.match(c) for c in row if c):
            header_at = n
            break

    header = [_norm(h) for h in table[header_at]] if header_at is not None else []
    taken = set()
    iu = _pick(header, USERNAME_WORDS, taken)
    if iu is not None:
        taken.add(iu)
    ip = _pick(header, PHONE_WORDS, taken)
    if ip is not None:
        taken.add(ip)
    iname = _pick(header, NAME_WORDS, taken)

    if iu is None and ip is None:
        # no usable header: first column is a username/phone, optional second column is a name
        start = 0 if header_at is None else header_at + 1
        for n, r in enumerate(table[start:], start + 1):
            first = r[0]
            name = r[1] if len(r) > 1 else ""
            if _looks_like_phone(first):
                phone = clean_phone(first, default_cc)
                if phone:
                    people.append({"username": "", "phone": phone, "name": name})
                else:
                    problems.append(f"row {n}: {phone_problem(first, default_cc)}")
                continue
            # bare words are only usernames when written as @name or a t.me link
            if first.startswith("@") or _TME.match(first):
                username = clean_username(first)
                if username:
                    people.append({"username": username, "phone": "", "name": name})
                    continue
            problems.append(f"row {n}: not a @username or phone number ({first[:30]})")
        return people, problems

    for n, r in enumerate(table[header_at + 1:], header_at + 2):
        get = lambda i: r[i] if i is not None and i < len(r) else ""
        raw_u, raw_p = get(iu), get(ip)
        username = clean_username(raw_u)
        phone = clean_phone(raw_p, default_cc) if raw_p else ""
        if not username and not phone:
            why = []
            if raw_u:
                why.append(f"“{raw_u[:30]}” isn't a valid username")
            if raw_p:
                why.append(f"phone: {phone_problem(raw_p, default_cc)}")
            problems.append(f"row {n}: " + ("; ".join(why) or "no username or phone"))
            continue
        people.append({"username": username, "phone": phone, "name": get(iname)})
    return people, problems


def _read_text(path):
    raw = Path(path).read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode(locale.getpreferredencoding(False) or "cp1252", errors="replace")


def read_people(path, default_cc=""):
    """Returns (people, problems): de-duplicated [{username, phone, name}] and rows that were skipped.
    default_cc (e.g. "+855") turns local numbers like 012 345 678 into international ones."""
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            table = list(wb.worksheets[0].iter_rows(values_only=True))
        finally:
            wb.close()
    else:
        text = _read_text(path)
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        table = list(csv.reader(text.splitlines(), dialect))
    people, problems = _rows_from_table(table, default_cc)
    seen, out = set(), []
    for p in people:
        key = p["username"].lower() or p["phone"]
        if key in seen:
            continue
        seen.add(key)
        out.append(p)
    return out, problems


_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def export_results(path, rows):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Results"
    ws.append(["#", "Name", "Username", "Phone", "User ID", "Status", "Detail", "Time"])
    for c in ws[1]:
        c.font = Font(bold=True)
    for i, r in enumerate(rows, 1):
        values = [i, r.get("name", ""), r.get("username", ""), r.get("phone", ""),
                  r.get("user_id", ""), r.get("status", ""), r.get("detail", ""), r.get("time", "")]
        ws.append([_ILLEGAL.sub("", v) if isinstance(v, str) else v for v in values])
        for c in ws[ws.max_row]:
            if isinstance(c.value, str) and c.value[:1] in ("=", "+", "-", "@"):
                c.data_type = "s"  # keep as text, never a formula
    for col, width in zip("ABCDEFGH", (6, 28, 22, 18, 14, 16, 48, 20)):
        ws.column_dimensions[col].width = width
    wb.save(path)


def export_table(path, sheet, headers, rows, widths=None):
    """Save rows as .xlsx (or .csv when the path ends in .csv). Text that looks like a formula stays text."""
    path = str(path)
    clean = [[_ILLEGAL.sub("", v) if isinstance(v, str) else v for v in r] for r in rows]
    if path.lower().endswith(".csv"):
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(headers)
            for r in clean:
                w.writerow(["'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v for v in r])
        return
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = sheet[:31]
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in clean:
        ws.append(r)
        for c in ws[ws.max_row]:
            if isinstance(c.value, str) and c.value[:1] in ("=", "+", "-", "@"):
                c.data_type = "s"
    for i, width in enumerate(widths or [], 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = width
    wb.save(path)
