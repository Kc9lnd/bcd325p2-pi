"""Read and edit the site frequencies of existing MotoTRBO systems."""
import re

from scanner import Rejected, ScannerError, display_mhz, frequency, name
from trunk import (
    SITE_SET_FIELDS, entries, fields, frequency_entry, has_site_options, integer,
    read_color_code, set_site, validate_site_options, verify_site,
)

MOTO_TRBO = "TRBO"
RAW_COLOR_SENTINEL = "4351"


def index(value, label):
    return integer(value, label, 1, 65535)


def dmr_system(radio, system_index):
    for item_index, data in radio.systems():
        if item_index == system_index and data[0] == MOTO_TRBO:
            return data
    raise ScannerError("The selected MotoTRBO system is no longer on the scanner. Read the systems again.")


def read_systems(radio):
    return {"systems": [{"index": key, "name": data[1]} for key, data in radio.systems()
                        if data[0] == MOTO_TRBO]}


def read_sites(radio, system_index):
    data = dmr_system(radio, system_index)
    sites = [{"index": key, "name": site[1], "quick_key": site[2]}
             for key, site in radio.chain("SIF", *data[13:15], 11, 15)]
    return {"name": data[1], "sites": sites}


def row_from_reply(channel_index, reply, *, preserve_raw_color=False):
    if len(reply) not in (11, 12):
        raise ScannerError(f"TFQ: unexpected MotoTRBO field count ({len(reply)}) at memory index {channel_index}")
    # Some replies omit the reserved slot before color and end in an empty field.
    color_field = reply[10] if len(reply) == 12 and not reply[11].strip() else reply[-1]
    code, lcn, color = reply[0], reply[1].strip(), color_field.strip().upper()
    if not re.fullmatch(r"[0-9]{8}", code) or not re.fullmatch(r"[0-9]{1,4}", lcn) or int(lcn) > 4094:
        raise ScannerError(f"TFQ: frequency or LCN unavailable at memory index {channel_index}")
    try:
        if preserve_raw_color and color in (RAW_COLOR_SENTINEL, "10FF"):
            color = RAW_COLOR_SENTINEL
        else:
            color = read_color_code(color)
    except ScannerError as error:
        raise ScannerError(f"TFQ: color code unavailable at memory index {channel_index} (scanner reported {color or 'blank'})") from error
    return {"index": channel_index, "mhz": display_mhz(code), "lcn": int(lcn), "color": color}


def write_dmr_frequency(radio, index, system, site, fields, *, adjacent_code=None):
    code, lcn, lockout, _, _, _, _, color = fields
    if color == "SRCH":
        candidates = (color,)
    elif color == RAW_COLOR_SENTINEL:
        candidates = (color, "10FF", "SRCH")
    else:
        encoded = 0x1000 + int(color)
        candidates = (color, f"{encoded:X}", str(encoded))

    allowed_codes = (code, adjacent_code)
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
        if reply[0] not in allowed_codes or not reply[1].isdigit() or int(reply[1]) != int(lcn):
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
    saved = row_from_reply(index, reply, preserve_raw_color=True)
    if reply[0] not in allowed_codes or (str(saved["lcn"]), reply[2], str(saved["color"])) != (lcn, lockout, color):
        raise ScannerError(f"TFQ: record {index} did not confirm its saved settings.")


def read_site(radio, system_index, site_index):
    bounds = dmr_system(radio, system_index)[13:15]
    for key, site in radio.chain("SIF", *bounds, 11, 15):
        if key != site_index:
            continue
        if site[12] != str(system_index):
            raise ScannerError("The site no longer belongs to this system. Read the systems again.")
        rows = []
        for channel, reply in radio.chain("TFQ", *site[13:15], 4, 11):
            if reply[5:7] != [str(system_index), str(site_index)]:
                raise ScannerError("A frequency no longer belongs to this site. Read the site again.")
            rows.append(row_from_reply(channel, reply))
        return {"index": site_index, "name": site[1], "frequencies": rows}
    raise ScannerError("The selected site is no longer on this system. Read the sites again.")


def validate_row(data, existing=False):
    keys = ("mhz", "lcn", "color")
    fields(data, "Frequency", (*keys, "index") if existing else keys, ())
    color = data["color"]
    if color != "SRCH":
        color = integer(color, "Color code", 0, 15)
    item = frequency_entry(data["mhz"])
    result = {
        "mhz": item["serial_mhz"], "lcn": integer(data["lcn"], "LCN", 0, 4094),
        "color": color,
    }
    if existing:
        result["index"] = index(data["index"], "Frequency index")
    return result


def validate_update(data):
    fields(data, "DMR update", ("system", "site", "changes"), ("site_name", "site_options"))
    system = index(data["system"], "System index")
    site = data["site"]
    site_options = None
    if site is None:
        raw = data.get("site_name")
        if not isinstance(raw, str):
            raise ValueError("Enter a name for the new site")
        site_name = name(raw)
        options = validate_site_options(data.get("site_options", {}))
        if has_site_options(options):
            site_options = options
    else:
        if "site_options" in data:
            raise ValueError("Site options are only accepted when creating a new site")
        site = index(site, "Site index")
        site_name = None
    changes = []
    seen = set()
    for change in entries(data["changes"], "Frequency changes", 1000):
        fields(change, "Change", ("before", "after"), ())
        before = None if change["before"] is None else validate_row(change["before"], existing=True)
        if before is not None:
            if site is None or before["index"] in seen:
                raise ValueError("A saved frequency can only be updated once on its existing site")
            seen.add(before["index"])
        after = validate_row(change["after"])
        if before is None or any(before[key] != value for key, value in after.items()):
            changes.append((before, after))
    if not changes:
        raise ValueError("Enter at least one frequency change")
    return system, site, site_name, changes, site_options


def get_plan(radio, update):
    system_index, site_index, new_name, changes, site_options = update
    if site_index is None:
        info = read_sites(radio, system_index)
        if any(site["name"].strip().casefold() == new_name.casefold() for site in info["sites"]):
            raise ScannerError("A site with this name already exists. Select it to edit its frequencies.")
        current = {}
        site_name = new_name
    else:
        site = read_site(radio, system_index, site_index)
        current = {item["index"]: item for item in site["frequencies"]}
        site_name = site["name"]
    preview = []
    target_mhz = set()
    existing_mhz = {item["mhz"]: item["index"] for item in current.values()}
    for before, after in changes:
        key = before["index"] if before else None
        if before and before != current.get(key):
            raise ScannerError("The site changed since you opened it. Read the site again before saving.")
        frequency_mhz = after["mhz"]
        if frequency_mhz in target_mhz or (frequency_mhz in existing_mhz
                                           and existing_mhz[frequency_mhz] != key):
            raise ScannerError(f"{frequency_mhz} MHz would conflict with another frequency on this site.")
        target_mhz.add(frequency_mhz)
        preview.append({"before": before, "after": after})
    plan = {"site": site_name, "new_site": site_index is None, "changes": preview}
    if site_options is not None:
        plan["site_options"] = site_options
    return plan


def apply_update(radio, update, expected_plan):
    plan = get_plan(radio, update)
    if plan != expected_plan:
        raise ScannerError("The current plan differs from the preview. Preview the changes again.")
    system_index, site_index, new_name, changes, site_options = update
    if site_index is None:
        site_index = radio.allocate("AST", system_index, "")
        if site_options is None:
            radio.set("SIF", site_index, new_name, "", "", 1, *[""] * (SITE_SET_FIELDS - 4))
        else:
            set_site(radio, site_index, {"name": new_name, **site_options}, True)
        site_reply = radio.ask("SIF", site_index, minimum=13)
        if site_reply[1].strip() != new_name or site_reply[4] != "1" or site_reply[12] != str(system_index):
            raise ScannerError("New MotoTRBO site did not match the saved name, lockout, or system")
    for before, after in changes:
        channel = before["index"] if before else radio.allocate("ACC", site_index)
        code = frequency(after["mhz"]) if before is None or before["mhz"] != after["mhz"] else ""
        lcn = after["lcn"] if before is None or before["lcn"] != after["lcn"] else ""
        color = after["color"] if before is None or before["color"] != after["color"] else ""
        radio.set("TFQ", channel, code, lcn, "", "", "", "", "", color)
        actual = row_from_reply(int(channel), radio.ask("TFQ", channel, minimum=11))
        if any(actual[key] != value for key, value in after.items()):
            raise ScannerError(f"TFQ: {after['mhz']} MHz, LCN, or color code did not match readback")
    if site_options is not None:
        settings = {"name": new_name, **site_options}
        verify_site(radio, site_index, settings, locked=True, system=system_index)
    if new_name is not None and not (site_options and site_options["lockout"]):
        radio.set("SIF", site_index, "", "", "", 0, *[""] * (SITE_SET_FIELDS - 4))
        if radio.ask("SIF", site_index, minimum=5)[4] != "0":
            raise ScannerError("The new site was saved, but the scanner did not confirm it was unlocked")
    return {"site": plan["site"], "index": int(site_index), "saved": len(changes)}
