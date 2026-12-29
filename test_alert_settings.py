import unittest

from alert_settings import alert_target, read_alert_settings, validate_alert_changes, write_alert_settings
from scanner import Scanner, ScannerError
from test_scanner import SerialScript


class AlertSettingsTests(unittest.TestCase):
    def scripted_radio(self, exchanges):
        wire = SerialScript(exchanges)
        self.addCleanup(lambda: self.assertFalse(wire.exchanges))
        return Scanner(wire)

    def test_tone_out_tenth_slot_and_decimal_tones(self):
        original = "TON,0,Dispatch,01549350,NFM,0,2,1,0,00000,,00000,,,,OFF,0,0,,"
        updated = original.replace("00000,,00000", "06006,,10000")
        radio = self.scripted_radio([
            ("TON,0", original),
            ("TON,0", original),
            ("TON,0,,,,,,,,06006,,10000,,,,,,,,", "TON,OK"),
            ("TON,0", updated),
        ])
        target = alert_target("tone-out", 10)
        settings = {row["key"]: row["value"] for row in read_alert_settings(radio, target)}
        self.assertEqual(settings["frequency"], "154.9350")
        changes = validate_alert_changes(target, {"tone_a": "600.6", "tone_b": "1000"})
        self.assertEqual(write_alert_settings(radio, target, changes),
                         {"tone_a": "600.6", "tone_b": "1000.0"})

    def test_weather_priority_only_writes_its_own_field(self):
        target = alert_target("weather", None)
        radio = self.scripted_radio([
            ("WXS", "WXS,2,1,0,,1,"),
            ("WXS,,,1,,,", "WXS,OK"),
            ("WXS", "WXS,2,1,1,,1,"),
        ])
        self.assertEqual(write_alert_settings(radio, target, {"priority": "1"}), {"priority": "1"})

    def test_same_code_retains_zeroes_and_blank_clears_only_that_code(self):
        target = alert_target("same", 5)
        initial = "SGP,Local,029095,029047,------,------,------,------,------,------"
        updated = "SGP,Local,------,029047,------,------,------,------,------,------"
        radio = self.scripted_radio([
            ("SGP,5", initial),
            ("SGP,5", initial),
            ("SGP,5,,------,,,,,,,", "SGP,OK"),
            ("SGP,5", updated),
        ])
        settings = {row["key"]: row["value"] for row in read_alert_settings(radio, target)}
        self.assertEqual(settings["fips_1"], "029095")
        changes = validate_alert_changes(target, {"fips_1": ""})
        self.assertEqual(write_alert_settings(radio, target, changes), {"fips_1": ""})
        with self.assertRaises(ValueError):
            validate_alert_changes(target, {"fips_1": "29095"})

    def test_weather_write_checks_readback(self):
        target = alert_target("weather", None)
        radio = self.scripted_radio([
            ("WXS", "WXS,2,0,0,,0,"),
            ("WXS,,,1,,,", "WXS,OK"),
            ("WXS", "WXS,2,0,0,,0,"),
        ])
        with self.assertRaisesRegex(ScannerError, "differs from scanner readback"):
            write_alert_settings(radio, target, {"priority": "1"})

    def test_restore_clears_previously_programmed_tone_out_frequency(self):
        active = "TON,0,Dispatch,01549350,NFM,0,2,1,0,00000,,00000,,,,OFF,0,0,,"
        empty = active.replace("01549350", "00000000")
        radio = self.scripted_radio([
            ("TON,0", active),
            ("TON,0,,00000000,,,,,,,,,,,,,,,,", "TON,OK"),
            ("TON,0", empty),
        ])
        saved = write_alert_settings(radio, alert_target("tone-out", 10),
                                     {"frequency": "00000000"}, restoring=True)
        self.assertEqual(saved, {"frequency": ""})

    def test_mobile_tone_out_record_and_color_use_mobile_slots(self):
        initial = "TON,0,Dispatch,01549350,NFM,0,2,1,0,00000,,00000,,,0,OFF,0,0,,"
        updated = initial.replace(",,,0,OFF", ",,,1,CYAN")
        radio = self.scripted_radio([
            ("TON,0", initial),
            ("TON,0", initial),
            ("TON,0,,,,,,,,,,,,,1,CYAN,,,,", "TON,OK"),
            ("TON,0", updated),
        ])
        radio.model = "BCD996P2"
        target = alert_target("tone-out", 10)
        settings = {row["key"]: row for row in read_alert_settings(radio, target)}
        self.assertIn({"value": "CYAN", "label": "Cyan"}, settings["alert_light"]["choices"])
        self.assertEqual(write_alert_settings(radio, target, {"record": "1", "alert_light": "CYAN"}),
                         {"record": "1", "alert_light": "CYAN"})
