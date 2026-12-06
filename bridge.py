#!/usr/bin/env python3
"""Edit the Home screen, wallpaper and screensaver of your paired CleanYourTV installation from a browser."""
import argparse
import hmac
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time
import webbrowser
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import urlsplit

from paths import app_data_dir, find_adb
from tv_input import Input
from home_editor import HomeEditor

ROOT = Path(__file__).resolve().parent
CONFIG = app_data_dir() / "target.json"
PRIVATE_RANGES = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
KEYS = {"up": 19, "down": 20, "left": 21, "right": 22, "ok": 23, "back": 4,
        "home": 3, "playPause": 85, "volumeUp": 24, "volumeDown": 25, "mute": 164}
APPS = {
    "youtube": ("YouTube", "com.google.android.youtube.tv"),
    "netflix": ("Netflix", "com.netflix.ninja"),
    "prime": ("Prime Video", "com.amazon.amazonvideo.livingroom"),
    "hotstar": ("JioHotstar", "in.startv.hotstar"),
    "sonyliv": ("Sony LIV", "com.sonyliv"),
    "appletv": ("Apple TV", "com.apple.atve.androidtv.appletv"),
    "youtubemusic": ("YouTube Music", "com.google.android.youtube.tvmusic"),
}


class Error(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def lan_ip(value):
    try:
        addr = ipaddress.IPv4Address(value) if isinstance(value, str) else None
    except ValueError:
        addr = None
    if not addr or not any(addr in net for net in PRIVATE_RANGES):
        raise Error("Enter the private IPv4 address shown in your TV’s network settings.")
    return str(addr)


def target(data):
    host = lan_ip(data.get("host"))
    port = data.get("port")
    if isinstance(port, str) and re.fullmatch("[0-9]{1,5}", port):
        port = int(port)
    if type(port) is not int or not 1 <= port <= 65535:
        raise Error("Enter a TV port from 1 to 65535.")
    return host, port


class TV:
    def __init__(self, config=CONFIG, adb=None):
        self.config = config
        self.adb = adb or find_adb()
        self.host = ""
        self.port = 5555
        self.connected = False
        self.detail = "Choose your TV to connect."
        self.checked = 0
        self.pointer_available = False
        self.input = Input(self)
        try:
            self.host, self.port = target(json.loads(config.read_text(encoding="utf-8")))
        except (OSError, ValueError, AttributeError):
            pass

    @property
    def serial(self):
        if not self.host:
            raise Error("Connect a TV from the computer first.", 409)
        return "{}:{}".format(self.host, self.port)

    def run(self, *args, timeout=8, stdin=None):
        if not self.adb:
            raise Error("Android SDK Platform-Tools are missing. Put the extracted platform-tools folder beside the Dashboard launcher and reopen it.", 503)
        try:
            result = subprocess.run([self.adb, *args], capture_output=True, text=True, input=stdin,
                                    timeout=timeout, errors="replace")
        except subprocess.TimeoutExpired:
            raise Error("The TV took too long to respond. Check its debugging prompt and connection.", 504) from None
        except OSError:
            raise Error("The computer couldn’t start adb. Reopen the launcher to check Platform Tools.", 503) from None
        if result.returncode:
            if "unauthorized" in (result.stderr or result.stdout).lower():
                raise Error("Approve the debugging prompt on the TV, then connect again.", 409)
            raise Error("ADB couldn’t complete this action. Check the TV address, port and debugging settings.", 502)
        return result.stdout.strip()

    def bound(self, *args, timeout=8):
        return self.run("-s", self.serial, *args, timeout=timeout)

    def status(self, force=False):
        if self.host and self.adb and (force or time.monotonic() - self.checked > 3):
            previous = self.connected
            try:
                self.connected = self.bound("get-state", timeout=3) == "device"
                self.detail = "Connected" if self.connected else "Check the TV debugging prompt."
            except Error as error:
                self.detail = str(error)
                self.connected = False
            if not self.connected or not previous:
                self.input.close()
                self.pointer_available = False
            if self.connected and not previous:
                try:
                    self.pointer_available = self.input.supports_pointer()
                except ValueError:
                    pass
            self.checked = time.monotonic()
        return {"host": self.host, "port": self.port, "connected": self.connected, "detail": self.detail}

    def remember(self):
        self.config.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.config.parent, delete=False) as handle:
                temp_path = Path(handle.name)
                json.dump({"host": self.host, "port": self.port}, handle)
            os.replace(temp_path, self.config)
        finally:
            if temp_path and temp_path.exists():
                temp_path.unlink()

    def connect(self, data):
        host, port = target(data)
        self.input.close()
        self.host, self.port = host, port
        self.connected = self.pointer_available = False
        self.checked = 0
        # Older adb versions may report exit code zero when the handshake fails.
        self.run("connect", self.serial, timeout=10)
        current = self.status(force=True)
        if not current["connected"]:
            raise Error(self.detail, 409)
        self.remember()
        return current

    def pair(self, data):
        host, port = target(data)
        code = data.get("code")
        if not isinstance(code, str) or not re.fullmatch("[0-9]{6}", code):
            raise Error("Enter the six-digit code displayed by Wireless debugging on the TV.")
        result = self.run("pair", "{}:{}".format(host, port), stdin=code + "\n", timeout=20)
        if "successfully paired" not in result.lower():
            raise Error("The TV did not confirm pairing. Open a fresh code on the TV and try again.", 409)

    def launch(self, app_id):
        if not isinstance(app_id, str) or app_id not in APPS:
            raise Error("Choose an app from the dock.")
        name, package = APPS[app_id]
        for category in ("LEANBACK_LAUNCHER", "LAUNCHER"):
            flags = ["-a", "android.intent.action.MAIN", "-c", "android.intent.category." + category, "-p", package]
            activity = self.bound("shell", "cmd", "package", "resolve-activity", "--brief", *flags).splitlines()
            if activity and re.fullmatch(re.escape(package) + r"/[A-Za-z0-9_.$]+", activity[-1]):
                output = self.bound("shell", "am", "start", *flags).lower()
                if "error" not in output and "exception" not in output:
                    return
        raise Error(name + " has no launchable activity on this TV. Check that the TV app is installed.", 409)


class Access:
    """Ephemeral, in-memory sessions. Local bootstrap and phone pairing are separate."""
    def __init__(self):
        self.bootstrap = secrets.token_urlsafe(32)
        self.sessions = {}
        self.code = ""
        self.until = 0.0
        self.tries = 0

    def session(self, role):
        if len(self.sessions) >= 512:
            guest = next((k for k, s in self.sessions.items() if s[0] == "guest"), None)
            if guest is None:
                raise Error("Too many paired browsers. Restart the bridge to begin a new session.", 429)
            del self.sessions[guest]
        token = secrets.token_urlsafe(32)
        self.sessions[token] = (role, secrets.token_urlsafe(32))
        return token

    def new_code(self):
        self.code = "{:06d}".format(secrets.randbelow(1000000))
        self.until = time.monotonic() + 300
        self.tries = 5

    def valid_code(self):
        return self.code if self.tries > 0 and time.monotonic() < self.until else ""

    def join(self, token, code):
        expected = self.valid_code()
        if not expected:
            raise Error("Request a fresh phone code on the computer.", 403)
        if not isinstance(code, str) or not re.fullmatch("[0-9]{6}", code) or not hmac.compare_digest(code, expected):
            self.tries -= 1
            raise Error("That code didn’t match. Check the computer or request a fresh code.", 403)
        self.tries = 0
        self.code = ""
        del self.sessions[token]
        return self.session("phone")

    def revoke_phones(self):
        self.code = ""
        self.tries = 0
        self.sessions = {k: v for k, v in self.sessions.items() if v[0] == "mac"}


def route_address(host):
    # Selecting a route to the chosen TV with UDP connect sends no network traffic.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((host, 9))
        return lan_ip(sock.getsockname()[0])


class Board:
    def __init__(self, tv=None):
        self.tv = tv or TV()
        self.home_editor = HomeEditor()
        self.lock = threading.RLock()
        self.access = Access()
        self.phone_server = None
        self.local_port = None

    def phone_off(self):
        server, self.phone_server = self.phone_server, None
        self.access.revoke_phones()
        if server:
            server.shutdown()
            server.server_close()

    def phone_on(self):
        if not self.tv.host:
            raise Error("Choose and connect your TV on the computer first.", 409)
        if not self.phone_server:
            try:
                self.phone_server = Server((route_address(self.tv.host), self.local_port), self, "lan")
            except (OSError, ValueError):
                raise Error("The computer could not open phone access. Connect it to the TV’s Wi-Fi and retry.", 503)
            threading.Thread(target=self.phone_server.serve_forever, kwargs={"poll_interval": .1}, daemon=True).start()
        self.access.new_code()

    def state(self, role, csrf):
        enabled = self.phone_server is not None
        phone = {"enabled": enabled, "url": "", "code": "", "expiresIn": 0}
        if role == "mac" and enabled:
            phone.update(url=self.phone_server.url + "/", code=self.access.valid_code(),
                        expiresIn=max(0, int(self.access.until - time.monotonic())) if self.access.valid_code() else 0)
        guest = role == "guest"
        tv = {"host": "", "port": 5555, "connected": False, "detail": ""} if guest else self.tv.status()
        return {"role": role, "csrf": csrf, "adbAvailable": bool(self.tv.adb) and not guest, "tv": tv, "phone": phone,
                "pointerAvailable": role == "mac" and self.tv.pointer_available,
                "apps": [] if guest else [{"id": key, "label": item[0]} for key, item in APPS.items()]}

    def perform(self, path, data, role):
        if path in ("/api/connect", "/api/adb-pair", "/api/phone", "/api/appearance", "/api/home", "/api/pointer") and role != "mac":
            raise Error("This setting is managed from the computer.", 403)
        if path == "/api/connect":
            if target(data) != (self.tv.host, self.tv.port):
                self.phone_off()
            return {"tv": self.tv.connect(data)}
        if path == "/api/adb-pair":
            self.tv.pair(data)
        elif path == "/api/phone":
            if type(data.get("enabled")) is not bool:
                raise Error("Choose whether to allow phone control.")
            if data["enabled"]:
                self.phone_on()
            else:
                self.phone_off()
        elif path in ("/api/key", "/api/app", "/api/pointer", "/api/appearance", "/api/home"):
            if not self.tv.status()["connected"]:
                raise Error("Connect the TV on the computer first.", 409)
            if path == "/api/key":
                key = data.get("key")
                if not isinstance(key, str) or key not in KEYS:
                    raise Error("Choose a key on the remote.")
                self.tv.input.key(KEYS[key])
            elif path == "/api/app":
                self.tv.launch(data.get("id"))
            elif path == "/api/pointer":
                if not self.tv.pointer_available:
                    raise Error("This TV doesn’t support the mouse pointer. Use focus navigation.", 409)
                self.tv.input.pointer(data.get("action"), data.get("x"), data.get("y"))
            elif path == "/api/home":
                return self.home_editor.handle(data, self.tv.bound, self.tv.serial)
            else:
                from appearance import handle
                return handle(data.get("action"), data, self.tv.bound, target=self.tv.serial)
        else:
            raise Error("Unknown control.", 404)
        return {}


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, board, channel):
        self.board = board
        self.channel = channel
        super().__init__(address, Handler)
        self.authority = "{}:{}".format(*self.server_address)
        self.url = "http://" + self.authority
        self.cookie_name = "tvboard_" + str(self.server_port)

    def server_bind(self):
        # All endpoints and Host checks use the bound numeric IP. HTTPServer's
        # reverse DNS lookup can stall startup on a LAN with a slow resolver.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def get_request(self):
        conn, addr = super().get_request()
        conn.settimeout(10)
        return conn, addr


class Handler(BaseHTTPRequestHandler):
    server_version = "Dashboard"
    sys_version = ""

    def log_message(self, *args):
        pass  # Browser sessions, setup codes and TV actions stay out of access logs.

    def send_data(self, status, data=b"", kind="application/json", headers=()):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        for key, val in headers:
            self.send_header(key, val)
        self.end_headers()
        if data:
            self.wfile.write(data)

    def send_json(self, status, obj, headers=()):
        self.send_data(status, json.dumps(obj).encode(), headers=headers)

    def gate(self):
        srv = self.server
        if self.headers.get_all("Host") != [srv.authority]:
            raise Error("Open the address printed by Dashboard.", 403)
        if srv.channel == "lan":
            if srv is not srv.board.phone_server:
                raise Error("Phone access is off.", 403)
            lan_ip(self.client_address[0])

    def token(self):
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        item = jar.get(self.server.cookie_name)
        return item.value if item else ""

    def cookie(self, token):
        return ("Set-Cookie", "{}={}; Path=/; HttpOnly; SameSite=Strict".format(self.server.cookie_name, token))

    def get_session(self):
        srv = self.server
        token = self.token()
        session = srv.board.access.sessions.get(token)
        if session and session[0] == "mac" and srv.channel != "mac":
            session = None
        if session and session[0] == "phone" and srv.channel != "lan":
            session = None
        return token, session

    def do_GET(self):
        try:
            self.gate()
            srv, board = self.server, self.server.board
            path = urlsplit(self.path).path
            if path.startswith("/bootstrap/"):
                secret = path[len("/bootstrap/"):]
                with board.lock:
                    expected = board.access.bootstrap
                    if srv.channel != "mac" or not expected or not re.fullmatch(r"[A-Za-z0-9_-]+", secret) or not hmac.compare_digest(secret, expected):
                        raise Error("This sign-in link has expired. Reopen Dashboard on the computer.", 403)
                    board.access.bootstrap = ""
                    token = board.access.session("mac")
                self.send_data(303, headers=[("Location", "/"), self.cookie(token)])
                return
            if path == "/api/state":
                with board.lock:
                    token, session = self.get_session()
                    headers = []
                    if not session:
                        token = board.access.session("guest")
                        session = board.access.sessions[token]
                        headers.append(self.cookie(token))
                    state = board.state(*session)
                    state["phonePairingAvailable"] = srv.channel == "lan"
                self.send_json(200, state, headers)
                return
            filename = "index.html" if path == "/" else path[1:]
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", filename) or ".." in filename.split("/"):
                raise Error("Page not found.", 404)
            web = (ROOT / "web").resolve()
            asset = (web / filename).resolve()
            if web not in asset.parents or not asset.is_file():
                raise Error("Page not found.", 404)
            self.send_data(200, asset.read_bytes(), mimetypes.guess_type(filename)[0] or "application/octet-stream")
        except Error as err:
            self.send_json(err.status, {"ok": False, "error": str(err)})

    def do_POST(self):
        try:
            srv, board = self.server, self.server.board
            self.gate()
            if self.headers.get_all("Origin") != [srv.url] or self.headers.get_content_type() != "application/json":
                raise Error("Use the controls in your local board.", 403)
            path = urlsplit(self.path).path

            def authorize():
                token, session = self.get_session()
                csrf = self.headers.get("X-CSRF-Token", "")
                if not session or not re.fullmatch(r"[A-Za-z0-9_-]+", csrf) or not hmac.compare_digest(csrf, session[1]):
                    raise Error("Refresh the board and try again.", 403)
                role = session[0]
                if role == "guest" and (path != "/api/join" or srv.channel != "lan"):
                    raise Error("Open the Dashboard launcher or pair this phone first.", 403)
                if path in ("/api/appearance", "/api/home") and role != "mac":
                    raise Error("Appearance is managed on the computer.", 403)
                return token, role

            with board.lock:
                authorize()
            sizes = self.headers.get_all("Content-Length") or []
            limit = {"/api/appearance": 12 * 1024 * 1024, "/api/home": 128 * 1024}.get(path, 4096)
            if len(sizes) != 1 or not re.fullmatch("[0-9]{1,9}", sizes[0]) or not 0 < int(sizes[0]) <= limit:
                raise Error("Request is too large or empty.", 413)
            raw = self.rfile.read(int(sizes[0]))
            if len(raw) != int(sizes[0]):
                raise Error("Upload interrupted. Try again.")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise Error("Expected a JSON object.")
            headers = []
            with board.lock:
                self.gate()
                token, role = authorize()
                if path == "/api/join":
                    if role != "guest" or srv.channel != "lan":
                        raise Error("Pair from the phone’s browser.", 403)
                    headers.append(self.cookie(board.access.join(token, data.get("code"))))
                    result = {}
                else:
                    result = board.perform(path, data, role)
            self.send_json(200, {"ok": True, **result}, headers)
        except Error as err:
            self.send_json(err.status, {"ok": False, "error": str(err)})
        except (ValueError, RecursionError) as err:
            self.send_json(400, {"ok": False, "error": str(err)[:240]})
        except OSError:
            self.send_json(503, {"ok": False, "error": "Dashboard could not complete the local operation. Please retry."})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=8770, type=int, help="Local port; defaults to 8770")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("port must be 0–65535")
    board = Board()
    if not board.tv.adb:
        print("To pair a TV, download Android SDK Platform-Tools for your computer from")
        print("https://developer.android.com/tools/releases/platform-tools#downloads")
        print("Place the extracted platform-tools folder beside the Dashboard launcher, then reopen it.\n")
    try:
        server = Server(("127.0.0.1", args.port), board, "mac")
    except OSError:
        server = Server(("127.0.0.1", 0), board, "mac")
    board.local_port = server.server_port
    url = server.url + "/bootstrap/" + board.access.bootstrap
    print("Dashboard is ready. Open this one-time link on this computer:\n\n" + url, flush=True)
    print("\nLeave this window open. Press Control-C to quit.", flush=True)
    if not args.no_browser:
        threading.Timer(.2, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        with board.lock:
            board.phone_off()
            board.tv.input.close()
        server.server_close()


if __name__ == "__main__":
    main()
