"""Build the Windows installer: dist\\installer\\TG-Member-Manager-Setup-<version>.exe

    .venv\\Scripts\\python packaging\\build.py

Steps: make the icon -> PyInstaller (one folder, no console) -> Inno Setup (ISCC).
Needs: pip install pyinstaller, and Inno Setup 6 (winget install JRSoftware.InnoSetup).
"""
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
DIST = ROOT / "dist"
APP_NAME = "TG Member Manager"
sys.path.insert(0, str(ROOT))


def version():
    from tgmanager import __version__
    return __version__


def make_icon(path):
    """Multi-size .ico (PNG entries) of the app's round "TG" badge."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QGuiApplication
    from tgmanager.ui.widgets import avatar_pixmap

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 (needed for QPixmap)
    sizes = (16, 24, 32, 48, 64, 128, 256)
    blobs = []
    for s in sizes:
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        avatar_pixmap(None, "TG", s).save(buf, "PNG")
        blobs.append(bytes(buf.data()))
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = b""
    for s, blob in zip(sizes, blobs):
        dim = 0 if s >= 256 else s
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + entries + b"".join(blobs))


def find_iscc():
    for p in (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Inno Setup 6/ISCC.exe",
              Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
              Path(r"C:\Program Files\Inno Setup 6\ISCC.exe")):
        if p.exists():
            return p
    found = shutil.which("ISCC")
    if found:
        return Path(found)
    sys.exit("Inno Setup 6 not found. Install it with:  winget install JRSoftware.InnoSetup")


def main():
    ver = version()
    print(f"== Building {APP_NAME} {ver}")
    icon = BUILD / "icon.ico"
    make_icon(icon)

    print("== PyInstaller")
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
        "--name", APP_NAME, "--icon", str(icon),
        "--add-data", f"{ROOT / 'tgmanager' / 'ui' / 'assets'}{os.pathsep}tgmanager/ui/assets",
        "--collect-submodules", "qrcode",
        "--exclude-module", "tkinter", "--exclude-module", "unittest",
        "--distpath", str(DIST), "--workpath", str(BUILD / "pyinstaller"), "--specpath", str(BUILD),
        str(ROOT / "main.py"),
    ], check=True, cwd=ROOT)

    print("== Inno Setup")
    subprocess.run([str(find_iscc()), f"/DAppVersion={ver}", str(ROOT / "packaging" / "installer.iss")],
                   check=True, cwd=ROOT / "packaging")
    out = DIST / "installer" / f"TG-Member-Manager-Setup-{ver}.exe"
    print(f"\nDone: {out}  ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
