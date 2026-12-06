import unittest
from unittest.mock import Mock, patch

from tv_input import Input, pointer_ready


class TVInputTests(unittest.TestCase):
    def setUp(self):
        worker_support = patch("tv_input.PIPE_WORKERS", True)
        worker_support.start()
        self.addCleanup(worker_support.stop)
        self.tv = Mock(adb="adb", serial="test-tv")
        self.inputs = Input(self.tv)
        self.addCleanup(self.inputs.close)

    def test_fixed_keys_only(self):
        for code in (True, 26, "19", 999):
            with self.assertRaises(ValueError):
                self.inputs.key(code)
        self.tv.bound.assert_not_called()

    def test_unsupported_workers_fall_back_on_future_keys(self):
        with patch.object(self.inputs, "_install", side_effect=ValueError("unsupported")) as install:
            self.inputs.key(19)
            self.inputs.key(85)
        self.assertEqual(install.call_count, 1)
        self.assertEqual([call.args for call in self.tv.bound.call_args_list],
                         [("shell", "input", "keyevent", "19"), ("shell", "input", "keyevent", "85")])

    def test_lost_key_reply_never_replays_input(self):
        self.inputs._bind()
        self.inputs.keys = Mock()
        self.inputs.keys.poll.return_value = None
        with patch("tv_input.os.write", return_value=len(b"KEY 19\n")), \
                patch("tv_input.reply", side_effect=OSError("lost ACK")):
            with self.assertRaisesRegex(ValueError, "confirm"):
                self.inputs.key(19)
        self.tv.bound.assert_not_called()

    def test_reconnecting_invalidates_capability_and_workers(self):
        self.tv.bound.return_value = "/system/bin/hid"
        self.assertTrue(self.inputs.supports_pointer())
        self.assertTrue(self.inputs.supports_pointer())
        self.assertEqual(self.tv.bound.call_count, 1)
        mouse = self.inputs.mouse = Mock()
        self.tv.serial = "another-test-tv"
        self.tv.bound.side_effect = ValueError("offline")
        self.assertFalse(self.inputs.supports_pointer())
        mouse.stdin.close.assert_called_once()
        mouse.wait.assert_called_once()
        self.assertIsNone(self.inputs.mouse)
        self.assertEqual(self.tv.bound.call_count, 2)

    def test_mouse_packet_encoding_and_click_release(self):
        self.tv.bound.return_value = "/system/bin/hid"
        self.inputs._bind()
        self.inputs.mouse = Mock()
        self.inputs.mouse.poll.return_value = None
        with patch.object(self.inputs, "_mouse_write") as write:
            self.inputs.pointer("move", -1, 127)
            write.assert_called_once_with({"command": "report", "report": [0, 255, 127, 0]})
            self.inputs.pointer("click")
            self.assertEqual(write.call_args.args[-1], {"command": "report", "report": [0, 0, 0, 0]})

    def test_mouse_registration_matches_device_and_mode(self):
        dump = "\n  Device 10: TV Dashboard Mouse\n    Mode: pointer\n"
        self.assertTrue(pointer_ready(dump))
        self.assertFalse(pointer_ready(dump.replace("pointer", "navigation")))
        self.assertFalse(pointer_ready(dump.replace("    Mode:", "  Device 11: Other\n    Mode:")))

    def test_rejects_malformed_pointer_gestures(self):
        for fields in (("move", 128, 0), ("move", True, 1), ("move", None, 0), ("click", 0, 0),
                       ("register", None, None)):
            with self.assertRaises(ValueError):
                self.inputs.pointer(*fields)
        self.tv.bound.assert_not_called()


if __name__ == "__main__":
    unittest.main()
