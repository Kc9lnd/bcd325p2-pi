#!/usr/bin/env python3
"""Program a Uniden BCD325P2 or BCD996P2 over USB."""
import argparse
from collections import deque
from contextlib import contextmanager
import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from time import monotonic

MODEL = "BCD325P2"
MOBILE_MODEL = "BCD996P2"
SUPPORTED_MODELS = (MODEL, MOBILE_MODEL)
MODEL_LABEL = re.compile(r"(?<![A-Z0-9])BCD[ _-]*(?:325|996)[ _-]*P2(?![A-Z0-9])", re.I)
MOBILE_ONLY_KEYS = {"priority": ("P", "P"), "weather": ("W", "P"),
                    "weather-scan": ("W", "L"), "gps": ("G", "P"),
                    "close-call": ("Q", "P"), "close-call-only": ("Q", "L"),
                    "system-hold": ("H", "L"), "function-lock": ("F", "L")}
MOBILE_KEYS = {"light": "V", "scroll-press": "F"}
MOBILE_LCD_COLORS = {"BLUE", "RED", "MAGENTA", "GREEN", "CYAN", "YELLOW", "WHITE"}
CONTROL_CHANNEL_PREFIXES = (b"MOT,", b"EDW,", b"EDN,", b"LTR,", b"P25,")
EMBEDDED_LIVE_REPLIES = {
    "MDL": re.compile(rb"MDL,BCD(?:325|996)P2\r\Z"),
    "VER": re.compile(rb"VER,Version [0-9]+(?:\.[0-9]+)+\r\Z"),
    "STS": re.compile(rb"STS,[01]{4,8},(?:[^\r]*,){14,}[^\r]*\r\Z"),
}
# Small-font LCD symbols shared by the BCD325P2 and BCD996P2.
LCD_GLYPHS = {
    "\x80": ("█", "Activity", False),
    "\x81": ("↑", "Scanning up", False),
    "\x82": ("↓", "Scanning down", False),
    "\x8b": ("F", "Function", True),
    "\x8c": ("P", "Priority channel", True),
    "\x8d\x8e\x8f\x90": ("HOLD", "Hold", False),
    "\x95\x96\x97": ("L/O", "Lockout", False),
    "\xa1\xa2": ("PRI", "Priority scan", False),
    "\xa3\xa4\xa5": ("ATT", "Attenuation", False),
    "\xbb\xbc": ("MUTE", "Mute", False),
    "\xc5\xc6\xc7": ("IFX", "Intermediate frequency exchange", False),
    "\xc8\xc9\xca": ("SCR", "Broadcast screen", False),
    "\xcc": ("°", "Degrees", False),
    "\xcd\xce\xcf": ("REP", "Repeater reverse", False),
}
# Close Call crosses two small-font LCD rows. Each row carries a pair of tiles.
LCD_CLOSE_CALL = {
    "\x87\x88": "Close Call Priority",
    "\xb5\xb6": "Close Call Do Not Disturb",
    "\x89\x8a": "",
    "\xb7\xb8": "",
}
LCD_ACTIVITY = {"\xae": (True, False), "\xaf": (False, True),
                "\xb0": (True, True), "\xb4": (False, False)}
LCD_SYMBOLS = re.compile(
    r"(?P<signal>[\xa6-\xad]{1,2})|" + "|".join(map(re.escape, LCD_GLYPHS | LCD_CLOSE_CALL | LCD_ACTIVITY))
)
SERIAL_INSTALL = "Install Python serial support with: sudo apt install python3-serial"
LIVE_KEYS = {
    "scan": "S",
    "hold": "H",
    "previous": "<",
    "next": ">",
    "menu": "M",
    "function": "F",
    "lockout": "L",
    "scroll-press": "^",
    "light": "P",
    "decimal-no": ".",
    "enter-yes": "E",
    **{digit: digit for digit in "0123456789"},
}
BAUD_RATES = (4800, 9600, 19200, 38400, 57600, 115200)
MODES = ("AUTO", "AM", "FM", "NFM", "WFM", "FMB")
AUDIO = {"all": "0", "analog": "1", "digital": "2"}
BANDS = ((250000, 5120000), (7580000, 8240000),
         (8490000, 8690000), (8940000, 9600000))


class ScannerError(Exception):
    pass


class ControlChannelTimeout(ScannerError):
    pass


class Rejected(ScannerError):
    pass


def frequency(mhz, model=MODEL):
    match = re.fullmatch(r"([0-9]{1,4})(?:\.([0-9]{1,4})0*)?", mhz)
    if not match:
        raise ValueError("enter MHz in 0.0001 MHz increments, for example 162.5500")
    units = int(match[1]) * 10000 + int((match[2] or "").ljust(4, "0"))
    bands = (*BANDS, (12400000, 13000000)) if model == MOBILE_MODEL else BANDS
    if not any(low <= units <= high for low, high in bands):
        raise ValueError("frequency is outside the scanner's published receive bands")
    return f"{units:08d}"


def display_mhz(code):
    return f"{int(code[:4])}.{code[4:]}"


def name(value):
    value = value.strip()
    if not re.fullmatch(r"[ -~]{1,16}", value) or "," in value:
        raise ValueError("names must contain 1–16 printable ASCII characters without commas")
    return value


# Uniden CIN wire values. Read positions include linkage fields omitted on write.
CHANNEL_SETTINGS = {
    "analog_tone": (3, 3), "tone_lockout": (4, 4), "locked": (5, 5),
    "priority": (6, 6), "attenuation": (7, 7), "digital_code": (12, 16),
    "number_tag": (13, 17), "alert_tone": (8, 8), "alert_level": (9, 9),
    "alert_color": (14, 18), "alert_pattern": (15, 19), "volume_offset": (16, 20),
}
TALKGROUP_SETTINGS = {"number_tag": (8, 12), "alert_tone": (4, 4), "alert_level": (5, 5),
                      "alert_color": (9, 13), "alert_pattern": (10, 14), "volume_offset": (11, 15)}
ALERT_COLORS = ("OFF", "RED", "BLUE", "MAGENTA", "GREEN", "CYAN", "YELLOW", "WHITE")
ENTRY_NUMBER_SETTINGS = {"alert_tone": (0, 9), "alert_level": (0, 15),
                         "alert_pattern": (0, 2), "volume_offset": (-3, 3)}
CHANNEL_FLAGS = ("locked", "priority", "attenuation", "tone_lockout")
CTCSS_TONES = """67.0 69.3 71.9 74.4 77.0 79.7 82.5 85.4 88.5 91.5 94.8 97.4 100.0 103.5 107.2
110.9 114.8 118.8 123.0 127.3 131.8 136.5 141.3 146.2 151.4 156.7 159.8 162.2 165.5 167.9
171.3 173.8 177.3 179.9 183.5 186.2 189.9 192.8 196.6 199.5 203.5 206.5 210.7 218.1 225.7
229.1 233.6 241.8 250.3 254.1""".split()
DCS_CODES = """023 025 026 031 032 036 043 047 051 053 054 065 071 072 073 074 114 115 116
122 125 131 132 134 143 145 152 155 156 162 165 172 174 205 212 223 225 226 243 244 245 246
251 252 255 261 263 265 266 271 274 306 311 315 325 331 332 343 346 351 356 364 365 371 411
412 413 423 431 432 445 446 452 454 455 462 464 465 466 503 506 516 523 526 532 546 565 606
612 624 627 631 632 654 662 664 703 712 723 731 732 734 743 754 006 007 015 017 021 050 141 214""".split()
ANALOG_CODES = {"Off": "0", "Search": "127",
                **{f"CTCSS {tone}": str(code) for code, tone in enumerate(CTCSS_TONES, 64)},
                **{f"DCS {tone}": str(code) for code, tone in enumerate(DCS_CODES, 128)}}
ANALOG_NAMES = {value: key for key, value in ANALOG_CODES.items()}


def validate_channel_options(values, audio):
    options = {}
    for key, value in values.items():
        if key in ("analog_tone", "tone_lockout") and audio != "analog":
            raise ValueError("Choose Analog Only to set CTCSS/DCS")
        if key == "digital_code" and audio != "digital":
            raise ValueError("Choose Digital Only to set a NAC or color code")
        if key in CHANNEL_FLAGS:
            if type(value) is not bool:
                raise ValueError(f"{key.replace('_', ' ').capitalize()} must be on or off")
        elif key == "analog_tone":
            value = re.sub(r"\s+", " ", value.strip().upper()) if isinstance(value, str) else ""
            match = re.fullmatch(r"CTCSS ([0-9]{2,3})", value)
            if match:
                value += ".0"
            value = {"SEARCH": "Search", "OFF": "Off"}.get(value, value)
            if value not in ANALOG_CODES:
                raise ValueError("Enter Off, Search, a CTCSS tone such as CTCSS 100.0, or a DCS code such as DCS 023")
        elif key == "digital_code":
            value = re.sub(r"\s+", " ", value.strip().upper()) if isinstance(value, str) else ""
            if value == "SEARCH":
                value = "Search"
            elif re.fullmatch(r"NAC [0-9A-F]{1,3}", value):
                value = f"NAC {value[4:]:0>3}"
            elif re.fullmatch(r"CC (?:[0-9]|1[0-5])", value) is None:
                raise ValueError("Enter Search, a P25 NAC such as NAC 293, or a DMR color code such as CC 7")
        elif key == "alert_color":
            value = value.strip().upper() if isinstance(value, str) else ""
            if value not in ALERT_COLORS:
                raise ValueError("Choose an alert light color")
        elif key in ENTRY_NUMBER_SETTINGS:
            low, high = ENTRY_NUMBER_SETTINGS[key]
            if not isinstance(value, str) or not re.fullmatch(r"[+-]?[0-9]{1,2}", value) or not low <= int(value) <= high:
                raise ValueError(f"Enter {key.replace('_', ' ')} from {low} to {high}")
            value = str(int(value))
        elif key == "number_tag":
            if isinstance(value, str) and value.strip().upper() in ("", "NONE"):
                value = "none"
            elif isinstance(value, str) and re.fullmatch(r"[0-9]{1,3}", value):
                value = str(int(value))
            else:
                raise ValueError("Enter a number tag from 0 to 999 or leave it blank")
        options[key] = value
    if options.get("tone_lockout") and options.get("analog_tone") in (None, "Off", "Search"):
        raise ValueError("Choose a specific CTCSS tone or DCS code to lock out")
    return options


def read_channel_options(reply, layout=CHANNEL_SETTINGS):
    result = {}
    for key, (_, position) in layout.items():
        if position >= len(reply):
            continue
        raw = reply[position].strip().upper()
        if key in CHANNEL_FLAGS and raw in ("0", "1"):
            result[key] = raw == "1"
        elif key == "analog_tone" and raw in ANALOG_NAMES:
            result[key] = ANALOG_NAMES[raw]
        elif key == "number_tag":
            if raw == "NONE":
                result[key] = "none"
            elif re.fullmatch(r"[0-9]{1,3}", raw):
                result[key] = str(int(raw))
        elif key == "alert_color" and raw in ALERT_COLORS:
            result[key] = raw
        elif key in ENTRY_NUMBER_SETTINGS:
            low, high = ENTRY_NUMBER_SETTINGS[key]
            if re.fullmatch(r"[+-]?[0-9]{1,2}", raw) and low <= int(raw) <= high:
                result[key] = str(int(raw))
        elif key == "digital_code":
            if raw == "SRCH":
                result[key] = "Search"
            elif re.fullmatch(r"100[0-9A-F]", raw):
                result[key] = f"CC {int(raw[-1], 16)}"
            elif re.fullmatch(r"40(?:9[6-9])|41(?:0[0-9]|1[01])", raw):
                result[key] = f"CC {int(raw) - 4096}"
            elif re.fullmatch(r"[0-9A-F]{1,3}", raw):
                result[key] = f"NAC {raw.zfill(3)}"
    return result


def apply_channel_options(args, options, layout=CHANNEL_SETTINGS):
    for key, value in options.items():
        if key in CHANNEL_FLAGS:
            value = int(value)
        elif key == "analog_tone":
            value = ANALOG_CODES[value]
        elif key == "digital_code":
            if value == "Search":
                value = "SRCH"
            elif value.startswith("CC "):
                value = f"{0x1000 + int(value[3:]):X}"
            else:
                value = value[4:]
        elif key == "number_tag" and value == "none":
            value = "NONE"
        args[layout[key][0]] = value


@dataclass(frozen=True)
class Channel:
    label: str
    frequency: str
    modulation: str
    audio: str
    options: dict = field(default_factory=dict, hash=False)


def load_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return parse_csv(file, MOBILE_MODEL)


def parse_csv(file, model=MODEL):
    groups = {}
    reader = csv.DictReader(file, strict=True)
    required = {"group", "name", "frequency_mhz"}
    optional = {"modulation", "audio_type", *CHANNEL_SETTINGS}
    headers = reader.fieldnames or []
    if (not required <= set(headers) <= required | optional
            or len(headers) != len(set(headers))):
        raise ValueError("CSV needs group, name, and frequency_mhz plus supported optional columns")
    for row in reader:
        try:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("wrong number of columns")
            group = name(row["group"])
            modulation = (row.get("modulation", "").strip() or "AUTO").upper()
            audio = (row.get("audio_type", "").strip() or "all").lower()
            if modulation not in MODES or audio not in AUDIO:
                raise ValueError("invalid modulation or audio type")
            options = {key: row[key].strip() for key in CHANNEL_SETTINGS if row.get(key, "").strip()}
            for key in CHANNEL_FLAGS:
                if key in options and options[key].lower() in ("true", "false"):
                    options[key] = options[key].lower() == "true"
            channel = Channel(name(row["name"]), frequency(row["frequency_mhz"].strip(), model),
                              modulation, audio, validate_channel_options(options, audio))
            groups.setdefault(group, []).append(channel)
        except ValueError as error:
            raise ValueError(f"CSV line {reader.line_num}: {error}") from error
    if not groups:
        raise ValueError("CSV has no channels")
    if len(groups) > 20 or sum(map(len, groups.values())) > 1000:
        raise ValueError("a conventional system allows up to 20 groups and 1,000 channels")
    return groups


class Scanner:
    def __init__(self, port):
        self.port = port
        self.model = MODEL
        self.synchronized = True
        self.scan_resumed = None
        self.control_channel_messages = deque(maxlen=100)

    def ask(self, command, *args, minimum=1):
        request = ",".join([command, *map(str, args)]).encode("ascii") + b"\r"
        self.synchronized = False
        if self.port.write(request) != len(request):
            raise ScannerError(f"{command}: incomplete serial write")
        deadline = monotonic() + 1.0
        reply = self.port.read_until(b"\r", size=4096)
        embedded_reply = EMBEDDED_LIVE_REPLIES.get(command)
        if embedded_reply:
            expected_prefix = command.encode("ascii") + b","
            saw_control_channel = False
            for _ in range(128):
                reply = reply.lstrip(b"\n")
                if not reply.endswith(b"\r"):
                    break
                stream_line = reply.startswith(CONTROL_CHANNEL_PREFIXES)
                if not reply.startswith(expected_prefix):
                    # A reply can interrupt the stream before it finishes even the prefix.
                    match = embedded_reply.search(reply)
                    if match and match.start() and (stream_line or any(
                        prefix.startswith(reply[:match.start()]) for prefix in CONTROL_CHANNEL_PREFIXES
                    )):
                        reply = match[0]
                        break
                if stream_line:
                    saw_control_channel = True
                    self.control_channel_messages.append(reply[:-1].decode("ascii", errors="replace"))
                elif reply.strip(b"\r\t "):
                    break
                if monotonic() >= deadline:
                    break
                reply = self.port.read_until(b"\r", size=4096)
            reply = reply.lstrip(b"\n")
            blank = not reply.strip(b"\r\t ")
            if saw_control_channel and (blank or not reply.endswith(b"\r") or reply.startswith(CONTROL_CHANNEL_PREFIXES)):
                raise ControlChannelTimeout(f"{command}: control-channel data arrived without a scanner reply. "
                                            "On the BCD996P2, use the rear port for C-CH Output, or turn it off.")
            if blank:
                reply = b""
        if not reply.endswith(b"\r"):
            raise ScannerError(f"{command}: no complete reply. Check USB, baud rate and scanner mode.")
        if command == "KEY" and reply == b"OK\r":
            self.synchronized = True
            return ["OK"]
        try:
            # STS LCD cells may use bytes above ASCII. Retain one character per cell
            # until the display fields have been separated.
            encoding = "latin-1" if command == "STS" else "ascii"
            prefix, *data = reply[:-1].decode(encoding).split(",")
        except UnicodeDecodeError as error:
            raise ScannerError(f"{command}: invalid serial data") from error
        errors = ("ERR", "NG", "FER", "ORER")
        if prefix in errors or (prefix == command and data and data[0] in errors and len(data) == 1):
            self.synchronized = True
            raise Rejected(f"{command}: scanner returned {prefix if prefix in errors else data[0]}")
        if prefix != command or len(data) < minimum:
            raise ScannerError(f"{command}: unexpected reply {reply!r}")
        self.synchronized = True
        return data

    def set(self, command, *args):
        if self.ask(command, *args) != ["OK"]:
            raise ScannerError(f"{command}: expected an acknowledgement")

    def identify(self):
        model = self.ask("MDL")
        if len(model) != 1 or model[0] not in SUPPORTED_MODELS:
            raise ScannerError("Connected scanner must report model BCD325P2 or BCD996P2")
        self.model = model[0]
        return self.ask("VER")[0]

    def live_display(self):
        form, *fields = self.ask("STS")
        if not re.fullmatch(r"[01]{4,8}", form):
            raise ScannerError("STS: unexpected display format")

        # The LCD text is fixed-width and can itself contain a comma.
        row_count = len(form)
        row_pattern = r"(.{16}),([ *_]{16}|),"
        fixed = re.fullmatch(row_pattern * row_count + r"(.*)", ",".join(fields), re.DOTALL)
        if fixed:
            fields = list(fixed.groups()[:-1]) + fixed.groups()[-1].split(",")
        rows_end = row_count * 2
        if len(fields) < rows_end + 7 or fields[rows_end] not in ("0", "1"):
            raise ScannerError("STS: incomplete display data")
        rows = []
        for index, size in enumerate(form):
            raw, style = fields[2 * index:2 * index + 2]
            row = {"text": re.sub(r"[^ -~]", "·", raw), "style": style, "large": size == "1"}
            if size == "0":
                glyphs = []
                for match in LCD_SYMBOLS.finditer(raw):
                    glyph = {"start": match.start(), "cells": len(match[0])}
                    if match.lastgroup == "signal":
                        glyph["kind"] = "signal"
                    elif match[0] in LCD_ACTIVITY:
                        glyph.update(kind="activity", bars=LCD_ACTIVITY[match[0]])
                    elif match[0] in LCD_CLOSE_CALL:
                        glyph.update(kind="close-call", label=LCD_CLOSE_CALL[match[0]],
                                     dnd=match[0] == "\xb5\xb6")
                    else:
                        text, label, reverse = LCD_GLYPHS[match[0]]
                        glyph.update(text=text, label=label, reverse=reverse)
                    glyphs.append(glyph)
                if glyphs:
                    row["glyphs"] = glyphs
            rows.append(row)
        signal_index = rows_end + 6
        # The handheld protocol lists five fields before the signal level,
        # while some STS replies include an extra field there.
        if self.model == MODEL and fields[signal_index] in ("RED", "OFF"):
            signal_index -= 1
        signal = fields[signal_index]
        # Some STS replies omit the dimmer or return an empty slot.
        color = fields[signal_index + 1] if len(fields) > signal_index + 1 else ""
        dimmer = fields[signal_index + 2] if len(fields) > signal_index + 2 else ""
        return {
            "rows": rows,
            "signal": int(signal) if signal in ("0", "1", "2", "3", "4", "5") else None,
            "backlight_on": dimmer in ("1", "2", "3") and (self.model != MOBILE_MODEL or color != "OFF"),
            "receiving": fields[rows_end:rows_end + 2] == ["1", "0"],
            "battery_low": self.model != MOBILE_MODEL and fields[rows_end + 2] == "1",
            **({
                "backlight_color": color.lower() if color in MOBILE_LCD_COLORS else None,
                "close_call": fields[rows_end + 4] == "1",
                "alert": fields[rows_end + 5] == "1",
                "weather_alert": fields[rows_end + 3] if fields[rows_end + 3] not in ("", "0") else None,
            } if self.model == MOBILE_MODEL else {}),
        }

    def press_live_key(self, action):
        if action in MOBILE_ONLY_KEYS:
            if self.model != MOBILE_MODEL:
                raise ScannerError("That control requires a BCD996P2.")
            self.set("KEY", *MOBILE_ONLY_KEYS[action])
            return
        code = MOBILE_KEYS.get(action, LIVE_KEYS[action]) if self.model == MOBILE_MODEL else LIVE_KEYS[action]
        self.set("KEY", code, "P")

    def read_site_quick_key_pages(self):
        pages = self.ask("QSL", minimum=10)[:10]
        if any(not re.fullmatch(r"[012]{10}", page) for page in pages):
            raise ScannerError("QSL: scanner returned invalid quick key states")
        return pages

    def site_quick_key(self, key=None, enabled=None):
        pages = self.read_site_quick_key_pages()
        result = {}
        if key is not None:
            page, digit = divmod(key, 10)
            column = (digit - 1) % 10  # The display orders each page as 1–9, then 0.
            state = pages[page][column]
            if state != "0" and enabled is not None:
                desired = "1" if enabled else "2"
                if state != desired:
                    row = pages[page]
                    pages[page] = row[:column] + desired + row[column + 1:]
                    self.set("QSL", *pages)
                    pages = self.read_site_quick_key_pages()
                    state = pages[page][column]
                    if state != desired:
                        raise ScannerError(f"QSL: quick key {key} did not confirm the requested state")
            result = {"key": key, "enabled": None if state == "0" else state == "1"}
        result["enabled_keys"] = [
            page * 10 + digit for page, row in enumerate(pages)
            for digit in range(10) if row[(digit - 1) % 10] == "1"
        ]
        return result

    @contextmanager
    def programming(self, *, resume_scan=False):
        self.scan_resumed = None
        self.set("PRG")
        try:
            yield
        finally:
            active_error = sys.exc_info()[0] is not None
            if self.synchronized:
                try:
                    self.set("EPG")
                except (OSError, ScannerError) as error:
                    if not active_error:
                        raise
                    print(f"Could not exit programming mode: {error}", file=sys.stderr)
                else:
                    if resume_scan:
                        try:
                            self.press_live_key("scan")
                        except (OSError, ScannerError) as error:
                            self.scan_resumed = False
                            print(f"Could not resume scanning: {error}", file=sys.stderr)
                        else:
                            self.scan_resumed = True
            else:
                print("Serial replies are out of sync. Power-cycle the scanner if it shows Remote Mode.",
                      file=sys.stderr)

    def chain(self, command, start, end, forward, minimum):
        if start in ("", "-1", "0"):
            if end not in ("", "-1", "0"):
                raise ScannerError(f"{command}: inconsistent list bounds")
            return
        index = start
        seen = set()
        while True:
            if not index.isascii() or not index.isdecimal() or int(index) < 1 or index in seen:
                raise ScannerError(f"{command}: invalid or repeated memory index {index!r}")
            seen.add(index)
            fields = self.ask(command, index, minimum=minimum)
            yield int(index), fields
            if index == end:
                return
            index = fields[forward]

    def systems(self):
        count, = self.ask("SCT")
        if not count.isascii() or not count.isdecimal() or int(count) > 500:
            raise ScannerError("SCT: invalid system count")
        if int(count) == 0:
            return []
        chain = self.chain("SIN", self.ask("SIH")[0], self.ask("SIT")[0], 12, 15)
        systems = list(chain)
        if len(systems) != int(count):
            raise ScannerError("System count and linked list disagree")
        return systems

    def snapshot(self, firmware):
        result = {"format_version": 2, "model": self.model, "firmware": firmware,
                  "exported_utc": datetime.now(timezone.utc).isoformat(), "systems": []}
        for system_index, fields in self.systems():
            system = {"index": system_index, "type": fields[0], "name": fields[1],
                      "system_fields": fields}
            result["systems"].append(system)
            if fields[0] == "P25S":
                from trunk import snapshot_p25
                snapshot_p25(self, system, fields[13:15])
            if fields[0] == "TRBO":
                from trunk import snapshot_sites
                system["sites"] = list(snapshot_sites(self, fields[13:15]))
            if fields[0] != "CNV":
                continue
            system["groups"] = []
            for group_index, group in self.chain("GIN", *fields[13:15], 5, 9):
                entry = {"index": group_index, "name": group[1], "group_fields": group,
                         "channels": []}
                system["groups"].append(entry)
                for channel_index, channel in self.chain("CIN", *group[7:9], 11, 16):
                    mhz = display_mhz(channel[1]) if re.fullmatch(r"[0-9]{8}", channel[1]) else None
                    entry["channels"].append({"index": channel_index, "name": channel[0],
                                              "frequency_mhz": mhz, "modulation": channel[2],
                                              "channel_fields": channel})
        return result

    def allocate(self, command, *args):
        fields = self.ask(command, *args)
        if fields == ["-1"]:
            raise Rejected(f"{command}: scanner reports insufficient memory or no available slots")
        if len(fields) != 1 or not re.fullmatch(r"[1-9][0-9]*", fields[0]):
            raise ScannerError(f"{command}: unexpected memory index {fields!r}")
        return fields[0]

    def import_system(self, system_name, groups, *, quick_key=None):
        for channels in groups.values():
            for channel in channels:
                frequency(display_mhz(channel.frequency), self.model)
        systems = self.systems()
        if len(systems) >= 500:
            raise ScannerError("The scanner is at the 500-system limit.")
        if any(fields[1].strip().casefold() == system_name.casefold() for _, fields in systems):
            raise ScannerError(f"A system named {system_name!r} already exists")
        if quick_key is not None and (type(quick_key) is not int or not 0 <= quick_key <= 99):
            raise ValueError("Choose a system quick key from 0 to 99.")
        key = "." if quick_key is None else str(quick_key)
        system = None
        try:
            system = self.allocate("CSY", "CNV", 0)
            self.set("SIN", system, system_name, key, "", 1, *[""] * 17)
            for group_name, channels in groups.items():
                group = self.allocate("AGC", system)
                self.set("GIN", group, group_name, ".", 0, "", "", "", 0)
                for channel in channels:
                    self.import_channel(group, channel)
            self.set("SIN", system, system_name, key, "", 0, *[""] * 17)
            if quick_key is not None and self.ask("SIN", system, minimum=3)[2].strip() != key:
                raise ScannerError("SIN: The scanner did not confirm the conventional system quick key")
        except (OSError, ScannerError, KeyboardInterrupt):
            if system:
                print(f"Import interrupted after creating system index {system}. "
                      "Inspect the scanner for a partial system before retrying.", file=sys.stderr)
            elif not self.synchronized:
                print("System creation could not be confirmed. Inspect the scanner before retrying.",
                      file=sys.stderr)
            raise
        return system

    def import_channel(self, group, channel):
        index = self.allocate("ACC", group)
        args = [channel.label, channel.frequency, channel.modulation,
                "", 0, 0, 0, 0, 0, 0, "", AUDIO[channel.audio], "", "", "", "", ""]
        apply_channel_options(args, channel.options)
        self.set("CIN", index, *args)
        readback = self.ask("CIN", index, minimum=16)
        actual = (readback[0].strip(), readback[1], readback[2], readback[15])
        expected = (channel.label, channel.frequency, channel.modulation, AUDIO[channel.audio])
        # AUTO may be reported as the effective band modulation.
        if channel.modulation == "AUTO" and actual[2] in MODES:
            actual = (actual[0], actual[1], "AUTO", actual[3])
        if actual != expected:
            raise ScannerError(f"Channel {channel.label!r} readback differs: {actual!r}")
        saved = read_channel_options(readback)
        if any(saved.get(key) != value for key, value in channel.options.items()):
            raise ScannerError(f"Channel {channel.label!r} did not verify all channel options")


def serial_ports():
    try:
        from serial.tools import list_ports
    except ImportError as error:
        raise ScannerError(SERIAL_INSTALL) from error
    return sorted(list_ports.comports())


def find_scanner_port():
    devices = {}
    for port in serial_ports():
        labels = (port.product, port.description, port.interface, port.hwid)
        if any(MODEL_LABEL.search(label) for label in labels if label):
            devices[os.path.realpath(port.device)] = port.device
    # Prefer the persistent USB name when available, avoiding duplicate aliases.
    for path in sorted(Path("/dev/serial/by-id").glob("usb-*")):
        if path.is_symlink() and path.exists() and MODEL_LABEL.search(path.name):
            devices[os.path.realpath(path)] = str(path)
    if not devices:
        raise ScannerError("No BCD325P2 or BCD996P2 USB port found. Connect and turn on the scanner, "
                           "or use --port to select its device explicitly.")
    if len(devices) > 1:
        raise ScannerError("More than one BCD325P2 or BCD996P2 USB port found. Use --port to select one: "
                           + ", ".join(sorted(devices.values())))
    return next(iter(devices.values()))


@contextmanager
def connect(device, baud, *, timeout=3):
    try:
        import serial
    except ImportError as error:
        raise ScannerError(SERIAL_INSTALL) from error
    with serial.Serial(device, baud, timeout=timeout, write_timeout=timeout, exclusive=True) as port:
        port.reset_input_buffer()
        yield Scanner(port)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="scanner USB serial device (default: auto-detect)")
    parser.add_argument("--baud", type=int, choices=BAUD_RATES, default=115200)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ports", help="list USB serial ports")
    commands.add_parser("identify", help="read model and firmware without entering programming mode")
    export = commands.add_parser("export", help="save a conventional memory snapshot as JSON")
    export.add_argument("output", type=Path)
    upload = commands.add_parser("import-csv", help="preview or add a conventional system")
    upload.add_argument("csv", type=Path)
    upload.add_argument("--system", required=True, type=name)
    upload.add_argument("--write", action="store_true", help="apply the import over USB")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "import-csv":
            groups = load_csv(args.csv)
            print(f"{args.system}: {len(groups)} groups, {sum(map(len, groups.values()))} channels")
            for group, channels in groups.items():
                for channel in channels:
                    print(f"  {group} / {channel.label}: {display_mhz(channel.frequency)} MHz "
                          f"({channel.modulation}, {channel.audio})")
            if not args.write:
                print("Preview only. Use --write to add this system to the scanner.")
                return 0

        if args.command == "ports":
            ports = serial_ports()
            for port in ports:
                print(f"{port.device}  {port.description}  [{port.hwid}]")
            if not ports:
                print("No serial ports found.")
            return 0
        with connect(args.port or find_scanner_port(), args.baud) as scanner:
            firmware = scanner.identify()
            if args.command == "identify":
                print(f"{scanner.model} — {firmware}")
            elif args.command == "export":
                with scanner.programming():
                    snapshot = scanner.snapshot(firmware)
                with args.output.open("x", encoding="utf-8") as file:
                    json.dump(snapshot, file, ensure_ascii=True, indent=2)
                    file.write("\n")
                print(f"Saved {args.output}")
            else:
                with scanner.programming():
                    system = scanner.import_system(args.system, groups)
                print(f"Created {args.system!r} at scanner index {system}. Press Scan to resume.")
        return 0
    except (OSError, ScannerError, ValueError, csv.Error) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
