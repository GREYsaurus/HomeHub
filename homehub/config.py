"""Settings and secrets storage.

Non-secret settings live in a JSON file in the user's app-data folder.
Passwords go into the Windows Credential Manager through `keyring`.
Blink keeps only its refresh tokens on disk (never your Blink password).
"""

import json
import os
from pathlib import Path

try:
    import keyring
except Exception:  # keyring missing or no backend available
    keyring = None

APP_NAME = "HomeHub"
_KEYRING_SERVICE = "HomeHub"


def data_dir() -> Path:
    base = os.environ.get("APPDATA") or os.path.join(Path.home(), ".config")
    path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(Path.home(), ".cache")
    path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def clips_cache_dir() -> Path:
    path = cache_dir() / "clips"
    path.mkdir(parents=True, exist_ok=True)
    return path


def saved_clips_dir() -> Path:
    videos = Path.home() / "Videos"
    path = (videos if videos.exists() else Path.home()) / "HomeHub Clips"
    path.mkdir(parents=True, exist_ok=True)
    return path


SETTINGS_FILE = data_dir() / "settings.json"
BLINK_TOKEN_FILE = data_dir() / "blink_tokens.json"

DEFAULTS = {
    "tplink_username": "",
    "kasa_hosts": [],          # manual IPs, for lights discovery can't find
    "kasa_poll_seconds": 5,
    "blink_refresh_seconds": 30,
    "clip_days": 7,
    "room_names": {},          # device id -> custom room label
    "hidden_devices": [],
}


def load_settings() -> dict:
    data = dict(DEFAULTS)
    if SETTINGS_FILE.exists():
        try:
            data.update(json.loads(SETTINGS_FILE.read_text("utf-8")))
        except (OSError, ValueError):
            pass
    return data


def save_settings(data: dict) -> None:
    SETTINGS_FILE.write_text(json.dumps(data, indent=2), "utf-8")


def get_secret(name: str) -> str | None:
    if keyring is None:
        return None
    try:
        return keyring.get_password(_KEYRING_SERVICE, name)
    except Exception:
        return None


def set_secret(name: str, value: str | None) -> None:
    if keyring is None:
        return
    try:
        if value:
            keyring.set_password(_KEYRING_SERVICE, name, value)
        else:
            keyring.delete_password(_KEYRING_SERVICE, name)
    except Exception:
        pass


def load_blink_tokens() -> dict | None:
    if not BLINK_TOKEN_FILE.exists():
        return None
    try:
        return json.loads(BLINK_TOKEN_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        return None


def save_blink_tokens(data: dict | None) -> None:
    if not data:
        BLINK_TOKEN_FILE.unlink(missing_ok=True)
        return
    safe = {k: v for k, v in data.items() if k != "password"}
    BLINK_TOKEN_FILE.write_text(json.dumps(safe, indent=2), "utf-8")
