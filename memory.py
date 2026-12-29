"""Browse and modify selected scanner memory records."""
from decimal import Decimal
from hashlib import sha256
from collections import Counter
import json
import re

from dmr import row_from_reply, write_dmr_frequency
from scanner import (AUDIO, CHANNEL_SETTINGS, MODES, TALKGROUP_SETTINGS, Rejected, ScannerError, apply_channel_options,
                     display_mhz, frequency, name, read_channel_options, validate_channel_options)
from trunk import (NAC, SITE_SET_FIELDS, TRN_FIELD_COUNT, TRN_GROUP_BOUNDS, TRN_ID_FORMAT, TRN_NAC, TRN_PRIORITY,
                   entries, fields, frequency_entry, integer, p25_nac, set_trunk_options, site_decimal, trunk_id, wire_coordinate)

SYSTEMS = {
    "CNV": "Conventional", "P25S": "P25 Standard", "TRBO": "MotoTRBO DMR",
    "MOT": "Motorola", "EDC": "EDACS", "EDS": "EDACS SCAT", "LTR": "LTR",
    "P25F": "P25 One Frequency", "DMR": "DMR One Frequency",
}
CONTAINERS = {
    "CNV": {"channels": ("GIN", "channel")},
    "P25S": {"sites": ("SIF", "frequency"), "talkgroups": ("GIN", "talkgroup")},
    "TRBO": {"sites": ("SIF", "dmr_frequency"), "talkgroups": ("GIN", "dmr_talkgroup")},
    "MOT": {"sites": ("SIF", "frequency"), "talkgroups": ("GIN", "talkgroup")},
    "EDC": {"sites": ("SIF", "edacs_frequency"), "talkgroups": ("GIN", "other_talkgroup")},
    "EDS": {"sites": ("SIF", "scat_frequency")},
    "LTR": {"sites": ("SIF", "ltr_frequency"), "talkgroups": ("GIN", "other_talkgroup")},
    "P25F": {"sites": ("SIF", "frequency"), "talkgroups": ("GIN", "talkgroup")},
    "DMR": {"sites": ("SIF", "dmr_frequency"), "talkgroups": ("GIN", "other_talkgroup")},
}
ROWS = {
    "channel": ("CIN", "ACC", 11, 16, 12, 13),
    "frequency": ("TFQ", "ACC", 4, 7, 5, 6),
    "dmr_frequency": ("TFQ", "ACC", 4, 11, 5, 6),
    "talkgroup": ("TIN", "ACT", 7, 10, 8, 9),
    "dmr_talkgroup": ("TIN", "ACT", 7, 10, 8, 9),
    "other_talkgroup": ("TIN", "ACT", 7, 10, 8, 9),
    "edacs_frequency": ("TFQ", "ACC", 4, 7, 5, 6),
    "ltr_frequency": ("TFQ", "ACC", 4, 7, 5, 6),
    "scat_frequency": ("TFQ", "ACC", 4, 10, 5, 6),
}
KINDS = {"channel": "channel", "frequency": "site frequency", "dmr_frequency": "DMR frequency",
         "talkgroup": "talkgroup", "dmr_talkgroup": "DMR talkgroup", "other_talkgroup": "talkgroup",
         "edacs_frequency": "site frequency", "ltr_frequency": "site frequency", "scat_frequency": "SCAT frequency"}
AUDIO_FROM_WIRE = {value: key for key, value in AUDIO.items()}
CHANNEL_OPTION_FIELDS = set(CHANNEL_SETTINGS) - {"locked", "priority"}


def memory_index(value):
    return integer(value, "Memory index", 1, 65535)


def selector(data):
    fields(data, "Selection", ("system",), ("section", "container", "row"))
    selected = {"system": memory_index(data["system"])}
    if "section" in data:
        section = data["section"]
        if section not in ("sites", "talkgroups", "channels"):
            raise ValueError("Choose sites, talkgroup groups, or channel groups")
        selected["section"] = section
    for key in ("container", "row"):
        if key in data:
            selected[key] = memory_index(data[key])
    if ("container" in selected and "section" not in selected
            or "row" in selected and "container" not in selected):
        raise ValueError("Select the parent group or site first")
    return selected


def get_systems(radio):
    return [(index, data) for index, data in radio.systems() if data[0] in SYSTEMS]


def system_summary(key, record):
    return {"index": key, "type": record[0], "type_name": SYSTEMS.get(record[0], "Unrecognized type"), "name": record[1],
            "quick_key": record[2],
            "protected": record[0] not in SYSTEMS or len(record) < 27 or record[26].strip() != "0"}


def get_system(radio, key, *, include_unsupported=False):
    for index, data in radio.systems():
        if index == key and (include_unsupported or data[0] in SYSTEMS):
            return data
    raise ScannerError("That system is no longer available. Read systems again.")


def containers(radio, system, record, section):
    details = CONTAINERS[record[0]].get(section)
    if not details:
        raise ValueError("This system does not have that group or site type")
    command, kind = details
    bounds = record[13:15]
    if section == "talkgroups":
        bounds = radio.ask("TRN", system, minimum=TRN_FIELD_COUNT)[TRN_GROUP_BOUNDS]
    forward, owner, minimum = (11, 12, 15) if command == "SIF" else (5, 6, 9)
    for index, data in radio.chain(command, *bounds, forward, minimum):
        if data[owner] != str(system):
            raise ScannerError("A group or site has a different parent. Read systems again.")
        yield index, data, kind


def get_rows(radio, system, container, data, kind):
    command, _, forward, minimum, parent, group = ROWS[kind]
    bounds = data[13:15] if kind.endswith("frequency") else data[7:9]
    for key, row in radio.chain(command, *bounds, forward, minimum):
        if row[parent] != str(system) or row[group] != str(container):
            raise ScannerError("A frequency, channel, or talkgroup has a different parent. Reload the selection.")
        yield key, row


def get_item(items, key, description):
    for item in items:
        if item[0] == key:
            return item
    raise ScannerError(f"That {description} is no longer in the selected list. Reload the selection.")


def stored_frequency(code):
    return display_mhz(code) if re.fullmatch(r"[0-9]{8}", code) else None


def row_summary(key, data, kind, *, hex_ids=False, system_type=None):
    if kind == "dmr_frequency":
        return dict(row_from_reply(key, data), locked=data[2] == "1")
    if kind.endswith("frequency"):
        result = {"index": key, "mhz": stored_frequency(data[0]), "locked": data[2] == "1"}
        if kind in ("edacs_frequency", "ltr_frequency") and data[1].isdigit():
            result["lcn"] = int(data[1])
        if kind == "scat_frequency":
            if re.fullmatch(r"[+-]?[0-3]", data[9]):
                result["volume_offset"] = int(data[9])
            if data[8].strip().upper() == "NONE" or re.fullmatch(r"[0-9]{1,3}", data[8].strip()):
                result["number_tag"] = data[8].strip().lower()
        if len(data) > 7 and data[7] in ("0", "1") and kind != "dmr_frequency":
            result["recording"] = data[7] == "1"
        return result
    if kind == "channel":
        return {"index": key, "name": data[0].strip(), "mhz": stored_frequency(data[1]),
                "modulation": data[2], "audio": AUDIO_FROM_WIRE.get(data[15]),
                "locked": data[5] == "1", "priority": data[6] == "1", **read_channel_options(data),
                **({"recording": data[14] == "1"} if data[14] in ("0", "1") else {})}
    wire_id = data[1].strip()
    valid_id = re.fullmatch(r"[0-9A-Fa-f]{1,4}" if hex_ids else r"[0-9]+", wire_id)
    talkgroup = int(wire_id, 16 if hex_ids else 10) if valid_id else None
    if system_type == "LTR":
        talkgroup = wire_id
    if system_type == "EDC" and (afs := re.fullmatch(r"([0-9]{1,2})-([0-7]{3})", wire_id)):
        talkgroup = int(afs[1]) * 128 + int(afs[2], 8)
    result = {"index": key, "name": data[0].strip(), "id": talkgroup, "wire_id": wire_id,
              "locked": data[2] == "1", "priority": data[3] == "1"}
    if kind.endswith("talkgroup"):
        if system_type in (None, "MOT") and len(data) > 11 and data[11] in AUDIO_FROM_WIRE:
            result["audio"] = AUDIO_FROM_WIRE[data[11]]
        result.update(read_channel_options(data, TALKGROUP_SETTINGS))
        if len(data) > 10 and data[10] in ("0", "1"):
            result["recording"] = data[10] == "1"
        if len(data) > 16 and data[16] in ("ANY", "1", "2"):
            result["tdma_slot"] = data[16]
    return result


def is_hex(radio, selected, kind):
    return kind == "talkgroup" and radio.ask("TRN", selected["system"], minimum=TRN_FIELD_COUNT)[24] == "1"


# Reply positions and SET argument counts (excluding the memory index).
LOCATION_FIELDS = {"latitude": 90, "longitude": 180, "range": 125, "gps_enabled": None}
DETAIL_FIELDS = {
    "SIN": (21, {"name": (1, None), "quick_key": (2, 99), "hold_seconds": (3, 255),
                 "locked": (4, None), "delay_seconds": (5, None), "startup_key": (16, 9),
                 "system_recording": (17, None), "number_tag": (22, 999),
                 "analog_agc": (23, None), "digital_agc": (24, None), "digital_wait_ms": (25, None)}),
    "SIF": (SITE_SET_FIELDS, {
        "name": (1, None), "quick_key": (2, 99), "locked": (4, None), "attenuation": (6, None),
        "modulation": (5, None), "hold_seconds": (3, 255), "startup_key": (16, 9),
        **{field: (position, maximum) for position, (field, maximum) in enumerate(LOCATION_FIELDS.items(), 17)},
        "motorola_band": (22, None), "edacs_type": (23, None), "digital_wait_ms": (24, None),
    }),
    "GIN": (7, {"name": (1, None), "quick_key": (2, 9), "locked": (3, None),
                **{field: (position, maximum) for position, (field, maximum) in enumerate(LOCATION_FIELDS.items(), 10)}}),
    "TRN": (25, {"id_mode": (0, None), "status_bit": (1, None), "end_code": (2, None),
                 "edacs_id_format": (3, None), "emergency_tone": (6, None), "emergency_level": (7, None),
                 "fleet_map": (8, None), "custom_fleet_map": (9, None), "trunk_id_format": (24, None),
                 "emergency_color": (25, None), "emergency_pattern": (26, None),
                 "p25_nac": (TRN_NAC, None), "dmr_color": (TRN_NAC, None),
                 "priority_id_scan": (TRN_PRIORITY, None)}),
}

# Read replies include list links that the write commands omit.
DETAIL_WRITE_POSITIONS = {
    "SIN": {"startup_key": 10, "system_recording": 11, "number_tag": 17,
            "analog_agc": 18, "digital_agc": 19, "digital_wait_ms": 20},
    "SIF": {"startup_key": 9, "latitude": 10, "longitude": 11, "range": 12, "gps_enabled": 13,
            "motorola_band": 15, "edacs_type": 16, "digital_wait_ms": 17},
    "GIN": {"latitude": 3, "longitude": 4, "range": 5, "gps_enabled": 6},
    # NAC and priority use the offsets verified by existing scanner writes.
    "TRN": {"trunk_id_format": 20, "emergency_color": 21, "emergency_pattern": 22,
            "p25_nac": 23, "dmr_color": 23, "priority_id_scan": 24},
}
COORDINATES = {"latitude": (2, "NS"), "longitude": (3, "EW")}
DETAIL_CHOICES = {
    "modulation": ("AUTO", "FM", "NFM"),
    "motorola_band": ("STD", "SPL", "CUSTOM"),
    "edacs_type": ("WIDE", "NARROW"),
    "delay_seconds": ("-10", "-5", "-2", "0", "1", "2", "5", "10", "30"),
    "digital_wait_ms": tuple(str(value) for value in range(0, 1001, 100)),
    "system_recording": ("0", "1", "2"),
    "end_code": ("0", "1", "2"), "edacs_id_format": ("0", "1"), "trunk_id_format": ("0", "1"),
    "emergency_tone": tuple(map(str, range(10))),
    "emergency_level": (*map(str, range(16)), "255"),
    "emergency_color": ("OFF", "BLUE", "RED", "MAGENTA", "GREEN", "CYAN", "YELLOW", "WHITE"),
    "emergency_pattern": ("0", "1", "2"),
    "fleet_map": tuple(map(str, range(17))),
}
DETAIL_FLAGS = {"locked", "attenuation", "gps_enabled", "priority_id_scan", "analog_agc", "digital_agc", "status_bit"}


def read_coordinate(raw, field, maximum):
    digits, directions = COORDINATES[field]
    match = re.fullmatch(rf"([0-9]{{{digits}}})([0-5][0-9])([0-5][0-9][0-9]{{2}})([{directions}])", raw)
    if match is None:
        return None
    degrees, minutes, seconds, direction = match.groups()
    units = int(degrees) * 360000 + int(minutes) * 6000 + int(seconds)
    if units > maximum * 360000:
        return None
    value = Decimal(units) / 360000
    if units and direction == directions[1]:
        value = -value
    return format(value, ".8f").rstrip("0").rstrip(".")

def read_details(command, record):
    result = {}
    for field, (position, maximum) in DETAIL_FIELDS[command][1].items():
        if position >= len(record):
            continue
        raw = record[position].strip()
        if field == "name":
            if raw:
                result[field] = raw
        elif field == "number_tag":
            if raw.upper() == "NONE":
                result[field] = "none"
            elif re.fullmatch(r"[0-9]{1,3}", raw):
                result[field] = str(int(raw))
        elif field == "custom_fleet_map":
            if re.fullmatch(r"[0-9A-E]{8}", raw):
                result[field] = raw
        elif field == "dmr_color":
            if re.fullmatch(r"(?:100[0-9A-F]|SRCH)", raw):
                result[field] = raw
        elif field in ("quick_key", "startup_key"):
            if raw == ".":
                result[field] = "none"
            elif re.fullmatch(r"[0-9]{1,2}", raw) and int(raw) <= maximum:
                result[field] = str(int(raw))
        elif field in COORDINATES:
            value = read_coordinate(raw, field, maximum)
            if value is not None:
                result[field] = value
        elif field in ("hold_seconds", "range"):
            if re.fullmatch(r"[0-9]{1,3}", raw):
                number = int(raw)
                if field == "hold_seconds" and number <= maximum:
                    result[field] = number
                elif field == "range" and 1 <= number <= maximum * 2:
                    result[field] = number / 2
        elif field in DETAIL_CHOICES:
            if raw in DETAIL_CHOICES[field]:
                result[field] = raw
        elif field == "p25_nac":
            raw = raw.upper()
            if NAC.fullmatch(raw):
                result[field] = raw if raw == "SRCH" else raw.zfill(3)
        elif (field in DETAIL_FLAGS or field == "id_mode") and raw in ("0", "1"):
            result[field] = ("ID Search" if raw == "1" else "ID Scan") if field == "id_mode" else raw == "1"
    return result


def available_details(command, current, system_type):
    result = read_details(command, current)
    if command == "TRN":
        if system_type != "P25F":
            result.pop("p25_nac", None)
        if system_type != "DMR":
            result.pop("dmr_color", None)
        if system_type not in ("P25S", "MOT"):
            result.pop("priority_id_scan", None)
    if command == "SIF" and system_type == "EDS":
        result.pop("name", None)
    if "gps_enabled" in result:
        for field in LOCATION_FIELDS:
            result.setdefault(field, None)
    return result


def details_target(radio, selected, system_record, *, system_only=False):
    system = selected["system"]
    if "container" in selected:
        key, record, _ = get_item(containers(radio, system, system_record, selected["section"]),
                                  selected["container"], "group or site")
        command = CONTAINERS[system_record[0]][selected["section"]][0]
        return command, key, record
    if system_only or system_record[0] in ("CNV", "EDS"):
        return "SIN", system, system_record
    return "TRN", system, radio.ask("TRN", system, minimum=TRN_FIELD_COUNT)


def checked_key(value, field, maximum):
    if value == "none":
        return value
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,2}", value) or int(value) > maximum:
        raise ValueError(f"Choose a {field.replace('_', ' ')} from 0 to {maximum} or None")
    return str(int(value))


def prepare_details(radio, selected, record, values, *, system_only=False, allow_unchanged=False):
    if "row" in selected or (system_only and set(selected) != {"system"}):
        raise ValueError("Choose a saved system, site, or group")
    command, key, current = details_target(radio, selected, record, system_only=system_only)
    before = available_details(command, current, record[0])
    fields(values, "Settings", (), before)
    after = {}
    for field, value in values.items():
        maximum = DETAIL_FIELDS[command][1][field][1]
        if field in ("quick_key", "startup_key"):
            value = checked_key(value, field, maximum)
        elif field == "name":
            value = checked_name(value)
        elif field == "number_tag":
            if value != "none":
                value = validate_channel_options({"number_tag": value}, "all")["number_tag"]
        elif field == "custom_fleet_map":
            if not isinstance(value, str) or not re.fullmatch(r"[0-9A-Ea-e]{8}", value):
                raise ValueError("Enter eight Motorola fleet map codes from 0 to E")
            value = value.upper()
        elif field == "dmr_color":
            if not isinstance(value, str) or not re.fullmatch(r"(?:100[0-9A-F]|SRCH)", value):
                raise ValueError("Choose a DMR color code or Search")
        elif field in DETAIL_FLAGS:
            value = checked_boolean(value)
        elif field in COORDINATES:
            decimal = site_decimal(value, field, maximum)
            value = read_coordinate(wire_coordinate(decimal, *COORDINATES[field]), field, maximum)
        elif field == "hold_seconds":
            value = integer(value, "Hold time", 0, maximum)
        elif field == "range":
            distance = site_decimal(str(value), "range", maximum)
            if distance < Decimal("0.5") or distance % Decimal("0.5"):
                raise ValueError("Site range must be 0.5 to 125 in steps of 0.5")
            value = float(distance)
        elif field in DETAIL_CHOICES:
            if value not in DETAIL_CHOICES[field]:
                raise ValueError(f"Choose a supported {field.replace('_', ' ')}")
        elif field == "p25_nac":
            value = p25_nac(value)
        elif value not in ("ID Scan", "ID Search"):
            raise ValueError("Choose ID Scan or ID Search")
        if value != before[field]:
            after[field] = value
    location = {**before, **after}
    if after.keys() & LOCATION_FIELDS.keys() and (
            location.get("gps_enabled") or after.keys() & {"latitude", "longitude", "range"}):
        if any(location.get(field) is None for field in ("latitude", "longitude", "range")):
            raise ValueError("Enter latitude, longitude, and range together")
    if not after:
        if allow_unchanged:
            return None
        raise ValueError("Change at least one setting")
    return {"action": "save-details", "command": command, "index": key, "system": record[1],
            "title": current[1] if "container" in selected else record[1],
            "before": {field: before[field] for field in after}, "after": after,
            "signature": content_signature([selected, record[:2], current])}


def prepare_system_edit(radio, selected, record, values):
    system_fields = DETAIL_FIELDS["SIN"][1]
    trunk_fields = DETAIL_FIELDS["TRN"][1] if record[0] not in ("CNV", "EDS") else {}
    fields(values, "System settings", (), set(system_fields) | set(trunk_fields))
    writes = []
    for allowed, system_only in ((system_fields, True), (trunk_fields, False)):
        requested = {key: value for key, value in values.items() if key in allowed}
        if requested:
            plan = prepare_details(radio, selected, record, requested,
                                   system_only=system_only, allow_unchanged=True)
            if plan:
                writes.append(plan)
    if not writes:
        raise ValueError("Change at least one setting")
    return {"action": "edit-system", "title": record[1], "index": selected["system"],
            "before": {key: value for plan in writes for key, value in plan["before"].items()},
            "after": {key: value for plan in writes for key, value in plan["after"].items()},
            "writes": writes}


def save_details(radio, plan):
    command, key = plan["command"], plan["index"]
    count, positions = DETAIL_FIELDS[command]
    args = [""] * count
    if command == "SIF":
        # Use the site SET layout that the scanner already accepts during imports.
        site = radio.ask("SIF", key, minimum=17)
        args[:7] = site[1:8]
        args[9] = site[16]
    for field, value in plan["after"].items():
        position = DETAIL_WRITE_POSITIONS[command].get(field, positions[field][0] - (command != "TRN"))
        if field in ("quick_key", "startup_key"):
            args[position] = "." if value == "none" else value
        elif field in COORDINATES:
            args[position] = wire_coordinate(value, *COORDINATES[field])
        elif field == "range":
            args[position] = int(value * 2)
        elif field == "number_tag":
            args[position] = "NONE" if value == "none" else value
        elif field in ("name", "custom_fleet_map", "p25_nac", "dmr_color"):
            args[position] = value
        elif field in DETAIL_CHOICES:
            args[position] = value
        elif field == "id_mode":
            args[position] = int(value == "ID Search")
        else:
            args[position] = int(value)
    try:
        radio.set(command, key, *args)
    except Rejected as error:
        if command == "SIF":
            raise ScannerError(f"Scanner declined the settings write for site {key}. "
                               f"Reload the site to confirm its values. ({error})") from error
        raise
    minimum = max(positions[field][0] for field in plan["after"]) + 1
    actual = read_details(command, radio.ask(command, key, minimum=minimum))
    mismatches = [field.replace("_", " ") for field, value in plan["after"].items()
                  if actual.get(field) != value]
    if mismatches:
        raise ScannerError("The scanner did not confirm these settings: "
                           + ", ".join(mismatches) + ". Reload the selection.")


def read_memory_usage(radio):
    values = radio.ask("MEM", minimum=4)
    usage = {}
    for key, raw, limit in zip(("percent", "systems", "sites", "channels"), values, (100, 500, 1000, 25000)):
        raw = raw.strip()
        if not re.fullmatch(r"[0-9]{1,5}", raw) or int(raw) > limit:
            raise ScannerError(f"MEM: scanner returned an invalid {key} value.")
        usage[key] = int(raw)
    return usage


def read_quick_key_usage(radio):
    assignments = []
    complete = True
    for system, record in radio.systems():
        system_type, system_name = record[:2]
        if system_type not in CONTAINERS:
            complete = False
            continue
        if system_type == "DMR":
            owners = []
            for index, site in radio.chain("SIF", *record[13:15], 11, 15):
                if site[12] != str(system):
                    raise ScannerError("A site does not belong to its listed system.")
                owners.append((index, site[1], read_details("SIF", site).get("quick_key")))
        elif "sites" in CONTAINERS[system_type]:
            owners = [(index, site[1], read_details("SIF", site).get("quick_key"))
                      for index, site, _ in containers(radio, system, record, "sites")]
        else:
            owners = [(None, None, read_details("SIN", record).get("quick_key"))]
        for site, site_name, key in owners:
            if key is None:
                complete = False
            elif key != "none":
                assignments.append({"key": key, "system": system, "system_name": system_name,
                                    "site": site, "site_name": site_name})
    return {"assignments": assignments, "complete": complete}


def grouped_rows(radio, system, record, section):
    for group, item, kind in containers(radio, system, record, section):
        for index, row in get_rows(radio, system, group, item, kind):
            yield group, item, index, row


def conventional_channels(radio, system, record):
    return grouped_rows(radio, system, record, "channels")


def memory_overview(radio, system, record, section=None):
    if system_summary(system, record)["protected"]:
        raise ScannerError("This system is read-only.")
    available = CONTAINERS.get(record[0], {})
    section = section or ("channels" if record[0] == "CNV" else "sites")
    if section not in available:
        raise ValueError("This system does not have that list")
    if section == "talkgroups":
        kind = available[section][1]
        hex_ids = is_hex(radio, {"system": system}, kind)
        return {"section": section, "rows": [
            dict(row_summary(index, row, kind, hex_ids=hex_ids, system_type=record[0]),
                 group=group, group_name=item[1])
            for group, item, index, row in grouped_rows(radio, system, record, section)
        ]}
    if section == "channels":
        return {"section": "channels", "rows": [
            {"index": index, "name": row[0].strip(), "mhz": stored_frequency(row[1]),
             "locked": row[5] == "1", "group": group, "group_name": item[1]}
            for group, item, index, row in conventional_channels(radio, system, record)
        ]}
    return {"section": "sites", "rows": [
        {"index": key, "name": item[1], "quick_key": item[2], "locked": read_details("SIF", item).get("locked")}
        for key, item, _ in containers(radio, system, record, "sites")
    ]}


def read_memory(radio, selected=None, overview=False):
    if selected is None:
        return {"systems": [system_summary(key, data) for key, data in radio.systems()]}
    system = selected["system"]
    data = get_system(radio, system, include_unsupported=True)
    if overview:
        return memory_overview(radio, system, data, selected.get("section"))
    result = {"system": system_summary(system, data), "sections": list(CONTAINERS.get(data[0], {}))}
    if not result["sections"]:
        if "section" in selected:
            raise ValueError("This system type is available for viewing only")
        result["system"]["details"] = {}
        return result
    if "section" not in selected:
        result["system"]["details"] = {}
        if not result["system"]["protected"]:
            result["system"]["details"] = available_details("SIN", data, data[0])
            try:
                command, _, detail_record = details_target(radio, selected, data)
            except Rejected:
                result["system"]["trunk_unavailable"] = True
            else:
                if command == "TRN":
                    result["system"]["trunk_details"] = available_details(command, detail_record, data[0])
        return result
    section = selected["section"]
    choices = list(containers(radio, system, data, section))
    result["containers"] = []
    command = CONTAINERS[data[0]][section][0]
    for key, item, _ in choices:
        details = read_details(command, item)
        result["containers"].append({"index": key, "name": item[1], "quick_key": item[2],
                                     "quick_key_setting": details.get("quick_key"), "locked": details.get("locked")})
    if "container" not in selected:
        return result
    key, container, kind = get_item(choices, selected["container"], "group or site")
    hex_ids = is_hex(radio, selected, kind)
    result["container"] = {"index": key, "name": container[1], "kind": kind,
                           "details": available_details(CONTAINERS[data[0]][section][0], container, data[0]),
                           "band_plan": data[0] in ("P25S", "MOT") and section == "sites",
                           "rows": [row_summary(row, info, kind, hex_ids=hex_ids, system_type=data[0])
                                    for row, info in get_rows(radio, system, key, container, kind)]}
    return result


def content_signature(value):
    text = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return sha256(text.encode("ascii")).hexdigest()


def target_info(radio, selected, record):
    """Return the exact record and its descendants for a delete preview."""
    system = selected["system"]
    if "container" not in selected:
        children = []
        for section in CONTAINERS[record[0]]:
            for key, item, kind in containers(radio, system, record, section):
                children.append((key, item, list(get_rows(radio, system, key, item, kind))))
        return "DSY", system, record[1], record, children
    key, container, kind = get_item(
        containers(radio, system, record, selected["section"]), selected["container"], "group or site"
    )
    rows = list(get_rows(radio, system, key, container, kind))
    if "row" not in selected:
        return "DGR", key, container[1], container, rows
    row_key, row = get_item(rows, selected["row"], "row")
    if kind.endswith("frequency"):
        label = f"{stored_frequency(row[0]) or row[0]} MHz"
    elif kind in ("talkgroup", "dmr_talkgroup", "other_talkgroup"):
        label = f"{row[0]} ({row[1]})"
    else:
        label = f"{row[0]} ({stored_frequency(row[1]) or row[1]} MHz)"
    return "DCH", row_key, label, row, []


def delete_plan(radio, selected, record):
    command, key, title, item, children = target_info(radio, selected, record)
    targets = {"DSY": "system", "DGR": "site" if selected.get("section") == "sites" else "group", "DCH": "row"}
    descendants = len(children)
    if command == "DSY":
        descendants += sum(len(rows) for _, _, rows in children)
    return {"action": "delete", "system": record[1], "system_index": selected["system"],
            "kind": targets[command], "index": key, "title": title, "descendants": descendants,
            "signature": content_signature([selected, record[0:2], item, children])}


def validate_operation(data):
    fields(data, "Operation", ("action", "selection"), ("values",))
    if data["action"] not in ("delete", "delete-systems", "delete-channels", "delete-sites", "delete-talkgroups", "delete-frequencies", "edit-system", "rename", "save-row", "save-details", "save-system-details", "save-band-plan", "save-site-keys", "copy-rows", "copy-groups", "copy-sites"):
        raise ValueError("Unknown memory operation")
    result = {"action": data["action"], "selection": selector(data["selection"])}
    if result["action"] == "delete-systems":
        fields(data.get("values"), "System deletion", ("systems",), ())
        keys = [memory_index(key) for key in entries(data["values"]["systems"], "Selected systems", 500)]
        if result["selection"] != {"system": keys[0]} or len(keys) != len(set(keys)):
            raise ValueError("Select each system only once.")
        result["values"] = {"systems": keys}
    elif result["action"] == "edit-system" and result["selection"].keys() != {"system"}:
        raise ValueError("Choose one saved system.")
    elif result["action"] == "delete-frequencies":
        selected = result["selection"]
        if selected.get("section") != "sites" or "container" not in selected or "row" in selected:
            raise ValueError("Select one site for frequency deletion")
        values = data.get("values")
        fields(values, "Frequency deletion", ("rows",), ())
        rows = [memory_index(key) for key in entries(values["rows"], "Selected frequencies", 1000)]
        if len(rows) < 2 or len(rows) != len(set(rows)):
            raise ValueError("Select at least two distinct frequencies")
        result["values"] = {"rows": rows}
    elif result["action"] in ("delete-channels", "delete-sites", "delete-talkgroups"):
        section = result["action"].removeprefix("delete-")
        if result["selection"].keys() != {"system"}:
            raise ValueError("Choose one saved system for deletion.")
        values = data.get("values")
        fields(values, "Deletion", ("rows",), ())
        limit = {"channels": 1000, "talkgroups": 500, "sites": 256}[section]
        rows = [memory_index(key) for key in entries(values["rows"], f"Selected {section}", limit)]
        if len(rows) != len(set(rows)):
            raise ValueError("Select each entry only once.")
        result["values"] = {"rows": rows}
    elif result["action"] in ("copy-groups", "copy-sites"):
        if result["selection"].keys() != {"system"}:
            raise ValueError("Choose a source system")
        values = data.get("values")
        section = "sites" if result["action"] == "copy-sites" else "groups"
        destination_fields = ("system", "new_system", "site_quick_key") if section == "sites" else ("system",)
        fields(values, "Copy selection", (section,), destination_fields)
        if ("system" in values) == ("new_system" in values):
            raise ValueError("Choose an existing destination or enter a new system name")
        keys = [memory_index(key) for key in entries(values[section], f"{section.capitalize()} to copy",
                                                      256 if section == "sites" else 20)]
        if len(keys) != len(set(keys)):
            raise ValueError("Select each item only once")
        destination = ({"new_system": checked_name(values["new_system"])} if "new_system" in values
                       else {"system": memory_index(values["system"])})
        if "site_quick_key" in values:
            if "new_system" not in values:
                raise ValueError("Choose Create a new system to set a shared quick key for the copied sites")
            destination["site_quick_key"] = checked_key(values["site_quick_key"], "site quick key", 99)
        result["values"] = {section: keys, **destination}
    elif result["action"] == "copy-rows":
        selected = result["selection"]
        if selected.get("section") not in ("channels", "talkgroups") or "container" not in selected or "row" in selected:
            raise ValueError("Choose a channel or talkgroup group to copy from")
        values = data.get("values")
        fields(values, "Copy entries", ("rows", "system"), ("group", "new_group"))
        if ("group" in values) == ("new_group" in values):
            raise ValueError("Select an existing group or enter a new group name")
        if "new_group" in values and selected["section"] != "talkgroups":
            raise ValueError("Choose an existing conventional channel group")
        rows = [memory_index(key) for key in entries(values["rows"], "Entries to copy", 1000)]
        if len(rows) != len(set(rows)):
            raise ValueError("Select each entry only once")
        target = {"group": memory_index(values["group"])} if "group" in values else {
            "new_group": checked_name(values["new_group"]),
        }
        result["values"] = {"rows": rows, "system": memory_index(values["system"]), **target}
    elif result["action"] == "save-site-keys":
        selected = result["selection"]
        if selected.get("section") != "sites" or "container" in selected:
            raise ValueError("Choose the sites list for one system")
        values = data.get("values")
        fields(values, "Site quick keys", ("sites",), ())
        assignments = {}
        for item in entries(values["sites"], "Selected sites", 1000):
            fields(item, "Site quick key", ("index", "quick_key"), ())
            index = memory_index(item["index"])
            if index in assignments:
                raise ValueError("Select each site only once")
            assignments[index] = checked_key(item["quick_key"], "quick_key", 99)
        result["values"] = assignments
    elif result["action"] != "delete":
        values = data.get("values")
        if not isinstance(values, dict):
            raise ValueError("Provide the values to save")
        result["values"] = values
    return result


def selected_site_rows(radio, selected, record):
    system, site = selected["system"], selected["container"]
    _, container, kind = get_item(containers(radio, system, record, "sites"), site, "site")
    return container, dict(get_rows(radio, system, site, container, kind))


def frequency_delete_plan(radio, selected, record, keys):
    site, rows = selected_site_rows(radio, selected, record)
    if any(key not in rows for key in keys):
        raise ScannerError("A frequency is no longer in the selected site. Reload the selection.")
    targets = [(key, rows[key]) for key in keys]
    return {"action": "delete-frequencies", "system": record[1], "system_index": selected["system"],
            "title": site[1], "index": selected["container"],
            "rows": [{"index": key, "mhz": stored_frequency(row[0])} for key, row in targets],
            "signature": content_signature([selected, record[:2], site, targets])}


def overview_delete_plan(radio, system, record, section, keys):
    if section not in CONTAINERS[record[0]]:
        raise ValueError(f"This system does not have {section} to delete.")
    requested = set(keys)
    if section == "sites":
        targets = {key: (item, list(get_rows(radio, system, key, item, kind)))
                   for key, item, kind in containers(radio, system, record, section) if key in requested}
    else:
        targets = {index: (group, item[1], row)
                   for group, item, index, row in grouped_rows(radio, system, record, section) if index in requested}
    if targets.keys() != requested:
        raise ScannerError(f"Some selected {section} are no longer in this system. Refresh the list.")

    rows = []
    for key in keys:
        if section == "sites":
            item, frequencies = targets[key]
            rows.append({"index": key, "name": item[1].strip(), "frequencies": len(frequencies)})
        else:
            _, group, row = targets[key]
            detail = {"mhz": stored_frequency(row[1])} if section == "channels" else {"id": row[1].strip()}
            rows.append({"index": key, "group": group, "name": row[0].strip(), **detail})
    return {"action": f"delete-{section}", "title": record[1], "system_index": system, "rows": rows,
            "signature": content_signature([system, record[:2], targets])}

BAND_PLANS = {
    "P25S": ("ABP", 16, ("base_mhz", "spacing_khz")),
    "MOT": ("MCP", 6, ("lower_mhz", "upper_mhz", "spacing_khz", "offset")),
}
MOTOROLA_STEPS = {
    500, 625, 1000, 1250, 1500, 1875, 2000, 2500, 3000, 3125, 3500, 3750, 4000,
    4375, 4500, 5000, 5500, 5625, 6000, 6250, 6500, 6875, 7000, 7500, 8000, 8125,
    8500, 8750, 9000, 9375, 9500, 10000,
}


def band_plan_target(radio, selected, record):
    if selected.get("section") != "sites" or "container" not in selected or "row" in selected:
        raise ValueError("Choose a P25 Standard or Motorola site")
    if record[0] not in BAND_PLANS:
        raise ValueError("This system type does not use a manual band plan in this editor")
    _, site, _ = get_item(containers(radio, selected["system"], record, "sites"),
                          selected["container"], "site")
    command, count, keys = BAND_PLANS[record[0]]
    if command == "MCP" and read_details("SIF", site).get("motorola_band") != "CUSTOM":
        raise ValueError("Set Motorola band plan to Custom in Edit site settings first")
    return command, count, keys, site


def band_rows(radio, command, index, count, keys):
    width = len(keys)
    reply = radio.ask(command, index, minimum=count * width)
    rows = []
    for start in range(0, count * width, width):
        raw = reply[start:start + width]
        if command == "ABP":
            if any(re.fullmatch(r"[0-9A-Fa-f]+", value) is None for value in raw):
                raise ScannerError("The scanner did not report a readable P25 band plan")
            base, spacing = (int(value, 16) for value in raw)
            values = [str(Decimal(base) / 200000), str(Decimal(spacing) / 8)]
        else:
            if not any(raw):
                raw = ["0"] * width
            if any(re.fullmatch(r"-?[0-9]+", value) is None for value in raw):
                raise ScannerError("The scanner did not report a readable Motorola band plan")
            lower, upper, spacing, offset = raw
            values = [str(Decimal(lower) / 10000), str(Decimal(upper) / 10000),
                      str(Decimal(spacing) / 100), int(offset)]
        rows.append(dict(zip(keys, values)))
    return rows


def read_band_plan(radio, selected):
    record = get_system(radio, selected["system"])
    if system_summary(selected["system"], record)["protected"]:
        raise ScannerError("This system is read-only.")
    command, count, keys, site = band_plan_target(radio, selected, record)
    return {"title": site[1], "command": command,
            "rows": band_rows(radio, command, selected["container"], count, keys)}


def encode_band_row(values, command, keys):
    fields(values, "Band plan row", keys, ())
    spacing = site_decimal(values["spacing_khz"], "spacing (kHz)", 128)
    if command == "ABP":
        base = site_decimal(values["base_mhz"], "base frequency (MHz)", 960)
        base_units, step_units = base * 200000, spacing * 8
        if base < 25 or base_units % 1 or spacing <= 0 or step_units % 1:
            raise ValueError("Use a P25 base of 25–960 MHz in 5 Hz steps and spacing in 0.125 kHz steps")
        return [f"{int(base_units):X}", f"{int(step_units):X}"], {
            "base_mhz": str(Decimal(int(base_units)) / 200000),
            "spacing_khz": str(Decimal(int(step_units)) / 8),
        }
    lower = frequency_entry(values["lower_mhz"])
    upper = frequency_entry(values["upper_mhz"])
    low, high = Decimal(lower["serial_mhz"]), Decimal(upper["serial_mhz"])
    if low > high or low != Decimal(lower["mhz"]) or high != Decimal(upper["mhz"]):
        raise ValueError("Enter lower and upper Motorola frequencies in order at 0.0001 MHz precision")
    steps = spacing * 100
    if steps not in MOTOROLA_STEPS:
        raise ValueError("Enter a Motorola spacing supported by the scanner")
    offset = integer(values["offset"], "Offset", -1023, 1023)
    return [frequency(lower["serial_mhz"]), frequency(upper["serial_mhz"]), int(steps), offset], {
        "lower_mhz": format(low.normalize(), "f"), "upper_mhz": format(high.normalize(), "f"),
        "spacing_khz": str(Decimal(int(steps)) / 100), "offset": offset,
    }


def prepare_band_plan(radio, selected, record, values):
    fields(values, "Band plan change", ("slot", "row"), ())
    command, count, keys, site = band_plan_target(radio, selected, record)
    slot = integer(values["slot"], "Band plan slot", 0, count - 1)
    wire, after = encode_band_row(values["row"], command, keys)
    index = selected["container"]
    before = band_rows(radio, command, index, count, keys)[slot]
    if all(Decimal(before[key]) == Decimal(value) for key, value in after.items()):
        raise ValueError("Change at least one band plan value")
    return {"action": "save-band-plan", "title": site[1], "command": command, "index": index,
            "slot": slot, "count": count, "keys": list(keys), "before": before, "after": after, "wire": wire,
            "signature": content_signature([selected, record[:2], site, before])}


def save_band_plan(radio, plan):
    command, index, slot, keys = plan["command"], plan["index"], plan["slot"], plan["keys"]
    width = len(keys)
    args = [""] * (plan["count"] * width)
    args[slot * width:(slot + 1) * width] = plan["wire"]
    radio.set(command, index, *args)
    saved = band_rows(radio, command, index, plan["count"], keys)[slot]
    if any(Decimal(saved[key]) != Decimal(value) for key, value in plan["after"].items()):
        raise ScannerError("The scanner did not confirm the band plan row. Read it again before retrying.")


def prepare_site_keys(radio, selected, record, assignments):
    sites = {index: site for index, site, _ in containers(radio, selected["system"], record, "sites")}
    changes = []
    records = []
    for index, quick_key in assignments.items():
        site = sites.get(index)
        if site is None:
            raise ScannerError(f"Site index {index} is no longer in this system. Reload the sites.")
        current = read_details("SIF", site).get("quick_key")
        if current is None:
            raise ScannerError(f"Site “{site[1]}” did not report a quick key.")
        records.append((index, site))
        if current != quick_key:
            changes.append({"index": index, "title": site[1], "before": current, "after": quick_key})
    if not changes:
        raise ValueError("Change at least one site quick key")
    return {"action": "save-site-keys", "title": record[1], "changes": changes,
            "signature": content_signature([selected, record[:2], records])}


def save_site_keys(radio, plan):
    verified = 0
    for change in plan["changes"]:
        try:
            save_details(radio, {"command": "SIF", "index": change["index"],
                                 "after": {"quick_key": change["after"]}})
        except (ScannerError, OSError) as error:
            raise ScannerError(f"Verified {verified} of {len(plan['changes'])} changes. "
                               f"Stopped at “{change['title']}” (index {change['index']}). "
                               f"Reload the sites before retrying. ({error})") from error
        verified += 1



def copy_identity(command, row):
    if command == "CIN":
        audio = row[15]
        options = read_channel_options(row)
        if audio == "1":
            selector = (options.get("analog_tone", row[3]), options.get("tone_lockout", row[4]))
        elif audio == "2":
            selector = options.get("digital_code", row[16] if len(row) > 16 else "")
        else:
            selector = None
        return (row[1], audio, selector)
    wire_id = row[1].strip().upper()
    if re.fullmatch(r"[0-9A-F]+", wire_id):
        wire_id = wire_id.lstrip("0") or "0"
    slot = row[16].strip().upper() if len(row) > 16 else ""
    return (wire_id, slot if slot in ("1", "2") else "ANY")


def copy_destination(radio, source_id, source, target_id, section):
    destination = get_system(radio, target_id)
    if source[0] != destination[0]:
        raise ValueError("Choose a destination with the same system type")
    if system_summary(target_id, destination)["protected"]:
        raise ScannerError("The destination system is protected or did not report its protection status")
    if section == "talkgroups" and source[0] in ("P25S", "P25F", "MOT", "EDC"):
        format_index = 3 if source[0] == "EDC" else TRN_ID_FORMAT
        source_format = radio.ask("TRN", source_id, minimum=TRN_FIELD_COUNT)[format_index]
        target_format = radio.ask("TRN", target_id, minimum=TRN_FIELD_COUNT)[format_index]
        if source_format != target_format:
            raise ValueError("Choose a destination that uses the same talkgroup ID format")
    return destination


def copy_selection(radio, operation, source):
    selected, options = operation["selection"], operation["values"]
    section = selected["section"]
    destination = copy_destination(radio, selected["system"], source, options["system"], section)
    if (selected["system"], selected["container"]) == (options["system"], options.get("group")):
        raise ValueError("Choose a different destination group")
    source_group, source_data, kind = get_item(
        containers(radio, selected["system"], source, section), selected["container"], "source group")
    target_groups = containers(radio, options["system"], destination, section)
    if "new_group" in options:
        title = options["new_group"]
        groups = list(target_groups)
        if any(record[1].strip().casefold() == title.casefold() for _, record, _ in groups):
            raise ValueError("A group with that name already exists. Select it or enter a different name.")
        if len(groups) >= 20:
            raise ValueError("The destination has 20 talkgroup groups. Select an existing group.")
        dest_group, dest_data, target_rows = None, groups, []
    else:
        dest_group, dest_data, _ = get_item(target_groups, options["group"], "destination group")
        title = dest_data[1]
        target_rows = list(get_rows(radio, options["system"], dest_group, dest_data, kind))
    source_rows = dict(get_rows(radio, selected["system"], source_group, source_data, kind))
    command = ROWS[kind][0]
    occupied = {copy_identity(command, row) for _, row in target_rows}
    rows, work, signed_rows = [], [], []
    for index in options["rows"]:
        row = source_rows.get(index)
        if row is None:
            raise ScannerError("A selected source row is no longer in the group. Reload the group.")
        identity = copy_identity(command, row)
        duplicate = identity in occupied
        rows.append({"index": index, "name": row[0].strip(),
                     "detail": stored_frequency(row[1]) if command == "CIN" else row[1].strip(),
                     "duplicate": duplicate})
        signed_rows.append((index, row))
        if not duplicate:
            work.append(row)
            occupied.add(identity)
    total = None
    if dest_group is None:
        total = sum(1 for key, data, kind_at_target in dest_data
                    for _ in get_rows(radio, options["system"], key, data, kind_at_target))
        if total + len(work) > 500:
            raise ValueError("The copy would exceed 500 talkgroups in the destination system. Select fewer talkgroups.")
    plan = {"action": "copy-rows", "title": title, "system": destination[1],
            "group": dest_group, "unit": "channels" if command == "CIN" else "talkgroups", "rows": rows,
            "signature": content_signature([selected, source[:2], source_data, signed_rows,
                                            options, destination[:2], dest_data, target_rows, total])}
    return plan, work, kind




def site_copy_fields(record):
    # SIF setters omit the list links, owner, and sequence number from the reply.
    positions = (1, 2, 3, 4, 5, 6, 7, None, None, 16, 17, 18, 19, 20, None, 22, 23, 24, None)
    return [record[position].strip() if position is not None and position < len(record) else ""
            for position in positions]


def site_copy_band(radio, system_type, key, record):
    if system_type not in BAND_PLANS or (system_type == "MOT" and
                                        read_details("SIF", record).get("motorola_band") != "CUSTOM"):
        return None
    command, count, keys = BAND_PLANS[system_type]
    rows = band_rows(radio, command, key, count, keys)
    args = []
    for row in rows:
        if all(Decimal(value) == 0 for value in row.values()):
            args.extend([""] * len(keys))
        else:
            args.extend(encode_band_row(row, command, keys)[0])
    return command, rows, args


def site_frequency_fields(kind, key, row, *, preserve_raw_color=False):
    code, lcn, locked = (value.strip() for value in row[:3])
    if stored_frequency(code) is None or locked not in ("0", "1"):
        raise ScannerError(f"TFQ: unable to verify the frequency or lockout at index {key}")
    color = ""
    if kind == "dmr_frequency":
        data = row_from_reply(key, row, preserve_raw_color=preserve_raw_color)
        lcn, color = str(data["lcn"]), str(data["color"])
    elif kind in ("edacs_frequency", "ltr_frequency"):
        maximum = 30 if kind == "edacs_frequency" else 20
        if not re.fullmatch(r"[0-9]{1,2}", lcn) or not 1 <= int(lcn) <= maximum:
            raise ScannerError(f"TFQ: invalid LCN at index {key}")
        lcn = str(int(lcn))
    else:
        lcn = ""
    return [code, lcn, locked, "", "", "", "", color]


def copy_site_selection(radio, operation, source):
    source_id = operation["selection"]["system"]
    options = operation["values"]
    target_id = options.get("system")
    new_name = options.get("new_system")
    quick_key = options.get("site_quick_key")
    if source_id == target_id or source[0] in ("EDS", "DMR") or "sites" not in CONTAINERS[source[0]]:
        raise ValueError("Choose a destination of the same system type that supports adding sites")
    if new_name is not None:
        if any(record[1].strip().casefold() == new_name.casefold() for _, record in radio.systems()):
            raise ValueError(f"A system named {new_name!r} already exists")
        destination = [source[0], new_name]
        targets = []
    else:
        destination = copy_destination(radio, source_id, source, target_id, "sites")
        targets = list(containers(radio, target_id, destination, "sites"))
    available = list(containers(radio, source_id, source, "sites"))
    selected = [get_item(available, key, "source site") for key in options["sites"]]
    target_counts = Counter(record[1].strip().casefold() for _, record, _ in targets)
    planned, work = [], []
    for key, record, kind in selected:
        title = checked_name(record[1])
        same_name = target_counts[title.casefold()] > 0
        if same_name:
            planned.append({"source": key, "title": title, "skipped": True})
            continue
        site = site_copy_fields(record)
        settings = read_details("SIF", record)
        if quick_key is not None:
            site[1] = "." if quick_key == "none" else quick_key
            settings["quick_key"] = quick_key
        if site[3] not in ("0", "1") or any(not re.fullmatch(r"[ -~]*", value) for value in site):
            raise ScannerError(f"SIF: unable to verify settings for site {key}")
        # Empty source sites can be copied with their settings.
        frequencies = [site_frequency_fields(kind, freq, row)
                       for freq, row in get_rows(radio, source_id, key, record, kind)]
        band = site_copy_band(radio, source[0], key, record)
        planned.append({"source": key, "title": title, "skipped": False,
                        "frequencies": [stored_frequency(row[0]) for row in frequencies],
                        "settings": settings,
                        "band_plan": bool(band and any(value != "" for value in band[2]))})
        work.append((kind, site, frequencies, band))
    if work:
        added_frequencies = sum(len(entry[2]) for entry in work)
        current_frequencies = sum(1 for key, record, kind in targets
                                  for _ in get_rows(radio, target_id, key, record, kind))
        if len(targets) + len(work) > 256 or current_frequencies + added_frequencies > 1000:
            raise ValueError("The copy would exceed the destination limit of 256 sites or 1,000 frequencies.")
        usage = read_memory_usage(radio)
        if new_name is not None and usage["systems"] >= 500:
            raise ValueError("The scanner has no system slots available for the copy.")
        if usage["sites"] + len(work) > 1000 or usage["channels"] + added_frequencies > 25000:
            raise ValueError("The scanner does not have enough site or channel slots for this copy.")
    plan = {"action": "copy-sites", "title": destination[1], "sites": planned, "copies": len(work),
            "signature": content_signature([operation, source[:2], destination[:2], selected, targets, work])}
    if new_name is not None:
        plan["new_system"] = True
        if source[0] == "P25F":
            plan["p25_nac"] = p25_nac(radio.ask("TRN", source_id, minimum=TRN_FIELD_COUNT)[TRN_NAC])
    return plan, work


def apply_site_copy(radio, system, work):
    kind, fields, frequencies, band = work
    index = radio.allocate("AST", system, "")
    staged = fields.copy()
    staged[3] = "1"
    radio.set("SIF", index, *staged)
    saved = radio.ask("SIF", index, minimum=13)
    if saved[12] != str(system) or any(value and value != actual
                                      for value, actual in zip(staged, site_copy_fields(saved))):
        raise ScannerError(f"SIF: copied site {index} did not confirm settings or destination system.")
    if band:
        command, rows, args = band
        _, count, keys = BAND_PLANS["P25S" if command == "ABP" else "MOT"]
        if any(value != "" for value in args):
            radio.set(command, index, *args)
            if band_rows(radio, command, index, count, keys) != rows:
                raise ScannerError(f"{command}: copied site {index} did not confirm its band plan.")
    for expected in frequencies:
        row = radio.allocate("ACC", index)
        if kind == "dmr_frequency":
            write_dmr_frequency(radio, row, system, index, expected)
            continue
        radio.set("TFQ", row, *expected)
        reply = radio.ask("TFQ", row, minimum=ROWS[kind][3])
        if reply[5:7] != [str(system), str(index)] or site_frequency_fields(kind, row, reply) != expected:
            raise ScannerError(f"TFQ: copied frequency {row} did not confirm its settings or site.")
    if fields[3] == "0":
        radio.set("SIF", index, "", "", "", 0, *[""] * (SITE_SET_FIELDS - 4))
        if radio.ask("SIF", index, minimum=5)[4] != "0":
            raise ScannerError(f"SIF: copied site {index} did not confirm that it was unlocked.")


def copy_group_selection(radio, operation, source):
    source_id = operation["selection"]["system"]
    target_id = operation["values"]["system"]
    if source_id == target_id or "talkgroups" not in CONTAINERS[source[0]]:
        raise ValueError("Choose two different systems that contain talkgroup groups")
    destination = copy_destination(radio, source_id, source, target_id, "talkgroups")
    available = list(containers(radio, source_id, source, "talkgroups"))
    selected = [get_item(available, index, "source talkgroup group") for index in operation["values"]["groups"]]
    named = [(checked_name(record[1]), key, record, kind) for key, record, kind in selected]
    source_counts = Counter(title.casefold() for title, *_ in named)
    target_groups = list(containers(radio, target_id, destination, "talkgroups"))
    target_rows = {key: list(get_rows(radio, target_id, key, record, kind))
                   for key, record, kind in target_groups}
    planned, work, source_rows = [], [], {}
    for title, key, record, kind in named:
        matching = [index for index, data, _ in target_groups if data[1].strip().casefold() == title.casefold()]
        if matching and (len(matching) > 1 or source_counts[title.casefold()] > 1):
            raise ValueError(f"Multiple groups are named “{title}”. Copy their entries individually to choose the destination.")
        group = matching[0] if matching else None
        rows = list(get_rows(radio, source_id, key, record, kind))
        source_rows[key] = rows
        occupied = {copy_identity("TIN", row) for _, row in target_rows.get(group, [])}
        pending = []
        for _, row in rows:
            identity = copy_identity("TIN", row)
            if identity not in occupied:
                pending.append(row)
                occupied.add(identity)
        planned.append({"source": key, "title": title, "group": group,
                        "copies": len(pending), "skipped": len(rows) - len(pending)})
        work.append((kind, pending))
    new_groups = sum(item["group"] is None for item in planned)
    copies = sum(item["copies"] for item in planned)
    if len(target_groups) + new_groups > 20:
        raise ValueError("The copy would exceed 20 groups in the destination system. Select fewer groups.")
    if sum(map(len, target_rows.values())) + copies > 500:
        raise ValueError("The copy would exceed 500 talkgroups in the destination system. Select fewer groups.")
    plan = {"action": "copy-groups", "title": destination[1], "groups": planned,
            "new_groups": new_groups, "copies": copies,
            "signature": content_signature([operation, source[:2], destination[:2], selected,
                                            source_rows, target_groups, target_rows])}
    return plan, work


def create_copy_group(radio, system, title):
    group = radio.allocate("AGT", system)
    try:
        radio.set("GIN", group, title, ".", 0, "", "", "", "")
        saved = radio.ask("GIN", group, minimum=7)
        if saved[0] != "T" or saved[1].strip() != title or saved[6] != str(system):
            raise ScannerError("GIN: new talkgroup name, type, or parent did not match readback")
    except (ScannerError, OSError) as error:
        raise ScannerError(f"Group index {group} may have been created. Reload the destination "
                           f"before retrying. ({error})") from error
    return group


def copy_wire_fields(radio, command, row):
    # Linkage/ownership read fields are absent from writes. Skip model-specific reserved values.
    if command == "CIN":
        positions = [*range(10), 14, *range(15, 21)]
        reserved = 14
    else:
        positions = [*range(6), *range(10, 17)]
        if len(row) <= 16:
            positions.pop()
        reserved = 10
    return {position: row[position].strip() if position < len(row) and
            (position != reserved or radio.model == "BCD996P2") else "" for position in positions}


def apply_copy(radio, work, kind, group):
    command, allocate, _, minimum, _, _ = ROWS[kind]
    verified = 0
    for row in work:
        try:
            source_fields = copy_wire_fields(radio, command, row)
            if any(not re.fullmatch(r"[ -~]*", value) or "," in value for value in source_fields.values()):
                raise ScannerError(f"{command}: source entry contains invalid serial characters")
            args = list(source_fields.values())
            digital = read_channel_options(row).get("digital_code") if command == "CIN" else None
            if digital is not None:
                apply_channel_options(args, {"digital_code": digital})
            key = radio.allocate(allocate, group)
            radio.set(command, key, *args)
            saved = radio.ask(command, key, minimum=minimum)
            actual = copy_wire_fields(radio, command, saved)
            if digital is not None and read_channel_options(saved).get("digital_code") == digital:
                actual[16] = source_fields[16]
            if any(value and actual.get(position) != value for position, value in source_fields.items()):
                raise ScannerError(f"{command}: settings for {row[0].strip()} did not match readback")
        except (ScannerError, OSError) as error:
            raise ScannerError(f"Verified {verified} of {len(work)} copies. Reload the destination before retrying. "
                               f"A partial entry may remain. ({error})") from error
        verified += 1


def system_batch_delete_plan(radio, keys):
    roster = dict(radio.systems())
    targets = []
    for key in keys:
        record = roster.get(key)
        if record is None or system_summary(key, record)["protected"]:
            raise ScannerError("A selected system is missing or read only. Refresh the list.")
        targets.append(delete_plan(radio, {"system": key}, record))
    return {"action": "delete-systems", "rows": targets}


def prepare_operation(radio, operation):
    if operation["action"] == "delete-systems":
        return system_batch_delete_plan(radio, operation["values"]["systems"])
    selected = operation["selection"]
    record = get_system(radio, selected["system"])
    if system_summary(selected["system"], record)["protected"]:
        raise ScannerError("The system is protected or did not report its protection status.")
    action = operation["action"]
    if action in ("delete-channels", "delete-sites", "delete-talkgroups"):
        return overview_delete_plan(radio, selected["system"], record, action.removeprefix("delete-"),
                                    operation["values"]["rows"])
    if action == "copy-sites":
        return copy_site_selection(radio, operation, record)[0]
    if action == "copy-groups":
        return copy_group_selection(radio, operation, record)[0]
    if action == "copy-rows":
        return copy_selection(radio, operation, record)[0]
    if action == "save-site-keys":
        return prepare_site_keys(radio, selected, record, operation["values"])
    if "section" in selected and "container" not in selected:
        raise ValueError("Select a specific site or group first")
    if action == "delete":
        return delete_plan(radio, selected, record)
    if action == "delete-frequencies":
        return frequency_delete_plan(radio, selected, record, operation["values"]["rows"])
    if action == "save-band-plan":
        return prepare_band_plan(radio, selected, record, operation["values"])
    if action == "edit-system":
        return prepare_system_edit(radio, selected, record, operation["values"])
    if action in ("save-details", "save-system-details"):
        return prepare_details(radio, selected, record, operation["values"],
                               system_only=action == "save-system-details")
    if action == "rename":
        fields(operation["values"], "Rename", ("name",), ())
        new_name = checked_name(operation["values"]["name"])
        if "row" in selected:
            raise ValueError("Edit a channel or talkgroup name in its row")
        if "container" in selected:
            key, current, kind = get_item(
                containers(radio, selected["system"], record, selected["section"]), selected["container"],
                "group or site",
            )
        else:
            key, current, kind = selected["system"], record, "system"
        if current[1].strip() == new_name:
            raise ValueError("Enter a different name")
        return {"action": action, "system": record[1], "system_index": selected["system"],
                "index": key, "kind": kind, "before": current[1], "after": new_name,
                "signature": content_signature([selected, record[0:2], current])}
    return prepare_row(radio, selected, record, operation["values"])


def checked_name(value):
    if not isinstance(value, str):
        raise ValueError("Enter a name")
    return name(value)


def checked_boolean(value):
    if type(value) is not bool:
        raise ValueError("Expected an on or off value")
    return value


def prepare_row(radio, selected, record, values):
    if "container" not in selected:
        raise ValueError("Choose the site or group first")
    system = selected["system"]
    available = list(containers(radio, system, record, selected["section"]))
    key, container, kind = get_item(available, selected["container"], "group or site")
    rows = list(get_rows(radio, system, key, container, kind))
    previous = get_item(rows, selected["row"], "row") if "row" in selected else None
    if previous is None and kind.endswith("talkgroup"):
        total = len(rows) + sum(1 for other_key, data, other_kind in available if other_key != key
                                for _ in get_rows(radio, system, other_key, data, other_kind))
        if total >= 500:
            raise ValueError("The system is at the 500-talkgroup limit.")
    hex_ids = is_hex(radio, selected, kind)
    system_type = record[0]
    edacs_afs = kind == "other_talkgroup" and system_type == "EDC" and (
        radio.ask("TRN", system, minimum=4)[3] == "1")
    before = row_summary(*previous, kind, hex_ids=hex_ids, system_type=system_type) if previous else None
    if kind == "scat_frequency" and (before is None or "volume_offset" not in before):
        raise ValueError("Choose a saved SCAT frequency that reports its volume offset")
    required = {"frequency": ("mhz", "locked"),
                "dmr_frequency": ("mhz", "locked", "lcn", "color"),
                "edacs_frequency": ("mhz", "locked", "lcn"),
                "ltr_frequency": ("mhz", "locked", "lcn"),
                "scat_frequency": ("mhz", "locked", "volume_offset"),
                "channel": ("name", "mhz", "modulation", "audio", "locked", "priority"),
                **{key: ("name", "id", "locked", "priority") for key in ROWS if key.endswith("talkgroup")}}[kind]
    optional = CHANNEL_OPTION_FIELDS if kind == "channel" else set()
    if kind.endswith("talkgroup"):
        optional = set(TALKGROUP_SETTINGS)
        if record[0] == "MOT":
            optional.add("audio")
    optional |= {"recording", "tdma_slot", "number_tag"} & (before or {}).keys()
    fields(values, "Row", required, optional)
    after = {}
    for field in required:
        value = values[field]
        if field == "name":
            after[field] = checked_name(value)
        elif field == "mhz":
            after[field] = frequency_entry(value)["serial_mhz"]
        elif field == "modulation":
            if value not in MODES:
                raise ValueError("Choose a supported modulation")
            after[field] = value
        elif field == "audio":
            if not isinstance(value, str) or value not in AUDIO:
                raise ValueError("Choose an audio type")
            after[field] = value
        elif field == "lcn":
            low, high = {"dmr_frequency": (0, 4094), "edacs_frequency": (1, 30), "ltr_frequency": (1, 20)}[kind]
            after[field] = integer(value, "LCN", low, high)
        elif field == "color":
            after[field] = value if value == "SRCH" else integer(value, "Color code", 0, 15)
        elif field == "volume_offset":
            after[field] = integer(value, "Volume offset", -3, 3)
        elif field == "id":
            after[field] = trunk_id(value, system_type)
        else:
            after[field] = checked_boolean(value)
    if kind == "channel":
        after.update(validate_channel_options({key: values[key] for key in optional & values.keys()}, after["audio"]))
    elif kind.endswith("talkgroup"):
        after.update(validate_channel_options({key: values[key] for key in TALKGROUP_SETTINGS.keys() & values.keys()}, "all"))
        if "audio" in values:
            if not isinstance(values["audio"], str) or values["audio"] not in AUDIO:
                raise ValueError("Choose an audio type")
            after["audio"] = values["audio"]
    if "recording" in values:
        after["recording"] = checked_boolean(values["recording"])
    if "tdma_slot" in values:
        if values["tdma_slot"] not in ("ANY", "1", "2"):
            raise ValueError("Choose Any, Slot 1, or Slot 2")
        after["tdma_slot"] = values["tdma_slot"]
    if kind == "scat_frequency" and "number_tag" in values:
        after.update(validate_channel_options({"number_tag": values["number_tag"]}, "all"))
    if kind == "dmr_frequency":
        existing = [row_from_reply(index, data) for index, data in rows if previous is None or index != previous[0]]
        if any(row["mhz"] == after["mhz"] or (after["lcn"] and row["lcn"] == after["lcn"]) for row in existing):
            raise ValueError("A frequency or LCN with this value already exists at this site")
    if before and all(before.get(key) == value for key, value in after.items()):
        raise ValueError("Change at least one value")
    return {"action": "save-row", "system": record[1], "system_index": system,
            "kind": kind, "container": container[1], "container_index": key,
            "index": previous[0] if previous else None, "hex_ids": hex_ids,
            "before": before, "after": after, "system_type": system_type, "edacs_afs": edacs_afs,
            "signature": content_signature([selected, record[0:2], container, previous])}


def delete_record(radio, selected):
    if "container" not in selected:
        radio.set("DSY", selected["system"])
        if any(key == selected["system"] for key, _ in radio.systems()):
            raise ScannerError("The scanner still lists the system after deletion")
        return
    system = selected["system"]
    record = get_system(radio, system)
    section = selected["section"]
    key = selected["container"]
    if "row" not in selected:
        radio.set("DGR", key)
        current = get_system(radio, system)
        if any(i == key for i, _, _ in containers(radio, system, current, section)):
            raise ScannerError("The scanner still lists the group or site after deletion")
        return
    row = selected["row"]
    radio.set("DCH", row)
    current_key, container, kind = get_item(containers(radio, system, record, section), key, "group or site")
    if any(i == row for i, _ in get_rows(radio, system, current_key, container, kind)):
        raise ScannerError("The scanner still lists the row after deletion")


def delete_frequencies(radio, selected, plan):
    acknowledged = 0
    try:
        for row in plan["rows"]:
            radio.set("DCH", row["index"])
            acknowledged += 1
        record = get_system(radio, selected["system"])
        _, remaining = selected_site_rows(radio, selected, record)
    except (ScannerError, OSError) as error:
        raise ScannerError(
            f"Scanner acknowledged {acknowledged} of {len(plan['rows'])} deletes before verification stopped. "
            f"Reload the site to check what remains. ({error})"
        ) from error
    still_listed = [row["index"] for row in plan["rows"] if row["index"] in remaining]
    if still_listed:
        raise ScannerError("The scanner still lists frequency indices "
                           + ", ".join(map(str, still_listed)) + ". Reload the site to check what remains.")


def delete_overview_entries(radio, system, plan):
    section = plan["action"].removeprefix("delete-")
    command = "DGR" if section == "sites" else "DCH"
    acknowledged = 0
    try:
        for row in plan["rows"]:
            radio.set(command, row["index"])
            acknowledged += 1
        record = get_system(radio, system)
        remaining = (key for key, _, _ in containers(radio, system, record, section)) if section == "sites" else (
            index for _, _, index, _ in grouped_rows(radio, system, record, section))
        selected = {row["index"] for row in plan["rows"]}
        if any(key in selected for key in remaining):
            raise ScannerError(f"The scanner still lists selected {section} after deletion.")
    except (ScannerError, OSError) as error:
        raise ScannerError(
            f"Scanner acknowledged {acknowledged} of {len(plan['rows'])} deletes before verification stopped. "
            f"Refresh the {section} list to check what remains. ({error})"
        ) from error


def apply_operation(radio, operation, expected):
    if operation["action"] == "copy-rows":
        selected = operation["selection"]
        source = get_system(radio, selected["system"])
        if system_summary(selected["system"], source)["protected"]:
            raise ScannerError("The source system is protected or did not report its protection status")
        plan, work, kind = copy_selection(radio, operation, source)
        if plan != expected:
            raise ScannerError("The scanner data changed after preview. Review a new preview before writing.")
        group = plan["group"]
        if group is None:
            group = create_copy_group(radio, operation["values"]["system"], plan["title"])
        apply_copy(radio, work, kind, group)
        return {"action": "copy-rows", "title": plan["title"], "copied": len(work)}
    if operation["action"] == "copy-sites":
        source_id = operation["selection"]["system"]
        source = get_system(radio, source_id)
        if system_summary(source_id, source)["protected"]:
            raise ScannerError("The source system is protected or did not report its protection status")
        plan, work = copy_site_selection(radio, operation, source)
        if plan != expected:
            raise ScannerError("The scanner data changed after preview. Review a new preview before writing.")
        target = operation["values"].get("system")
        created = plan.get("new_system", False)
        completed = 0
        try:
            if created:
                target = radio.allocate("CSY", source[0], 0)
                radio.set("SIN", target, plan["title"], *[""] * 20)
                reply = radio.ask("SIN", target, minimum=2)
                if reply[0] != source[0] or reply[1].strip() != plan["title"]:
                    raise ScannerError("SIN: new destination type or name did not match readback")
                set_trunk_options(radio, target, source[0], {
                    "id_search": True, "priority_id_scan": False, "p25_nac": plan.get("p25_nac"),
                })
            for site in work:
                apply_site_copy(radio, target, site)
                completed += 1
        except (ScannerError, OSError) as error:
            if created and target is not None and radio.synchronized:
                try:
                    radio.set("DSY", target)
                    removed = all(key != int(target) for key, _ in radio.systems())
                except (ScannerError, OSError):
                    removed = False
                if removed:
                    raise ScannerError(f"The incomplete new system was removed. ({error})") from error
            raise ScannerError(f"Verified {completed} of {len(work)} sites in {plan['title']!r}. "
                               f"Reload the destination to check for partial programming. ({error})") from error
        return {"action": "copy-sites", "title": plan["title"], "copied": len(work),
                **({"created": True} if created else {})}
    if operation["action"] == "copy-groups":
        source_id = operation["selection"]["system"]
        source = get_system(radio, source_id)
        if system_summary(source_id, source)["protected"]:
            raise ScannerError("The source system is protected or did not report its protection status")
        plan, work = copy_group_selection(radio, operation, source)
        if plan != expected:
            raise ScannerError("The scanner data changed after preview. Review a new preview before writing.")
        completed = 0
        for item, (kind, rows) in zip(plan["groups"], work):
            try:
                group = item["group"]
                if group is None:
                    group = create_copy_group(radio, operation["values"]["system"], item["title"])
                apply_copy(radio, rows, kind, group)
            except (ScannerError, OSError) as error:
                raise ScannerError(f"Finished {completed} of {len(work)} groups. "
                                   f"Stopped at “{item['title']}”. Reload the destination. ({error})") from error
            completed += 1
        return {"action": "copy-groups", "title": plan["title"],
                "created": plan["new_groups"], "copied": plan["copies"]}
    plan = prepare_operation(radio, operation)
    if plan != expected:
        raise ScannerError("The scanner data changed after preview. Review a new preview before writing.")
    if plan["action"] == "delete-systems":
        keys = {row["index"] for row in plan["rows"]}
        acknowledged = 0
        try:
            for row in plan["rows"]:
                radio.set("DSY", row["index"])
                acknowledged += 1
            remaining = keys & {index for index, _ in radio.systems()}
            if remaining:
                raise ScannerError(f"The scanner still lists {len(remaining)} selected system(s).")
        except (ScannerError, OSError) as error:
            raise ScannerError(f"The scanner acknowledged {acknowledged} of {len(keys)} system deletions. "
                               f"Read saved systems again before retrying. {error}") from error
        return {"action": plan["action"], "deleted": len(keys)}
    if plan["action"] == "edit-system":
        for write in plan["writes"]:
            try:
                save_details(radio, write)
            except (ScannerError, OSError) as error:
                raise ScannerError(f"Some system settings may have changed. Reload the system. {error}") from error
        return {"action": plan["action"], "title": plan["title"]}
    if plan["action"] == "delete":
        delete_record(radio, operation["selection"])
    elif plan["action"] == "delete-frequencies":
        delete_frequencies(radio, operation["selection"], plan)
    elif plan["action"] in ("delete-channels", "delete-sites", "delete-talkgroups"):
        delete_overview_entries(radio, operation["selection"]["system"], plan)
    elif plan["action"] == "rename":
        selected = operation["selection"]
        command, count = ("SIN", 22) if plan["kind"] == "system" else (
            ("SIF", SITE_SET_FIELDS + 1) if selected["section"] == "sites" else ("GIN", 8)
        )
        radio.set(command, plan["index"], plan["after"], *[""] * (count - 2))
        if radio.ask(command, plan["index"], minimum=2)[1].strip() != plan["after"]:
            raise ScannerError("The scanner returned a different name after saving")
    elif plan["action"] == "save-band-plan":
        save_band_plan(radio, plan)
    elif plan["action"] == "save-details":
        save_details(radio, plan)
    elif plan["action"] == "save-site-keys":
        save_site_keys(radio, plan)
    else:
        save_row(radio, plan)
    return {"action": plan["action"], "title": plan.get("title") or plan.get("container") or plan["after"]}


def save_row(radio, plan):
    kind = plan["kind"]
    command, allocate, _, minimum, _, _ = ROWS[kind]
    after, before = plan["after"], plan["before"] or {}
    key = plan["index"] or radio.allocate(allocate, plan["container_index"])

    def changed(field, transform=str):
        value = after[field]
        return "" if field in before and before[field] == value else transform(value)

    recording = changed("recording", int) if "recording" in after else ""
    if kind == "dmr_frequency":
        fields = (frequency(after["mhz"]), str(after["lcn"]), str(int(after["locked"])), "", "", "", "", str(after["color"]))
        write_dmr_frequency(radio, key, plan["system_index"], plan["container_index"], fields)
        return
    if kind.endswith("frequency"):
        lcn = changed("lcn") if "lcn" in after else ""
        volume = changed("volume_offset") if "volume_offset" in after else ""
        tag = changed("number_tag", lambda value: value.upper()) if "number_tag" in after else ""
        radio.set(command, key, changed("mhz", frequency), lcn, changed("locked", int),
                  recording, tag, volume, "", "")
    elif kind == "channel":
        args = [changed("name"), changed("mhz", frequency), changed("modulation"),
                "", "", changed("locked", int), changed("priority", int), "", "", "", "",
                changed("audio", AUDIO.__getitem__), *[""] * 5]
        apply_channel_options(args, {field: value for field, value in after.items()
                                     if field in CHANNEL_OPTION_FIELDS and before.get(field) != value})
        radio.set(command, key, *args)
    else:
        def to_wire(value):
            if plan["hex_ids"]:
                return f"{value:X}"
            if plan["edacs_afs"]:
                return f"{value // 128:02d}-{value % 128:03o}"
            return str(value)

        audio = changed("audio", AUDIO.__getitem__) if "audio" in after else ""
        slot = changed("tdma_slot") if "tdma_slot" in after else ""
        args = [changed("name"), changed("id", to_wire), changed("locked", int),
                changed("priority", int), "", "", recording, audio, "", "", "", "", slot]
        apply_channel_options(args, {field: value for field, value in after.items()
                                     if field in TALKGROUP_SETTINGS and before.get(field) != value}, TALKGROUP_SETTINGS)
        radio.set(command, key, *args)
    if "tdma_slot" in after:
        minimum = max(minimum, 17)
    elif "recording" in after:
        minimum = max(minimum, 11 if kind.endswith("talkgroup") else 8)
    result = row_summary(int(key), radio.ask(command, key, minimum=minimum), kind,
                         hex_ids=plan["hex_ids"], system_type=plan["system_type"])
    if kind == "channel" and after["modulation"] == "AUTO" and result["modulation"] in MODES:
        result["modulation"] = "AUTO"
    if any(result.get(field) != value for field, value in after.items()):
        raise ScannerError("The scanner returned different values after writing the row. Reload it to check.")
