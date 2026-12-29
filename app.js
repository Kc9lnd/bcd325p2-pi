"use strict";

const element = id => document.getElementById(id);
const form = element("import-form");
const systemInput = element("system");
const conventionalKey = element("conventional-quick-key");
const fileInput = element("channels");
const csvText = element("csv-text");
const preview = element("preview");
const importStatus = element("import-status");
let operationActive = false;
let liveRead = null;
let pending = null;

function showStatus(target, message, error = false) {
  target.textContent = message;
  target.dataset.tone = error ? "error" : "normal";
}

const updateButton = element("check-update");
const updateStatus = element("update-status");
const updateRelease = element("update-release");
const latestReleaseApi = "https://api.github.com/repos/Kc9lnd/bcd325p2-pi/releases/latest";

function versionParts(tag) {
  const match = /^v(\d+)\.(\d+)\.(\d+)$/.exec(tag);
  if (!match) throw new Error("Unrecognized release version");
  return match.slice(1).map(Number);
}

async function checkUpdate({ silent = false } = {}) {
  if (updateButton.disabled) return;
  updateButton.disabled = true;
  if (!silent) showStatus(updateStatus, "Checking GitHub…");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 8000);
  try {
    const response = await fetch(latestReleaseApi, {
      credentials: "omit",
      signal: controller.signal,
    });
    if (!response.ok) throw new Error("GitHub unavailable");
    const { tag_name: tag } = await response.json();
    const installed = document.querySelector(".app-version").textContent.trim().replace(/^App /, "");
    const current = versionParts(installed);
    const latest = versionParts(tag);
    const changed = latest.findIndex((part, index) => part !== current[index]);
    const available = changed !== -1 && latest[changed] > current[changed];
    updateRelease.href = `https://github.com/Kc9lnd/bcd325p2-pi/releases/tag/${tag}`;
    updateRelease.hidden = silent && !available;
    showStatus(updateStatus, available ? `Update available · ${tag}`
      : silent ? "" : changed === -1 ? `You’re up to date · ${installed}`
        : `Installed ${installed} · Latest GitHub release ${tag}`);
  } catch {
    if (!silent) showStatus(updateStatus, "Could not check GitHub. Try again when you’re online.", true);
  } finally {
    clearTimeout(timer);
    updateButton.disabled = false;
  }
}

updateButton.addEventListener("click", () => checkUpdate());
void checkUpdate({ silent: true });

async function request(action, data = {}) {
  const controller = action === "live-display" ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), 12000) : null;
  let response;
  try {
    response = await fetch(`/api/${action}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
      signal: controller?.signal,
    });
    if (controller) {
      const body = await response.arrayBuffer();
      response = new Response(body, { status: response.status, headers: response.headers });
    }
  } catch (error) {
    if (controller?.signal.aborted) throw new Error("The live display request timed out.");
    throw new Error("Lost connection to the programmer. Check that the Pi app is running, then reload the scanner data before retrying.");
  } finally {
    clearTimeout(timer);
  }
  if (!response.ok) {
    const result = await response.json();
    const error = new Error(result.error);
    error.status = response.status;
    error.busyReason = result.busy_reason;
    throw error;
  }
  const scanResumed = response.headers.get("X-Scanner-Scan-Resumed");
  if (scanResumed !== null || action === "live-key" && data.key === "scan") {
    const status = element("scan-resume-status");
    status.hidden = scanResumed !== "0";
    showStatus(status, status.hidden ? "" : "The scanner did not confirm automatic resume. Press Scan.", !status.hidden);
  }
  return response;
}

async function run(status, progress, action) {
  if (operationActive) return;
  operationActive = true;
  const controls = Array.from(document.querySelectorAll('button:not(:disabled), input[type="file"]:not(:disabled), #live-volume:not(:disabled), #quick-key-number:not(:disabled), #dmr-picker select:not(:disabled), #mem-picker select:not(:disabled), #mem-field-quick_key:not(:disabled), #mem-copy select:not(:disabled), #mem-copy-groups :is(input, select):not(:disabled), #mem-table-wrap input:not(:disabled), #mem-overview-table input:not(:disabled), #mem-systems-table input:not(:disabled), #mem-site-keys input:not(:disabled), #mem-site-keys select:not(:disabled), #tone-out-slot:not(:disabled), #weather-slot:not(:disabled), #tone-out-fields :is(input, select):not(:disabled), #weather-fields :is(input, select):not(:disabled)'));
  for (const control of controls) control.disabled = true;
  showStatus(status, progress);
  try {
    await liveRead;
    await action();
  } catch (error) {
    showStatus(status, error.message, true);
  } finally {
    for (const control of controls) control.disabled = false;
    operationActive = false;
    refreshDisplay();
  }
}

const liveEnabled = element("live-enabled");
const liveStatus = element("live-status");
const liveSignal = element("live-signal");
const liveScreen = element("live-screen");
const liveInterval = 200;
const liveRetryDelay = 4000;
const liveBusyRetryDelay = 350;
let liveTimer;
let lastDisplay = "";
let lastDisplayAt = -Infinity;
let controlChannelMessages = [];

function showConnection(scanner) {
  const mobile = scanner.model === "BCD996P2";
  element("mobile-keypad").hidden = !mobile;
  document.querySelector('[data-live-key="scan"]').textContent = mobile ? "Scan / Search" : "Scan";
  const label = `Uniden ${scanner.model}`;
  const model = element("scanner-model");
  if (model.textContent !== label) model.textContent = label;
  const status = element("connection-status");
  const message = `${scanner.model} connected · ${scanner.firmware}`;
  if (status.textContent !== message || status.dataset.tone === "error") {
    showStatus(status, message);
  }
  const details = element("connection-device");
  const device = `${scanner.port} · ${scanner.baud.toLocaleString()} baud`;
  if (details.textContent !== device) details.textContent = device;
  details.hidden = false;
}

function renderSignal(level, indicator = liveSignal) {
  if (!Number.isInteger(level) || level < 0 || level > indicator.children.length) {
    indicator.hidden = true;
    return;
  }
  indicator.hidden = false;
  const label = `Signal strength: ${level} of ${indicator.children.length} bars`;
  if (indicator.getAttribute("aria-label") === label) return;
  indicator.setAttribute("aria-label", label);
  indicator.title = label;
  Array.from(indicator.children).forEach((bar, index) => {
    bar.classList.toggle("signal-active", index < level);
  });
}

function renderDisplay(display) {
  liveScreen.classList.toggle("scanner-lcd-lit", display.backlight_on === true);
  liveScreen.dataset.lightColor = display.backlight_on ? display.backlight_color ?? "" : "";
  const fingerprint = JSON.stringify(display);
  if (lastDisplay === fingerprint) return;
  lastDisplay = fingerprint;
  const inlineSignal = display.rows.some(row => row.glyphs?.some(glyph => glyph.kind === "signal"));
  renderSignal(inlineSignal || display.connection?.model === "BCD996P2" ? null : display.signal);

  const rows = display.rows.map(row => {
    const line = document.createElement("div");
    line.className = "scanner-lcd-line";
    line.dataset.large = row.large;
    const text = row.text || " ";
    if (!row.style.trim() && !row.glyphs?.length) {
      line.textContent = text;
      return line;
    }
    const glyphs = new Map((row.glyphs ?? []).map(glyph => [glyph.start, glyph]));
    for (let index = 0; index < text.length;) {
      const cell = document.createElement("span");
      const glyph = glyphs.get(index);
      if (row.style[index] === "*" || glyph?.reverse) cell.classList.add("scanner-lcd-reverse");
      if (row.style[index] === "_") cell.classList.add("scanner-lcd-underline");
      if (glyph) {
        cell.classList.add("scanner-lcd-glyph");
        cell.style.setProperty("--glyph-cells", glyph.cells);
        if (glyph.kind === "signal") {
          const signal = liveSignal.cloneNode(true);
          signal.removeAttribute("id");
          signal.classList.add("scanner-signal-inline");
          renderSignal(display.signal, signal);
          cell.append(signal);
        } else if (glyph.kind === "activity") {
          const activity = document.createElement("span");
          activity.className = "scanner-trunking-activity";
          activity.setAttribute("aria-hidden", "true");
          for (const active of glyph.bars) {
            const bar = document.createElement("span");
            bar.classList.toggle("activity-active", active);
            activity.append(bar);
          }
          cell.append(activity);
        } else if (glyph.kind === "close-call") {
          if (glyph.label) {
            const icon = document.createElement("span");
            icon.className = "scanner-close-call-icon";
            icon.dataset.dnd = glyph.dnd;
            icon.setAttribute("role", "img");
            icon.setAttribute("aria-label", glyph.label);
            icon.title = glyph.label;
            cell.append(icon);
          }
        } else {
          cell.title = glyph.label;
          const label = document.createElement("span");
          label.textContent = glyph.text;
          cell.append(label);
        }
      } else {
        cell.textContent = text[index];
      }
      line.append(cell);
      index += glyph?.cells ?? 1;
    }
    return line;
  });
  element("live-lines").replaceChildren(...rows);
  const indicators = element("live-indicators");
  indicators.textContent = [
    display.battery_low && "Low battery",
    display.close_call && "Close Call LED",
    display.weather_alert && (display.weather_alert === "1" ? "Weather alert" : `Weather alert ${display.weather_alert}`),
    display.alert && !display.weather_alert && "Alert",
  ].filter(Boolean).join(" · ");
  indicators.hidden = !indicators.textContent;
}

function showDisplayError(error) {
  liveScreen.classList.remove("scanner-lcd-lit");
  liveScreen.dataset.lightColor = "";
  renderSignal(null);
  for (const signal of liveScreen.querySelectorAll(".scanner-signal-inline")) signal.hidden = true;
  lastDisplay = "";
  const message = `Display unavailable. ${error}`;
  if (liveStatus.textContent !== message) showStatus(liveStatus, message, true);
  if (!element("live-lines").firstElementChild) element("live-lines").textContent = "No LCD data";
}

function refreshDisplay() {
  clearTimeout(liveTimer);
  if (document.hidden || !liveEnabled.checked || liveRead || operationActive) return;
  liveRead = (async () => {
    const started = performance.now();
    let retryDelay = null;
    try {
      const display = await (await request("live-display")).json();
      if (liveEnabled.checked && !document.hidden) {
        if (display.connection) showConnection(display.connection);
        if (display.control_channel_messages?.length) {
          controlChannelMessages = controlChannelMessages.concat(display.control_channel_messages).slice(-100);
          const output = element("live-cch-lines");
          const follow = output.scrollHeight - output.clientHeight - output.scrollTop <= 2;
          output.textContent = controlChannelMessages.join("\n");
          if (follow) output.scrollTop = output.scrollHeight;
        }
        if (display.display_error) {
          const interrupted = display.control_channel_timeout === true;
          retryDelay = interrupted ? 250 : liveRetryDelay;
          if (!interrupted || performance.now() - lastDisplayAt >= 2500) {
            showDisplayError(display.display_error);
          }
        } else {
          renderDisplay(display);
          lastDisplayAt = performance.now();
          if (liveStatus.textContent) showStatus(liveStatus, "");
        }
      }
    } catch (error) {
      const busy = error.status === 409;
      const portInUse = error.busyReason === "usb_port_in_use";
      retryDelay = busy && !portInUse ? liveBusyRetryDelay : liveRetryDelay;
      if (liveEnabled.checked && !document.hidden) {
        if (!busy || portInUse) {
          showDisplayError(error.message);
        } else if (performance.now() - lastDisplayAt >= 2500) {
          const waiting = "Waiting for another programmer request to finish…";
          if (liveStatus.textContent !== waiting) showStatus(liveStatus, waiting);
        }
      }
    } finally {
      liveRead = null;
      if (liveEnabled.checked && !document.hidden && !operationActive) {
        const delay = retryDelay ?? Math.max(50, liveInterval - (performance.now() - started));
        liveTimer = setTimeout(refreshDisplay, delay);
      }
    }
  })();
}

liveEnabled.addEventListener("change", () => {
  showStatus(liveStatus, liveEnabled.checked ? "" : "Live refresh paused.");
  refreshDisplay();
});
document.addEventListener("visibilitychange", refreshDisplay);
for (const button of document.querySelectorAll("[data-live-key]")) {
  button.addEventListener("click", () => {
    const status = element("live-key-status");
    run(status, "Sending scanner control…", async () => {
      await request("live-key", { key: button.dataset.liveKey });
      showStatus(status, `${button.textContent.trim()} sent.`);
    });
  });
}
const volumeControl = element("live-volume");
let confirmedVolume;

function updateVolume(change = {}) {
  const status = element("volume-status");
  run(status, "Contacting scanner…", async () => {
    try {
      const result = await (await request("live-volume", change)).json();
      confirmedVolume = result.volume;
      volumeControl.max = result.max_volume ?? 15;
      volumeControl.value = confirmedVolume;
      volumeControl.disabled = false;
      showStatus(status, `Volume ${confirmedVolume} / ${volumeControl.max}`);
    } catch (error) {
      if (confirmedVolume !== undefined) volumeControl.value = confirmedVolume;
      throw error;
    }
  });
}

element("volume-read").addEventListener("click", () => updateVolume());
element("volume-down").addEventListener("click", () => updateVolume({ step: -1 }));
element("volume-up").addEventListener("click", () => updateVolume({ step: 1 }));
volumeControl.addEventListener("change", () => updateVolume({ level: volumeControl.valueAsNumber }));

const enabledQuickKeyButton = element("read-enabled-quick-keys");
const enabledQuickKeyStatus = element("enabled-quick-keys-status");

function renderEnabledQuickKeys(keys, names = {}, incomplete = false) {
  const list = element("enabled-quick-keys-list");
  list.replaceChildren();
  for (const key of keys) {
    const item = document.createElement("li");
    const labels = names[key] ?? [];
    item.textContent = labels.length ? `Quick key ${key} · ${labels.join(", ")}` : `Quick key ${key}`;
    list.append(item);
  }
  list.hidden = !keys.length;
  enabledQuickKeyButton.textContent = "Refresh enabled keys";
  showStatus(enabledQuickKeyStatus, keys.length
    ? (incomplete ? "Some system names could not be read." : "")
    : "No system or site quick keys are on.");
}

enabledQuickKeyButton.addEventListener("click", () => {
  run(enabledQuickKeyStatus, "Reading enabled quick keys…", async () => {
    const result = await (await request("enabled-quick-keys", { include_systems: true })).json();
    renderEnabledQuickKeys(result.enabled_keys, result.systems_by_key, result.system_names_incomplete);
  });
});

const quickKeyNumber = element("quick-key-number");
const quickKeyStatus = element("quick-key-status");
quickKeyNumber.addEventListener("input", () => showStatus(quickKeyStatus, ""));
for (const [id, enabled] of [["quick-key-read", null], ["quick-key-on", true], ["quick-key-off", false]]) {
  element(id).addEventListener("click", () => {
    if (!quickKeyNumber.reportValidity() || !Number.isInteger(quickKeyNumber.valueAsNumber)) {
      showStatus(quickKeyStatus, "Enter a quick key number from 0 to 99.", true);
      return;
    }
    run(quickKeyStatus, "Checking scanner quick key…", async () => {
      const result = await (await request("site-quick-key", { key: quickKeyNumber.valueAsNumber,
        enabled, include_systems: true })).json();
      renderEnabledQuickKeys(result.enabled_keys, result.systems_by_key, result.system_names_incomplete);
      const state = result.enabled === null ? "unassigned" : result.enabled ? "on" : "off";
      showStatus(quickKeyStatus, `Quick key ${result.key} is ${state}.`);
    });
  });
}
refreshDisplay();

element("identify").addEventListener("click", () => {
  const status = element("connection-status");
  element("connection-device").hidden = true;
  run(status, "Checking USB connection…", async () => {
    const scanner = await (await request("identify")).json();
    showConnection(scanner);
  });
});

element("export").addEventListener("click", () => {
  const status = element("export-status");
  run(status, "Reading scanner memory…", async () => {
    const response = await request("export");
    const filename = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition"));
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = filename ? filename[1] : "bcd325p2-snapshot.json";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    showStatus(status, "Snapshot downloaded.");
  });
});

function clearPreview() {
  pending = null;
  preview.hidden = true;
  element("preview-rows").replaceChildren();
}

form.addEventListener("input", clearPreview);

function loadCsv(load, source) {
  clearPreview();
  const previous = csvText.value;
  run(importStatus, "Opening channel list…", async () => {
    const text = await load();
    if (csvText.value !== previous) {
      showStatus(importStatus, "The CSV was edited while loading. Preview the text currently shown.");
      return;
    }
    csvText.value = text;
    showStatus(importStatus, `${source} loaded. Select Preview channels to review it.`);
  });
}

fileInput.addEventListener("change", () => {
  const file = fileInput.files[0];
  if (!file) return;
  loadCsv(() => {
    if (file.size > 192 * 1024) throw new Error("Choose a CSV under 192 KiB.");
    return file.text();
  }, file.name);
  fileInput.value = "";
});

element("csv-example").addEventListener("click", () => {
  loadCsv(async () => {
    const response = await fetch("/example-channels.csv");
    if (!response.ok) throw new Error("Could not open the example CSV.");
    return response.text();
  }, "Example CSV");
});

form.addEventListener("submit", event => {
  event.preventDefault();
  clearPreview();
  run(importStatus, "Validating channel list…", async () => {
    const system = systemInput.value.trim();
    const csv = csvText.value;
    if (!csv.trim()) throw new Error("Choose a CSV file, paste CSV text, or load the example.");
    const quickKey = conventionalKey.value;
    const input = { system, csv, quick_key: quickKey === "" ? null : Number(quickKey) };
    const data = await (await request("preview", input)).json();
    if (csv !== csvText.value || system !== systemInput.value.trim() || quickKey !== conventionalKey.value) {
      showStatus(importStatus, "Inputs changed. Preview the updated channel list.");
      return;
    }
    const rows = document.createDocumentFragment();
    for (const channel of data.channels) {
      const row = document.createElement("tr");
      for (const key of ["group", "name", "mhz", "modulation", "audio"]) {
        const cell = row.insertCell();
        cell.textContent = channel[key];
      }
      rows.append(row);
    }
    element("preview-rows").replaceChildren(rows);
    element("preview-count").textContent =
      `${data.system} · ${data.groups} group(s) · ${data.channels.length} channel(s)` +
      (data.quick_key == null ? "" : ` · Quick key ${data.quick_key}`);
    showStatus(importStatus, "");
    pending = input;
    preview.hidden = false;
  });
});

element("program").addEventListener("click", () => {
  if (!pending || !window.confirm(`Write the new system "${pending.system}" to the scanner?`)) return;
  const input = pending;
  run(importStatus, "Writing and verifying channels. Keep the scanner connected…", async () => {
    const result = await (await request("program", input)).json();
    clearPreview();
    showStatus(importStatus, `Created ${result.system}.`);
  });
});

const p25Form = element("p25-form");
const p25Text = element("p25-json");
const p25Status = element("p25-status");
const p25Preview = element("p25-preview");
let pendingP25 = null;

function clearP25Preview() {
  pendingP25 = null;
  p25Preview.hidden = true;
}

p25Text.addEventListener("input", clearP25Preview);

async function showP25Text(load) {
  clearP25Preview();
  await run(p25Status, "Opening system file…", async () => {
    p25Text.value = await load();
    showStatus(p25Status, "System loaded. Review it, then preview the sites and talkgroups.");
  });
}

element("p25-example").addEventListener("click", () => {
  showP25Text(async () => {
    const response = await fetch("/example-p25.json");
    if (!response.ok) throw new Error("Could not open the example.");
    return response.text();
  });
});

element("p25-file").addEventListener("change", event => {
  const file = event.target.files[0];
  if (file) showP25Text(() => file.text());
});

function appendRow(body, cells) {
  const row = document.createElement("tr");
  for (const value of cells) row.insertCell().textContent = value;
  body.append(row);
}

p25Form.addEventListener("submit", event => {
  event.preventDefault();
  clearP25Preview();
  run(p25Status, "Validating P25 system…", async () => {
    const source = p25Text.value;
    const config = JSON.parse(source);
    const result = await (await request("p25-preview", { config })).json();
    if (source !== p25Text.value) {
      showStatus(p25Status, "System changed. Preview the updated version.");
      return;
    }
    const rows = document.createDocumentFragment();
    let precisionNotice = false;
    let talkgroups = 0;
    for (const site of result.sites) {
      appendRow(rows, ["Site options", site.name, describeSiteOptions(site), ""]);
      for (const value of site.frequencies) {
        precisionNotice ||= Number(value.mhz) !== Number(value.serial_mhz);
        appendRow(rows, ["Site", site.name, `${value.mhz} MHz`, `${value.serial_mhz} MHz`]);
      }
    }
    for (const group of result.groups) {
      for (const item of group.talkgroups) {
        talkgroups++;
        appendRow(rows, ["Talkgroup", group.name, item.name, item.id]);
      }
    }
    element("p25-rows").replaceChildren(rows);
    element("p25-count").textContent =
      `${result.name} · ${result.sites.length} sites · ${talkgroups} talkgroups · ID ${result.id_search ? "Search" : "Scan"}`;
    element("p25-precision").hidden = !precisionNotice;
    showStatus(p25Status, "");
    pendingP25 = config;
    p25Preview.hidden = false;
  });
});

element("p25-program").addEventListener("click", () => {
  if (!pendingP25 || !window.confirm(`Write the new P25 system "${pendingP25.name}" to the scanner?`)) return;
  const config = pendingP25;
  run(p25Status, "Writing P25 sites and talkgroups. Keep the scanner connected…", async () => {
    const result = await (await request("p25-program", { config })).json();
    clearP25Preview();
    showStatus(p25Status, `Created ${result.system}.`);
  });
});

function bindSettingsEditor(prefix, endpoint, selector = null, getTarget = () => ({})) {
  const settingsForm = element(`${prefix}-form`);
  const settingsStatus = element(`${prefix}-status`);
  let settings = [];
  let loadedTarget = null;

  selector?.addEventListener("change", () => {
    loadedTarget = null;
    settingsForm.hidden = true;
    showStatus(settingsStatus, "");
  });

  element(`read-${prefix}`).addEventListener("click", () => {
    if (operationActive) return;
    settingsForm.hidden = true;
    const target = getTarget();
    const selected = selector?.value;
    run(settingsStatus, "Reading current scanner settings…", async () => {
      settings = (await (await request(endpoint, target)).json()).settings;
      if (selector?.value !== selected) {
        showStatus(settingsStatus, "Read the new selection to edit it.");
        return;
      }
      loadedTarget = target;
      const grid = document.createDocumentFragment();
      let codeFields = null;
      if (target.profile === "same") {
        codeFields = document.createElement("fieldset");
        codeFields.className = "weather-code-fields settings-grid";
        const legend = document.createElement("legend");
        legend.textContent = "County codes";
        const hint = document.createElement("p");
        hint.className = "weather-code-hint";
        hint.id = "weather-code-hint";
        hint.textContent = "Enter six digits per box, including any leading zero. Clear a box to remove its code.";
        codeFields.append(legend, hint);
      }
      let bands;
      if (settings.some(setting => setting.key.startsWith("band_"))) {
        const section = document.createElement("details");
        const summary = document.createElement("summary");
        summary.textContent = "Receive band defaults";
        bands = document.createElement("div");
        bands.className = "settings-grid";
        section.append(summary, bands);
      }
      for (const setting of settings) {
        const field = document.createElement("div");
        const select = document.createElement(setting.choices ? "select" : "input");
        select.id = `${prefix}-field-${setting.key}`;
        const label = document.createElement("label");
        label.htmlFor = select.id;
        label.textContent = setting.label;
        if (setting.choices) {
          for (const choice of setting.choices) select.append(new Option(choice.label, choice.value));
        } else {
          select.type = "text";
          select.maxLength = setting.max_length;
          select.placeholder = setting.placeholder ?? (selector ? "" : "Blank restores the default");
          if (setting.invalid_message) {
            select.addEventListener("invalid", () => {
              if (select.validity.patternMismatch) select.setCustomValidity(setting.invalid_message);
            });
            select.addEventListener("input", () => select.setCustomValidity(""));
          }
          if (setting.pattern) select.pattern = setting.pattern;
          if (setting.input_mode) select.inputMode = setting.input_mode;
          select.setAttribute("autocomplete", "off");
        }
        select.value = setting.value;
        field.append(label, select);
        const isSameCode = codeFields && setting.key.startsWith("fips_");
        if (isSameCode) select.setAttribute("aria-describedby", "weather-code-hint");
        const destination = setting.key.startsWith("band_") ? bands : isSameCode ? codeFields : grid;
        destination.append(field);
        if (codeFields && setting.key === "name") field.className = "weather-group-name";
      }
      if (codeFields && codeFields.children.length > 2) grid.append(codeFields);
      if (bands) grid.append(bands.parentElement);
      element(`${prefix}-fields`).replaceChildren(grid);
      settingsForm.hidden = false;
      showStatus(settingsStatus, "Settings loaded.");
    });
  });

  settingsForm.addEventListener("submit", event => {
    event.preventDefault();
    if (operationActive || !loadedTarget) return;
    const changes = {};
    for (const setting of settings) {
      const selected = element(`${prefix}-field-${setting.key}`).value;
      const value = setting.choices ? setting.choices.find(choice => String(choice.value) === selected).value : selected.replace(/ +$/, "");
      if (value !== setting.value) changes[setting.key] = value;
    }
    const count = Object.keys(changes).length;
    if (!count) {
      showStatus(settingsStatus, "No settings have changed.");
      return;
    }
    if (!window.confirm(`Save ${count} changed setting(s) to the scanner?`)) return;
    run(settingsStatus, "Saving and verifying scanner settings…", async () => {
      const { saved } = await (await request(`${endpoint}-save`, { ...loadedTarget, changes })).json();
      for (const setting of settings) {
        if (Object.hasOwn(saved, setting.key)) {
          setting.value = saved[setting.key];
          element(`${prefix}-field-${setting.key}`).value = setting.value;
        }
      }
      const overview = element(`${prefix}-overview`);
      if (overview) overview.hidden = true;
      showStatus(settingsStatus, "Settings saved and verified.");
    });
  });
}

bindSettingsEditor("settings", "settings");
const toneOutSlot = element("tone-out-slot");
bindSettingsEditor("tone-out", "alert-settings", toneOutSlot,
  () => ({profile: "tone-out", slot: Number(toneOutSlot.value)}));
const weatherSlot = element("weather-slot");
bindSettingsEditor("weather", "alert-settings", weatherSlot,
  () => weatherSlot.value ? {profile: "same", slot: Number(weatherSlot.value)} : {profile: "weather"});

function alertOverviewTable(entries, title) {
  const columns = new Map();
  for (const entry of entries) {
    for (const setting of entry.settings) columns.set(setting.key, setting.label);
  }
  const scroll = document.createElement("div");
  scroll.className = "table-scroll";
  scroll.tabIndex = 0;
  scroll.setAttribute("role", "region");
  scroll.setAttribute("aria-label", title);
  const table = document.createElement("table");
  const caption = table.createCaption();
  caption.textContent = title;
  const header = table.createTHead().insertRow();
  for (const label of ["Entry", ...columns.values()]) {
    const cell = document.createElement("th");
    cell.scope = "col";
    cell.textContent = label;
    header.append(cell);
  }
  const rows = table.createTBody();
  for (const entry of entries) {
    const row = rows.insertRow();
    const heading = document.createElement("th");
    heading.scope = "row";
    heading.textContent = entry.label;
    row.append(heading);
    const settings = new Map(entry.settings.map(setting => [setting.key, setting]));
    for (const key of columns.keys()) {
      const setting = settings.get(key);
      const choice = setting?.choices?.find(item => item.value === setting.value);
      row.insertCell().textContent = choice?.label ?? (setting?.value || "—");
    }
  }
  scroll.append(table);
  return scroll;
}

function bindAlertOverview(prefix, section) {
  const overview = element(`${prefix}-overview`);
  const status = element(`${prefix}-status`);
  element(`read-all-${prefix}`).addEventListener("click", () => {
    if (operationActive) return;
    overview.hidden = true;
    run(status, "Reading saved alert settings…", async () => {
      const result = await (await request("alert-overview", { section })).json();
      if (section === "tone_out") {
        overview.replaceChildren(alertOverviewTable(result.tone_out, "All Fire Tone-Out slots"));
      } else {
        const [weather, ...groups] = result.weather;
        overview.replaceChildren(alertOverviewTable([weather], "Weather settings"),
                                 alertOverviewTable(groups, "All SAME groups"));
      }
      overview.hidden = false;
      showStatus(status, section === "tone_out" ? "All 10 slots loaded." : "Weather settings and all five SAME groups loaded.");
    });
  });
}

bindAlertOverview("tone-out", "tone_out");
bindAlertOverview("weather", "weather");

function siteOptionFields(quickKeySelect) {
  const fields = document.createElement("div");
  fields.className = "settings-grid site-options";
  const controls = {};
  const specs = [
    ["quick_key", "Site quick key (0–99)", {type: "number", min: 0, max: 99, step: 1, placeholder: "None"}],
    ["modulation", "Modulation", {options: ["AUTO", "FM", "NFM"]}],
    ["attenuation", "Enable attenuation", {type: "checkbox"}],
    ["hold_seconds", "Hold time (seconds)", {type: "number", min: 0, max: 255, step: 1}],
    ["startup_key", "Startup key (0–9)", {type: "number", min: 0, max: 9, step: 1}],
    ["lockout", "Lock out site", {type: "checkbox"}],
    ["latitude", "Latitude", {inputMode: "decimal", placeholder: "39.0911"}],
    ["longitude", "Longitude", {inputMode: "decimal", placeholder: "-94.4155"}],
    ["range", "Range (scanner units)", {type: "number", min: 0.5, max: 125, step: 0.5}],
    ["enabled", "Use location for GPS scanning", {type: "checkbox"}],
  ];
  for (const [key, title, config] of specs) {
    const label = document.createElement("label");
    const input = key === "quick_key" && quickKeySelect ? quickKeySelect
      : document.createElement(config.options ? "select" : "input");
    if (config.options) {
      input.append(...config.options.map(value => new Option(value === "AUTO" ? "Auto" : value, value)));
    } else if (input !== quickKeySelect) {
      Object.assign(input, config);
    }
    label.append(title, input);
    fields.append(label);
    controls[key] = input;
  }
  return {fields, controls};
}

function populateSiteOptions({controls}, options = {}) {
  const {location, ...settings} = options;
  const values = {...settings, ...location};
  for (const [key, value] of Object.entries(values)) {
    const control = controls[key];
    if (!control || value == null) continue;
    if (control.type === "checkbox") control.checked = value;
    else {
      control.value = String(value);
      control.dispatchEvent(new Event("change"));
    }
  }
}

function describeReferenceSite(site) {
  if (!site?.reference) return "";
  const {rfss, site_dec, site_hex, county, nac} = site.reference;
  return [county, rfss && `RFSS ${rfss}`, site_dec && `Site ${site_dec}`,
    site_hex && `Hex ${site_hex}`, nac && `Published NAC ${nac}`].filter(Boolean).join(" · ");
}

function referenceControlLabel(site, mhz) {
  const role = site?.frequencies.find(entry => Number(entry.mhz) === Number(mhz))?.control_role;
  return role === "alternate" ? "Alternate control (CSV)" : role === "control" ? "Control (CSV)" : "";
}

function referenceSiteWarnings(data) {
  const extra = data.warning_count - data.warnings.length;
  return [...data.warnings, ...(extra > 0 ? [`${extra} more location rows need review.`] : [])].join(" ");
}

function readSiteOptions({controls}) {
  const {quick_key, modulation, attenuation, hold_seconds, startup_key, lockout, latitude, longitude, range, enabled} = controls;
  if (!quick_key.validity.valid || !range.validity.valid) {
    throw new Error("Use a whole quick key from 0 to 99 and a range from 0.5 to 125 in steps of 0.5.");
  }
  const options = {};
  for (const [name, control] of Object.entries({quick_key, hold_seconds, startup_key})) {
    if (!control.validity.valid) throw new Error(`Check the ${name.replaceAll("_", " ")} value.`);
    if (control.value !== "") options[name] = Number(control.value);
  }
  if (lockout.checked) options.lockout = true;
  if (modulation.value !== "AUTO") options.modulation = modulation.value;
  if (attenuation.checked) options.attenuation = true;
  if ([latitude, longitude, range].some(input => input.value.trim()) || enabled.checked) {
    options.location = {
      latitude: latitude.value.trim(), longitude: longitude.value.trim(), range: range.value,
      enabled: enabled.checked,
    };
  }
  return options;
}

function describeSiteOptions(options) {
  const {quick_key, modulation, attenuation, location, hold_seconds, startup_key, lockout} = options;
  const gps = location ? `${location.latitude}, ${location.longitude} · Range ${location.range} · GPS ${location.enabled ? "on" : "off"}` : "No GPS location";
  return [`Quick key ${quick_key ?? "none"}`, modulation ?? "AUTO",
    `Attenuation ${attenuation ? "on" : "off"}`, gps, hold_seconds && `Hold ${hold_seconds} s`,
    startup_key != null && `Startup key ${startup_key}`, lockout && "Locked out"].filter(Boolean).join(" · ");
}
