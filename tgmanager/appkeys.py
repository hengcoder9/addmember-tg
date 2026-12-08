"""Telegram app keys (api_id / api_hash).

Telegram gives every program that logs in to it one pair of app keys. They belong to the
program, not to the person logging in. Put this build's keys in tgmanager/appkeys_local.py
(git-ignored; copy appkeys_local.example.py) and everyone who uses the app logs in with only a
QR code or their phone number: they never see or type an API ID.

Keys saved from the in-app "App keys" screen (data/settings.json) take priority over these.
"""
try:
    from .appkeys_local import API_HASH, API_ID
except ImportError:  # no local keys: the app asks for them once on the App keys screen
    API_ID = 0
    API_HASH = ""


def api_credentials(settings):
    """(api_id, api_hash) to use, or None when no keys are set anywhere."""
    sid = str(settings.get("api_id") or "").strip()
    shash = str(settings.get("api_hash") or "").strip()
    if sid.isdigit() and len(shash) >= 20:
        return int(sid), shash
    if API_ID and len(API_HASH) >= 20:
        return int(API_ID), API_HASH
    return None
