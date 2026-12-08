"""In-app update: download the installer from the GitHub release, check it, and run it.

Only the release's own `TG-Member-Manager-Setup-<version>.exe` is used, only from this repo's release download
URL, and only if its size and SHA-256 match what GitHub lists for that file. The installer then runs silently
into this app's own folder (so the data folder next to it is kept) and opens the app again when it's done.
"""
import hashlib
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

REPO = "hengcoder9/addmember-tg"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
ASSET_RE = re.compile(r"^TG-Member-Manager-Setup-(\d+(?:\.\d+)*)\.exe$")
UPDATE_DIR = Path(tempfile.gettempdir()) / "TG-Member-Manager-update"
HEADERS = {"User-Agent": "TG-Member-Manager"}


class UpdateError(Exception):
    """Something went wrong; the message is shown to the user."""


def can_self_install():
    """Only the installed exe can update itself; running from source has nothing to install over."""
    return bool(getattr(sys, "frozen", False)) and sys.platform == "win32"


def pick_installer(release):
    """The installer file of a GitHub release (API JSON), or None."""
    tag = (release.get("tag_name") or "").lstrip("vV")
    for a in release.get("assets") or []:
        m = ASSET_RE.match(a.get("name") or "")
        url = a.get("browser_download_url") or ""
        if m and m.group(1) == tag and url.startswith(DOWNLOAD_PREFIX):
            return a
    return None


def _expected_sha256(asset):
    digest = asset.get("digest") or ""
    if digest.startswith("sha256:") and re.fullmatch(r"[0-9a-f]{64}", digest[7:]):
        return digest[7:]
    return None


def download(asset, progress=None, dest_dir=UPDATE_DIR, opener=urllib.request.urlopen):
    """Download the installer and check it. progress(done_bytes, total_bytes). Returns the file path."""
    sha = _expected_sha256(asset)
    size = int(asset.get("size") or 0)
    name = asset.get("name") or ""
    url = asset.get("browser_download_url") or ""
    if not (sha and size and ASSET_RE.match(name) and url.startswith(DOWNLOAD_PREFIX)):
        raise UpdateError("This release has no installer the app can check, so it won't install it by itself.")
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    for old in dest_dir.glob("TG-Member-Manager-Setup-*.exe*"):   # earlier downloads
        try:
            old.unlink()
        except OSError:
            pass
    part = dest_dir / (name + ".part")
    h = hashlib.sha256()
    done = 0
    try:
        with opener(urllib.request.Request(url, headers=HEADERS), timeout=30) as resp, open(part, "wb") as f:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if done > size:
                    raise UpdateError("The download is bigger than the release says. It wasn't installed.")
                if progress:
                    progress(done, size)
        if done != size:
            raise UpdateError("The download stopped before the end. Try again.")
        if h.hexdigest() != sha:
            raise UpdateError("The downloaded installer doesn't match the release's checksum. It wasn't installed.")
        final = dest_dir / name
        part.replace(final)
        return final
    except UpdateError:
        part.unlink(missing_ok=True)
        raise
    except Exception as e:
        part.unlink(missing_ok=True)
        raise UpdateError(f"Couldn't download the update ({e}). Check your connection and try again.") from e


def installer_args(installer, app_dir):
    """Silent upgrade into app_dir; /autoupdate=1 makes the installer open the app again at the end."""
    return [str(installer), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/CLOSEAPPLICATIONS",
            f"/DIR={app_dir}", "/autoupdate=1"]


def launch_installer(installer, app_dir):
    """Start the installer on its own; the app must quit right after so its files can be replaced."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(installer_args(installer, app_dir), creationflags=flags, close_fds=True,
                     cwd=str(Path(installer).parent))
