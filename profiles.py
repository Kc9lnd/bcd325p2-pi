"""Export and replace the saved scan programming as a location profile."""
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from dmr import RAW_COLOR_SENTINEL, row_from_reply
from memory import (BAND_PLANS, CONTAINERS, ROWS, SYSTEMS, band_rows, containers,
                    content_signature, copy_wire_fields, encode_band_row, get_rows,
                    read_details, site_copy_fields, site_frequency_fields, system_summary)
from scanner import (AUDIO, MODES, SUPPORTED_MODELS, Rejected, ScannerError, apply_channel_options,
                     display_mhz, frequency, name, read_channel_options)
from trunk import TRN_FIELD_COUNT

PROFILE_CONTAINERS = {**CONTAINERS, "DMR": {"sites": ("SIF", "dmr_frequency"), **CONTAINERS["DMR"]}}
FORMAT = "uniden-location-profile"
CONFIRM = "REPLACE SCAN SYSTEMS"
BACKUP_DIR = Path.home() / ".uniden-programmer" / "backups"
SIN_POSITIONS = (1, 2, 3, 4, 5, None, None, None, None, None, 16, 17,
                 None, None, None, None, None, 22, 23, 24, 25)
TRN_POSITIONS = (0, 1, 2, 3, None, None, 6, 7, 8, 9, *([None] * 10), 24, 25, 26, 27, 28)
GIN_POSITIONS = (1, 2, 3, 10, 11, 12, 13)
QUICK_KEYS = re.compile(r"[012]{10}")
WIRE_FIELD = re.compile(r"[ -~]{0,32}")
ID = re.compile(r"[0-9A-Fa-fIi*-]{1,12}")


def project(reply, positions):
    return [reply[i].strip() if i is not None else "" for i in positions]


def system_fields(radio, reply):
    fields = project(reply, SIN_POSITIONS)
    if radio.model == "BCD325P2":
        fields[11] = ""
    return fields


def frequency_fields(kind, index, reply):
    fields = site_frequency_fields(kind, index, reply, preserve_raw_color=True)
    if kind == "scat_frequency":
        fields[4:6] = reply[8:10]
    return fields


def row_fields(radio, kind, index, reply):
    if kind.endswith("frequency"):
        return frequency_fields(kind, index, reply)
    command = ROWS[kind][0]
    fields = list(copy_wire_fields(radio, command, reply).values())
    if command == "CIN":
        digital = read_channel_options(reply).get("digital_code")
        if digital is not None:
            apply_channel_options(fields, {"digital_code": digital})
    return fields


def group_keys(radio, index):
    result, = radio.ask("QGL", index)
    if not QUICK_KEYS.fullmatch(result):
        raise ScannerError("QGL: the scanner returned invalid group quick key states.")
    return result


def search_lockouts(radio, index):
    entries = set()
    for _ in range(501):
        value, = radio.ask("SLI", index)
        if value == "-1":
            return sorted(entries)
        if value in entries or not ID.fullmatch(value):
            break
        entries.add(value)
    raise ScannerError("SLI: the scanner returned an invalid or incomplete ID lockout list.")


def check_roster(roster):
    for index, record in roster:
        if system_summary(index, record)["protected"]:
            raise ScannerError(f"Cannot make a restorable profile for {record[1].strip()} "
                               f"(system {index}, type {record[0]}). This system is protected or unsupported.")


def capture(radio, firmware, roster=None):
    if roster is None:
        roster = radio.systems()
    check_roster(roster)
    payload = {
        "format": FORMAT, "version": 1, "model": radio.model, "firmware": firmware,
        "exported_utc": datetime.now(timezone.utc).isoformat(),
        "quick_keys": radio.read_site_quick_key_pages(), "systems": [],
    }
    for index, record in roster:
        kind = record[0]
        entry = {"type": kind, "settings": system_fields(radio, record),
                 "containers": {section: [] for section in PROFILE_CONTAINERS[kind]},
                 "trunk": [], "group_keys": "0000000000", "search_lockouts": []}
        if kind != "EDS":
            entry["group_keys"] = group_keys(radio, index)
        if kind not in ("CNV", "EDS"):
            trunk = radio.ask("TRN", index, minimum=TRN_FIELD_COUNT)
            entry["trunk"] = project(trunk, TRN_POSITIONS)
            if any(bound not in ("", "-1", "0") for bound in trunk[22:24]):
                entry["search_lockouts"] = search_lockouts(radio, index)
        for section, items in entry["containers"].items():
            if kind == "DMR" and section == "sites":
                items_on_radio = ((key, data, "dmr_frequency") for key, data
                                  in radio.chain("SIF", *record[13:15], 11, 15))
            else:
                items_on_radio = containers(radio, index, record, section)
            for key, data, row_kind in items_on_radio:
                if section == "sites" and data[12] != str(index):
                    raise ScannerError("A site has a different parent than the selected system.")
                settings = site_copy_fields(data) if section == "sites" else project(data, GIN_POSITIONS)
                item = {"settings": settings, "rows": [
                    row_fields(radio, row_kind, row_index, reply)
                    for row_index, reply in get_rows(radio, index, key, data, row_kind)
                ]}
                if section == "sites":
                    item["band"] = []
                    if kind == "P25S" or (kind == "MOT" and read_details("SIF", data).get("motorola_band") == "CUSTOM"):
                        command, count, keys = BAND_PLANS[kind]
                        item["band"] = band_rows(radio, command, key, count, keys)
                items.append(item)
        payload["systems"].append(entry)
    profile = {**payload, "checksum": content_signature(payload)}
    try:
        validate_profile(profile)
    except ValueError as error:
        raise ScannerError(f"Cannot make a restorable location profile. {error}") from error
    return profile


def exact_fields(value, keys, label):
    if not isinstance(value, dict) or value.keys() != set(keys):
        raise ValueError(f"Invalid {label} in the location profile.")


def bounded_list(value, maximum, label):
    if not isinstance(value, list) or len(value) > maximum:
        raise ValueError(f"Invalid {label}. The location profile allows up to {maximum}.")
    return value


def wire_fields(value, size, label, reserved=()):
    bounded_list(value, size, label)
    if (len(value) != size or any(not isinstance(field, str) or not WIRE_FIELD.fullmatch(field) or "," in field
                                  for field in value) or any(value[i] for i in reserved)):
        raise ValueError(f"Invalid {label} fields in the location profile.")
    return value


def quick_key_states(value, keys, label):
    if not isinstance(value, str) or not QUICK_KEYS.fullmatch(value):
        raise ValueError(f"Invalid {label} states in the location profile.")
    if {str((i + 1) % 10) for i, state in enumerate(value) if state != "0"} != keys:
        raise ValueError(f"{label} states disagree with the saved assignments.")


def assigned_key(raw, maximum):
    if raw in ("", "."):
        return None
    if not re.fullmatch(r"[0-9]{1,2}", raw) or int(raw) > maximum:
        raise ValueError("Invalid quick key assignment in the location profile.")
    return int(raw)


def band_arguments(kind, site):
    values = site["band"]
    needs_band = kind == "P25S" or (kind == "MOT" and site["settings"][15] == "CUSTOM")
    if not needs_band:
        if values != []:
            raise ValueError("Unexpected band plan in the location profile.")
        return []
    command, count, keys = BAND_PLANS[kind]
    bounded_list(values, count, "band plan")
    if len(values) != count:
        raise ValueError("Incomplete band plan in the location profile.")
    args = []
    for row in values:
        exact_fields(row, keys, "band plan row")
        if any(type(value) not in (int, str) or
               not re.fullmatch(r"-?[0-9]{1,5}(?:\.[0-9]{1,8})?", str(value)) for value in row.values()):
            raise ValueError("Invalid band plan value in the location profile.")
        if all(float(value) == 0 for value in row.values()):
            args.extend([""] * len(keys))
        else:
            args.extend(encode_band_row(row, command, keys)[0])
    return args


def validate_rows(rows, kind):
    for row in bounded_list(rows, 25000, "entries in a group or site"):
        if kind.endswith("frequency"):
            fields = wire_fields(row, 8, "frequency", (3, 6))
            if fields[2] not in ("0", "1"):
                raise ValueError("Invalid frequency lockout in the location profile.")
            if kind in ("dmr_frequency", "edacs_frequency", "ltr_frequency"):
                lcn_min, lcn_max = {"dmr_frequency": (0, 4094), "edacs_frequency": (1, 30),
                                    "ltr_frequency": (1, 20)}[kind]
                if not re.fullmatch(r"[0-9]{1,4}", fields[1]) or not lcn_min <= int(fields[1]) <= lcn_max:
                    raise ValueError("Invalid frequency LCN in the location profile.")
            if kind == "dmr_frequency" and fields[7] not in {"SRCH", RAW_COLOR_SENTINEL, *(str(i) for i in range(16))}:
                raise ValueError("Invalid DMR color code in the location profile.")
            code = fields[0]
        elif kind == "channel":
            fields = wire_fields(row, 17, "channel")
            name(fields[0])
            if fields[2] not in MODES or fields[11] not in AUDIO.values():
                raise ValueError("Invalid conventional channel modulation or audio type.")
            code = fields[1]
        else:
            bounded_list(row, 13, "talkgroup")
            if len(row) not in (12, 13):
                raise ValueError("Incomplete talkgroup in the location profile.")
            fields = wire_fields(row, len(row), "talkgroup")
            name(fields[0])
            if not ID.fullmatch(fields[1]):
                raise ValueError("Invalid talkgroup ID in the location profile.")
            continue
        if not re.fullmatch(r"[0-9]{8}", code):
            raise ValueError("Invalid frequency in the location profile.")
        frequency(display_mhz(code))


def validate_profile(profile):
    if (not isinstance(profile, dict) or profile.get("format") != FORMAT
            or type(profile.get("version")) is not int or profile["version"] != 1):
        raise ValueError("Choose a JSON file saved with Download location profile.")
    exact_fields(profile, ("format", "version", "model", "firmware", "exported_utc", "quick_keys",
                           "systems", "checksum"), "file")
    if profile["model"] not in SUPPORTED_MODELS:
        raise ValueError("The profile is for an unsupported scanner model.")
    payload = {key: value for key, value in profile.items() if key != "checksum"}
    if profile["checksum"] != content_signature(payload):
        raise ValueError("The location profile changed or is damaged. Choose an intact profile file.")
    counts = Counter()
    assigned = set()
    for system in bounded_list(profile["systems"], 500, "systems"):
        exact_fields(system, ("type", "settings", "trunk", "containers", "group_keys", "search_lockouts"), "system")
        kind = system["type"]
        if not isinstance(kind, str) or kind not in CONTAINERS:
            raise ValueError("Unsupported system type in the location profile.")
        fields = wire_fields(system["settings"], len(SIN_POSITIONS), "system",
                             [i for i, p in enumerate(SIN_POSITIONS)
                              if p is None or (p == 17 and profile["model"] == "BCD325P2")])
        name(fields[0])
        key = assigned_key(fields[1], 99)
        if key is not None:
            assigned.add(key)
        if kind in ("CNV", "EDS"):
            if system["trunk"] != [] or system["search_lockouts"] != []:
                raise ValueError("Unexpected trunk settings in the location profile.")
        else:
            wire_fields(system["trunk"], len(TRN_POSITIONS), "trunk",
                        [i for i, position in enumerate(TRN_POSITIONS) if position is None])
            lockouts = bounded_list(system["search_lockouts"], 500, "search ID lockouts")
            if any(not isinstance(entry, str) or not ID.fullmatch(entry) for entry in lockouts):
                raise ValueError("Invalid search ID lockout in the location profile.")
        exact_fields(system["containers"], PROFILE_CONTAINERS[kind], "system groups and sites")
        group_assignments = set()
        for section, items in system["containers"].items():
            sites = section == "sites"
            limit = 1 if kind == "EDS" else 256 if sites else 20
            bounded_list(items, limit, section)
            if kind == "EDS" and len(items) != 1:
                raise ValueError("An EDACS SCAT profile must have its built-in site.")
            row_kind = PROFILE_CONTAINERS[kind][section][1]
            num_rows = 0
            for item in items:
                exact_fields(item, ("settings", "rows", "band") if sites else ("settings", "rows"), section)
                settings = wire_fields(item["settings"], 19 if sites else 7, section,
                                       (7, 8, 14, 18) if sites else ())
                if kind != "EDS":
                    name(settings[0])
                key = assigned_key(settings[1], 99 if sites else 9)
                if key is not None:
                    (assigned if sites else group_assignments).add(key if sites else str(key))
                if sites:
                    band_arguments(kind, item)
                validate_rows(item["rows"], row_kind)
                num_rows += len(item["rows"])
            if num_rows > (500 if section == "talkgroups" else 1000):
                raise ValueError(f"A system exceeds its capacity for {section}.")
            counts[section] += len(items) if sites else num_rows
            if sites:
                counts["frequencies"] += num_rows
        quick_key_states(system["group_keys"], group_assignments, "Group quick key")
        counts["systems"] += 1
    pages = bounded_list(profile["quick_keys"], 10, "system and site quick key pages")
    if len(pages) != 10:
        raise ValueError("Incomplete system and site quick key states.")
    for page, states in enumerate(pages):
        quick_key_states(states, {str(key % 10) for key in assigned if key // 10 == page}, "System and site quick key")
    if counts["sites"] > 1000 or sum(counts[key] for key in ("frequencies", "channels", "talkgroups")) > 25000:
        raise ValueError("The profile exceeds the scanner's total memory capacity.")
    return {key: counts[key] for key in ("systems", "sites", "frequencies", "channels", "talkgroups")}


def compare_fields(command, index, expected, actual):
    if len(expected) != len(actual) or any(value and value != saved for value, saved in zip(expected, actual)):
        raise ScannerError(f"{command}: record {index} did not confirm its saved settings.")


def write_dmr_frequency(radio, index, system, site, fields):
    code, lcn, lockout, _, _, _, _, color = fields
    if color == "SRCH":
        candidates = (color,)
    elif color == RAW_COLOR_SENTINEL:
        candidates = (color, "10FF", "SRCH")
    else:
        encoded = 0x1000 + int(color)
        candidates = (color, f"{encoded:X}", str(encoded))

    owner = [str(system), str(site)]
    frequency_args = (code, lcn)
    for candidate in candidates:
        try:
            radio.set("TFQ", index, *frequency_args, "", "", "", "", "", candidate)
        except Rejected as error:
            detail = str(error)
            continue
        reply = radio.ask("TFQ", index, minimum=11)
        if reply[5:7] != owner:
            raise ScannerError(f"TFQ: frequency {index} belongs to a different system or site.")
        if reply[0] != code or not reply[1].isdigit() or int(reply[1]) != int(lcn):
            raise ScannerError(f"TFQ: frequency or LCN did not confirm at memory index {index}.")
        frequency_args = ("", "")
        try:
            actual = row_from_reply(index, reply, preserve_raw_color=True)["color"]
        except ScannerError as error:
            detail = str(error)
        else:
            if str(actual) == color:
                break
            detail = f"scanner reported {actual}"
    else:
        raise ScannerError(f"TFQ: color {color} did not confirm at memory index {index} ({detail}).")
    if reply[2] != lockout:
        radio.set("TFQ", index, "", "", lockout, "", "", "", "", "")
        reply = radio.ask("TFQ", index, minimum=11)
        if reply[5:7] != owner:
            raise ScannerError(f"TFQ: frequency {index} belongs to a different system or site.")
    compare_fields("TFQ", index, fields, frequency_fields("dmr_frequency", index, reply))


def preflight_dmr(radio, incoming, roster):
    samples = {}
    for system in incoming:
        kind = system["type"]
        if kind not in ("DMR", "TRBO"):
            continue
        rows = samples.setdefault(kind, {})
        for site in system["containers"]["sites"]:
            for row in site["rows"]:
                rows.setdefault(row[7], row)
    for kind, rows in samples.items():
        probe = radio.allocate("CSY", kind, 0)
        if int(probe) in {index for index, _ in roster}:
            raise ScannerError("CSY returned an index already occupied by a saved system.")
        try:
            if rows:
                for row in rows.values():
                    site = radio.allocate("AST", probe, "")
                    radio.set("SIF", site, "DMR write check", ".", "", "1", *[""] * 15)
                    index = radio.allocate("ACC", site)
                    write_dmr_frequency(radio, index, probe, site, row)
        finally:
            if radio.synchronized:
                radio.set("DSY", probe)
    if samples and [(index, row[:2]) for index, row in radio.systems()] != [
            (index, row[:2]) for index, row in roster]:
        raise ScannerError("The scanner system list did not match after the DMR check.")


def write_system(radio, system):
    kind = system["type"]
    index = radio.allocate("CSY", kind, 0)
    settings = system["settings"]
    radio.set("SIN", index, *settings)
    record = radio.ask("SIN", index, minimum=27)
    if record[0] != kind or record[26] != "0":
        raise ScannerError(f"SIN: the scanner did not confirm the type for {settings[0]}.")
    compare_fields("SIN", index, settings, system_fields(radio, record))
    if system["trunk"]:
        radio.set("TRN", index, *system["trunk"])
        compare_fields("TRN", index, system["trunk"],
                       project(radio.ask("TRN", index, minimum=TRN_FIELD_COUNT), TRN_POSITIONS))
    for section, items in system["containers"].items():
        command, row_kind = PROFILE_CONTAINERS[kind][section]
        for item in items:
            values = item["settings"]
            if kind == "EDS":
                head, tail = record[13:15]
                if head != tail or not re.fullmatch(r"[1-9][0-9]*", head):
                    raise ScannerError("The scanner did not report the EDACS SCAT built-in site.")
                key = head
            elif command == "SIF":
                key = radio.allocate("AST", index, "")
            else:
                key = radio.allocate("AGC" if section == "channels" else "AGT", index)
            radio.set(command, key, *values)
            if command == "SIF":
                reply = radio.ask("SIF", key, minimum=25)
                actual, owner = site_copy_fields(reply), reply[12]
            else:
                reply = radio.ask("GIN", key, minimum=14)
                actual, owner = project(reply, GIN_POSITIONS), reply[6]
            if owner != str(index):
                raise ScannerError(f"{command}: record {key} belongs to a different system.")
            compare_fields(command, key, values, actual)
            if command == "SIF":
                args = band_arguments(kind, item)
                if any(value != "" for value in args):
                    band_command, count, keys = BAND_PLANS[kind]
                    radio.set(band_command, key, *args)
                    if band_rows(radio, band_command, key, count, keys) != item["band"]:
                        raise ScannerError(f"{band_command}: site {key} did not confirm its band plan.")
            row_command, allocate, _, minimum, parent, group = ROWS[row_kind]
            for row in item["rows"]:
                row_index = radio.allocate(allocate, key)
                if row_kind == "dmr_frequency":
                    try:
                        write_dmr_frequency(radio, row_index, index, key, row)
                    except (ScannerError, OSError) as error:
                        if radio.synchronized:
                            try:
                                radio.set("DCH", row_index)
                            except (ScannerError, OSError) as cleanup_error:
                                raise ScannerError(f"{error} Could not remove the new frequency: "
                                                   f"{cleanup_error}") from error
                        raise
                    continue
                radio.set(row_command, row_index, *row)
                reply = radio.ask(row_command, row_index, minimum=minimum)
                if reply[parent] != str(index) or reply[group] != str(key):
                    raise ScannerError(f"{row_command}: record {row_index} belongs to a different system or group.")
                compare_fields(row_command, row_index, row, row_fields(radio, row_kind, row_index, reply))
    for entry in system["search_lockouts"]:
        radio.set("LOI", index, entry)
    if system["search_lockouts"] and search_lockouts(radio, index) != sorted(system["search_lockouts"]):
        raise ScannerError(f"SLI: system {index} did not confirm its search ID lockouts.")
    states = system["group_keys"]
    if kind != "EDS" and group_keys(radio, index) != states:
        radio.set("QGL", index, states)
        if group_keys(radio, index) != states:
            raise ScannerError(f"QGL: system {index} did not confirm its group quick keys.")
    return int(index)


def save_backup(profile):
    BACKUP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=BACKUP_DIR,
                            prefix=f"{profile['model'].lower()}-before-{stamp}-",
                            suffix=".json", delete=False) as backup:
        json.dump(profile, backup, ensure_ascii=True, separators=(",", ":"))
        backup.flush()
        os.fsync(backup.fileno())
    if hasattr(os, "O_DIRECTORY"):
        directory = os.open(BACKUP_DIR, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    return backup.name


def replacement(radio, firmware, profile, confirmed=None):
    counts = validate_profile(profile)
    if profile["model"] != radio.model:
        raise ValueError(f"This file is for {profile['model']}. The connected scanner is {radio.model}.")
    roster = radio.systems()
    check_roster(roster)
    plan = {
        "signature": content_signature([profile["checksum"], radio.model, firmware, roster]),
        "model": radio.model,
        "current": [{"name": record[1].strip(), "type": SYSTEMS[record[0]], "index": index}
                    for index, record in roster],
        "incoming": [{"name": system["settings"][0], "type": SYSTEMS[system["type"]]}
                     for system in profile["systems"]],
        "counts": counts,
    }
    if confirmed is None:
        return plan
    if not isinstance(confirmed, str) or confirmed != plan["signature"]:
        raise ScannerError("The profile or scanner system list changed. Preview the replacement again.")
    backup = save_backup(capture(radio, firmware, roster))
    try:
        preflight_dmr(radio, profile["systems"], roster)
    except (ScannerError, OSError) as error:
        raise ScannerError(f"Stopped before removing original systems during the DMR write check. "
                           f"Recovery profile: {backup}. {error}") from error
    written = 0
    try:
        for index, _ in roster:
            radio.set("DSY", index)
        if radio.systems():
            raise ScannerError("The scanner still lists systems after deletion.")
        expected = {}
        for system in profile["systems"]:
            index = write_system(radio, system)
            expected[index] = (system["type"], system["settings"][0])
            written += 1
        if {index: (record[0], record[1].strip()) for index, record in radio.systems()} != expected:
            raise ScannerError("The scanner system list did not match the imported profile.")
    except (ScannerError, OSError, ValueError) as error:
        raise ScannerError(f"Replacement stopped after verifying {written} of {counts['systems']} new systems. "
                           f"Scanner memory may be incomplete. The recovery profile is on the host at {backup}. "
                           f"{error}") from error
    return {"counts": counts, "backup": backup}


def profile_system_keys(system):
    settings = system["settings"]
    sites = system["containers"].get("sites", [])
    assignments = sorted((site["settings"][0], str(assigned_key(site["settings"][1], 99)))
                         for site in sites)
    return system["type"], settings[0], assigned_key(settings[1], 99), tuple(assignments)


def scanner_system_keys(radio, index, record):
    kind, label, key = record[:3]
    assignments = []
    if "sites" in PROFILE_CONTAINERS[kind]:
        for _, site in radio.chain("SIF", *record[13:15], 11, 15):
            if site[12] != str(index):
                raise ScannerError("A site does not belong to its listed system.")
            assignments.append((site[1].strip(), str(assigned_key(site[2].strip(), 99))))
    return kind, label.strip(), assigned_key(key.strip(), 99), tuple(sorted(assignments))


def key_states(pages):
    return {key: page[(key - 1) % 10] for number, page in enumerate(pages)
            for key in range(number * 10, number * 10 + 10)}


def apply_quick_key_states(radio, profile):
    """Apply enabled flags to matching saved assignments without recreating systems."""
    if profile["model"] != radio.model:
        raise ValueError(f"This file is for {profile['model']}. The connected scanner is {radio.model}.")
    roster = radio.systems()
    check_roster(roster)
    expected = Counter(profile_system_keys(system) for system in profile["systems"])
    current = Counter(scanner_system_keys(radio, index, record) for index, record in roster)
    if current != expected:
        raise ScannerError("The saved systems, sites, or quick key assignments differ from this profile. "
                           "Quick key states were not changed.")
    desired = {key: value for key, value in key_states(profile["quick_keys"]).items() if value != "0"}
    pages = radio.read_site_quick_key_pages()
    before = key_states(pages)
    changes = {key: state for key, state in desired.items() if before[key] not in ("0", state)}
    if changes:
        edited = [list(page) for page in pages]
        for key, state in changes.items():
            edited[key // 10][(key - 1) % 10] = state
        radio.set("QSL", *("".join(page) for page in edited))
        current = key_states(radio.read_site_quick_key_pages())
        for key, state in changes.items():
            if current[key] not in ("0", state):
                # Use the same one-key path as the live scanner control.
                try:
                    radio.site_quick_key(key, state == "1")
                except ScannerError:
                    if not radio.synchronized:
                        raise
        current = key_states(radio.read_site_quick_key_pages())
    else:
        current = before
    return {
        "enabled": [key for key, state in desired.items() if state == current[key] == "1"],
        "disabled": [key for key, state in desired.items() if state == current[key] == "2"],
        "unconfirmed": [{"key": key, "enabled": state == "1", "unassigned": current[key] == "0"}
                        for key, state in desired.items() if current[key] != state],
    }
