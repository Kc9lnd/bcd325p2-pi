"""Import user-supplied RadioReference CSV and pasted table data."""
import csv
from decimal import Decimal
import io
import re
import unicodedata

from memory import containers, content_signature, get_rows, get_system, get_systems, system_summary
from scanner import ScannerError, validate_channel_options
from trunk import (
    TRN_FIELD_COUNT, TRN_ID_FORMAT, entries, fields, frequency_entry, integer, label,
    has_site_options, program_p25, program_trunk_frequency, set_site, trunk_id, validate_location, validate_p25, validate_site_options, verify_name, verify_site,
)

MAX_SOURCE_ROWS = 20000
FIELD_FREQUENCIES = re.compile(r"freq(?:uencies|uency|s)?(?:\s*[0-9]+)?(?:\s+mhz)?$")


def key(text):
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def scanner_label(text, fallback):
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    clean = " ".join(ascii_text.replace(",", " ").split())
    return clean[:16].strip() or fallback


def unique_scanner_label(text, fallback, labels):
    base = scanner_label(text, fallback)
    name = base
    suffix = 2
    while name.casefold() in labels:
        ending = f" {suffix}"
        name = base[:16 - len(ending)].strip() + ending
        suffix += 1
    labels.add(name.casefold())
    return name


# RadioReference can export bare quotes inside a talkgroup description.
QUOTED_CELL = r'"(?:[^"]|"")*"'
TALKGROUP_EXPORT_ROW = re.compile(
    rf'(\d+,[0-9a-fA-F]+,{QUOTED_CELL},{QUOTED_CELL},)"(.*)"(,{QUOTED_CELL},{QUOTED_CELL})'
)
TALKGROUP_EXPORT_HEADER = ["decimal", "hex", "alpha tag", "mode", "description", "tag", "category"]


def repair_description(line):
    match = TALKGROUP_EXPORT_ROW.fullmatch(line)
    if not match:
        return None
    start, description, end = match.groups()
    description = re.sub(r'"{1,2}', '""', description)
    return next(csv.reader([f'{start}"{description}"{end}'], strict=True))


def text_rows(text, *, repair_talkgroups=False):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Choose a CSV or paste a RadioReference table first.")
    source = io.StringIO(text.removeprefix("\ufeff"), newline="")
    lines = source.readlines()
    source.seek(0)
    # Safari and spreadsheet apps copy tables as tabs; exported files use commas.
    tabs = any("\t" in line for line in lines[:20])
    reader = csv.reader(source, delimiter="\t" if tabs else ",", strict=True)
    export = False
    while True:
        start = reader.line_num
        try:
            row = next(reader)
        except StopIteration:
            break
        except csv.Error as error:
            row = (repair_description(lines[start].rstrip("\r\n")) if export and reader.line_num == start + 1
                   and start < len(lines) else None)
            if row is None:
                raise ValueError(f"CSV row {start + 1}: {error}. Check the field quotes.") from error
        if reader.line_num > MAX_SOURCE_ROWS:
            raise ValueError("This table is too large. Copy a smaller selection.")
        values = [value.strip() for value in row]
        if any(values):
            if repair_talkgroups and not tabs and [key(value) for value in values] == TALKGROUP_EXPORT_HEADER:
                export = True
            yield reader.line_num, values


def column(headers, aliases, default=None):
    for alias in aliases:
        if alias in headers:
            return headers.index(alias)
    return default


def cell(row, index):
    return row[index] if index is not None and index < len(row) else ""


def source_integer(value, label, low, high):
    if not re.fullmatch(r"[0-9]{1,8}", value):
        raise ValueError(f"{label} must be an integer from {low} to {high}")
    return integer(int(value), label, low, high)


def site_frequencies(cells):
    # Some site tables show the LCN before a frequency or in parentheses after it.
    text = " ".join(re.sub(r"^[0-9]{1,4}\s+N/A$", "N/A", entry, flags=re.I) for entry in cells)
    text = re.sub(r"(?<![\w.])([0-9]{1,4})(?:\s*[:=]\s*|\s+)(\d{2,3}\.\d+)", r"\2(\1)", text)
    text = re.sub(r"(\d\.[0-9]+[cad*]?)\s+\(([0-9]{1,4})\)", r"\1(\2)", text, flags=re.I)
    text = re.sub(r"\(([0-9]{1,4})\)\s*(\d{2,3}\.\d+)", r"\2(\1)", text)
    tokens = [token for token in re.split(r"[\s,;|]+", text) if token]
    recorded = {}
    for token in tokens:
        if re.fullmatch(r"(?:N/A|0\.0+)(?:\([0-9]{1,4}\))?", token, re.I):
            continue
        match = re.fullmatch(r"(\d{2,3}\.\d{1,6})([cad*]?)(?:\(([0-9]{1,4})\))?", token, re.I | re.ASCII)
        if not match:
            raise ValueError(f"Unrecognized site frequency {token!r}. Use MHz values such as 851.0125c.")
        mhz, marker, lcn = match.groups()
        frequency_entry(mhz)
        index = Decimal(mhz), lcn
        entry = recorded.setdefault(index, {"mhz": mhz, "control": False})
        entry["control"] = entry["control"] or bool(marker)
        if marker and (marker.lower() != "a" or "control_role" not in entry):
            entry["control_role"] = "alternate" if marker.lower() == "a" else "control"
        if lcn is not None:
            entry["lcn"] = int(lcn)
    return list(recorded.values())


SITE_COLUMNS = {
    "latitude": ("lat", "latitude"),
    "longitude": ("lon", "long", "lng", "longitude"),
    "range": ("range", "radius", "gps range"),
    "enabled": ("gps enabled", "gps enable", "use gps", "location enabled"),
    "rfss": ("rfss",),
    "site_dec": ("site dec", "site decimal", "site id"),
    "site_hex": ("site hex",),
    "nac": ("site nac", "nac"),
    "county": ("county name", "county"),
    "quick_key": ("site quick key", "quick key"),
    "hold_seconds": ("hold seconds", "hold time"),
    "startup_key": ("startup key",),
    "modulation": ("modulation",),
    "attenuation": ("attenuation", "attenuator"),
    "lockout": ("lockout", "locked"),
    "edacs_type": ("edacs type", "edacs site type"),
}


def source_switch(value, label):
    values = {"on": True, "yes": True, "true": True, "1": True,
              "off": False, "no": False, "false": False, "0": False}
    if value.casefold() not in values:
        raise ValueError(f"{label} must be on or off")
    return values[value.casefold()]


def source_site_fields(row, columns):
    data = {name: cell(row, pos) for name, pos in columns.items()}
    data = {name: value for name, value in data.items() if value and value.upper() not in {"N/A", "-"}}
    gps = {name: data[name] for name in ("latitude", "longitude", "range") if name in data}
    warnings = []
    options = {}
    if gps or "enabled" in data:
        try:
            if len(gps) != 3:
                raise ValueError("latitude, longitude, and range are all required")
            gps["enabled"] = source_switch(data.get("enabled", "off"), "GPS enabled")
            options["location"] = validate_location(gps)
        except ValueError as error:
            warnings.append(f"GPS location skipped ({error})")
    for name, limit in (("quick_key", 99), ("hold_seconds", 255), ("startup_key", 9)):
        if name in data and data[name].upper() != "NONE":
            options[name] = source_integer(data[name], name.replace("_", " ").capitalize(), 0, limit)
    for name in ("attenuation", "lockout"):
        if name in data:
            options[name] = source_switch(data[name], name.capitalize())
    if "modulation" in data:
        modulation = data["modulation"].upper()
        options["modulation"] = "NFM" if modulation == "FMN" else modulation
    validate_site_options(options)
    result = {}
    if options:
        result["options"] = options
    reference = {name: data[name] for name in ("rfss", "site_dec", "site_hex", "nac", "county") if name in data}
    if reference:
        result["reference"] = reference
    if "edacs_type" in data:
        edacs = data["edacs_type"].upper()
        if edacs not in {"WIDE", "NARROW"}:
            raise ValueError("EDACS site type must be Wide or Narrow")
        result["edacs_type"] = edacs
    return result, warnings


def parse_sites(text):
    header = None
    sites = []
    labels = set()
    sites_by_name = {}
    warnings = []
    for line, row in text_rows(text):
        keys = [key(value) for value in row]
        freq_column = next((pos for pos, field in enumerate(keys)
                            if FIELD_FREQUENCIES.fullmatch(field)), None)
        name_column = column(keys, ("site name", "name", "description"))
        if name_column is None and "rfss" not in keys:
            name_column = column(keys, ("site",))
        if freq_column is not None and name_column is not None:
            frequency_columns = [pos for pos in range(freq_column, len(keys))
                                 if not keys[pos] or FIELD_FREQUENCIES.fullmatch(keys[pos])]
            header = (name_column, frequency_columns, column(keys, ("lcn", "logical channel number")),
                      column(keys, ("color code", "colour code", "cc")), len(row),
                      {name: column(keys, aliases) for name, aliases in SITE_COLUMNS.items()})
            continue
        if header is None:
            continue
        name_pos, freq_positions, lcn_pos, color_pos, width, site_columns = header
        source_name = cell(row, name_pos)
        if not source_name or not any(cell(row, pos) for pos in freq_positions):
            raise ValueError(f"Site table row {line}: missing site name or frequencies.")
        try:
            # Preserve CSV exports that put additional frequencies after the last header.
            frequencies = site_frequencies([*(cell(row, pos) for pos in freq_positions), *row[width:]])
            lcn, color = cell(row, lcn_pos), cell(row, color_pos)
            if lcn or color:
                if len(frequencies) != 1:
                    raise ValueError("Use one frequency per row with separate LCN or color code columns.")
                if lcn:
                    frequencies[0]["lcn"] = source_integer(lcn, "LCN", 0, 4094)
                if color:
                    frequencies[0]["color"] = ("SRCH" if color.upper() in {"SEARCH", "SRCH"} else
                                               source_integer(color, "Color code", 0, 15))
            site_fields, notices = source_site_fields(row, site_columns)
        except ValueError as error:
            raise ValueError(f"Site table row {line}: {error}") from error
        if not frequencies:
            continue
        warnings.extend(f"Row {line}, {source_name}: {notice}." for notice in notices)
        separate_frequencies = lcn_pos is not None or color_pos is not None
        reference = site_fields.get("reference", {})
        site_key = source_name, reference.get("rfss"), reference.get("site_dec") or reference.get("site_hex")
        existing = sites_by_name.get(site_key) if separate_frequencies else None
        if existing is not None:
            for name, value in site_fields.items():
                merged = existing.get(name, {})
                if isinstance(value, dict):
                    if any(field in merged and merged[field] != part for field, part in value.items()):
                        raise ValueError(f"Site table row {line}: conflicting {name} for {source_name}.")
                    existing[name] = merged | value
                elif name in existing and existing[name] != value:
                    raise ValueError(f"Site table row {line}: conflicting {name} for {source_name}.")
                else:
                    existing[name] = value
            existing["frequencies"].extend(frequencies)
        else:
            radio_name = unique_scanner_label(source_name, f"Site {len(sites) + 1}", labels)
            site = {"name": radio_name, "source_name": source_name, "frequencies": frequencies, **site_fields}
            sites.append(site)
            if separate_frequencies:
                sites_by_name[site_key] = site
    if not sites:
        raise ValueError("No sites found. Use the Sites CSV or copy the site table with its Name and Frequencies headers.")
    return {"sites": sites, "warnings": warnings[:8], "warning_count": len(warnings)}


def source_talkgroup_id(value, kind):
    value = re.sub(r"\s+Online$", "", value, flags=re.I)
    if kind == "LTR" and re.fullmatch(r"[0-9]{1,6}", value):
        digits = value.zfill(6)
        value = f"{digits[0]}-{digits[1:3]}-{digits[3:]}"
    if kind == "EDC" and (afs := re.fullmatch(r"([0-9]{1,2})-([0-7]{3})", value)):
        value = int(afs[1]) * 128 + int(afs[2], 8)
    if kind is None:
        return source_integer(value, "Talkgroup ID", 1, 16777215)
    if kind != "LTR" and isinstance(value, str):
        value = source_integer(value, "Talkgroup ID", 1, 16777215)
    return trunk_id(value, kind)


def parse_talkgroups(text, kind=None):
    header = None
    category = ""
    talkgroups = []
    skipped = []
    group_names = {}
    group_labels = set()
    for line, row in text_rows(text, repair_talkgroups=True):
        keys = [key(value) for value in row]
        id_column = column(keys, ("decimal", "dec", "talkgroup id", "tgid"))
        if kind in {"LTR", "EDC"} and id_column is None:
            id_column = column(keys, ("afs", "ltr", "a hh ggg"))
        alpha_column = column(keys, ("alpha tag", "name"))
        description_column = column(keys, ("description", "desc"))
        if id_column is not None and (alpha_column is not None or description_column is not None):
            header = (id_column, alpha_column, description_column, column(keys, ("mode",)),
                      column(keys, ("category", "group")), column(keys, ("tag", "service tag")))
            continue
        if len(row) == 1 and not row[0].isdecimal():
            category = row[0]
            continue
        if header is None:
            continue
        index, alpha, desc, mode, group, tag = header
        try:
            tgid = source_talkgroup_id(cell(row, index), kind)
        except ValueError:
            if len(skipped) < 8:
                skipped.append(line)
            continue
        source_name = cell(row, alpha) or cell(row, desc) or f"TG {tgid}"
        source_mode = cell(row, mode)
        source_category = cell(row, group) or category or cell(row, tag) or "Uncategorized"
        if source_category not in group_names:
            group_names[source_category] = unique_scanner_label(
                source_category, "Talkgroups", group_labels)
        encryption = bool(re.search(r"(?:Enc|^ENC$|^[ADTM]E$|^E$|\bEncrypted\b)", source_mode))
        talkgroups.append({"id": tgid, "name": scanner_label(source_name, f"TG {tgid}"),
                           "source_name": source_name, "description": cell(row, desc),
                           "category": source_category, "group_name": group_names[source_category],
                           "mode": source_mode, "encrypted": encryption})
    if not talkgroups:
        raise ValueError("No valid talkgroups found. Include the talkgroup ID and Alpha Tag headers and check the system type.")
    return {"talkgroups": talkgroups, "skipped_rows": skipped}


CONVENTIONAL_MODES = {"FM": ("FM", "analog"), "FMN": ("NFM", "analog"), "NFM": ("NFM", "analog"),
                      "AM": ("AM", "analog"), "WFM": ("WFM", "analog"),
                      "P25": ("AUTO", "digital"), "DMR": ("AUTO", "digital"),
                      "TRBO": ("AUTO", "digital"), "MOTOTRBO": ("AUTO", "digital"),
                      "": ("AUTO", "all")}


def channel_tone(value):
    tone = value.upper()
    if tone in {"", "CSQ"}:
        return {"analog_tone": "Off"} if tone else {}
    if match := re.fullmatch(r"(\d{2,3}(?:\.\d)?)\s*(?:PL|CTCSS)", tone):
        return {"analog_tone": f"CTCSS {match[1]}"}
    if match := re.fullmatch(r"([0-7]{3})\s*(?:DPL|DCS)", tone):
        return {"analog_tone": f"DCS {match[1]}"}
    if match := re.fullmatch(r"(?:NAC\s*([0-9A-F]{1,3})|([0-9A-F]{1,3})\s*NAC)", tone):
        return {"digital_code": f"NAC {match[1] or match[2]}"}
    if match := re.fullmatch(r"(?:CC\s*(\d{1,2})|(\d{1,2})\s*CC)(?:\s+(?:TG|SL|TS).*|$)", tone):
        return {"digital_code": f"CC {int(match[1] or match[2])}"}
    raise ValueError(f"Unsupported tone {value!r}")


def parse_channels(text):
    header = None
    category = ""
    channels = []
    skipped = []
    group_names = {}
    group_labels = set()
    for line, row in text_rows(text):
        keys = [key(value) for value in row]
        freq_pos = column(keys, ("frequency", "frequency mhz", "freq"))
        alpha = column(keys, ("alpha tag", "name"))
        description = column(keys, ("description", "desc"))
        if freq_pos is not None and (alpha is not None or description is not None):
            header = (freq_pos, alpha, description, column(keys, ("mode", "modulation")),
                      column(keys, ("tone",)), column(keys, ("subcategory", "category", "group", "tag")))
            continue
        if len(row) == 1 and not re.match(r"^\d+\.\d", row[0]):
            category = row[0]
            continue
        if header is None:
            continue
        freq_pos, alpha, description, mode_pos, tone_pos, group_pos = header
        try:
            mhz = cell(row, freq_pos)
            serial_mhz = frequency_entry(mhz)["serial_mhz"]
            mode = cell(row, mode_pos).upper()
            if mode not in CONVENTIONAL_MODES:
                raise ValueError(f"Unsupported mode {mode!r}")
            modulation, audio = CONVENTIONAL_MODES[mode]
            tones = channel_tone(cell(row, tone_pos))
            if tones and audio == "all":
                audio = "digital" if "digital_code" in tones else "analog"
            if tones == {"analog_tone": "Off"} and audio == "digital":
                tones = {}
            options = validate_channel_options(tones, audio)
            source_group = cell(row, group_pos) or category or "Channels"
            if source_group not in group_names:
                group_names[source_group] = unique_scanner_label(source_group, "Channels", group_labels)
            name = scanner_label(cell(row, alpha) or cell(row, description), mhz)
            channels.append({"group": group_names[source_group], "name": name, "frequency": serial_mhz,
                             "source_frequency": mhz, "modulation": modulation, "audio": audio, **options})
        except ValueError as error:
            skipped.append({"line": line, "reason": str(error)})
    if not channels:
        detail = f" Row {skipped[0]['line']}: {skipped[0]['reason']}." if skipped else ""
        raise ValueError("No usable channels found. Include the Frequency and Alpha Tag headers." + detail)
    return {"channels": channels, "skipped_rows": skipped[:8], "skipped_count": len(skipped)}


def targets(radio):
    return [{"index": index, "name": data[1], "type": data[0]} for index, data in get_systems(radio)
            if data[0] in ("P25S", "TRBO") and not system_summary(index, data)["protected"]]


def validate_selection(data):
    fields(data, "Import", ("type", "target", "sites", "talkgroups"), ("group", "name"))
    mode = data["type"]
    if mode not in ("P25S", "TRBO"):
        raise ValueError("Choose a P25 Standard or MotoTRBO destination.")
    target = data["target"]
    if target is not None:
        target = integer(target, "System memory index", 1, 65535)
    elif mode != "P25S":
        raise ValueError("Choose an existing MotoTRBO system.")
    name = label(data.get("name", "")) if target is None else None
    sites = []
    seen_names = set()
    for item in entries(data["sites"], "Selected sites", 256, 0):
        fields(item, "Site", ("name", "frequencies"), ("options",))
        site_name = label(item["name"])
        if site_name.casefold() in seen_names:
            raise ValueError(f"Duplicate site name: {site_name}")
        seen_names.add(site_name.casefold())
        frequencies = []
        seen_codes = set()
        for entry in entries(item["frequencies"], "Site frequencies", 1000):
            fields(entry, "Freq", ("mhz",), ("lcn", "color"))
            row = frequency_entry(entry["mhz"])
            if row["serial_mhz"] in seen_codes:
                raise ValueError(f"Duplicate frequency on {site_name} at USB resolution: {row['serial_mhz']}")
            seen_codes.add(row["serial_mhz"])
            if mode == "TRBO":
                row["lcn"] = integer(entry.get("lcn"), f"{site_name} {row['mhz']} MHz LCN", 0, 4094)
                color = entry.get("color")
                row["color"] = color if color == "SRCH" else integer(color, "Color code", 0, 15)
            elif "lcn" in entry or "color" in entry:
                raise ValueError("DMR frequency fields require a MotoTRBO destination.")
            frequencies.append(row)
        options = validate_site_options(item.get("options", {}))
        sites.append({"name": site_name, "frequencies": frequencies, "options": options})
    if sum(len(site["frequencies"]) for site in sites) > 1000:
        raise ValueError("Select at most 1,000 site frequencies for this import.")
    talkgroups = {}
    for row in entries(data["talkgroups"], "Selected talkgroups", 500, 0):
        fields(row, "Talkgroup", ("id", "name"), ())
        limit = 65535 if mode == "P25S" else 16777215
        tgid = integer(row["id"], "Talkgroup ID", 1, limit)
        talkgroups.setdefault(tgid, {"id": tgid, "name": label(row["name"])})
    group = label(data.get("group") or "RR Talkgroups") if talkgroups else None
    if not sites and not talkgroups:
        raise ValueError("Select at least one site or talkgroup.")
    if target is None and not sites:
        raise ValueError("Select at least one site to create a new P25 system.")
    return {"type": mode, "target": target, "name": name, "sites": sites,
            "talkgroups": list(talkgroups.values()), "group": group}


def plan_import(radio, config):
    system_index = config["target"]
    if system_index is None:
        if any(record[1].strip().casefold() == config["name"].casefold() for _, record in radio.systems()):
            raise ScannerError("A system with this name already exists. Choose it or use a different name.")
        return dict(config, existing_group=None, hex_ids=False, skipped=[], signature=None)

    system = get_system(radio, system_index)
    if system[0] != config["type"] or system_summary(system_index, system)["protected"]:
        raise ScannerError("The selected destination changed or is protected. Read destinations again.")
    sites = []
    matching_sites = {}
    skipped = []
    site_records = list(containers(radio, system_index, system, "sites")) if config["sites"] else []
    for site_index, site, kind in site_records:
        matching_sites.setdefault(site[1].strip().casefold(), []).append((site_index, site, kind))
    for site in config["sites"]:
        matches = matching_sites.get(site["name"].casefold())
        if not matches:
            sites.append(site)
        else:
            skipped.append(f"Existing site kept: {site['name']}")
    if len(sites) + len(site_records) > 256:
        raise ValueError("This import would exceed 256 sites in the destination system.")

    group_index = None
    talkgroups = []
    group_records = []
    ids = set()
    hex_ids = False
    if config["talkgroups"]:
        trunk = radio.ask("TRN", system_index, minimum=TRN_FIELD_COUNT)
        hex_ids = trunk[TRN_ID_FORMAT] == "1"
        group_records = list(containers(radio, system_index, system, "talkgroups"))
        matching_groups = [key for key, data, _ in group_records
                           if data[1].strip().casefold() == config["group"].casefold()]
        if len(matching_groups) > 1:
            raise ScannerError("Several talkgroup groups have this name. Enter a unique group name.")
        group_index = matching_groups[0] if matching_groups else None
        total = 0
        for key, data, kind in group_records:
            for _, entry in get_rows(radio, system_index, key, data, kind):
                total += 1
                raw = entry[1].strip()
                pattern = r"[0-9A-Fa-f]+" if hex_ids else r"[0-9]+"
                if re.fullmatch(pattern, raw):
                    ids.add(int(raw, 16 if hex_ids else 10))
        for talkgroup in config["talkgroups"]:
            if talkgroup["id"] in ids:
                skipped.append(f"Existing talkgroup kept: {talkgroup['id']}")
            else:
                talkgroups.append(talkgroup)
        if talkgroups and group_index is None and len(group_records) >= 20:
            raise ValueError("The system has 20 talkgroup groups. Enter an existing group name.")
        if talkgroups and len(talkgroups) + total > 500:
            raise ValueError(f"This system already has {total} talkgroup entries. Select fewer or choose a new system.")
    if not sites and not talkgroups:
        raise ValueError("All selected sites and talkgroup IDs already exist on this system.")
    signature = content_signature([system, site_records, group_records, sorted(ids), hex_ids])
    return dict(config, name=system[1], sites=sites, talkgroups=talkgroups, group=config["group"] if talkgroups else None,
                existing_group=group_index, skipped=skipped, hex_ids=hex_ids, signature=signature)


def apply_import(radio, config, expected):
    plan = plan_import(radio, config)
    if plan != expected:
        raise ScannerError("The destination changed since preview. Preview the import again.")
    system = plan["target"]
    if system is None:
        p25 = {"name": plan["name"], "id_search": not plan["talkgroups"],
               "sites": [{"name": site["name"], "frequencies_mhz": [row["mhz"] for row in site["frequencies"]],
                          **site["options"]}
                         for site in plan["sites"]],
               "groups": [{"name": plan["group"], "talkgroups": plan["talkgroups"]}] if plan["talkgroups"] else []}
        program_p25(radio, validate_p25(p25))
    else:
        add_to_system(radio, system, plan)
    return {"name": plan["name"], "sites": len(plan["sites"]), "talkgroups": len(plan["talkgroups"])}


def add_to_system(radio, system, plan):
    staged = []
    for site in plan["sites"]:
        index = radio.allocate("AST", system, "")
        settings = {"name": site["name"], **site["options"]}
        set_site(radio, index, settings, True)
        verify_site(radio, index, settings, locked=True, system=system)
        for row in site["frequencies"]:
            program_trunk_frequency(radio, index, row, system=system, kind=plan["type"])
        staged.append((index, settings))

    if plan["talkgroups"]:
        group = plan["existing_group"]
        if group is None:
            group = radio.allocate("AGT", system)
            radio.set("GIN", group, plan["group"], ".", 0, "", "", "", "")
            verify_name(radio, "GIN", group, 1, plan["group"])
        radix = 16 if plan["hex_ids"] else 10
        for talkgroup in plan["talkgroups"]:
            entry = radio.allocate("ACT", group)
            tgid = talkgroup["id"]
            wire_id = format(tgid, "X") if plan["hex_ids"] else tgid
            radio.set("TIN", entry, talkgroup["name"], wire_id, 0, 0, *[""] * 9)
            value = radio.ask("TIN", entry, minimum=2)
            try:
                saved_id = int(value[1], radix)
            except ValueError:
                saved_id = None
            if value[0].strip() != talkgroup["name"] or saved_id != tgid:
                raise ScannerError(f"TIN: talkgroup {tgid} did not match scanner readback")
    for index, settings in staged:
        locked = settings["lockout"]
        set_site(radio, index, settings, locked)
        if has_site_options(settings):
            verify_site(radio, index, settings, locked=locked, system=system)
        elif radio.ask("SIF", index, minimum=5)[4] != "0":
            raise ScannerError(f"Site {settings['name']} was saved but the scanner did not confirm it was unlocked")
