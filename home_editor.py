"""Read and edit CleanYourTV's config.json overlay on an already paired TV."""
import base64
import binascii
import hashlib
import json
import re
import secrets
import tempfile
import threading
from pathlib import Path

from launcher_target import find_launcher

MAX_CONFIG = 65536
PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")
STOCK_DOCK = ["com.netflix.ninja", "com.amazon.amazonvideo.livingroom", "com.google.android.youtube.tv", "in.startv.hotstar"]


def field(key, label, group, kind, default, **options):
    return dict(key=key, label=label, group=group, type=kind, default=default, **options)


FIELDS = [
    field("columns", "Tiles per row", "Layout", "integer", 4, min=1, max=8),
    field("rows_below_dock", "Rows visible below the dock", "Layout", "integer", 0, min=0, max=3),
    field("background_color", "Background colour", "Layout", "color", "#000000"),
    field("cinematic_home", "Cinematic shelf", "Layout", "boolean", False),
    field("show_greeting", "Show greeting", "Header", "boolean", True),
    field("greeting_name", "Name in greeting", "Header", "text", ""),
    field("clock_format", "Clock format", "Header", "select", "system", options=["system", "12", "24"]),
    field("date_below_clock", "Date below clock", "Header", "boolean", False),
    field("header_white", "Bright date text", "Header", "boolean", False),
    field("top_menu", "Combine top actions in one menu", "Header", "boolean", False),
    field("show_inputs_pill", "Show Inputs button", "Header", "boolean", True),
    field("show_network_pill", "Show network button", "Header", "boolean", True),
    field("dock_apps", "Pinned apps in order", "Dock", "packages", STOCK_DOCK),
    field("app_labels", "Custom app names", "Dock", "labels", []),
    field("fill_dock", "Fill empty dock slots", "Dock", "boolean", True),
    field("dock_row", "Separate dock row", "Dock", "boolean", True),
    field("dock_band", "Show dock background", "Dock", "boolean", True),
    field("dock_glass", "Glass dock background", "Dock", "boolean", False),
    field("dock_title", "Show focused app title", "Dock", "boolean", True),
    field("always_show_names", "Always show tile names", "Dock", "boolean", False),
    field("glass_style", "Focus highlight", "Dock", "select", "glass", options=["glass", "rim", "halo"]),
    field("wallpaper", "Show wallpaper", "Wallpaper", "boolean", True),
    field("wallpaper_rotation_minutes", "Minutes per wallpaper (0 for a single image)", "Wallpaper", "integer", 0, min=0, max=1440),
    field("wallpaper_order", "Wallpaper order", "Wallpaper", "select", "shuffle", options=["shuffle", "sequential"]),
    field("wallpaper_dim", "Wallpaper dimming (%)", "Wallpaper", "integer", 0, min=0, max=90),
    field("wallpaper_captions", "Show image captions", "Wallpaper", "boolean", False),
    field("animations", "Animate Home", "Motion", "boolean", True),
    field("reduced_motion", "Reduce motion", "Motion", "boolean", False),
    field("ambient_glow", "Ambient glow", "Motion", "boolean", True),
    field("home_idle_clock_minutes", "Minutes before Home clock (0 for off)", "Screensaver", "integer", 0, min=0, max=1440),
    field("clock_glow", "Clock glow", "Screensaver", "boolean", True),
    field("clock_wallpaper", "Show wallpaper behind clock", "Screensaver", "boolean", False),
    field("clock_wallpaper_dim", "Clock wallpaper dimming (%)", "Screensaver", "integer", 50, min=0, max=90),
    field("back_opens_clock", "Back opens clock from Home", "Screensaver", "boolean", False),
]
BY_KEY = {f["key"]: f for f in FIELDS}


def validate(f, value):
    kind = f["type"]
    if kind == "boolean":
        valid = type(value) is bool
    elif kind == "integer":
        valid = type(value) is int and f["min"] <= value <= f["max"]
    elif kind == "select":
        valid = isinstance(value, str) and value in f["options"]
    elif kind == "color":
        valid = isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value)
    elif kind == "text":
        valid = isinstance(value, str) and len(value) <= 80 and all(c.isprintable() for c in value)
    else:
        valid = isinstance(value, list) and len(value) <= 160
        unique = set()
        for v in value if valid else ():
            if not isinstance(v, str):
                valid = False
                break
            package, sep, label = v.partition("=")
            if (not PACKAGE.fullmatch(package) or len(package) > 255 or package in unique or
                    (kind == "labels" and (not sep or not label.strip() or len(label) > 80 or not label.isprintable())) or
                    (kind == "packages" and sep)):
                valid = False
                break
            unique.add(package)
    if not valid:
        raise ValueError("Invalid value for " + f["label"] + ".")
    return value


def parse_config(raw):
    if raw is None:
        return {}
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate JSON key")
        return result
    def bad_number(_value):
        raise ValueError("Invalid JSON number")
    try:
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=bad_number)
        # Reject overflowing numeric literals (such as 1e1000) before a rewrite.
        json.dumps(result, allow_nan=False)
        if not isinstance(result, dict):
            raise ValueError("Not a JSON object")
        return result
    except (ValueError, UnicodeDecodeError, RecursionError) as error:
        raise ValueError("The existing theme is not a valid UTF-8 JSON object. Repair it before editing Home.") from error


def digest(raw):
    return "absent" if raw is None else hashlib.sha256(raw).hexdigest()


def revision(scope, raw):
    return hashlib.sha256(("\0".join(scope) + "\0" + digest(raw)).encode()).hexdigest()


def list_apps(adb):
    try:
        output = adb("shell", "cmd", "package", "query-activities", "--brief", "--components",
                     "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LEANBACK_LAUNCHER")
    except (ValueError, RuntimeError):
        return []
    packages = {line.strip().split("/", 1)[0] for line in output.splitlines()
                if "/" in line and PACKAGE.fullmatch(line.strip().split("/", 1)[0])}
    return [{"package": p, "label": p} for p in sorted(packages)]


class Overlay:
    """A bounded config overlay at the selected user's actual launcher package."""
    def __init__(self, adb, pkg, user, legacy):
        if not PACKAGE.fullmatch(pkg) or not re.fullmatch(r"[0-9]+", user):
            raise ValueError("Invalid launcher or Android user.")
        self.adb = adb
        self.pkg = pkg
        self.user = user
        self.legacy = legacy
        self.uri = "content://" + pkg + ".theme/config.json"
        self.folder = "/storage/emulated/" + user + "/Android/data/" + pkg + "/files"

    def shell(self, script):
        return self.adb("shell", script, timeout=18)

    def setup(self):
        if self.legacy:
            # Pre-Android 10 'content write' is unavailable. Use shared external
            # storage only when this shell can actually inspect and update it.
            read = """
  if [ ! -d "$folder" ] || [ ! -r "$folder" ] || [ ! -w "$folder" ]; then echo unavailable; return; fi
  if [ ! -e "$folder/config.json" ]; then echo absent; return; fi
  head -c 65537 "$folder/config.json" > "$tmp/current" || { echo unavailable; return; }
"""
        else:
            read = """
  content read --user "$user" --uri "$uri" 2>"$tmp/error" | head -c 65537 >"$tmp/current"
  # Some Android releases omit the file path from their provider exception.
  if [ ! -s "$tmp/current" ] &&
     grep -Eq 'FileNotFoundException:.*(ENOENT|No such file or directory)' "$tmp/error" &&
     { grep -Fq 'config.json' "$tmp/error" || grep -Fxq "Error while accessing provider:$authority" "$tmp/error"; }; then
    echo absent
    return
  fi
  if [ -s "$tmp/error" ]; then echo unavailable; return; fi
"""
        return f"uri={self.uri}\nauthority={self.pkg}.theme\nfolder={self.folder}\nuser={self.user}\n" + """
tmp=$(mktemp -d /data/local/tmp/dashboard-home.XXXXXXXX) || exit 1
locked=''
armed=''
cleanup() {
  if [ -n "$armed" ]; then
    if [ "$before" = absent ]; then remove >/dev/null 2>&1; else put "$tmp/previous" >/dev/null 2>&1; fi
  fi
  [ -z "$locked" ] || rmdir "$locked" 2>/dev/null
  rm -rf "$tmp"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
snapshot() {
""" + read + """
  if [ "$(wc -c < "$tmp/current")" -gt 65536 ]; then echo large; return; fi
  sha=$(toybox sha256sum "$tmp/current") || { echo unavailable; return; }
  echo "${sha%% *}"
}
"""

    def read(self):
        reply = self.shell(self.setup() + """
observed=$(snapshot)
printf '%s\n' "$observed"
case "$observed" in absent|unavailable|large) ;; *) toybox base64 "$tmp/current";; esac
""")
        lines = reply.splitlines()
        if lines == ["absent"]:
            return None
        if lines == ["large"]:
            raise ValueError("The existing theme exceeds CleanYourTV’s 64 KB limit. Home editing is unavailable.")
        if not lines or not re.fullmatch(r"[a-f0-9]{64}", lines[0]):
            raise ValueError("This launcher does not expose a readable theme configuration for this Android user.")
        try:
            data = base64.b64decode("".join(lines[1:]), validate=True)
        except (ValueError, binascii.Error) as error:
            raise ValueError("The theme read was incomplete. Reconnect and reload Home.") from error
        if len(data) > MAX_CONFIG or digest(data) != lines[0]:
            raise ValueError("The theme changed while being read. Reload Home.")
        return data

    def write_script(self, stage, before, after):
        # The paths, digests and user are generated/validated. Theme values never become shell code.
        if self.legacy:
            write = 'cp "$1" "$folder/.dashboard-config-$$" && mv "$folder/.dashboard-config-$$" "$folder/config.json"'
            remove = 'rm -f "$folder/config.json"'
        else:
            write = 'content write --user "$user" --uri "$uri" < "$1"'
            remove = 'content delete --user "$user" --uri "$uri"'
        lock = "/data/local/tmp/dashboard-theme-" + self.pkg + "-" + self.user + ".lock"
        return self.setup() + f"""
lock={lock}
stage={stage}
before={digest(before)}
after={digest(after)}
put() {{ {write}; }}
remove() {{ {remove}; }}
if ! mkdir "$lock" 2>/dev/null; then echo busy; exit 0; fi
locked="$lock"
seen=$(snapshot)
if [ "$seen" != "$before" ]; then echo changed; exit 0; fi
if [ "$before" != absent ]; then cp "$tmp/current" "$tmp/previous" || exit 1; fi
armed=1
if [ "$after" = absent ]; then remove >"$tmp/write-log" 2>&1; else put "$stage" >"$tmp/write-log" 2>&1; fi
if [ "$(snapshot)" = "$after" ]; then armed=; echo saved; exit 0; fi
if [ "$(snapshot)" = "$before" ]; then armed=; echo refused; exit 0; fi
if [ "$before" = absent ]; then remove >/dev/null 2>&1; else put "$tmp/previous" >/dev/null 2>&1; fi
if [ "$(snapshot)" = "$before" ]; then armed=; echo restored; else echo repair; fi
"""

    def write(self, before, after):
        stage = "/data/local/tmp/dashboard-config-" + secrets.token_hex(16)
        try:
            if after is not None:
                with tempfile.TemporaryDirectory() as folder:
                    local = Path(folder) / "config.json"
                    local.write_bytes(after)
                    self.adb("push", str(local), stage, timeout=30)
            reply = self.shell(self.write_script(stage, before, after))
        finally:
            if after is not None:
                try:
                    self.adb("shell", "rm", "-f", stage)
                except (ValueError, RuntimeError):
                    pass
        if reply == "saved":
            return
        if reply in ("changed", "busy"):
            raise ValueError("Home is being edited or the theme changed. Reload the current settings and retry.")
        if reply in ("restored", "refused"):
            raise ValueError("This TV refused the change. Its previous theme configuration was verified.")
        raise ValueError("Could not verify the theme after writing. Reconnect and read the TV before editing again.")

    def reopen(self):
        # CLEAR_TASK + NEW_TASK constructs a new Home activity (Config is read
        # in onCreate). Force-stopping the package can disable its key helpers.
        try:
            msg = self.adb("shell", "am", "start", "--user", self.user, "-W", "-f", "0x10008000",
                           "-n", self.pkg + "/com.gathin.tvhome.MainActivity", timeout=15)
            return "status: ok" in msg.lower() and "warning:" not in msg.lower()
        except (ValueError, RuntimeError):
            return False


class HomeEditor:
    def __init__(self):
        self.history = {}
        self.lock = threading.RLock()

    def handle(self, data, adb, serial):
        action = data.get("action")
        if action not in ("read", "apply", "undo"):
            raise ValueError("Unknown Home action.")
        with self.lock:
            pkg = find_launcher(adb)
            if not pkg:
                if action != "read":
                    raise ValueError("Connect a compatible CleanYourTV Home installation first.")
                return {"supported": False, "message": "CleanYourTV Home was not found on this TV.", "fields": []}
            sdk = adb("shell", "getprop", "ro.build.version.sdk").strip()
            user = adb("shell", "am", "get-current-user").strip()
            if not sdk.isdigit() or not user.isdigit():
                raise ValueError("Could not identify the Android version and current user.")
            device = Overlay(adb, pkg, user, int(sdk) < 29)
            scope = (serial, pkg, user)
            try:
                raw = device.read()
                cfg = parse_config(raw)
            except ValueError as error:
                if action != "read" or hasattr(error, "status"):
                    raise
                return {"supported": False, "message": str(error), "fields": []}
            rev = revision(scope, raw)
            saved = self.history.get(scope)
            undo = saved is not None and saved[0] == rev
            message = ""
            if action != "read":
                if data.get("revision") != rev:
                    raise ValueError("The TV or its theme changed since you loaded it. Reload before saving.")
                if action == "undo":
                    if not undo:
                        raise ValueError("There is no matching Dashboard edit to undo on this TV.")
                    updated = saved[1]
                else:
                    changes = data.get("changes")
                    if not isinstance(changes, dict) or not changes or not changes.keys() <= BY_KEY.keys():
                        raise ValueError("Choose at least one supported Home setting.")
                    merged = dict(cfg)
                    for key, value in changes.items():
                        if value is None:
                            merged.pop(key, None)
                        else:
                            merged[key] = validate(BY_KEY[key], value)
                    updated = raw
                    # Python compares 0 equal to False. JSON keeps those types distinct.
                    if json.dumps(merged, sort_keys=True) != json.dumps(cfg, sort_keys=True):
                        updated = json.dumps(merged, ensure_ascii=True, indent=2, allow_nan=False).encode() + b"\n"
                        if len(updated) > MAX_CONFIG:
                            raise ValueError("These changes exceed CleanYourTV’s 64 KB theme limit.")
                if updated != raw:
                    device.write(raw, updated)
                    rev = revision(scope, updated)
                    if action == "undo":
                        del self.history[scope]
                    else:
                        self.history[scope] = (rev, raw)
                    undo = action != "undo"
                    cfg = parse_config(updated)
                    message = "Home settings restored." if action == "undo" else "Home settings saved."
                    if not device.reopen():
                        message += " Home could not confirm the reload. Restart the TV to load the saved theme."
                else:
                    message = "Home already has these settings."
            overrides = {k: v for k, v in cfg.items() if k in BY_KEY}
            values = {}
            for f in FIELDS:
                try:
                    values[f["key"]] = validate(f, overrides[f["key"]])
                except (KeyError, ValueError):
                    values[f["key"]] = f["default"]
            return {"supported": True, "message": message, "revision": rev, "values": values, "overrides": overrides,
                    "fields": FIELDS, "apps": list_apps(adb), "canUndo": undo, "launcher": pkg}
