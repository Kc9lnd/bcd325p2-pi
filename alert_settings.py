"""BCD325P2 Fire Tone-Out, weather, and SAME programming."""
import re

from scanner import MOBILE_MODEL, ScannerError, display_mhz, frequency, name
from trunk import DELAY, fields, integer


OFF_ON = {"0": "Off", "1": "On"}
TON_FIELDS = ("name", "frequency", "modulation", "attenuation", "delay", "alert_tone",
              "alert_level", "tone_a", None, "tone_b", None, None, None, "alert_light",
              "light_pattern", "agc", None, None)
MOBILE_TON_FIELDS = (*TON_FIELDS[:12], "record", *TON_FIELDS[13:])
MOBILE_ALERT_COLORS = {color: color.title() for color in
                       ("OFF", "BLUE", "RED", "MAGENTA", "GREEN", "CYAN", "YELLOW", "WHITE")}
WEATHER_FIELDS = ("delay", "attenuation", "priority", None, "agc", None)
SAME_FIELDS = ("name",) + tuple(f"fips_{i}" for i in range(1, 9))

LABELS = {
    "name": "Name", "frequency": "Receive frequency (MHz)", "modulation": "Modulation",
    "attenuation": "Attenuation", "delay": "Delay (seconds)", "alert_tone": "Alert tone",
    "alert_level": "Alert volume", "tone_a": "Tone A (Hz)", "tone_b": "Tone B (Hz)",
    "alert_light": "Alert light", "light_pattern": "Alert light pattern",
    "record": "Record output", "agc": "Analog audio gain control", "priority": "Weather alert priority",
    **{key: f"SAME/FIPS code {i}" for i, key in enumerate(SAME_FIELDS[1:], 1)},
}
CHOICES = {
    "modulation": {"AUTO": "Auto", "FM": "FM", "NFM": "NFM"},
    "attenuation": OFF_ON,
    "priority": OFF_ON,
    "agc": OFF_ON,
    "record": OFF_ON,
    "alert_tone": {"0": "Off", **{str(i): f"Tone {i}" for i in range(1, 10)}},
    "alert_level": {"0": "Auto", **{str(i): str(i) for i in range(1, 16)}},
    "alert_light": {"OFF": "Off", "RED": "Red"},
    "light_pattern": {"0": "Steady", "1": "Slow flash", "2": "Fast flash"},
}


def alert_target(profile, slot):
    if profile == "tone-out":
        index = integer(slot, "Tone-Out slot", 1, 10)
        return "TON", (index % 10,), TON_FIELDS
    if profile == "same":
        return "SGP", (integer(slot, "SAME group", 1, 5),), SAME_FIELDS
    if profile == "weather" and slot is None:
        return "WXS", (), WEATHER_FIELDS
    raise ValueError("Choose Fire Tone-Out, Weather settings, or a SAME group")


def alert_slots(target, model):
    return MOBILE_TON_FIELDS if target[0] == "TON" and model == MOBILE_MODEL else target[2]


def choices_for(command, key, model=None):
    if command == "TON" and key == "alert_light" and model in (None, MOBILE_MODEL):
        return MOBILE_ALERT_COLORS
    if key != "delay":
        return CHOICES.get(key)
    if command == "WXS":
        return {str(i): str(i) for i in DELAY}
    return {**{str(i): str(i) for i in (0, 1, 2, 5, 10, 30)}, "INF": "Infinite"}


def wire_value(command, key, value, model=None):
    if not isinstance(value, str):
        raise ValueError(f"{LABELS[key]} must be text")
    choices = choices_for(command, key, model)
    if choices is not None:
        if value not in choices:
            raise ValueError(f"Invalid value for {LABELS[key]}")
        return value
    if key == "name":
        return name(value)
    if key == "frequency":
        return frequency(value, model or MOBILE_MODEL)
    if key in ("tone_a", "tone_b"):
        match = re.fullmatch(r"([0-9]{1,4})(?:\.([0-9]))?", value)
        if not match:
            raise ValueError(f"{LABELS[key]} must use at most one decimal place")
        return f"{int(match[1]) * 10 + int(match[2] or '0'):05d}"
    if value and not re.fullmatch(r"[0-9]{6}", value):
        raise ValueError(f"{LABELS[key]} must contain six digits or be blank")
    return value or "------"


def validate_alert_changes(target, changes):
    command = target[0]
    slots = alert_slots(target, MOBILE_MODEL)
    fields(changes, "Alert settings", (), tuple(key for key in slots if key))
    if not changes:
        raise ValueError("Change at least one setting")
    return {key: wire_value(command, key, value) for key, value in changes.items()}


def read_values(radio, target):
    command, args, _ = target
    model = radio.model
    slots = alert_slots(target, model)
    offset = int(command == "TON")
    minimum = max(index for index, key in enumerate(slots) if key) + 1
    reply = radio.ask(command, *args, minimum=minimum + offset)
    if offset and reply[0].strip() != str(args[0]):
        raise ScannerError("TON: scanner returned a different Tone-Out slot")
    values = {}
    for key, raw in zip(slots, reply[offset:]):
        if not key:
            continue
        raw = raw.strip()
        if key == "frequency":
            if re.fullmatch(r"[0-9]{8}", raw):
                values[key] = display_mhz(raw) if int(raw) else ""
            continue
        if key in ("tone_a", "tone_b"):
            if re.fullmatch(r"[0-9]{1,5}", raw):
                units = int(raw)
                values[key] = f"{units // 10}.{units % 10}"
            continue
        if key.startswith("fips_") and re.fullmatch(r"-{0,6}", raw):
            values[key] = ""
            continue
        if key == "name" and not raw:
            values[key] = ""
            continue
        try:
            wire_value(command, key, raw, model)
        except ValueError:
            continue
        values[key] = raw
    return values


def read_alert_settings(radio, target):
    command = target[0]
    model = radio.model
    settings = []
    for key, value in read_values(radio, target).items():
        setting = {"key": key, "label": LABELS[key], "value": value}
        choices = choices_for(command, key, model)
        if choices is not None:
            setting["choices"] = [{"value": item, "label": label} for item, label in choices.items()]
        elif key in ("name", "frequency", "tone_a", "tone_b"):
            setting["max_length"] = {"name": 16, "frequency": 9, "tone_a": 6, "tone_b": 6}[key]
        else:
            setting.update(max_length=6, pattern="[0-9]{6}", input_mode="numeric")
        if command == "SGP" and key == "name":
            setting.update(label="SAME group name", placeholder="e.g. Jackson County")
        if key.startswith("fips_"):
            setting.update(placeholder="6 digits", invalid_message="Enter a six-digit SAME code, including any leading zero, or leave it blank.")
        if key in ("frequency", "tone_a", "tone_b"):
            setting["input_mode"] = "decimal"
        settings.append(setting)
    if not settings:
        raise ScannerError(f"{command}: scanner did not report editable alert settings")
    return settings


def alert_snapshot(radio, sections):
    return {
        section: [{"label": label, "settings": read_alert_settings(radio, target)}
                  for label, target in ALERT_SECTIONS[section]]
        for section in sections
    }


ALERT_SECTIONS = {
    "tone_out": [(f"Tone-Out slot {slot}", alert_target("tone-out", slot))
                 for slot in range(1, 11)],
    "weather": [("Weather settings", alert_target("weather", None)),
                *((f"SAME group {slot}", alert_target("same", slot)) for slot in range(1, 6))],
}


def backup_alert_value(command, key, value, model=None):
    # Empty write fields mean unchanged, so use explicit values to clear a slot.
    if value == "" and key == "name":
        return " "
    if value == "" and key == "frequency":
        return "00000000"
    return wire_value(command, key, value, model)


def write_alert_settings(radio, target, changes, *, restoring=False):
    command, args, _ = target
    slots = alert_slots(target, radio.model)
    encode = backup_alert_value if restoring else wire_value
    current = read_values(radio, target)
    if changes.keys() - current.keys():
        raise ScannerError("The scanner did not report one or more requested settings. Reload the editor.")
    for key, expected in changes.items():
        if key == "alert_light":
            wire_value(command, key, expected, radio.model)
        if key == "frequency" and expected != "00000000":
            frequency(display_mhz(expected), radio.model)
    radio.set(command, *args, *(changes.get(key, "") for key in slots))
    confirmed = read_values(radio, target)
    for key, expected in changes.items():
        try:
            actual = encode(command, key, confirmed.get(key), radio.model)
        except ValueError:
            actual = None
        if actual != expected:
            raise ScannerError(f"{LABELS[key]} differs from scanner readback.")
    return {key: confirmed[key] for key in changes}
