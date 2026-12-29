import unittest
from unittest.mock import Mock, call, patch

from memory import apply_operation, apply_site_copy, prepare_operation, read_memory, read_memory_usage, read_quick_key_usage, validate_operation
from scanner import Scanner, ScannerError
from test_scanner import SerialScript


def system_record(kind, name, head="2", tail="2", protected="0"):
    record = [""] * 28
    record[0:3] = [kind, name, "."]
    record[13:15] = [head, tail]
    record[26] = protected
    return record


def site_reply(label="North", next_site="0", channel="3"):
    return ",".join(["SIF", "", label, ".", "0", "0", "AUTO", "0", "1", "", "",
                     "0", next_site, "1", channel, channel])


def site_frequency():
    return "TFQ,04510250,5,0,0,0,1,2,,,,,4111"


def channel_reply(label="Old", modulation="FM"):
    return f"CIN,{label},01625500,{modulation},0,0,0,0,0,0,0,0,0,1,2,,1"


class MemoryTests(unittest.TestCase):
    def use_radio(self, exchanges):
        wire = SerialScript(exchanges)
        self.addCleanup(lambda: self.assertFalse(wire.exchanges))
        return Scanner(wire)

    def test_bulk_site_delete_previews_frequencies_and_keeps_unselected_sites(self):
        radio = Mock()
        radio.systems.return_value = [(1, system_record("P25S", "County"))]
        records = {2: ["", "North"], 3: ["", "South"], 4: ["", "West"]}
        radio.set.side_effect = lambda command, key: records.pop(key)
        operation = validate_operation({"action": "delete-sites", "selection": {"system": 1},
                                        "values": {"rows": [2, 4]}})
        with patch("memory.containers", side_effect=lambda *_: [(k, v, "frequency") for k, v in records.items()]), \
                patch("memory.get_rows", return_value=[(5, ["08510100"])]) as frequencies:
            plan = prepare_operation(radio, operation)
            self.assertEqual([row["frequencies"] for row in plan["rows"]], [1, 1])
            self.assertEqual([row["name"] for row in plan["rows"]], ["North", "West"])
            frequencies.return_value = [(5, ["08520100"])]
            with self.assertRaisesRegex(ScannerError, "changed after preview"):
                apply_operation(radio, operation, plan)
            radio.set.assert_not_called()
            frequencies.return_value = [(5, ["08510100"])]
            apply_operation(radio, operation, plan)
        self.assertEqual(radio.set.call_args_list, [call("DGR", 2), call("DGR", 4)])
        self.assertEqual(list(records), [3])

    def test_bulk_talkgroups_delete_entries_across_groups(self):
        radio = Mock()
        radio.systems.return_value = [(1, system_record("P25S", "County"))]
        records = {5: (2, ["", "North"], ["Fire", "50"]),
                   6: (3, ["", "South"], ["EMS", "60"]),
                   7: (3, ["", "South"], ["Keep", "70"])}
        radio.set.side_effect = lambda command, key: records.pop(key)
        operation = validate_operation({"action": "delete-talkgroups", "selection": {"system": 1},
                                        "values": {"rows": [5, 6]}})
        def saved_rows(*_):
            return [(group, item, key, row) for key, (group, item, row) in records.items()]
        with patch("memory.grouped_rows", side_effect=saved_rows):
            plan = prepare_operation(radio, operation)
            self.assertEqual([(row["group"], row["id"]) for row in plan["rows"]], [("North", "50"), ("South", "60")])
            radio.set.assert_not_called()
            apply_operation(radio, operation, plan)
        self.assertEqual(radio.set.call_args_list, [call("DCH", 5), call("DCH", 6)])
        self.assertEqual(list(records), [7])

    def test_bulk_system_delete_checks_preview_and_preserves_other_systems(self):
        radio = Mock()
        roster = {1: system_record("CNV", "First"), 2: system_record("CNV", "Second"),
                  3: system_record("CNV", "Protected", protected="1")}
        radio.systems.side_effect = lambda: list(roster.items())
        radio.chain.return_value = []
        radio.set.side_effect = lambda command, key: roster.pop(key)
        operation = validate_operation({"action": "delete-systems", "selection": {"system": 1},
                                        "values": {"systems": [1, 2]}})
        plan = prepare_operation(radio, operation)
        radio.set.assert_not_called()
        roster[2][1] = "Changed"
        with self.assertRaisesRegex(ScannerError, "changed after preview"):
            apply_operation(radio, operation, plan)
        radio.set.assert_not_called()
        roster[2][1] = "Second"
        result = apply_operation(radio, operation, plan)
        self.assertEqual(result["deleted"], 2)
        self.assertEqual(radio.set.call_args_list, [call("DSY", 1), call("DSY", 2)])
        self.assertEqual(list(roster), [3])

    def test_combined_system_edit_previews_and_verifies_sin_and_trn(self):
        radio = Mock()
        system = system_record("P25S", "Before")
        trunk = ["0"] * 29
        radio.systems.side_effect = lambda: [(1, list(system))]
        radio.ask.side_effect = lambda command, *_args, **_kw: list(trunk if command == "TRN" else system)

        def write(command, key, *values):
            self.assertEqual(key, 1)
            if command == "SIN":
                system[1] = values[0]
            else:
                self.assertEqual(command, "TRN")
                trunk[0] = str(values[0])

        radio.set.side_effect = write
        operation = validate_operation({"action": "edit-system", "selection": {"system": 1},
                                        "values": {"name": "After", "id_mode": "ID Search"}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(plan["before"], {"name": "Before", "id_mode": "ID Scan"})
        self.assertEqual(plan["after"], {"name": "After", "id_mode": "ID Search"})
        radio.set.assert_not_called()
        apply_operation(radio, operation, plan)
        self.assertEqual((system[1], trunk[0]), ("After", "1"))

    def test_channel_overview_and_bulk_deletion_across_groups(self):
        source = system_record("CNV", "County", "2", "5")
        first = channel_reply("Fire").split(",")[1:]
        second = channel_reply("EMS").split(",")[1:]
        keep = channel_reply("Weather").split(",")[1:]
        second[13] = "5"
        keep[13] = "5"
        groups = [(2, ["C", "Fire group", ".", "0", "0", "5", "1", "3", "3"]),
                  (5, ["C", "Other group", ".", "0", "2", "0", "1", "6", "7"])]
        rows = {"2": groups, "3": [(3, first)], "6": [(6, second), (7, keep)]}
        radio = self.use_radio([("DCH,3", "DCH,OK"), ("DCH,6", "DCH,OK")])
        radio.systems = Mock(return_value=[(1, source)])
        radio.chain = Mock(side_effect=lambda command, start, *_: rows[start])
        selection = {"system": 1}
        overview = read_memory(radio, selection, overview=True)
        self.assertEqual(overview["section"], "channels")
        self.assertEqual([(r["name"], r["group"]) for r in overview["rows"]],
                         [("Fire", 2), ("EMS", 5), ("Weather", 5)])
        operation = validate_operation({"action": "delete-channels", "selection": selection,
                                        "values": {"rows": [3, 6]}})
        plan = prepare_operation(radio, operation)
        self.assertEqual([r["group"] for r in plan["rows"]], ["Fire group", "Other group"])
        second[0] = "Changed"
        with self.assertRaisesRegex(ScannerError, "changed after preview"):
            apply_operation(radio, operation, plan)
        second[0] = "EMS"

        def remove(command, index):
            original_set(command, index)
            start = "3" if index == 3 else "6"
            rows[start] = [(key, row) for key, row in rows[start] if key != index]

        original_set = radio.set
        radio.set = remove
        self.assertEqual(apply_operation(radio, operation, plan)["action"], "delete-channels")
        self.assertEqual([r["index"] for r in read_memory(radio, selection, overview=True)["rows"]], [7])
        with self.assertRaisesRegex(ScannerError, "no longer in this system"):
            prepare_operation(radio, operation)

    def test_site_overview_reads_site_list_without_reading_frequencies(self):
        radio = self.use_radio([])
        radio.systems = Mock(return_value=[(1, system_record("P25S", "County"))])
        radio.chain = Mock(return_value=[(2, site_reply("North").split(",")[1:])])
        result = read_memory(radio, {"system": 1}, overview=True)
        self.assertEqual(result["section"], "sites")
        self.assertEqual(result["rows"], [{"index": 2, "name": "North", "quick_key": ".", "locked": False}])
        radio.chain.assert_called_once_with("SIF", "2", "2", 11, 15)

    def test_talkgroup_overview_reads_entries_across_groups(self):
        source = system_record("TRBO", "Evergy")
        wire = [""] * 29
        wire[20:22] = ["5", "8"]
        groups = [(5, ["T", "North", ".", "0", "0", "8", "1", "6", "6"]),
                  (8, ["T", "South", ".", "0", "5", "0", "1", "9", "9"])]
        rows = {"5": groups,
                "6": [(6, ["Crews", "234", "0", "0", "", "", "0", "0", "1", "5"])],
                "9": [(9, ["MO West", "219", "1", "0", "", "", "0", "0", "1", "8"])]}
        radio = self.use_radio([])
        radio.systems = Mock(return_value=[(1, source)])
        radio.ask = Mock(return_value=wire)
        radio.chain = Mock(side_effect=lambda command, start, *_: rows[start])

        result = read_memory(radio, {"system": 1, "section": "talkgroups"}, overview=True)
        self.assertEqual(result["section"], "talkgroups")
        self.assertEqual([(entry["id"], entry["group"], entry["group_name"], entry["locked"])
                          for entry in result["rows"]], [(234, 5, "North", False), (219, 8, "South", True)])

    def test_copy_channels_skips_duplicates_and_preserves_channel_options(self):
        source = system_record("CNV", "Source", "2", "2")
        destination = system_record("CNV", "Destination", "11", "11")
        source_group = ["C", "Local", ".", "0", "0", "0", "1", "3", "4"]
        dest_group = ["C", "Favorites", ".", "0", "0", "0", "10", "12", "12"]
        first = channel_reply("Weather").split(",")[1:]
        second = ["Digital", "04625500", "NFM", "0", "0", "0", "1", "1", "2", "4",
                  "3", "0", "1", "2", "", "2", "293", "15", "RED", "1", "-2"]
        duplicate = first.copy()
        duplicate[12:14] = ["10", "11"]
        written = second.copy()
        written[10:14] = ["12", "0", "10", "11"]
        radio = self.use_radio([
            ("ACC,11", "ACC,13"),
            ("CIN,13,Digital,04625500,NFM,0,0,0,1,1,2,4,,2,293,15,RED,1,-2", "CIN,OK"),
            ("CIN,13", "CIN," + ",".join(written)),
        ])
        radio.systems = Mock(return_value=[(1, source), (10, destination)])
        rows = {"2": [(2, source_group)], "11": [(11, dest_group)],
                "3": [(3, first), (4, second)], "12": [(12, duplicate)]}
        radio.chain = Mock(side_effect=lambda command, start, *_: rows[start])
        operation = validate_operation({"action": "copy-rows",
            "selection": {"system": 1, "section": "channels", "container": 2},
            "values": {"rows": [3, 4], "system": 10, "group": 11}})
        plan = prepare_operation(radio, operation)
        self.assertEqual([row["duplicate"] for row in plan["rows"]], [True, False])
        duplicate[0] = "Changed after preview"
        with self.assertRaisesRegex(ScannerError, "changed after preview"):
            apply_operation(radio, operation, plan)
        duplicate[0] = "Weather"
        self.assertEqual(apply_operation(radio, operation, plan),
                         {"action": "copy-rows", "title": "Favorites", "copied": 1})

    def test_copy_talkgroups_to_another_group_preserves_settings(self):
        source = system_record("P25S", "Source")
        destination = system_record("P25S", "Destination")
        source_group = ["T", "Local", ".", "0", "0", "0", "1", "3", "3"]
        dest_group = ["T", "Favorites", ".", "0", "0", "0", "10", "0", "0"]
        talkgroup = ["Fire", "1001", "0", "1", "2", "4", "0", "0", "1", "2",
                     "", "", "15", "RED", "1", "-2", ""]
        written = talkgroup.copy()
        written[8:10] = ["10", "11"]
        radio = self.use_radio([
            ("ACT,11", "ACT,13"),
            ("TIN,13,Fire,1001,0,1,2,4,,,15,RED,1,-2,", "TIN,OK"),
            ("TIN,13", "TIN," + ",".join(written)),
        ])
        radio.systems = Mock(return_value=[(1, source), (10, destination)])
        rows = {"2": [(2, source_group)], "11": [(11, dest_group)], "3": [(3, talkgroup)], "0": []}
        radio.chain = Mock(side_effect=lambda command, start, *_: rows[start])
        ask = radio.ask

        def reply(command, key, **kwargs):
            if command == "TRN":
                result = [""] * 29
                result[20:22] = ["2", "2"] if key == 1 else ["11", "11"]
                result[24] = "0"
                return result
            return ask(command, key, **kwargs)

        # Scanner.set and Scanner.allocate also call ask with wire arguments.
        def forward(command, *args, **kwargs):
            return reply(command, *args, **kwargs) if command == "TRN" else ask(command, *args, **kwargs)

        radio.ask = forward
        operation = validate_operation({"action": "copy-rows",
            "selection": {"system": 1, "section": "talkgroups", "container": 2},
            "values": {"rows": [3], "system": 10, "group": 11}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(apply_operation(radio, operation, plan)["copied"], 1)

    def test_copy_talkgroups_creates_and_verifies_named_group_after_preview(self):
        source = system_record("P25S", "Source")
        destination = system_record("P25S", "Destination")
        source_group = ["T", "Local", ".", "0", "0", "0", "1", "3", "3"]
        talkgroup = ["Fire", "1001", "0", "0", "0", "0", "0", "0", "1", "2"]
        saved = talkgroup.copy()
        saved[8:10] = ["10", "11"]
        radio = self.use_radio([
            ("AGT,10", "AGT,11"),
            ("GIN,11,Fire Dispatch,.,0,,,,", "GIN,OK"),
            ("GIN,11", "GIN,T,Fire Dispatch,.,0,0,0,10,0,0"),
            ("ACT,11", "ACT,13"),
            ("TIN,13,Fire,1001,0,0,0,0,,,,,,", "TIN,OK"),
            ("TIN,13", "TIN," + ",".join(saved)),
        ])
        radio.systems = Mock(return_value=[(1, source), (10, destination)])
        groups = {"2": [(2, source_group)], "3": [(3, talkgroup)], "0": []}
        radio.chain = Mock(side_effect=lambda command, start, *_: groups[start])
        ask = radio.ask

        def read(command, *args, **kwargs):
            if command != "TRN":
                return ask(command, *args, **kwargs)
            reply = [""] * 29
            reply[20:22] = ["2", "2"] if args == (1,) else ["0", "0"]
            reply[24] = "0"
            return reply

        radio.ask = read
        operation = validate_operation({"action": "copy-rows",
            "selection": {"system": 1, "section": "talkgroups", "container": 2},
            "values": {"rows": [3], "system": 10, "new_group": " Fire Dispatch "}})
        plan = prepare_operation(radio, operation)
        self.assertIsNone(plan["group"])
        self.assertEqual(plan["title"], "Fire Dispatch")
        self.assertEqual(len(radio.port.exchanges), 6)
        groups["0"] = [(22, ["T", "fire dispatch", ".", "0", "0", "0", "10", "0", "0"])]
        with self.assertRaisesRegex(ValueError, "already exists"):
            apply_operation(radio, operation, plan)
        self.assertEqual(len(radio.port.exchanges), 6)
        groups["0"] = []
        self.assertEqual(apply_operation(radio, operation, plan),
                         {"action": "copy-rows", "title": "Fire Dispatch", "copied": 1})

    def test_copy_multiple_talkgroup_groups_keeps_names_and_skips_duplicates(self):
        source = system_record("P25S", "Source")
        destination = system_record("P25S", "Destination")
        fire = ["Fire", "1001", "0", "0", "0", "0", "0", "0", "1", "2"]
        roads = ["Roads", "2001", "0", "0", "0", "0", "0", "0", "1", "5"]
        moved = roads[:8] + ["10", "12"]
        radio = self.use_radio([
            ("AGT,10", "AGT,12"),
            ("GIN,12,County Roads,.,0,,,,", "GIN,OK"),
            ("GIN,12", "GIN,T,County Roads,.,0,0,0,10,0,0"),
            ("ACT,12", "ACT,13"),
            ("TIN,13,Roads,2001,0,0,0,0,,,,,,", "TIN,OK"),
            ("TIN,13", "TIN," + ",".join(moved)),
        ])
        radio.systems = Mock(return_value=[(1, source), (10, destination)])
        groups = {
            "2": [(2, ["T", "County Fire", ".", "0", "0", "5", "1", "3", "3"]),
                  (5, ["T", "County Roads", ".", "0", "2", "0", "1", "6", "6"])],
            "3": [(3, fire)], "6": [(6, roads)],
            "11": [(11, ["T", "County Fire", ".", "0", "0", "0", "10", "14", "14"])],
            "14": [(14, fire[:8] + ["10", "11"])],
        }
        radio.chain = Mock(side_effect=lambda command, start, *_: groups[start])
        ask = radio.ask

        def read(command, *args, **kwargs):
            if command != "TRN":
                return ask(command, *args, **kwargs)
            reply = [""] * 29
            reply[20:22] = ["2", "5"] if args == (1,) else ["11", "11"]
            reply[24] = "0"
            return reply

        radio.ask = read
        operation = validate_operation({"action": "copy-groups", "selection": {"system": 1},
                                        "values": {"groups": [2, 5], "system": 10}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(plan["groups"], [
            {"source": 2, "title": "County Fire", "group": 11, "copies": 0, "skipped": 1},
            {"source": 5, "title": "County Roads", "group": None, "copies": 1, "skipped": 0},
        ])
        self.assertEqual(len(radio.port.exchanges), 6)
        groups["11"][0][1][1] = "Changed after preview"
        with self.assertRaisesRegex(ScannerError, "changed after preview"):
            apply_operation(radio, operation, plan)
        self.assertEqual(len(radio.port.exchanges), 6)
        groups["11"][0][1][1] = "County Fire"
        self.assertEqual(apply_operation(radio, operation, plan),
                         {"action": "copy-groups", "title": "Destination", "created": 1, "copied": 1})

    def test_copy_sites_preserves_dmr_settings_skips_existing_names_and_checks_capacity(self):
        source = system_record("TRBO", "Source", "2", "4")
        destination = system_record("TRBO", "Destination", "11", "11")
        north = site_reply("North", "4", "3").split(",")[1:]
        north[2] = "5"
        south = site_reply("South", channel="6").split(",")[1:]
        existing = site_reply("south", channel="0").split(",")[1:]
        existing[12] = "10"
        freq = site_frequency().split(",")[1:]
        copied_site = north.copy()
        copied_site[4], copied_site[12] = "1", "10"
        copied_freq = freq.copy()
        copied_freq[5:7] = ["10", "12"]
        radio = self.use_radio([
            ("AST,10,", "AST,12"),
            ("SIF,12,North,5,0,1,AUTO,0,1,,,,,,,,,,,,", "SIF,OK"),
            ("SIF,12", "SIF," + ",".join(copied_site)),
            ("ACC,12", "ACC,13"),
            ("TFQ,13,04510250,5,,,,,,15", "TFQ,OK"),
            ("TFQ,13", "TFQ," + ",".join(copied_freq)),
            ("SIF,12,,,,0,,,,,,,,,,,,,,,", "SIF,OK"),
            ("SIF,12", "SIF,,North,5,0,0"),
        ])
        radio.systems = Mock(return_value=[(1, source), (10, destination)])
        records = {"2": [(2, north), (4, south)], "3": [(3, freq)],
                   "11": [(11, existing)], "0": []}
        radio.chain = Mock(side_effect=lambda command, start, *_: records[start])
        ask = radio.ask
        usage = ["0", "2", "1000", "2"]
        radio.ask = lambda command, *args, **kwargs: usage if command == "MEM" else ask(command, *args, **kwargs)
        operation = validate_operation({"action": "copy-sites", "selection": {"system": 1},
                                        "values": {"sites": [2, 4], "system": 10}})
        with self.assertRaisesRegex(ValueError, "enough site"):
            prepare_operation(radio, operation)
        usage[2] = "3"
        plan = prepare_operation(radio, operation)
        self.assertEqual(plan["copies"], 1)
        self.assertEqual(plan["sites"][0]["frequencies"], ["451.0250"])
        self.assertEqual(plan["sites"][0]["settings"]["quick_key"], "5")
        self.assertTrue(plan["sites"][1]["skipped"])
        north[2] = "7"
        with self.assertRaisesRegex(ScannerError, "changed after preview"):
            apply_operation(radio, operation, plan)
        north[2] = "5"
        self.assertEqual(apply_operation(radio, operation, plan),
                         {"action": "copy-sites", "title": "Destination", "copied": 1})

    def test_copy_sites_can_create_a_named_destination(self):
        source = system_record("TRBO", "Source")
        site = site_reply(channel="0").split(",")[1:]
        site[2] = "10"
        saved_site = site.copy()
        saved_site[4], saved_site[12] = "1", "10"
        radio = Mock(spec=Scanner)
        radio.systems.return_value = [(1, source)]
        radio.chain.side_effect = lambda command, start, *_: [(2, site)] if start == "2" else []
        trunk = ["1"] + [""] * 28
        radio.ask.return_value = ["0", "1", "1", "0"]
        operation = validate_operation({"action": "copy-sites", "selection": {"system": 1},
                                        "values": {"sites": [2], "new_system": "New DMR"}})
        plan = prepare_operation(radio, operation)
        self.assertTrue(plan["new_system"])
        self.assertEqual(plan["sites"][0]["settings"]["quick_key"], "10")
        radio.allocate.assert_not_called()

        radio.systems.return_value.append((9, system_record("P25S", "new dmr")))
        with self.assertRaisesRegex(ValueError, "already exists"):
            apply_operation(radio, operation, plan)
        radio.allocate.assert_not_called()
        radio.systems.return_value.pop()

        radio.allocate.side_effect = ["10", "11"]
        radio.ask.side_effect = [
            ["0", "1", "1", "0"], ["TRBO", "New DMR"], trunk, saved_site, ["", "North", "10", "0", "0"],
        ]
        self.assertEqual(apply_operation(radio, operation, plan),
                         {"action": "copy-sites", "title": "New DMR", "copied": 1, "created": True})
        self.assertEqual(radio.allocate.call_args_list, [call("CSY", "TRBO", 0), call("AST", "10", "")])
        self.assertEqual(radio.set.call_args_list[1].args[:3], ("TRN", "10", 1))

    def test_copy_new_system_applies_shared_quick_key_to_preview_and_write(self):
        source = system_record("TRBO", "Source")
        site = site_reply(channel="0").split(",")[1:]
        site[2] = "10"
        for choice, wire in [("0", "0"), ("none", ".")]:
            with self.subTest(choice=choice):
                radio = Mock(spec=Scanner)
                radio.systems.return_value = [(1, source)]
                radio.chain.side_effect = lambda command, start, *_: [(2, site)] if start == "2" else []
                radio.ask.return_value = ["0", "1", "1", "0"]
                values = {"sites": [2], "new_system": "New DMR", "site_quick_key": choice}
                request = {"action": "copy-sites", "selection": {"system": 1}, "values": values}
                operation = validate_operation(request)
                plan = prepare_operation(radio, operation)
                self.assertEqual(plan["sites"][0]["settings"]["quick_key"], choice)
                with self.assertRaisesRegex(ValueError, "0 to 99"):
                    validate_operation({**request, "values": {**values, "site_quick_key": "100"}})
                with self.assertRaisesRegex(ValueError, "Create a new system"):
                    validate_operation({**request, "values": {"sites": [2], "system": 3, "site_quick_key": choice}})
                saved_site = site.copy()
                saved_site[2], saved_site[4], saved_site[12] = wire, "1", "10"
                radio.allocate.side_effect = ["10", "11"]
                radio.ask.side_effect = [
                    ["0", "1", "1", "0"], ["TRBO", "New DMR"], ["1", *([""] * 28)],
                    saved_site, ["", "North", wire, "0", "0"],
                ]
                apply_operation(radio, operation, plan)
                self.assertEqual(radio.set.call_args_list[2].args[:4], ("SIF", "11", "North", wire))
                self.assertEqual(site[2], "10")

    def test_copy_p25_site_writes_band_plan_before_unlocking(self):
        radio = Mock(spec=Scanner)
        radio.allocate.return_value = "12"
        record = site_reply("P25").split(",")[1:]
        record[4], record[12] = "1", "10"
        first_row = {"base_mhz": "851.00625", "spacing_khz": "6.25"}
        rows = [first_row] + [{"base_mhz": "0", "spacing_khz": "0"}] * 15
        base = f"{int(851.00625 * 200000):X}"
        args = [base, "32", *[""] * 30]
        radio.ask.side_effect = [record, [base, "32", *["0"] * 30], ["", "P25", ".", "0", "0"]]
        site = ["P25", ".", "0", "0", "AUTO", "0", "1", *[""] * 12]
        apply_site_copy(radio, 10, ("frequency", site, [], ("ABP", rows, args)))
        writes = [call.args for call in radio.set.call_args_list]
        self.assertEqual(writes[0][5], "1")
        self.assertEqual(writes[1], ("ABP", "12", *args))
        self.assertEqual(writes[2][5], 0)

    def test_unrecognized_saved_system_type_is_visible_for_viewing(self):
        radio = self.use_radio([])
        radio.systems = Mock(return_value=[(10, system_record("OTHER", "New type"))])
        listing = read_memory(radio)["systems"]
        self.assertEqual((listing[0]["type"], listing[0]["name"]), ("OTHER", "New type"))
        result = read_memory(radio, {"system": 10})
        self.assertTrue(result["system"]["protected"])
        self.assertEqual(result["system"]["details"], {})
        self.assertEqual(result["sections"], [])

    def test_memory_usage_uses_the_radio_percentage_and_counts(self):
        radio = self.use_radio([("MEM", "MEM,44,14,43,2312,0")])
        self.assertEqual(read_memory_usage(radio),
                         {"percent": 44, "systems": 14, "sites": 43, "channels": 2312})

    def test_memory_usage_rejects_out_of_range_counts(self):
        radio = self.use_radio([("MEM", "MEM,100,501,43,25000,0")])
        with self.assertRaisesRegex(ScannerError, "invalid systems value"):
            read_memory_usage(radio)

    def test_quick_key_usage_counts_sites_and_systems_in_the_same_scan_bank(self):
        conventional = system_record("CNV", "Weather")
        conventional[2] = "06"
        p25 = system_record("P25S", "County")
        site = site_reply().split(",")[1:]
        site[2] = "6"
        radio = Mock(spec=Scanner)
        radio.systems.return_value = [(20, conventional), (1, p25), (40, ["OTHER", "Unknown"])]
        radio.chain.return_value = [(2, site)]
        self.assertEqual(read_quick_key_usage(radio), {"complete": False, "assignments": [
            {"key": "6", "system": 20, "system_name": "Weather", "site": None, "site_name": None},
            {"key": "6", "system": 1, "system_name": "County", "site": 2, "site_name": "North"},
        ]})
        radio.chain.assert_called_once_with("SIF", "2", "2", 11, 15)

    def test_duplicate_dmr_site_delete_verifies_index_and_parent(self):
        target = [("SIF,2", site_reply(next_site="4")), ("TFQ,3", site_frequency())]
        radio = self.use_radio(
            target + target + [("DGR,2", "DGR,OK"), ("SIF,4", site_reply(channel="0"))]
        )
        before = system_record("TRBO", "Duplicate", "2", "4")
        other_copy = system_record("TRBO", "Duplicate", "7", "9")
        after = system_record("TRBO", "Duplicate", "4", "4")
        radio.systems = Mock(side_effect=[[(1, before), (10, other_copy)],
                                          [(1, before), (10, other_copy)],
                                          [(1, before), (10, other_copy)],
                                          [(1, after), (10, other_copy)]])
        operation = validate_operation({"action": "delete",
                                        "selection": {"system": 1, "section": "sites", "container": 2}})
        plan = prepare_operation(radio, operation)
        self.assertEqual((plan["index"], plan["system_index"], plan["descendants"]), (2, 1, 1))
        self.assertEqual(apply_operation(radio, operation, plan), {"action": "delete", "title": "North"})

    def test_changed_site_from_same_index_aborts_delete(self):
        radio = self.use_radio([
            ("SIF,2", site_reply()), ("TFQ,3", site_frequency()),
            ("SIF,2", site_reply("Replaced")), ("TFQ,3", site_frequency()),
        ])
        radio.systems = Mock(return_value=[(1, system_record("TRBO", "DMR"))])
        operation = validate_operation({"action": "delete",
                                        "selection": {"system": 1, "section": "sites", "container": 2}})
        plan = prepare_operation(radio, operation)
        with self.assertRaisesRegex(ScannerError, "changed after preview"):
            apply_operation(radio, operation, plan)

    def test_bulk_site_frequency_delete_preserves_unselected_frequency(self):
        site = site_reply().rsplit(",", 1)[0] + ",5"
        before = [("SIF,2", site), ("TFQ,3", "TFQ,08510500,,0,0,4,1,2"),
                  ("TFQ,4", "TFQ,08513250,,0,3,5,1,2"), ("TFQ,5", "TFQ,08516000,,0,4,0,1,2")]
        radio = self.use_radio(before * 2 + [
            ("DCH,3", "DCH,OK"), ("DCH,5", "DCH,OK"),
            ("SIF,2", site_reply(channel="4")), ("TFQ,4", "TFQ,08513250,,0,0,0,1,2"),
        ])
        radio.systems = Mock(return_value=[(1, system_record("P25S", "MARRS"))])
        operation = validate_operation({"action": "delete-frequencies",
                                        "selection": {"system": 1, "section": "sites", "container": 2},
                                        "values": {"rows": [3, 5]}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(plan["rows"], [{"index": 3, "mhz": "851.0500"}, {"index": 5, "mhz": "851.6000"}])
        self.assertEqual(apply_operation(radio, operation, plan)["action"], "delete-frequencies")

    def test_bulk_site_frequency_delete_rejects_changed_preview_and_reports_partial_write(self):
        site = site_reply().rsplit(",", 1)[0] + ",4"
        before = [("SIF,2", site), ("TFQ,3", "TFQ,08510500,,0,0,4,1,2"),
                  ("TFQ,4", "TFQ,08513250,,0,3,0,1,2")]
        changed = before[:2] + [("TFQ,4", "TFQ,08516000,,0,3,0,1,2")]
        radio = self.use_radio(before + changed * 3 + [
            ("DCH,3", "DCH,OK"), ("DCH,4", "DCH,NG"),
        ])
        radio.systems = Mock(return_value=[(1, system_record("P25S", "MARRS"))])
        operation = validate_operation({"action": "delete-frequencies",
                                        "selection": {"system": 1, "section": "sites", "container": 2},
                                        "values": {"rows": [3, 4]}})
        plan = prepare_operation(radio, operation)
        with self.assertRaisesRegex(ScannerError, "changed after preview"):
            apply_operation(radio, operation, plan)
        plan = prepare_operation(radio, operation)
        with self.assertRaisesRegex(ScannerError, "acknowledged 1 of 2"):
            apply_operation(radio, operation, plan)

    def test_protected_system_cannot_be_deleted(self):
        radio = self.use_radio([])
        radio.systems = Mock(return_value=[(1, system_record("P25S", "Protected", protected="1"))])
        operation = validate_operation({"action": "delete", "selection": {"system": 1}})
        with self.assertRaisesRegex(ScannerError, "protected"):
            prepare_operation(radio, operation)

    def test_conventional_read_and_edit_only_changed_field(self):
        group = "GIN,C,Weather,.,0,0,0,1,3,3,1"
        target = [("GIN,2", group), ("CIN,3", channel_reply())]
        wire = ",".join(["CIN", "3", "NOAA", *[""] * 16])
        radio = self.use_radio(target * 3 + [(wire, "CIN,OK"), ("CIN,3", channel_reply("NOAA"))])
        system = system_record("CNV", "Weather")
        system[25] = "400"  # P25 wait time is the field immediately before protection.
        radio.systems = Mock(return_value=[(1, system)])
        selection = {"system": 1, "section": "channels", "container": 2}
        self.assertFalse(read_memory(radio, selection)["system"]["protected"])
        operation = validate_operation({"action": "save-row",
                                        "selection": dict(selection, row=3),
                                        "values": {"name": "NOAA", "mhz": "162.5500", "modulation": "FM",
                                                   "audio": "analog", "locked": False, "priority": False}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(plan["before"]["mhz"], "162.5500")
        self.assertEqual(apply_operation(radio, operation, plan)["action"], "save-row")

    def test_p25_talkgroup_respects_system_hex_display(self):
        trunk = [""] * 29
        trunk[20:22] = ["2", "2"]
        trunk[24] = "1"
        group = "GIN,T,Dispatch,.,0,0,0,1,3,3,1"
        target = [("TRN,1", "TRN," + ",".join(trunk)), ("GIN,2", group),
                  ("TIN,3", "TIN,Dispatch,8639,0,0,0,0,0,0,1,2"),
                  ("TRN,1", "TRN," + ",".join(trunk))]
        radio = self.use_radio(target * 2 + [
            (",".join(["TIN", "3", "", "8640", "", "", *[""] * 9]), "TIN,OK"),
            ("TIN,3", "TIN,Dispatch,8640,0,0,0,0,0,0,1,2"),
        ])
        radio.systems = Mock(return_value=[(1, system_record("P25S", "P25"))])
        selection = {"system": 1, "section": "talkgroups", "container": 2, "row": 3}
        operation = validate_operation({"action": "save-row", "selection": selection,
                                        "values": {"name": "Dispatch", "id": 34368,
                                                   "locked": False, "priority": False}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(plan["before"]["id"], 34361)
        self.assertEqual(apply_operation(radio, operation, plan)["action"], "save-row")


    def test_p25_id_search_changes_only_trunk_mode(self):
        trunk = ",".join(["TRN", "0", *[""] * 28])
        wire = ",".join(["TRN", "1", "1", *[""] * 24])
        radio = self.use_radio([
            ("TRN,1", trunk), ("TRN,1", trunk), ("TRN,1", trunk),
            (wire, "TRN,OK"), ("TRN,1", trunk.replace("TRN,0", "TRN,1")),
        ])
        radio.systems = Mock(return_value=[(1, system_record("P25S", "MARRS"))])
        selection = {"system": 1}
        self.assertEqual(read_memory(radio, selection)["system"]["trunk_details"], {"id_mode": "ID Scan"})
        operation = validate_operation({"action": "save-details", "selection": selection,
                                        "values": {"id_mode": "ID Search"}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(plan["before"], {"id_mode": "ID Scan"})
        self.assertEqual(apply_operation(radio, operation, plan)["title"], "MARRS")

    def test_site_changes_quick_key_and_lockout_with_complete_site_command(self):
        fields = site_reply(channel="0").replace("North,.,0,0", "North,.,0,1").split(",")
        fields[6] = ""  # P25 hardware can omit modulation and control-channel-only.
        fields[8] = ""
        before = ",".join([*fields, "1", "."])
        after = before.replace("North,.,0,1", "North,10,0,0")
        wire = ",".join(["SIF", "2", "North", "10", "0", "0", "", "0", "",
                         "", "", ".", *[""] * 9])
        radio = self.use_radio([
            ("SIF,2", before), ("SIF,2", before), ("SIF,2", before), ("SIF,2", before),
            (wire, "SIF,OK"), ("SIF,2", after),
        ])
        radio.systems = Mock(return_value=[(1, system_record("TRBO", "DMR"))])
        selection = {"system": 1, "section": "sites", "container": 2}
        result = read_memory(radio, selection)
        self.assertTrue(result["containers"][0]["locked"])
        self.assertEqual(result["container"]["details"], {
            "name": "North", "quick_key": "none", "locked": True, "attenuation": False,
            "hold_seconds": 0, "startup_key": "none",
        })
        operation = validate_operation({"action": "save-details", "selection": selection,
                                        "values": {"quick_key": "10", "locked": False}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(apply_operation(radio, operation, plan)["title"], "North")

    def test_saved_site_gps_and_attenuation_write_verified_in_place(self):
        before = site_reply(channel="0") + ",1,.,39052400N,094221200W,30,0"
        after = site_reply(channel="0").replace("AUTO,0", "AUTO,1").replace(".,0,0", ".,7,0")
        after += ",1,4,39300000N,094150000W,15,1"
        wire = ",".join(["SIF", "2", "North", ".", "7", "0", "AUTO", "1", "1", "", "", "4",
                         "39300000N", "094150000W", "15", "1", *[""] * 5])
        radio = self.use_radio([("SIF,2", before)] * 4 + [(wire, "SIF,OK"), ("SIF,2", after)])
        radio.systems = Mock(return_value=[(1, system_record("P25S", "MARRS"))])
        selection = {"system": 1, "section": "sites", "container": 2}
        settings = read_memory(radio, selection)["container"]["details"]
        self.assertEqual((settings["latitude"], settings["longitude"], settings["range"]), ("39.09", "-94.37", 15))
        operation = validate_operation({"action": "save-details", "selection": selection,
                                        "values": {"latitude": "39.50000001", "longitude": "-94.25",
                                                   "range": 7.5, "gps_enabled": True, "attenuation": True,
                                                   "hold_seconds": 7, "startup_key": "4"}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(plan["after"]["latitude"], "39.5")
        self.assertEqual(apply_operation(radio, operation, plan)["title"], "North")

    def test_site_rejects_modulation_when_scanner_reports_it_unavailable(self):
        reply = site_reply(channel="0").replace("AUTO", "")
        radio = self.use_radio([("SIF,2", reply)])
        radio.systems = Mock(return_value=[(1, system_record("P25S", "MARRS"))])
        operation = validate_operation({"action": "save-details",
                                        "selection": {"system": 1, "section": "sites", "container": 2},
                                        "values": {"modulation": "FM"}})
        with self.assertRaisesRegex(ValueError, "modulation"):
            prepare_operation(radio, operation)

    def test_p25_band_plan_updates_only_one_slot(self):
        site = ("SIF,2", site_reply(channel="0"))
        before = ["0"] * 32
        after = before.copy()
        after[4:6] = ["A2510A2", "32"]
        write = [""] * 32
        write[4:6] = after[4:6]
        radio = self.use_radio([
            site, ("ABP,2", "ABP," + ",".join(before)),
            site, ("ABP,2", "ABP," + ",".join(before)),
            ("ABP,2," + ",".join(write), "ABP,OK"),
            ("ABP,2", "ABP," + ",".join(after)),
        ])
        radio.systems = Mock(return_value=[(1, system_record("P25S", "MARRS"))])
        operation = validate_operation({"action": "save-band-plan",
                                        "selection": {"system": 1, "section": "sites", "container": 2},
                                        "values": {"slot": 2, "row": {"base_mhz": "851.00625",
                                                                       "spacing_khz": "6.25"}}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(apply_operation(radio, operation, plan)["title"], "North")

    def test_motorola_band_plan_writes_lower_upper_spacing_and_signed_offset(self):
        fields = site_reply(channel="0") + ",1,.,,,,,,CUSTOM"
        site = ("SIF,2", fields)
        before = ["0"] * 24
        after = before.copy()
        after[0:4] = ["08510250", "08540000", "2500", "-440"]
        write = [""] * 24
        write[:4] = after[:4]
        radio = self.use_radio([
            site, ("MCP,2", "MCP," + ",".join(before)),
            site, ("MCP,2", "MCP," + ",".join(before)),
            ("MCP,2," + ",".join(write), "MCP,OK"),
            ("MCP,2", "MCP," + ",".join(after)),
        ])
        radio.systems = Mock(return_value=[(1, system_record("MOT", "Custom Motorola"))])
        operation = validate_operation({"action": "save-band-plan",
                                        "selection": {"system": 1, "section": "sites", "container": 2},
                                        "values": {"slot": 0, "row": {"lower_mhz": "851.0250",
                                                                       "upper_mhz": "854.0000",
                                                                       "spacing_khz": "25", "offset": -440}}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(apply_operation(radio, operation, plan)["title"], "North")

    def test_scat_frequency_volume_offset_uses_tfq_slot(self):
        site = ("SIF,2", site_reply())
        before = ("TFQ,3", "TFQ,08510250,,0,0,0,1,2,,NONE,0")
        radio = self.use_radio([site, before, site, before,
                                ("TFQ,3,,,,,,-2,,", "TFQ,OK"),
                                ("TFQ,3", before[1][:-1] + "-2")])
        radio.systems = Mock(return_value=[(1, system_record("EDS", "Local SCAT"))])
        operation = validate_operation({"action": "save-row",
                                        "selection": {"system": 1, "section": "sites", "container": 2, "row": 3},
                                        "values": {"mhz": "851.0250", "locked": False, "volume_offset": -2}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(apply_operation(radio, operation, plan)["action"], "save-row")

    def test_trunked_system_general_settings_use_sin_positions(self):
        record = system_record("P25S", "Metro")
        record[5], record[22], record[24], record[25] = "2", "NONE", "0", "400"
        after = record.copy()
        after[5], after[22], after[24], after[25] = "-5", "42", "1", "500"
        args = [""] * 21
        args[4], args[17], args[19], args[20] = "-5", "42", "1", "500"
        radio = self.use_radio([
            ("SIN,1," + ",".join(args), "SIN,OK"),
            ("SIN,1", "SIN," + ",".join(after)),
        ])
        radio.systems = Mock(return_value=[(1, record)])
        operation = validate_operation({"action": "save-system-details", "selection": {"system": 1},
                                        "values": {"delay_seconds": "-5", "number_tag": "42",
                                                   "digital_agc": True, "digital_wait_ms": "500"}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(plan["before"]["number_tag"], "none")
        self.assertEqual(apply_operation(radio, operation, plan)["title"], "Metro")

    def test_group_gps_can_be_initialized_and_verified(self):
        group = "GIN,C,Weather,.,0,0,0,1,0,0,1,,,,0"
        saved = "GIN,C,Weather,.,0,0,0,1,0,0,1,39300000N,094150000W,15,1"
        radio = self.use_radio([("GIN,2", group)] * 2 + [
            ("GIN,2,,,,39300000N,094150000W,15,1", "GIN,OK"), ("GIN,2", saved),
        ])
        radio.systems = Mock(return_value=[(1, system_record("CNV", "Weather"))])
        operation = validate_operation({"action": "save-details",
                                        "selection": {"system": 1, "section": "channels", "container": 2},
                                        "values": {"latitude": "39.5", "longitude": "-94.25",
                                                   "range": 7.5, "gps_enabled": True}})
        plan = prepare_operation(radio, operation)
        self.assertIsNone(plan["before"]["latitude"])
        self.assertEqual(apply_operation(radio, operation, plan)["title"], "Weather")

    def test_dmr_frequency_edit_uses_verified_color_code_write(self):
        site = ("SIF,2", site_reply())
        row = ("TFQ,3", site_frequency())
        updated = site_frequency().replace(",5,0,", ",7,0,").replace("4111", "4109")
        radio = self.use_radio([site, row] * 2 + [
            ("TFQ,3,04510250,7,,,,,,13", "TFQ,OK"), ("TFQ,3", updated),
        ])
        radio.systems = Mock(return_value=[(1, system_record("DMR", "Local DMR"))])
        operation = validate_operation({"action": "save-row",
            "selection": {"system": 1, "section": "sites", "container": 2, "row": 3},
            "values": {"mhz": "451.0250", "lcn": 7, "color": 13, "locked": False}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(plan["before"]["color"], 15)
        self.assertEqual(apply_operation(radio, operation, plan)["action"], "save-row")

    def test_dmr_talkgroup_id_and_slot_edit_are_verified(self):
        group = ("GIN,2", "GIN,T,Local,.,0,0,0,1,3,3,1")
        before = ["Dispatch", "70001", "0", "0", "0", "0", "0", "0", "1", "2",
                  "", "", "NONE", "OFF", "0", "0", "ANY"]
        saved = before.copy()
        saved[1], saved[16] = "70002", "2"
        args = [""] * 13
        args[1], args[12] = "70002", "2"
        trunk = [""] * 29
        trunk[20:22] = ["2", "2"]
        target = [("TRN,1", "TRN," + ",".join(trunk)), group, ("TIN,3", "TIN," + ",".join(before))]
        radio = self.use_radio(target * 2 + [
            ("TIN,3," + ",".join(args), "TIN,OK"), ("TIN,3", "TIN," + ",".join(saved)),
        ])
        radio.systems = Mock(return_value=[(1, system_record("TRBO", "Local DMR"))])
        operation = validate_operation({"action": "save-row",
            "selection": {"system": 1, "section": "talkgroups", "container": 2, "row": 3},
            "values": {"name": "Dispatch", "id": 70002, "locked": False, "priority": False, "tdma_slot": "2"}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(plan["before"]["id"], 70001)
        self.assertEqual(apply_operation(radio, operation, plan)["action"], "save-row")

    def test_p25_one_frequency_nac_uses_system_command(self):
        reply = [""] * 29
        reply[27] = "SRCH"
        after = reply.copy()
        after[27] = "2B1"
        write = [""] * 25
        write[23] = "2B1"
        radio = self.use_radio([("TRN,1", "TRN," + ",".join(reply))] * 2 + [
            ("TRN,1," + ",".join(write), "TRN,OK"),
            ("TRN,1", "TRN," + ",".join(after)),
        ])
        radio.systems = Mock(return_value=[(1, system_record("P25F", "Local"))])
        operation = validate_operation({"action": "save-details", "selection": {"system": 1},
                                        "values": {"p25_nac": "2b1"}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(apply_operation(radio, operation, plan)["title"], "Local")

    def test_assigns_two_site_quick_keys_in_one_confirmed_operation(self):
        north = site_reply("North", next_site="4", channel="0") + ",1,."
        south = site_reply("South", channel="0").replace("South,.,", "South,9,") + ",2,."
        sites = [("SIF,2", north), ("SIF,4", south)]
        radio = self.use_radio(sites * 2 + [
            ("SIF,2", north), ("SIF,2,North,12,0,0,AUTO,0,1,,,." + "," * 9, "SIF,OK"),
            ("SIF,2", north.replace("North,.,", "North,12,")),
            ("SIF,4", south), ("SIF,4,South,.,0,0,AUTO,0,1,,,." + "," * 9, "SIF,OK"),
            ("SIF,4", south.replace("South,9,", "South,.,")),
        ])
        radio.systems = Mock(return_value=[(1, system_record("P25S", "MARRS", "2", "4"))])
        operation = validate_operation({"action": "save-site-keys",
                                        "selection": {"system": 1, "section": "sites"},
                                        "values": {"sites": [{"index": 2, "quick_key": "12"},
                                                             {"index": 4, "quick_key": "none"}]}})
        plan = prepare_operation(radio, operation)
        self.assertEqual(plan["changes"], [
            {"title": "North", "index": 2, "before": "none", "after": "12"},
            {"title": "South", "index": 4, "before": "9", "after": "none"},
        ])
        self.assertEqual(apply_operation(radio, operation, plan)["title"], "MARRS")

    def test_batch_site_key_preview_rechecks_every_site_before_writing(self):
        north = ("SIF,2", site_reply("North", next_site="4", channel="0"))
        south = site_reply("South", channel="0")
        radio = self.use_radio([north, ("SIF,4", south), north,
                                ("SIF,4", south.replace("South,.,", "South,4,"))])
        radio.systems = Mock(return_value=[(1, system_record("P25S", "MARRS", "2", "4"))])
        operation = validate_operation({"action": "save-site-keys",
                                        "selection": {"system": 1, "section": "sites"},
                                        "values": {"sites": [{"index": 2, "quick_key": "7"},
                                                             {"index": 4, "quick_key": "7"}]}})
        plan = prepare_operation(radio, operation)
        with self.assertRaisesRegex(ScannerError, "changed after preview"):
            apply_operation(radio, operation, plan)

    def test_group_quick_keys_above_nine_are_rejected(self):
        radio = self.use_radio([("GIN,2", "GIN,C,Weather,.,0,0,0,1,3,3,1")])
        radio.systems = Mock(return_value=[(1, system_record("CNV", "Weather"))])
        operation = validate_operation({"action": "save-details",
                                        "selection": {"system": 1, "section": "channels", "container": 2},
                                        "values": {"quick_key": "10"}})
        with self.assertRaisesRegex(ValueError, "0 to 9"):
            prepare_operation(radio, operation)


if __name__ == "__main__":
    unittest.main()
