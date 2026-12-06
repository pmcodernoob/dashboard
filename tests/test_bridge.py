import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bridge import Access, Board, Error, Server, TV, target


class AccessTests(unittest.TestCase):
    def test_one_use_and_rotation(self):
        auth = Access()
        auth.new_code()
        guest = auth.session("guest")
        code = auth.valid_code()
        phone = auth.join(guest, code)
        self.assertEqual(auth.sessions[phone][0], "phone")
        self.assertNotIn(guest, auth.sessions)
        with self.assertRaises(Error):
            auth.join(auth.session("guest"), code)
        mac = auth.session("mac")
        auth.revoke_phones()
        self.assertEqual(list(auth.sessions), [mac])

    def test_guess_limit_is_global_and_renewable(self):
        auth = Access()
        auth.new_code()
        for _ in range(5):
            with self.assertRaises(Error):
                auth.join(auth.session("guest"), "no")
        self.assertEqual(auth.valid_code(), "")
        auth.new_code()
        self.assertEqual(len(auth.valid_code()), 6)
        auth.until = 0
        self.assertEqual(auth.valid_code(), "")

    def test_validate_target(self):
        self.assertEqual(target({"host": "172.22.5.1", "port": "39121"}), ("172.22.5.1", 39121))
        for host, port in [("127.0.0.1", 5555), ("8.8.8.8", 5555), ("::1", 5555), ("mytv.local", 5555),
                           ("192.168.1.2", True), ("192.168.1.2", 0), ("172.32.0.1", 5555)]:
            with self.subTest(host=host, port=port), self.assertRaises(Error):
                target({"host": host, "port": port})


class TVTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.config = Path(self.directory.name) / "settings" / "target.json"
        self.tv = TV(self.config, adb="/fake/adb")
        self.tv.input = MagicMock()

    def tearDown(self):
        self.directory.cleanup()

    def test_connect_persists_only_after_real_authorization(self):
        with patch.object(self.tv, "run", side_effect=["connected to target", "unauthorized"]):
            with self.assertRaises(Error):
                self.tv.connect({"host": "192.168.2.10", "port": "5555"})
        self.assertFalse(self.config.exists())
        with patch.object(self.tv, "run", side_effect=["already connected", "device"]) as run:
            self.tv.connect({"host": "192.168.2.10", "port": "5555"})
            self.assertEqual(run.call_args_list[-1].args, ("-s", "192.168.2.10:5555", "get-state"))
        self.assertEqual(json.loads(self.config.read_text()), {"host": "192.168.2.10", "port": 5555})
        if sys.platform != "win32":
            self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
        again = TV(self.config, adb="/fake/adb")
        self.assertEqual(again.serial, "192.168.2.10:5555")

    def test_pair_code_goes_to_standard_input(self):
        with patch.object(self.tv, "run", return_value="Successfully paired to target") as run:
            self.tv.pair({"host": "192.168.2.10", "port": 30001, "code": "123456"})
            self.assertEqual(run.call_args.args, ("pair", "192.168.2.10:30001"))
            self.assertEqual(run.call_args.kwargs["stdin"], "123456\n")
        self.assertFalse(self.config.exists())

    def test_dock_fixed_package_only(self):
        self.tv.host = "192.168.2.10"
        with patch.object(self.tv, "bound", return_value="") as run:
            with self.assertRaises(Error):
                self.tv.launch("youtube; anything")
            run.assert_not_called()
            with self.assertRaisesRegex(Error, "no launchable activity"):
                self.tv.launch("youtube")
        with patch.object(self.tv, "bound", side_effect=["com.netflix.ninja/.Launch", "Starting: Intent"]) as run:
            self.tv.launch("netflix")
            self.assertEqual(run.call_args_list[0].args[:3], ("shell", "cmd", "package"))
            self.assertEqual(run.call_args.args[:3], ("shell", "am", "start"))
            self.assertIn("com.netflix.ninja", run.call_args.args)


class HTTPTests(unittest.TestCase):
    def setUp(self):
        tv = MagicMock()
        tv.adb = "/fake/adb"
        tv.host, tv.port, tv.pointer_available = "192.168.3.2", 5555, False
        tv.status.return_value = {"host": tv.host, "port": 5555, "connected": True, "detail": "Connected"}
        self.board = Board(tv)
        with patch("socket.getfqdn", side_effect=AssertionError("Binding Dashboard must not require DNS")):
            self.server = Server(("127.0.0.1", 0), self.board, "mac")
        self.board.local_port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .01})
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, method, path, headers=None, data=None):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        try:
            conn.request(method, path, headers=headers or {}, body=json.dumps(data) if data is not None else None)
            response = conn.getresponse()
            status = response.status
            cookie = response.getheader("Set-Cookie", "").split(";")[0]
            raw = response.read()
            return status, cookie, json.loads(raw) if raw and response.getheader("Content-Type") == "application/json" else raw
        finally:
            conn.close()

    def mac(self):
        status, cookie, _ = self.request("GET", "/bootstrap/" + self.board.access.bootstrap)
        self.assertEqual(status, 303)
        status, _, state = self.request("GET", "/api/state", {"Cookie": cookie})
        self.assertEqual(state["role"], "mac")
        return {"Cookie": cookie, "Content-Type": "application/json", "Origin": self.server.url,
                "X-CSRF-Token": state["csrf"]}

    def test_bootstrap_is_one_use_and_plain_guest_sees_no_target(self):
        secret = self.board.access.bootstrap
        self.mac()
        self.assertEqual(self.request("GET", "/bootstrap/" + secret)[0], 403)
        status, cookie, state = self.request("GET", "/api/state")
        self.assertEqual((status, state["role"], state["tv"]["host"]), (200, "guest", ""))
        self.assertTrue(cookie)
        self.assertFalse(state["phonePairingAvailable"])

    def test_origin_host_and_csrf_gates(self):
        headers = self.mac()
        for field, value in [("Host", "outside.invalid"), ("Origin", "https://outside.invalid"),
                             ("Content-Type", "text/plain"), ("X-CSRF-Token", "bad"), ("Cookie", "abc=123")]:
            with self.subTest(field=field):
                self.assertEqual(self.request("POST", "/api/key", dict(headers, **{field: value}), {"key": "up"})[0], 403)
        self.board.tv.input.key.assert_not_called()
        self.assertEqual(self.request("POST", "/api/key", headers, {"key": "up"})[0], 200)
        self.board.tv.input.key.assert_called_once_with(19)
        self.assertEqual(self.request("POST", "/api/key", headers, {"key": ["up"]})[0], 400)

    def test_phone_cannot_use_mac_cookie_or_settings(self):
        mac_headers = self.mac()
        self.server.channel = "lan"
        self.board.phone_server = self.server
        self.board.access.new_code()
        # Use a local socket to exercise the phone channel. Only the source address is substituted.
        with patch("bridge.lan_ip", return_value="192.168.3.9"):
            status, cookie, guest = self.request("GET", "/api/state", mac_headers)
            self.assertEqual((status, guest["role"], guest["phone"]["code"]), (200, "guest", ""))
            self.assertTrue(guest["phonePairingAvailable"])
            headers = dict(mac_headers, Cookie=cookie)
            headers["X-CSRF-Token"] = guest["csrf"]
            status, paired, _ = self.request("POST", "/api/join", headers, {"code": self.board.access.code})
            self.assertEqual(status, 200)
            _, _, phone = self.request("GET", "/api/state", {"Cookie": paired})
            self.assertEqual(phone["role"], "phone")
            headers.update({"Cookie": paired, "X-CSRF-Token": phone["csrf"]})
            self.assertEqual(self.request("POST", "/api/key", headers, {"key": "home"})[0], 200)
            for path in ("/api/phone", "/api/connect", "/api/appearance", "/api/pointer"):
                with self.subTest(path=path):
                    self.assertEqual(self.request("POST", path, headers, {})[0], 403)
            self.board.access.revoke_phones()
            self.assertEqual(self.request("POST", "/api/key", headers, {"key": "home"})[0], 403)
        self.board.phone_server = None

    def test_traversal_and_oversize_refused(self):
        self.assertEqual(self.request("GET", "/../bridge.py")[0], 404)
        headers = self.mac()
        self.assertEqual(self.request("POST", "/api/key", headers, {"key": "x" * 5000})[0], 413)


if __name__ == "__main__":
    unittest.main()
