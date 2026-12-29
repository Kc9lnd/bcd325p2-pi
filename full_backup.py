"""Restorable backups of scan programming and device settings exposed by the app."""
from alert_settings import ALERT_SECTIONS, alert_slots, backup_alert_value, read_values, write_alert_settings
from profiles import capture, content_signature, replacement, validate_profile
from radio_settings import read_settings, validate_settings, write_settings
from scanner import MOBILE_MODEL, ScannerError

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
    for section, entries in ALERT_SECTIONS.items():
        values = alerts[section]
        if not isinstance(values, list) or len(values) != len(entries):
            raise ValueError("The backup is missing one or more alert slots.")
        for saved, (label, target) in zip(values, entries):
            model = backup["model"] if backup["version"] >= 2 else None
            keys = {key for key in alert_slots(target, model) if key}
            if not isinstance(saved, dict) or saved.keys() != keys:
                raise ValueError(f"{label} has missing or unknown settings.")
            for key, value in saved.items():
                backup_alert_value(target[0], key, value, backup["model"])


def read_device(radio):
    settings = {item["key"]: item["value"] for item in read_settings(radio)}
    alerts = {}
    for section, entries in ALERT_SECTIONS.items():
        alerts[section] = []
        for label, target in entries:
            values = read_values(radio, target)
            missing = {key for key in alert_slots(target, radio.model) if key} - values.keys()
            if missing:
                raise ScannerError(f"{label} could not be fully read. Missing fields: {', '.join(sorted(missing))}.")
            alerts[section].append(values)
    return settings, alerts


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


def restore_device(radio, backup):
    settings, alerts = read_device(radio)
    if backup["settings"].keys() - settings.keys():
        raise ScannerError("The scanner did not report every setting in this backup.")
    for section, entries in ALERT_SECTIONS.items():
        for (label, target), saved, current in zip(entries, backup["alerts"][section], alerts[section]):
            changes = {key: backup_alert_value(target[0], key, value, backup["model"])
                       for key, value in saved.items() if value != current[key]}
            if changes:
                try:
                    write_alert_settings(radio, target, changes, restoring=True)
                except (ScannerError, OSError) as error:
                    raise ScannerError(f"{label}: {error}") from error
    changes = {key: value for key, value in backup["settings"].items() if value != settings[key]}
    if changes:
        write_settings(radio, changes)
    confirmed_settings, confirmed_alerts = read_device(radio)
    if any(confirmed_settings.get(key) != value for key, value in backup["settings"].items()):
        raise ScannerError("One or more scanner settings differ from the backup on readback.")
    if any(actual.get(key) != value
           for section, entries in backup["alerts"].items()
           for saved, actual in zip(entries, confirmed_alerts[section])
           for key, value in saved.items()):
        raise ScannerError("One or more alert settings differ from the backup on readback.")
