#!/usr/bin/env python3
"""Program a Uniden BCD325P2 or BCD996P2 over USB."""
import argparse
from contextlib import contextmanager
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys

MODEL = "BCD325P2"
MOBILE_MODEL = "BCD996P2"
SUPPORTED_MODELS = (MODEL, MOBILE_MODEL)
MODEL_LABEL = re.compile(r"(?<![A-Z0-9])BCD[ _-]*(?:325|996)[ _-]*P2(?![A-Z0-9])", re.I)
MOBILE_KEYS = {"light": "V", "scroll-press": "F"}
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


class Rejected(ScannerError):
    pass


def frequency(mhz):
    match = re.fullmatch(r"([0-9]{1,3})(?:\.([0-9]{1,4})0*)?", mhz)
    if not match:
        raise ValueError("enter MHz in 0.0001 MHz increments, for example 162.5500")
    units = int(match[1]) * 10000 + int((match[2] or "").ljust(4, "0"))
    if not any(low <= units <= high for low, high in BANDS):
        raise ValueError("frequency is outside the scanner's published receive bands")
    return f"{units:08d}"


def display_mhz(code):
    return f"{int(code[:4])}.{code[4:]}"


def name(value):
    value = value.strip()
    if not re.fullmatch(r"[ -~]{1,16}", value) or "," in value:
        raise ValueError("names must contain 1–16 printable ASCII characters without commas")
    return value


@dataclass(frozen=True)
class Channel:
    label: str
    frequency: str
    modulation: str
    audio: str


def load_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return parse_csv(file)


def parse_csv(file):
    groups = {}
    reader = csv.DictReader(file, strict=True)
    required = {"group", "name", "frequency_mhz"}
    optional = {"modulation", "audio_type"}
    headers = reader.fieldnames or []
    if (not required <= set(headers) <= required | optional
            or len(headers) != len(set(headers))):
        raise ValueError("CSV columns must be group,name,frequency_mhz[,modulation,audio_type]")
    for row in reader:
        try:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("wrong number of columns")
            group = name(row["group"])
            modulation = (row.get("modulation", "").strip() or "AUTO").upper()
            audio = (row.get("audio_type", "").strip() or "all").lower()
            if modulation not in MODES or audio not in AUDIO:
                raise ValueError("invalid modulation or audio type")
            channel = Channel(name(row["name"]), frequency(row["frequency_mhz"].strip()),
                              modulation, audio)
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

    def ask(self, command, *args, minimum=1):
        request = ",".join([command, *map(str, args)]).encode("ascii") + b"\r"
        self.synchronized = False
        if self.port.write(request) != len(request):
            raise ScannerError(f"{command}: incomplete serial write")
        reply = self.port.read_until(b"\r", size=4096)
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
        rows = [
            {
                "text": re.sub(r"[^ -~]", "·", fields[2 * index]),
                "style": fields[2 * index + 1],
                "large": size == "1",
            }
            for index, size in enumerate(form)
        ]
        signal = fields[rows_end + 6]
        # Some STS replies omit the dimmer or return an empty slot.
        color = fields[rows_end + 7] if len(fields) > rows_end + 7 else ""
        dimmer = fields[rows_end + 8] if len(fields) > rows_end + 8 else ""
        return {
            "rows": rows,
            "signal": int(signal) if signal in ("0", "1", "2", "3", "4", "5") else None,
            "backlight_on": dimmer in ("1", "2", "3") and (self.model != MOBILE_MODEL or color != "OFF"),
            "receiving": fields[rows_end:rows_end + 2] == ["1", "0"],
            "battery_low": self.model != MOBILE_MODEL and fields[rows_end + 2] == "1",
        }

    def press_live_key(self, action):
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

    def import_system(self, system_name, groups):
        if any(fields[1].strip().casefold() == system_name.casefold()
               for _, fields in self.systems()):
            raise ScannerError(f"A system named {system_name!r} already exists")
        system = None
        try:
            system = self.allocate("CSY", "CNV", 0)
            self.set("SIN", system, system_name, ".", "", 1, *[""] * 17)
            for group_name, channels in groups.items():
                group = self.allocate("AGC", system)
                self.set("GIN", group, group_name, ".", 0, "", "", "", 0)
                for channel in channels:
                    self.import_channel(group, channel)
            self.set("SIN", system, system_name, ".", "", 0, *[""] * 17)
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
        self.set("CIN", index, channel.label, channel.frequency, channel.modulation,
                 "", 0, 0, 0, 0, 0, 0, "", AUDIO[channel.audio], "", "", "", "", "")
        readback = self.ask("CIN", index, minimum=16)
        actual = (readback[0].strip(), readback[1], readback[2], readback[15])
        expected = (channel.label, channel.frequency, channel.modulation, AUDIO[channel.audio])
        # AUTO may be reported as the effective band modulation.
        if channel.modulation == "AUTO" and actual[2] in MODES:
            actual = (actual[0], actual[1], "AUTO", actual[3])
        if actual != expected:
            raise ScannerError(f"Channel {channel.label!r} readback differs: {actual!r}")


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
def connect(device, baud):
    try:
        import serial
    except ImportError as error:
        raise ScannerError(SERIAL_INSTALL) from error
    with serial.Serial(device, baud, timeout=3, write_timeout=3, exclusive=True) as port:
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
