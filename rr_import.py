"""Import user-supplied RadioReference CSV and pasted table data."""
import csv
from decimal import Decimal
import io
import re
import unicodedata

from dmr import row_from_reply
from memory import containers, content_signature, get_rows, get_system, get_systems, system_summary
from scanner import ScannerError, frequency
from trunk import (
    TRN_FIELD_COUNT, TRN_ID_FORMAT, entries, fields, frequency_entry, integer, label,
    has_site_options, program_p25, set_site, validate_p25, validate_site_options, verify_name, verify_site,
)

MAX_SOURCE_ROWS = 20000
FIELD_FREQUENCIES = re.compile(r"freq(?:uencies|uency|s)?(?:\s*0?1)?(?:\s+mhz)?$")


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


def text_rows(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Choose a CSV or paste a RadioReference table first.")
    lines = text.removeprefix("\ufeff").splitlines()
    # Safari and spreadsheet apps copy tables as tabs; exported files use commas.
    tabs = any("\t" in line for line in lines[:20])
    reader = csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline=""),
                        delimiter="\t" if tabs else ",", strict=True)
    for row in reader:
        if reader.line_num > MAX_SOURCE_ROWS:
            raise ValueError("This table is too large. Copy a smaller selection.")
        values = [value.strip() for value in row]
        if any(values):
            yield reader.line_num, values


def column(headers, aliases, default=None):
    for alias in aliases:
        if alias in headers:
            return headers.index(alias)
    return default


def cell(row, index):
    return row[index] if index is not None and index < len(row) else ""


def site_frequencies(cells):
    tokens = [token for entry in cells for token in re.split(r"[\s,;|]+", entry) if token]
    recorded = {}
    for token in tokens:
        match = re.fullmatch(r"(\d{2,3}\.\d{1,6})([cCaA*]?)", token, re.ASCII)
        if not match:
            raise ValueError(f"Unrecognized site frequency {token!r}. Use MHz values such as 851.0125c.")
        mhz = match[1]
        marker = match[2].lower()
        frequency_entry(mhz)
        recorded[mhz] = recorded.get(mhz, False) or bool(marker)
    return [{"mhz": mhz, "control": status} for mhz, status in recorded.items()]


def parse_sites(text):
    header = None
    sites = []
    labels = set()
    for line, row in text_rows(text):
        keys = [key(value) for value in row]
        freq_column = next((pos for pos, field in enumerate(keys)
                            if FIELD_FREQUENCIES.fullmatch(field)), None)
        name_column = column(keys, ("site name", "name", "description"))
        if name_column is None and "rfss" not in keys:
            name_column = column(keys, ("site",))
        if freq_column is not None and name_column is not None:
            header = name_column, freq_column
            continue
        if header is None:
            continue
        source_name = cell(row, header[0])
        if not source_name or not cell(row, header[1]):
            raise ValueError(f"Site table row {line}: missing site name or frequencies.")
        try:
            frequencies = site_frequencies(row[header[1]:])
        except ValueError as error:
            raise ValueError(f"Site table row {line}: {error}") from error
        radio_name = unique_scanner_label(source_name, f"Site {len(sites) + 1}", labels)
        sites.append({"name": radio_name, "source_name": source_name, "frequencies": frequencies})
    if not sites:
        raise ValueError("No sites found. Use the Sites CSV or copy the site table with its Name and Frequencies headers.")
    return {"sites": sites}


def parse_talkgroups(text):
    header = None
    category = ""
    talkgroups = []
    skipped = []
    group_names = {}
    group_labels = set()
    for line, row in text_rows(text):
        keys = [key(value) for value in row]
        id_column = column(keys, ("decimal", "dec", "talkgroup id", "tgid"))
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
        match = re.fullmatch(r"([0-9]{1,8})(?:\s*Online)?", cell(row, index), re.IGNORECASE)
        if not match or not 0 < int(match[1]) <= 16777215:
            if len(skipped) < 8:
                skipped.append(line)
            continue
        tgid = int(match[1])
        source_name = cell(row, alpha) or cell(row, desc) or f"TG {tgid}"
        source_mode = cell(row, mode)
        source_category = cell(row, group) or category or cell(row, tag) or "Uncategorized"
        if source_category not in group_names:
            group_names[source_category] = unique_scanner_label(
                source_category, "Talkgroups", group_labels)
        # The table uses uppercase E/Enc for fully encrypted talkgroups.
        encryption = bool(re.search(r"(?:Enc|^ENC$|^[ADTM]E$|^E$|\bEncrypted\b)", source_mode))
        talkgroups.append({"id": tgid, "name": scanner_label(source_name, f"TG {tgid}"),
                           "source_name": source_name, "description": cell(row, desc),
                           "category": source_category, "group_name": group_names[source_category],
                           "mode": source_mode, "encrypted": encryption})
    if not talkgroups:
        raise ValueError("No talkgroups found. Use the Talkgroups CSV or copy the table with its DEC and Alpha Tag headers.")
    return {"talkgroups": talkgroups, "skipped_rows": skipped}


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
            entry = radio.allocate("ACC", index)
            write_frequency(radio, entry, row, plan["type"])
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


def write_frequency(radio, index, row, mode):
    code = frequency(row["serial_mhz"])
    radio.set("TFQ", index, code, row.get("lcn", ""), 0, "", "", "", "", row.get("color", ""))
    reply = radio.ask("TFQ", index, minimum=11 if mode == "TRBO" else 1)
    if mode == "TRBO":
        decoded = row_from_reply(int(index), reply)
        if decoded["lcn"] != row["lcn"] or decoded["color"] != row["color"]:
            raise ScannerError(f"TFQ: {row['mhz']} MHz LCN or color code differs from readback")
    if reply[0] != code:
        adjacent = re.fullmatch(r"[0-9]{8}", reply[0]) and int(reply[0]) == int(code) + 1
        if not adjacent or Decimal(row["mhz"]) == Decimal(row["serial_mhz"]):
            raise ScannerError(f"TFQ: {row['mhz']} MHz differs from readback")
