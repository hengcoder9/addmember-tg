# TG Member Manager

A Windows desktop app (Python, PySide6 and Telethon) for growing **your own** Telegram group or channel
with people who **agreed to join**: your customers, your contacts, and people who asked to join.

## Download

**[⬇ Download the latest Windows installer](https://github.com/hengcoder9/addmember-tg/releases/latest)**:
open the page and click `TG-Member-Manager-Setup-<version>.exe` under **Assets**.

It installs for your Windows user only (no admin prompt), with Start menu and desktop shortcuts. You don't
need Python. On the first start the app asks once for your Telegram app keys (see [First-time setup](#first-time-setup)).
Windows SmartScreen may warn that the app is unrecognized, because it isn't code-signed: click
**More info → Run anyway**.

| Tab | What it does |
|---|---|
| **Members** | Import an Excel/CSV list of people who agreed to join → **Check list** shows each person's Telegram name and photo → **Start adding** adds them to your group one at a time, with a wait between adds and a daily cap. Live table (Ready / Done / Already member / Privacy / Link sent / Skipped / Failed), counters, progress bar, log, **Export results** to Excel. |
| **Join Requests** | People who opened an "approval needed" invite link. Approve / decline selected, or all. |
| **Invite Links** | Make one tracked link per place you share it (Facebook ad, TikTok, page post…). "Joined" shows how many people came from each link. Copy, revoke or delete, or **Post to my group…**: post the link with your own message in a group or channel you run, and pin it, schedule it (once or daily for up to 30 days), or post it **every day** until you stop it (Telegram always has the next 7 days scheduled, so it posts even when the app is closed). Optionally delete each post after 1–30 days. |
| **Referrals** | Give each helper or partner their own invite link. A leaderboard shows how many people each one brought, and who joined. Post a link to your group, export to Excel. |
| **Group Members** | The member list of a group or channel you're an admin of: name, username, ID, role (owner / admin / member / bot) and when they joined. Search, hide bots or deleted accounts, and **Export to Excel** (or CSV) as a backup. Telegram may list only part of very large groups and channels; the tab shows how many it got out of the total. **Hide members** switches Telegram's setting that lets members see only the admins (groups with 100+ members). |
| **Auto Reply** | Reply once to people who send your account a private message (optionally only for certain words, at most once per person per day, never to bots or your contacts), and welcome new members in groups you choose, with one tagged message per batch of joins. Works while the app is open. |
| **Account** | Log in with your Telegram account by QR code or phone number. Keep up to 3 of your own accounts and switch between them. |
| **Settings** | Wait between adds, daily maximum, when to stop on a long Telegram wait, default country for local numbers, the invite-link message, daily posts and auto-delete rules for your posts, the data folder, which app keys are in use, and **Check for updates**. |

What the app does **not** do, on purpose: copy members out of other people's groups, rotate several accounts,
or choose people by online status. Telegram treats those as spam, and they get accounts banned.

## Run it

Double-click **`run.bat`**. The first time, it creates `.venv` and installs the packages (needs Python 3.10+).

Or from PowerShell:

```powershell
py -3 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python main.py
```

## First-time setup

1. Open <https://my.telegram.org/apps>, log in with your phone, create an app (any name).
2. On the app's **App keys** screen paste **App api_id** and **App api_hash**, then press **Save and continue**.
   This is asked only once (builds with keys built in skip it).
3. Log in: scan the QR code with Telegram on your phone (**Settings → Devices → Link Desktop Device**), or
   choose **Phone number**, type it (`+855…`) and enter the code Telegram sends you, plus your two-step
   password if you have one.

Everything (settings, login session, daily counters) stays on this PC in the `data\` folder.
**Don't share `data\sessions\`.** Anyone with that file is logged in as you.

## The list file

Excel (`.xlsx`) or CSV with a header row. Column names it understands:

| username | phone | name |
|---|---|---|
| @sokdara | | Sok Dara |
| | +85512345678 | Kim Sreyneang |

`username` also accepts `t.me/name` links. Header names are matched loosely ("Telegram Username", "Mobile No." …).
A file with no header works too: one `@username` or `+855…` phone per line (bare words are ignored, so a stray
header can't become a username). Phones need a country code (`+855…` or `855…`); Khmer digits are fine. If Excel shows
a number like `8.55E+11`, format the column as **Text** and re-type it. Skipped rows are listed when you import.
Duplicates are removed. See `sample_list.csv`.

People looked up **by phone** are saved to your Telegram contacts. That's how Telegram finds an account
from a number.

### Collect a list with a sign-up form

Don't have a list yet? **[Make a Google sign-up form](signup_form/README.md)**: one script, run once in your
Google account, creates a form where people leave their name and phone number and tick *"Yes, add me to …"*.
Share the form's link on your page, ads and chats. The answers sheet downloads as CSV or Excel and imports with
**Import list** as it is, so you only add people who asked to join. In the app, **Members → Sign-up form…**
walks you through it: it fills your group's name into the script, copies it, opens Google Apps Script, and
imports the answers.

## Adding: how it behaves

- **Start adding** only works after you tick *"Everyone on this list agreed to be added to my group"*.
- People already in the group are skipped (**Already member**) and don't count toward the daily cap.
- **Privacy**: the person's Telegram settings don't allow being added. If you tick *"send them the invite link
  instead"*, they get your message with the group link (edit the text with **Edit message…**, using `{name}`,
  `{group}` and `{link}`).
- **Wait between adds** (default 30 s, minimum 10 s) and **Max per day** (default 40) are per account.
  Every add request (even a refused one) and every invite link sent counts toward the daily maximum. The count
  is saved, so it survives restarts. Only one copy of the app can run at a time.
- If Telegram asks to wait (FLOOD_WAIT), the app waits and retries. If the wait is longer than 15 minutes, it
  stops and leaves the rest **Ready** for later.
- If Telegram says the account is limited (**PEER_FLOOD**), the app stops right away. Stop for the day;
  continuing makes the limit longer.
- If the group is full, or you lost the right to add people, the app also stops. The person it was on stays
  **Ready**, so they're tried on the next run.

A slower pace and a smaller daily cap are safer. A new account, or one that adds many people at once, gets
limited faster.

## Files

```
main.py                    entry point
tgmanager/worker.py        Telegram logic (background thread + asyncio)
tgmanager/listio.py        import list / export results
tgmanager/store.py         settings + daily counter (data/*.json)
tgmanager/ui/              PySide6 windows and tabs (theme.py = colours)
```

## Build the Windows installer

PyInstaller is included in `requirements.txt`. The build also needs Inno Setup 6
(`winget install JRSoftware.InnoSetup`). Then:

```powershell
.venv\Scripts\python packaging\build.py
```

Output: `dist\installer\TG-Member-Manager-Setup-<version>.exe` (version is in `tgmanager\__init__.py`).
It installs per user (no admin prompt) to `%LOCALAPPDATA%\Programs\TG Member Manager`, adds Start menu /
desktop shortcuts and an Installed apps entry. The app's `data` folder (login, settings, counters) sits next to
the exe; upgrades keep it, and the uninstaller asks whether to delete it. To skip the App keys screen for
everyone who installs it, copy `tgmanager\appkeys_local.example.py` to `tgmanager\appkeys_local.py`
(git-ignored) and put your keys there before building.

Keys built into an installer can be pulled out of it, so only share that build with people you trust.
For a public download (for example a GitHub release), build without them:

```powershell
.venv\Scripts\python packaging\build.py --no-keys
```

Output: `dist\installer-public\TG-Member-Manager-Setup-<version>.exe`. People who install it enter their own
API ID and hash once, on the App keys screen.
