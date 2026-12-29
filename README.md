# Uniden Scanner Programmer

An MIT-licensed browser and command-line programmer for the Uniden BCD325P2 and BCD996P2. Run the programmer on Linux and open it in a browser, locally or over Tailscale. The web app also runs on Windows 11. See the test status and installation steps below.

The browser can add conventional and P25 Standard systems, browse and edit saved scanner memory, update MotoTRBO DMR site frequencies, export a snapshot, and read or change selected scanner settings. The snapshot covers conventional channels and P25 Standard sites and talkgroups, and MotoTRBO DMR sites and frequencies, with summary metadata for other system types.

Already installed? See [how to update the programmer](#update-an-existing-checkout).

## Scanner models

- **BCD325P2** has been tested on physical hardware.
- **BCD996P2** has been tested on Ubuntu with a physical scanner running firmware **1.11.07**. The on-screen scanner controls, RadioReference CSV import, talkgroup carryover into a second system, and full backup and restore all passed.

Use the BCD996P2’s front USB port and AC power. If automatic detection cannot identify the port, run `python3 scanner.py ports`, then specify its device with `--port`. If you connect both models, select one with `--port` when starting the app.

The BCD996P2 has its own **Priority**, **WX**, **GPS**, and **Close Call** controls, plus actions for the long presses used by Weather Scan, Close Call Only, System Hold, and Function Lock. The live display uses the reported backlight color and shows the Close Call and alert indicators.

**Scanner settings** shows the mobile model’s backlight, display orientation, GPS display and formatting, AGC, control-channel output port, and receive band defaults when the firmware reports them. A new full backup also saves reported settings and the Fire Tone-Out record output option and alert color. Older backup files remain supported and restore the fields they contain.

Conventional CSV import, Fire Tone-Out, and backup/restore accept the BCD996P2’s 1240–1300 MHz band. Set GPS baud rate, P25 threshold, cloning, and factory reset on the radio.

### BCD996P2 hardware test

With Programmer v0.19.4, the RadioReference CSV import loaded the talkgroups that fit and saved the remaining talkgroups in a second system. The on-screen scanner controls also worked during the test. A separate copy test passed on Ubuntu. Sites were copied into a new system first, then talkgroups were copied into that same system.

A full backup was restored to the scanner and exported again. The before-and-after backups matched field for field across **19 systems**, **74 sites**, **557 site frequencies**, **588 conventional channels**, and **2,739 talkgroups**. Quick-key states, all 93 scanner settings and startup fields, all 10 Fire Tone-Out slots, weather settings, and all five SAME groups also matched. The export timestamp and its two checksums were the only differences.

## Compatibility

The table records web app and USB scanner tests independently.

| Platform | Web app | USB scanner connection |
| --- | --- | --- |
| Raspberry Pi OS (Raspbian) | Tested | Tested with a physical BCD325P2 |
| Ubuntu | Tested | Tested with physical BCD325P2 and BCD996P2 scanners |
| Debian | Tested | Pending |
| Windows 11 (VM) | Tested | Pending |

**Ubuntu hardware test.** The web app successfully read and exported a BCD325P2 over USB. It saved scanner settings, SAME weather alert settings, and Fire Tone-Out settings. Readback confirmed the restored MotoTRBO DMR site programming, and DMR reception was confirmed on air.

## Install on Linux

Install Git and the Python serial library on the computer connected to the scanner.

| Distribution | Install command |
| --- | --- |
| Raspberry Pi OS and Ubuntu | `sudo apt update && sudo apt install git python3-serial` |
| Debian and Linux Mint | `sudo apt update && sudo apt install git python3-serial` |
| Fedora | `sudo dnf install git python3-pyserial` |
| Arch Linux | `sudo pacman -S git python-pyserial` |

Then clone the repository and enter the project directory.

```sh
git clone https://github.com/Kc9lnd/bcd325p2-pi.git
cd bcd325p2-pi
```

If you downloaded the source ZIP, extract it and open a terminal in the extracted directory after installing the packages.

Turn on the scanner and connect it with a USB data cable. Leave the scanner on its normal scanning or hold screen. If it is charging and the serial port is unavailable, turn it on and follow the on-screen prompt to stop charging.

```sh
python3 scanner.py ports
python3 scanner.py identify
```

USB detection is automatic. If you need to choose the port, replace `/dev/ttyACM0` with the device printed by `ports`. For the CLI, put `--port` before the subcommand, as in `python3 scanner.py --port /dev/ttyACM0 identify`. For the web app, use `python3 web.py --port /dev/ttyACM0` and add the access options below.

If the port reports permission denied and `ls -l /dev/ttyACM0` shows that its group is `dialout`, run `sudo usermod -aG dialout "$USER"`, then log out and back in. If the scanner does not reply, check the USB data cable and close any other program using the port. The default serial speed is 115200 baud.

## Run locally (no Tailscale)

From the project directory, start the app on the computer connected to the scanner.

```sh
python3 web.py --no-login
```

On that same computer, open [http://127.0.0.1:8765](http://127.0.0.1:8765) and choose **Check scanner**. The default address is loopback, so this command serves the app only on that computer.

From a terminal on the Pi or Ubuntu desktop, add `--open-browser` to launch Chromium or another installed graphical browser when the app starts.

```sh
python3 web.py --no-login --open-browser
```

If you run inside tmux, the launcher also checks that session for desktop display settings. If the terminal has no desktop display or the browser cannot start, the app keeps running. Open the printed URL in the browser on the Pi desktop, or stop the old server and retry from a fresh desktop terminal outside tmux. Omit `--no-login` to keep browser sign-in enabled.

## Install on Windows 11

The web app has been tested in a Windows 11 VM. Direct USB communication with the scanner is still pending.

1. Install [Python 3 for Windows](https://www.python.org/downloads/windows/). Open a new PowerShell window and run `py --version` to check the installation.
2. Download the [source ZIP](https://github.com/Kc9lnd/bcd325p2-pi/archive/refs/heads/main.zip) and extract it. In File Explorer, open the extracted folder that contains `web.py`, then choose **Open in Terminal**.
3. In PowerShell, install the USB serial library and start the app.

   ```powershell
   py -m pip install pyserial
   py web.py --no-login
   ```

4. Open [http://127.0.0.1:8765](http://127.0.0.1:8765) in Edge or Chromium on the Windows computer running the app. If you are using a VM, open the browser inside the VM.

### Try the scanner over USB on Windows

Turn on the scanner and connect it with a USB data cable. With a VM, plug the cable into the host computer and attach the scanner to the Windows guest using your VM software's USB passthrough.

Stop the web app with Ctrl+C, then list the serial ports in PowerShell.

```powershell
py scanner.py ports
```

Use the COM port listed for the scanner in place of `COM3` and check the connection.

```powershell
py scanner.py --port COM3 identify
```

If the command reports the scanner model and firmware, start the app with that port and select **Check scanner** in the browser.

```powershell
py web.py --port COM3 --no-login
```

Press Ctrl+C to stop the server. Omit `--no-login` to use the browser username and password printed at startup.

## Connect from another device over Tailscale

Use this option to open the programmer from an iPad, phone, or another computer. Set up Tailscale on both devices and connect them to the same tailnet. [Install Tailscale on Linux](https://tailscale.com/docs/install/linux).

On the Linux computer that has the scanner plugged in, run the following if Tailscale still needs to connect. Follow the sign-in link if prompted.

```sh
sudo tailscale up
tailscale ip -4
```

Stop the local instance with Ctrl+C if it is running. Then start the app from the project directory, binding it to the host’s Tailscale IPv4 address.

```sh
python3 web.py --bind "$(tailscale ip -4)"
```

On your other device, open the exact `http://` address printed in the terminal. Sign in as `scanner` with the password printed there, then choose **Check scanner**.

## Browser sign-in and `--no-login`

| Access | Browser sign-in required | Skip browser sign-in |
| --- | --- | --- |
| On the scanner computer | `python3 web.py` | `python3 web.py --no-login` |
| Over Tailscale | `python3 web.py --bind "$(tailscale ip -4)"` | `python3 web.py --bind "$(tailscale ip -4)" --no-login` |

Without `--no-login`, the app requires the username `scanner` and generates a new password each time it starts. The terminal prints both credentials at startup.

With `--no-login`, anyone who can reach the app can use the scanner controls without a password. The default address, `127.0.0.1`, is reachable only from the scanner computer. With a Tailscale bind address, access depends on which devices your tailnet allows to reach that address and port. Use password-free Tailscale access only on a trusted private tailnet and keep the programmer off the public internet.

## First steps in the browser

Keep the terminal running while using the programmer. Press Ctrl+C to stop the app. The app version appears next to the detected model, and **Check scanner** shows the radio firmware, detected USB port, and baud rate. The web app returns the radio to Scan after programming. The browser checks GitHub for the latest published release when the page opens. Use **Check for updates** near the version to run the check again and open the release notes.

### Switching locations with a saved profile

1. Open **Manage scanner memory → Location profiles**. Choose **Download location profile** and save the JSON with a name you recognize, such as `home.json`. Repeat for each setup you want to keep.
2. To switch setups, open the desired location profile and select **Preview replacement**. Review the systems that will be removed and the systems, sites, frequencies, channels, and talkgroups that will be loaded.
3. Type `REPLACE SCAN SYSTEMS` and select **Replace scan systems**. Keep the USB cable connected while it runs. The programmer saves a recovery file under `~/.uniden-programmer/backups/` on the computer running `web.py` before it erases the existing systems. When the incoming profile contains DMR, it also checks that the scanner can write and verify its color codes before deleting the saved systems. The completion or interruption message gives the file path. An interrupted write can leave partial programming. You can select the recovery file and preview it to restore the previous setup.

If the app verifies all installed systems but reports unconfirmed quick key states, select the same location profile and choose **Apply quick key states only**. The app checks the saved system and site assignments before changing which keys are enabled. You can also use this button after changing the active quick keys to return to the profile’s saved states.

A location profile restores supported scan systems and their groups, site data, band plans, channel and talkgroup options, and quick key assignments and states. It requires the same scanner model. Device-wide settings, including the startup message, weather alerts, and Fire Tone-Out, stay on the scanner. The programmer stops before erasing if the current systems cannot be backed up, including systems the scanner reports as protected or unsupported. Use a file from **Download location profile**. CSVs and older **Export channels** snapshots lack settings required for replacement.

### Full scanner backups

Choose **Manage scanner memory → Location profiles → Download full backup** to save scan programming, quick keys, the scanner settings and startup message available to the programmer, all ten Fire Tone-Out slots, and weather settings with all five SAME groups.

To restore, choose the backup JSON and select **Preview replacement**. Review the incoming systems and device settings summary, type `RESTORE FULL BACKUP`, and select **Restore full backup**. Use the same scanner model. The programmer saves a full recovery file on the host before replacing any systems, then verifies settings on readback. A protected or unsupported system can prevent the backup. Firmware and paid upgrades stay with the radio.


**Export channels** downloads a JSON snapshot. To add channels, open a CSV from Files, paste CSV text, or select **Load example CSV**. Enter a system name and optionally a system quick key from 0 to 99, select **Preview channels**, then review and confirm **Write new system to scanner**.

## Export existing conventional memory from the terminal

```sh
python3 scanner.py export scanner-snapshot.json
```

Use a new filename for each snapshot. Some protected scanner entries are returned with blank fields. Export briefly pauses scanning. Press Scan to resume after the scanner leaves Remote Mode.

## Add a conventional system

The included CSV contains two NOAA Weather Radio frequencies. Which ones you can receive depends on your location. Copy it to create your own list.

```sh
cp example-channels.csv channels.csv
nano channels.csv
python3 scanner.py import-csv channels.csv --system "Pi Test"
python3 scanner.py import-csv channels.csv --system "Pi Test" --write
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

## Scanner display and controls

The panel at the top of the browser mirrors the scanner display and shows up to five signal bars when the scanner reports a level. Use **Scan**, **Hold / Resume**, **Scroll up**, and **Scroll down** as you would use the scanner's Scan and Hold keys and scroll knob. Their effect follows the current mode on the radio.

Use **Scanner keypad** for **Menu**, **Func**, **Lockout**, **Select / Knob**, **Light**, the ten digits, **. / No**, and **Enter / Yes**. Each button sends one short press. To navigate the scanner menu, use **Scroll up** and **Scroll down** to scroll, and **Enter / Yes** or **Select / Knob** to select.

Use **Read volume** to load the slider, or use **−** and **+** to adjust the scanner volume one step. In **System / site quick key**, enter an assigned key from 0 to 99 and choose **Check**, **Turn on**, or **Turn off**. This applies to all systems and sites assigned to that key. Quick key reads and changes briefly enter programming mode before the app resumes scanning.

Under **Manage scanner memory**, select a saved P25 Standard or MotoTRBO system and choose **Edit system settings** to switch between ID Scan and ID Search. Select a site and choose **Edit site settings** to change its quick key, lockout, hold time, startup key, attenuation, modulation, or GPS location and range. The browser displays the settings reported for that site type. Use signed decimal degrees for GPS coordinates and the scanner’s configured distance units for range. Conventional systems and saved groups also expose their quick key and lockout. For an assigned site, use the live **System / site quick key** panel to check whether its key is enabled. Preview each memory edit before saving.

To assign several saved sites in one operation, choose **Sites** under **Manage scanner memory**, then open **Edit site quick keys**. Choose a new key for each site, or check several rows and apply a shared key to them. **Preview quick key changes** shows the old and new assignments before saving. To assign a shared key during an import, select the sites and use **Set key on selected sites** before previewing the import.

If the scanner refuses a direct site quick-key write, choose the desired key under **Edit site settings**, then select **Assign quick key using scanner menu**. Follow the live keypad guide, save using the scanner menu, and select **Verify saved key** to read back that same site.

Live refresh pauses when the tab is in the background or during a programming operation. Clear **Live refresh** to leave the last screen displayed. If another service is using the serial port, pause that service before using the panel.

Under **Scanner display and controls**, use **Read enabled keys** to see the system and site quick keys that are on across all ten pages. Each enabled key lists the saved systems or the parent systems of sites assigned to it. The list stays visible while the scanner display cycles and updates when you use **Turn on** or **Turn off**. Use **Refresh enabled keys** after making changes with the keypad or on the scanner.

## Import from RadioReference into a saved system

Under **Manage scanner memory → Add or edit saved systems → Add a system**, open **Import into an existing P25 or MotoTRBO system**. Go to the trunked system in the [RadioReference database](https://www.radioreference.com/db/) and download the **Sites CSV** and **Talkgroups CSV** from its download page, or copy each table with its column headers and paste it into the corresponding box. If you only need one site, choose **Enter one site by hand** and paste its frequencies.

1. Select **Load sites** and **Load talkgroups** for the sources you have. Parsing runs locally on your Pi without accessing the scanner or signing in to RadioReference. The scanner does not need both files to add to one of its existing systems.
2. Use **Read existing systems** to choose a stored P25 Standard or MotoTRBO system. If names match, compare the scanner memory indices.
3. Check only the sites and talkgroups you want. Filter the talkgroups by category, name, or decimal ID. Entries marked fully encrypted are unavailable for selection. Labels are shortened to 16 characters for the scanner screen.
4. For MotoTRBO, enter the published LCN for each selected frequency. Set a published color code or choose **Search**. The app does not infer LCNs from the frequency order.
5. Under **Choose sites**, open **Edit new site options** to adjust the scanner name, frequencies, quick key, attenuation, modulation, or GPS location for each selected site.
6. Select **Preview RadioReference import**. Check the destination, the four-decimal frequencies sent to the radio, and which existing names or IDs will be skipped. Then select **Write selected entries** and confirm.

The importer adds sites and talkgroups to your selected system. It keeps an existing site with the same scanner name and keeps previously programmed talkgroup IDs. Use **Manage scanner memory** or **DMR sites** for edits to saved rows. To change the destination talkgroup group, enter a new group name or the exact name of an existing group. If your existing system has 500 talkgroup entries, create a new P25 system and select the subset you want. You can use **Import from RadioReference** under **Add a system** to preview a new system.

Both RadioReference site import screens load **Lat**, **Lon**, and **Range** into the editable site settings. Review the range in the scanner's configured distance units. Check **Use location for GPS scanning** if you want the scanner to apply that location, or supply a **GPS Enabled** column. Location data is saved even when GPS scanning is off. Incomplete or invalid GPS data is reported alongside the import.

The preview shows published county, RFSS, site numbers, NAC, and control-channel markers as reference information. The programmer writes all supplied site frequencies and their supported LCN or color-code settings. The P25 One-Frequency NAC can be entered separately as a system setting. Optional CSV columns for quick key, hold time, startup key, modulation, attenuation, and lockout fill the site settings when supplied. EDACS Wide/Narrow can also use an **EDACS Site Type** column.

Known filenames of the form `trs_sites_<id>.csv` and `trs_tg_<id>.csv` must have matching IDs when used together. With pasted or renamed sources, make sure they are from the same system. Download privileges are managed by RadioReference. This workflow uses files or text that you provide and does not request RadioReference credentials.

The importer was tested with sample CSV and tab-separated tables and simulated scanner replies. Writes through this importer still need a test on a physical BCD325P2.

For an existing MotoTRBO system, **DMR sites → Read DMR systems → Add a new site** also exposes these options. Enter latitude and longitude as signed decimal degrees and a range in the scanner's configured distance units. Check **Use location for GPS scanning** if you want the scanner to apply the location. The app checks requested settings against scanner readback. Available modulation choices depend on the site type and firmware.

## Add a P25 Standard trunked system

In the web app, choose **Add a system**, select **P25 Standard Trunk**, and open **P25 system JSON**. Select **Load example**. Replace the example names, site frequencies, and talkgroup IDs with your real values. You can also open your own JSON file. Select **Preview P25 system**, review the site and talkgroup rows, and select **Write new P25 system**. It adds a new system and leaves existing systems alone. Use a unique name for the first hardware test.

- **System** — name, ID Search or ID Scan, priority ID scanning, delay, system number tag, digital AGC.
- **Site** — name, control and alternate frequencies, quick key, hold time, lockout, modulation, attenuation, startup key, and GPS location.
- **Talkgroup list** — name, quick key, lockout.
- **Talkgroup** — decimal ID, name, priority, lockout, number tag, volume offset, alert tone and level.

See [example-p25.json](example-p25.json) for the structure. Supply frequencies as quoted MHz strings, and use decimal numbers for talkgroup IDs. JSON keys for optional fields are listed below. Choose `id_search: true` if you want to hear unlisted talkgroups and have no list to import. For ID Scan, provide at least one talkgroup.

| Level | Optional keys |
| --- | --- |
| System | `id_search`, `priority_id_scan`, `delay_seconds`, `number_tag`, `digital_agc` |
| Site | `quick_key`, `hold_seconds`, `lockout`, `modulation` (`AUTO`, `FM`, `NFM`), `attenuation`, `startup_key` |
| Talkgroup list | `quick_key` (`0` selects key 10), `lockout` |
| Talkgroup | `priority`, `lockout`, `number_tag`, `volume_offset`, `alert_tone`, `alert_level` |

Use JSON booleans for switches. Omit an unused quick key, startup key, or number tag. The preview shows the requested frequency and the four-decimal value sent over USB. The firmware may represent finer frequencies in the next 100 Hz bin. For frequencies with more than four significant decimal places, verify the actual tuned frequency on the scanner during the first hardware test. The included frequencies and talkgroups are examples.

Sites stay locked while the programmer writes and verifies frequencies and talkgroup IDs. If a write fails, check the scanner for a partially created system before retrying.

## Add a system from Manage scanner memory

Open **Manage scanner memory**, then choose **Add a system** from **Add or edit saved systems**.

Opening **Add a system** reads the saved quick key assignments. Use **Refresh quick key assignments** to read them again. The dropdown identifies the saved system or site using a key, and selecting a shared key shows every saved assignment. Conventional systems use a system quick key. Trunked systems use a quick key for each site. In the conventional CSV form, select **Read quick key assignments**.

Choose the system type and open **Import from RadioReference**. Paste a table with its column headers or choose the corresponding CSV, then select **Load into the editor**. Conventional systems accept channel tables. Trunked systems accept sites and talkgroups, with one site and one frequency for EDACS SCAT.

The app uses RadioReference categories as group names when available. Conventional imports recognize compatible PL, DPL, NAC, and DMR color codes. Check the import message for skipped entries and frequencies adjusted to USB precision. For EDACS Wide/Narrow, LTR, and MotoTRBO, check the site's LCNs and enter any the source omitted. Use **Preview new system** to review everything before writing.

For files in the programmer's own formats, open **Conventional CSV (programmer format)** or **P25 system JSON** inside **Add a system** after choosing the matching system type.

| System type | Details to enter |
| --- | --- |
| Conventional | Channel group, name, frequency, modulation, and audio type. |
| P25 Standard Trunk | Site names and control or alternate frequencies. |
| P25 One-Frequency Trunk | Site frequencies and a system-wide P25 NAC. Enter **Search** or a hexadecimal value from **000** to **FFF**. |
| Motorola Type II | Site names and control or alternate frequencies. Use decimal talkgroup IDs. |
| EDACS Wide/Narrow | Select Wide or Narrow for each site. Enter one frequency and LCN (1–30) per line, such as `851.0125, 1`. Use decimal talkgroup IDs. |
| EDACS SCAT | Enter the frequency for the scanner's automatically created site. |
| LTR | Enter one frequency and LCN (1–20) per line. Enter talkgroup IDs in the format `0-01-101`. |
| MotoTRBO DMR | Enter one frequency, LCN (0–4094), and optional color code (0–15 or Search) per line. Requires the scanner's DMR upgrade. |
| DMR One-Frequency Trunk | Enter one frequency and optional color code (0–15 or Search) per line. Requires the scanner's DMR upgrade. |

Trunked forms offer a system number tag, site quick keys, modulation, attenuation, and GPS options. Use **ID Search** to discover talkgroups or enter IDs for **ID Scan**. EDACS SCAT uses its single frequency. After saving a Motorola site that requires a manual band plan, open **Edit site settings**, set the band plan to **Custom**, and use **Edit band plan**.

The P25 NAC control follows Uniden's one-frequency trunking system settings. NXDN creation is pending serial-command verification.

Select **Preview new system**, then **Write new system to scanner** to save it. To add a channel to a system you already have, read the saved systems, open a conventional group, and select **Add channel**.

## Manage systems already on the scanner

Open **Manage scanner memory** and select **Read saved systems**. Use **View all systems** to see the saved system names, types, quick keys, and memory indices. Open a system from the list or choose it from the picker, then select a site or group to browse. Use **View all sites** or **View all talkgroups** to open a larger list. The talkgroup list includes entries from every group in the selected system. Names, memory indices, and assigned quick keys help distinguish duplicates. The scanner assigns the type when it creates a system. Use **Add a system with a different type** to start adding a separate system. For an EDACS Wide/Narrow system, the site mode is editable under **Edit site settings**.

Open **Edit system settings** for the name, hold and delay times, startup key, number tag, audio AGC, digital waiting time, and other settings reported by the scanner. **Edit trunk options** opens ID Scan or ID Search and the applicable protocol settings. Under **Browse**, open a site or group to edit its name, GPS coordinates and range, quick key, or any other settings the scanner reports. Each preview shows the saved and proposed values, and the app checks the scanner's readback after saving.

RadioReference county names, RFSS and site IDs, and published P25 Standard site NACs identify the source record in the import preview. These are CSV reference fields and do not have editable slots in the scanner's saved site record. To edit a supported system-wide NAC, open **Edit trunk options** on a P25 One Frequency system. Protected memory is read-only.

Selecting a conventional system loads **All channels**, with the group and frequency shown for each channel. Select **Edit channel** to open its editor. To remove several channels, select their checkboxes and use **Preview channel deletion**. The selection can include channels from different groups in the same system. Review the names and indices before confirming.

Selecting a trunked system with sites loads **All sites**. Choose **Open site** to see its saved frequencies and access the site settings. Use **Refresh list** to read the current channel or site list again.

To copy several sites, select the source system and choose **Copy sites**. Check the sites, choose an existing system of the same type or select **Create a new system** and enter its name, then select **Preview site copy**. A new destination uses the source system type and starts in ID Search with the selected sites. The app preserves the site names, frequency settings, and supported site settings and band plans. When creating a destination, use **Quick key for copied sites** to keep the original assignments, clear them, or give every copied site the same key from 0 to 99. It skips a site when the destination already has a site with that name. Review shared quick keys in the preview if you want the sites to toggle independently. EDACS SCAT uses a single fixed site.

To copy several talkgroup groups together, select the source system and choose **Copy talkgroup groups**. Check the groups you want, choose another system of the same type, and select **Preview group copy**. The app keeps the source group names when it creates groups. A unique same-named destination group receives only talkgroups it does not already contain. If several matching names make the destination ambiguous, select the destination explicitly using the individual entry copy.

To copy channels or talkgroups, open their group and check the entries or use **All**. Select **Copy selected entries**, then choose a destination system of the same type and a group. For talkgroups, choose **Create a new group** and enter a name if needed. The app creates the group when you confirm the copy. A different group within the same system also works. Select **Preview copy** to see which entries will be copied or skipped as duplicates. **Copy to group** or **Create group and copy** adds the entries and verifies the saved settings on the scanner. Talkgroup systems must use the same ID format when the format is configurable.

For conventional channels, **Channel options** includes a number tag, attenuation, priority, channel lockout, alert tone and level, alert light, and volume offset. Choose **Analog Only** to pick a CTCSS tone or DCS code from the dropdown. **Off** and tone **Search** are also available. A specific tone or code can be locked out. Choose **Digital Only** for Search, a P25 NAC, or a DMR color code. The fields are also available when editing a saved channel. Motorola talkgroups have an audio type setting. P25 Standard and Motorola have a **Priority ID Scan** system setting. Available alert colors depend on the scanner. The browser writes the stored lockout setting. Temporary Lockout is available from the scanner keypad. NXDN RAN and IDAS Area settings are pending serial-command verification.

To delete several frequencies from one P25 or MotoTRBO site, check their rows or use **All** in the frequency table. Select **Preview deletion**, review the exact frequencies and indices, then confirm **Delete from scanner**. The app rereads the site to verify the selected rows are gone.


| System type | Edit in the memory browser |
| --- | --- |
| Conventional | Rename systems and groups. Add or edit channels and their audio filters, number tags, alerts, and other channel options. |
| P25 Standard | Rename systems, sites, and talkgroup groups. Add or edit site frequencies and their lockouts, or talkgroup names, IDs, lockouts, and priority. |
| MotoTRBO DMR | Rename systems, sites, and groups. Use **DMR sites** to edit frequencies, LCNs, and color codes. DMR talkgroup values can be read in this browser. |

To delete a duplicate **site**, select its system and open the site, then select **Preview site or group deletion**. To delete an entire duplicate **system** and its contents, use **Preview system deletion** instead. Individual frequency, channel, and talkgroup rows have a **Delete…** action. The app shows the selected name, system and target indices, and the number of contained entries. Confirm the exact deletion after reviewing it. The app checks the target again before sending the command and verifies that the selected record is gone. There is no undo in the app. A JSON export is a reference snapshot.

The first tests of deletion and in-place edits on a physical scanner are still pending. Protected systems are read-only when browsing memory.

## Update sites on an existing MotoTRBO DMR system

1. Open **DMR sites** and select **Read DMR systems**.
2. Choose the system and site from the lists. The memory indices distinguish entries with matching names. If you want another site in the selected system, choose **Add a new site**.
3. Edit existing rows or select **Add frequency row**. Enter the frequency in MHz, the site's LCN (0–4094), and a color code (0–15 or Search). Use the assignments for your site. The app doesn't run LCN Finder.
4. Select **Preview DMR changes** and review the current and proposed values. The preview shows the frequency sent over USB at four decimals. Select **Write DMR site changes** to confirm the edits.

The DMR site editor updates selected rows and can append sites or frequencies. Use **Manage scanner memory** for reviewed deletions. A new site stays locked out until its frequencies are verified. The app reads the site again before writing to detect changes since preview. If an operation fails, reload the site to see which changes were applied before retrying.

For the first hardware test, use **Read DMR systems** and open an existing site. Compare the displayed LCN and color code with the scanner menu. Site writes and the DMR frequency readback format still need verification on a physical scanner.

## Change scanner settings

Select **Scanner settings**, then **Read scanner settings**. Change the fields you need and select **Save changed settings**. The app sends only changed fields and verifies each saved value against the scanner's reply.

Available settings are volume, squelch, contrast, backlight trigger and brightness, key beep, key lock, key safe, priority scan mode and timing, display mode, control channel logging, global attenuation, P25 low-pass filter, unit ID display, and the four lines of the power-on message. Each power-on message line supports up to 16 printable ASCII characters without commas. Clear a line to restore its factory text, and power-cycle the scanner to see the saved message.

The scanner’s USB serial port can only serve one program at a time. If you run the MBNet touchscreen collector on the same Pi, temporarily pause it before using the programmer and resume it when finished:

```sh
sudo systemctl stop mbnet-bcd325p2.service
# Check the scanner and make your changes in the browser.
sudo systemctl start mbnet-bcd325p2.service
```

Under **Manage scanner memory**, select a saved system to edit the options its radio type exposes.

Select **Read saved systems** to load the system list and refresh the scanner-wide memory percentage and channel, system, and site counts.

When you edit a system, site, or group quick key, the dropdown marks keys as **Free**, **In use**, or **Unknown**, and the editor shows who uses the selected key. System and site assignments are checked together. For a channel or talkgroup group, assignments are checked within its parent system. Use **See saved assignments by key** for the full list. You can still share a key intentionally.

| System type | Browser editing |
| --- | --- |
| P25 Standard | **Edit band plan** for 16 slots with base frequency and spacing. |
| Motorola | Select **Custom** in **Edit site settings**, then use **Edit band plan** for six slots with lower and upper frequencies, spacing, and offset. |
| P25 One Frequency | **Edit trunk options** for the P25 NAC. Use Search or a three-digit hexadecimal value. |
| EDACS | **Edit site settings** for Wide or Narrow. **Edit** a site frequency to change its LCN. |
| EDACS SCAT | **Edit** a saved frequency to change its volume offset when reported by the scanner. |
| LTR | **Edit** a site frequency to change its LCN, or edit a talkgroup using its area-home repeater-group ID. |
| MotoTRBO / DMR One Frequency | **Edit** a site frequency to change its frequency, LCN, or color code. Edit saved talkgroups and their reported options, including TDMA slot when available. |

The site editor shows settings reported by the scanner for that site. The trunking protocol is chosen at system creation. NXDN editing remains outside this release.

## Fire Tone-Out and weather alerts

- **Fire Tone-Out** opens any of the ten slots. **Read all 10 slots** lists them in one table. Read the slot, then set the receive frequency, tones in Hz, delay, and alert options. Use the radio's **Tone-Out Standby** menu after saving to monitor that slot.
- **Weather alerts** edits weather alert priority, delay, attenuation, and analog gain control. **Read all weather and SAME settings** shows the general settings and all five SAME groups together. Choose a numbered SAME group to edit its name and up to eight six-digit location codes. Keep leading zeros and clear a field to remove a code. Use the scanner's **Weather Alert** menu to select the saved group.

The app verifies changed values by reading them back after each save. The scanner returns to normal scanning after programming.

## Update an existing checkout

Use **Check for updates** near the app version to see whether GitHub has a newer release.

### Git checkout

1. Stop the running programmer with **Ctrl+C** in its terminal.
2. Open a terminal in your existing `bcd325p2-pi` directory and run:

   ```sh
   git pull --ff-only
   ```

3. Restart the programmer with your usual command and refresh the browser. For a local desktop session on Ubuntu or Raspberry Pi OS, one option is:

   ```sh
   python3 web.py --no-login --open-browser
   ```

4. Confirm the new app version next to the scanner model. If Git reports conflicting local changes, review and save those changes before retrying the pull.

### ZIP installation

Download the source ZIP from the [latest GitHub release](https://github.com/Kc9lnd/bcd325p2-pi/releases/latest) and extract it into a new directory. Stop the old programmer, then start it from the new directory using your usual command. Copy any saved CSVs or location profiles you kept in the old directory before removing it.

## Development and verification

```sh
python3 -m unittest -v
```

Tests simulate the scanner's serial replies and exercise the web application's HTTP routes. See [Compatibility](#compatibility) for hardware test results.

Protocol reference: [Uniden BCD325P2 Remote Protocol v1.02](https://info.uniden.com/twiki/pub/UnidenMan4/BCD325P2FirmwareUpdate/BCD325P2_Remote_Protocol_ver_1_02.pdf). Hardware setup: [BCD325P2 owner's manual](https://www.uniden.info/download/ompdf/BCD325P2om.pdf).

BCD996P2 serial reference: [Uniden BCD996P2 Remote Commands](https://info.uniden.com/twiki/pub/publish/_publish/BCD996P2_Remote_Commands.pdf).
