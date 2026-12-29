import base64
from concurrent.futures import Future, ThreadPoolExecutor
from http.client import HTTPConnection
import json
import errno
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_scanner import SerialScript
from scanner import Scanner, ScannerError, find_scanner_port
from web import Busy, Handler, MAX_REQUEST, Radio, Server, UsbPortBusy, open_browser


class BrowserLaunchTests(unittest.TestCase):
    def test_existing_tmux_shell_uses_display_from_its_session(self):
        url = "http://127.0.0.1:8765"
        with patch.dict("os.environ", {"TMUX": "/tmp/tmux,4,0", "TMUX_PANE": "%2"}, clear=True), \
                patch("web.subprocess.check_output", side_effect=[
                    "$1\n", "WAYLAND_DISPLAY=wayland-0\nXDG_RUNTIME_DIR=/run/user/1000\nBROWSER=lynx\n",
                ]) as command, patch("web.shutil.which", return_value="/usr/bin/chromium"), \
                patch("web.subprocess.Popen") as launch:
            launch.return_value.wait.return_value = 0
            open_browser(url)
        self.assertEqual(command.call_args_list[1].args[0], ["tmux", "show-environment", "-t", "$1"])
        self.assertEqual(launch.call_args.args[0], ["/usr/bin/chromium", url])
        environment = launch.call_args.kwargs["env"]
        self.assertEqual(environment["WAYLAND_DISPLAY"], "wayland-0")
        self.assertEqual(environment["XDG_RUNTIME_DIR"], "/run/user/1000")
        self.assertNotIn("BROWSER", environment)

    def test_missing_display_does_not_start_a_terminal_browser(self):
        with patch.dict("os.environ", {"BROWSER": "lynx"}, clear=True), \
                patch("web.subprocess.Popen") as launch, patch("builtins.print") as output:
            open_browser("http://127.0.0.1:8765")
        launch.assert_not_called()
        self.assertIn("This terminal has no desktop display", output.call_args.args[0])


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.radio = Mock(spec=Radio)
        cls.server = Server(("127.0.0.1", 0), cls.radio, "test-password")
        cls.host, cls.port = cls.server.server_address
        cls.thread = Thread(target=cls.server.serve_forever)
        cls.thread.start()
        cls.address = f"{cls.host}:{cls.port}"
        cls.credentials = "Basic " + base64.b64encode(b"scanner:test-password").decode("ascii")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def setUp(self):
        self.radio.run.reset_mock(side_effect=True, return_value=True)

    def call(self, path, body=None, *, origin=None, authorized=True, host=None):
        connection = HTTPConnection(self.host, self.port, timeout=3)
        self.addCleanup(connection.close)
        headers = {"Host": host or self.address}
        if authorized:
            headers["Authorization"] = self.credentials
        if body is not None:
            headers["Content-Type"] = "application/json"
            headers["Origin"] = origin or f"http://{self.address}"
        connection.request("GET" if body is None else "POST", path,
                           None if body is None else json.dumps(body), headers)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()

    def test_memory_usage_route_returns_scanner_counts(self):
        usage = {"percent": 44, "systems": 14, "sites": 43, "channels": 2312}
        self.radio.run.return_value = usage.copy()
        status, _, body = self.call("/api/memory-usage", {})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), usage)
        self.radio.run.assert_called_once_with("memory-usage")

    def test_alert_settings_routes_validate_scope_and_values_before_using_usb(self):
        self.radio.run.return_value = {"saved": {"fips_1": "029095"}}
        path = "/api/alert-settings-save"
        request = {"profile": "same", "slot": 5, "changes": {"fips_1": "029095"}}
        status, _, _ = self.call(path, request)
        self.assertEqual(status, 200)
        self.radio.run.assert_called_once()
        action, (command, args, _), changes = self.radio.run.call_args.args
        self.assertEqual((action, command, args, changes),
                         ("alert-settings-save", "SGP", (5,), {"fips_1": "029095"}))
        self.radio.run.reset_mock()
        self.assertEqual(self.call(path, {**request, "slot": 6})[0], 400)
        self.assertEqual(self.call(path, {**request, "changes": {"fips_1": "29095"}})[0], 400)
        self.radio.run.assert_not_called()

    def test_ui_requires_password(self):
        status, headers, _ = self.call("/", authorized=False)
        self.assertEqual(status, 401)
        self.assertIn("Basic", headers["WWW-Authenticate"])
        self.assertEqual(self.call("/")[0], 200)

    def test_no_login_allows_direct_requests_and_still_checks_host_and_origin(self):
        radio = Mock(spec=Radio)
        radio.run.return_value = {"model": "BCD325P2"}
        with Server(("127.0.0.1", 0), radio, None) as server:
            host, port = server.server_address
            address = f"{host}:{port}"
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                connection = HTTPConnection(host, port, timeout=3)
                self.addCleanup(connection.close)
                connection.request("GET", "/")
                response = connection.getresponse()
                self.assertEqual(response.status, 200)
                self.assertIsNone(response.getheader("WWW-Authenticate"))
                response.read()
                for request_host, origin, expected in [
                    ("example.invalid", f"http://{address}", 400),
                    (address, "http://example.invalid", 403),
                    (address, f"http://{address}", 200),
                ]:
                    connection.request("POST", "/api/identify", "{}", {
                        "Host": request_host, "Origin": origin, "Content-Type": "application/json",
                    })
                    response = connection.getresponse()
                    self.assertEqual(response.status, expected)
                    response.read()
                radio.run.assert_called_once_with("identify")
            finally:
                server.shutdown()
                thread.join()

    def test_foreign_origin_and_host_cannot_program(self):
        self.assertEqual(self.call("/api/program", {}, origin="http://example.invalid")[0], 403)
        self.assertEqual(self.call("/api/program", {}, host="example.invalid")[0], 400)
        self.radio.run.assert_not_called()

    def test_preview_is_offline_and_program_revalidates(self):
        request = {"system": "Weather", "csv": "group,name,frequency_mhz\nLocal,NOAA,162.5500\n"}
        status, _, body = self.call("/api/preview", request)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["channels"][0]["mhz"], "162.5500")
        self.radio.run.assert_not_called()
        self.assertEqual(self.call("/api/program", dict(request, csv="invalid"))[0], 400)
        self.radio.run.assert_not_called()
        self.radio.run.return_value = {"index": "7", "system": "Weather"}
        self.assertEqual(self.call("/api/program", request)[0], 200)
        action, system, groups = self.radio.run.call_args.args
        self.assertEqual((action, system, groups["Local"][0].frequency), ("program", "Weather", "01625500"))

    def test_conventional_system_quick_key_is_previewed_validated_and_sent(self):
        request = {"system": "Weather", "csv": "group,name,frequency_mhz\nLocal,NOAA,162.5500\n", "quick_key": 0}
        status, _, body = self.call("/api/preview", request)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["quick_key"], 0)
        self.assertEqual(self.call("/api/program", dict(request, quick_key=100))[0], 400)
        self.radio.run.assert_not_called()
        self.radio.run.return_value = {"system": "Weather", "index": "7", "quick_key": 0}
        self.assertEqual(self.call("/api/program", request)[0], 200)
        self.assertEqual(self.radio.run.call_args.args[:2], ("program", ("Weather", 0)))

    def test_enabled_keys_resolve_multiple_systems_and_deduplicate_sites(self):
        radio = Mock()
        radio.site_quick_key.return_value = {"enabled_keys": [0, 10]}
        owners = [
            {"key": "0", "system_name": "Local"},
            {"key": "10", "system_name": "Evergy"},
            {"key": "10", "system_name": "Evergy"},
            {"key": "10", "system_name": "Regional"},
            {"key": "22", "system_name": "Off"},
        ]
        with patch("web.read_quick_key_usage", return_value={"assignments": owners, "complete": True}):
            result = Radio.programming_action(radio, "", "named-quick-keys", (None, None), None)
        self.assertEqual(result["systems_by_key"], {0: ["Local"], 10: ["Evergy", "Regional"]})
        self.radio.run.return_value = result
        status, _, body = self.call("/api/enabled-quick-keys", {"include_systems": True})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["systems_by_key"]["10"], ["Evergy", "Regional"])

    def test_p25_preview_is_offline_and_write_revalidates(self):
        config = json.loads(Path(__file__).with_name("example-p25.json").read_text())
        status, _, body = self.call("/api/p25-preview", {"config": config})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["sites"][0]["frequencies"][1]["serial_mhz"], "851.0062")
        self.radio.run.assert_not_called()
        status, _, _ = self.call("/api/p25-program", {"config": dict(config, sites=[])})
        self.assertEqual(status, 400)
        self.radio.run.assert_not_called()
        self.radio.run.return_value = {"system": "P25 Test", "index": "1"}
        self.assertEqual(self.call("/api/p25-program", {"config": config})[0], 200)
        self.assertEqual(self.radio.run.call_args.args[0], "p25-program")

    def test_settings_allowlist_and_p25_example_download(self):
        self.assertEqual(self.call("/example-p25.json")[0], 200)
        self.assertEqual(self.call("/api/settings-save", {"changes": {"command": "CLR"}})[0], 400)
        self.radio.run.assert_not_called()
        self.radio.run.return_value = {"saved": {"squelch": 2}}
        self.assertEqual(self.call("/api/settings-save", {"changes": {"squelch": 2}})[0], 200)
        self.radio.run.assert_called_once_with("settings-save", {"squelch": 2})

    def test_dmr_routes_validate_edits_and_require_preview(self):
        update = {"system": 1, "site": 2, "changes": [
            {"before": None, "after": {"mhz": "451.0250", "lcn": 7, "color": 3}},
        ]}
        self.assertEqual(self.call("/api/dmr-save", {"update": update})[0], 400)
        self.assertEqual(self.call("/api/dmr-site", {"system": 1, "site": True})[0], 400)
        self.radio.run.assert_not_called()
        self.radio.run.return_value = {"site": "Test site", "changes": []}
        self.assertEqual(self.call("/api/dmr-preview", {"update": update})[0], 200)
        args = self.radio.run.call_args.args
        self.assertEqual(args[0], "dmr-preview")
        self.assertEqual(args[1][3][0][1]["color"], 3)

    def test_memory_delete_requires_preview_and_valid_selection(self):
        operation = {"action": "delete", "selection": {"system": 3, "section": "sites", "container": 5}}
        self.assertEqual(self.call("/api/memory-save", {"operation": operation})[0], 400)
        self.assertEqual(self.call("/api/memory-preview",
                                   {"operation": {"action": "delete", "selection": {"system": 3, "row": 9}}})[0], 400)
        self.radio.run.assert_not_called()
        self.radio.run.return_value = {"action": "delete", "system_index": 3, "index": 5}
        self.assertEqual(self.call("/api/memory-preview", {"operation": operation})[0], 200)
        self.radio.run.assert_called_once_with("memory-preview", operation)

    def test_radioreference_parse_does_not_contact_the_radio(self):
        content = {"kind": "talkgroups", "text": "Decimal,Alpha Tag,Mode\n100,Dispatch,D\n"}
        status, _, body = self.call("/api/rr-parse", content)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["talkgroups"][0]["id"], 100)
        self.radio.run.assert_not_called()

    def test_radioreference_write_requires_matching_preview(self):
        config = {"type": "P25S", "target": None, "name": "Local System",
                  "sites": [{"name": "Central", "frequencies": [{"mhz": "851.0125"}]}], "talkgroups": []}
        self.assertEqual(self.call("/api/rr-program", {"config": config})[0], 400)
        self.radio.run.assert_not_called()
        self.radio.run.return_value = {"name": "Local System"}
        self.assertEqual(self.call("/api/rr-preview", {"config": config})[0], 200)
        self.assertEqual(self.radio.run.call_args.args[0], "rr-preview")

    def test_live_routes_validate_controls_and_origin(self):
        self.assertEqual(self.call("/api/live-key", {"key": "CLR"})[0], 400)
        self.assertEqual(self.call("/api/live-key", {"key": "scan"}, origin="http://example.invalid")[0], 403)
        self.radio.run.assert_not_called()
        self.radio.run.return_value = {"sent": "scan"}
        self.assertEqual(self.call("/api/live-key", {"key": "scan"})[0], 200)
        self.radio.run.assert_called_once_with("live-key", "scan")
        self.radio.run.reset_mock()
        self.radio.run.return_value = {"rows": []}
        self.assertEqual(self.call("/api/live-display", {})[0], 200)
        self.radio.run.assert_called_once_with("live-display")

    def test_live_display_and_keys_do_not_enter_programming_mode(self):
        scanner_id = [("MDL", "MDL,BCD325P2"), ("VER", "VER,Version 1.11.07")]
        rows = [("HOLD", ""), ("Local, Dispatch", ""), ("TG 100\x80", "_" * 16), ("S0:1", "")]
        display = ",".join(["STS", "0110", *(value for label, mode in rows
                                           for value in (label.ljust(16), mode)),
                            "1", "0", "1", "0", "", "", "3", "RED", "2"])
        port = SerialScript([
            *scanner_id, ("STS", display.encode("latin-1")), *scanner_id, ("KEY,H,P", "KEY,OK"),
            *scanner_id, ("KEY,S,P", "OK"),
            *scanner_id, ("KEY,<,P", "KEY,OK"), *scanner_id, ("KEY,>,P", "KEY,OK"),
        ])
        radio = Radio("/dev/ttyACM0", 115200)
        with patch("web.connect") as connect:
            connect.return_value.__enter__.return_value = Scanner(port)
            result = radio.run("live-display")
            for key in ("hold", "scan", "previous", "next"):
                self.assertEqual(radio.run("live-key", key), {"sent": key})
        self.assertFalse(port.exchanges)
        self.assertEqual(result["rows"][1]["text"].strip(), "Local, Dispatch")
        self.assertTrue(result["rows"][1]["large"])
        self.assertEqual(result["rows"][2]["text"].strip(), "TG 100·")
        self.assertEqual(result["rows"][2]["style"], "_" * 16)
        self.assertEqual(result["signal"], 3)
        self.assertTrue(result["backlight_on"])
        self.assertTrue(result["receiving"])
        self.assertTrue(result["battery_low"])

    def test_996p2_web_controls_and_settings_use_model_specific_commands(self):
        scanner_id = [("MDL", "MDL,BCD996P2"), ("VER", "VER,Version 1.00.00")]
        display = "STS,0000,SCAN,,System,,Group,,Channel,,1,0,0,0,0,0,4,BLUE,2"
        port = SerialScript([
            *scanner_id, ("STS", display),
            *scanner_id, ("KEY,V,P", "KEY,OK"),
            *scanner_id, ("KEY,W,L", "KEY,OK"),
            *scanner_id, ("KEY,Q,P", "KEY,OK"),
            *scanner_id, ("KEY,F,P", "KEY,OK"),
            *scanner_id, ("VOL,29", "VOL,OK"), ("VOL", "VOL,29"),
            *scanner_id, ("PRG", "PRG,OK"), ("BKL,MIDL,BLUE", "BKL,OK"),
            ("BKL", "BKL,MIDL,BLUE"), ("EPG", "EPG,OK"), ("KEY,S,P", "KEY,OK"),
        ])
        radio = Radio("/dev/ttyACM0", 115200)
        with patch("web.connect") as connect:
            connect.return_value.__enter__.return_value = Scanner(port)
            result = radio.run("live-display")
            self.assertEqual(result["connection"]["model"], "BCD996P2")
            self.assertTrue(result["backlight_on"])
            self.assertFalse(result["battery_low"])
            self.assertEqual(result["backlight_color"], "blue")
            self.assertEqual(radio.run("live-key", "light"), {"sent": "light"})
            self.assertEqual(radio.run("live-key", "weather-scan"), {"sent": "weather-scan"})
            self.assertEqual(radio.run("live-key", "close-call"), {"sent": "close-call"})
            self.assertEqual(radio.run("live-key", "scroll-press"), {"sent": "scroll-press"})
            self.assertEqual(radio.run("live-volume", {"level": 29}), {"volume": 29, "max_volume": 29})
            settings = {"backlight_mode": "MIDL", "backlight_color": "BLUE"}
            self.assertEqual(radio.run("settings-save", settings),
                             {"saved": settings, "_scan_resumed": True})
        self.assertFalse(port.exchanges)

    def test_expanded_keypad_sends_only_named_short_presses(self):
        keys = [
            ("menu", "M"), ("function", "F"), ("lockout", "L"), ("scroll-press", "^"),
            ("light", "P"), ("decimal-no", "."), ("enter-yes", "E"),
            *((digit, digit) for digit in "0123456789"),
        ]
        exchanges = [(f"KEY,{code},P", "KEY,OK") for _, code in keys]
        port = SerialScript(exchanges)
        scanner = Scanner(port)
        for action, _ in keys:
            with self.subTest(action=action):
                self.radio.run.return_value = {"sent": action}
                self.assertEqual(self.call("/api/live-key", {"key": action})[0], 200)
                self.radio.run.assert_called_with("live-key", action)
                scanner.press_live_key(action)
        self.assertFalse(port.exchanges)
        self.radio.run.reset_mock()
        self.assertEqual(self.call("/api/live-key", {"key": "P,L"})[0], 400)
        self.assertEqual(self.call("/api/live-key", {"key": 0})[0], 400)
        self.radio.run.assert_not_called()

    def test_live_volume_steps_and_verifies_without_programming_mode(self):
        scanner_id = [("MDL", "MDL,BCD325P2"), ("VER", "VER,Version 1.11.07")]
        port = SerialScript([
            *scanner_id, ("VOL", "VOL,7"), ("VOL,8", "VOL,OK"), ("VOL", "VOL,8"),
            *scanner_id, ("VOL", "VOL,15"),
        ])
        radio = Radio("/dev/ttyACM0", 115200)
        with patch("web.connect") as connect:
            connect.return_value.__enter__.return_value = Scanner(port)
            self.assertEqual(radio.run("live-volume", {"step": 1}), {"volume": 8})
            self.assertEqual(radio.run("live-volume", {"step": 1}), {"volume": 15})
        self.assertFalse(port.exchanges)

    def test_site_quick_keys_change_only_the_selected_key_and_verify(self):
        scanner_id = [("MDL", "MDL,BCD325P2"), ("VER", "VER,Version 1.11.07")]
        before = ["0000010000", "0000000002", *(["0000000000"] * 8)]
        key_ten_on = [before[0], "0000000001", *before[2:]]
        key_six_off = ["0000020000", *key_ten_on[1:]]
        def reply(pages):
            return "QSL," + ",".join(pages)

        start = [*scanner_id, ("PRG", "PRG,OK")]
        end = [("EPG", "EPG,OK"), ("KEY,S,P", "KEY,OK")]
        port = SerialScript([
            *start, ("QSL", reply(before)), (reply(key_ten_on), "QSL,OK"),
            ("QSL", reply(key_ten_on)), *end,
            *start, ("QSL", reply(key_ten_on)), (reply(key_six_off), "QSL,OK"),
            ("QSL", reply(key_six_off)), *end,
            *start, ("QSL", reply(key_six_off)), *end,
        ])
        radio = Radio("/dev/ttyACM0", 115200)
        with patch("web.connect") as connect:
            connect.return_value.__enter__.return_value = Scanner(port)
            self.assertEqual(radio.run("site-quick-key", 10, True), {"key": 10, "enabled": True, "enabled_keys": [6, 10], "_scan_resumed": True})
            self.assertEqual(radio.run("site-quick-key", 6, False), {"key": 6, "enabled": False, "enabled_keys": [10], "_scan_resumed": True})
            self.assertEqual(radio.run("site-quick-key", 11, True), {"key": 11, "enabled": None, "enabled_keys": [10], "_scan_resumed": True})
        self.assertFalse(port.exchanges)

    def test_enabled_quick_keys_reads_all_pages_without_writing(self):
        scanner_id = [("MDL", "MDL,BCD325P2"), ("VER", "VER,Version 1.11.07")]
        pages = ["1000020001", "0000000001", *(["0000000000"] * 7), "0000000010"]
        port = SerialScript([*scanner_id, ("PRG", "PRG,OK"),
                             ("QSL", "QSL," + ",".join(pages)),
                             ("EPG", "EPG,OK"), ("KEY,S,P", "KEY,OK")])
        radio = Radio("/dev/ttyACM0", 115200)
        with patch("web.connect") as connect:
            connect.return_value.__enter__.return_value = Scanner(port)
            self.assertEqual(radio.run("site-quick-key"),
                             {"enabled_keys": [0, 1, 10, 99], "_scan_resumed": True})
        self.assertFalse(port.exchanges)
        self.radio.run.return_value = {"enabled_keys": [0, 1, 10, 99]}
        status, _, body = self.call("/api/enabled-quick-keys", {})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"enabled_keys": [0, 1, 10, 99]})
        self.radio.run.assert_called_once_with("site-quick-key")

    def test_live_adjustment_routes_validate_inputs(self):
        self.assertEqual(self.call("/api/site-quick-key", {"key": 100})[0], 400)
        self.assertEqual(self.call("/api/site-quick-key", {"key": 10, "enabled": 1})[0], 400)
        self.assertEqual(self.call("/api/live-volume", {"level": 30})[0], 400)
        self.assertEqual(self.call("/api/live-volume", {"step": True})[0], 400)
        self.radio.run.assert_not_called()
        self.radio.run.return_value = {"key": 10, "enabled": True}
        self.assertEqual(self.call("/api/site-quick-key", {"key": 10, "enabled": True})[0], 200)
        self.radio.run.assert_called_once_with("site-quick-key", 10, True)

    def test_live_display_returns_control_channel_messages_with_or_without_lcd_data(self):
        message = b"MOT,15C,0,D110,Channel grant\r"
        display = b"STS,0000,SCAN,,System,,Group,,Channel,,1,0,0,0,0,0,4,BLUE,2\r"
        port = SerialScript([
            ("MDL", [message, b"MDL,BCD996P2\r"]), ("VER", "VER,Version 1.00.00"),
            ("STS", [message, display]), ("STS", [message]), ("STS", display), ("MDL", [message]),
        ])
        radio = Radio("/dev/ttyACM0", 115200)
        with patch("web.connect") as connect:
            connect.return_value.__enter__.return_value = Scanner(port)
            result = radio.run("live-display")
            self.assertEqual(result["signal"], 4)
            self.assertEqual(result["control_channel_messages"], [message[:-1].decode()] * 2)
            result = radio.run("live-display")
            self.assertIn("without a scanner reply", result["display_error"])
            self.assertTrue(result["control_channel_timeout"])
            self.assertEqual(result["control_channel_messages"], [message[:-1].decode()])
            self.assertEqual(result["connection"]["model"], "BCD996P2")
            self.assertEqual(radio.run("live-display")["signal"], 4)
            radio.live_identity_expires = 0
            result = radio.run("live-display")
            self.assertTrue(result["control_channel_timeout"])
            self.assertEqual(result["control_channel_messages"], [message[:-1].decode()])
            self.assertNotIn("connection", result)
        self.assertFalse(port.exchanges)

    def test_display_error_still_reports_identified_usb_device(self):
        port = SerialScript([
            ("MDL", "MDL,BCD325P2"), ("VER", "VER,Version 1.11.07"),
            ("STS", "STS,NG"), ("MDL", b"MDL,BCD325P2\x80"),
        ])
        radio = Radio("/dev/ttyACM0", 115200)
        with patch("web.connect") as connect:
            connect.return_value.__enter__.return_value = Scanner(port)
            result = radio.run("live-display")
            self.assertIn("STS: scanner returned NG", result["display_error"])
            self.assertEqual(result["connection"]["port"], "/dev/ttyACM0")
            with self.assertRaisesRegex(ScannerError, "MDL: invalid serial data"):
                radio.run("identify")
        self.assertFalse(port.exchanges)

    def test_usb_detection_uses_metadata_and_prefers_stable_alias(self):
        def device(path, model):
            return SimpleNamespace(device=str(path), product=model,
                                   description=None, interface=None, hwid=None)

        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            serial = directory / "ttyACM0"
            serial.touch()
            alias = directory / "usb-UNIDEN_AMERICA_CORP._BCD325P2_Serial_Port-if00"
            alias.symlink_to(serial)
            unrelated = device(directory / "ttyACM1", "BCD436HP")
            match = device(serial, "BCD325P2 Serial Port")
            with patch("scanner.serial_ports", return_value=[unrelated, match]) as ports:
                with patch.object(Path, "glob", return_value=[alias]):
                    self.assertEqual(find_scanner_port(), str(alias))
                    ports.return_value = [unrelated]
                    self.assertEqual(find_scanner_port(), str(alias))
                with patch.object(Path, "glob", return_value=[]):
                    with self.assertRaisesRegex(ScannerError, "No BCD325P2"):
                        find_scanner_port()
                    ports.return_value = [device(directory / "ttyACM2", "BCD996P2 Serial Port")]
                    self.assertEqual(find_scanner_port(), str(directory / "ttyACM2"))
                    ports.return_value = [match, *ports.return_value]
                    with self.assertRaisesRegex(ScannerError, "More than one BCD325P2"):
                        find_scanner_port()

    def test_web_reports_detected_usb_port_and_rediscovers_after_reconnect(self):
        with patch("web.find_scanner_port", side_effect=["/dev/ttyACM0", "/dev/ttyACM2"]) as detect:
            with patch("web.connect") as connect:
                scanner = connect.return_value.__enter__.return_value
                scanner.identify.return_value = "Version 1.11.07"
                scanner.model = "BCD325P2"
                scanner.live_display.return_value = {"rows": []}
                radio = Radio(None, 115200)
                self.assertEqual(radio.run("identify")["port"], "/dev/ttyACM0")
                info = radio.run("live-display")["connection"]
                self.assertEqual(info, {"port": "/dev/ttyACM2", "model": "BCD325P2",
                                        "firmware": "Version 1.11.07", "baud": 115200})
                connect.assert_called_with("/dev/ttyACM2", 115200, timeout=0.5)
                radio = Radio("/dev/ttyACM7", 115200)
                self.assertEqual(radio.run("identify")["port"], "/dev/ttyACM7")
                self.assertEqual(detect.call_count, 2)
                connect.side_effect = OSError(errno.EAGAIN, "USB lock")
                with self.assertRaisesRegex(UsbPortBusy, "USB port is in use"):
                    radio.run("identify")

    def test_scan_resume_warning_does_not_change_the_programming_response(self):
        self.radio.run.return_value = {"system": "Weather", "index": "1", "_scan_resumed": False}
        request = {"system": "Weather", "csv": "group,name,frequency_mhz\nLocal,NOAA,162.5500\n"}
        status, headers, body = self.call("/api/program", request)
        self.assertEqual(status, 200)
        self.assertEqual(headers["X-Scanner-Scan-Resumed"], "0")
        self.assertEqual(json.loads(body), {"system": "Weather", "index": "1"})

    def test_export_download_and_busy_response(self):
        self.radio.run.return_value = {"systems": []}
        status, headers, body = self.call("/api/export", {})
        self.assertEqual(status, 200)
        self.assertIn('attachment; filename="bcd325p2-', headers["Content-Disposition"])
        self.assertEqual(json.loads(body), {"systems": []})
        self.radio.run.side_effect = Busy("Scanner is busy")
        self.assertEqual(self.call("/api/identify", {})[0], 409)
        for error, reason in ((Busy("Waiting"), "request_in_progress"),
                              (UsbPortBusy("USB port is in use"), "usb_port_in_use")):
            self.radio.run.side_effect = error
            status, _, body = self.call("/api/live-display", {})
            self.assertEqual(status, 409)
            self.assertEqual(json.loads(body)["busy_reason"], reason)

    def test_oversized_request_stops_before_radio_access(self):
        self.assertEqual(self.call("/api/program", {"csv": "x" * MAX_REQUEST})[0], 413)
        self.radio.run.assert_not_called()

    def test_overlapping_live_requests_share_one_serial_read(self):
        entered = Event()
        waiting = Event()
        finish = Event()

        class ObservedFuture(Future):
            def result(self, timeout=None):
                waiting.set()
                return super().result(timeout)

        def read(action):
            entered.set()
            self.assertTrue(finish.wait(2))
            return {"rows": [], "control_channel_messages": ["P25,example"]}

        radio = Radio("/dev/ttyACM0", 115200)
        with patch("web.Future", ObservedFuture), patch.object(radio, "run_serial", side_effect=read) as serial_read:
            with ThreadPoolExecutor(max_workers=2) as workers:
                first = workers.submit(radio.run, "live-display")
                try:
                    self.assertTrue(entered.wait(2))
                    second = workers.submit(radio.run, "live-display")
                    self.assertTrue(waiting.wait(2))
                finally:
                    finish.set()
                first_result, second_result = first.result(2), second.result(2)
                self.assertEqual(first_result, second_result)
                self.assertIsNot(first_result, second_result)
                serial_read.assert_called_once_with("live-display")

    def test_radio_lock_prevents_overlapping_operations(self):
        radio = Radio("/dev/ttyACM0", 115200)
        with radio.lock:
            for action in ("identify", "live-display"):
                with self.assertRaises(Busy):
                    radio.run(action)

    def test_response_handles_client_disconnect_during_headers_or_body(self):
        for stage, error in (("end_headers", BrokenPipeError), ("write", ConnectionResetError)):
            with self.subTest(stage=stage):
                handler = Handler.__new__(Handler)
                handler.send_response = Mock()
                handler.send_header = Mock()
                handler.end_headers = Mock()
                handler.wfile = Mock()
                handler.close_connection = False
                target = handler.end_headers if stage == "end_headers" else handler.wfile.write
                target.side_effect = error
                handler.respond_json(503, {"error": "No scanner reply"})
                self.assertTrue(handler.close_connection)


if __name__ == "__main__":
    unittest.main()
