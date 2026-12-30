from collections import deque
from contextlib import redirect_stderr
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scanner import Channel, Rejected, Scanner, ScannerError, frequency, load_csv, parse_csv


class SerialScript:
    def __init__(self, exchanges):
        self.exchanges = deque(exchanges)
        self.reply = None

    def write(self, request):
        expected, reply = self.exchanges.popleft()
        if request != expected.encode("ascii") + b"\r":
            raise AssertionError(f"Expected {expected!r}, sent {request!r}")
        if isinstance(reply, bytes):
            self.reply = reply + b"\r"
        else:
            self.reply = reply.encode("ascii") + b"\r" if reply is not None else b""
        return len(request)

    def read_until(self, delimiter, size):
        assert delimiter == b"\r"
        return self.reply


SYSTEM = "SIN,CNV,Existing,.,0,0,2,,,,,,0,0,2,2,1"
GROUP = "GIN,C,Weather,.,0,0,0,1,3,4,1"
CHANNEL = "CIN,Weather,01625500,FM,0,0,0,0,0,0,0,0,4,1,2,,1"
STAGED = "SIN,1,Pi Test,.,,1,,,,,,,,,,,,,,,,,"
ENABLED = "SIN,1,Pi Test,.,,0,,,,,,,,,,,,,,,,,"


class ScannerTests(unittest.TestCase):
    def test_conventional_channel_writes_and_verifies_advanced_settings(self):
        csv = io.StringIO(
            "group,name,frequency_mhz,audio_type,analog_tone,tone_lockout,attenuation,priority,"
            "number_tag,alert_tone,alert_level,alert_color,alert_pattern,volume_offset\n"
            "Local,Analog,162.5500,analog,CTCSS 100.0,true,true,true,12,3,5,RED,1,-2\n"
        )
        channel = parse_csv(csv)["Local"][0]
        wire = SerialScript([
            ("ACC,2", "ACC,3"),
            ("CIN,3,Analog,01625500,AUTO,76,1,0,1,1,3,5,,1,,12,RED,1,-2", "CIN,OK"),
            ("CIN,3", "CIN,Analog,01625500,FM,76,1,0,1,1,3,5,0,0,1,2,,1,,012,RED,1,-2"),
        ])
        Scanner(wire).import_channel(2, channel)
        self.assertFalse(wire.exchanges)

    def test_new_channel_code_options_are_audio_specific(self):
        header = "group,name,frequency_mhz,audio_type,digital_code\n"
        with self.assertRaisesRegex(ValueError, "Digital Only"):
            parse_csv(io.StringIO(header + "Local,Analog,162.5500,analog,NAC 293\n"))
        groups = parse_csv(io.StringIO(header + "Local,Digital,462.5500,digital,CC 15\n"))
        wire = SerialScript([
            ("ACC,2", "ACC,3"),
            ("CIN,3,Digital,04625500,AUTO,,0,0,0,0,0,0,,2,100F,,,,", "CIN,OK"),
            ("CIN,3", "CIN,Digital,04625500,NFM,0,0,0,0,0,0,0,0,0,1,2,,2,4111"),
        ])
        Scanner(wire).import_channel(2, groups["Local"][0])
        self.assertFalse(wire.exchanges)

    def radio(self, exchanges):
        port = SerialScript(exchanges)
        self.addCleanup(lambda: self.assertFalse(port.exchanges))
        return Scanner(port)

    def test_handheld_display_distinguishes_unreported_dimmer_from_backlight_off(self):
        status = "STS,0000,SCAN,,System,,Group,,Channel,,0,0,0,0,,,2"
        for tail, lit in (("", None), (",RED,", None), (",OFF,", False), (",RED,0", False),
                          (",RED,1", True), (",RED,2", True), (",RED,3", True),
                          (",RED,unknown", None)):
            with self.subTest(tail=tail):
                radio = self.radio([("STS", status + tail)])
                display = radio.live_display()
                self.assertEqual(display["signal"], 2)
                self.assertIs(display["backlight_on"], lit)

    def test_display_keeps_priority_indicators_in_their_lcd_cells(self):
        def status(top_row):
            rows = [top_row, "County, Dispatch", "\x8c  \xa3\xa4\xa5", "S0:1"]
            cells = ",".join(f"{row:<16}," for row in rows)
            return f"STS,0100,{cells},0,0,0,0,0,0,3,BLUE,2".encode("latin-1")

        priority_on = status("\x8b  \xa1\xa2  \xa6\xa7 GPS")
        priority_off = status("\x8b      \xaa\xab GPS")
        radio = self.radio([("STS", priority_on), ("STS", priority_off)])
        radio.model = "BCD996P2"
        on_frame = radio.live_display()
        off_frame = radio.live_display()
        self.assertEqual(on_frame["rows"][0]["glyphs"][1], {
            "start": 3, "cells": 2, "text": "PRI", "label": "Priority scan", "reverse": False,
        })
        signal_glyph = {"start": 7, "cells": 2, "kind": "signal"}
        self.assertEqual(on_frame["rows"][0]["glyphs"][2], signal_glyph)
        self.assertEqual(off_frame["rows"][0]["glyphs"][1:], [signal_glyph])
        self.assertEqual(on_frame["signal"], 3)
        self.assertEqual(on_frame["rows"][0]["text"][10:13], "GPS")
        self.assertEqual(on_frame["rows"][1]["text"], "County, Dispatch")
        self.assertEqual([(glyph["start"], glyph["text"], glyph["reverse"])
                          for glyph in on_frame["rows"][2]["glyphs"]],
                         [(0, "P", True), (3, "ATT", False)])
        handheld = self.radio([("STS", priority_on)])
        self.assertEqual(handheld.live_display()["rows"][0], on_frame["rows"][0])

    def test_display_reads_idle_and_active_trunking_bars_on_both_models(self):
        for model, tail in (("BCD996P2", "0,0,2,BLUE,2"), ("BCD325P2", "0,2,RED,2"),
                            ("BCD325P2", "0,0,2,RED,2")):
            with self.subTest(model=model, tail=tail):
                rows = ["\xa7", "Site 2-1", "Talkgroup", "\xb4\xae\xaf\xb0", "S0:1", "GRP"]
                cells = ",".join(f"{row:<16}," for row in rows)
                status = f"STS,011000,{cells},1,0,0,0,{tail}".encode("latin-1")
                radio = self.radio([("STS", status)])
                radio.model = model
                frame = radio.live_display()
                glyphs = frame["rows"][3]["glyphs"]
                self.assertEqual([(glyph["start"], glyph["kind"], glyph["bars"]) for glyph in glyphs], [
                    (0, "activity", (False, False)), (1, "activity", (True, False)),
                    (2, "activity", (False, True)), (3, "activity", (True, True)),
                ])
                self.assertEqual(frame["signal"], 2)
                self.assertTrue(frame["backlight_on"])

    def test_mobile_display_renders_nfm_when_the_scanner_sends_it(self):
        def status(detail):
            rows = ["", "Site 2-1", "Talkgroup", detail, "S0:1", "GRP"]
            cells = ",".join(f"{row:<16}," for row in rows)
            return f"STS,011000,{cells},1,0,0,0,0,0,3,BLUE,2".encode("latin-1")

        radio = self.radio([
            ("STS", status("  \x9d\x9e\xcb\xd7 P25")),
            ("STS", status("  \x9d\x9e\xa3\xa4\xa5")),
            ("STS", status("UID: 123456")),
        ])
        radio.model = "BCD996P2"
        status_row = radio.live_display()["rows"][3]
        self.assertEqual(status_row["glyphs"], [
            {"start": 2, "cells": 2, "text": "NFM", "label": "Narrowband FM", "reverse": False},
        ])
        self.assertEqual(status_row["text"][4:10], "   P25")
        attenuation_row = radio.live_display()["rows"][3]
        self.assertEqual([(glyph["start"], glyph["text"]) for glyph in attenuation_row["glyphs"]],
                         [(2, "NFM"), (4, "ATT")])
        uid_row = radio.live_display()["rows"][3]
        self.assertEqual(uid_row["text"].strip(), "UID: 123456")
        self.assertNotIn("glyphs", uid_row)

    def test_display_renders_scan_direction_in_large_lcd_rows(self):
        for label in ("ID SCAN", "ID SEARCH"):
            for wire_arrow, arrow in (("\x81", "↑"), ("\x82", "↓")):
                with self.subTest(label=label, arrow=arrow):
                    rows = ["", "Site 2-1", f" {label:<10} {wire_arrow}", "", "S0:1", "GRP"]
                    cells = ",".join(f"{row:<16}," for row in rows)
                    status = f"STS,011000,{cells},0,0,0,0,0,0,3,BLUE,2".encode("latin-1")
                    radio = self.radio([("STS", status)])
                    radio.model = "BCD996P2"
                    row = radio.live_display()["rows"][2]
                    self.assertTrue(row["large"])
                    self.assertEqual(row["text"].strip(), f"{label:<10} {arrow}")

    def test_mobile_display_reads_close_call_icon_independently_of_led(self):
        def status(top_tiles, bottom_tiles, led):
            rows = [f"  {top_tiles} Scan", f"  {bottom_tiles} GPS", "Channel", "S0:1"]
            cells = ",".join(f"{row:<16}," for row in rows)
            return f"STS,0010,{cells},0,0,0,0,{led},0,0,BLUE,2".encode("latin-1")

        radio = self.radio([
            ("STS", status("\x87\x88", "\x89\x8a", 0)),
            ("STS", status("\xb5\xb6", "\xb7\xb8", 0)),
            ("STS", status("  ", "  ", 1)),
        ])
        radio.model = "BCD996P2"
        priority, dnd, off = (radio.live_display() for _ in range(3))
        for frame, label, is_dnd in ((priority, "Close Call Priority", False),
                                     (dnd, "Close Call Do Not Disturb", True)):
            self.assertEqual(frame["rows"][0]["glyphs"], [
                {"start": 2, "cells": 2, "kind": "close-call", "label": label, "dnd": is_dnd},
            ])
            self.assertEqual(frame["rows"][1]["glyphs"], [
                {"start": 2, "cells": 2, "kind": "close-call", "label": "", "dnd": False},
            ])
            self.assertFalse(frame["close_call"])
        self.assertNotIn("glyphs", off["rows"][0])
        self.assertTrue(off["close_call"])

    def test_read_restores_only_a_continuous_backlight_that_went_dark(self):
        frame = "STS,0000,SCAN,,System,,Group,,Channel,,0,0,0,0,,,2,RED,"
        for mode, before, after, restore in (("IF", "2", "0", True), ("IF", "2", "2", False),
                                             ("IF", "2", "", False), ("SQ", "2", None, False),
                                             ("IF", "0", None, False)):
            with self.subTest(mode=mode, before=before, after=after):
                exchanges = [("STS", frame + before), ("PRG", "PRG,OK")]
                if before == "2":
                    exchanges.append(("BLT", f"BLT,{mode},,2"))
                exchanges.extend([("EPG", "EPG,OK"), ("KEY,S,P", "KEY,OK")])
                if after is not None:
                    exchanges.append(("STS", frame + after))
                if restore:
                    exchanges.append(("KEY,P,P", "KEY,OK"))
                radio = self.radio(exchanges)
                with radio.programming(resume_scan=True, preserve_backlight=True):
                    pass
                self.assertTrue(radio.scan_resumed)

    def test_resume_scan_preserves_a_rejected_write(self):
        radio = self.radio([
            ("PRG", "PRG,OK"), ("SIF,2", "SIF,NG"), ("EPG", "EPG,OK"),
            ("KEY,S,P", "KEY,OK"),
        ])
        with self.assertRaisesRegex(Rejected, "SIF: scanner returned NG"):
            with radio.programming(resume_scan=True):
                radio.ask("SIF", 2)
        self.assertTrue(radio.scan_resumed)

    def test_resume_scan_waits_for_programming_exit(self):
        radio = self.radio([("PRG", "PRG,OK"), ("EPG", "EPG,NG")])
        with self.assertRaisesRegex(Rejected, "EPG: scanner returned NG"):
            with radio.programming(resume_scan=True):
                pass
        self.assertIsNone(radio.scan_resumed)

    def test_resume_failure_can_be_reported_after_successful_programming(self):
        radio = self.radio([("PRG", "PRG,OK"), ("EPG", "EPG,OK"), ("KEY,S,P", "KEY,NG")])
        with redirect_stderr(io.StringIO()):
            with radio.programming(resume_scan=True):
                pass
        self.assertFalse(radio.scan_resumed)

    def test_snapshot_follows_channel_chain(self):
        radio = self.radio([
            ("MDL", "MDL,BCD325P2"), ("VER", "VER,Version 1.00.00"),
            ("PRG", "PRG,OK"), ("SCT", "SCT,1"), ("SIH", "SIH,1"), ("SIT", "SIT,1"),
            ("SIN,1", SYSTEM), ("GIN,2", GROUP), ("CIN,3", CHANNEL),
            ("CIN,4", CHANNEL.replace("01625500", "01624000").replace(",0,4,1,2", ",3,0,1,2")),
            ("EPG", "EPG,OK"),
        ])
        firmware = radio.identify()
        with radio.programming():
            snapshot = radio.snapshot(firmware)
        channels = snapshot["systems"][0]["groups"][0]["channels"]
        self.assertEqual([ch["frequency_mhz"] for ch in channels], ["162.5500", "162.4000"])

    def test_import_verifies_the_channel_before_enabling_system(self):
        radio = self.radio([
            ("PRG", "PRG,OK"), ("SCT", "SCT,0"), ("CSY,CNV,0", "CSY,1"),
            (STAGED, "SIN,OK"), ("AGC,1", "AGC,2"), ("GIN,2,Weather,.,0,,,,0", "GIN,OK"),
            ("ACC,2", "ACC,3"), ("CIN,3,Weather,01625500,FM,,0,0,0,0,0,0,,1,,,,,", "CIN,OK"),
            ("CIN,3", CHANNEL), (ENABLED, "SIN,OK"), ("EPG", "EPG,OK"),
        ])
        with radio.programming():
            result = radio.import_system("Pi Test", {"Weather": [Channel("Weather", "01625500", "FM", "analog")]})
        self.assertEqual(result, "1")

    def test_conventional_import_writes_and_reads_back_quick_key_zero(self):
        radio = self.radio([
            ("PRG", "PRG,OK"), ("SCT", "SCT,0"), ("CSY,CNV,0", "CSY,1"),
            (STAGED.replace(",.,", ",0,", 1), "SIN,OK"),
            ("AGC,1", "AGC,2"), ("GIN,2,Weather,.,0,,,,0", "GIN,OK"),
            ("ACC,2", "ACC,3"), ("CIN,3,Weather,01625500,FM,,0,0,0,0,0,0,,1,,,,,", "CIN,OK"),
            ("CIN,3", CHANNEL), (ENABLED.replace(",.,", ",0,", 1), "SIN,OK"),
            ("SIN,1", "SIN,CNV,Pi Test,0"), ("EPG", "EPG,OK"),
        ])
        with radio.programming():
            system = radio.import_system("Pi Test",
                {"Weather": [Channel("Weather", "01625500", "FM", "analog")]}, quick_key=0)
        self.assertEqual(system, "1")
        self.assertFalse(radio.port.exchanges)

    def test_996p2_import_and_export_identify_the_attached_model(self):
        radio = self.radio([
            ("MDL", "MDL,BCD996P2"), ("VER", "VER,Version 1.00.00"),
            ("PRG", "PRG,OK"), ("SCT", "SCT,0"), ("CSY,CNV,0", "CSY,1"),
            (STAGED, "SIN,OK"), ("AGC,1", "AGC,2"), ("GIN,2,Weather,.,0,,,,0", "GIN,OK"),
            ("ACC,2", "ACC,3"), ("CIN,3,Weather,01625500,FM,,0,0,0,0,0,0,,1,,,,,", "CIN,OK"),
            ("CIN,3", CHANNEL), (ENABLED, "SIN,OK"),
            ("SCT", "SCT,1"), ("SIH", "SIH,1"), ("SIT", "SIT,1"),
            ("SIN,1", SYSTEM), ("GIN,2", GROUP.replace(",3,4,1", ",3,3,1")), ("CIN,3", CHANNEL),
            ("EPG", "EPG,OK"), ("KEY,S,P", "KEY,OK"),
        ])
        firmware = radio.identify()
        with radio.programming(resume_scan=True):
            self.assertEqual(radio.import_system("Pi Test",
                             {"Weather": [Channel("Weather", "01625500", "FM", "analog")]}), "1")
            self.assertEqual(radio.snapshot(firmware)["model"], "BCD996P2")

    def test_unsupported_model_rejected_before_any_programming(self):
        radio = self.radio([("MDL", "MDL,BCD436HP")])
        with self.assertRaisesRegex(ScannerError, "BCD325P2 or BCD996P2"):
            radio.identify()

    def test_rejected_import_leaves_program_mode_without_enabling_system(self):
        radio = self.radio([
            ("PRG", "PRG,OK"), ("SCT", "SCT,0"), ("CSY,CNV,0", "CSY,1"),
            (STAGED, "SIN,OK"), ("AGC,1", "AGC,NG"), ("EPG", "EPG,OK"),
        ])
        with redirect_stderr(io.StringIO()), self.assertRaises(Rejected), radio.programming():
            radio.import_system("Pi Test", {"Weather": []})

    def test_existing_system_never_triggers_a_write(self):
        radio = self.radio([
            ("PRG", "PRG,OK"), ("SCT", "SCT,1"), ("SIH", "SIH,1"), ("SIT", "SIT,1"),
            ("SIN,1", SYSTEM), ("EPG", "EPG,OK"),
        ])
        with self.assertRaisesRegex(ScannerError, "already exists"), radio.programming():
            radio.import_system("existing", {"Weather": []})

    def test_timeout_does_not_send_further_commands(self):
        radio = self.radio([("PRG", "PRG,OK"), ("SCT", None)])
        with redirect_stderr(io.StringIO()), self.assertRaises(ScannerError), radio.programming():
            radio.systems()

    def test_csv_reports_bad_rows_before_opening_the_scanner(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.csv"
            path.write_text("group,name,frequency_mhz\nTest,Invalid,162.55001\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "CSV line 2"):
                load_csv(path)

    def test_frequency_precision(self):
        self.assertEqual(frequency("162.55000"), "01625500")
        with self.assertRaises(ValueError):
            frequency("162.55001")
        with self.assertRaises(ValueError):
            frequency("600")


if __name__ == "__main__":
    unittest.main()
