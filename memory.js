"use strict";

const memStatus = element("mem-status");
const memSystem = element("mem-system");
const memSection = element("mem-section");
const memContainer = element("mem-container");
const memEditor = element("mem-editor");
const memPreview = element("mem-preview");
const memApply = element("mem-apply");
const memFields = element("mem-fields");
const memDeleteSelected = element("mem-delete-selected");
const memSelectAll = element("mem-select-all");
const memRows = element("mem-rows");
const memDeleteList = element("mem-delete-list");
const memBulkKeys = element("mem-site-keys");
const memBulkKeyRows = element("mem-site-key-rows");
const memBulkKeyButton = element("mem-edit-site-keys");
const memAllSites = element("mem-select-all-sites");
const memSectionNames = {channels: "Channel groups", sites: "Sites", talkgroups: "Talkgroup groups"};
const memFieldNames = {name: "Name", mhz: "Frequency (MHz)", id: "Talkgroup ID",
  quick_key: "Quick key", id_mode: "Talkgroup mode", modulation: "Modulation", audio: "Audio type", locked: "Locked out", priority: "Priority",
  latitude: "Latitude", longitude: "Longitude", range: "GPS range (scanner units)",
  gps_enabled: "Use GPS location", attenuation: "Attenuation", hold_seconds: "Hold time (seconds)",
  startup_key: "Startup key", motorola_band: "Motorola band plan", edacs_type: "EDACS site type",
  p25_nac: "P25 NAC (Search or hex)", lcn: "Logical channel number", volume_offset: "Volume offset",
  base_mhz: "Base frequency (MHz)", lower_mhz: "Lower frequency (MHz)",
  upper_mhz: "Upper frequency (MHz)", spacing_khz: "Spacing (kHz)", offset: "Offset"};
let memView = null;
let memPending = null;
let memDraft = null;
let memInitialDetails = null;
let memRevision = 0;
let quickKeyGuide = null;
let memKeyUsage = null;
const memKeyUsagePanel = element("mem-key-usage");
const memKeyUsageStatus = element("mem-key-usage-status");

function memOptions(control, prompt, choices) {
  control.replaceChildren(new Option(prompt, ""), ...choices);
  control.value = "";
}

function memClearPreview() {
  memPending = null;
  memPreview.hidden = true;
  memRevision++;
}

function memCloseEditor() {
  memDraft = null;
  memInitialDetails = null;
  memEditor.hidden = true;
  memBulkKeys.hidden = true;
  memKeyUsagePanel.hidden = true;
  memKeyUsage = null;
  element("mem-band-panel").hidden = true;
  memClearPreview();
}

function memSelection(level = "container") {
  const current = {system: Number(memSystem.value)};
  if (level !== "system") current.section = memSection.value;
  if (level === "container") current.container = Number(memContainer.value);
  return current;
}

function memSystemLabel(system) {
  const quick = /^\d+$/.test(system.quick_key) ? ` · QK ${system.quick_key}` : "";
  return `${system.name} · ${system.type_name}${quick} · index ${system.index}`;
}

function memContainerLabel(item) {
  const quick = /^\d+$/.test(item.quick_key) ? ` · QK ${item.quick_key}` : "";
  const locked = item.locked ? " · Locked out" : "";
  return `${item.name}${quick}${locked} · index ${item.index}`;
}

function memDetailsLabel(details) {
  const items = [];
  if (details.id_mode) items.push(details.id_mode);
  if (details.quick_key) items.push(details.quick_key === "none" ? "No quick key" : `Quick key ${details.quick_key}`);
  if (details.locked !== undefined) items.push(details.locked ? "Locked out" : "Unlocked");
  return items.length ? ` · ${items.join(" · ")}` : "";
}

function memWrap() {
  memBulkKeyButton.hidden = true;
  element("mem-table-wrap").hidden = true;
  element("mem-system-actions").hidden = true;
  element("mem-container-actions").hidden = true;
  memCloseEditor();
}

function memReadSystems(message) {
  if (operationActive) return;
  memWrap();
  element("mem-picker").hidden = true;
  run(memStatus, "Reading saved systems…", async () => {
    const {systems} = await (await request("memory")).json();
    memOptions(memSystem, "Choose system", systems.map(system => new Option(memSystemLabel(system), system.index)));
    memOptions(memSection, "Choose what to browse", []);
    memOptions(memContainer, "Choose site or group", []);
    memSection.disabled = true;
    memContainer.disabled = true;
    element("mem-picker").hidden = false;
    showStatus(memStatus, message || `${systems.length} systems loaded. Choose one to browse.`);
  });
}

element("mem-read").addEventListener("click", () => memReadSystems());

element("mem-read-usage").addEventListener("click", () => {
  if (operationActive) return;
  const panel = element("mem-usage");
  const status = element("mem-usage-status");
  run(status, "Reading memory usage from the scanner…", async () => {
    panel.hidden = true;
    const usage = await (await request("memory-usage")).json();
    element("mem-usage-percent").textContent = `${usage.percent}% memory used`;
    element("mem-usage-meter").value = usage.percent;
    const format = new Intl.NumberFormat();
    for (const [key, limit] of [["channels", 25000], ["systems", 500], ["sites", 1000]]) {
      element(`mem-usage-${key}`).textContent = `${format.format(usage[key])} of ${format.format(limit)}`;
    }
    panel.hidden = false;
    element("mem-read-usage").textContent = "Refresh memory usage";
    showStatus(status, `Scanner reports ${usage.percent}% memory used.`);
  });
});

memSystem.addEventListener("change", () => {
  if (operationActive) return;
  memWrap();
  memOptions(memSection, "Choose what to browse", []);
  memOptions(memContainer, "Choose site or group", []);
  memSection.disabled = true;
  memContainer.disabled = true;
  if (!memSystem.value) return;
  run(memStatus, "Reading system…", async () => {
    memView = await (await request("memory", {selection: memSelection("system")})).json();
    memOptions(memSection, "Choose what to browse",
      memView.sections.map(section => new Option(memSectionNames[section], section)));
    memSection.disabled = false;
    element("mem-system-actions").hidden = memView.system.protected;
    element("mem-system-settings").hidden = !Object.keys(memView.system.details).length;
    showStatus(memStatus, memView.system.protected ? "This system is read-only." :
      `Loaded ${memView.system.name}${memDetailsLabel(memView.system.details)}. Choose sites or groups to browse.`);
  });
});

memSection.addEventListener("change", () => {
  if (operationActive) return;
  memCloseEditor();
  memBulkKeyButton.hidden = true;
  element("mem-table-wrap").hidden = true;
  element("mem-container-actions").hidden = true;
  memOptions(memContainer, "Choose site or group", []);
  memContainer.disabled = true;
  if (!memSection.value) return;
  run(memStatus, "Reading sites or groups…", async () => {
    memView = await (await request("memory", {selection: memSelection("section")})).json();
    memOptions(memContainer, "Choose site or group",
      memView.containers.map(item => new Option(memContainerLabel(item), item.index)));
    memContainer.disabled = false;
    memUpdateBulkKeyButton();
    showStatus(memStatus, memView.containers.length ? "Choose an entry to view its saved rows." : "This system has no entries in that list.");
  });
});

function memUpdateBulkKeyButton() {
  memBulkKeyButton.hidden = memSection.value !== "sites" || memView.system.protected ||
    !memView.containers.some(site => site.quick_key_setting != null);
}

function memSiteKeyOptions(field) {
  field.replaceChildren(new Option("None", "none"),
    ...Array.from({length: 100}, (_, key) => new Option(String(key), String(key))));
}

function memBulkSiteRows() {
  return Array.from(memBulkKeyRows.rows);
}

function memShowKeyUsage(slot) {
  element(slot).append(memKeyUsagePanel);
  memKeyUsagePanel.hidden = false;
  element("mem-key-usage-list").hidden = true;
  element("mem-key-usage-list").open = false;
  memReadKeyUsage();
}

function memUpdateKeyOptions() {
  if (!memKeyUsage) return;
  const rows = memBulkKeys.hidden ? [] : memBulkSiteRows();
  const draft = new Map(rows.map(row => [row, row.querySelector("select").value])
    .filter(([row, key]) => key !== row.dataset.current)
    .map(([row, key]) => [Number(row.dataset.index), key]));
  const byKey = new Map();
  function add(key, owner) {
    if (!byKey.has(key)) byKey.set(key, []);
    byKey.get(key).push(owner);
  }
  for (const owner of memKeyUsage.assignments) {
    if (!draft.has(owner.site)) add(owner.key, owner);
  }
  for (const [site, key] of draft) add(key, {site});

  function labelOptions(field, site) {
    for (const option of field.options) {
      if (option.value === "none") continue;
      const owners = byKey.get(option.value) ?? [];
      const others = owners.filter(owner => site === undefined || owner.site !== site);
      const label = others.length ? `In use (${others.length})`
        : owners.length ? "This site" : memKeyUsage.complete ? "Free" : "Unknown";
      option.textContent = `${option.value} · ${label}`;
    }
  }
  if (rows.length) {
    labelOptions(element("mem-common-site-key"));
    for (const row of rows) labelOptions(row.querySelector("select"), Number(row.dataset.index));
  } else {
    labelOptions(element("mem-field-quick_key"), memDraft.selection.container);
  }
}

function memReadKeyUsage() {
  run(memKeyUsageStatus, "Reading quick key assignments from the scanner…", async () => {
    memKeyUsage = await (await request("quick-key-usage")).json();
    const saved = new Map();
    for (const owner of memKeyUsage.assignments) {
      if (!saved.has(owner.key)) saved.set(owner.key, []);
      saved.get(owner.key).push(owner);
    }
    const sorted = Array.from(saved).sort(([a], [b]) => Number(a) - Number(b));
    const list = sorted.map(([key, owners]) => {
      const item = document.createElement("li");
      const names = owners.map(owner => owner.site === null
        ? `${owner.system_name} (system ${owner.system})`
        : `${owner.system_name} / ${owner.site_name} (site ${owner.site})`);
      item.textContent = `${key} · ${names.join("; ")}`;
      return item;
    });
    element("mem-key-assignments").replaceChildren(...list);
    element("mem-key-usage-list").hidden = !list.length;
    memUpdateKeyOptions();
    const used = sorted.map(([key]) => key).join(", ");
    const summary = used ? `Assigned on the scanner: ${used}.`
      : memKeyUsage.complete ? "No quick keys are assigned." : "No assigned keys could be verified.";
    const availability = memKeyUsage.complete ? " Choose a key marked Free to avoid overlap."
      : " Some assignments could not be read. Unverified keys are marked Unknown.";
    const draftNote = memBulkKeys.hidden ? "" : " The dropdowns also reflect edits in this form.";
    showStatus(memKeyUsageStatus, summary + availability + draftNote);
  });
}

element("mem-read-key-usage").addEventListener("click", memReadKeyUsage);

memBulkKeyButton.addEventListener("click", () => {
  if (operationActive) return;
  memCloseEditor();
  const rows = document.createDocumentFragment();
  for (const site of memView.containers.filter(item => item.quick_key_setting != null)) {
    const row = document.createElement("tr");
    row.dataset.index = site.index;
    row.dataset.current = site.quick_key_setting;
    const name = `${site.name} · index ${site.index}`;
    const check = document.createElement("input");
    check.type = "checkbox";
    check.setAttribute("aria-label", `Select ${name}`);
    row.insertCell().append(check);
    row.insertCell().textContent = name;
    row.insertCell().textContent = memValue(site.quick_key_setting);
    const field = document.createElement("select");
    field.setAttribute("aria-label", `New quick key for ${name}`);
    memSiteKeyOptions(field);
    field.value = site.quick_key_setting;
    row.insertCell().append(field);
    rows.append(row);
  }
  memBulkKeyRows.replaceChildren(rows);
  memSiteKeyOptions(element("mem-common-site-key"));
  memAllSites.checked = false;
  memAllSites.indeterminate = false;
  memBulkKeys.hidden = false;
  memShowKeyUsage("mem-bulk-key-usage");
});

memAllSites.addEventListener("change", () => {
  for (const row of memBulkSiteRows()) row.querySelector("input").checked = memAllSites.checked;
});

memBulkKeyRows.addEventListener("change", event => {
  if (event.target.type === "checkbox") {
    const rows = memBulkSiteRows();
    const count = rows.filter(row => row.querySelector("input").checked).length;
    memAllSites.checked = count === rows.length;
    memAllSites.indeterminate = count > 0 && count < rows.length;
  } else {
    memClearPreview();
    memUpdateKeyOptions();
  }
});

element("mem-fill-site-keys").addEventListener("click", () => {
  const selected = memBulkSiteRows().filter(row => row.querySelector("input").checked);
  if (!selected.length) {
    showStatus(memStatus, "Select the sites that should share a quick key.", true);
    return;
  }
  const key = element("mem-common-site-key").value;
  for (const row of selected) row.querySelector("select").value = key;
  memClearPreview();
  memUpdateKeyOptions();
  showStatus(memStatus, "Quick keys updated in the form. Preview before saving.");
});

element("mem-cancel-site-keys").addEventListener("click", memCloseEditor);
memBulkKeys.addEventListener("submit", event => {
  event.preventDefault();
  if (operationActive) return;
  const sites = memBulkSiteRows().map(row => ({
    index: Number(row.dataset.index), quick_key: row.querySelector("select").value, current: row.dataset.current,
  })).filter(site => site.quick_key !== site.current).map(({index, quick_key}) => ({index, quick_key}));
  if (!sites.length) {
    showStatus(memStatus, "Change at least one site quick key.", true);
    return;
  }
  memRequestPreview({action: "save-site-keys", selection: memSelection("section"), values: {sites}});
});

function memRowDetails(row) {
  const values = [];
  if (row.mhz) values.push(`${row.mhz} MHz`);
  if (row.id != null || row.wire_id) values.push(`ID ${row.id ?? row.wire_id}`);
  if (row.lcn != null) values.push(`LCN ${row.lcn}`);
  if (row.volume_offset != null) values.push(`Volume offset ${row.volume_offset}`);
  if (row.color != null) values.push(`Color ${row.color === "SRCH" ? "Search" : row.color}`);
  if (row.modulation) values.push(row.modulation);
  if (row.audio) values.push(row.audio);
  if (row.locked) values.push("Locked out");
  if (row.priority) values.push("Priority");
  return values.join(" · ");
}

function memButton(title, onClick, danger = false) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = title;
  if (danger) button.className = "danger";
  button.addEventListener("click", onClick);
  return button;
}

function memFrequencyChecks() {
  return Array.from(memRows.querySelectorAll("input[type=checkbox]"));
}

function memUpdateFrequencySelection() {
  const checks = memFrequencyChecks();
  const count = checks.filter(check => check.checked).length;
  memSelectAll.checked = checks.length > 0 && count === checks.length;
  memSelectAll.indeterminate = count > 0 && count < checks.length;
  memDeleteSelected.disabled = count === 0;
  memDeleteSelected.textContent = count ? `Preview deletion (${count} selected)` : "Preview selected frequency deletions";
}

memSelectAll.addEventListener("change", () => {
  for (const check of memFrequencyChecks()) check.checked = memSelectAll.checked;
  memUpdateFrequencySelection();
  memClearPreview();
});

memRows.addEventListener("change", event => {
  if (event.target.type !== "checkbox") return;
  memUpdateFrequencySelection();
  memClearPreview();
});

memDeleteSelected.addEventListener("click", () => {
  if (operationActive) return;
  const rows = memFrequencyChecks().filter(check => check.checked).map(check => Number(check.value));
  const selection = memSelection();
  if (rows.length === 1) memDelete({...selection, row: rows[0]});
  if (rows.length < 2) return;
  memCloseEditor();
  memRequestPreview({action: "delete-frequencies", selection, values: {rows}});
});

function memAddRowLabel(kind) {
  if (kind === "channel") return "Add channel";
  if (kind === "talkgroup") return "Add talkgroup";
  return "Add site frequency";
}

function memRenderRows() {
  const rows = document.createDocumentFragment();
  const {container, system} = memView;
  const editable = !["dmr_frequency", "dmr_talkgroup", "other_talkgroup"].includes(container.kind);
  const selectable = !system.protected && container.kind.endsWith("frequency");
  element("mem-band-plan").hidden = !container.band_plan || system.protected;
  element("mem-select-heading").hidden = memDeleteSelected.hidden = !selectable || !container.rows.length;
  for (const item of container.rows) {
    const row = document.createElement("tr");
    if (selectable) {
      const check = document.createElement("input");
      check.type = "checkbox";
      check.value = item.index;
      check.setAttribute("aria-label", item.mhz ? `Select ${item.mhz} MHz (index ${item.index})` : `Select frequency index ${item.index}`);
      row.insertCell().append(check);
    }
    row.insertCell().textContent = item.name || (item.mhz ? "Site frequency" : "Unnamed entry");
    row.insertCell().textContent = memRowDetails(item);
    row.insertCell().textContent = item.index;
    const action = row.insertCell();
    if (!system.protected) {
      if (editable && (container.kind !== "scat_frequency" || item.volume_offset != null)) action.append(memButton("Edit", () => memEditRow(item)));
      action.append(memButton("Delete…", () => memDelete({...memSelection(), row: item.index}), true));
    }
    rows.append(row);
  }
  memRows.replaceChildren(rows);
  memUpdateFrequencySelection();
  element("mem-add-row").textContent = memAddRowLabel(container.kind);
  element("mem-add-row").hidden = !editable || container.kind === "scat_frequency";
  element("mem-container-settings").hidden = !Object.keys(container.details).length;
  element("mem-container-settings").textContent =
    memSection.value === "sites" ? "Edit site settings" : "Edit group settings";
  element("mem-container-actions").hidden = system.protected;
  element("mem-table-wrap").hidden = !container.rows.length;
}

memContainer.addEventListener("change", () => {
  if (operationActive) return;
  memCloseEditor();
  element("mem-container-actions").hidden = true;
  element("mem-table-wrap").hidden = true;
  if (!memContainer.value) return;
  run(memStatus, "Reading saved rows…", async () => {
    memView = await (await request("memory", {selection: memSelection()})).json();
    memRenderRows();
    showStatus(memStatus, `Loaded ${memView.container.name}${memDetailsLabel(memView.container.details)} · ${memView.container.rows.length} saved entries.`);
  });
});

function memControl(key, value) {
  const wrap = document.createElement("div");
  const label = document.createElement("label");
  label.textContent = memFieldNames[key];
  label.htmlFor = `mem-field-${key}`;
  const maximum = memDraft?.selection.container && memDraft.selection.section !== "sites" ? 9 : 99;
  const siteSettings = memDraft?.action === "save-details" && memDraft.selection.section === "sites";
  const modes = {modulation: siteSettings ? ["AUTO", "FM", "NFM"] : ["AUTO", "AM", "FM", "NFM", "WFM", "FMB"], audio: ["all", "analog", "digital"],
    id_mode: ["ID Scan", "ID Search"], motorola_band: ["STD", "SPL", "CUSTOM"], edacs_type: ["WIDE", "NARROW"]};
  const labels = {none: "None", STD: "Standard", SPL: "Splinter", CUSTOM: "Custom", WIDE: "Wide", NARROW: "Narrow"};
  if (key === "quick_key") modes.quick_key = ["none", ...Array.from({length: maximum + 1}, (_, i) => String(i))];
  if (key === "startup_key") modes.startup_key = ["none", ...Array.from({length: 10}, (_, i) => String(i))];
  const choices = modes[key];
  const field = document.createElement(choices ? "select" : "input");
  field.id = label.htmlFor;
  field.name = key;
  if (choices) {
    for (const choice of choices) field.append(new Option(labels[choice] ?? choice, choice));
    field.value = choices.includes(value) ? value : choices[0];
  } else if (typeof value === "boolean") {
    field.type = "checkbox";
    field.checked = value;
  } else {
    const limits = {id: [1, 65535, 1], hold_seconds: [0, 255, 1], range: [0.5, 125, 0.5],
      offset: [-1023, 1023, 1], volume_offset: [-3, 3, 1], lcn: [1, memView.container?.kind === "ltr_frequency" ? 20 : 30, 1]};
    field.type = limits[key] ? "number" : "text";
    if (limits[key]) [field.min, field.max, field.step] = limits[key];
    if ((key.endsWith("_mhz") || ["mhz", "latitude", "longitude", "spacing_khz"].includes(key))) field.inputMode = "decimal";
    if (key === "name") field.maxLength = 16;
    if (key === "p25_nac") field.maxLength = 6;
    field.value = value ?? "";
    field.required = true;
  }
  wrap.append(label, field);
  return wrap;
}

function memOpenEditor(operation, title, values) {
  memCloseEditor();
  memDraft = operation;
  memInitialDetails = operation.action === "save-details" ? values : null;
  element("mem-editor-title").textContent = title;
  memFields.replaceChildren(...Object.entries(values).map(([key, value]) => memControl(key, value)));
  element("mem-key-via-menu").hidden = operation.action !== "save-details"
    || operation.selection.section !== "sites" || !Object.hasOwn(values, "quick_key");
  element("mem-site-editor-help").hidden = operation.action !== "save-details" || operation.selection.section !== "sites";
  memEditor.hidden = false;
  if (!element("mem-key-via-menu").hidden) memShowKeyUsage("mem-single-key-usage");
  memFields.querySelector("input, select")?.focus();
}

function memRename(level) {
  const current = level === "system" ? memView.system : memView.container;
  memOpenEditor({action: "rename", selection: memSelection(level)}, `Rename ${current.name}`, {name: current.name});
}

function memEditRow(item) {
  const kind = memView.container.kind;
  const selection = memSelection();
  if (item) selection.row = item.index;
  let values;
  if (kind === "channel") {
    values = {name: item?.name ?? "", mhz: item?.mhz ?? "", modulation: item?.modulation ?? "AUTO",
      audio: item?.audio ?? "all", locked: item?.locked ?? false, priority: item?.priority ?? false};
  } else if (kind === "talkgroup") {
    values = {name: item?.name ?? "", id: item?.id ?? "", locked: item?.locked ?? false,
      priority: item?.priority ?? false};
  } else {
    values = {mhz: item?.mhz ?? "", locked: item?.locked ?? false};
    if (["edacs_frequency", "ltr_frequency"].includes(kind)) values.lcn = item?.lcn ?? "";
    if (kind === "scat_frequency") values.volume_offset = item.volume_offset;
  }
  memOpenEditor({action: "save-row", selection}, item ? `Edit saved entry · index ${item.index}` : memAddRowLabel(kind), values);
}

element("mem-band-plan").addEventListener("click", () => {
  if (operationActive) return;
  memCloseEditor();
  const selection = memSelection();
  run(memStatus, "Reading the site band plan…", async () => {
    const plan = await (await request("site-band-plan", {selection})).json();
    element("mem-band-title").textContent = `Band plan for ${plan.title}`;
    const buttons = plan.rows.map((row, slot) => {
      const number = plan.command === "ABP" ? slot.toString(16).toUpperCase() : slot + 1;
      const frequency = row.base_mhz ?? row.lower_mhz;
      return memButton(`Slot ${number}${Number(frequency) ? ` · ${frequency} MHz` : " · empty"}`, () =>
        memOpenEditor({action: "save-band-plan", selection, slot}, `Edit ${plan.title} band plan slot ${number}`, row));
    });
    element("mem-band-rows").replaceChildren(...buttons);
    element("mem-band-panel").hidden = false;
    showStatus(memStatus, "Choose a band plan slot to edit.");
  });
});

function memEditDetails(level) {
  const selection = memSelection(level);
  if (level !== "system" || memView.system.details) {
    const current = level === "system" ? memView.system : memView.container;
    memOpenEditor({action: "save-details", selection}, `Edit settings for ${current.name}`, current.details);
    return;
  }
  run(memStatus, "Reading current system settings…", async () => {
    const {system} = await (await request("memory", {selection})).json();
    memView.system = system;
    memOpenEditor({action: "save-details", selection}, `Edit settings for ${system.name}`, system.details);
    showStatus(memStatus, "Review the system settings below.");
  });
}

const guidePanel = element("site-key-guide");
const guideStatus = element("site-key-guide-status");

element("mem-key-via-menu").addEventListener("click", () => {
  if (operationActive || memDraft?.selection.section !== "sites") return;
  const {system, container} = memView;
  const requested = element("mem-field-quick_key").value;
  quickKeyGuide = {
    system: {index: system.index, name: system.name},
    site: {index: container.index, name: container.name},
    requested,
  };
  const label = requested === "none" ? "None (. / No)" : requested;
  element("site-key-guide-target").textContent =
    `${system.name} → ${container.name} · Choose ${label}.`;
  showStatus(guideStatus, "");
  guidePanel.hidden = false;
  element("live-title").scrollIntoView({block: "start"});
  element("site-key-guide-title").focus({preventScroll: true});
});

element("site-key-guide-close").addEventListener("click", () => {
  quickKeyGuide = null;
  guidePanel.hidden = true;
  element("live-title").scrollIntoView({block: "start"});
});

element("site-key-guide-verify").addEventListener("click", () => {
  if (!quickKeyGuide || operationActive) return;
  const {system, site, requested} = quickKeyGuide;
  run(guideStatus, "Reading saved site quick key…", async () => {
    const selection = {system: system.index, section: "sites"};
    const current = await (await request("memory", {selection})).json();
    const saved = current.containers.find(entry => entry.index === site.index && entry.name === site.name);
    if (!saved || system.name !== current.system.name) {
      throw new Error("The original system or site is no longer available. Read saved systems again.");
    }
    const actual = saved.quick_key === "." ? "none"
      : /^\d{1,2}$/.test(saved.quick_key) ? String(Number(saved.quick_key)) : null;
    if (actual === null) throw new Error("The scanner did not report a quick key for this site.");
    const label = actual === "none" ? "None" : actual;
    showStatus(guideStatus, actual === requested
      ? `Verified ${site.name} · Quick key ${label}.`
      : `${site.name} still has quick key ${label}. Check the selected site and save in the menu.`, actual !== requested);
    if (memView?.system.index === system.index && memView.container?.index === site.index) {
      memView.container.details.quick_key = actual;
      const selected = memContainer.selectedOptions[0];
      if (selected?.value === String(site.index)) selected.textContent = memContainerLabel(saved);
      memClearPreview();
    }
  });
});

element("mem-system-settings").addEventListener("click", () => memEditDetails("system"));
element("mem-container-settings").addEventListener("click", () => memEditDetails("container"));
element("mem-system-rename").addEventListener("click", () => memRename("system"));
element("mem-container-rename").addEventListener("click", () => memRename("container"));
element("mem-add-row").addEventListener("click", () => memEditRow(null));
element("mem-cancel").addEventListener("click", memCloseEditor);
element("mem-preview-cancel").addEventListener("click", memClearPreview);
memEditor.addEventListener("input", memClearPreview);

function memDelete(selection) {
  memCloseEditor();
  memRequestPreview({action: "delete", selection});
}

element("mem-system-delete").addEventListener("click", () => memDelete(memSelection("system")));
element("mem-container-delete").addEventListener("click", () => memDelete(memSelection()));

memEditor.addEventListener("submit", event => {
  event.preventDefault();
  if (!memDraft || operationActive) return;
  const values = {};
  for (const field of memFields.querySelectorAll("input, select")) {
    const value = field.type === "checkbox" ? field.checked :
      field.type === "number" ? field.valueAsNumber : field.value.trim();
    if (memInitialDetails?.[field.name] !== value) values[field.name] = value;
  }
  if (memDraft.action === "save-band-plan") {
    const {action, selection, slot} = memDraft;
    memRequestPreview({action, selection, values: {slot, row: values}});
    return;
  }
  memRequestPreview({...memDraft, values});
});

function memValue(value) {
  if (value === "none") return "None";
  return typeof value === "boolean" ? (value ? "On" : "Off") : value ?? "—";
}

function memRequestPreview(operation) {
  if (operationActive) return;
  memClearPreview();
  const revision = memRevision;
  run(memStatus, "Checking the selected entry on the scanner…", async () => {
    const plan = await (await request("memory-preview", {operation})).json();
    if (revision !== memRevision) return;
    const rows = document.createDocumentFragment();
    const batch = plan.action === "delete-frequencies";
    const deletion = batch || plan.action === "delete";
    memDeleteList.replaceChildren();
    memDeleteList.hidden = !batch;
    if (batch) {
      element("mem-summary").textContent =
        `Delete ${plan.rows.length} frequencies from “${plan.title}” (site index ${plan.index}) in ${plan.system}. This cannot be undone in the app.`;
      for (const row of plan.rows) {
        const item = document.createElement("li");
        item.textContent = row.mhz ? `${row.mhz} MHz · index ${row.index}` : `Frequency index ${row.index}`;
        memDeleteList.append(item);
      }
    } else if (deletion) {
      element("mem-summary").textContent =
        `Delete ${plan.kind} “${plan.title}” (index ${plan.index}) from ${plan.system} (system index ${plan.system_index}). ` +
        (plan.descendants ? `This also deletes ${plan.descendants} contained entries. ` : "") +
        "This action cannot be undone in the app.";
    } else if (plan.action === "save-site-keys") {
      element("mem-summary").textContent = `Update ${plan.changes.length} site quick keys in ${plan.title}.`;
      for (const change of plan.changes) {
        appendRow(rows, [`${change.title} · index ${change.index}`, memValue(change.before), memValue(change.after)]);
      }
    } else if (plan.action === "rename") {
      element("mem-summary").textContent = `Rename “${plan.before}” (index ${plan.index}) in ${plan.system}.`;
      appendRow(rows, ["Name", plan.before, plan.after]);
    } else {
      const slot = plan.slot == null ? "" : plan.command === "ABP" ? plan.slot.toString(16).toUpperCase() : plan.slot + 1;
      element("mem-summary").textContent = plan.action === "save-band-plan"
        ? `Edit band plan slot ${slot} for ${plan.title}.`
        : plan.action === "save-details"
        ? `Edit settings for ${plan.title} · index ${plan.index}.`
        : `${plan.index == null ? "Add to" : `Edit index ${plan.index} in`} ${plan.container} · ${plan.system}.`;
      for (const [key, value] of Object.entries(plan.after)) {
        if (plan.before?.[key] !== value) appendRow(rows, [memFieldNames[key], memValue(plan.before?.[key]), memValue(value)]);
      }
    }
    element("mem-changes").replaceChildren(rows);
    element("mem-changes-wrap").hidden = deletion;
    memApply.textContent = deletion ? "Delete from scanner" : "Save to scanner";
    memApply.className = deletion ? "danger" : "primary";
    memPending = {operation, plan};
    memPreview.hidden = false;
    showStatus(memStatus, "Review the change below.");
  });
}

memApply.addEventListener("click", async () => {
  if (operationActive || !memPending) return;
  const payload = memPending;
  const plan = payload.plan;
  if (plan.action === "delete" &&
      !window.confirm(`Permanently delete ${plan.kind} “${plan.title}” (index ${plan.index})?`)) return;
  const batch = plan.action === "delete-frequencies";
  if (batch && !window.confirm(`Permanently delete ${plan.rows.length} frequencies from “${plan.title}”?`)) return;
  await run(memStatus, "Applying the confirmed change…", async () => {
    const siteKeys = plan.action === "save-site-keys";
    if (batch || siteKeys) memClearPreview();
    try {
      await request("memory-save", payload);
    } catch (error) {
      if (siteKeys) {
        memCloseEditor();
        memBulkKeyButton.hidden = true;
        element("mem-container-actions").hidden = true;
        element("mem-table-wrap").hidden = true;
        memContainer.value = "";
        memSection.value = "";
        throw new Error(`${error.message} Choose Sites again to reload the current assignments.`);
      }
      if (batch) {
        element("mem-container-actions").hidden = true;
        element("mem-table-wrap").hidden = true;
        memContainer.value = "";
        throw new Error(`${error.message} Select the site again to reload its frequencies.`);
      }
      throw error;
    }
    memCloseEditor();
    const selection = payload.operation.selection;
    const message = batch ? `Deleted ${plan.rows.length} frequencies. Readback verified.` :
      plan.action === "delete" ? "Deletion verified on the scanner." : "Change verified on the scanner.";
    if (siteKeys) {
      try {
        memView = await (await request("memory", {selection})).json();
      } catch (error) {
        memBulkKeyButton.hidden = true;
        element("mem-container-actions").hidden = true;
        element("mem-table-wrap").hidden = true;
        memContainer.value = "";
        memSection.value = "";
        throw new Error(`Saved and verified ${plan.changes.length} site quick keys. Choose Sites again to refresh the list. ${error.message}`);
      }
      memOptions(memContainer, "Choose site or group",
        memView.containers.map(item => new Option(memContainerLabel(item), item.index)));
      element("mem-container-actions").hidden = true;
      element("mem-table-wrap").hidden = true;
      memUpdateBulkKeyButton();
      showStatus(memStatus, `Saved and verified ${plan.changes.length} site quick keys.`);
      return;
    }
    if (plan.action === "save-details" && !selection.container) {
      const {system} = await (await request("memory", {selection})).json();
      memView.system = system;
      memSystem.selectedOptions[0].textContent = memSystemLabel(system);
    } else if (!selection.container) {
      const {systems} = await (await request("memory")).json();
      memOptions(memSystem, "Choose system", systems.map(system => new Option(memSystemLabel(system), system.index)));
      memOptions(memSection, "Choose what to browse", []);
      memOptions(memContainer, "Choose site or group", []);
      element("mem-system-actions").hidden = true;
      memBulkKeyButton.hidden = true;
      element("mem-container-actions").hidden = true;
      element("mem-table-wrap").hidden = true;
    } else if (plan.action === "delete" && !selection.row) {
      const next = {system: selection.system, section: selection.section};
      memView = await (await request("memory", {selection: next})).json();
      memOptions(memContainer, "Choose site or group",
        memView.containers.map(item => new Option(memContainerLabel(item), item.index)));
      element("mem-container-actions").hidden = true;
      element("mem-table-wrap").hidden = true;
      memUpdateBulkKeyButton();
    } else {
      const next = memSelection();
      memView = await (await request("memory", {selection: next})).json();
      const saved = memView.containers.find(item => item.index === next.container);
      if (saved) memContainer.selectedOptions[0].textContent = memContainerLabel(saved);
      memRenderRows();
    }
    showStatus(memStatus, message);
  });
  memUpdateFrequencySelection();
});

const memCreateForm = element("mem-create-form");
const memCreateType = element("mem-create-type");
const memCreateStatus = element("mem-create-status");
const memCreatePreview = element("mem-create-preview");
const memCreateLists = {
  channel: element("mem-create-channels"),
  site: element("mem-create-sites"),
  talkgroup: element("mem-create-talkgroups"),
};
const memCreateSiteOptions = new WeakMap();
let memCreateRevision = 0;
let memCreatePending = null;

function memClearCreatePreview() {
  memCreateRevision++;
  memCreatePending = null;
  memCreatePreview.hidden = true;
  showStatus(memCreateStatus, "");
}

function memSyncCreateRemoveButtons(kind) {
  const list = memCreateLists[kind];
  for (const button of list.querySelectorAll("[data-remove-entry]")) {
    button.hidden = kind !== "talkgroup" && list.children.length === 1;
  }
}

function memAddCreateEntry(kind) {
  const row = element(`mem-create-${kind}-template`).content.firstElementChild.cloneNode(true);
  if (kind === "site") {
    const options = siteOptionFields();
    row.querySelector("details").append(options.fields);
    memCreateSiteOptions.set(row, options);
  }
  row.querySelector("[data-remove-entry]").addEventListener("click", () => {
    row.remove();
    memSyncCreateRemoveButtons(kind);
    memClearCreatePreview();
  });
  memCreateLists[kind].append(row);
  memSyncCreateRemoveButtons(kind);
  return row;
}

function memCreatePayload(type) {
  const system = memCreateForm.elements.namedItem("system_name").value.trim();
  if (type === "conventional") {
    const lines = Array.from(memCreateLists.channel.children, row =>
      ["group", "name", "frequency", "modulation", "audio"].map(key =>
        '"' + row.elements.namedItem(key).value.trim().replaceAll('"', '""') + '"').join(","));
    return {system, csv: ["group,name,frequency_mhz,modulation,audio_type", ...lines].join("\n")};
  }

  const sites = Array.from(memCreateLists.site.children, row => ({
    name: row.elements.namedItem("name").value.trim(),
    frequencies_mhz: row.elements.namedItem("frequencies").value.trim().split(/[\s,;]+/).filter(Boolean),
    ...readSiteOptions(memCreateSiteOptions.get(row)),
  }));
  const talkgroups = Array.from(memCreateLists.talkgroup.children, row => ({
    name: row.elements.namedItem("name").value.trim(),
    id: Number(row.elements.namedItem("id").value),
  }));
  const group = memCreateForm.elements.namedItem("talkgroup_group").value.trim();
  const id_search = memCreateForm.elements.namedItem("id_mode").value === "search";
  return {config: {name: system, sites, id_search, groups: talkgroups.length ? [{name: group, talkgroups}] : []}};
}

function memRenderCreatePreview(type, result) {
  const rows = document.createDocumentFragment();
  let summary;
  if (type === "conventional") {
    for (const channel of result.channels) {
      appendRow(rows, ["Channel", channel.name,
        `${channel.group} · ${channel.mhz} MHz · ${channel.modulation} · ${channel.audio}`]);
    }
    summary = `${result.system} · ${result.channels.length} channel(s) in ${result.groups} group(s)`;
  } else {
    for (const site of result.sites) {
      appendRow(rows, ["Site settings", site.name, describeSiteOptions(site)]);
      for (const {mhz, serial_mhz} of site.frequencies) {
        const frequency = Number(mhz) === Number(serial_mhz) ? `${mhz} MHz` : `${mhz} MHz → ${serial_mhz} MHz sent over USB`;
        appendRow(rows, ["Site frequency", site.name, frequency]);
      }
    }
    let talkgroups = 0;
    for (const group of result.groups) {
      talkgroups += group.talkgroups.length;
      for (const item of group.talkgroups) {
        appendRow(rows, ["Talkgroup", item.name, `${group.name} · ID ${item.id}`]);
      }
    }
    summary = `${result.name} · ${result.sites.length} site(s) · ${talkgroups} talkgroup(s) · ID ${result.id_search ? "Search" : "Scan"}`;
  }
  element("mem-create-summary").textContent = summary;
  element("mem-create-preview-rows").replaceChildren(rows);
  memCreatePreview.hidden = false;
}

memCreateForm.addEventListener("input", memClearCreatePreview);
memCreateForm.addEventListener("invalid", event => {
  const details = event.target.closest("details");
  if (details) details.open = true;
}, true);
memCreateType.addEventListener("change", () => {
  for (const type of ["conventional", "p25"]) {
    const section = element(`mem-create-${type}`);
    section.hidden = section.disabled = type !== memCreateType.value;
  }
  memClearCreatePreview();
});
for (const button of memCreateForm.querySelectorAll("[data-add-entry]")) {
  button.addEventListener("click", () => {
    memClearCreatePreview();
    memAddCreateEntry(button.dataset.addEntry).querySelector("input").focus();
  });
}
memAddCreateEntry("channel");
memAddCreateEntry("site");

memCreateForm.addEventListener("submit", event => {
  event.preventDefault();
  if (operationActive) return;
  memClearCreatePreview();
  const revision = memCreateRevision;
  const type = memCreateType.value;
  run(memCreateStatus, "Validating new system…", async () => {
    const payload = memCreatePayload(type);
    const result = await (await request(type === "p25" ? "p25-preview" : "preview", payload)).json();
    if (revision !== memCreateRevision) {
      showStatus(memCreateStatus, "The system changed. Preview it again before writing.");
      return;
    }
    memRenderCreatePreview(type, result);
    memCreatePending = {payload, action: type === "p25" ? "p25-program" : "program",
      name: type === "p25" ? result.name : result.system};
    showStatus(memCreateStatus, "");
  });
});

element("mem-create-write").addEventListener("click", () => {
  if (operationActive || !memCreatePending) return;
  const {payload, action, name} = memCreatePending;
  if (!window.confirm(`Write the new system "${name}" to the scanner?`)) return;
  run(memCreateStatus, "Writing and verifying the new system. Keep the scanner connected…", async () => {
    const result = await (await request(action, payload)).json();
    memClearCreatePreview();
    showStatus(memCreateStatus, `Created ${result.system}. Select Read saved systems to find it.`);
  });
});
