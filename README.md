# BCD325P2 Pi Programmer

An MIT-licensed browser and command-line programmer for the Uniden BCD325P2. The scanner connects over USB to a Raspberry Pi running Raspberry Pi OS. Use Safari on your iPad over Tailscale or open the app directly on the Pi.

This first release supports conventional channels, including analog and conventional digital audio settings. The JSON export captures conventional systems, groups, and channels, and lists other systems with the metadata the radio exposes. It is a reference snapshot. Full-device restore and trunked site and talkgroup programming are outside this release.

## Set up on the Pi 4

Install the serial dependency and clone the source on your Pi.

```sh
sudo apt update
sudo apt install git python3-serial
git clone https://github.com/Kc9lnd/bcd325p2-pi.git
cd bcd325p2-pi
```

If you already copied the web ZIP to your Pi, unzip it and run the commands below from its extracted folder.

Turn on the BCD325P2 and connect it with a USB data cable. Leave the scanner on its normal scanning or hold screen. If it is charging and the serial port is unavailable, turn it on and follow the on-screen prompt to stop charging.

```sh
python3 scanner.py ports
python3 scanner.py --port /dev/ttyACM0 identify
```

Replace `/dev/ttyACM0` in the examples with the reported device. The connection test reads the model and firmware. If the port reports permission denied, check its owner and group with `ls -l /dev/ttyACM0`. If the group is `dialout`, run `sudo usermod -aG dialout "$USER"` and start a new login session. If the scanner does not reply, check the USB data cable, close any program using the port, and try the applicable `--baud` before the subcommand. The default is 115200.

## Open the web app from your iPad

On the Pi, choose its Tailscale IPv4 address as the listening address. Replace `/dev/ttyACM0` if your scanner uses a different serial device.

```sh
python3 web.py --port /dev/ttyACM0 --bind "$(tailscale ip -4)"
```

Keep that terminal running. On your iPad, connect to Tailscale, open the exact HTTP address printed by the Pi in Safari, and enter the displayed username (`scanner`) and password. The password changes each time you start the server. The app accepts requests at the printed address. Use it on your private Tailscale network without forwarding the port publicly.

Select **Check scanner** first. **Export channels** downloads a JSON snapshot. To add channels, choose a CSV in Files, enter a new system name, and select **Preview channels**. Review the rows, then choose **Write new system to scanner** and confirm.

If you use a browser directly on the Pi, omit `--bind` and open `http://127.0.0.1:8765`. Use Ctrl+C in the terminal to stop the web app. Press Scan on the radio after an export or import to resume scanning.

## Export existing conventional memory from the terminal

```sh
python3 scanner.py --port /dev/ttyACM0 export scanner-snapshot.json
```

Use a new filename for each snapshot. Some protected scanner entries are returned with blank fields. Export briefly pauses scanning. Press Scan to resume after the scanner leaves Remote Mode.

## Add a conventional system

The included CSV contains two NOAA Weather Radio frequencies. Which ones you can receive depends on your location. Copy it to create your own list.

```sh
cp example-channels.csv channels.csv
nano channels.csv
python3 scanner.py import-csv channels.csv --system "Pi Test"
python3 scanner.py --port /dev/ttyACM0 import-csv channels.csv --system "Pi Test" --write
```

The third command previews the entire import offline. The fourth adds a new system and reads each channel back. Use a new system name for each import. The programmer refuses to reuse an existing name and issues no memory-clear or delete commands. System and group quick keys default to unassigned.

| CSV column | Values |
| --- | --- |
| `group` | Group name, up to 16 printable ASCII characters |
| `name` | Channel name, up to 16 printable ASCII characters |
| `frequency_mhz` | Frequency in MHz, for example `162.5500`. Inputs must fit the serial protocol's 100 Hz resolution. |
| `modulation` | Optional. `AUTO` (default), `AM`, `FM`, `NFM`, `WFM`, or `FMB` |
| `audio_type` | Optional. `all` (default), `analog`, or `digital` |

Names cannot contain commas. Grouping uses the exact group name in the CSV. Use UTF-8 and one row per channel. The scanner may reject frequencies it does not support within the published receive bands. The programmer rejects input that would need rounding.

The new system is locked out while channels are being added, then unlocked on success. If a write is interrupted, inspect the scanner for a partially created system before retrying. If the scanner stays in Remote Mode after disconnecting, power-cycle it.

## Update an existing checkout

```sh
git pull --ff-only
```

Stop and relaunch the web app to load new code. Keep your own channel CSVs and exported snapshots local.

## Development and verification

```sh
python3 -m unittest -v
```

Tests simulate the scanner's serial replies and exercise the web application's HTTP routes. This release still needs a USB test on a physical BCD325P2. Start with `identify`, then export your existing conventional channels. Use the two-channel example for the first write.

Protocol reference: [Uniden BCD325P2 Remote Protocol v1.02](https://info.uniden.com/twiki/pub/UnidenMan4/BCD325P2FirmwareUpdate/BCD325P2_Remote_Protocol_ver_1_02.pdf). Hardware setup: [BCD325P2 owner's manual](https://www.uniden.info/download/ompdf/BCD325P2om.pdf).
