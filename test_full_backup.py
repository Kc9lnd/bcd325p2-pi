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
