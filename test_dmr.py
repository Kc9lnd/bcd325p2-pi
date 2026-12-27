import unittest
from unittest.mock import Mock

from dmr import apply_update, get_plan, read_site, read_systems, row_from_reply, validate_update
from scanner import Scanner, ScannerError
from test_scanner import SerialScript


def site_reply(locked="0", first="3"):
    return ",".join(("SIF", "", "North Site", ".", "0", locked, "AUTO", "0", "1", "",
                     "", "0", "0", "1", first, first))


def frequency_reply(mhz="04510250", lcn="15", color="SRCH"):
    return ",".join(("TFQ", mhz, lcn, "0", "0", "0", "1", "2", "", "", "", "", color))


class DmrTests(unittest.TestCase):
    def test_loads_real_shape_and_only_mototrbo_systems(self):
        radio = Scanner(SerialScript([("SIF,2", site_reply()), ("TFQ,3", frequency_reply())]))
        radio.systems = Mock(return_value=[
            (1, ["TRBO", "Evergy"] + [""] * 11 + ["2", "2"]),
            (9, ["P25S", "Other"]),
        ])
        self.assertEqual(read_systems(radio), {"systems": [{"index": 1, "name": "Evergy"}]})
        self.assertEqual(read_site(radio, 1, 2), {
            "index": 2, "name": "North Site",
            "frequencies": [{"index": 3, "mhz": "451.0250", "lcn": 15, "color": "SRCH"}],
        })
        self.assertFalse(radio.port.exchanges)

    def test_existing_site_preview_and_verified_edit(self):
        exchanges = [
            ("SIF,2", site_reply()), ("TFQ,3", frequency_reply()),
            ("SIF,2", site_reply()), ("TFQ,3", frequency_reply()),
            ("TFQ,3,,16,,,,,,4", "TFQ,OK"), ("TFQ,3", frequency_reply(lcn="16", color="4100")),
        ]
        radio = Scanner(SerialScript(exchanges))
        radio.systems = Mock(return_value=[(1, ["TRBO", "Evergy"] + [""] * 11 + ["2", "2"])])
        patch = validate_update({"system": 1, "site": 2, "changes": [{
            "before": {"index": 3, "mhz": "451.0250", "lcn": 15, "color": "SRCH"},
            "after": {"mhz": "451.0250", "lcn": 16, "color": 4},
        }]})
        preview = get_plan(radio, patch)
        self.assertEqual(preview["changes"][0]["before"]["lcn"], 15)
        self.assertEqual(apply_update(radio, patch, preview), {"site": "North Site", "index": 2, "saved": 1})
        self.assertFalse(radio.port.exchanges)

    def test_new_site_stays_locked_until_frequency_verified(self):
        radio = Scanner(SerialScript([
            ("AST,1,", "AST,2"),
            ("SIF,2,North Site,,,1" + "," * 15, "SIF,OK"),
            ("SIF,2", site_reply("1", "0")),
            ("ACC,2", "ACC,3"),
            ("TFQ,3,04510250,15,,,,,,SRCH", "TFQ,OK"),
            ("TFQ,3", frequency_reply()),
            ("SIF,2,,,,0" + "," * 15, "SIF,OK"),
            ("SIF,2", site_reply()),
        ]))
        radio.systems = Mock(return_value=[(1, ["TRBO", "Evergy"] + [""] * 11 + ["0", "0"])])
        patch = validate_update({"system": 1, "site": None, "site_name": "North Site", "changes": [
            {"before": None, "after": {"mhz": "451.0250", "lcn": 15, "color": "SRCH"}},
        ]})
        preview = get_plan(radio, patch)
        self.assertTrue(preview["new_site"])
        self.assertEqual(apply_update(radio, patch, preview)["saved"], 1)
        self.assertFalse(radio.port.exchanges)

    def test_stale_row_is_rejected_before_write(self):
        radio = Scanner(SerialScript([
            ("SIF,2", site_reply()), ("TFQ,3", frequency_reply(lcn="17")),
        ]))
        radio.systems = Mock(return_value=[(1, ["TRBO", "Evergy"] + [""] * 11 + ["2", "2"])])
        update = validate_update({"system": 1, "site": 2, "changes": [{
            "before": {"index": 3, "mhz": "451.0250", "lcn": 15, "color": "SRCH"},
            "after": {"mhz": "451.0250", "lcn": 16, "color": 4},
        }]})
        with self.assertRaisesRegex(ScannerError, "changed since"):
            apply_update(radio, update, {})
        self.assertFalse(radio.port.exchanges)

    def test_color_and_lcn_validation(self):
        long_reply = frequency_reply(color="04").split(",")[1:]
        self.assertEqual(row_from_reply(3, long_reply)["color"], 4)
        for raw, expected in [("4096", 0), ("4109", 13), ("4111", 15), ("100F", 15)]:
            self.assertEqual(row_from_reply(3, frequency_reply(color=raw).split(",")[1:])["color"], expected)
        with self.assertRaisesRegex(ScannerError, "color code unavailable"):
            row_from_reply(3, frequency_reply(color="4112").split(",")[1:])
        short_reply = long_reply[:10] + long_reply[11:]
        self.assertEqual(row_from_reply(3, short_reply)["color"], 4)
        self.assertEqual(row_from_reply(3, short_reply + [""])["color"], 4)
        update = {"system": 1, "site": 2, "changes": [{
            "before": None, "after": {"mhz": "451.0250", "lcn": 5000, "color": "SRCH"},
        }]}
        with self.assertRaisesRegex(ValueError, "LCN"):
            validate_update(update)


if __name__ == "__main__":
    unittest.main()
