"""Trunked system configuration, USB programming, and inventory."""
from decimal import Decimal, ROUND_HALF_UP
import re

from scanner import (AUDIO, TALKGROUP_SETTINGS, ScannerError, apply_channel_options, display_mhz,
                     frequency, name, read_channel_options, validate_channel_options)

DELAY = (-10, -5, -2, 0, 1, 2, 5, 10, 30)
# TRN replies start with 20 settings and reserved fields before the list links.
TRN_GROUP_BOUNDS = slice(20, 22)
TRN_ID_FORMAT = 24
TRN_FIELD_COUNT = 29
TRN_NAC = 27
TRN_PRIORITY = 28
NAC = re.compile(r"(?:[0-9A-F]{1,3}|SRCH)")
TRUNK_TYPES = {
    "P25S": "P25 Standard", "P25F": "P25 One-Frequency Trunk",
    "MOT": "Motorola Type II", "EDC": "EDACS Wide/Narrow", "EDS": "EDACS SCAT",
    "LTR": "LTR", "TRBO": "MotoTRBO DMR", "DMR": "DMR One-Frequency Trunk",
}
TRUNK_LCN_LIMITS = {"EDC": 30, "LTR": 20, "TRBO": 4094}
DMR_TYPES = ("TRBO", "DMR")


def fields(data, label, required, optional):
    if not isinstance(data, dict):
        raise ValueError(f"{label} must be an object")
    missing = set(required) - data.keys()
    unknown = data.keys() - set(required) - set(optional)
    if missing or unknown:
        raise ValueError(f"{label}: " + ", ".join(
            [f"missing {key}" for key in sorted(missing)] +
            [f"unknown field {key}" for key in sorted(unknown)]
        ))
    return data


def integer(value, label, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be an integer from {low} to {high}")
    return value


def boolean(data, key, default=False):
    value = data.get(key, default)
    if type(value) is not bool:
        raise ValueError(f"{key} must be true or false")
    return value


def option(data, key, choices, default):
    value = data.get(key, default)
    if value not in choices or type(value) is not type(default):
        raise ValueError(f"{key} must be one of {', '.join(map(str, choices))}")
    return value


def label(value):
    if not isinstance(value, str):
        raise ValueError("Names must be text")
    return name(value)


def entries(value, key, maximum, minimum=1):
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ValueError(f"{key} must have {minimum} to {maximum} entries")
    return value


def quick_key(data, maximum):
    value = data.get("quick_key")
    return None if value is None else integer(value, "quick_key", 0, maximum)


def number_tag(data):
    value = data.get("number_tag")
    return None if value is None else integer(value, "number_tag", 0, 999)


def require_unique(items, key, description):
    values = [str(item[key]).casefold() for item in items]
    if len(values) != len(set(values)):
        raise ValueError(f"Duplicate {description}")


def frequency_entry(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,6})?", value):
        raise ValueError("Each site frequency must be a quoted MHz value with up to six decimals")
    mhz = Decimal(value)
    wire_mhz = f"{Decimal(int(mhz * 10000)) / 10000:.4f}"
    code = frequency(wire_mhz)
    return {"mhz": value, "serial_mhz": display_mhz(code)}


SITE_SET_FIELDS = 19  # Does not include the site index.
SITE_OPTIONS = ("quick_key", "hold_seconds", "lockout", "modulation", "attenuation",
                "startup_key", "location")


def site_decimal(value, label, maximum):
    if not isinstance(value, str) or not re.fullmatch(r"-?[0-9]{1,3}(?:\.[0-9]{1,8})?", value):
        raise ValueError(f"Enter {label} as a decimal number")
    number = Decimal(value)
    if abs(number) > maximum:
        raise ValueError(f"{label} must be between {-maximum} and {maximum}")
    return number


def validate_location(data):
    if data is None:
        return None
    fields(data, "Site location", ("latitude", "longitude", "range"), ("enabled",))
    latitude = site_decimal(data["latitude"], "latitude", 90)
    longitude = site_decimal(data["longitude"], "longitude", 180)
    distance = site_decimal(data["range"], "range", 125)
    if distance < Decimal("0.5") or distance % Decimal("0.5"):
        raise ValueError("Site range must be 0.5 to 125 in steps of 0.5")
    return {"latitude": str(latitude), "longitude": str(longitude), "range": str(distance),
            "enabled": boolean(data, "enabled", True)}


def validate_site_options(data):
    fields(data, "Site options", (), SITE_OPTIONS)
    startup = data.get("startup_key")
    return {
        "quick_key": quick_key(data, 99),
        "hold_seconds": integer(data.get("hold_seconds", 0), "hold_seconds", 0, 255),
        "lockout": boolean(data, "lockout"),
        "modulation": option(data, "modulation", ("AUTO", "FM", "NFM"), "AUTO"),
        "attenuation": boolean(data, "attenuation"),
        "startup_key": None if startup is None else integer(startup, "startup_key", 0, 9),
        "location": validate_location(data.get("location")),
    }


def validate_site(data):
    fields(data, "Site", ("name", "frequencies_mhz"), SITE_OPTIONS)
    frequencies = [frequency_entry(value) for value in entries(data["frequencies_mhz"], "Site frequencies", 1000)]
    require_unique(frequencies, "serial_mhz", "site frequency at serial resolution")
    options = validate_site_options({key: data[key] for key in SITE_OPTIONS if key in data})
    return {"name": label(data["name"]), "frequencies": frequencies, **options}


def p25_nac(value):
    value = value.strip().upper() if isinstance(value, str) else ""
    if value == "SEARCH":
        value = "SRCH"
    if not NAC.fullmatch(value):
        raise ValueError("Enter Search or a hexadecimal NAC from 000 to FFF")
    return value if value == "SRCH" else value.zfill(3)


def read_color_code(raw):
    raw = raw.strip().upper()
    if raw == "SRCH":
        return raw
    if re.fullmatch(r"100[0-9A-F]", raw):
        return int(raw[-1], 16)
    if re.fullmatch(r"[0-9]{1,4}", raw):
        value = int(raw)
        if 0x1000 <= value <= 0x100F:
            value -= 0x1000
        if 0 <= value <= 15:
            return value
    raise ScannerError("TFQ: color code unavailable")


def trunk_id(value, kind):
    if kind == "LTR":
        if isinstance(value, str) and re.fullmatch(r"[01]-(0[1-9]|1[0-9]|20)-[0-9]{3}", value):
            if int(value[-3:]) <= 254:
                return value
        raise ValueError("Enter an LTR talkgroup as area-home repeater-group, such as 0-01-101")
    maximum = 2047 if kind == "EDC" else 16777215 if kind in DMR_TYPES else 65535
    return integer(value, "Talkgroup ID", 1, maximum)


def validate_talkgroup(data, kind="P25S"):
    optional = ("priority", "lockout", *TALKGROUP_SETTINGS)
    fields(data, "Talkgroup", ("id", "name"), (*optional, "audio") if kind == "MOT" else optional)
    light = validate_channel_options({key: data[key] for key in ("alert_color", "alert_pattern") if key in data}, "all")
    return {
        "id": trunk_id(data["id"], kind), "name": label(data["name"]),
        "priority": boolean(data, "priority"), "lockout": boolean(data, "lockout"),
        "number_tag": number_tag(data),
        "volume_offset": integer(data.get("volume_offset", 0), "volume_offset", -3, 3),
        "alert_tone": integer(data.get("alert_tone", 0), "alert_tone", 0, 9),
        "alert_level": integer(data.get("alert_level", 0), "alert_level", 0, 15),
        **({"audio": option(data, "audio", AUDIO, "all")} if "audio" in data else {}), **light,
    }


def validate_group(data, kind="P25S"):
    fields(data, "Talkgroup list", ("name", "talkgroups"), ("quick_key", "lockout"))
    talkgroups = [validate_talkgroup(item, kind) for item in entries(data["talkgroups"], "Talkgroups", 500)]
    require_unique(talkgroups, "id", "talkgroup ID within a group")
    return {"name": label(data["name"]), "talkgroups": talkgroups,
            "quick_key": quick_key(data, 9), "lockout": boolean(data, "lockout")}


def validate_p25(data):
    fields(data, "P25 system", ("name", "sites"),
           ("groups", "id_search", "priority_id_scan", "delay_seconds", "number_tag", "digital_agc"))
    sites = [validate_site(site) for site in entries(data["sites"], "Sites", 256)]
    groups = [validate_group(group) for group in entries(data.get("groups", []), "Groups", 20, 0)]
    require_unique(sites, "name", "site name")
    require_unique(groups, "name", "talkgroup list name")
    if sum(len(group["talkgroups"]) for group in groups) > 500:
        raise ValueError("A trunked system supports up to 500 talkgroup entries")
    if sum(len(site["frequencies"]) for site in sites) > 1000:
        raise ValueError("Use at most 1,000 site frequencies per import")
    id_search = boolean(data, "id_search")
    if not groups and not id_search:
        raise ValueError("Provide a talkgroup list or enable ID Search")
    return {
        "name": label(data["name"]), "sites": sites, "groups": groups,
        "id_search": id_search, "priority_id_scan": boolean(data, "priority_id_scan"),
        "delay_seconds": option(data, "delay_seconds", DELAY, 2), "number_tag": number_tag(data),
        "digital_agc": None if "digital_agc" not in data else boolean(data, "digital_agc"),
    }


def validate_trunk_site(data, kind):
    options = (*SITE_OPTIONS, "edacs_type") if kind == "EDC" else SITE_OPTIONS
    fields(data, "Site", ("name", "frequencies"), options)
    rows = entries(data["frequencies"], "Site frequencies", 1 if kind == "EDS" else 1000)
    required = ("mhz", "lcn") if kind in TRUNK_LCN_LIMITS else ("mhz",)
    optional = ("color",) if kind in DMR_TYPES else ()
    for row in rows:
        fields(row, "Frequency", required, optional)
    site = validate_site({key: value for key, value in data.items() if key in ("name", *SITE_OPTIONS)}
                         | {"frequencies_mhz": [row["mhz"] for row in rows]})
    for row, frequency in zip(rows, site["frequencies"]):
        if kind in TRUNK_LCN_LIMITS:
            frequency["lcn"] = integer(row["lcn"], "LCN", 0 if kind == "TRBO" else 1, TRUNK_LCN_LIMITS[kind])
        if kind in DMR_TYPES:
            color = row.get("color", "SRCH")
            frequency["color"] = color if color == "SRCH" else integer(color, "Color code", 0, 15)
    # LCN 0 is Unassigned for MotoTRBO and can occur on more than one frequency.
    require_unique([row for row in site["frequencies"] if row.get("lcn")], "lcn", "LCN in a site")
    if kind == "EDC":
        site["edacs_type"] = option(data, "edacs_type", ("WIDE", "NARROW"), "WIDE")
    return site


def validate_trunk(data):
    fields(data, "Trunked system", ("type", "name", "sites"), ("id_search", "groups", "number_tag", "p25_nac", "priority_id_scan"))
    kind = data["type"]
    if not isinstance(kind, str) or kind not in TRUNK_TYPES:
        raise ValueError("Choose a supported trunked system type")
    if "p25_nac" in data and kind != "P25F":
        raise ValueError("P25 NAC is a system setting for P25 One-Frequency Trunk")
    priority = boolean(data, "priority_id_scan")
    if priority and kind not in ("P25S", "MOT"):
        raise ValueError("Priority ID Scan is available here for P25 Standard and Motorola Type II")
    sites = [validate_trunk_site(site, kind)
             for site in entries(data["sites"], "Sites", 1 if kind == "EDS" else 256)]
    groups = [validate_group(group, kind)
              for group in entries(data.get("groups", []), "Groups", 0 if kind == "EDS" else 20, 0)]
    require_unique(sites, "name", "site name")
    require_unique(groups, "name", "talkgroup list name")
    if sum(len(site["frequencies"]) for site in sites) > 1000:
        raise ValueError("Use at most 1,000 site frequencies per system")
    if sum(len(group["talkgroups"]) for group in groups) > 500:
        raise ValueError("A trunked system supports up to 500 talkgroup entries")
    id_search = boolean(data, "id_search")
    if kind != "EDS" and not groups and not id_search:
        raise ValueError("Provide a talkgroup list or enable ID Search")
    return {"type": kind, "type_name": TRUNK_TYPES[kind], "name": label(data["name"]),
            "sites": sites, "groups": groups, "id_search": id_search, "number_tag": number_tag(data),
            "delay_seconds": 2, "digital_agc": None, "priority_id_scan": priority,
            **({"p25_nac": p25_nac(data.get("p25_nac", "SRCH"))} if kind == "P25F" else {})}


def wire_key(value):
    return "." if value is None else value


def wire_tag(value):
    return "NONE" if value is None else value


def verify_name(radio, command, index, position, expected):
    if radio.ask(command, index, minimum=position + 1)[position].strip() != expected:
        raise ScannerError(f"{command}: {expected!r} did not match scanner readback")


def set_trunk_options(radio, system, kind, config):
    args = [""] * 25
    args[0] = int(config["id_search"])
    if kind in ("P25S", "P25F", "MOT"):
        args[20] = 0  # Decimal Motorola/P25 talkgroup IDs.
        if kind != "P25F":
            args[24] = int(config["priority_id_scan"])
    if kind == "EDC":
        args[3] = 0  # Decimal EDACS talkgroup IDs.
    if kind == "P25F":
        args[23] = config["p25_nac"]
    radio.set("TRN", system, *args)
    reply = radio.ask("TRN", system, minimum=TRN_FIELD_COUNT)
    if reply[0] != str(args[0]) or (args[20] != "" and reply[TRN_ID_FORMAT] != "0") or (kind == "EDC" and reply[3] != "0"):
        raise ScannerError("TRN: ID Scan/Search or decimal talkgroup format did not match readback")
    if config["priority_id_scan"] and reply[TRN_PRIORITY] != "1":
        raise ScannerError("TRN: Priority ID Scan did not match scanner readback")
    if kind == "P25F":
        try:
            actual = p25_nac(reply[TRN_NAC])
        except ValueError as error:
            raise ScannerError("TRN: scanner did not report a P25 NAC setting") from error
        if actual != config["p25_nac"]:
            raise ScannerError("TRN: P25 NAC did not match scanner readback")


def program_trunk_frequency(radio, site, item, *, system=None, kind=None):
    channel = radio.allocate("ACC", site)
    code = frequency(item["serial_mhz"])
    if kind == "TRBO":
        # Reuse the writer used by the memory editor and location profiles.
        from dmr import write_dmr_frequency

        adjacent_code = None
        if Decimal(item["mhz"]) != Decimal(item["serial_mhz"]):
            adjacent_code = f"{int(code) + 1:08d}"
        fields = (code, str(item["lcn"]), "0", "", "", "", "", str(item["color"]))
        write_dmr_frequency(radio, channel, system, site, fields, adjacent_code=adjacent_code)
        return
    radio.set("TFQ", channel, code, item.get("lcn", ""), 0, "", "", "", "", item.get("color", ""))
    reply = radio.ask("TFQ", channel, minimum=11 if "color" in item else 2 if "lcn" in item else 1)
    if reply[0] != code:
        # A radio may report the adjacent 100 Hz bin for a sub-bin channel.
        adjacent = re.fullmatch(r"[0-9]{8}", reply[0]) and int(reply[0]) == int(code) + 1
        if not adjacent or Decimal(item["mhz"]) == Decimal(item["serial_mhz"]):
            raise ScannerError(f"TFQ: {item['mhz']} MHz did not match scanner readback")
    if "lcn" in item and (not re.fullmatch(r"[0-9]{1,4}", reply[1]) or int(reply[1]) != item["lcn"]):
        raise ScannerError(f"TFQ: LCN for {item['mhz']} MHz did not match scanner readback")
    if "color" in item and read_color_code(reply[-1]) != item["color"]:
        raise ScannerError(f"TFQ: color code for {item['mhz']} MHz did not match scanner readback")


def program_p25(radio, config):
    return program_trunk(radio, config)


def program_trunk(radio, config):
    system_name = config["name"]
    systems = radio.systems()
    if len(systems) >= 500:
        raise ScannerError("The scanner is at the 500-system limit.")
    if any(record[1].strip().casefold() == system_name.casefold() for _, record in systems):
        raise ScannerError(f"A system named {system_name!r} already exists")

    kind = config.get("type", "P25S")
    system = radio.allocate("CSY", kind, 0)
    radio.set("SIN", system, system_name, "", "", "", config["delay_seconds"], *([""] * 12),
              wire_tag(config["number_tag"]), "",
              "" if config["digital_agc"] is None else int(config["digital_agc"]), "")
    record = radio.ask("SIN", system, minimum=15 if kind == "EDS" else 2)
    if record[0] != kind or record[1].strip() != system_name:
        raise ScannerError("SIN: new system type or name did not match scanner readback")
    if kind != "EDS":
        set_trunk_options(radio, system, kind, config)

    staged_sites = []
    for site in config["sites"]:
        if kind == "EDS":
            head, tail = record[13:15]
            if head != tail or not re.fullmatch(r"[1-9][0-9]*", head):
                raise ScannerError("SIN: scanner did not report the automatically created SCAT site")
            index = head
            site = {**site, "name": ""}
        else:
            index = radio.allocate("AST", system, "")
        set_site(radio, index, site, True)
        verify_site(radio, index, site, locked=True, system=system if kind != "P25S" else None)
        for item in site["frequencies"]:
            program_trunk_frequency(radio, index, item, system=system, kind=kind)
        staged_sites.append((index, site))

    for group in config["groups"]:
        index = radio.allocate("AGT", system)
        radio.set("GIN", index, group["name"], wire_key(group["quick_key"]),
                  int(group["lockout"]), "", "", "", "")
        verify_name(radio, "GIN", index, 1, group["name"])
        for talkgroup in group["talkgroups"]:
            channel = radio.allocate("ACT", index)
            args = [talkgroup["name"], talkgroup["id"], int(talkgroup["lockout"]), int(talkgroup["priority"]),
                    talkgroup["alert_tone"], talkgroup["alert_level"], "",
                    AUDIO[talkgroup["audio"]] if "audio" in talkgroup else "",
                    wire_tag(talkgroup["number_tag"]), "", "", talkgroup["volume_offset"], ""]
            light = {key: talkgroup[key] for key in ("alert_color", "alert_pattern") if key in talkgroup}
            apply_channel_options(args, light, TALKGROUP_SETTINGS)
            radio.set("TIN", channel, *args)
            expected = {key: str(talkgroup[key]) for key in TALKGROUP_SETTINGS
                        if talkgroup.get(key) not in (None, "", 0)}
            minimum = max([2, *(TALKGROUP_SETTINGS[key][1] + 1 for key in expected),
                           12 if "audio" in talkgroup else 2, 4 if talkgroup["priority"] else 2])
            readback = radio.ask("TIN", channel, minimum=minimum)
            saved = read_channel_options(readback, TALKGROUP_SETTINGS)
            if any(saved.get(key) != value for key, value in expected.items()):
                raise ScannerError(f"TIN: settings for talkgroup {talkgroup['id']} did not match readback")
            if "audio" in talkgroup and readback[11] != AUDIO[talkgroup["audio"]]:
                raise ScannerError(f"TIN: audio type for talkgroup {talkgroup['id']} did not match readback")
            if talkgroup["priority"] and readback[3] != "1":
                raise ScannerError(f"TIN: priority for talkgroup {talkgroup['id']} did not match readback")
            actual_id = readback[1].strip()
            if re.fullmatch(r"[0-9]+", actual_id):
                actual_id = int(actual_id)
            if readback[0].strip() != talkgroup["name"] or actual_id != talkgroup["id"]:
                raise ScannerError(f"TIN: talkgroup {talkgroup['id']} did not match scanner readback")

    for index, site in staged_sites:
        set_site(radio, index, site, site["lockout"])
        if has_site_options(site) or kind != "P25S":
            verify_site(radio, index, site, locked=site["lockout"], system=system if kind != "P25S" else None)
    return system


def wire_coordinate(decimal, digits, directions):
    value = Decimal(decimal)
    units = int((abs(value) * 360000).to_integral_value(rounding=ROUND_HALF_UP))
    degrees, remaining = divmod(units, 360000)
    minutes, seconds = divmod(remaining, 6000)
    return f"{degrees:0{digits}d}{minutes:02d}{seconds:04d}{directions[int(value < 0)]}"


def wire_location(location):
    if location is None:
        return ("", "", "", "")
    return (wire_coordinate(location["latitude"], 2, "NS"),
            wire_coordinate(location["longitude"], 3, "EW"),
            str(int(Decimal(location["range"]) * 2)), str(int(location["enabled"])))


def has_site_options(site):
    return (site["quick_key"] is not None or site["location"] is not None or
            site["attenuation"] or site["modulation"] != "AUTO" or site["lockout"] or
            site["hold_seconds"] or site["startup_key"] is not None)


def set_site(radio, index, site, locked):
    radio.set("SIF", index, site["name"], wire_key(site["quick_key"]), site["hold_seconds"],
              int(locked), site["modulation"], int(site["attenuation"]), 1, "", "",
              wire_key(site["startup_key"]), *wire_location(site.get("location")), "", "",
              site.get("edacs_type", ""), "", "")


def verify_site(radio, index, site, *, locked, system=None):
    expected = {1: (site["name"], "name")} if site["name"] else {}
    if system is not None:
        expected[12] = (str(system), "parent system")
    if has_site_options(site) or system is not None:
        expected[4] = (str(int(locked)), "lockout")
    if site["quick_key"] is not None:
        expected[2] = (str(site["quick_key"]), "quick key")
    if site["hold_seconds"]:
        expected[3] = (str(site["hold_seconds"]), "hold time")
    if site["startup_key"] is not None:
        expected[16] = (str(site["startup_key"]), "startup key")
    if site["attenuation"]:
        expected[6] = ("1", "attenuation")
    if site["modulation"] != "AUTO":
        expected[5] = (site["modulation"], "modulation")
    if "edacs_type" in site:
        expected[23] = (site["edacs_type"], "EDACS site type")
    location = wire_location(site.get("location"))
    if site.get("location") is not None:
        expected.update({offset: (value, field) for offset, (value, field) in
                         enumerate(zip(location, ("latitude", "longitude", "range", "GPS enable")), 17)})
    reply = radio.ask("SIF", index, minimum=max(expected) + 1)
    for field, (value, label) in expected.items():
        actual = reply[field].strip()
        if field in (2, 3, 16, 19) and actual.isascii() and actual.isdecimal():
            actual = str(int(actual))
        if actual != value:
            raise ScannerError(f"SIF: {site['name']} did not confirm {label}. "
                               "This firmware may not support that setting for the selected site type.")


def snapshot_sites(radio, bounds):
    for index, data in radio.chain("SIF", *bounds, 11, 15):
        site = {"index": index, "name": data[1], "site_fields": data, "frequencies": []}
        for channel, item in radio.chain("TFQ", *data[13:15], 4, 7):
            mhz = display_mhz(item[0]) if re.fullmatch(r"[0-9]{8}", item[0]) else None
            site["frequencies"].append({"index": channel, "frequency_mhz": mhz,
                                        "frequency_fields": item})
        yield site


def snapshot_p25(radio, system, bounds):
    trunk = radio.ask("TRN", system["index"], minimum=TRN_FIELD_COUNT)
    system.update(trunk_fields=trunk, sites=list(snapshot_sites(radio, bounds)), talkgroup_groups=[])
    for index, data in radio.chain("GIN", *trunk[TRN_GROUP_BOUNDS], 5, 9):
        group = {"index": index, "name": data[1], "group_fields": data, "talkgroups": []}
        for channel, item in radio.chain("TIN", *data[7:9], 7, 10):
            group["talkgroups"].append({"index": channel, "name": item[0], "id": item[1],
                                         "talkgroup_fields": item})
        system["talkgroup_groups"].append(group)
