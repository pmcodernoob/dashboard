"""Exercise Dashboard's actual pages against a local sample TV.

Run `python3 tests/browser_smoke.py --screenshot docs/dashboard.png`.
Use `--serve` to inspect the same fixture interactively. Set CHROME_BIN
to select a different Chromium executable.
"""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
WEB = ROOT / "web"
CASES = Path(__file__).with_name("browser_cases.js")
APP_NAMES = {
    "youtube": "YouTube", "netflix": "Netflix", "prime": "Prime Video",
    "hotstar": "JioHotstar", "sonyliv": "Sony LIV", "appletv": "Apple TV",
}
SAMPLE_APPS = [
    {"package": "com.google.android.youtube.tv", "label": "YouTube"},
    {"package": "com.netflix.ninja", "label": "Netflix"},
    {"package": "com.amazon.amazonvideo.livingroom", "label": "Prime Video"},
    {"package": "org.videolan.vlc", "label": "VLC"},
]
CHECK_PAGE = b"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Dashboard browser checks</title></head><body>
<iframe id="screen" title="Dashboard test window" style="border:0;width:1280px;height:900px"></iframe>
<pre id="result">Running</pre><script src="/_fixture/cases.js"></script>
</body></html>"""


class SampleTV:
    """State for one isolated browser check. No system command is ever run."""
    def __init__(self):
        self.reset({})

    def reset(self, options):
        self.role = options.get("role", "mac")
        self.connected = options.get("connected", True)
        self.supported = options.get("supported", True)
        self.overrides = {
            "always_show_names": True, "date_below_clock": True, "dock_glass": True,
            "dock_apps": [app["package"] for app in SAMPLE_APPS],
            "app_labels": ["org.videolan.vlc=VLC"],
        }
        self.revision = 1
        self.backup = None
        self.writes = []
        self.phone = False

    def state(self):
        return {
            "role": self.role, "csrf": "test-session", "adbAvailable": True,
            "tv": {"host": "192.0.2.20" if self.connected else "", "port": 5555,
                   "connected": self.connected, "detail": "Connected" if self.connected else "Choose your TV to connect."},
            "phone": {"enabled": self.phone, "url": "", "code": "", "expiresIn": 0},
            "apps": [{"id": key, "label": value} for key, value in APP_NAMES.items()],
            "pointerAvailable": self.role == "mac", "phonePairingAvailable": self.role != "mac",
        }

    def home(self):
        from home_editor import FIELDS
        if not self.supported:
            return {"ok": True, "supported": False, "message": "CleanYourTV Home was not found on this TV.", "fields": []}
        fields = list(FIELDS)
        values = {field["key"]: field["default"] for field in fields}
        values.update(self.overrides)
        return {
            "ok": True, "supported": True, "message": "", "launcher": "com.gathin.tvhome",
            "fields": fields, "values": values, "overrides": self.overrides,
            "revision": str(self.revision), "canUndo": self.backup is not None, "apps": SAMPLE_APPS,
        }

    def command(self, route, data):
        action = data.get("action")
        if route == "/api/home":
            if action == "read":
                return self.home()
            if data.get("revision") != str(self.revision):
                raise ValueError("Layout changed. Reload the TV settings.")
            if action == "apply":
                changes = data["changes"]
                self.backup = self.overrides.copy()
                for key, value in changes.items():
                    if value is None:
                        self.overrides.pop(key, None)
                    else:
                        self.overrides[key] = value
            elif action == "undo" and self.backup is not None:
                self.overrides, self.backup = self.backup, None
            else:
                raise ValueError("Unknown home action.")
            self.writes.append({"route": route, **data})
            self.revision += 1
            return self.home()
        if route == "/api/appearance":
            if action == "gallery":
                return {"ok": True, "items": []}
            if action == "saver-state":
                return {"ok": True, "enabled": True, "component": "example.clock/.Dream", "user": 0}
        if route in ("/api/key", "/api/app"):
            self.writes.append({"route": route, **data})
            return {"ok": True}
        if route == "/api/join" and self.role == "guest":
            self.role = "phone"
            return {"ok": True}
        raise ValueError("Unexpected fixture command: " + route + " " + str(action))


class FixtureHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def body(self, data, kind, status=200):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def as_json(self, obj, status=200):
        self.body(json.dumps(obj).encode(), "application/json", status)

    def do_GET(self):
        route = urlsplit(self.path).path
        sample = self.server.sample_tv
        if route == "/_fixture/preview":
            sample.reset({})
            self.send_response(303)
            self.send_header("Location", "/?sample=home")
            self.end_headers()
        elif route == "/_fixture/checks":
            self.body(CHECK_PAGE, "text/html; charset=utf-8")
        elif route == "/_fixture/cases.js":
            self.body(CASES.read_bytes(), "application/javascript")
        elif route == "/_fixture/writes":
            self.as_json(sample.writes)
        elif route == "/api/state":
            self.as_json(sample.state())
        else:
            super().do_GET()

    def do_POST(self):
        route = urlsplit(self.path).path
        sample = self.server.sample_tv
        try:
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if route == "/_fixture/reset":
                sample.reset(data)
                self.as_json({"ok": True})
                return
            if self.headers.get("X-CSRF-Token") != "test-session":
                self.as_json({"ok": False, "error": "Expected a CSRF token."}, 403)
                return
            self.as_json(sample.command(route, data))
        except (ValueError, KeyError, TypeError) as error:
            self.as_json({"ok": False, "error": str(error)}, 400)


def chrome_executable():
    for value in (os.getenv("CHROME_BIN"), shutil.which("google-chrome"),
                  shutil.which("chromium"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"):
        if value and Path(value).is_file():
            return value
    raise SystemExit("Set CHROME_BIN to a local Chrome or Chromium executable.")


def run_browser(base, screenshot):
    with tempfile.TemporaryDirectory() as profile:
        flags = [chrome_executable(), "--headless", "--disable-gpu", "--disable-dev-shm-usage",
                 "--disable-extensions", "--disable-background-networking", "--disable-sync",
                 "--no-first-run", "--hide-scrollbars", "--user-data-dir=" + profile]
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            flags.append("--no-sandbox")
        result = subprocess.run(flags + ["--window-size=1440,1000", "--virtual-time-budget=30000",
                                         "--dump-dom", base + "/_fixture/checks"],
                                capture_output=True, text=True, check=True, timeout=75)
        if 'data-checks="pass"' not in result.stdout:
            marker = result.stdout.find('<pre id="result">')
            raise RuntimeError("Browser checks failed: " + result.stdout[marker:marker+600])
        print("Browser checks passed for Home editing, dashboard navigation, remote access and screen widths.")
        if screenshot:
            screenshot.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(flags + ["--window-size=1440,850", "--virtual-time-budget=3000",
                                    "--screenshot=" + str(screenshot.resolve()), base + "/_fixture/preview"],
                           capture_output=True, check=True, timeout=45)
            if not screenshot.is_file() or screenshot.stat().st_size < 1000:
                raise RuntimeError("Chrome did not save the dashboard screenshot.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshot", type=Path)
    parser.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    handler = partial(FixtureHandler, directory=str(WEB))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        server.sample_tv = SampleTV()
        base = "http://127.0.0.1:" + str(server.server_port)
        print(base, flush=True)
        if args.serve:
            server.serve_forever()
            return
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            run_browser(base, args.screenshot)
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
