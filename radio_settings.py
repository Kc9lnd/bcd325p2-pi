"""Allowlisted scanner settings with request validation and readback."""

import re

from scanner import Rejected, ScannerError
from trunk import fields


OPENING_LINES = tuple(f"opening_line_{number}" for number in range(1, 5))
OPENING_TEXT = re.compile(r"[\x20-\x2b\x2d-\x7e]{0,16}")


# Each command lists its argument slots. None denotes a reserved slot.
COMMANDS = {
    "VOL": ("volume",),
    "SQL": ("squelch",),
    "BLT": ("backlight_event", None, "backlight_level"),
    "CNT": ("contrast",),
    "KBP": ("key_beep", "key_lock", "key_safe"),
    "PRI": ("priority_mode", "priority_max_channels", "priority_interval"),
    "SCN": ("display_mode", None, "control_channel_logging", "global_attenuation", None,
            "p25_low_pass", "display_unit_id") + (None,) * 14,
    "OMS": OPENING_LINES,
}
VALUES = {
    "volume": range(16), "squelch": range(16), "contrast": range(1, 16),
    "backlight_event": ("IF", "10", "30", "KY", "SQ"), "backlight_level": range(1, 4),
    "key_beep": (*range(16), 99), "key_lock": range(2), "key_safe": range(2),
    "priority_mode": range(3), "priority_max_channels": range(1, 101),
    "priority_interval": range(1, 11), "display_mode": range(1, 4),
    "control_channel_logging": range(3), "global_attenuation": range(2),
    "p25_low_pass": range(2), "display_unit_id": range(2),
}
LABELS = {
    "volume": "Volume", "squelch": "Squelch", "contrast": "LCD contrast",
    "backlight_event": "Backlight trigger", "backlight_level": "Backlight brightness",
    "key_beep": "Key beep", "key_lock": "Key lock", "key_safe": "Key safe",
    "priority_mode": "Priority scan", "priority_max_channels": "Priority channel limit",
    "priority_interval": "Priority interval (seconds)", "display_mode": "Display mode",
    "control_channel_logging": "Control channel logging", "global_attenuation": "Global attenuation",
    "p25_low_pass": "P25 low-pass filter", "display_unit_id": "Display unit ID",
}
CHOICE_LABELS = {
    "backlight_event": {"IF": "Continuous", "10": "10 seconds", "30": "30 seconds",
                        "KY": "Keypress", "SQ": "Squelch"},
    "backlight_level": {1: "Low", 2: "Medium", 3: "High"},
    "key_beep": {0: "Auto", 99: "Off"}, "priority_mode": {0: "Off", 1: "On", 2: "Plus"},
    "control_channel_logging": {0: "Off", 1: "On", 2: "Extended"},
}
for key in ("key_lock", "key_safe", "global_attenuation", "p25_low_pass", "display_unit_id"):
    CHOICE_LABELS[key] = {0: "Off", 1: "On"}


def validate_settings(values):
    fields(values, "Settings", (), (*VALUES, *OPENING_LINES))
    if not values:
        raise ValueError("Change at least one setting")
    for key, value in values.items():
        if key in OPENING_LINES:
            if not isinstance(value, str) or OPENING_TEXT.fullmatch(value) is None:
                raise ValueError("Opening message lines allow up to 16 printable ASCII characters without commas")
            continue
        choices = VALUES[key]
        if type(value) is not type(choices[0]) or value not in choices:
            raise ValueError(f"Invalid value for {LABELS[key]}")
    return values


def get_command(radio, command, slots):
    result = radio.ask(command, minimum=max(index for index, key in enumerate(slots) if key) + 1)
    data = {}
    for key, value in zip(slots, result):
        if not key:
            continue
        if key in OPENING_LINES:
            raw = value.rstrip(" ")
            if OPENING_TEXT.fullmatch(raw) is not None:
                data[key] = raw
            continue
        raw = value.strip()
        if isinstance(VALUES[key][0], int):
            try:
                raw = int(raw)
            except ValueError:
                continue
        if raw in VALUES[key]:
            data[key] = raw
    return data


def read_settings(radio):
    values = {}
    for command, slots in COMMANDS.items():
        try:
            values.update(get_command(radio, command, slots))
        except Rejected:
            if command != "OMS":
                raise
    settings = [{"key": key, "label": LABELS[key], "value": value,
                 "choices": [{"value": item, "label": CHOICE_LABELS.get(key, {}).get(item, str(item))}
                             for item in VALUES[key]]}
                for key, value in values.items() if key in VALUES]
    settings.extend({"key": key, "label": f"Power-on message line {number}", "value": values[key],
                     "max_length": 16} for number, key in enumerate(OPENING_LINES, 1) if key in values)
    return settings


def write_settings(radio, changes):
    applied = {}
    for command, slots in COMMANDS.items():
        requested = {key: changes[key] for key in slots if key in changes}
        if not requested:
            continue
        if command == "OMS":
            # A space resets a line to its factory message. An empty slot leaves it unchanged.
            requested = {key: value.rstrip(" ") for key, value in requested.items()}
        args = [(" " if command == "OMS" and key in requested and not requested[key]
                 else requested.get(key, "")) for key in slots]
        radio.set(command, *args)
        confirmed = get_command(radio, command, slots)
        if any(key not in confirmed or (confirmed[key] != value and (command != "OMS" or value))
               for key, value in requested.items()):
            raise ScannerError(f"{command}: a saved setting differs from readback. Reload settings.")
        applied.update({key: confirmed[key] for key in requested})
    return applied

def adjust_volume(radio, level=None, step=None):
    def read_volume():
        current = get_command(radio, "VOL", COMMANDS["VOL"])
        if "volume" not in current:
            raise ScannerError("VOL: scanner did not report a valid volume level")
        return current["volume"]

    if step is not None:
        current = read_volume()
        limits = VALUES["volume"]
        level = min(limits[-1], max(limits[0], current + step))
        if level == current:
            return {"volume": current}
    if level is None:
        return {"volume": read_volume()}
    return write_settings(radio, {"volume": level})
