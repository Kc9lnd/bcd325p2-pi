"""Restorable backups of scan programming and device settings exposed by the app."""
from alert_settings import ALERT_SECTIONS, alert_slots, backup_alert_value, read_values, write_alert_settings
from profiles import capture, content_signature, replacement, save_backup, validate_profile
from radio_settings import read_settings, validate_settings, write_settings
from scanner import MOBILE_MODEL, SUPPORTED_MODELS, ScannerError

FORMAT = "uniden-scanner-backup"
CONFIRM_FULL = "RESTORE FULL BACKUP"


def is_full_backup(value):
    return isinstance(value, dict) and value.get("format") == FORMAT


def validate_backup(backup):
    if (not is_full_backup(backup)
            or backup.keys() != {"format", "version", "model", "profile", "settings", "alerts", "checksum"}
            or type(backup["version"]) is not int or backup["version"] not in (1, 2)):
        raise ValueError("Choose a file saved with Download full backup.")
    if content_signature({key: value for key, value in backup.items() if key != "checksum"}) != backup["checksum"]:
        raise ValueError("The full backup changed or is damaged.")
    profile = backup["profile"]
    validate_profile(profile)
    if backup["model"] != profile["model"]:
        raise ValueError("The backup model does not match its location profile.")
    validate_settings(backup["settings"], backup["model"])

    alerts = backup["alerts"]
    if not isinstance(alerts, dict) or alerts.keys() != ALERT_SECTIONS.keys():
        raise ValueError("The backup must include Fire Tone-Out, weather settings, and all SAME groups.")
    for section, values in alerts.items():
        validate_alert_backup(section, values, backup["model"] if backup["version"] >= 2 else None,
                              backup["model"])


def validate_alert_backup(section, values, layout_model, model):
    entries = ALERT_SECTIONS[section]
    if not isinstance(values, list) or len(values) != len(entries):
        raise ValueError("The backup is missing one or more alert slots.")
    for saved, (label, target) in zip(values, entries):
        keys = {key for key in alert_slots(target, layout_model) if key}
        if not isinstance(saved, dict) or saved.keys() != keys:
            raise ValueError(f"{label} has missing or unknown settings.")
        for key, value in saved.items():
            backup_alert_value(target[0], key, value, model)


def read_backup_section(radio, section):
    if section == "settings":
        return {item["key"]: item["value"] for item in read_settings(radio)}
    slots = []
    for label, target in ALERT_SECTIONS[section]:
        values = read_values(radio, target)
        missing = {key for key in alert_slots(target, radio.model) if key} - values.keys()
        if missing:
            raise ScannerError(f"{label} could not be fully read. Missing fields: {', '.join(sorted(missing))}.")
        slots.append(values)
    return slots


def read_device(radio):
    return read_backup_section(radio, "settings"), {
        section: read_backup_section(radio, section) for section in ALERT_SECTIONS
    }


def package(profile, settings, alerts):
    version = 2 if profile["model"] == MOBILE_MODEL else 1
    payload = {"format": FORMAT, "version": version, "model": profile["model"],
               "profile": profile, "settings": settings, "alerts": alerts}
    backup = {**payload, "checksum": content_signature(payload)}
    validate_backup(backup)
    return backup


def capture_full_backup(radio, firmware):
    settings, alerts = read_device(radio)
    return package(capture(radio, firmware), settings, alerts)


def full_replacement(radio, firmware, backup, confirmed=None):
    validate_backup(backup)
    if backup["model"] != radio.model:
        raise ValueError(f"This backup is for {backup['model']}. The connected scanner is {radio.model}.")

    def recovery(scanner, version, roster):
        settings, alerts = read_device(scanner)
        if backup["settings"].keys() - settings.keys():
            raise ScannerError("The scanner did not report every setting in this backup. No systems were replaced.")
        return package(capture(scanner, version, roster), settings, alerts)

    return replacement(radio, firmware, backup["profile"], confirmed,
                       backup_contents=recovery, backup_signature=backup["checksum"])


def settings_to_restore(saved, current):
    if saved.keys() - current.keys():
        raise ScannerError("The scanner did not report every setting in this backup.")
    return {key: value for key, value in saved.items() if value != current[key]}


def alert_changes(section, saved, current, model):
    for (label, target), slot, actual in zip(ALERT_SECTIONS[section], saved, current):
        changes = {key: backup_alert_value(target[0], key, value, model)
                   for key, value in slot.items() if value != actual[key]}
        if changes:
            yield label, target, changes


def restore_alert_changes(radio, changes):
    for label, target, values in changes:
        try:
            write_alert_settings(radio, target, values, restoring=True)
        except (ScannerError, OSError) as error:
            raise ScannerError(f"{label}: {error}") from error


def restore_device(radio, backup):
    settings, alerts = read_device(radio)
    changes = settings_to_restore(backup["settings"], settings)
    for section, entries in backup["alerts"].items():
        restore_alert_changes(radio, alert_changes(section, entries, alerts[section], radio.model))
    if changes:
        write_settings(radio, changes)
    confirmed_settings, confirmed_alerts = read_device(radio)
    if settings_to_restore(backup["settings"], confirmed_settings):
        raise ScannerError("One or more scanner settings differ from the backup on readback.")
    if any(actual.get(key) != value
           for section, entries in backup["alerts"].items()
           for saved, actual in zip(entries, confirmed_alerts[section])
           for key, value in saved.items()):
        raise ScannerError("One or more alert settings differ from the backup on readback.")


SECTION_BACKUPS = {"settings": "scanner-settings", "tone_out": "fire-tone-out", "weather": "weather-alerts"}
SECTION_FORMAT = "uniden-scanner-section-backup"


def package_section(model, section, values):
    payload = {"format": SECTION_FORMAT, "version": 1, "model": model, "section": section, "values": values}
    return {**payload, "checksum": content_signature(payload)}


def validate_section_backup(backup, section):
    keys = {"format", "version", "model", "section", "values", "checksum"}
    if (not isinstance(backup, dict) or backup.keys() != keys or backup["format"] != SECTION_FORMAT
            or type(backup["version"]) is not int or backup["version"] != 1 or backup["section"] != section
            or backup["model"] not in SUPPORTED_MODELS):
        raise ValueError("Choose an individual backup for this section.")
    if content_signature({key: value for key, value in backup.items() if key != "checksum"}) != backup["checksum"]:
        raise ValueError("The backup changed or is damaged.")
    if section == "settings":
        validate_settings(backup["values"], backup["model"])
    else:
        validate_alert_backup(section, backup["values"], backup["model"], backup["model"])


def capture_section_backup(radio, section):
    backup = package_section(radio.model, section, read_backup_section(radio, section))
    validate_section_backup(backup, section)
    return backup


def restore_section(radio, backup, confirmed=None):
    if backup["model"] != radio.model:
        raise ValueError(f"This backup is for {backup['model']}. The connected scanner is {radio.model}.")
    section, saved = backup["section"], backup["values"]
    current = read_backup_section(radio, section)
    settings = settings_to_restore(saved, current) if section == "settings" else {}
    alerts = [] if section == "settings" else list(alert_changes(section, saved, current, radio.model))
    plan = {"signature": content_signature([backup["checksum"], radio.model, current]),
            "model": radio.model, "changes": len(settings) + sum(len(values) for _, _, values in alerts)}
    if confirmed is None:
        return plan
    if confirmed != plan["signature"]:
        raise ScannerError("The backup or scanner settings changed. Preview the restore again.")
    if not plan["changes"]:
        return plan
    recovery = save_backup(package_section(radio.model, section, current))
    try:
        if settings:
            write_settings(radio, settings)
        restore_alert_changes(radio, alerts)
        actual = read_backup_section(radio, section)
        if (settings_to_restore(saved, actual) if section == "settings" else saved != actual):
            raise ScannerError("One or more values differ from the backup on readback.")
    except (ScannerError, OSError, ValueError) as error:
        raise ScannerError(f"Restore stopped. Some settings may have changed. Recovery backup: {recovery}. {error}") from error
    return {**plan, "backup": recovery}
