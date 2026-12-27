import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

import profiles
from scanner import ScannerError


FIRMWARE = "Version 1.11.07"


def conventional_record(label, group="-1"):
    return ["CNV", label, ".", "0", "0", "2", *([""] * 5), "-1", "-1", group, group, "1",
            ".", *([""] * 5), "NONE", "0", "0", "400", "0", ""]


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.backups = TemporaryDirectory()
        self.addCleanup(self.backups.cleanup)
        backup_dir = patch.object(profiles, "BACKUP_DIR", Path(self.backups.name))
        backup_dir.start()
        self.addCleanup(backup_dir.stop)
        self.radio = Mock(model="BCD325P2")
        self.radio.systems.return_value = [(10, conventional_record("Previous", "11"))]
        self.pages = ["0000000000"] * 10
        self.radio.read_site_quick_key_pages.return_value = self.pages
        group = ["C", "Weather", ".", "0", "-1", "-1", "10", "12", "12", "1",
                 "00000000N", "000000000W", "20", "0"]
        channel = ["Local Weather", "01625500", "FM", "0", "0", "0", "0", "0", "0", "0",
                   "-1", "-1", "10", "11", "", "1", "", "NONE", "OFF", "0", "0"]
        self.radio.chain.side_effect = lambda command, *_: {
            "GIN": [(11, group)], "CIN": [(12, channel)],
        }[command]
        self.radio.ask.return_value = ["0000000000"]
        self.original = profiles.capture(self.radio, FIRMWARE)
        self.incoming = json.loads(json.dumps(self.original))
        self.incoming["systems"][0]["settings"][0] = "New Location"
        self.incoming["checksum"] = profiles.content_signature(
            {key: value for key, value in self.incoming.items() if key != "checksum"})

    def preview(self):
        return profiles.replacement(self.radio, FIRMWARE, self.incoming)

    def test_round_trip_with_backup_before_deletion_and_channel_verification(self):
        plan = self.preview()
        self.assertEqual(plan["counts"]["channels"], 1)
        self.radio.set.assert_not_called()
        original_roster = self.radio.systems.return_value
        new_record = conventional_record("New Location", "21")
        self.radio.systems.side_effect = [original_roster, [], [(20, new_record)]]
        self.radio.allocate.side_effect = ["20", "21", "22"]
        group = ["C", "Weather", ".", "0", "-1", "-1", "20", "22", "22", "1",
                 "00000000N", "000000000W", "20", "0"]
        channel = ["Local Weather", "01625500", "FM", "0", "0", "0", "0", "0", "0", "0",
                   "-1", "-1", "20", "21", "", "1", "", "NONE", "OFF", "0", "0"]
        self.radio.ask.side_effect = lambda command, *args, **kwargs: {
            "SIN": new_record, "QGL": ["0000000000"], "GIN": group, "CIN": channel,
        }[command]

        def check_backup(command, *args):
            if command == "DSY":
                path, = Path(self.backups.name).glob("*.json")
                saved = json.loads(path.read_text())
                self.assertEqual(saved["systems"], self.original["systems"])
                self.assertEqual(profiles.validate_profile(saved)["channels"], 1)

        self.radio.set.side_effect = check_backup
        result = profiles.replacement(self.radio, FIRMWARE, self.incoming, plan["signature"])
        self.assertEqual(result["counts"]["systems"], 1)
        self.assertTrue(Path(result["backup"]).is_file())
        self.radio.set.assert_any_call("DSY", 10)
        self.radio.set.assert_any_call("CIN", "22", *self.incoming["systems"][0]["containers"]["channels"][0]["rows"][0])

    def test_preview_stale_or_backup_fails_before_deletion(self):
        plan = self.preview()
        old = self.radio.systems.return_value
        self.radio.systems.return_value = [(10, conventional_record("Changed"))]
        with self.assertRaisesRegex(ScannerError, "Preview"):
            profiles.replacement(self.radio, FIRMWARE, self.incoming, plan["signature"])
        self.radio.systems.return_value = old
        with patch.object(profiles, "save_backup", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                profiles.replacement(self.radio, FIRMWARE, self.incoming, plan["signature"])
        self.radio.set.assert_not_called()

    def test_write_failure_keeps_recovery_file(self):
        plan = self.preview()
        self.radio.set.side_effect = ScannerError("USB disconnected")
        with self.assertRaisesRegex(ScannerError, r"verified|verifying 0.*recovery profile") as raised:
            profiles.replacement(self.radio, FIRMWARE, self.incoming, plan["signature"])
        backup, = Path(self.backups.name).glob("*.json")
        self.assertIn(str(backup), str(raised.exception))
        self.radio.allocate.assert_not_called()

    def test_dmr_color_is_retried_and_lockout_is_written_separately(self):
        radio = Mock()
        frequency = ["09353500", "29", "1", "", "", "", "", "15"]
        reply = ["09353500", "29", "0", "-1", "-1", "20", "21", "", "", "", "", "4351"]
        radio.ask.side_effect = [reply, [*reply[:-1], "4111"],
                                [*reply[:2], "1", *reply[3:-1], "100F"]]
        profiles.write_dmr_frequency(radio, "22", "20", "21", frequency)
        self.assertEqual(radio.set.call_args_list, [
            call("TFQ", "22", "09353500", "29", "", "", "", "", "", "15"),
            call("TFQ", "22", "", "", "", "", "", "", "", "100F"),
            call("TFQ", "22", "", "", "1", "", "", "", "", ""),
        ])

    def test_backup_preserves_reported_4351_without_accepting_it_as_color_15(self):
        radio = Mock()
        reply = ["09353500", "29", "0", "-1", "-1", "20", "21", "", "", "", "", "4351"]
        radio.ask.return_value = reply
        saved = profiles.frequency_fields("dmr_frequency", 22, reply)
        self.assertEqual(saved[-1], "4351")
        profiles.validate_rows([saved], "dmr_frequency")
        profiles.write_dmr_frequency(radio, "22", "20", "21", saved)
        with self.assertRaisesRegex(ScannerError, "color 15 did not confirm.*4351"):
            profiles.write_dmr_frequency(radio, "22", "20", "21", [*saved[:-1], "15"])

    def test_dmr_check_removes_probe_and_preserves_original_systems_on_failure(self):
        system = self.incoming["systems"][0]
        system["type"] = "TRBO"
        system["settings"][1] = ""
        system["trunk"] = ["1"] + [""] * 24
        system["containers"] = {
            "sites": [{"settings": ["DMR site", "."] + [""] * 17, "band": [],
                       "rows": [["09353500", "29", "0", "", "", "", "", "15"]]}],
            "talkgroups": [],
        }
        self.incoming["checksum"] = profiles.content_signature(
            {key: value for key, value in self.incoming.items() if key != "checksum"})
        plan = self.preview()
        self.radio.allocate.side_effect = ["20", "21", "22"]
        self.radio.synchronized = True
        with patch.object(profiles, "write_dmr_frequency", side_effect=ScannerError("Color unavailable")):
            with self.assertRaisesRegex(ScannerError, "Stopped before removing original systems"):
                profiles.replacement(self.radio, FIRMWARE, self.incoming, plan["signature"])
        self.assertEqual([item for item in self.radio.set.call_args_list if item.args[0] == "DSY"],
                         [call("DSY", "20")])
        backup, = Path(self.backups.name).glob("*.json")
        self.assertEqual(json.loads(backup.read_text())["systems"], self.original["systems"])

    def test_quick_key_only_updates_matching_memory_without_deleting_systems(self):
        profile = self.incoming
        profile["systems"][0]["settings"][1] = "2"
        profile["quick_keys"][0] = "0200000000"
        current = conventional_record("New Location")
        current[2] = "2"
        self.radio.systems.return_value = [(40, current)]
        self.radio.read_site_quick_key_pages.side_effect = [
            ["0100000000", *self.pages[1:]], ["0100000000", *self.pages[1:]], profile["quick_keys"],
        ]
        result = profiles.apply_quick_key_states(self.radio, profile)
        self.assertEqual(result, {"enabled": [], "disabled": [2], "unconfirmed": []})
        self.radio.set.assert_called_once_with("QSL", *profile["quick_keys"])
        self.radio.site_quick_key.assert_called_once_with(2, False)
        self.radio.allocate.assert_not_called()

    def test_quick_key_only_refuses_wrong_memory_and_reports_unassigned(self):
        profile = self.incoming
        profile["systems"][0]["settings"][1] = "99"
        profile["quick_keys"][-1] = "0000000010"
        with self.assertRaisesRegex(ScannerError, "assignments differ"):
            profiles.apply_quick_key_states(self.radio, profile)
        current = conventional_record("New Location")
        current[2] = "99"
        self.radio.systems.return_value = [(40, current)]
        self.radio.read_site_quick_key_pages.return_value = ["0000000000"] * 10
        self.assertEqual(profiles.apply_quick_key_states(self.radio, profile)["unconfirmed"],
                         [{"key": 99, "enabled": True, "unassigned": True}])
        self.radio.set.assert_not_called()

    def test_wrong_format_checksum_or_target(self):
        with self.assertRaisesRegex(ValueError, "Download location profile"):
            profiles.validate_profile({"format_version": 2})
        self.radio.model = "BCD996P2"
        with self.assertRaisesRegex(ValueError, "connected scanner is BCD996P2"):
            self.preview()
        self.incoming["systems"][0]["settings"][0] = "Changed"
        with self.assertRaisesRegex(ValueError, "changed or is damaged"):
            self.preview()
        self.radio.set.assert_not_called()


if __name__ == "__main__":
    unittest.main()
