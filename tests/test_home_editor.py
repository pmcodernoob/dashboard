import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from home_editor import BY_KEY, HomeEditor, Overlay, MAX_CONFIG, parse_config, validate

PKG = "com.gathin.tvhome"
OTHER = "local.home.alt"

# Exercise the same shell transaction the TV executes. The two stub commands
# implement the narrow SDK file-provider and toybox subset the editor uses.
CONTENT = """
import os, pathlib, sys
file = pathlib.Path(os.environ["FIXTURE_CONFIG"])
action = sys.argv[1]
if action == "read":
    if not file.exists():
        # Android TV 11 reports the authority without including the config path.
        authority = sys.argv[sys.argv.index("--uri") + 1].split("/")[2]
        error = os.environ.get("DASH_TEST_PROVIDER_ERROR")
        if error:
            print(error, file=sys.stderr)
        else:
            print("Error while accessing provider:" + authority, file=sys.stderr)
            print("java.io.FileNotFoundException: open failed: ENOENT (No such file or directory)", file=sys.stderr)
        sys.exit(1)
    sys.stdout.buffer.write(file.read_bytes())
elif action == "write":
    value = sys.stdin.buffer.read()
    if value.startswith(b"broken-test-write"):
        file.write_bytes(b"partial")
        sys.exit(1)
    file.write_bytes(value)
elif action == "delete":
    if file.exists():
        file.unlink()
else:
    sys.exit(1)
"""
TOYBOX = """
import base64, hashlib, pathlib, sys
data = pathlib.Path(sys.argv[2]).read_bytes()
if sys.argv[1] == 'sha256sum':
    print(hashlib.sha256(data).hexdigest(), sys.argv[2])
elif sys.argv[1] == 'base64':
    print(base64.b64encode(data).decode())
else:
    sys.exit(1)
"""


class AndroidFiles:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.config = self.folder / "config.json"
        for name, program in {"content": CONTENT, "toybox": TOYBOX}.items():
            path = self.folder / name
            path.write_text("#!" + sys.executable + "\n" + program)
            path.chmod(0o700)
        self.launches = []
        self.pushes = []
        self.user = "0"
        self.sdk = "30"
        self.refuse_start = False

    def __call__(self, *args, timeout=8):
        if args[0] == "push":
            dest = self.folder / Path(args[2]).name
            shutil.copyfile(args[1], dest)
            self.pushes.append(dest)
            return ""
        if args[:2] == ("shell", "rm"):
            (self.folder / Path(args[-1]).name).unlink(missing_ok=True)
            return ""
        if args[:2] == ("shell", "getprop"):
            return self.sdk
        if args[:3] == ("shell", "am", "get-current-user"):
            return self.user
        if args[:3] == ("shell", "cmd", "package"):
            return "org.example.movie/.Start\ninvalid!pkg/.Invalid\norg.example.movie/.Another"
        if args[:3] == ("shell", "am", "start"):
            self.launches.append(args)
            return "Warning: Activity not started" if self.refuse_start else "Status: ok"
        if args[0] == "shell" and len(args) == 2:
            script = args[1].replace("/data/local/tmp", str(self.folder))
            script = script.replace("/storage/emulated/0/Android/data/" + PKG + "/files", str(self.folder))
            return subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True,
                                  timeout=timeout, check=True, env={**os.environ, "FIXTURE_CONFIG": str(self.config),
                                  "PATH": str(self.folder) + os.pathsep + os.environ["PATH"]}).stdout.strip()
        raise AssertionError("Unexpected command " + str(args))


class SchemaTests(unittest.TestCase):
    def test_dock_order_preserves_user_input_on_every_host(self):
        chosen = ["org.example.second", "org.example.first"]
        self.assertEqual(validate(BY_KEY["dock_apps"], chosen), chosen)
        with self.assertRaises(ValueError):
            validate(BY_KEY["dock_apps"], chosen + [chosen[0]])

    def test_parses_and_preserves_existing_unknown_fields_on_every_host(self):
        self.assertEqual(parse_config(b'{"module":{"enabled":false}}'), {"module": {"enabled": False}})
        with self.assertRaises(ValueError):
            parse_config(b'{"n":1e1000}')


@unittest.skipUnless(os.name == "posix", "Android shell transaction fixture uses POSIX devices")
class HomeEditorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.adb = AndroidFiles(tmp.name)
        self.editor = HomeEditor()
        finder = patch("home_editor.find_launcher", return_value=PKG)
        self.finder = finder.start()
        self.addCleanup(finder.stop)

    def call(self, action="read", serial="tv-a", **kw):
        return self.editor.handle(dict(action=action, **kw), self.adb, serial)

    def test_edit_distinct_settings_in_one_write_and_restore_exact_bytes(self):
        original = b'{\n "custom": {"nested": ["hello"]}, "rows_below_dock": 2 }\n\n'
        self.adb.config.write_bytes(original)
        read = self.call()
        self.assertTrue(read["supported"])
        self.assertEqual(read["apps"], [{"package": "org.example.movie", "label": "org.example.movie"}])
        changes = {"rows_below_dock": 0, "show_greeting": False, "dock_apps": ["org.example.movie"]}
        saved = self.call("apply", revision=read["revision"], changes=changes)
        save = json.loads(self.adb.config.read_bytes())
        self.assertEqual(save, {**changes, "custom": {"nested": ["hello"]}})
        self.assertEqual(saved["values"]["rows_below_dock"], save["rows_below_dock"])
        self.assertTrue(saved["canUndo"])
        self.assertEqual(1, len(self.adb.launches))
        self.assertEqual(1, len(self.adb.pushes))
        restored = self.call("undo", revision=saved["revision"])
        self.assertEqual(original, self.adb.config.read_bytes())
        self.assertEqual(restored["revision"], read["revision"])
        self.assertFalse(restored["canUndo"])
        self.assertTrue(all(not path.exists() for path in self.adb.pushes))

    def test_fresh_overlay_and_undo_removes_only_config(self):
        read = self.call()
        self.assertEqual(read["overrides"], {})
        self.assertFalse(self.adb.config.exists())
        saved = self.call("apply", revision=read["revision"], changes={"clock_format": "24"})
        self.call("undo", revision=saved["revision"])
        self.assertFalse(self.adb.config.exists())
        self.assertFalse(any(self.adb.folder.glob("dashboard-*")))

    def test_absent_requires_the_matching_authority_or_named_config(self):
        named_file = "java.io.FileNotFoundException: /files/config.json: open failed: ENOENT"
        with patch.dict(os.environ, DASH_TEST_PROVIDER_ERROR=named_file):
            self.assertTrue(self.call()["supported"])
        for error in ("Error while accessing provider:wrong.authority\n"
                      "java.io.FileNotFoundException: open failed: ENOENT (No such file or directory)",
                      "Error while accessing provider:com.gathin.tvhome.theme\n"
                      "java.io.FileNotFoundException: open failed: EACCES (Permission denied)",
                      "java.lang.IllegalStateException: Could not find provider:com.gathin.tvhome.theme"):
            with self.subTest(error=error), patch.dict(os.environ, DASH_TEST_PROVIDER_ERROR=error):
                self.assertFalse(self.call()["supported"])

    def test_rejects_stale_revisions_and_target_switch(self):
        read = self.call()
        with self.assertRaisesRegex(ValueError, "changed"):
            self.call("apply", serial="tv-b", revision=read["revision"], changes={"dock_band": False})
        self.adb.config.write_text('{"foo":true}')
        with self.assertRaisesRegex(ValueError, "changed"):
            self.call("apply", revision=read["revision"], changes={"columns": 7})
        self.assertFalse(self.adb.launches)
        self.assertFalse(self.adb.pushes)

    def test_refuses_invalid_existing_json_and_oversized_reads(self):
        for raw in [b"garbage", b'{"x": 0, "x": 1}', b"{}", b"x" * (MAX_CONFIG + 1)]:
            self.adb.config.write_bytes(raw)
            self.assertEqual(self.call()["supported"], raw == b"{}")
            self.assertFalse(self.adb.launches)

    def test_validates_inputs_and_noop_and_null_reset(self):
        self.adb.config.write_bytes(b'{"columns":4}')
        rev = self.call()["revision"]
        for changes in [{"columns": True}, {"unknown": 2}, {"columns": 9}, {"app_labels": ["x; touch File"]},
                        {"dock_apps": ["bad/path"]}, {"clock_format": "custom"}]:
            with self.assertRaises(ValueError):
                self.call("apply", revision=rev, changes=changes)
        self.call("apply", revision=rev, changes={"columns": 4})
        self.assertFalse(self.adb.pushes)
        self.adb.refuse_start = True
        fresh = self.call("apply", revision=rev, changes={"columns": None})
        self.assertEqual(fresh["overrides"], {})
        self.assertIn("reload", fresh["message"])
        self.assertTrue(fresh["canUndo"])

    def test_corrupt_partial_write_rolls_back_and_keeps_previous_theme(self):
        original = b'{"key":"test"}\n'
        self.adb.config.write_bytes(original)
        device = Overlay(self.adb, PKG, "0", False)
        with self.assertRaisesRegex(ValueError, "previous theme"):
            device.write(original, b"broken-test-write")
        self.assertEqual(original, self.adb.config.read_bytes())

    def test_refuses_raced_write_at_device(self):
        self.adb.config.write_bytes(b'{"outside":true}')
        device = Overlay(self.adb, PKG, "0", False)
        with self.assertRaisesRegex(ValueError, "changed"):
            device.write(b"{}", b'{"columns":2}')
        self.assertEqual(self.adb.config.read_bytes(), b'{"outside":true}')

    def test_legacy_storage_path_preserves_configuration(self):
        self.adb.sdk = "28"
        original = b'{"custom":1}'
        self.adb.config.write_bytes(original)
        state = self.call()
        updated = self.call("apply", revision=state["revision"], changes={"columns": 6})
        self.assertEqual(parse_config(self.adb.config.read_bytes()), {"custom": 1, "columns": 6})
        self.call("undo", revision=updated["revision"])
        self.assertEqual(self.adb.config.read_bytes(), original)

    def test_alternate_package_and_absent_launcher(self):
        self.finder.return_value = OTHER
        state = self.call()
        self.call("apply", revision=state["revision"], changes={"columns": 6})
        self.assertIn(OTHER + "/com.gathin.tvhome.MainActivity", self.adb.launches[0])
        self.finder.return_value = None
        self.assertFalse(self.call()["supported"])


if __name__ == "__main__":
    unittest.main()
