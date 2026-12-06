import unittest

from launcher_target import find_launcher


class LauncherTests(unittest.TestCase):
    def test_uses_current_launcher_with_a_custom_id(self):
        self.assertEqual(find_launcher(lambda *a: "example.home/com.gathin.tvhome.MainActivity"), "example.home")

    def test_finds_installed_launcher_when_system_home_is_active(self):
        def shell(*args):
            return "system.home/.Main" if "resolve-activity" in args else "other.app/.MainActivity\ncom.gathin.tvhome/.MainActivity"
        self.assertEqual(find_launcher(shell), "com.gathin.tvhome")

    def test_ambiguous_or_unrecognized_packages_are_not_selected(self):
        def shell(*args):
            if "query-activities" in args:
                return "first.home/com.gathin.tvhome.MainActivity\nother.home/com.gathin.tvhome.MainActivity"
            return "invalid;name/com.gathin.tvhome.MainActivity"
        self.assertIsNone(find_launcher(shell))
