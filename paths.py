"""Locate Dashboard user data and Android SDK Platform-Tools on the host."""
import os
from pathlib import Path
import shutil
import sys


ROOT = Path(__file__).resolve().parent


def app_data_dir():
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Dashboard"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local") / "Dashboard"
    data_home = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    if not data_home.is_absolute():
        data_home = home / ".local" / "share"
    return data_home / "cleanyourtv-dashboard"


def find_adb():
    windows = sys.platform == "win32"
    executable = "adb.exe" if windows else "adb"
    tools = Path("platform-tools") / executable
    candidates = [os.environ.get("DASHBOARD_ADB"), ROOT / tools, shutil.which(executable)]
    for key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.environ.get(key):
            candidates.append(Path(os.environ[key]) / tools)
    if sys.platform == "darwin":
        data = app_data_dir()
        try:
            saved = (data / "adb-path").read_text(encoding="utf-8").strip()
            candidates.append(saved)
        except (OSError, UnicodeError):
            pass
        candidates.extend([
            data / tools,
            data / "vendor" / "platform-tools-37.0.3" / executable,
            Path.home() / "Library" / "Android" / "sdk" / tools,
            "/opt/homebrew/bin/adb",
            "/usr/local/bin/adb",
        ])
    elif windows:
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        candidates.append(local / "Android" / "Sdk" / tools)
    else:
        candidates.append(Path.home() / "Android" / "Sdk" / tools)
    for value in candidates:
        if value:
            path = Path(value).expanduser()
            if path.is_file() and os.access(path, os.X_OK):
                return str(path.resolve())
    return None
