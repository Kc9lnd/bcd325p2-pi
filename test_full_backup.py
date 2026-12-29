from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import Mock, patch

import full_backup
import profiles
from alert_settings import ALERT_SECTIONS
from scanner import ScannerError


class FullBackupTests(unittest.TestCase):
    def setUp(self):
        self.radio = Mock(model="BCD325P2")
        self.radio.systems.return_value = []
        self.radio.read_site_quick_key_pages.return_value = ["0000000000"] * 10
        self.settings = {"volume": 4, "opening_line_1": "Test scanner"}
        values = {"delay": "2", "modulation": "AUTO", "alert_light": "OFF",
                  "name": "", "frequency": "", "tone_a": "0.0", "tone_b": "0.0"}
        self.alerts = {section: [{key: values.get(key, "" if key.startswith("fips_") else "0")
                                  for key in slots if key}
                                 for _, (_, _, slots) in entries]
                       for section, entries in ALERT_SECTIONS.items()}
        self.alerts["weather"][5]["fips_8"] = "029095"
        self.profile = profiles.capture(self.radio, "1.11.07")
        self.backup = full_backup.package(self.profile, self.settings, self.alerts)

    def test_recovery_file_has_device_settings_before_memory_write(self):
        plan = full_backup.full_replacement(self.radio, "1.11.07", self.backup)
        self.radio.set.assert_not_called()
        with TemporaryDirectory() as directory, patch.object(profiles, "BACKUP_DIR", Path(directory)), \
                patch.object(full_backup, "read_device", return_value=(self.settings, self.alerts)):
            result = full_backup.full_replacement(self.radio, "1.11.07", self.backup, plan["signature"])
            saved = json.loads(Path(result["backup"]).read_text())
            full_backup.validate_backup(saved)
            self.assertEqual(saved["alerts"]["weather"][5]["fips_8"], "029095")
            self.assertEqual(saved["settings"], self.settings)

    def test_changed_or_incomplete_backup_is_rejected(self):
        damaged = deepcopy(self.backup)
        damaged["alerts"]["tone_out"].pop()
        with self.assertRaisesRegex(ValueError, "damaged"):
            full_backup.validate_backup(damaged)
        with self.assertRaisesRegex(ValueError, "missing"):
            full_backup.package(self.profile, self.settings, damaged["alerts"])

    def test_device_restore_propagates_unverified_readback(self):
        old_settings = {**self.settings, "volume": 3}
        with patch.object(full_backup, "read_device", return_value=(old_settings, self.alerts)), \
                patch.object(full_backup, "write_settings") as write:
            with self.assertRaisesRegex(ScannerError, "differ from the backup"):
                full_backup.restore_device(self.radio, self.backup)
            write.assert_called_once_with(self.radio, {"volume": 4})

    def test_mobile_legacy_backup_retains_current_record_output(self):
        radio = Mock(model="BCD996P2")
        radio.systems.return_value = []
        radio.read_site_quick_key_pages.return_value = ["0000000000"] * 10
        profile = profiles.capture(radio, "1.11.07")
        payload = {**self.backup, "profile": profile, "model": radio.model}
        payload.pop("checksum")
        legacy = {**payload, "checksum": profiles.content_signature(payload)}
        full_backup.validate_backup(legacy)
        current_alerts = deepcopy(self.alerts)
        for slot in current_alerts["tone_out"]:
            slot["record"] = "1"
        full_backup.validate_backup(full_backup.package(profile, self.settings, current_alerts))
        with patch.object(full_backup, "read_device", return_value=(self.settings, current_alerts)), \
                patch.object(full_backup, "write_alert_settings") as write:
            full_backup.restore_device(radio, legacy)
            write.assert_not_called()

    def test_individual_backups_restore_only_the_selected_section(self):
        for section, saved, current in (
            ("settings", self.settings, {**self.settings, "volume": 3}),
            ("tone_out", self.alerts["tone_out"], [
                {**self.alerts["tone_out"][0], "name": "Before"}, *self.alerts["tone_out"][1:]
            ]),
            ("weather", self.alerts["weather"], [
                *self.alerts["weather"][:5], {**self.alerts["weather"][5], "fips_8": ""}
            ]),
        ):
            with self.subTest(section=section), \
                    patch.object(full_backup, "read_backup_section", side_effect=[saved, current, current, saved]) as read, \
                    patch.object(full_backup, "save_backup", return_value="recovery.json") as recovery, \
                    patch.object(full_backup, "write_settings") as settings, \
                    patch.object(full_backup, "write_alert_settings") as alerts:
                backup = full_backup.capture_section_backup(self.radio, section)
                plan = full_backup.restore_section(self.radio, backup)
                self.assertEqual(plan["changes"], 1)
                settings.assert_not_called()
                alerts.assert_not_called()
                restored = full_backup.restore_section(self.radio, backup, plan["signature"])
                self.assertEqual(restored["backup"], "recovery.json")
                self.assertTrue(all(args == (self.radio, section) for args, _ in read.call_args_list))
                self.assertEqual(recovery.call_args.args[0]["values"], current)
                self.assertEqual(settings.call_count, int(section == "settings"))
                self.assertEqual(alerts.call_count, int(section != "settings"))

    def test_section_restore_rejects_wrong_model_and_stale_preview(self):
        backup = full_backup.package_section(self.radio.model, "settings", self.settings)
        with self.assertRaisesRegex(ValueError, "individual backup"):
            full_backup.validate_section_backup(backup, "weather")
        with self.assertRaisesRegex(ValueError, "connected scanner"):
            full_backup.restore_section(Mock(model="BCD996P2"), backup)
        with patch.object(full_backup, "read_backup_section", return_value=self.settings), \
                patch.object(full_backup, "save_backup") as recovery:
            with self.assertRaisesRegex(ScannerError, "Preview"):
                full_backup.restore_section(self.radio, backup, "0" * 64)
            recovery.assert_not_called()

    def test_mobile_indexed_settings_are_written_and_verified(self):
        from radio_settings import write_settings
        from scanner import Scanner
        from test_scanner import SerialScript

        wire = SerialScript([
            ("GDO,,1,,-6.0,DEG", "GDO,OK"), ("GDO", "GDO,1,1,0,-6.0,DEG"),
            ("DBC,31,2500,AM", "DBC,OK"), ("DBC,31", "DBC,2500,AM"),
        ])
        radio = Scanner(wire)
        radio.model = "BCD996P2"
        changes = {"gps_units": 1, "gps_time_zone": "-6.0", "gps_position_format": "DEG",
                   "band_31_step": 2500, "band_31_mode": "AM"}
        self.assertEqual(write_settings(radio, changes), changes)
        self.assertFalse(wire.exchanges)
