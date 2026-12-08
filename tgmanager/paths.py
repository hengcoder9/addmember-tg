"""Where the app keeps its local data (settings, Telegram session, daily counters)."""
import sys
from pathlib import Path

if getattr(sys, "frozen", False):  # packaged exe: keep data next to the exe
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = BASE_DIR / "data"
SESSIONS_DIR = DATA_DIR / "sessions"
SETTINGS_FILE = DATA_DIR / "settings.json"
USAGE_FILE = DATA_DIR / "usage.json"

for _d in (DATA_DIR, SESSIONS_DIR):
    _d.mkdir(parents=True, exist_ok=True)
