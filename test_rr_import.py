import unittest
from unittest.mock import Mock, patch

from rr_import import add_to_system, apply_import, parse_channels, parse_sites, parse_talkgroups, plan_import, validate_selection
from scanner import Scanner, ScannerError
from trunk import TRUNK_TYPES, validate_trunk, wire_location
from test_scanner import SerialScript


def source(**changes):
    data = {"type": "P25S", "target": None, "name": "Local Test", "group": "Dispatch",
            "sites": [{"name": "Central", "frequencies": [{"mhz": "851.00625"}]}],
            "talkgroups": [{"id": 1234, "name": "Local Fire"}]}
    data.update(changes)
    return data


def system_record(kind="P25S", first="0"):
    data = [""] * 28
    data[0:2] = [kind, "Local"]
    data[13:15] = [first, first]
    data[26] = "0"
    return data


def trunk(group="0"):
    data = [""] * 29
    data[20:22] = [group, group]
    data[24] = "0"
    return data


class RadioReferenceTests(unittest.TestCase):
    def test_repairs_bare_quotes_in_radioreference_talkgroup_descriptions(self):
        source = ('Decimal,Hex,Alpha Tag,Mode,Description,Tag,Category\r\n'
                  '31203,79e3,"Leawood Police 3","DE","Police 3 "Secure channel"","Law Tac","Leawood"\r\n'
                  '31204,79e4,"Local Fire","D","Dispatch, East","Fire Dispatch","Local Fire"\r\n')
        encrypted, clear = parse_talkgroups(source, "P25S")["talkgroups"]
        self.assertEqual(encrypted["description"], 'Police 3 "Secure channel"')
        self.assertTrue(encrypted["encrypted"])
        self.assertEqual(encrypted["category"], "Leawood")
        self.assertEqual(clear["description"], "Dispatch, East")

    def test_reports_csv_row_for_broken_records_outside_talkgroup_export(self):
        with self.assertRaisesRegex(ValueError, "CSV row 2"):
            parse_talkgroups('DEC,Alpha Tag\n123,"Local "Fire""\n', "P25S")

    def test_reads_trailing_site_frequency_columns_and_control_suffixes(self):
        data = parse_sites('RFSS,Site,NAC,Description,County,Frequency\n'
                           '1,3,222,"North Campus, East District",Example,851.0125c,851.00625,852.0000a\n'
                           '1,4,222,"North Campus, East District",Example,853.0125')
        first, second = data["sites"]
        self.assertEqual([f["mhz"] for f in first["frequencies"]], ["851.0125", "851.00625", "852.0000"])
        self.assertEqual([f["control"] for f in first["frequencies"]], [True, False, True])
        self.assertLessEqual(len(first["name"]), 16)
        self.assertNotEqual(first["name"], second["name"])

    def test_site_csv_location_previews_for_every_trunked_type(self):
        text = ("RFSS,Site Dec,Site Hex,Site NAC,Description,County Name,Lat,Lon,Range,Frequencies\n"
                "5,006,6,1C4,Independence,Jackson,39.09842,-94.36253,25,154.935000c")
        result = parse_sites(text)
        site = result["sites"][0]
        self.assertFalse(result["warnings"])
        self.assertEqual(site["reference"], {
            "rfss": "5", "site_dec": "006", "site_hex": "6", "nac": "1C4", "county": "Jackson",
        })
        self.assertEqual(site["frequencies"][0]["control_role"], "control")
        for kind in TRUNK_TYPES:
            with self.subTest(kind=kind):
                frequency = {"mhz": site["frequencies"][0]["mhz"]}
                if kind in {"TRBO", "EDC", "LTR"}:
                    frequency["lcn"] = 7
                config = {"type": kind, "name": "GPS Test", "id_search": kind != "EDS",
                          "sites": [{"name": site["name"], "frequencies": [frequency], **site["options"]}]}
                location = validate_trunk(config)["sites"][0]["location"]
                self.assertEqual(location, {"latitude": "39.09842", "longitude": "-94.36253",
                                            "range": "25", "enabled": False})
                self.assertEqual(wire_location(location), ("39055431N", "094214511W", "50", "0"))

    def test_site_csv_retains_explicit_settings_and_flags_bad_gps(self):
        text = ("Name,Lat,Lon,Range,GPS Enabled,Quick Key,Attenuation,Startup Key,Hold Time,"
                "Modulation,Lockout,EDACS Site Type,Frequency\n"
                "North,39.5,-94.25,7.5,Yes,10,On,0,3,FMN,No,Narrow,851.0250a\n"
                "South,39.5,,7.5,,,,,,,,,851.0500")
        result = parse_sites(text)
        first, second = result["sites"]
        self.assertEqual(first["options"], {
            "location": {"latitude": "39.5", "longitude": "-94.25", "range": "7.5", "enabled": True},
            "quick_key": 10, "attenuation": True, "lockout": False, "startup_key": 0,
            "hold_seconds": 3, "modulation": "NFM",
        })
        self.assertEqual(first["edacs_type"], "NARROW")
        self.assertEqual(first["frequencies"][0]["control_role"], "alternate")
        self.assertNotIn("options", second)
        self.assertIn("Row 3, South", result["warnings"][0])

    def test_conventional_paste_preserves_modes_and_codes(self):
        source = (
            "Frequency\tAlpha Tag\tTone\tMode\tCategory\n"
            "154.935\tDispatch\t156.7 PL\tFMN\tFire\n"
            "453.1125\tPaging\t032 DPL\tFM\tFire\n"
            "155.5125\tInterop\t1C4 NAC\tP25\tLocal\n"
            "451.00625\tDigital\tCC 7 TG 2 SL 1\tDMR\tLocal\n"
            "453.3125\tData\t\tTelm\tLocal\n"
        )
        result = parse_channels(source)
        first, second, third, fourth = result["channels"]
        self.assertEqual((first["group"], first["modulation"], first["analog_tone"]),
                         ("Fire", "NFM", "CTCSS 156.7"))
        self.assertEqual(second["analog_tone"], "DCS 032")
        self.assertEqual(third["digital_code"], "NAC 1C4")
        self.assertEqual((fourth["frequency"], fourth["digital_code"]), ("451.0062", "CC 7"))
        self.assertEqual(result["skipped_rows"][0]["line"], 6)

    def test_site_frequency_metadata_and_system_specific_talkgroups(self):
        result = parse_sites("Name,Frequency,LCN,Color Code\nNorth,451.025,7,13\nNorth,451.050,9,Search")
        self.assertEqual(result["sites"][0]["frequencies"], [
            {"mhz": "451.025", "control": False, "lcn": 7, "color": 13},
            {"mhz": "451.050", "control": False, "lcn": 9, "color": "SRCH"},
        ])
        site = parse_sites("Name\tFreqs\nNorth\t01 451.025\t02 N/A\t03:451.050")["sites"][0]
        self.assertEqual([row["lcn"] for row in site["frequencies"]], [1, 3])
        for kind, table, expected in [
            ("LTR", "DEC,Alpha Tag\n105101,One\n0-06-123,Two", ["1-05-101", "0-06-123"]),
            ("EDC", "AFS,Alpha Tag\n02-021,One", [273]),
            ("TRBO", "DEC,Alpha Tag\n123456,One", [123456]),
        ]:
            with self.subTest(kind=kind):
                self.assertEqual([row["id"] for row in parse_talkgroups(table, kind)["talkgroups"]], expected)

    def test_talkgroup_csv_and_pasted_categories(self):
        csv = "Decimal,Hex,Alpha Tag,Mode,Description,Tag,Category\n" \
              '100,64,Dispatch,D,"First, Main",Fire,Local\n101,65,Encrypted TG,TE,Tac,Fire,Local\n'
        first, second = parse_talkgroups(csv)["talkgroups"]
        self.assertEqual((first["id"], first["description"], first["category"]), (100, "First, Main", "Local"))
        self.assertTrue(second["encrypted"])
        paste = "City Fire\nDEC\tHEX\tMode\tAlpha Tag\tDescription\tTag\n" \
                "202\tCA\tT Enc\tCity TAC\tTac\tFire\nCentral\n" \
                "203\tCB\tTe\tFriendly\tTalk\tFire\n"
        first, second = parse_talkgroups(paste)["talkgroups"]
        self.assertEqual((first["category"], second["category"]), ("City Fire", "Central"))
        self.assertTrue(first["encrypted"])
        self.assertFalse(second["encrypted"])

    def test_import_group_names_fit_scanner_and_distinguish_similar_categories(self):
        csv = (
            "DEC,Alpha Tag,Category\n"
            '100,First,"County Fire Operations, East"\n'
            '101,Second,"County Fire Operations, West"\n'
            '102,Third,"County Fire Operations, East"\n'
        )
        first, second, third = parse_talkgroups(csv)["talkgroups"]
        self.assertLessEqual(len(first["group_name"]), 16)
        self.assertLessEqual(len(second["group_name"]), 16)
        self.assertNotIn(",", first["group_name"])
        self.assertNotEqual(first["group_name"], second["group_name"])
        self.assertEqual(first["group_name"], third["group_name"])

    def test_dmr_requires_explicit_lcn_and_accepts_larger_talkgroup_ids(self):
        sites = [{"name": "Central", "frequencies": [{"mhz": "451.0250", "color": "SRCH"}]}]
        data = source(type="TRBO", target=1, sites=sites, talkgroups=[{"id": 80000, "name": "Local"}])
        with self.assertRaisesRegex(ValueError, "LCN"):
            validate_selection(data)
        sites[0]["frequencies"][0]["lcn"] = 7
        self.assertEqual(validate_selection(data)["talkgroups"][0]["id"], 80000)
        with self.assertRaisesRegex(ValueError, "Talkgroup ID"):
            validate_selection(source(talkgroups=data["talkgroups"]))

    def test_existing_plan_preserves_duplicates_and_appends_to_matching_group(self):
        radio = Mock(spec=Scanner)
        radio.systems.return_value = [(1, system_record(first="2"))]
        radio.ask.return_value = trunk("3")
        site = [""] * 15
        site[1], site[12] = "Central", "1"
        group = ["T", "Dispatch", ".", "0", "0", "0", "1", "4", "4"]
        row = ["Old", "1234", "0", "0", "0", "0", "0", "0", "1", "3"]
        radio.chain.side_effect = [[(2, site)], [(3, group)], [(4, row)]]
        config = validate_selection(source(target=1, talkgroups=[{"id": 1234, "name": "Old"},
                                                               {"id": 1235, "name": "New"}]))
        plan = plan_import(radio, config)
        self.assertEqual(plan["sites"], [])
        self.assertEqual(plan["existing_group"], 3)
        self.assertEqual(plan["talkgroups"], [{"id": 1235, "name": "New"}])
        self.assertEqual(plan["skipped"], ["Existing site kept: Central", "Existing talkgroup kept: 1234"])
        radio.set.assert_not_called()

    def test_new_p25_requires_a_site_and_uses_existing_programmer(self):
        with self.assertRaisesRegex(ValueError, "at least one site"):
            validate_selection(source(sites=[]))
        radio = Mock(spec=Scanner)
        radio.systems.return_value = []
        config = validate_selection(source())
        plan = plan_import(radio, config)
        with patch("rr_import.program_p25") as program:
            result = apply_import(radio, config, plan)
        self.assertEqual(result, {"name": "Local Test", "sites": 1, "talkgroups": 1})
        self.assertEqual(program.call_args.args[1]["sites"][0]["frequencies"][0]["serial_mhz"], "851.0062")
        with self.assertRaisesRegex(ScannerError, "changed since preview"):
            apply_import(radio, config, dict(plan, name="stale"))

    def test_new_site_options_are_sent_and_verified_at_protocol_offsets(self):
        site = {"name": "Central", "frequencies": [{"mhz": "851.0125"}],
                "options": {"quick_key": 10, "modulation": "NFM", "attenuation": True,
                            "location": {"latitude": "39.5", "longitude": "-94.25", "range": "7.5"}}}
        config = validate_selection(source(target=1, sites=[site], talkgroups=[]))
        settings = ["39300000N", "094150000W", "15", "1"]
        def write(locked):
            return ",".join(["SIF", "2", "Central", "10", "0", locked, "NFM", "1", "1",
                             "", "", ".", *settings, *[""] * 5])

        def read(locked):
            return ",".join(["SIF", "", "Central", "10", "0", locked, "NFM", "1", "1",
                             "", "", "0", "0", "1", "3", "3", "1", ".", *settings])

        radio = Scanner(SerialScript([
            ("AST,1,", "AST,2"),
            (write("1"), "SIF,OK"), ("SIF,2", read("1")),
            ("ACC,2", "ACC,3"), ("TFQ,3,08510125,,0,,,,,", "TFQ,OK"),
            ("TFQ,3", "TFQ,08510125"),
            (write("0"), "SIF,OK"), ("SIF,2", read("0")),
        ]))
        add_to_system(radio, 1, config)
        self.assertFalse(radio.port.exchanges)

    def test_appends_dmr_using_serial_protocol_and_verifies_before_unlocking(self):
        data = source(type="TRBO", target=1, sites=[
            {"name": "Central", "frequencies": [{"mhz": "451.0250", "lcn": 7, "color": 13}]},
        ])
        config = validate_selection(data)
        plan = dict(config, hex_ids=False, existing_group=9)
        radio = Scanner(SerialScript([
            ("AST,1,", "AST,2"),
            (",".join(["SIF", "2", "Central", ".", "0", "1", "AUTO", "0", "1", "", "", ".", *[""] * 9]), "SIF,OK"),
            ("SIF,2", "SIF,,Central,.,0,1,AUTO,0,1,,,,,1"),
            ("ACC,2", "ACC,3"), ("TFQ,3,04510250,7,,,,,,13", "TFQ,OK"),
            ("TFQ,3", "TFQ,04510250,7,0,0,0,1,2,,,,,4109"),
            ("ACT,9", "ACT,10"), ("TIN,10,Local Fire,1234,0,0" + "," * 9, "TIN,OK"),
            ("TIN,10", "TIN,Local Fire,1234"),
            (",".join(["SIF", "2", "Central", ".", "0", "0", "AUTO", "0", "1", "", "", ".", *[""] * 9]), "SIF,OK"),
            ("SIF,2", "SIF,,Central,.,0,0"),
        ]))
        add_to_system(radio, 1, plan)
        self.assertFalse(radio.port.exchanges)


if __name__ == "__main__":
    unittest.main()
