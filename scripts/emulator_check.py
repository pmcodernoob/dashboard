"""Check Dashboard against stock CleanYourTV Home in the disposable CI Android TV AVD."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import appearance
from home_editor import HomeEditor
from launcher_target import find_launcher


STOCK = "com.gathin.tvhome"
ALTERNATE = "org.example.dashboardtesthome"
# A solid 8-by-8 JPEG in the Dashboard accent colour.
PICTURE = (
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRof"
    "Hh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRw"
    "hMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAAR"
    "CAAIAAgDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAX/xAAUEAEAAAAAAAAAAAAAAAAAAA"
    "AA/8QAFQEBAQAAAAAAAAAAAAAAAAAABQb/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIRAxEA"
    "PwCEAYTb/9k="
)


def command(serial, *args, data=None, timeout=30):
    result = subprocess.run(
        ["adb", "-s", serial, *args], input=data, capture_output=True, timeout=timeout
    )
    if result.returncode:
        message = (result.stderr or result.stdout).decode(errors="replace").strip()
        raise RuntimeError(f"ADB {args[0]} failed ({result.returncode}): {message}")
    return result.stdout


def check(serial, apk, package):
    config_uri = f"content://{package}.theme/config.json"
    def adb(*args, timeout=30):
        return command(serial, *args, timeout=timeout).decode(errors="replace").strip()

    if not re.fullmatch(r"emulator-[0-9]+", serial):
        raise ValueError("Use the disposable dashboard-smoke-api30 AVD.")
    if "dashboard-smoke-api30" not in adb("emu", "avd", "name").splitlines():
        raise ValueError("The selected emulator is not the Dashboard test AVD.")
    if "feature:android.software.leanback" not in adb("shell", "pm", "list", "features").splitlines():
        raise ValueError("The emulator image must support Android TV.")
    if "package:" + package in adb("shell", "pm", "list", "packages", package).splitlines():
        raise ValueError("Start with a clean AVD so the test does not replace an existing launcher.")

    print("Android TV API", adb("shell", "getprop", "ro.build.version.sdk"), "with", package, flush=True)
    print(adb("install", str(apk), timeout=90), flush=True)
    try:
        adb("shell", "am", "start", "-W", "-n", package + "/" + STOCK + ".MainActivity")
        assert find_launcher(adb) == package, "Could not detect stock Home"

        editor = HomeEditor()
        fresh = editor.handle({"action": "read"}, adb, serial)
        if not fresh.get("supported"):
            diagnostic = subprocess.run(
                ["adb", "-s", serial, "shell", "content", "read", "--uri", config_uri],
                capture_output=True, text=True, timeout=15
            )
            raise AssertionError(
                f"Fresh stock launcher must be editable: {fresh}. "
                f"content read stdout={diagnostic.stdout[:600]!r}, stderr={diagnostic.stderr[:600]!r}"
            )
        edited_fresh = editor.handle({
            "action": "apply", "revision": fresh["revision"],
            "changes": {"show_greeting": not fresh["values"]["show_greeting"]}
        }, adb, serial)
        restored_fresh = editor.handle({"action": "undo", "revision": edited_fresh["revision"]}, adb, serial)
        assert restored_fresh["revision"] == fresh["revision"], "Fresh theme was not restored"

        original = {"show_greeting": True, "dashboard_integration_sentinel": "preserve"}
        seed = json.dumps(original).encode()
        command(serial, "shell", "content", "write", "--uri", config_uri, data=seed)

        def read_config():
            return json.loads(adb("shell", "content", "read", "--uri", config_uri))

        assert read_config() == original, "Stock ThemeProvider did not store the baseline"
        home = editor.handle({"action": "read"}, adb, serial)
        assert home["values"]["show_greeting"] is True, home
        edited = editor.handle({
            "action": "apply", "revision": home["revision"], "changes": {"show_greeting": False}
        }, adb, serial)
        assert read_config() == dict(original, show_greeting=False), "Edit or preservation failed"
        assert edited["values"]["show_greeting"] is False, edited
        editor.handle({"action": "undo", "revision": edited["revision"]}, adb, serial)
        assert read_config() == original, "Undo did not restore the stock config"
        print("Stock Home theme read, edit and undo passed.", flush=True)

        with tempfile.TemporaryDirectory() as cache, patch.object(
            appearance, "app_data_dir", return_value=Path(cache)
        ):
            item = appearance.handle("wallpaper", {
                "image": PICTURE, "thumbnail": PICTURE, "name": "Integration sample"
            }, adb)
            expected = hashlib.sha256(base64.b64decode(PICTURE, validate=True)).hexdigest()
            assert item["id"] == expected
            gallery = appearance.handle("gallery", {}, adb)
            assert [photo["id"] for photo in gallery["items"]] == [expected], gallery
            uri = f"content://{package}.theme/wallpapers/{item['filename']}"
            image = command(serial, "exec-out", "content", "read", "--uri", uri)
            assert hashlib.sha256(image).hexdigest() == expected, "TV wallpaper bytes differ"
            adb("shell", "content", "delete", "--uri", uri)
            assert not command(serial, "exec-out", "content", "read", "--uri", uri).startswith(b"\xff\xd8")
            print("Wallpaper import, TV readback, gallery and cleanup passed.", flush=True)

        state = appearance.handle("saver-state", {}, adb)
        profile = adb("shell", "am", "get-current-user")
        raw = adb("shell", "settings", "--user", profile, "get", "secure", "screensaver_enabled")
        assert state["user"] == int(profile) and state["enabled"] == {"0": False, "1": True}.get(raw)
        print("Native screensaver state matches the active TV profile.", flush=True)
    finally:
        adb("uninstall", package, timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--apk", required=True, type=Path)
    parser.add_argument("--alternate-apk", type=Path, help="Same stock build with the test application ID.")
    args = parser.parse_args()
    check(args.serial, args.apk, STOCK)
    if args.alternate_apk:
        check(args.serial, args.alternate_apk, ALTERNATE)
