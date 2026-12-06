"""Short-lived Android input workers for one explicitly selected ADB transport."""
import hashlib
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import threading
import time
import uuid


KEYS = frozenset((3, 4, 19, 20, 21, 22, 23, 24, 25, 85, 164))
JAR = Path(__file__).resolve().parent / "fast_input" / "remote-input.jar"
MOUSE_NAME = "TV Dashboard Mouse"
# USB HID mouse, left button and relative X/Y/wheel. All reports are four bytes.
MOUSE_DESCRIPTOR = bytes.fromhex(
    "05010902a1010901a10005091901290115002501950175018102"
    "95017507810305010930093109381581257f750895038106c0c0"
)
IDLE_SECONDS = 90
# select() on Windows supports sockets only. Standard ADB key events work on all hosts.
PIPE_WORKERS = sys.platform != "win32"


def stop_process(proc):
    if proc is None:
        return
    try:
        proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(timeout=.4)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=1)
    finally:
        if proc.stdout is not None:
            proc.stdout.close()


def reply(proc, expected, deadline):
    received = bytearray()
    fd = proc.stdout.fileno()
    while len(received) < 80:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            break
        piece = os.read(fd, 80)
        if not piece:
            break
        received.extend(piece)
        if b"\n" in received:
            if received == expected:
                return
            break
    raise OSError("Android did not confirm input.")


def pointer_ready(dump):
    for device in re.split(r"\n\s*Device (?=-?\d+:)", dump):
        if re.match(r"\d+: " + re.escape(MOUSE_NAME) + r"\s*\n", device) and "Mode: pointer" in device:
            return True
    return False


class Input:
    def __init__(self, tv):
        self.tv = tv
        self.lock = threading.RLock()
        self.target = None
        self.keys = None
        self.mouse = None
        self.mouse_available = None
        self.retry_keys_at = 0
        self.timer = None
        self.last_used = 0

    def _bind(self):
        target = (self.tv.adb, self.tv.serial)
        if target != self.target:
            self.close()
            self.target = target
        if not all(target):
            raise ValueError("Connect the TV first.")

    def close(self):
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
                self.timer = None
            stop_process(self.keys)
            stop_process(self.mouse)
            self.keys = self.mouse = self.target = self.mouse_available = None
            self.retry_keys_at = 0

    def _watch_idle(self, delay=IDLE_SECONDS):
        # A cancelled timer can already be waiting on our lock.
        def expire():
            with self.lock:
                if self.timer is not timer:
                    return
                self.timer = None
                remaining = self.last_used + IDLE_SECONDS - time.monotonic()
                if remaining > 0:
                    self._watch_idle(remaining)
                else:
                    self.close()

        if self.timer is None:
            timer = threading.Timer(delay, expire)
            timer.daemon = True
            self.timer = timer
            timer.start()

    def _spawn(self, *args, capture=False):
        proc = subprocess.Popen(
            [self.tv.adb, "-s", self.tv.serial, "shell", "-T", *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            bufsize=0,
        )
        os.set_blocking(proc.stdin.fileno(), False)
        return proc

    def _install(self):
        digest = hashlib.sha256(JAR.read_bytes()).hexdigest()
        dest = "/data/local/tmp/dashboard-input-" + digest + ".jar"
        try:
            checksum = self.tv.bound("shell", "sha256sum", dest, timeout=2).split()
        except ValueError:
            checksum = []
        if not checksum or checksum[0] != digest:
            staging = dest + "." + uuid.uuid4().hex + ".tmp"
            # Only locally generated hex enters the constant Android shell snippet.
            try:
                self.tv.bound("push", str(JAR), staging, timeout=4)
                self.tv.bound("shell", f'set -- $(sha256sum {staging}) && test "$1" = {digest}'
                              f" && chmod 444 {staging} && mv -f {staging} {dest}", timeout=3)
            finally:
                try:
                    self.tv.bound("shell", "rm", "-f", staging, timeout=1)
                except ValueError:
                    pass
        return dest

    def _keys_ready(self):
        if self.keys is not None and self.keys.poll() is None:
            return True
        stop_process(self.keys)
        self.keys = None
        if time.monotonic() < self.retry_keys_at:
            return False
        try:
            dest = self._install()
            self.keys = self._spawn(
                f"CLASSPATH=/system/framework/input.jar:{dest} "
                "exec /system/bin/app_process /system/bin io.github.pmcodernoob.dashboard.RemoteInput",
                capture=True,
            )
            reply(self.keys, b"DASHBOARD-INPUT-1\n", time.monotonic() + 2)
            return True
        except (ValueError, OSError):
            stop_process(self.keys)
            self.keys = None
            self.retry_keys_at = time.monotonic() + IDLE_SECONDS
            return False

    def key(self, code):
        if type(code) is not int or code not in KEYS:
            raise ValueError("Unknown remote key.")
        with self.lock:
            self._bind()
            if not PIPE_WORKERS or not self._keys_ready():
                self.tv.bound("shell", "input", "keyevent", str(code), timeout=4)
                return
            try:
                packet = f"KEY {code}\n".encode("ascii")
                if os.write(self.keys.stdin.fileno(), packet) != len(packet):
                    raise OSError("Incomplete key.")
                reply(self.keys, b"OK\n", time.monotonic() + 3)
            except OSError as exc:
                # A key may have reached the TV even if its reply was lost.
                stop_process(self.keys)
                self.keys = None
                self.retry_keys_at = time.monotonic() + IDLE_SECONDS
                raise ValueError("The TV did not confirm the key. Check the screen before retrying.") from exc
            self.last_used = time.monotonic()
            self._watch_idle()

    def supports_pointer(self):
        with self.lock:
            if not PIPE_WORKERS or not self.tv.adb or not self.tv.serial:
                return False
            self._bind()
            if self.mouse_available is None:
                try:
                    path = self.tv.bound("shell", "command -v hid", timeout=2).strip()
                    self.mouse_available = path.endswith("/hid")
                except ValueError:
                    return False
            return self.mouse_available

    def _mouse_write(self, *commands):
        packet = b"".join(
            (json.dumps(dict(id=1, **command), separators=(",", ":")) + "\n").encode("ascii")
            for command in commands
        )
        if os.write(self.mouse.stdin.fileno(), packet) != len(packet):
            raise OSError("Incomplete mouse input.")

    def _start_mouse(self):
        self.mouse = self._spawn("hid", "-")
        self._mouse_write({"command": "register", "name": MOUSE_NAME, "vid": 0x1209,
                           "pid": 0x0B04, "bus": "usb", "descriptor": list(MOUSE_DESCRIPTOR)})
        deadline = time.monotonic() + 3
        while self.mouse.poll() is None and time.monotonic() < deadline:
            dump = self.tv.bound("shell", "dumpsys", "input", timeout=max(.1, deadline - time.monotonic()))
            if pointer_ready(dump):
                return
            time.sleep(.08)
        self.mouse_available = False
        raise ValueError("The TV could not register a mouse. Use the directional trackpad.")

    def pointer(self, action, x=None, y=None):
        if action == "move":
            if any(type(n) is not int or not -127 <= n <= 127 for n in (x, y)):
                raise ValueError("Pointer movement must be whole numbers from −127 to 127.")
            reports = [{"command": "report", "report": [0, x & 255, y & 255, 0]}]
        elif action == "click" and x is None and y is None:
            reports = [{"command": "report", "report": [1, 0, 0, 0]},
                       {"command": "delay", "duration": 24},
                       {"command": "report", "report": [0, 0, 0, 0]}]
        else:
            raise ValueError("Unknown pointer action.")
        with self.lock:
            self._bind()
            if not self.supports_pointer():
                raise ValueError("The TV does not offer mouse control. Use the directional trackpad.")
            try:
                if self.mouse is None or self.mouse.poll() is not None:
                    stop_process(self.mouse)
                    self._start_mouse()
                self._mouse_write(*reports)
            except (OSError, ValueError) as exc:
                stop_process(self.mouse)
                self.mouse = None
                raise ValueError("Mouse input unavailable. Use the directional trackpad.") from exc
            self.last_used = time.monotonic()
            self._watch_idle()
