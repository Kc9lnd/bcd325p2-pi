from pathlib import Path
import json
import unittest
from unittest.mock import Mock

from test_scanner import SerialScript
from radio_settings import validate_settings, write_settings
from scanner import Scanner, ScannerError
from trunk import program_p25, snapshot_p25, validate_p25

EXAMPLE = Path(__file__).with_name("example-p25.json")


def config():
    return json.loads(EXAMPLE.read_text())


class TrunkTests(unittest.TestCase):
    def test_validates_before_programming(self):
        data = config()
        parsed = validate_p25(data)
        self.assertEqual(parsed["sites"][0]["frequencies"][1],
                         {"mhz": "851.00625", "serial_mhz": "851.0062"})
        data["sites"][0]["frequencies_mhz"].append("851.0062")
        with self.assertRaisesRegex(ValueError, "Duplicate site frequency"):
            validate_p25(data)
        data = config()
        data["groups"][0]["talkgroups"][0]["id"] = True
        with self.assertRaisesRegex(ValueError, "Talkgroup ID"):
            validate_p25(data)
        data = config()
        data["sites"][0]["name"] = "Bad\rCommand"
        with self.assertRaises(ValueError):
            validate_p25(data)

    def radio(self):
        radio = Mock(spec=Scanner)
        radio.systems.return_value = []
        radio.allocate.side_effect = ["1", "2", "3", "4", "5", "6"]
        trunk = [""] * 29
        trunk[0], trunk[23], trunk[24] = "0", "42", "0"
        radio.ask.side_effect = [
            ["P25S", "P25 Test"], trunk, ["", "Example Site"],
            ["08510125"], ["08510063"], ["T", "Example Group"], ["Example TG", "01001"],
        ]
        return radio

    def test_creates_p25_and_enables_sites_after_readback(self):
        radio = self.radio()
        self.assertEqual(program_p25(radio, validate_p25(config())), "1")
        self.assertEqual([call.args for call in radio.allocate.call_args_list], [
            ("CSY", "P25S", 0), ("AST", "1", ""), ("ACC", "2"), ("ACC", "2"),
            ("AGT", "1"), ("ACT", "5"),
        ])
        commands = [call.args for call in radio.set.call_args_list]
        self.assertEqual([(entry[0], len(entry) - 1) for entry in commands],
                         [("SIN", 22), ("TRN", 26), ("SIF", 20), ("TFQ", 9),
                          ("TFQ", 9), ("GIN", 8), ("TIN", 14), ("SIF", 20)])
        self.assertEqual(commands[2][5], 1)
        self.assertEqual(commands[-1][5], 0)
        self.assertEqual(commands[1][22], 0)  # decimal talkgroup ID format
        self.assertEqual(commands[3][2], "08510125")
        self.assertEqual(commands[4][2], "08510062")
        self.assertEqual(commands[6][3], 1001)

    def test_frequency_mismatch_leaves_site_locked(self):
        radio = self.radio()
        radio.ask.side_effect = [
            *list(radio.ask.side_effect)[:3], ["08510130"],
        ]
        with self.assertRaisesRegex(ScannerError, "TFQ"):
            program_p25(radio, validate_p25(config()))
        self.assertEqual([call.args[0] for call in radio.set.call_args_list],
                         ["SIN", "TRN", "SIF", "TFQ"])

    def test_snapshot_follows_trunk_and_site_lists(self):
        radio = Scanner(None)
        radio.ask = Mock()
        trunk = [""] * 29
        trunk[20:24] = ["4", "4", "90", "91"]
        site = [""] * 15
        site[1] = "My Site"
        site[13:15] = ["3", "3"]
        group = [""] * 9
        group[1] = "My Group"
        group[7:9] = ["5", "5"]
        radio.ask.side_effect = [trunk, site, ["08510125", "", "0", "0", "0", "1", "2"],
                                 group, ["Talkgroup", "1234", *[""] * 8]]
        system = {"index": 1}
        snapshot_p25(radio, system, ["2", "2"])
        self.assertEqual(system["sites"][0]["frequencies"][0]["frequency_mhz"], "851.0125")
        self.assertEqual(system["talkgroup_groups"][0]["talkgroups"][0]["id"], "1234")
        self.assertIn(("GIN", "4"), [call.args for call in radio.ask.call_args_list])
        self.assertNotIn(("GIN", "90"), [call.args for call in radio.ask.call_args_list])

    def test_empty_talkgroup_list_with_separate_lockout_indices(self):
        radio = Scanner(None)
        radio.ask = Mock(return_value=[""] * 20 + ["0", "0", "90", "91"] + ["0"] * 5)
        system = {"index": 1}
        snapshot_p25(radio, system, ["0", "0"])
        self.assertEqual(system["talkgroup_groups"], [])
        radio.ask.assert_called_once_with("TRN", 1, minimum=29)

    def test_settings_write_only_requested_fields(self):
        radio = Mock(spec=Scanner)
        radio.model = "BCD325P2"
        radio.ask.side_effect = [["10"], ["0", "0", "1"]]
        changes = validate_settings({"volume": 10, "key_beep": 0})
        self.assertEqual(write_settings(radio, changes), changes)
        self.assertEqual([call.args for call in radio.set.call_args_list],
                         [("VOL", 10), ("KBP", 0, "", "")])
        with self.assertRaises(ValueError):
            validate_settings({"erase_memory": True})


class OpeningMessageTests(unittest.TestCase):
    def test_updates_opening_message_and_returns_factory_text_after_reset(self):
        changes = validate_settings({"opening_line_2": "MBNet Scanner", "opening_line_4": ""})
        radio = Scanner(SerialScript([
            ("OMS,,MBNet Scanner,, ", "OMS,OK"),
            ("OMS", "OMS,Uniden,MBNet Scanner,Ready,BCD325P2"),
        ]))
        self.assertEqual(write_settings(radio, changes),
                         {"opening_line_2": "MBNet Scanner", "opening_line_4": "BCD325P2"})
        self.assertFalse(radio.port.exchanges)

    def test_rejects_opening_message_serial_delimiters_and_long_text(self):
        for text in ("Line,Injected", "Line\rInjected", "X" * 17):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "Opening message"):
                validate_settings({"opening_line_1": text})


if __name__ == "__main__":
    unittest.main()
