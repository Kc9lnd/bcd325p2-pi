#!/usr/bin/env python3
"""Serve the Uniden programmer on the host's loopback or Tailscale IPv4 address."""
import argparse
import base64
import csv
import errno
from concurrent.futures import Future
from datetime import datetime, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import threading
from time import monotonic

from dmr import apply_update, get_plan, index, read_site, read_sites, read_systems, validate_update
from memory import apply_operation, prepare_operation, read_band_plan, read_memory, read_memory_usage, read_quick_key_usage, selector, validate_operation
from alert_settings import ALERT_SECTIONS, alert_snapshot, alert_target, read_alert_settings, validate_alert_changes, write_alert_settings
from full_backup import (CONFIRM_FULL, SECTION_BACKUPS, capture_full_backup, capture_section_backup,
                         full_replacement, is_full_backup, restore_device, restore_section,
                         validate_backup, validate_section_backup)
from profiles import CONFIRM, apply_quick_key_states, capture, replacement, validate_profile
from radio_settings import adjust_volume, read_settings, validate_settings, write_settings
from trunk import TRUNK_TYPES, program_trunk, validate_p25, validate_trunk
from rr_import import apply_import, parse_channels, parse_sites, parse_talkgroups, plan_import, targets, validate_selection
from scanner import (CTCSS_TONES, DCS_CODES, BAUD_RATES, LIVE_KEYS, MOBILE_MODEL, MOBILE_ONLY_KEYS, MODEL, ControlChannelTimeout, ScannerError, connect, display_mhz,
                     find_scanner_port, name, parse_csv)

TAILNET = ipaddress.IPv4Network("100.64.0.0/10")
LOOPBACK = ipaddress.IPv4Network("127.0.0.0/8")
MAX_REQUEST = 256 * 1024
PROFILE_REQUEST = 32 * 1024 * 1024
PROJECT_ROOT = Path(__file__).resolve().parent
LIVE_SERIAL_TIMEOUT = 0.5
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/dmr.js": ("dmr.js", "text/javascript; charset=utf-8"),
    "/profiles.js": ("profiles.js", "text/javascript; charset=utf-8"),
    "/memory.js": ("memory.js", "text/javascript; charset=utf-8"),
    "/rr.js": ("rr.js", "text/javascript; charset=utf-8"),
}
USERNAME = "scanner"
PROFILE_UPLOADS = {"/api/profile-preview", "/api/profile-replace", "/api/profile-quick-keys"}
SECTION_BACKUP_PATHS = {"/api/section-backup-export", "/api/section-backup-preview", "/api/section-backup-restore"}
API_PATHS = PROFILE_UPLOADS | SECTION_BACKUP_PATHS | {"/api/full-backup-export", "/api/alert-overview", "/api/profile-export", "/api/live-volume", "/api/site-quick-key", "/api/enabled-quick-keys", "/api/live-display", "/api/live-key", "/api/identify", "/api/export", "/api/preview", "/api/program",
             "/api/p25-preview", "/api/p25-program", "/api/trunk-preview", "/api/trunk-program", "/api/settings", "/api/settings-save",
             "/api/alert-settings", "/api/alert-settings-save",
             "/api/dmr-systems", "/api/dmr-sites", "/api/dmr-site",
             "/api/dmr-preview", "/api/dmr-save",
             "/api/memory", "/api/memory-usage", "/api/quick-key-usage", "/api/site-band-plan", "/api/memory-preview", "/api/memory-save",
             "/api/rr-parse", "/api/rr-targets", "/api/rr-preview", "/api/rr-program"}


class Busy(ScannerError):
    reason = "request_in_progress"


class UsbPortBusy(Busy):
    reason = "usb_port_in_use"


class Radio:
    def __init__(self, device, baud):
        self.device = device
        self.baud = baud
        self.lock = threading.Lock()
        self.live_read_lock = threading.Lock()
        self.live_read = None
        self.live_identity = None
        self.live_identity_expires = 0

    def run(self, action, system=None, groups=None):
        if action != "live-display":
            return self.run_serial(action, system, groups)

        with self.live_read_lock:
            pending = self.live_read
            if pending is None:
                self.live_read = Future()
        if pending is not None:
            try:
                return pending.result(timeout=6).copy()
            except TimeoutError:
                if pending.done():
                    raise
                raise Busy("A live scanner read is still in progress.") from None

        try:
            result = self.run_serial(action)
            self.live_read.set_result(result.copy())
            return result
        except BaseException as error:
            self.live_read.set_exception(error)
            raise
        finally:
            with self.live_read_lock:
                self.live_read = None

    def run_serial(self, action, system=None, groups=None):
        if not self.lock.acquire(blocking=False):
            raise Busy("The scanner is busy. Wait for the current operation to finish.")
        try:
            device = self.device or find_scanner_port()
            serial_options = {"timeout": LIVE_SERIAL_TIMEOUT} if action == "live-display" else {}
            connection = connect(device, self.baud, **serial_options)
            with connection as scanner:
                if action == "live-display":
                    scanner.control_channel_messages.clear()
                    result = {}
                    try:
                        if (self.live_identity and self.live_identity["port"] == device
                                and monotonic() < self.live_identity_expires):
                            scanner.model = self.live_identity["model"]
                        else:
                            firmware = scanner.identify()
                            self.live_identity = {"model": scanner.model, "firmware": firmware,
                                                  "port": device, "baud": self.baud}
                            self.live_identity_expires = monotonic() + 30
                        result["connection"] = self.live_identity
                        result.update(scanner.live_display())
                    except (ScannerError, OSError) as error:
                        if isinstance(error, ControlChannelTimeout):
                            result["control_channel_timeout"] = True
                        else:
                            self.live_identity = None
                        if not result and not scanner.control_channel_messages:
                            raise
                        result["display_error"] = str(error)
                    result["control_channel_messages"] = list(scanner.control_channel_messages)
                    return result
                firmware = scanner.identify()
                if action == "identify":
                    self.live_identity = None
                    return {"model": scanner.model, "firmware": firmware, "port": device, "baud": self.baud}
                if action == "live-key":
                    scanner.press_live_key(system)
                    return {"sent": system}
                if action == "live-volume":
                    return adjust_volume(scanner, **system)
                result = None
                try:
                    with scanner.programming(resume_scan=True):
                        result = self.programming_action(scanner, firmware, action, system, groups)
                except (ScannerError, OSError) as error:
                    if action == "profile-replace" and result is not None:
                        raise ScannerError("The replacement was written, but the scanner did not confirm leaving "
                                           f"programming mode. Recovery profile: {result['backup']}. {error}") from error
                    raise
                if action == "profile-replace":
                    full = is_full_backup(system)
                    profile = system["profile"] if full else system
                    # Commit the new assignments before setting their enabled states.
                    scan_resumed = scanner.scan_resumed
                    try:
                        with scanner.programming(resume_scan=True):
                            result["quick_keys"] = apply_quick_key_states(scanner, profile)
                    except (ScannerError, OSError, ValueError) as error:
                        result["quick_keys_error"] = str(error)
                        if scanner.scan_resumed is None and not scanner.synchronized:
                            scanner.scan_resumed = False
                        elif scanner.scan_resumed is None:
                            scanner.scan_resumed = scan_resumed
                    if full:
                        try:
                            with scanner.programming(resume_scan=True):
                                restore_device(scanner, system)
                            result["device_restored"] = True
                        except (ScannerError, OSError, ValueError) as error:
                            result["device_error"] = str(error)
                return {**result, "_scan_resumed": scanner.scan_resumed}
        except OSError as error:
            if error.errno in (errno.EAGAIN, errno.EBUSY):
                raise UsbPortBusy("The USB port is in use. Close any other scanner app or pause the "
                                  "MBNet collector if it is using this scanner.") from error
            raise
        finally:
            self.lock.release()

    @staticmethod
    def programming_action(scanner, firmware, action, system, groups):
        if action == "site-quick-key":
            return scanner.site_quick_key(system, groups)
        if action == "named-quick-keys":
            key, enabled = system
            result = scanner.site_quick_key(key, enabled)
            if not result["enabled_keys"]:
                return {**result, "systems_by_key": {}}
            try:
                usage = read_quick_key_usage(scanner)
            except (ScannerError, OSError):
                return {**result, "system_names_incomplete": True}
            names = {key: set() for key in result["enabled_keys"]}
            for owner in usage["assignments"]:
                assigned = int(owner["key"])
                if assigned in names:
                    names[assigned].add(owner["system_name"].strip())
            return {**result, "systems_by_key": {key: sorted(labels, key=str.casefold)
                                                for key, labels in names.items()},
                    "system_names_incomplete": not usage["complete"]}
        if action == "export":
            return scanner.snapshot(firmware)
        if action == "section-backup-export":
            return capture_section_backup(scanner, system)
        if action in ("section-backup-preview", "section-backup-restore"):
            return restore_section(scanner, system, groups)
        if action == "full-backup-export":
            return capture_full_backup(scanner, firmware)
        if action == "alert-overview":
            return alert_snapshot(scanner, [system])
        if action == "profile-export":
            return capture(scanner, firmware)
        if action == "profile-quick-keys":
            return apply_quick_key_states(scanner, system)
        if action in ("profile-preview", "profile-replace"):
            replace = full_replacement if is_full_backup(system) else replacement
            return replace(scanner, firmware, system, groups)
        if action == "rr-targets":
            return {"systems": targets(scanner)}
        if action == "rr-preview":
            return plan_import(scanner, system)
        if action == "rr-program":
            return apply_import(scanner, system, groups)
        if action == "memory-usage":
            return read_memory_usage(scanner)
        if action == "quick-key-usage":
            return read_quick_key_usage(scanner)
        if action == "memory":
            return read_memory(scanner, system, overview=groups)
        if action == "site-band-plan":
            return read_band_plan(scanner, system)
        if action == "memory-preview":
            return prepare_operation(scanner, system)
        if action == "memory-save":
            return apply_operation(scanner, system, groups)
        if action == "dmr-systems":
            return read_systems(scanner)
        if action == "dmr-sites":
            return read_sites(scanner, system)
        if action == "dmr-site":
            return read_site(scanner, system, groups)
        if action == "dmr-preview":
            return get_plan(scanner, system)
        if action == "dmr-save":
            return apply_update(scanner, system, groups)
        if action == "alert-settings":
            return {"settings": read_alert_settings(scanner, system)}
        if action == "alert-settings-save":
            return {"saved": write_alert_settings(scanner, system, groups)}
        if action == "settings":
            return {"settings": read_settings(scanner)}
        if action == "settings-save":
            return {"saved": write_settings(scanner, system)}
        if action in ("p25-program", "trunk-program"):
            index = program_trunk(scanner, system)
            return {"system": system["name"], "index": index}
        if isinstance(system, tuple):
            system, quick_key = system
            index = scanner.import_system(system, groups, quick_key=quick_key)
            return {"system": system, "index": index, "quick_key": quick_key}
        index = scanner.import_system(system, groups)
        return {"system": system, "index": index}


class Server(ThreadingHTTPServer):
    # Finish a USB transaction and close the port if the server is stopped.
    daemon_threads = False

    def __init__(self, address, radio, password):
        self.radio = radio
        self.authorization = (
            b"Basic " + base64.b64encode(f"{USERNAME}:{password}".encode("ascii"))
            if password is not None else None
        )
        super().__init__(address, Handler)
        host, port = self.server_address
        self.hosts = {f"{host}:{port}"}
        if host == "127.0.0.1":
            self.hosts.add(f"localhost:{port}")


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def respond(self, status, body, content_type, **headers):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "connect-src 'self' https://api.github.com; frame-ancestors 'none'; base-uri 'none'")
        for key, value in headers.items():
            self.send_header(key, value)
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def respond_json(self, status, data, **headers):
        body = json.dumps(data, ensure_ascii=True).encode("ascii")
        self.respond(status, body, "application/json", **headers)

    def authorized(self):
        host = self.headers.get("Host")
        if host not in self.server.hosts:
            self.respond_json(400, {"error": "Open the address printed on the Pi."})
            return False
        if self.server.authorization is None:
            network = LOOPBACK if self.server.server_address[0] == "127.0.0.1" else TAILNET
            if ipaddress.IPv4Address(self.client_address[0]) not in network:
                self.respond_json(403, {"error": "Open the app from this Pi or an allowed Tailscale device."})
                return False
        else:
            supplied = self.headers.get("Authorization", "").encode("utf-8")
            if not secrets.compare_digest(self.server.authorization, supplied):
                self.respond_json(401, {"error": "Sign in using the credentials shown on the Pi."},
                                  **{"WWW-Authenticate": 'Basic realm="Uniden Scanner Programmer"'})
                return False
        if self.command == "POST" and self.headers.get("Origin") != f"http://{host}":
            self.respond_json(403, {"error": "Open the app directly to send scanner commands."})
            return False
        return True

    def do_GET(self):
        if not self.authorized():
            return
        if self.path == "/example-channels.csv":
            self.respond(200, (PROJECT_ROOT / "example-channels.csv").read_bytes(),
                         "text/csv; charset=utf-8")
        elif self.path == "/example-p25.json":
            self.respond(200, (PROJECT_ROOT / "example-p25.json").read_bytes(),
                         "application/json; charset=utf-8")
        elif self.path in ASSETS:
            filename, content_type = ASSETS[self.path]
            body = (PROJECT_ROOT / filename).read_bytes()
            if self.path == "/":
                groups = []
                for label, values, unit in (("CTCSS", CTCSS_TONES, " Hz"), ("DCS", sorted(DCS_CODES), "")):
                    options = "".join(f'<option value="{escape(label + " " + value)}">{escape(value + unit)}</option>'
                                      for value in values)
                    groups.append(f'<optgroup label="{label}">{options}</optgroup>')
                body = body.replace(b"<!-- analog-tone-options -->", "".join(groups).encode("ascii"), 1)
            self.respond(200, body, content_type)
        else:
            self.respond_json(404, {"error": "Page not found."})

    def do_POST(self):
        if not self.authorized():
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        max_length = 2 * 1024 * 1024 if self.path == "/api/rr-parse" else MAX_REQUEST
        if self.path in PROFILE_UPLOADS:
            max_length = PROFILE_REQUEST
        if not 0 < length <= max_length:
            self.respond_json(413, {"error": f"Request must be between 1 byte and {max_length // 1024} KiB."})
            return
        if self.headers.get_content_type() != "application/json":
            self.respond_json(415, {"error": "Expected a JSON request."})
            return
        if self.path not in API_PATHS:
            self.respond_json(404, {"error": "Operation not found."})
            return
        try:
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object.")
            result, headers = self.dispatch(data)
        except (ValueError, csv.Error, RecursionError) as error:
            self.respond_json(400, {"error": str(error)})
        except Busy as error:
            self.respond_json(409, {"error": str(error), "busy_reason": error.reason})
        except (ScannerError, OSError) as error:
            message = str(error)
            if self.path == "/api/live-display":
                self.log_error("Live display failed: %r", message)
            if self.path in {"/api/program", "/api/p25-program", "/api/trunk-program"}:
                message += " Check the scanner for a partial system before retrying."
            if self.path == "/api/rr-program":
                message += " Some entries may have been saved. Read the scanner again before retrying."
            if self.path == "/api/dmr-save":
                message += " Read the site again before retrying. Some changes may have been saved."
            if self.path in {"/api/settings-save", "/api/alert-settings-save"}:
                message += " Some settings may have been saved. Read them again before retrying."
            self.respond_json(503, {"error": message})
        else:
            scan_resumed = result.pop("_scan_resumed", None)
            if scan_resumed is not None:
                headers["X-Scanner-Scan-Resumed"] = str(int(scan_resumed))
            self.respond_json(200, result, **headers)

    def dispatch(self, data):
        radio = self.server.radio
        if self.path == "/api/identify":
            return radio.run("identify"), {}
        if self.path == "/api/live-display":
            return radio.run("live-display"), {}
        if self.path == "/api/live-key":
            key = data.get("key")
            if not isinstance(key, str) or (key not in LIVE_KEYS and key not in MOBILE_ONLY_KEYS):
                raise ValueError("Choose a scanner control shown on the page.")
            return radio.run("live-key", key), {}
        if self.path == "/api/live-volume":
            level, step = data.get("level"), data.get("step")
            if level is not None:
                validate_settings({"volume": level})
            if step is not None and (type(step) is not int or step not in (-1, 1) or level is not None):
                raise ValueError("Choose one volume level or one step.")
            return radio.run("live-volume", {"level": level, "step": step}), {}
        if self.path == "/api/enabled-quick-keys":
            if data.get("include_systems") is True:
                return radio.run("named-quick-keys", (None, None)), {}
            return radio.run("site-quick-key"), {}
        if self.path == "/api/site-quick-key":
            key, enabled = data.get("key"), data.get("enabled")
            if type(key) is not int or not 0 <= key <= 99:
                raise ValueError("Enter a site quick key from 0 to 99.")
            if enabled is not None and type(enabled) is not bool:
                raise ValueError("Choose On or Off for the quick key.")
            if data.get("include_systems") is True:
                return radio.run("named-quick-keys", (key, enabled)), {}
            return radio.run("site-quick-key", key, enabled), {}
        if self.path == "/api/export":
            snapshot = radio.run("export")
            date = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
            model = snapshot.get("model", MODEL).lower()
            return snapshot, {"Content-Disposition": f'attachment; filename="{model}-{date}.json"'}

        if self.path in SECTION_BACKUP_PATHS:
            section = data.get("section")
            if not isinstance(section, str) or section not in SECTION_BACKUPS:
                raise ValueError("Choose scanner settings, Fire Tone-Out, or weather alerts.")
            action = self.path.removeprefix("/api/")
            if action == "section-backup-export":
                backup = radio.run(action, section)
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
                filename = f"{backup['model'].lower()}-{SECTION_BACKUPS[section]}-{stamp}.json"
                return backup, {"Content-Disposition": f'attachment; filename="{filename}"'}
            backup = data.get("backup")
            validate_section_backup(backup, section)
            if action == "section-backup-preview":
                return radio.run(action, backup), {}
            signature = data.get("signature")
            if not isinstance(signature, str) or len(signature) != 64:
                raise ValueError("Preview this backup before restoring it.")
            return radio.run(action, backup, signature), {}

        if self.path in {"/api/profile-export", "/api/full-backup-export"}:
            full = self.path == "/api/full-backup-export"
            profile = radio.run("full-backup-export" if full else "profile-export")
            date = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
            kind = "full-backup" if full else "location"
            filename = f"{profile['model'].lower()}-{kind}-{date}.json"
            return profile, {"Content-Disposition": f'attachment; filename="{filename}"'}
        if self.path in PROFILE_UPLOADS:
            profile = data.get("profile")
            full = is_full_backup(profile)
            (validate_backup if full else validate_profile)(profile)
            if self.path == "/api/profile-preview":
                return radio.run("profile-preview", profile), {}
            if self.path == "/api/profile-quick-keys":
                return radio.run("profile-quick-keys", profile["profile"] if full else profile), {}
            signature = data.get("signature")
            if data.get("confirm") != (CONFIRM_FULL if full else CONFIRM) or not isinstance(signature, str) or len(signature) != 64:
                raise ValueError("Preview the location profile and confirm the replacement first.")
            return radio.run("profile-replace", profile, signature), {}

        if self.path == "/api/rr-parse":
            parsers = {"channels": parse_channels, "sites": parse_sites, "talkgroups": parse_talkgroups}
            kind = data.get("kind")
            if not isinstance(kind, str) or kind not in parsers:
                raise ValueError("Choose Channels, Sites, or Talkgroups before opening the source.")
            if kind == "talkgroups" and "system_type" in data:
                system_type = data["system_type"]
                if not isinstance(system_type, str) or system_type not in TRUNK_TYPES or system_type == "EDS":
                    raise ValueError("Choose a system type that uses talkgroups.")
                return parse_talkgroups(data.get("text"), system_type), {}
            return parsers[kind](data.get("text")), {}
        if self.path == "/api/rr-targets":
            return radio.run("rr-targets"), {}
        if self.path in {"/api/rr-preview", "/api/rr-program"}:
            config = validate_selection(data.get("config"))
            if self.path == "/api/rr-preview":
                return radio.run("rr-preview", config), {}
            expected = data.get("plan")
            if not isinstance(expected, dict):
                raise ValueError("Preview the RadioReference import before writing it.")
            return radio.run("rr-program", config, expected), {}
        if self.path == "/api/memory-usage":
            return radio.run("memory-usage"), {}
        if self.path == "/api/quick-key-usage":
            return radio.run("quick-key-usage"), {}
        if self.path == "/api/memory":
            raw = data.get("selection")
            selection = selector(raw) if raw is not None else None
            overview = data.get("overview", False)
            if not isinstance(overview, bool) or (overview and (selection is None or not selection.keys() <= {"system", "section"})):
                raise ValueError("Select one system to view its saved entries")
            if overview:
                return radio.run("memory", selection, True), {}
            return radio.run("memory", selection), {}
        if self.path == "/api/site-band-plan":
            return radio.run("site-band-plan", selector(data.get("selection"))), {}
        if self.path in {"/api/memory-preview", "/api/memory-save"}:
            operation = validate_operation(data.get("operation"))
            if self.path == "/api/memory-preview":
                return radio.run("memory-preview", operation), {}
            if not isinstance(data.get("plan"), dict):
                raise ValueError("Preview the change before applying it")
            return radio.run("memory-save", operation, data["plan"]), {}
        if self.path == "/api/dmr-systems":
            return radio.run("dmr-systems"), {}
        if self.path == "/api/dmr-sites":
            return radio.run("dmr-sites", index(data.get("system"), "System index")), {}
        if self.path == "/api/dmr-site":
            return radio.run("dmr-site", index(data.get("system"), "System index"),
                             index(data.get("site"), "Site index")), {}
        if self.path in {"/api/dmr-preview", "/api/dmr-save"}:
            update = validate_update(data.get("update"))
            if self.path == "/api/dmr-preview":
                return radio.run("dmr-preview", update), {}
            if not isinstance(data.get("plan"), dict):
                raise ValueError("Preview the changes before writing them")
            return radio.run("dmr-save", update, data["plan"]), {}
        if self.path == "/api/alert-overview":
            section = data.get("section")
            if not isinstance(section, str) or section not in ALERT_SECTIONS:
                raise ValueError("Choose Fire Tone-Out or weather alerts.")
            return radio.run("alert-overview", section), {}
        if self.path in {"/api/alert-settings", "/api/alert-settings-save"}:
            target = alert_target(data.get("profile"), data.get("slot"))
            if self.path == "/api/alert-settings":
                return radio.run("alert-settings", target), {}
            return radio.run("alert-settings-save", target, validate_alert_changes(target, data.get("changes"))), {}
        if self.path == "/api/settings":
            return radio.run("settings"), {}
        if self.path == "/api/settings-save":
            return radio.run("settings-save", validate_settings(data.get("changes"))), {}
        if self.path in {"/api/p25-preview", "/api/p25-program"}:
            config = validate_p25(data.get("config"))
            if self.path == "/api/p25-preview":
                return config, {}
            return radio.run("p25-program", config), {}

        if self.path in {"/api/trunk-preview", "/api/trunk-program"}:
            config = validate_trunk(data.get("config"))
            if self.path == "/api/trunk-preview":
                return config, {}
            return radio.run("trunk-program", config), {}

        system, text = data.get("system"), data.get("csv")
        if not isinstance(system, str) or not isinstance(text, str):
            raise ValueError("Enter a system name and choose a CSV file.")
        system = name(system)
        groups = parse_csv(io.StringIO(text.removeprefix("\ufeff"), newline=""), MOBILE_MODEL)
        quick_key = data.get("quick_key")
        if quick_key is not None and (type(quick_key) is not int or not 0 <= quick_key <= 99):
            raise ValueError("Choose a system quick key from 0 to 99.")
        if self.path == "/api/program":
            destination = system if quick_key is None else (system, quick_key)
            return radio.run("program", destination, groups), {}

        channels = [
            {"group": group, "name": channel.label, "mhz": display_mhz(channel.frequency),
             "modulation": channel.modulation, "audio": channel.audio, **channel.options}
            for group, entries in groups.items() for channel in entries
        ]
        return {"system": system, "groups": len(groups), "channels": channels, "quick_key": quick_key}, {}


def desktop_browser_environment():
    environment = os.environ.copy()
    pane = environment.get("TMUX_PANE")
    if not pane or not environment.get("TMUX"):
        return environment

    # A shell already running inside tmux can miss variables from a later desktop attach.
    display_variables = {"DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY",
                         "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"}
    try:
        session = subprocess.check_output(
            ["tmux", "display-message", "-p", "-t", pane, "#{session_id}"],
            text=True, timeout=1, stderr=subprocess.DEVNULL,
        ).strip()
        if not session:
            return environment
        session_environment = subprocess.check_output(
            ["tmux", "show-environment", "-t", session],
            text=True, timeout=1, stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return environment
    for line in session_environment.splitlines():
        key, _, value = line.partition("=")
        if key in display_variables and value and not environment.get(key):
            environment[key] = value
    return environment


def open_browser(url):
    environment = desktop_browser_environment()
    if not (environment.get("DISPLAY") or environment.get("WAYLAND_DISPLAY")):
        print(f"This terminal has no desktop display. Open {url} in the Pi desktop browser, "
              "or run --open-browser from a fresh desktop terminal.", flush=True)
        return
    attempted = []
    # Start a graphical browser directly so a terminal browser cannot take over the console.
    for browser in ("chromium", "chromium-browser", "firefox", "firefox-esr",
                    "google-chrome", "google-chrome-stable", "brave-browser",
                    "microsoft-edge", "vivaldi", "opera", "epiphany", "midori"):
        executable = shutil.which(browser)
        if executable is None:
            continue
        attempted.append(browser)
        try:
            process = subprocess.Popen([executable, url], start_new_session=True, env=environment,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL)
            if process.wait(timeout=1) == 0:
                return
        except subprocess.TimeoutExpired:
            return  # The graphical browser is still running.
        except OSError:
            continue
    reason = f"Could not start a desktop browser ({', '.join(attempted)})." if attempted else (
        "No supported desktop browser was found on PATH."
    )
    print(f"{reason} Open {url} in your browser.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="Scanner USB serial device (default: auto-detect)")
    parser.add_argument("--baud", type=int, choices=BAUD_RATES, default=115200)
    parser.add_argument("--bind", default="127.0.0.1", type=ipaddress.IPv4Address,
                        help="127.0.0.1 or the Pi's Tailscale IPv4 address")
    parser.add_argument("--http-port", default=8765, type=int, choices=range(1024, 65536),
                        metavar="PORT")
    parser.add_argument("--no-login", action="store_true", help="Skip browser sign-in for local or private Tailscale access")
    parser.add_argument("--open-browser", action="store_true", help="Open the app in Chromium or another installed desktop browser")
    args = parser.parse_args()
    if str(args.bind) != "127.0.0.1" and args.bind not in TAILNET:
        parser.error("--bind must be 127.0.0.1 or this Pi's Tailscale IPv4 address")
    password = None if args.no_login else secrets.token_urlsafe(18)
    try:
        with Server((str(args.bind), args.http_port), Radio(args.port, args.baud), password) as server:
            access = "Browser sign-in disabled" if password is None else f"Username: {USERNAME}\nPassword: {password}"
            url = f"http://{args.bind}:{args.http_port}"
            print(f"Open {url}\n"
                  f"USB port: {args.port or 'automatic detection'}\n"
                  f"{access}", flush=True)
            if args.open_browser:
                threading.Thread(target=open_browser, args=(url,), daemon=True).start()
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("\nStopping after any active scanner operation finishes.", flush=True)
    except OSError as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
