"""P25 Standard configuration, USB programming, and inventory."""
from decimal import Decimal, ROUND_HALF_UP
import re

from scanner import ScannerError, display_mhz, frequency, name

DELAY = (-10, -5, -2, 0, 1, 2, 5, 10, 30)
# TRN replies start with 20 settings and reserved fields before the list links.
TRN_GROUP_BOUNDS = slice(20, 22)
TRN_ID_FORMAT = 24
TRN_FIELD_COUNT = 29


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


def validate_talkgroup(data):
    fields(data, "Talkgroup", ("id", "name"),
           ("priority", "lockout", "number_tag", "volume_offset", "alert_tone", "alert_level"))
    return {
        "id": integer(data["id"], "Talkgroup ID", 1, 65535), "name": label(data["name"]),
        "priority": boolean(data, "priority"), "lockout": boolean(data, "lockout"),
        "number_tag": number_tag(data),
        "volume_offset": integer(data.get("volume_offset", 0), "volume_offset", -3, 3),
        "alert_tone": integer(data.get("alert_tone", 0), "alert_tone", 0, 9),
        "alert_level": integer(data.get("alert_level", 0), "alert_level", 0, 15),
    }


def validate_group(data):
    fields(data, "Talkgroup list", ("name", "talkgroups"), ("quick_key", "lockout"))
    talkgroups = [validate_talkgroup(item) for item in entries(data["talkgroups"], "Talkgroups", 500)]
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


def wire_key(value):
    return "." if value is None else value


def wire_tag(value):
    return "NONE" if value is None else value


def verify_name(radio, command, index, position, expected):
    if radio.ask(command, index, minimum=position + 1)[position].strip() != expected:
        raise ScannerError(f"{command}: {expected!r} did not match scanner readback")


def program_p25(radio, config):
    system_name = config["name"]
    if any(record[1].strip().casefold() == system_name.casefold() for _, record in radio.systems()):
        raise ScannerError(f"A system named {system_name!r} already exists")

    system = radio.allocate("CSY", "P25S", 0)
    radio.set("SIN", system, system_name, "", "", "", config["delay_seconds"], *([""] * 12),
              wire_tag(config["number_tag"]), "",
              "" if config["digital_agc"] is None else int(config["digital_agc"]), "")
    verify_name(radio, "SIN", system, 1, system_name)
    radio.set("TRN", system, int(config["id_search"]), *([""] * 19), 0, "", "", "",
              int(config["priority_id_scan"]))
    trunk = radio.ask("TRN", system, minimum=TRN_FIELD_COUNT)
    if trunk[0] != str(int(config["id_search"])) or trunk[TRN_ID_FORMAT] != "0":
        raise ScannerError("TRN: ID Scan/Search or decimal talkgroup format did not match readback")

    staged_sites = []
    for site in config["sites"]:
        index = radio.allocate("AST", system, "")
        set_site(radio, index, site, True)
        verify_site(radio, index, site, locked=True)
        for item in site["frequencies"]:
            channel = radio.allocate("ACC", index)
            code = frequency(item["serial_mhz"])
            radio.set("TFQ", channel, code, "", 0, "", "", "", "", "")
            readback = radio.ask("TFQ", channel)
            if readback[0] != code:
                # A radio may report the adjacent 100 Hz bin for a sub-bin channel.
                adjacent = (int(readback[0]) == int(code) + 1
                            if re.fullmatch(r"[0-9]{8}", readback[0]) else False)
                if not adjacent or Decimal(item["mhz"]) == Decimal(item["serial_mhz"]):
                    raise ScannerError(f"TFQ: {item['mhz']} MHz did not match scanner readback")
        staged_sites.append((index, site))

    for group in config["groups"]:
        index = radio.allocate("AGT", system)
        radio.set("GIN", index, group["name"], wire_key(group["quick_key"]),
                  int(group["lockout"]), "", "", "", "")
        verify_name(radio, "GIN", index, 1, group["name"])
        for talkgroup in group["talkgroups"]:
            channel = radio.allocate("ACT", index)
            radio.set("TIN", channel, talkgroup["name"], talkgroup["id"], int(talkgroup["lockout"]),
                      int(talkgroup["priority"]), talkgroup["alert_tone"], talkgroup["alert_level"],
                      "", "", wire_tag(talkgroup["number_tag"]), "", "", talkgroup["volume_offset"], "")
            readback = radio.ask("TIN", channel, minimum=2)
            if (readback[0].strip() != talkgroup["name"] or
                    not re.fullmatch(r"[0-9]+", readback[1]) or int(readback[1]) != talkgroup["id"]):
                raise ScannerError(f"TIN: talkgroup {talkgroup['id']} did not match scanner readback")

    for index, site in staged_sites:
        set_site(radio, index, site, site["lockout"])
        if has_site_options(site):
            verify_site(radio, index, site, locked=site["lockout"])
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
            site["attenuation"] or site["modulation"] != "AUTO" or site["lockout"])


def set_site(radio, index, site, locked):
    radio.set("SIF", index, site["name"], wire_key(site["quick_key"]), site["hold_seconds"],
              int(locked), site["modulation"], int(site["attenuation"]), 1, "", "",
              wire_key(site["startup_key"]), *wire_location(site.get("location")), *[""] * 5)


def verify_site(radio, index, site, *, locked, system=None):
    expected = {1: (site["name"], "name")}
    if system is not None:
        expected[12] = (str(system), "parent system")
    if has_site_options(site) or system is not None:
        expected[4] = (str(int(locked)), "lockout")
    if site["quick_key"] is not None:
        expected[2] = (str(site["quick_key"]), "quick key")
    if site["attenuation"]:
        expected[6] = ("1", "attenuation")
    if site["modulation"] != "AUTO":
        expected[5] = (site["modulation"], "modulation")
    location = wire_location(site.get("location"))
    if site.get("location") is not None:
        expected.update({offset: (value, field) for offset, (value, field) in
                         enumerate(zip(location, ("latitude", "longitude", "range", "GPS enable")), 17)})
    reply = radio.ask("SIF", index, minimum=max(expected) + 1)
    for field, (value, label) in expected.items():
        actual = reply[field].strip()
        if field in (2, 19) and actual.isascii() and actual.isdecimal():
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
