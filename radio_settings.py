"""Allowlisted scanner settings with request validation and readback."""

import re

from scanner import MOBILE_MODEL, MODES, Rejected, ScannerError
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
    "backlight_mode": "Backlight mode", "backlight_color": "Backlight color",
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
    "backlight_mode": {"OFF": "Off", "LOW": "Low", "MIDL": "Medium", "HIGH": "High",
                       "+POL": "Positive polarity", "-POL": "Negative polarity"},
    "backlight_color": {color: color.title() for color in
                        ("BLUE", "RED", "MAGENTA", "GREEN", "CYAN", "YELLOW", "WHITE")},
    "key_beep": {0: "Auto", 99: "Off"}, "priority_mode": {0: "Off", 1: "On", 2: "Plus"},
    "control_channel_logging": {0: "Off", 1: "On", 2: "Extended"},
}
for key in ("key_lock", "key_safe", "global_attenuation", "p25_low_pass", "display_unit_id"):
    CHOICE_LABELS[key] = {0: "Off", 1: "On"}


MOBILE_COMMANDS = {**COMMANDS, "BKL": ("backlight_mode", "backlight_color"),
                   "KBP": ("key_beep", None, "key_safe")}
del MOBILE_COMMANDS["BLT"]
MOBILE_VALUES = {**VALUES, "volume": range(30), "squelch": range(20),
                 "backlight_mode": tuple(CHOICE_LABELS["backlight_mode"]),
                 "backlight_color": tuple(CHOICE_LABELS["backlight_color"])}


MOBILE_COMMANDS.update({
    "SCN": (*COMMANDS["SCN"][:4], "control_channel_port", *COMMANDS["SCN"][5:]),
    "DUD": ("upside_down",),
    "GDO": ("gps_display", "gps_units", "gps_time_format", "gps_time_zone", "gps_position_format"),
    "AGV": (None, None, "analog_agc_response", "analog_agc_reference", "analog_agc_gain",
            "digital_agc_response", "digital_agc_reference"),
})
OPTIONAL_MOBILE_COMMANDS = {"AGV", "DUD", "GDO", "DBC"}
CHOICE_LABELS.update({
    "upside_down": {0: "Off", 1: "On"},
    "control_channel_port": {"FRONT": "Front", "REAR": "Rear"},
    "gps_display": dict(enumerate(("ETA", "Clock", "Elevation", "Speed", "Location"))),
    "gps_units": {0: "Miles", 1: "Kilometers"},
    "gps_time_format": {0: "12-hour", 1: "24-hour"},
    "gps_position_format": {"DMS": "Degrees, minutes, seconds", "DEG": "Decimal degrees"},
})
LABELS.update({
    "upside_down": "Upside-down display", "control_channel_port": "Control channel output port",
    "gps_display": "GPS display", "gps_units": "GPS distance units",
    "gps_time_format": "GPS time format", "gps_time_zone": "GPS time zone (UTC offset)",
    "gps_position_format": "GPS position format", "analog_agc_response": "Analog AGC response time",
    "analog_agc_reference": "Analog AGC reference gain", "analog_agc_gain": "Analog AGC gain range",
    "digital_agc_response": "Digital AGC response time", "digital_agc_reference": "Digital AGC reference gain",
})
MOBILE_VALUES.update({key: tuple(CHOICE_LABELS[key]) for key in
                      ("upside_down", "control_channel_port", "gps_display", "gps_units",
                       "gps_time_format", "gps_position_format")})
MOBILE_VALUES.update({
    "gps_time_zone": tuple(f"{half / 2:.1f}" for half in range(-28, 29)),
    "analog_agc_response": range(-4, 7), "analog_agc_reference": range(-5, 6),
    "analog_agc_gain": range(16), "digital_agc_response": range(-8, 9),
    "digital_agc_reference": range(-5, 6),
})

BAND_FIELDS = {}
for band in range(1, 32):
    step, mode = f"band_{band}_step", f"band_{band}_mode"
    BAND_FIELDS[band] = (step, mode)
    LABELS.update({step: f"Band {band} step", mode: f"Band {band} modulation"})
    MOBILE_VALUES.update({step: (500, 625, 750, 833, 1000, 1250, 1500, 2000, 2500, 5000, 10000),
                          mode: MODES[1:]})
    CHOICE_LABELS[step] = {value: f"{value / 100:g} kHz" for value in MOBILE_VALUES[step]}


def settings_commands(model):
    commands = MOBILE_COMMANDS if model == MOBILE_MODEL else COMMANDS
    yield from ((command, (), slots) for command, slots in commands.items())
    if model == MOBILE_MODEL:
        yield from (("DBC", (band,), slots) for band, slots in BAND_FIELDS.items())

def setting_values(model):
    return MOBILE_VALUES if model == MOBILE_MODEL else VALUES


def validate_settings(values, model=None):
    # Without a connected model, validate against all choices the API can accept.
    choices_by_field = MOBILE_VALUES if model is None else setting_values(model)
    allowed = (*choices_by_field, *OPENING_LINES) if model is None else tuple(
        key for _, _, slots in settings_commands(model) for key in slots if key
    )
    fields(values, "Settings", (), allowed)
    if not values:
        raise ValueError("Change at least one setting")
    for key, value in values.items():
        if key in OPENING_LINES:
            if not isinstance(value, str) or OPENING_TEXT.fullmatch(value) is None:
                raise ValueError("Opening message lines allow up to 16 printable ASCII characters without commas")
            continue
        choices = choices_by_field[key]
        if type(value) is not type(choices[0]) or value not in choices:
            raise ValueError(f"Invalid value for {LABELS[key]}")
    return values


def get_command(radio, command, slots, args=()):
    result = radio.ask(command, *args, minimum=max(index for index, key in enumerate(slots) if key) + 1)
    data = {}
    choices = setting_values(radio.model)
    for key, value in zip(slots, result):
        if not key:
            continue
        if key in OPENING_LINES:
            raw = value.rstrip(" ")
            if OPENING_TEXT.fullmatch(raw) is not None:
                data[key] = raw
            continue
        raw = value.strip()
        if isinstance(choices[key][0], int):
            try:
                raw = int(raw)
            except ValueError:
                continue
        if raw in choices[key]:
            data[key] = raw
    return data


def read_settings(radio):
    values = {}
    unsupported = set()
    for command, args, slots in settings_commands(radio.model):
        if command in unsupported:
            continue
        try:
            values.update(get_command(radio, command, slots, args))
        except Rejected:
            if command != "OMS" and command not in OPTIONAL_MOBILE_COMMANDS:
                raise
            # If the first band is unsupported, skip the remaining band queries.
            if command == "DBC" and args == (1,):
                unsupported.add(command)
    choices = setting_values(radio.model)
    settings = [{"key": key, "label": LABELS[key], "value": value,
                 "choices": [{"value": item, "label": CHOICE_LABELS.get(key, {}).get(item, str(item))}
                             for item in choices[key]]}
                for key, value in values.items() if key in choices]
    settings.extend({"key": key, "label": f"Power-on message line {number}", "value": values[key],
                     "max_length": 16} for number, key in enumerate(OPENING_LINES, 1) if key in values)
    return settings


def write_settings(radio, changes):
    validate_settings(changes, radio.model)
    applied = {}
    for command, args, slots in settings_commands(radio.model):
        requested = {key: changes[key] for key in slots if key in changes}
        if not requested:
            continue
        if command == "OMS":
            # A space resets a line to its factory message. An empty slot leaves it unchanged.
            requested = {key: value.rstrip(" ") for key, value in requested.items()}
        parameters = [(" " if command == "OMS" and key in requested and not requested[key]
                 else requested.get(key, "")) for key in slots]
        radio.set(command, *args, *parameters)
        confirmed = get_command(radio, command, slots, args)
        if any(key not in confirmed or (confirmed[key] != value and (command != "OMS" or value))
               for key, value in requested.items()):
            raise ScannerError(f"{command}: a saved setting differs from readback. Reload settings.")
        applied.update({key: confirmed[key] for key in requested})
    return applied

def adjust_volume(radio, level=None, step=None):
    limits = setting_values(radio.model)["volume"]
    if level is None:
        current = get_command(radio, "VOL", COMMANDS["VOL"]).get("volume")
        if current is None:
            raise ScannerError("VOL: scanner did not report a valid volume level")
        level = current
        if step is not None:
            level = min(limits[-1], max(limits[0], current + step))
        result = write_settings(radio, {"volume": level}) if current != level else {"volume": current}
    else:
        result = write_settings(radio, {"volume": level})
    if radio.model == MOBILE_MODEL:
        result["max_volume"] = limits[-1]
    return result
