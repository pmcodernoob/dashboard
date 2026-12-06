import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import paths
from tv_input import Input


class HostPathTests(unittest.TestCase):
    def test_native_data_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            with patch.object(Path, "home", return_value=home), patch.dict(os.environ, {}, clear=True):
                with patch.object(sys, "platform", "darwin"):
                    self.assertEqual(paths.app_data_dir(), home / "Library/Application Support/Dashboard")
                with patch.object(sys, "platform", "win32"), patch.dict(os.environ, {"LOCALAPPDATA": directory}):
                    self.assertEqual(paths.app_data_dir(), home / "Dashboard")
                with patch.object(sys, "platform", "linux"), patch.dict(os.environ, {"XDG_DATA_HOME": directory}):
                    self.assertEqual(paths.app_data_dir(), home / "cleanyourtv-dashboard")
                with patch.object(sys, "platform", "linux"), patch.dict(os.environ, {"XDG_DATA_HOME": "relative"}):
                    self.assertEqual(paths.app_data_dir(), home / ".local/share/cleanyourtv-dashboard")

    def test_adb_from_unpacked_tools_or_explicit_override(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"USERPROFILE": directory, "HOME": directory}, clear=True):
            root = Path(directory)
            sdk = root / "platform-tools"
            sdk.mkdir()
            for platform, name in (("win32", "adb.exe"), ("linux", "adb")):
                with self.subTest(platform=platform), patch.object(sys, "platform", platform), patch.object(paths, "ROOT", root):
                    binary = sdk / name
                    binary.touch()
                    binary.chmod(0o755)
                    self.assertEqual(paths.find_adb(), str(binary.resolve()))
                    override = root / name
                    override.touch()
                    override.chmod(0o755)
                    with patch.dict(os.environ, {"DASHBOARD_ADB": str(override)}):
                        self.assertEqual(paths.find_adb(), str(override.resolve()))

    def test_windows_uses_standard_adb_without_starting_pipe_workers(self):
        tv = Mock(adb="adb.exe", serial="test-tv")
        inputs = Input(tv)
        with patch("tv_input.PIPE_WORKERS", False), patch.object(inputs, "_spawn") as spawn, patch.object(inputs, "_install") as install:
            inputs.key(23)
            self.assertFalse(inputs.supports_pointer())
            with self.assertRaises(ValueError):
                inputs.pointer("click")
            tv.bound.assert_called_once_with("shell", "input", "keyevent", "23", timeout=4)
            install.assert_not_called()
            spawn.assert_not_called()
        inputs.close()


if __name__ == "__main__":
    unittest.main()
