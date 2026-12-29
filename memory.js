"use strict";

const memStatus = element("mem-status");
const memSystem = element("mem-system");
const memSystemsList = element("mem-systems-list");
const memSystemsButton = element("mem-list-systems");
const memSystemsRows = element("mem-systems-rows");
const memCreatePanel = element("mem-create");
const memOverviewPanel = element("mem-overview");
const memOverviewActions = element("mem-overview-actions");
const memOverviewButtons = [...memOverviewActions.querySelectorAll("button")];
const memOverviewLabels = {channels: "channels", sites: "sites", talkgroups: "talkgroups"};
let memOverviewSection = null;

function memShowOverview(section) {
  memOverviewSection = section;
  memOverviewPanel.hidden = !section;
  for (const button of memOverviewButtons) {
    const kind = button.dataset.memoryList;
    const open = kind === section;
    button.setAttribute("aria-expanded", String(open));
    button.textContent = `${open ? "Hide" : "View"} all ${memOverviewLabels[kind]}`;
  }
}
const memOverviewRows = element("mem-overview-rows");
const memOverviewSelect = element("mem-overview-select");
const memOverviewDelete = element("mem-overview-delete");
const memOverviewStatus = element("mem-overview-status");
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
  startup_key: "Startup key", delay_seconds: "Delay (seconds)", digital_wait_ms: "Digital waiting time (ms)",
  analog_agc: "Analog AGC", digital_agc: "Digital AGC", system_recording: "Tape out", recording: "Tape out", tdma_slot: "TDMA slot",
  status_bit: "Motorola status bit", end_code: "Motorola end code", edacs_id_format: "EDACS ID format",
  trunk_id_format: "Talkgroup ID display", emergency_tone: "Emergency alert tone",
  emergency_level: "Emergency alert level", emergency_color: "Emergency alert light",
  emergency_pattern: "Emergency alert light pattern", fleet_map: "Motorola fleet map",
  custom_fleet_map: "Custom fleet map (eight hex codes)", color: "Color code", dmr_color: "System color code",
  motorola_band: "Motorola band plan", edacs_type: "EDACS site type",
  analog_tone: "CTCSS/DCS", tone_lockout: "Lock out this tone or code", digital_code: "Digital code",
  number_tag: "Number tag", priority_id_scan: "Priority ID Scan",
  alert_tone: "Alert tone", alert_level: "Alert level", alert_color: "Alert light", alert_pattern: "Alert light pattern", p25_nac: "P25 NAC (Search or hex)", lcn: "Logical channel number", volume_offset: "Volume offset",
  base_mhz: "Base frequency (MHz)", lower_mhz: "Lower frequency (MHz)",
  upper_mhz: "Upper frequency (MHz)", spacing_khz: "Spacing (kHz)", offset: "Offset"};
let memView = null;
let memKnownSystems = [];
let memSystemCount = 0;
const memSystemLimit = 500;
const memCopyGroups = element("mem-copy-groups");
const memCopyGroupsSystem = element("mem-copy-groups-system");
const memCopyNewSystem = element("mem-copy-new-system");
const memCopySiteKey = element("mem-copy-site-key");
for (let key = 0; key < 100; key++) memCopySiteKey.add(new Option(String(key), String(key)));

function memSyncNewCopySystem() {
  const create = memCopyGroupsSystem.value === "new";
  element("mem-copy-new-system-field").hidden = !create;
  memCopyNewSystem.disabled = !create;
  element("mem-copy-site-key-field").hidden = !create;
  memCopySiteKey.disabled = !create;
}
const memCopyGroupsRows = element("mem-copy-groups-rows");
const memCopyGroupsAll = element("mem-copy-groups-all");
let memCopySection = null;
const memCopyButton = element("mem-copy-selected");
const memCopy = element("mem-copy");
const memCopySystem = element("mem-copy-system");
const memCopyGroup = element("mem-copy-group");
const memCopyNewGroup = element("mem-copy-new-group");
const memSystemInfo = element("mem-system-info");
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

function memShowSystemsList(open) {
  memSystemsList.hidden = !open;
  memSystemsButton.textContent = open ? "Hide all systems" : "View all systems";
  memSystemsButton.setAttribute("aria-expanded", String(open));
}

memSystemsButton.addEventListener("click", () => {
  if (operationActive) return;
  if (!memSystemsList.hidden) {
    memShowSystemsList(false);
    return;
  }

  memRenderSystemList();
});

const memDeleteSystems = element("mem-delete-systems");

function memRenderSystemList() {
  const rows = document.createDocumentFragment();
  for (const system of memKnownSystems) {
    const row = document.createElement("tr");
    const cell = row.insertCell();
    if (!system.protected) {
      const choice = document.createElement("input");
      choice.type = "checkbox";
      choice.value = system.index;
      choice.setAttribute("aria-label", `Select ${system.name || "unnamed system"}, index ${system.index}`);
      cell.append(choice);
    }
    row.insertCell().textContent = system.name || "Unnamed system";
    row.insertCell().textContent = system.type_name + (system.protected ? " · Read only" : "");
    row.insertCell().textContent = /^\d+$/.test(system.quick_key) ? system.quick_key : "—";
    row.insertCell().textContent = system.index;
    const open = memButton("Open system", () => {
      if (operationActive) return;
      memShowSystemsList(false);
      memSystem.value = String(system.index);
      memSystem.focus();
      memSystem.dispatchEvent(new Event("change"));
    });
    open.setAttribute("aria-label", `Open ${system.name || "unnamed system"}, index ${system.index}`);
    row.insertCell().append(open);
    rows.append(row);
  }
  memSystemsRows.replaceChildren(rows);
  memDeleteSystems.disabled = true;
  memShowSystemsList(true);
}

function memSelectedSystemIds() {
  return Array.from(memSystemsRows.querySelectorAll("input:checked"), input => Number(input.value));
}

memSystemsRows.addEventListener("change", () => {
  memDeleteSystems.disabled = !memSelectedSystemIds().length;
  if (memPending?.plan.action === "delete-systems") memClearPreview();
});

memDeleteSystems.addEventListener("click", () => {
  const systems = memSelectedSystemIds();
  if (systems.length) memRequestPreview({action: "delete-systems", selection: {system: systems[0]}, values: {systems}});
});

function memSetSystems(systems) {
  memKnownSystems = systems;
  memSystemCount = systems.length;
  memShowSystemsList(false);
  memSystemsRows.replaceChildren();
  memSystemsButton.hidden = systems.length === 0;
  memOptions(memSystem, "Choose system", [
    new Option("Add a system", "new"),
    ...systems.map(system => new Option(memSystemLabel(system), system.index))
  ]);
  memSyncSystemCapacity();
  memCreatePanel.hidden = true;
  memShowOverview(null);
  memOverviewActions.hidden = true;
  memOptions(memSection, "Choose what to browse", []);
  memOptions(memContainer, "Choose site or group", []);
  memSection.disabled = true;
  memContainer.disabled = true;
}

function memSyncSystemCapacity() {
  const full = memSystemCount >= memSystemLimit;
  const addOption = memSystem.querySelector('option[value="new"]');
  if (addOption) {
    addOption.disabled = full;
    addOption.textContent = full ? "Add a system (500-system limit reached)" : "Add a system";
  }
  const count = element("mem-usage-systems");
  if (count.textContent || full) {
    count.textContent = `${memSystemCount} of 500${full ? " · System limit reached" : ""}`;
    count.classList.toggle("at-capacity", full);
  }
  element("mem-create-rr-next").setAttribute("aria-disabled", String(full));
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
  memCopy.hidden = true;
  memCopyGroups.hidden = true;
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
  memSystemInfo.hidden = true;
  memShowOverview(null);
  memOverviewActions.hidden = true;
  memCloseEditor();
}

element("mem-read").addEventListener("click", () => {
  if (operationActive) return;
  memWrap();
  memView = null;
  memSetSystems([]);
  const panel = element("mem-usage");
  const usageStatus = element("mem-usage-status");
  panel.hidden = true;
  showStatus(usageStatus, "");
  run(memStatus, "Reading saved systems and memory usage…", async () => {
    const {systems} = await (await request("memory")).json();
    memSetSystems(systems);
    try {
      const usage = await (await request("memory-usage")).json();
      element("mem-usage-percent").textContent = `${usage.percent}% memory used`;
      element("mem-usage-meter").value = usage.percent;
      const format = new Intl.NumberFormat();
      for (const [key, limit] of [["channels", 25000], ["systems", 500], ["sites", 1000]]) {
        element(`mem-usage-${key}`).textContent = `${format.format(usage[key])} of ${format.format(limit)}`;
      }
      memSyncSystemCapacity();
      panel.hidden = false;
    } catch (error) {
      showStatus(usageStatus, `Could not read memory usage. ${error.message}`, true);
    }
    showStatus(memStatus, `${systems.length} systems loaded. Choose one to browse.`);
  });
});

memSystem.addEventListener("change", () => {
  if (operationActive) return;
  memShowSystemsList(false);
  memWrap();
  memOptions(memSection, "Choose what to browse", []);
  memOptions(memContainer, "Choose site or group", []);
  memSection.disabled = true;
  memContainer.disabled = true;
  memView = null;
  memCreatePanel.hidden = memSystem.value !== "new";
  if (!memCreatePanel.hidden) {
    showStatus(memStatus, "");
    element("mem-create-site-list").open = false;
    element("mem-create-talkgroup-list").open = false;
    element("mem-create-type").focus();
    readNewKeyUsage(element("mem-create-read-keys"));
    return;
  }
  if (!memSystem.value) return;
  run(memStatus, "Reading system…", async () => {
    memView = await (await request("memory", {selection: memSelection("system")})).json();
    memOptions(memSection, "Choose what to browse",
      memView.sections.map(section => new Option(memSectionNames[section], section)));
    memSection.disabled = !memView.sections.length;
    const {type_name, type} = memView.system;
    element("mem-system-type").textContent = `Saved system type · ${type_name} (${type})`;
    memSystemInfo.hidden = false;
    element("mem-edacs-type-help").hidden = type !== "EDC";
    element("mem-system-actions").hidden = memView.system.protected;
    element("mem-system-settings").hidden = !Object.keys(memView.system.details ?? {}).length;
    element("mem-trunk-unavailable").hidden = !memView.system.trunk_unavailable;
    element("mem-copy-groups-button").hidden = !memView.sections.includes("talkgroups");
    element("mem-copy-sites-button").hidden = !memView.sections.includes("sites") || ["EDS", "DMR"].includes(type);
    showStatus(memStatus, memView.system.protected ? "This system is read-only." :
      `Loaded ${memView.system.name}${memDetailsLabel(memView.system.details)}. Choose sites or groups to browse.`);
    for (const button of memOverviewButtons) {
      button.hidden = memView.system.protected || !memView.sections.includes(button.dataset.memoryList);
    }
    memOverviewActions.hidden = memOverviewButtons.every(button => button.hidden);
    if (!memView.system.protected && memView.sections.includes("channels")) {
      memShowOverview("channels");
      await memRefreshOverview(memView.system);
    }
  });
});

element("mem-add-different-type").addEventListener("click", event => {
  event.preventDefault();
  if (operationActive) return;
  memSystem.value = "new";
  memSystem.dispatchEvent(new Event("change"));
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

function memGroupKeySelection() {
  const selection = memDraft?.selection;
  return ["channels", "talkgroups"].includes(selection?.section) ? selection : null;
}

function memKeyOwnerLabel(owner) {
  if (owner.group != null) return `${owner.group_name} (group ${owner.group})`;
  if (owner.site != null) return `${owner.system_name} / ${owner.site_name} (site ${owner.site})`;
  return `${owner.system_name} (system ${owner.system})`;
}

let newKeyOwners = new Map();
let newKeyUsageComplete = false;

function showNewKeyOwners(field) {
  const key = field.value;
  const owners = newKeyOwners.get(key) ?? [];
  field.closest("[data-new-key-field]").querySelector(".feedback").textContent = key === "" ? ""
    : owners.length ? `Key ${key} is assigned to ${owners.map(memKeyOwnerLabel).join(", ")}.`
    : newKeyUsageComplete ? `Key ${key} is free.` : `Key ${key} has not been verified.`;
}

function populateNewKeyOptions(field) {
  const selected = field.value;
  const choices = [new Option("None", "")];
  for (let number = 0; number < 100; number++) {
    const key = String(number);
    const owners = newKeyOwners.get(key) ?? [];
    const owner = owners[0];
    const label = owner
      ? `In use · ${owner.site != null ? `${owner.system_name} / ${owner.site_name}` : owner.system_name}` +
        (owners.length > 1 ? ` (+${owners.length - 1} more)` : "")
      : newKeyUsageComplete ? "Free" : "Unknown";
    choices.push(new Option(`${key} · ${label}`, key));
  }
  field.replaceChildren(...choices);
  field.value = selected;
  showNewKeyOwners(field);
}

function bindNewKeyField(field, label) {
  const wrapper = document.createElement("div");
  wrapper.dataset.newKeyField = "";
  const status = document.createElement("p");
  status.className = "feedback";
  status.setAttribute("role", "status");
  label.before(wrapper);
  wrapper.append(label);
  if (!label.contains(field)) wrapper.append(field);
  wrapper.append(status);
  field.addEventListener("change", () => showNewKeyOwners(field));
  populateNewKeyOptions(field);
  return wrapper;
}

function readNewKeyUsage(button) {
  if (operationActive) return;
  const status = button.nextElementSibling;
  const refreshOptions = () => document.querySelectorAll("[data-new-key-field] select").forEach(populateNewKeyOptions);
  newKeyOwners.clear();
  newKeyUsageComplete = false;
  refreshOptions();
  run(status, "Reading quick key assignments from the scanner…", async () => {
    const usage = await (await request("quick-key-usage")).json();
    for (const owner of usage.assignments) {
      const key = String(owner.key);
      if (!newKeyOwners.has(key)) newKeyOwners.set(key, []);
      newKeyOwners.get(key).push(owner);
    }
    newKeyUsageComplete = usage.complete;
    refreshOptions();
    showStatus(status, usage.complete
      ? "Assignments loaded. Choose a key marked Free to avoid overlap."
      : "Some assignments could not be read. Unverified keys are marked Unknown.");
  });
}

for (const id of ["conventional-quick-key", "mem-create-quick-key"]) {
  const field = element(id);
  bindNewKeyField(field, field.labels[0]);
}
for (const button of document.querySelectorAll("[data-read-new-key-usage]")) {
  button.addEventListener("click", () => readNewKeyUsage(button));
}

function memShowKeyUsage(slot) {
  element(slot).append(memKeyUsagePanel);
  memKeyUsagePanel.hidden = false;
  element("mem-key-usage-list").hidden = true;
  element("mem-key-usage-list").open = false;
  const scope = element("mem-key-usage-scope");
  scope.textContent = memGroupKeySelection()
    ? `Group quick keys in ${memView.system.name}`
    : "System and site quick keys";
  memReadKeyUsage();
}

function memUpdateKeyOptions() {
  const rows = memBulkKeys.hidden ? [] : memBulkSiteRows();
  const draft = new Map(rows.map(row => [row, row.querySelector("select").value])
    .filter(([row, key]) => key !== row.dataset.current)
    .map(([row, key]) => [Number(row.dataset.index), key]));
  const byKey = new Map();
  function add(key, owner) {
    if (!byKey.has(key)) byKey.set(key, []);
    byKey.get(key).push(owner);
  }
  for (const owner of memKeyUsage?.assignments ?? []) {
    if (!draft.has(owner.site)) add(owner.key, owner);
  }
  for (const [site, key] of draft) add(key, {site});

  function labelOptions(field, isCurrent, currentLabel) {
    for (const option of field.options) {
      if (option.value === "none") continue;
      const owners = byKey.get(option.value) ?? [];
      const others = owners.filter(owner => !isCurrent(owner));
      const label = others.length ? `In use (${others.length})`
        : owners.length ? currentLabel : memKeyUsage?.complete ? "Free" : "Unknown";
      option.textContent = `${option.value} · ${label}`;
    }
  }
  const selectedUsage = element("mem-selected-key-usage");
  selectedUsage.hidden = true;
  if (rows.length) {
    labelOptions(element("mem-common-site-key"), () => false);
    for (const row of rows) {
      labelOptions(row.querySelector("select"), owner => owner.site === Number(row.dataset.index), "This site");
    }
    return;
  }
  const field = element("mem-field-quick_key");
  if (!field || !memDraft) return;
  const {system, section, container} = memDraft.selection;
  const isGroup = Boolean(memGroupKeySelection());
  const isCurrent = owner => owner.system === system && (
    isGroup ? owner.group === container : section === "sites" ? owner.site === container : owner.site === null
  );
  labelOptions(field, isCurrent, isGroup ? "This group" : section === "sites" ? "This site" : "This system");
  if (!memKeyUsage || field.value === "none") return;
  const owners = byKey.get(field.value) ?? [];
  const others = owners.filter(owner => !isCurrent(owner));
  const partial = memKeyUsage.complete ? "" : " Some assignments could not be read.";
  const names = others.slice(0, 3).map(memKeyOwnerLabel).join(", ");
  const more = others.length > 3 ? ` and ${others.length - 3} more. Open See saved assignments by key for the full list` : "";
  selectedUsage.textContent = others.length
    ? `Key ${field.value} is already assigned to ${names}${more}.${partial}`
    : owners.length ? `Key ${field.value} is your current assignment.${partial}`
    : memKeyUsage.complete ? `Key ${field.value} is free.` : `Key ${field.value} could not be verified.`;
  selectedUsage.hidden = false;
}

function memReadKeyUsage() {
  if (operationActive) return;
  memKeyUsage = null;
  memUpdateKeyOptions();
  element("mem-key-usage-list").hidden = true;
  run(memKeyUsageStatus, "Reading quick key assignments from the scanner…", async () => {
    const selection = memGroupKeySelection();
    if (selection) {
      const {system, containers} = await (await request("memory", {
        selection: {system: selection.system, section: selection.section},
      })).json();
      memKeyUsage = {
        complete: containers.every(group => group.quick_key_setting != null),
        assignments: containers.filter(group => group.quick_key_setting != null && group.quick_key_setting !== "none")
          .map(group => ({key: group.quick_key_setting, system: system.index,
            group: group.index, group_name: group.name})),
      };
    } else {
      memKeyUsage = await (await request("quick-key-usage")).json();
    }
    const saved = new Map();
    for (const owner of memKeyUsage.assignments) {
      if (!saved.has(owner.key)) saved.set(owner.key, []);
      saved.get(owner.key).push(owner);
    }
    const sorted = Array.from(saved).sort(([a], [b]) => Number(a) - Number(b));
    const list = sorted.map(([key, owners]) => {
      const item = document.createElement("li");
      item.textContent = `${key} · ${owners.map(memKeyOwnerLabel).join(", ")}`;
      return item;
    });
    element("mem-key-assignments").replaceChildren(...list);
    element("mem-key-usage-list").hidden = !list.length;
    memUpdateKeyOptions();
    const used = sorted.map(([key]) => key).join(", ");
    const summary = used ? `Assigned keys: ${used}.`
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
  if (row.volume_offset != null && Number(row.volume_offset)) values.push(`Volume offset ${row.volume_offset}`);
  if (Number(row.alert_tone)) values.push(`Alert ${row.alert_tone} · Level ${Number(row.alert_level) || "Auto"}`);
  if (row.alert_color && row.alert_color !== "OFF") {
    const pattern = {"0": "on", "1": "slow blink", "2": "fast blink"}[row.alert_pattern];
    values.push(`Light ${row.alert_color.toLowerCase()}${pattern ? ` (${pattern})` : ""}`);
  }
  if (row.color != null) values.push(`Color ${row.color === "SRCH" ? "Search" : row.color}`);
  if (row.modulation) values.push(row.modulation);
  if (row.audio) values.push(row.audio);
  if (row.audio === "analog" && row.analog_tone) values.push(`${row.analog_tone}${row.tone_lockout ? " (locked out)" : ""}`);
  if (row.audio === "digital" && row.digital_code) values.push(row.digital_code);
  if (row.number_tag != null && row.number_tag !== "none") values.push(`Tag ${row.number_tag}`);
  if (row.attenuation) values.push("Attenuation");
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

function memOverviewChecks() {
  return [...memOverviewRows.querySelectorAll("input[type=checkbox]")];
}

function memUpdateOverviewSelection() {
  const checks = memOverviewChecks();
  const count = checks.filter(check => check.checked).length;
  memOverviewSelect.checked = count > 0 && count === checks.length;
  memOverviewSelect.indeterminate = count > 0 && count < checks.length;
  memOverviewDelete.disabled = !count;
  const entry = {channels: "channel", sites: "site", talkgroups: "talkgroup"}[memOverviewSection];
  if (entry) memOverviewDelete.textContent = `Preview ${entry} deletion` + (count ? ` (${count} selected)` : "");
}

async function memRefreshOverview(system) {
  const section = memOverviewSection;
  if (!section) return;
  const channels = section === "channels";
  const sites = section === "sites";
  const label = memOverviewLabels[section];
  element("mem-overview-title").textContent = `All ${label}`;
  element("mem-overview-detail").textContent = channels ? "Group and frequency" :
    sites ? "Quick key and lockout" : "Group and talkgroup ID";
  element("mem-overview-table").hidden = true;
  memOverviewRows.replaceChildren();
  memUpdateOverviewSelection();
  memOverviewDelete.hidden = true;
  showStatus(memOverviewStatus, `Reading all ${label}…`);
  try {
    const selection = {system: system.index, section};
    const {rows} = await (await request("memory", {selection, overview: true})).json();
    const entries = document.createDocumentFragment();
    for (const item of rows) {
      const tr = document.createElement("tr");
      const check = document.createElement("input");
      check.type = "checkbox";
      check.value = item.index;
      const group = item.group_name ? ` in ${item.group_name}` : "";
      check.setAttribute("aria-label", `Select ${item.name || "unnamed entry"}${group}, index ${item.index}`);
      tr.insertCell().append(check);
      tr.insertCell().textContent = item.name || "Unnamed entry";
      const details = channels ? [item.group_name, item.mhz && `${item.mhz} MHz`]
        : sites ? [item.quick_key === "." ? "No quick key" : /^\d+$/.test(item.quick_key)
          ? `Quick key ${item.quick_key}` : "Quick key unavailable"]
        : [item.group_name, `ID ${item.id ?? item.wire_id ?? "unavailable"}`];
      if (item.locked) details.push("Locked out");
      tr.insertCell().textContent = details.filter(Boolean).join(" · ");
      tr.insertCell().textContent = item.index;
      const button = memButton(channels ? "Edit channel" : sites ? "Open site" : "Edit talkgroup", () => memOpenOverviewEntry(section, item));
      button.setAttribute("aria-label", `${button.textContent} ${item.name}, index ${item.index}`);
      tr.insertCell().append(button);
      entries.append(tr);
    }
    memOverviewRows.replaceChildren(entries);
    element("mem-overview-table").hidden = !rows.length;
    memOverviewDelete.hidden = !rows.length;
    showStatus(memOverviewStatus, rows.length ? `${rows.length} ${label} saved.` : `This system has no saved ${label}.`);
  } catch (error) {
    showStatus(memOverviewStatus, error.message, true);
  }
}

function memOpenOverviewEntry(section, item) {
  if (operationActive) return;
  memCloseEditor();
  run(memStatus, "Reading the selected entry…", async () => {
    const selection = {system: Number(memSystem.value), section, container: item.group ?? item.index};
    const view = await (await request("memory", {selection})).json();
    memView = view;
    memSection.value = section;
    memOptions(memContainer, "Choose site or group", view.containers.map(entry => new Option(memContainerLabel(entry), entry.index)));
    memContainer.value = String(selection.container);
    memContainer.disabled = false;
    memUpdateBulkKeyButton();
    memRenderRows();
    showStatus(memStatus, `Loaded ${view.container.name}.`);
    if (view.system.protected) return;
    if (section !== "sites") {
      const row = view.container.rows.find(entry => entry.index === item.index);
      if (!row || row.name !== item.name || row.mhz !== item.mhz || row.wire_id !== item.wire_id) {
        await memRefreshOverview(view.system);
        throw new Error("The selected entry changed. Choose it again from the refreshed list.");
      }
      memEditRow(row);
    } else {
      element("mem-container-actions").scrollIntoView({block: "start"});
      element("mem-container-rename").focus({preventScroll: true});
    }
  });
}

for (const button of memOverviewButtons) {
  button.addEventListener("click", () => {
    if (operationActive || !memView) return;
    const section = button.dataset.memoryList;
    memClearPreview();
    memShowOverview(memOverviewSection === section ? null : section);
    if (memOverviewSection) {
      run(memOverviewStatus, "Reading saved entries…", () => memRefreshOverview(memView.system));
    }
  });
}

element("mem-overview-refresh").addEventListener("click", async () => {
  if (operationActive || !memView) return;
  memClearPreview();
  await run(memOverviewStatus, "Refreshing the list…", () => memRefreshOverview(memView.system));
  memUpdateOverviewSelection();
});
memOverviewSelect.addEventListener("change", () => {
  if (operationActive) return;
  for (const check of memOverviewChecks()) check.checked = memOverviewSelect.checked;
  memUpdateOverviewSelection();
  memClearPreview();
});
memOverviewRows.addEventListener("change", event => {
  if (operationActive || event.target.type !== "checkbox") return;
  memUpdateOverviewSelection();
  memClearPreview();
});
memOverviewDelete.addEventListener("click", () => {
  const rows = memOverviewChecks().filter(check => check.checked).map(check => Number(check.value));
  memPreviewOverviewDeletion(memOverviewSection, rows);
});

function memPreviewOverviewDeletion(section, rows) {
  if (operationActive || !section || !rows.length || !memView || memView.system.protected) return;
  const limit = {channels: 1000, talkgroups: 500, sites: 256}[section];
  if (rows.length > limit) {
    showStatus(memStatus, `Select up to ${limit.toLocaleString()} ${section} per deletion.`, true);
    return;
  }
  memCloseEditor();
  memRequestPreview({action: `delete-${section}`, selection: memSelection("system"), values: {rows}});
}

function memRowChecks() {
  return Array.from(memRows.querySelectorAll("input[type=checkbox]"));
}

function memUpdateRowSelection() {
  const checks = memRowChecks();
  const count = checks.filter(check => check.checked).length;
  memSelectAll.checked = checks.length > 0 && count === checks.length;
  memSelectAll.indeterminate = count > 0 && count < checks.length;
  memDeleteSelected.disabled = count === 0;
  memCopyButton.disabled = count === 0;
  memCopyButton.textContent = count ? `Copy selected entries (${count})` : "Copy selected entries";
  memDeleteSelected.textContent = count ? `Preview deletion (${count} selected)` : "Preview selected deletions";
}

memSelectAll.addEventListener("change", () => {
  for (const check of memRowChecks()) check.checked = memSelectAll.checked;
  memUpdateRowSelection();
  memClearPreview();
});

memRows.addEventListener("change", event => {
  if (event.target.type !== "checkbox") return;
  memUpdateRowSelection();
  memClearPreview();
});

memDeleteSelected.addEventListener("click", () => {
  if (operationActive) return;
  const rows = memRowChecks().filter(check => check.checked).map(check => Number(check.value));
  if (memSection.value === "channels") {
    memPreviewOverviewDeletion("channels", rows);
    return;
  }
  const selection = memSelection();
  if (rows.length === 1) memDelete({...selection, row: rows[0]});
  if (rows.length < 2) return;
  memCloseEditor();
  memRequestPreview({action: "delete-frequencies", selection, values: {rows}});
});

function memOpenBulkCopy(section) {
  if (operationActive) return;
  memCloseEditor();
  const sites = section === "sites";
  const plural = sites ? "sites" : "talkgroup groups";
  const singular = sites ? "site" : "group";
  const source = memSelection("system");
  const choices = memKnownSystems.filter(system =>
    system.index !== source.system && system.type === memView.system.type && !system.protected);
  if (!sites && !choices.length) {
    showStatus(memStatus, `Create or load another system of the same type to copy ${plural} into.`, true);
    return;
  }
  run(memStatus, `Reading source ${plural}…`, async () => {
    const {containers} = await (await request("memory", {selection: {...source, section}})).json();
    if (!containers.length) {
      showStatus(memStatus, `This system has no ${plural}.`);
      return;
    }
    memCopySection = section;
    element("mem-copy-groups-title").textContent = `Copy ${plural}`;
    element("mem-copy-groups-table").setAttribute("aria-label", `Source ${plural}`);
    element("mem-copy-groups-source-heading").textContent = `Source ${singular}`;
    element("mem-copy-groups-preview").textContent = `Preview ${singular} copy`;
    memOptions(memCopyGroupsSystem, "Choose destination system",
      [...(sites ? [new Option("Create a new system", "new")] : []),
        ...choices.map(system => new Option(memSystemLabel(system), system.index))]);
    memCopyNewSystem.value = "";
    memCopySiteKey.value = "";
    memSyncNewCopySystem();
    const rows = document.createDocumentFragment();
    for (const group of containers) {
      const row = document.createElement("tr");
      const check = document.createElement("input");
      check.type = "checkbox";
      check.value = group.index;
      check.setAttribute("aria-label", `Select ${group.name} (${singular} ${group.index})`);
      row.insertCell().append(check);
      row.insertCell().textContent = group.name;
      row.insertCell().textContent = group.index;
      rows.append(row);
    }
    memCopyGroupsRows.replaceChildren(rows);
    memCopyGroupsAll.checked = memCopyGroupsAll.indeterminate = false;
    memCopyGroups.hidden = false;
    memCopyGroupsSystem.focus();
    showStatus(memStatus, `Select the ${plural} to copy.`);
  });
}

element("mem-copy-groups-button").addEventListener("click", () => memOpenBulkCopy("talkgroups"));
element("mem-copy-sites-button").addEventListener("click", () => memOpenBulkCopy("sites"));

function memCopyGroupChecks() {
  return Array.from(memCopyGroupsRows.querySelectorAll('input[type="checkbox"]'));
}

memCopyGroupsAll.addEventListener("change", () => {
  for (const check of memCopyGroupChecks()) check.checked = memCopyGroupsAll.checked;
  memClearPreview();
});
memCopyGroupsRows.addEventListener("change", () => {
  const checks = memCopyGroupChecks();
  const count = checks.filter(check => check.checked).length;
  memCopyGroupsAll.checked = count === checks.length;
  memCopyGroupsAll.indeterminate = count > 0 && count < checks.length;
  memClearPreview();
});
memCopyGroupsSystem.addEventListener("change", () => {
  memSyncNewCopySystem();
  memClearPreview();
});
memCopyNewSystem.addEventListener("input", memClearPreview);
memCopySiteKey.addEventListener("change", memClearPreview);
element("mem-copy-groups-cancel").addEventListener("click", memCloseEditor);

memCopyGroups.addEventListener("submit", event => {
  event.preventDefault();
  if (operationActive) return;
  const keys = memCopyGroupChecks().filter(check => check.checked).map(check => Number(check.value));
  const section = memCopySection === "sites" ? "sites" : "groups";
  if (!keys.length) {
    showStatus(memStatus, `Select at least one ${section === "sites" ? "site" : "talkgroup group"} to copy.`, true);
    return;
  }
  const destination = memCopyGroupsSystem.value === "new"
    ? {new_system: memCopyNewSystem.value.trim(),
      ...(memCopySiteKey.value ? {site_quick_key: memCopySiteKey.value} : {})}
    : {system: Number(memCopyGroupsSystem.value)};
  memRequestPreview({action: `copy-${section}`, selection: memSelection("system"),
    values: {...destination, [section]: keys}});
});

function memSyncCopyGroup() {
  const create = memCopyGroup.value === "new";
  memCopyNewGroup.disabled = element("mem-copy-new-group-field").hidden = !create;
}

memCopyButton.addEventListener("click", () => {
  if (operationActive) return;
  memCloseEditor();
  const {type} = memView.system;
  const choices = memKnownSystems.filter(system => system.type === type && !system.protected);
  memOptions(memCopySystem, "Choose destination system", choices.map(system => new Option(memSystemLabel(system), system.index)));
  memOptions(memCopyGroup, "Choose destination group", []);
  memCopyNewGroup.value = "";
  memSyncCopyGroup();
  memCopy.hidden = false;
  memCopySystem.focus();
});

memCopySystem.addEventListener("change", () => {
  if (operationActive) return;
  memClearPreview();
  memOptions(memCopyGroup, "Choose destination group", []);
  memSyncCopyGroup();
  const system = Number(memCopySystem.value);
  if (!system) return;
  const source = memSelection();
  run(memStatus, "Reading destination groups…", async () => {
    const {containers} = await (await request("memory", {selection: {system, section: source.section}})).json();
    if (system !== Number(memCopySystem.value)) return;
    const choices = containers.filter(group => system !== source.system || group.index !== source.container);
    const groups = choices.map(group => new Option(memContainerLabel(group), group.index));
    const canCreate = source.section === "talkgroups" && containers.length < 20;
    if (canCreate) groups.push(new Option("Create a new group", "new"));
    memOptions(memCopyGroup, groups.length ? "Choose destination group" : "No other groups", groups);
    if (canCreate && !choices.length) memCopyGroup.value = "new";
    memSyncCopyGroup();
    showStatus(memStatus, groups.length ? "" : "Choose another system with a saved group.");
  });
});
memCopyGroup.addEventListener("change", () => {
  memClearPreview();
  memSyncCopyGroup();
});
memCopyNewGroup.addEventListener("input", memClearPreview);
element("mem-copy-cancel").addEventListener("click", memCloseEditor);

memCopy.addEventListener("submit", event => {
  event.preventDefault();
  if (operationActive) return;
  const rows = memRowChecks().filter(check => check.checked).map(check => Number(check.value));
  if (!rows.length) {
    showStatus(memStatus, "Select at least one entry to copy.", true);
    return;
  }
  const destination = memCopyGroup.value === "new"
    ? {new_group: memCopyNewGroup.value.trim()}
    : {group: Number(memCopyGroup.value)};
  memRequestPreview({action: "copy-rows", selection: memSelection(),
    values: {rows, system: Number(memCopySystem.value), ...destination}});
});

function memAddRowLabel(kind) {
  if (kind === "channel") return "Add channel";
  if (kind.endsWith("talkgroup")) return "Add talkgroup";
  return "Add site frequency";
}

function memRenderRows() {
  const rows = document.createDocumentFragment();
  const {container, system} = memView;
  const canDeleteFrequencies = !system.protected && container.kind.endsWith("frequency");
  const canCopy = !system.protected && ["channels", "talkgroups"].includes(memSection.value);
  const selectable = canDeleteFrequencies || canCopy;
  element("mem-band-plan").hidden = !container.band_plan || system.protected;
  element("mem-select-heading").hidden = !selectable || !container.rows.length;
  memDeleteSelected.hidden = system.protected || !(canDeleteFrequencies || container.kind === "channel") || !container.rows.length;
  memCopyButton.hidden = !canCopy || !container.rows.length;
  for (const item of container.rows) {
    const row = document.createElement("tr");
    if (selectable) {
      const check = document.createElement("input");
      check.type = "checkbox";
      check.value = item.index;
      check.setAttribute("aria-label", `Select ${item.name || (item.mhz ? `${item.mhz} MHz` : "entry")} (index ${item.index})`);
      row.insertCell().append(check);
    }
    row.insertCell().textContent = item.name || (item.mhz ? "Site frequency" : "Unnamed entry");
    row.insertCell().textContent = memRowDetails(item);
    row.insertCell().textContent = item.index;
    const action = row.insertCell();
    if (!system.protected) {
      if (container.kind !== "scat_frequency" || item.volume_offset != null) action.append(memButton("Edit", () => memEditRow(item)));
      action.append(memButton("Delete…", () => memDelete({...memSelection(), row: item.index}), true));
    }
    rows.append(row);
  }
  memRows.replaceChildren(rows);
  memUpdateRowSelection();
  element("mem-add-row").textContent = memAddRowLabel(container.kind);
  element("mem-add-row").hidden = container.kind === "scat_frequency";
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

function memSyncChannelAudio(container) {
  const audio = container.querySelector('[name="audio"]');
  for (const wrap of container.querySelectorAll("[data-channel-option]")) {
    const control = wrap.querySelector("input, select");
    wrap.hidden = control.disabled = wrap.dataset.channelOption !== audio.value;
  }
  const tone = container.querySelector('[name="analog_tone"]');
  const lockout = container.querySelector('[name="tone_lockout"]');
  if (tone && lockout && audio.value === "analog") {
    lockout.disabled = !memUsesSpecificTone(tone.value);
    if (lockout.disabled) lockout.checked = false;
  }
}

function memUsesSpecificTone(value) {
  return value.startsWith("CTCSS ") || value.startsWith("DCS ");
}

function memFillToneOptions(field, value = "", editing = false) {
  field.replaceChildren(element("mem-analog-tone-options").content.cloneNode(true));
  if (editing) field.options[0].textContent = "Keep current setting";
  field.value = value;
  if (field.selectedIndex < 0) field.selectedIndex = 0;
}

const memAlertColors = ["OFF", "RED", "BLUE", "MAGENTA", "GREEN", "CYAN", "YELLOW", "WHITE"];
const memAlertFields = ["alert_tone", "alert_level", "alert_color", "alert_pattern", "volume_offset"];

function memAlertColorChoices() {
  return element("scanner-model").textContent === "Uniden BCD996P2" ? memAlertColors : memAlertColors.slice(0, 2);
}

function memAlertValues(item) {
  return Object.fromEntries(memAlertFields.map(key => [key, item?.[key] ?? ""]));
}

function memControl(key, value) {
  const wrap = document.createElement("div");
  const label = document.createElement("label");
  if (["analog_tone", "tone_lockout"].includes(key)) wrap.dataset.channelOption = "analog";
  if (key === "digital_code") wrap.dataset.channelOption = "digital";
  label.textContent = memFieldNames[key];
  label.htmlFor = `mem-field-${key}`;
  const maximum = memDraft?.selection.container && memDraft.selection.section !== "sites" ? 9 : 99;
  const siteSettings = memDraft?.action === "save-details" && memDraft.selection.section === "sites";
  const ltrId = key === "id" && memView.system.type === "LTR";
  const numberChoices = (count, start = 0) => Array.from({length: count}, (_, i) => String(i + start));
  const modes = {modulation: siteSettings ? ["AUTO", "FM", "NFM"] : ["AUTO", "AM", "FM", "NFM", "WFM", "FMB"], audio: ["all", "analog", "digital"],
    id_mode: ["ID Scan", "ID Search"], motorola_band: ["STD", "SPL", "CUSTOM"], edacs_type: ["WIDE", "NARROW"],
    delay_seconds: ["-10", "-5", "-2", "0", "1", "2", "5", "10", "30"],
    digital_wait_ms: Array.from({length: 11}, (_, i) => String(i * 100)),
    system_recording: ["0", "1", "2"], end_code: ["0", "1", "2"],
    edacs_id_format: ["0", "1"], trunk_id_format: ["0", "1"],
    emergency_tone: numberChoices(10), emergency_level: [...numberChoices(16), "255"],
    emergency_color: memAlertColors, emergency_pattern: ["0", "1", "2"], fleet_map: numberChoices(17),
    tdma_slot: ["ANY", "1", "2"], color: ["SRCH", ...numberChoices(16)], dmr_color: ["SRCH", ...Array.from({length: 16}, (_, i) =>
      (0x1000 + i).toString(16).toUpperCase())]};
  const labels = {none: "None", STD: "Standard", SPL: "Splinter", CUSTOM: "Custom", WIDE: "Wide", NARROW: "Narrow", SRCH: "Search"};
  if (key === "quick_key") modes.quick_key = ["none", ...Array.from({length: maximum + 1}, (_, i) => String(i))];
  if (key === "startup_key") modes.startup_key = ["none", ...Array.from({length: 10}, (_, i) => String(i))];
  if (key === "alert_tone") modes.alert_tone = ["", ...Array.from({length: 10}, (_, i) => String(i))];
  if (key === "alert_level") modes.alert_level = ["", ...Array.from({length: 16}, (_, i) => String(i))];
  if (key === "alert_color") modes.alert_color = ["", ...new Set([...memAlertColorChoices(), ...(value ? [value] : [])])];
  if (key === "alert_pattern") modes.alert_pattern = ["", "0", "1", "2"];
  const choices = modes[key];
  const field = document.createElement(choices || key === "analog_tone" ? "select" : "input");
  field.id = label.htmlFor;
  field.name = key;
  if (key === "analog_tone") {
    memFillToneOptions(field, value, memDraft?.selection.row != null);
  } else if (choices) {
    const alertLabels = {alert_tone: {"0": "Off"}, alert_level: {"0": "Auto"},
      alert_pattern: {"0": "On", "1": "Slow blink", "2": "Fast blink"},
      system_recording: {"0": "Off", "1": "Marked channels", "2": "All channels"},
      end_code: {"0": "Ignore", "1": "Analog", "2": "Analog and digital"},
      edacs_id_format: {"0": "Decimal", "1": "AFS"}, trunk_id_format: {"0": "Decimal", "1": "Hex"},
      emergency_tone: {"0": "Off"}, emergency_level: {"0": "Auto", "255": "Off"},
      emergency_pattern: {"0": "On", "1": "Slow blink", "2": "Fast blink"},
      tdma_slot: {ANY: "Any", "1": "Slot 1", "2": "Slot 2"},
      fleet_map: Object.fromEntries(numberChoices(17).map((value, i) => [value, i === 16 ? "Custom" : `Preset ${i + 1}`])),
      dmr_color: Object.fromEntries(modes.dmr_color.slice(1).map((choice, i) => [choice, String(i)]))};
    for (const choice of choices) field.append(new Option(
      alertLabels[key]?.[choice] ?? labels[choice] ?? (choice || "Scanner default"), choice));
    field.value = choices.includes(String(value)) ? String(value) : choices[0];
  } else if (typeof value === "boolean") {
    field.type = "checkbox";
    field.checked = value;
  } else {
    const idLimit = {EDC: 2047, TRBO: 16777215, DMR: 16777215}[memView.system.type] ?? 65535;
    const lcnLimit = {ltr_frequency: [1, 20, 1], dmr_frequency: [0, 4094, 1]}[memView.container?.kind] ?? [1, 30, 1];
    const limits = {id: ltrId ? null : [1, idLimit, 1], hold_seconds: [0, 255, 1], range: [0.5, 125, 0.5],
      offset: [-1023, 1023, 1], volume_offset: [-3, 3, 1], lcn: lcnLimit};
    field.type = limits[key] ? "number" : "text";
    if (limits[key]) [field.min, field.max, field.step] = limits[key];
    if ((key.endsWith("_mhz") || ["mhz", "latitude", "longitude", "spacing_khz"].includes(key))) field.inputMode = "decimal";
    if (key === "name") field.maxLength = 16;
    if (key === "p25_nac") field.maxLength = 6;
    if (key === "custom_fleet_map") field.maxLength = 8;
    if (ltrId) field.placeholder = "e.g. 0-01-101";
    const placeholders = {digital_code: "Search, NAC 293, CC 7", number_tag: "None"};
    if (placeholders[key]) field.placeholder = placeholders[key];
    if (key === "number_tag") {
      field.inputMode = "numeric";
      field.maxLength = 3;
    }
    field.value = key === "number_tag" && value === "none" ? "" : value ?? "";
    field.required = value !== null && !placeholders[key] && !(key === "volume_offset" && memView.container?.kind !== "scat_frequency");
  }
  wrap.append(label, field);
  return wrap;
}

function memOpenEditor(operation, title, values) {
  memCloseEditor();
  memDraft = operation;
  memInitialDetails = ["save-details", "edit-system"].includes(operation.action) ? values : null;
  element("mem-editor-title").textContent = title;
  memFields.replaceChildren(...Object.entries(values).map(([key, value]) => memControl(key, value)));
  if (memFields.querySelector("[data-channel-option]")) {
    for (const field of memFields.querySelectorAll('[name="audio"], [name="analog_tone"]')) {
      field.addEventListener("change", () => memSyncChannelAudio(memFields));
    }
    memSyncChannelAudio(memFields);
  }
  element("mem-key-via-menu").hidden = operation.action !== "save-details"
    || operation.selection.section !== "sites" || !Object.hasOwn(values, "quick_key");
  element("mem-site-editor-help").hidden = operation.action !== "save-details" || operation.selection.section !== "sites";
  memEditor.hidden = false;
  if (memInitialDetails && Object.hasOwn(values, "quick_key")) {
    element("mem-field-quick_key").addEventListener("change", () => {
      memClearPreview();
      memUpdateKeyOptions();
    });
    memShowKeyUsage("mem-single-key-usage");
  }
  memFields.querySelector("input:not(:disabled), select:not(:disabled)")?.focus();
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
      audio: item?.audio ?? "all", locked: item?.locked ?? false, priority: item?.priority ?? false,
      attenuation: item?.attenuation ?? false, number_tag: item?.number_tag ?? "none",
      analog_tone: item?.analog_tone ?? "", tone_lockout: item?.tone_lockout ?? false,
      digital_code: item?.digital_code ?? "", ...memAlertValues(item)};
  } else if (kind.endsWith("talkgroup")) {
    values = {name: item?.name ?? "", id: item?.id ?? "", locked: item?.locked ?? false,
      priority: item?.priority ?? false, number_tag: item?.number_tag ?? "none", ...memAlertValues(item)};
    if (memView.system.type === "MOT") values.audio = item?.audio ?? "all";
  } else {
    values = {mhz: item?.mhz ?? "", locked: item?.locked ?? false};
    if (["edacs_frequency", "ltr_frequency", "dmr_frequency"].includes(kind)) values.lcn = item?.lcn ?? "";
    if (kind === "dmr_frequency") values.color = item?.color ?? "SRCH";
    if (kind === "scat_frequency") values.volume_offset = item.volume_offset;
  }
  for (const key of ["recording", "tdma_slot", "number_tag"]) {
    if (item && Object.hasOwn(item, key)) values[key] = item[key];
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

async function memEditDetails(level) {
  if (operationActive) return;
  const systemLevel = level !== "container";
  const selection = memSelection(systemLevel ? "system" : "container");
  let current = systemLevel ? memView.system : memView.container;
  if (systemLevel && !current.details) {
    await run(memStatus, "Reading current system settings…", async () => {
      const {system} = await (await request("memory", {selection})).json();
      memView.system = current = system;
      showStatus(memStatus, "Review the system settings below.");
    });
  }
  if (systemLevel && !current.details) return;
  const values = systemLevel ? {name: current.name.trim(), ...current.details, ...current.trunk_details} : current.details;
  const action = systemLevel ? "edit-system" : "save-details";
  if (values && Object.keys(values).length) {
    memOpenEditor({action, selection}, `Edit settings for ${current.name}`, values);
  }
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
  for (const field of memFields.querySelectorAll("input:not(:disabled), select:not(:disabled)")) {
    if (["analog_tone", "digital_code", ...memAlertFields].includes(field.name) && !field.value.trim()) continue;
    if (field.name === "tone_lockout" && !field.checked && !memFields.querySelector('[name="analog_tone"]')?.value.trim()) continue;
    if (memInitialDetails?.[field.name] === null && !field.value.trim()) continue;
    const value = field.name === "color" && field.value !== "SRCH" ? Number(field.value) :
      field.name === "number_tag" && !field.value.trim() && memInitialDetails ? "none" :
      field.type === "checkbox" ? field.checked :
      field.type === "number" && (field.name !== "volume_offset" || memView.container?.kind === "scat_frequency")
        ? field.valueAsNumber : field.value.trim();
    if (memInitialDetails?.[field.name] !== value) values[field.name] = value;
  }
  if (values.analog_tone === "Off" || values.analog_tone === "Search") values.tone_lockout = false;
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
    const overview = ["delete-channels", "delete-sites", "delete-talkgroups"].includes(plan.action);
    const section = plan.action.removeprefix("delete-");
    const systems = plan.action === "delete-systems";
    const batch = overview || systems || plan.action === "delete-frequencies";
    const deletion = batch || plan.action === "delete";
    memDeleteList.replaceChildren();
    memDeleteList.hidden = !batch;
    if (batch) {
      element("mem-summary").textContent = systems
        ? `Permanently delete ${plan.rows.length} saved system(s) and their contents.`
        : overview
        ? `Delete ${plan.rows.length} ${section} from “${plan.title}” (system index ${plan.system_index}).` +
          (section === "sites" ? " This also deletes the selected sites’ frequencies." : "")
        : `Delete ${plan.rows.length} frequencies from “${plan.title}” (site index ${plan.index}) in ${plan.system}. This cannot be undone in the app.`;
      for (const row of plan.rows) {
        const item = document.createElement("li");
        const frequency = row.mhz ? `${row.mhz} MHz · ` : "";
        const entry = [row.title ?? row.name, row.group, frequency ? `${row.mhz} MHz` : "",
          row.id ? `ID ${row.id}` : "", `index ${row.index}`];
        if (systems) entry.push(`${row.descendants} contained entries`);
        if (section === "sites") entry.push(`${row.frequencies} frequencies`);
        item.textContent = entry.filter(Boolean).join(" · ");
        memDeleteList.append(item);
      }
    } else if (deletion) {
      element("mem-summary").textContent =
        `Delete ${plan.kind} “${plan.title}” (index ${plan.index}) from ${plan.system} (system index ${plan.system_index}). ` +
        (plan.descendants ? `This also deletes ${plan.descendants} contained entries. ` : "") +
        "This action cannot be undone in the app.";
    } else if (plan.action === "copy-sites") {
      const skipped = plan.sites.length - plan.copies;
      element("mem-summary").textContent = plan.new_system
        ? `Create “${plan.title}” in ID Search mode and copy ${plan.copies} site(s).`
        : `Copy ${plan.copies} site(s) to ${plan.title}. ${skipped} skipped by name.`;
      for (const site of plan.sites) {
        const label = `${site.title} · index ${site.source}`;
        if (site.skipped) {
          appendRow(rows, [label, "A site with this name already exists", "Skip"]);
          continue;
        }
        const settings = Object.entries(site.settings).map(([key, value]) =>
          `${memFieldNames[key]} ${memValue(value)}`);
        if (site.band_plan) settings.push("Stored band plan");
        const frequencies = site.frequencies.length ? site.frequencies.map(mhz => `${mhz} MHz`).join(", ") : "No frequencies";
        appendRow(rows, [label, `${frequencies}. ${settings.join(" · ")}`, "Copy site"]);
      }
    } else if (plan.action === "copy-groups") {
      element("mem-summary").textContent = `Copy to ${plan.title}. Create ${plan.new_groups} groups and copy ${plan.copies} talkgroups.`;
      for (const group of plan.groups) {
        const destination = group.group === null ? "Create group" : `Existing group ${group.group}`;
        appendRow(rows, [`${group.title} · index ${group.source}`, destination,
          `${group.copies} to copy · ${group.skipped} duplicates skipped`]);
      }
    } else if (plan.action === "copy-rows") {
      const count = plan.rows.filter(row => !row.duplicate).length;
      const skipped = plan.rows.length - count;
      const destination = plan.group === null
        ? `Create “${plan.title}” in ${plan.system} and copy ${count} ${plan.unit} into it.`
        : `Copy ${count} ${plan.unit} to ${plan.system} · ${plan.title} (group index ${plan.group}).`;
      element("mem-summary").textContent = destination + (skipped ? ` ${skipped} skipped as duplicates.` : "");
      for (const row of plan.rows) {
        appendRow(rows, [`${row.name} · index ${row.index}`,
          plan.unit === "channels" ? `${row.detail} MHz` : `ID ${row.detail}`, row.duplicate ? "Skip duplicate" : "Copy"]);
      }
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
        : ["save-details", "edit-system"].includes(plan.action)
        ? `Edit settings for ${plan.title} · index ${plan.index}.`
        : `${plan.index == null ? "Add to" : `Edit index ${plan.index} in`} ${plan.container} · ${plan.system}.`;
      for (const [key, value] of Object.entries(plan.after)) {
        if (plan.before?.[key] !== value) appendRow(rows, [memFieldNames[key], memValue(plan.before?.[key]), memValue(value)]);
      }
    }
    element("mem-changes").replaceChildren(rows);
    element("mem-changes-wrap").hidden = deletion;
    memApply.textContent = deletion ? "Delete from scanner" : plan.action === "copy-rows"
      ? (plan.group === null ? "Create group and copy" : "Copy to group")
      : plan.action === "copy-groups" ? "Copy groups to scanner"
      : plan.action === "copy-sites" ? "Copy sites to scanner" : "Save to scanner";
    memApply.hidden = (plan.action === "copy-rows" && plan.rows.every(row => row.duplicate))
      || (plan.action === "copy-groups" && !plan.copies && !plan.new_groups)
      || (plan.action === "copy-sites" && !plan.copies);
    memApply.className = deletion ? "danger" : "primary";
    memPending = {operation, plan};
    memPreview.hidden = false;
    showStatus(memStatus, "Review the change below.");
    if (overview || systems) memPreview.scrollIntoView({block: "start"});
  });
}

async function memReloadAfterOverviewDeletion() {
  memCloseEditor();
  memSection.value = "";
  memOptions(memContainer, "Choose site or group", []);
  memContainer.disabled = true;
  memBulkKeyButton.hidden = true;
  element("mem-container-actions").hidden = true;
  element("mem-table-wrap").hidden = true;
  if (!memOverviewPanel.hidden) await memRefreshOverview(memView.system);
}

memApply.addEventListener("click", async () => {
  if (operationActive || !memPending) return;
  const payload = memPending;
  const plan = payload.plan;
  if (plan.action === "delete" &&
      !window.confirm(`Permanently delete ${plan.kind} “${plan.title}” (index ${plan.index})?`)) return;
  const overview = ["delete-channels", "delete-sites", "delete-talkgroups"].includes(plan.action);
  const section = plan.action.removeprefix("delete-");
  const systems = plan.action === "delete-systems";
  if (systems && !window.confirm(`Permanently delete ${plan.rows.length} selected system(s) and their contents?`)) return;
  const batch = overview || plan.action === "delete-frequencies";
  if (batch && !window.confirm(`Permanently delete ${plan.rows.length} ${section} from “${plan.title}”?`)) return;
  await run(memStatus, "Applying the confirmed change…", async () => {
    const siteKeys = plan.action === "save-site-keys";
    if (batch || systems || siteKeys || ["copy-rows", "copy-groups", "copy-sites"].includes(plan.action)) memClearPreview();
    try {
      const response = await request("memory-save", payload);
      if (systems) {
        const {deleted} = await response.json();
        memWrap();
        memView = null;
        const {systems: saved} = await (await request("memory")).json();
        memSetSystems(saved);
        if (saved.length) memRenderSystemList();
        showStatus(memStatus, `Deleted and verified ${deleted} system(s).`);
        return;
      }
      if (plan.action === "copy-sites") {
        const result = await response.json();
        memCloseEditor();
        showStatus(memStatus, `Copied and verified ${result.copied} site(s) in ${result.title}.` +
          (result.created ? " Select Read saved systems to find the new system." : ""));
        return;
      }
      if (plan.action === "copy-groups") {
        const result = await response.json();
        memCloseEditor();
        showStatus(memStatus, `Copied and verified ${result.copied} talkgroups in ${result.title}. Created ${result.created} groups.`);
        return;
      }
      if (plan.action === "copy-rows") {
        const result = await response.json();
        memCloseEditor();
        for (const check of memRowChecks()) check.checked = false;
        memUpdateRowSelection();
        showStatus(memStatus, `Copied and verified ${result.copied} ${plan.unit} in ${result.title}.`);
        return;
      }
    } catch (error) {
      if (systems) {
        memWrap();
        memView = null;
        memSetSystems([]);
        throw new Error(`${error.message} Use Read saved systems to refresh the list.`);
      }
      if (siteKeys) {
        memCloseEditor();
        memBulkKeyButton.hidden = true;
        element("mem-container-actions").hidden = true;
        element("mem-table-wrap").hidden = true;
        memContainer.value = "";
        memSection.value = "";
        throw new Error(`${error.message} Choose Sites again to reload the current assignments.`);
      }
      if (overview) {
        await memReloadAfterOverviewDeletion();
        throw error;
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
    const message = batch ? `Deleted ${plan.rows.length} ${section}. Readback verified.` :
      plan.action === "delete" ? "Deletion verified on the scanner." : "Change verified on the scanner.";
    if (overview) {
      await memReloadAfterOverviewDeletion();
      showStatus(memStatus, message);
      return;
    }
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
      if (!memOverviewPanel.hidden) await memRefreshOverview(memView.system);
      showStatus(memStatus, `Saved and verified ${plan.changes.length} site quick keys.`);
      return;
    }
    if (["save-details", "edit-system"].includes(plan.action) && !selection.container) {
      const {system} = await (await request("memory", {selection})).json();
      memView.system = system;
      memKnownSystems = memKnownSystems.map(item => item.index === system.index ? system : item);
      memSystem.selectedOptions[0].textContent = memSystemLabel(system);
      element("mem-trunk-unavailable").hidden = !system.trunk_unavailable;
    } else if (!selection.container) {
      const {systems} = await (await request("memory")).json();
      memSetSystems(systems);
      element("mem-system-actions").hidden = true;
      memSystemInfo.hidden = true;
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
    if (!memOverviewPanel.hidden && selection.container) await memRefreshOverview(memView.system);
    showStatus(memStatus, message);
  });
  memUpdateOverviewSelection();
  memUpdateRowSelection();
  memDeleteSystems.disabled = !memSelectedSystemIds().length;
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
const memCreateReferenceSites = new WeakMap();
const memCreateFrequencyFormats = {
  EDC: ["Frequency in MHz and LCN (1–30), one pair per line", "851.0125, 1"],
  LTR: ["Frequency in MHz and LCN (1–20), one pair per line", "461.0125, 1"],
  TRBO: ["Frequency in MHz, LCN (0–4094), color code (0–15 or Search), one row per line", "461.0125, 1, Search"],
  DMR: ["Frequency in MHz and optional color code (0–15 or Search), one row per line", "461.0125, 7"],
};
let memCreateRevision = 0;
let memCreatePending = null;
const memTalkgroupLimit = 500;
const memGroupLimit = 20;
const memSiteLimit = 256;

function memClearCreatePreview() {
  memCreateRevision++;
  memCreatePending = null;
  memCreatePreview.hidden = true;
  showStatus(memCreateStatus, "");
  memUpdateDraftCapacity();
}

function memShowCapacity(element, counts, note = "") {
  const fragments = counts.flatMap(([value, limit, label], index) => {
    const count = document.createElement("span");
    const full = value >= limit;
    count.textContent = `${value} of ${limit} ${label}${full ? " (limit reached)" : ""}`;
    count.classList.toggle("at-capacity", full);
    return index ? [" · ", count] : [count];
  });
  element.replaceChildren(...fragments, note ? ` ${note}` : "");
}

function memUpdateDraftCapacity() {
  const {total, groups} = memReferenceTalkSelection([]);
  memShowCapacity(element("mem-create-talkgroup-capacity"), [
    [total, memTalkgroupLimit, "talkgroups"], [groups, memGroupLimit, "groups"],
  ]);
  memCreateForm.querySelector('[data-add-entry="talkgroup"]').disabled = total >= memTalkgroupLimit;
}

function memSyncCreateRemoveButtons(kind) {
  const list = memCreateLists[kind];
  for (const button of list.querySelectorAll("[data-remove-entry]")) {
    button.hidden = kind !== "talkgroup" && (list.children.length === 1 ||
      kind === "site" && memCreateType.value === "EDS");
  }
}

function memAddCreateEntry(kind, batch) {
  const row = element(`mem-create-${kind}-template`).content.firstElementChild.cloneNode(true);
  if (kind === "channel" || kind === "talkgroup") {
    row.querySelector("details").append(element("mem-create-alert-template").content.cloneNode(true));
    const colors = row.querySelector("[data-alert-colors]");
    row.querySelector("details").addEventListener("toggle", () => {
      for (const color of memAlertColorChoices().slice(2)) {
        if (!Array.from(colors.options).some(option => option.value === color)) colors.append(new Option(color, color));
      }
    });
  }
  if (kind === "channel") {
    memFillToneOptions(row.elements.namedItem("analog_tone"));
    for (const field of row.querySelectorAll('[name="audio"], [name="analog_tone"]')) {
      field.addEventListener("change", () => memSyncChannelAudio(row));
    }
    memSyncChannelAudio(row);
  }
  if (kind === "site") {
    const key = document.createElement("select");
    key.append(new Option("None", ""));
    const options = siteOptionFields(key);
    const keyField = bindNewKeyField(key, key.closest("label"));
    row.querySelector("details").before(keyField);
    row.querySelector("details").append(options.fields);
    memCreateSiteOptions.set(row, options);
  }
  row.querySelector("[data-remove-entry]").addEventListener("click", () => {
    row.remove();
    memSyncCreateRemoveButtons(kind);
    memClearCreatePreview();
  });
  (batch ?? memCreateLists[kind]).append(row);
  if (!batch) {
    memSyncCreateType();
    memSyncCreateRemoveButtons(kind);
  }
  return row;
}

function memTalkgroupGroup(row) {
  const fallback = memCreateForm.elements.namedItem("talkgroup_group").value.trim();
  return row.elements.namedItem("group").value.trim() || fallback;
}

function memCreatePayload(type) {
  const system = memCreateForm.elements.namedItem("system_name").value.trim();
  if (type === "conventional") {
    const fields = ["group", "name", "frequency", "modulation", "audio", "analog_tone", "tone_lockout",
      "digital_code", "number_tag", "attenuation", "priority", "locked", ...memAlertFields];
    const headers = fields.map(key => ({frequency: "frequency_mhz", audio: "audio_type"})[key] ?? key);
    const lines = Array.from(memCreateLists.channel.children, row => fields.map(key => {
      const input = row.elements.namedItem(key);
      const value = input.disabled ? "" : input.type === "checkbox" ? (input.checked ? "true" : "") : input.value.trim();
      return '"' + value.replaceAll('"', '""') + '"';
    }).join(","));
    const quickKey = memCreateForm.elements.namedItem("quick_key").value;
    return {system, quick_key: quickKey === "" ? null : Number(quickKey),
      csv: [headers.join(","), ...lines].join("\n")};
  }

  const sites = Array.from(memCreateLists.site.children).filter(row => !row.disabled).map(row => {
    const name = type === "EDS" ? system : row.elements.namedItem("name").value.trim();
    let frequencies;
    try {
      frequencies = memCreateFrequencies(type, row.elements.namedItem("frequencies").value);
    } catch (error) {
      throw new Error(`${name}. ${error.message}`);
    }
    return {name, frequencies, ...readSiteOptions(memCreateSiteOptions.get(row)),
      ...(type === "EDC" ? {edacs_type: row.elements.namedItem("edacs_type").value} : {})};
  });
  const groups = new Map();
  for (const row of type === "EDS" ? [] : memCreateLists.talkgroup.children) {
    const value = row.elements.namedItem("id").value.trim();
    if (type !== "LTR" && !/^[0-9]+$/.test(value)) throw new Error("Enter a decimal talkgroup ID.");
    const tag = row.elements.namedItem("number_tag").value;
    const audio = row.elements.namedItem("audio").value;
    const settings = {};
    for (const key of memAlertFields) {
      const value = row.elements.namedItem(key).value;
      if (value !== "") settings[key] = ["alert_color", "alert_pattern"].includes(key) ? value : Number(value);
    }
    const name = memTalkgroupGroup(row);
    const key = name.toLowerCase();
    if (!groups.has(key)) groups.set(key, {name, talkgroups: []});
    groups.get(key).talkgroups.push({name: row.elements.namedItem("name").value.trim(),
      id: type === "LTR" ? value : Number(value),
      priority: row.elements.namedItem("priority").checked, ...settings,
      ...(type === "MOT" ? {audio} : {}), ...(tag === "" ? {} : {number_tag: Number(tag)})});
  }
  const id_search = type !== "EDS" && memCreateForm.elements.namedItem("id_mode").value === "search";
  const number_tag = memCreateForm.elements.namedItem("number_tag").value;
  return {config: {type, name: system, sites, id_search,
    number_tag: number_tag === "" ? null : Number(number_tag),
    priority_id_scan: ["MOT", "P25S"].includes(type) && memCreateForm.elements.namedItem("priority_id_scan").checked,
    ...(type === "P25F" ? {p25_nac: memCreateForm.elements.namedItem("p25_nac").value.trim() || "Search"} : {}),
    groups: [...groups.values()],
  }};
}

function memCreateFrequencies(type, text) {
  if (!Object.hasOwn(memCreateFrequencyFormats, type)) {
    return text.trim().split(/[\s,;]+/).filter(Boolean).map(mhz => ({mhz}));
  }
  const dmr = type === "DMR" || type === "TRBO";
  const withLcn = type !== "DMR";
  return text.split(/\r?\n/).filter(line => line.trim()).map((line, index) => {
    const cells = line.split(",").map(value => value.trim());
    const mhz = cells[0];
    const lcn = withLcn ? cells[1] : undefined;
    const color = dmr ? cells[withLcn ? 2 : 1] : undefined;
    if (!mhz || cells.length > 1 + Number(withLcn) + Number(dmr) ||
        (withLcn && !/^[0-9]+$/.test(lcn ?? "")) ||
        (color && !/^(?:[0-9]+|search)$/i.test(color))) {
      throw new Error(`Frequency row ${index + 1}. Use ${memCreateFrequencyFormats[type][1]} as the format.`);
    }
    return {mhz, ...(withLcn ? {lcn: Number(lcn)} : {}),
      ...(dmr ? {color: !color || color.toLowerCase() === "search" ? "SRCH" : Number(color)} : {})};
  });
}

function memRenderCreatePreview(type, result) {
  const rows = document.createDocumentFragment();
  let summary;
  if (type === "conventional") {
    for (const channel of result.channels) {
      appendRow(rows, ["Channel", channel.name, `${channel.group} · ${memRowDetails(channel)}`]);
    }
    summary = `${result.system} · ${result.channels.length} channel(s) in ${result.groups} group(s)` +
      (result.quick_key == null ? "" : ` · Quick key ${result.quick_key}`);
  } else {
    const settings = [];
    if (result.type !== "EDS") settings.push(result.id_search ? "ID Search" : "ID Scan");
    if (result.priority_id_scan) settings.push("Priority ID Scan on");
    if (result.p25_nac) settings.push(`P25 NAC ${result.p25_nac === "SRCH" ? "Search" : result.p25_nac}`);
    if (result.number_tag != null) settings.push(`Number tag ${result.number_tag}`);
    if (settings.length) appendRow(rows, ["System settings", result.name, settings.join(" · ")]);
    const siteRows = [...memCreateLists.site.children].filter(row => !row.disabled);
    for (const [index, site] of result.sites.entries()) {
      const source = memCreateReferenceSites.get(siteRows[index]);
      const options = [describeSiteOptions(site)];
      if (site.edacs_type) options.push(site.edacs_type === "WIDE" ? "EDACS Wide" : "EDACS Narrow");
      appendRow(rows, ["Site settings", site.name, options.join(" · ")]);
      const reference = describeReferenceSite(source);
      if (reference) appendRow(rows, ["RadioReference details", site.name, reference]);
      for (const {mhz, serial_mhz, lcn, color} of site.frequencies) {
        const values = [Number(mhz) === Number(serial_mhz) ? `${mhz} MHz` : `${mhz} MHz → ${serial_mhz} MHz sent over USB`];
        if (lcn != null) values.push(`LCN ${lcn}`);
        if (color != null) values.push(`Color code ${color === "SRCH" ? "Search" : color}`);
        const control = referenceControlLabel(source, mhz);
        if (control) values.push(control);
        appendRow(rows, ["Site frequency", site.name, values.join(" · ")]);
      }
    }
    let talkgroups = 0;
    for (const group of result.groups) {
      talkgroups += group.talkgroups.length;
      for (const item of group.talkgroups) {
        appendRow(rows, ["Talkgroup", item.name, `${group.name} · ${memRowDetails(item)}`]);
      }
    }
    summary = `${result.name} · ${result.type_name} · ${result.sites.length} site(s)`;
    if (result.type !== "EDS") summary += ` · ${talkgroups} talkgroup(s)`;
  }
  element("mem-create-summary").textContent = summary;
  element("mem-create-preview-rows").replaceChildren(rows);
  memCreatePreview.hidden = false;
}

memCreateForm.addEventListener("input", memClearCreatePreview);
memCreateForm.addEventListener("invalid", event => {
  for (let parent = event.target.parentElement; parent && parent !== memCreateForm; parent = parent.parentElement) {
    if (parent.tagName === "DETAILS") parent.open = true;
  }
}, true);
function memSyncCreateType() {
  const type = memCreateType.value;
  const conventional = type === "conventional";
  const scat = type === "EDS";
  const conventionalFields = element("mem-create-conventional");
  const trunkFields = element("mem-create-trunk");
  conventionalFields.hidden = conventionalFields.disabled = !conventional;
  trunkFields.hidden = trunkFields.disabled = conventional;
  const group = element("mem-create-group");
  group.hidden = group.disabled = scat;
  element("mem-create-id-mode").hidden = scat;
  const priority = element("mem-create-priority-id");
  priority.querySelector("input").disabled = priority.hidden = !["P25S", "MOT"].includes(type);
  const nac = element("mem-create-nac");
  nac.querySelector("input").disabled = nac.hidden = type !== "P25F";
  element("mem-create-dmr-hint").hidden = type !== "TRBO" && type !== "DMR";
  element("mem-create-rr-channel-source").hidden = !conventional;
  element("mem-create-rr-site-source").hidden = conventional;
  element("mem-create-rr-talk-source").hidden = conventional || scat;
  element("mem-create-rr-choose").hidden = conventional || scat;
  element("mem-create-csv").hidden = !conventional;
  element("mem-create-json").hidden = type !== "P25S";
  const hint = element("mem-create-rr-site-hint");
  const format = memCreateFrequencyFormats[type];
  hint.hidden = !scat && !format;
  hint.textContent = scat ? "EDACS SCAT uses one site with one frequency." :
    format ? `Review each imported site. Fill in any missing frequency details using ${format[1]} as an example.` : "";
  memCreateForm.querySelector('[data-add-entry="site"]').hidden = scat;
  const [label, example] = memCreateFrequencyFormats[type] ??
    [type === "P25S" || type === "MOT" ? "Control and alternate frequencies (MHz)" : "Site frequencies (MHz)", "851.0125, 852.2500"];
  Array.from(memCreateLists.site.children).forEach((row, index) => {
    row.hidden = row.disabled = scat && index > 0;
    const siteName = row.querySelector("[data-new-site-name]");
    row.elements.namedItem("name").disabled = siteName.hidden = scat;
    row.querySelector("[data-frequency-label]").textContent = scat ? "SCAT frequency (MHz)" : label;
    row.elements.namedItem("frequencies").placeholder = `e.g. ${example}`;
    const edacs = row.querySelector("[data-edacs-type]");
    row.elements.namedItem("edacs_type").disabled = edacs.hidden = type !== "EDC";
  });
  for (const row of memCreateLists.talkgroup.children) {
    const id = row.elements.namedItem("id");
    id.placeholder = type === "LTR" ? "e.g. 0-01-101" : "Decimal ID";
    id.inputMode = type === "LTR" ? "text" : "numeric";
    const audio = row.querySelector("[data-motorola-audio]");
    row.elements.namedItem("audio").disabled = audio.hidden = type !== "MOT";
  }
  memSyncCreateRemoveButtons("site");
}

let memCreateTrunkDraftType = "P25S";
const memCreateTrunkDrafts = new Map();
memCreateType.addEventListener("change", () => {
  const type = memCreateType.value;
  if (type !== "conventional" && type !== memCreateTrunkDraftType) {
    const {site, talkgroup} = memCreateLists;
    memCreateTrunkDrafts.set(memCreateTrunkDraftType, {
      sites: [...site.children], talkgroups: [...talkgroup.children],
    });
    const draft = memCreateTrunkDrafts.get(type);
    site.replaceChildren(...(draft?.sites ?? []));
    talkgroup.replaceChildren(...(draft?.talkgroups ?? []));
    memCreateTrunkDraftType = type;
    if (!draft) memAddCreatePlaceholder("site");
    site.querySelectorAll("[data-new-key-field] select").forEach(populateNewKeyOptions);
  }
  memSyncCreateType();
  memClearCreatePreview();
  showStatus(memReferenceStatus, "");
});
for (const button of memCreateForm.querySelectorAll("[data-add-entry]")) {
  button.addEventListener("click", () => {
    const kind = button.dataset.addEntry;
    const {total, groups} = memReferenceTalkSelection([]);
    if (kind === "talkgroup" && total >= memTalkgroupLimit) return;
    if (kind === "site" && memCreateLists.site.children.length >= memSiteLimit) return;
    const existingGroup = kind === "talkgroup" && groups >= memGroupLimit
      ? memTalkgroupGroup(memCreateLists.talkgroup.firstElementChild) : "";
    const row = memAddCreateEntry(kind);
    if (existingGroup) row.elements.namedItem("group").value = existingGroup;
    memClearCreatePreview();
    row.querySelector("input").focus();
  });
}
function memCreatePlaceholder(kind) {
  const [row, extra] = memCreateLists[kind].children;
  return row?.dataset.placeholder === "true" && !extra ? row : null;
}

function memAddCreatePlaceholder(kind) {
  const row = memAddCreateEntry(kind);
  row.dataset.placeholder = "true";
  const markEdited = () => { delete row.dataset.placeholder; };
  row.addEventListener("input", markEdited, {once: true});
  row.addEventListener("change", markEdited, {once: true});
}

memAddCreatePlaceholder("channel");
memAddCreatePlaceholder("site");
memUpdateDraftCapacity();

const memReferenceKinds = ["channels", "sites", "talkgroups"];
const memReferenceStatus = element("mem-create-rr-status");

for (const kind of memReferenceKinds) {
  const file = element(`mem-create-rr-${kind}-file`);
  const text = element(`mem-create-rr-${kind}`);
  file.addEventListener("change", () => {
    if (file.files.length) text.value = "";
  });
  text.addEventListener("input", () => { file.value = ""; });
}

function memReferenceSource(kind) {
  const text = element(`mem-create-rr-${kind}`).value.trim();
  const file = element(`mem-create-rr-${kind}-file`).files[0];
  return text ? {text} : file ? {file} : null;
}

async function memReadReference(kind, source, type) {
  if (source.file?.size > 1500 * 1024) {
    throw new Error("Choose a smaller CSV or paste a subset of the table.");
  }
  const text = source.text ?? await source.file.text();
  const result = await request("rr-parse", {kind, text, system_type: type});
  return result.json();
}

function memReferenceChannelKey({group, name, frequency, analog_tone = "", digital_code = ""}) {
  return JSON.stringify([group.toLowerCase(), name.toLowerCase(), Number(frequency), analog_tone, digital_code]);
}

function memLoadReferenceChannels(data) {
  const rows = [...memCreateLists.channel.children];
  const placeholder = memCreatePlaceholder("channel");
  const seen = new Set();
  const groups = new Set();
  for (const row of rows) {
    if (row === placeholder) continue;
    const fields = Object.fromEntries(["group", "name", "frequency", "analog_tone", "digital_code"]
      .map(key => [key, row.elements.namedItem(key).value.trim()]));
    seen.add(memReferenceChannelKey(fields));
    groups.add(fields.group.toLowerCase());
  }
  const channels = data.channels.filter(channel => {
    const key = memReferenceChannelKey(channel);
    if (seen.has(key)) return false;
    seen.add(key);
    groups.add(channel.group.toLowerCase());
    return true;
  });
  if (rows.length - Number(!!placeholder) + channels.length > 1000 || groups.size > 20) {
    throw new Error("A conventional system supports up to 1,000 channels in 20 groups. Load a smaller selection.");
  }
  const batch = document.createDocumentFragment();
  for (const channel of channels) {
    const row = memAddCreateEntry("channel", batch);
    for (const key of ["group", "name", "frequency", "modulation", "audio", "analog_tone", "digital_code"]) {
      if (Object.hasOwn(channel, key)) row.elements.namedItem(key).value = channel[key];
    }
    memSyncChannelAudio(row);
  }
  if (channels.length) placeholder?.remove();
  memCreateLists.channel.append(batch);
  memSyncCreateRemoveButtons("channel");
  const summary = [`Added ${channels.length} channels.`];
  const duplicates = data.channels.length - channels.length;
  if (duplicates) summary.push(`Skipped ${duplicates} duplicate channels.`);
  const adjusted = channels.filter(channel => Number(channel.source_frequency) !== Number(channel.frequency)).length;
  if (adjusted) summary.push(`${adjusted} frequencies were reduced to the scanner USB format of four decimal places.`);
  if (data.skipped_count) {
    summary.push(`Skipped ${data.skipped_count} unusable rows. ${data.skipped_rows
      .map(({line, reason}) => `Row ${line}: ${reason}.`).join(" ")}`);
  }
  return summary;
}

function memReferenceFrequencies(type, site) {
  return site.frequencies.map(frequency => {
    const fields = [frequency.mhz];
    if (["EDC", "LTR", "TRBO"].includes(type)) fields.push(frequency.lcn ?? "");
    if (["DMR", "TRBO"].includes(type)) {
      fields.push(frequency.color == null || frequency.color === "SRCH" ? "Search" : frequency.color);
    }
    return fields.join(", ");
  }).join("\n");
}

function memReferenceTalkSelection(items, fit = false) {
  const talkRows = [...memCreateLists.talkgroup.children];
  const groups = new Set(talkRows.map(row => memTalkgroupGroup(row).toLowerCase()));
  const ids = new Set(talkRows.map(row => row.elements.namedItem("id").value.trim()));
  const talkgroups = [];
  let deferred = 0;
  for (const item of items) {
    const id = String(item.id);
    if (item.encrypted || ids.has(id)) continue;
    ids.add(id);
    const group = item.group_name.toLowerCase();
    if (fit && (talkRows.length + talkgroups.length >= memTalkgroupLimit ||
        groups.size >= memGroupLimit && !groups.has(group))) {
      deferred++;
      continue;
    }
    groups.add(group);
    talkgroups.push(item);
  }
  return {talkgroups, total: talkRows.length + talkgroups.length, groups: groups.size, deferred};
}

function memTalkgroupsFit({total, groups}) {
  return total <= memTalkgroupLimit && groups <= memGroupLimit;
}

function memLoadReferenceTrunk(type, siteData, talkData) {
  const siteRows = [...memCreateLists.site.children].filter(row => !row.disabled);
  const placeholder = memCreatePlaceholder("site");
  const siteNames = new Set(siteRows.map(row => row.elements.namedItem("name").value.trim().toLowerCase()));
  const sites = (siteData?.sites ?? []).filter(site => !siteNames.has(site.name.toLowerCase()));
  if (sites.length && type === "EDS" && (sites.length !== 1 || sites[0].frequencies.length !== 1 || !placeholder)) {
    throw new Error("EDACS SCAT uses one site and one frequency. Paste only that site and frequency into an empty site editor.");
  }
  if (siteRows.length - Number(!!placeholder) + sites.length > memSiteLimit) {
    throw new Error("A trunked system supports up to 256 sites. Load a smaller selection.");
  }
  const selection = memReferenceTalkSelection(talkData?.talkgroups ?? []);
  if (!memTalkgroupsFit(selection)) {
    throw new Error("A trunked system supports up to 500 talkgroups in 20 groups.");
  }
  const {talkgroups} = selection;
  const siteBatch = document.createDocumentFragment();
  for (const site of sites) {
    const row = memAddCreateEntry("site", siteBatch);
    row.elements.namedItem("name").value = site.name;
    row.elements.namedItem("frequencies").value = memReferenceFrequencies(type, site);
    populateSiteOptions(memCreateSiteOptions.get(row), site.options);
    if (type === "EDC" && site.edacs_type) row.elements.namedItem("edacs_type").value = site.edacs_type;
    memCreateReferenceSites.set(row, site);
    const reference = describeReferenceSite(site);
    if (reference) {
      const source = document.createElement("small");
      source.textContent = reference;
      row.querySelector("details").before(source);
    }
  }
  const talkBatch = document.createDocumentFragment();
  for (const item of talkgroups) {
    const row = memAddCreateEntry("talkgroup", talkBatch);
    row.elements.namedItem("id").value = String(item.id);
    row.elements.namedItem("name").value = item.name;
    row.elements.namedItem("group").value = item.group_name;
    if (type === "MOT") {
      row.elements.namedItem("audio").value = {A: "analog", D: "digital"}[item.mode] ?? "all";
    }
  }
  if (sites.length) placeholder?.remove();
  memCreateLists.site.append(siteBatch);
  memCreateLists.talkgroup.append(talkBatch);
  memSyncCreateType();
  const summary = [`Added ${sites.length} sites and ${talkgroups.length} talkgroups.`];
  const skippedSites = (siteData?.sites.length ?? 0) - sites.length;
  const skippedTalks = (talkData?.talkgroups.length ?? 0) - talkgroups.length;
  const locations = sites.filter(site => site.options?.location).length;
  if (locations) summary.push(`Loaded GPS coordinates and range for ${locations} site(s).`);
  if (siteData?.warning_count) summary.push(referenceSiteWarnings(siteData));
  if (skippedSites) summary.push(`Skipped ${skippedSites} sites with matching names.`);
  if (skippedTalks) summary.push(`Skipped ${skippedTalks} encrypted or duplicate talkgroups.`);
  if (talkData?.skipped_rows.length) summary.push(`Check talkgroup rows ${talkData.skipped_rows.join(", ")} for invalid IDs.`);
  if (["EDC", "LTR", "TRBO"].includes(type) && sites.some(site => site.frequencies.some(entry => entry.lcn == null))) {
    summary.push("Enter the missing LCNs in the site editor before previewing.");
  }
  return summary;
}

const memReferenceCategories = element("mem-create-rr-categories");
const memReferenceCategoryList = element("mem-create-rr-category-list");
const memReferenceCategoryCount = element("mem-create-rr-category-count");
const memReferenceCategoryApply = element("mem-create-rr-apply-categories");
const memReferenceMergeGroup = element("mem-create-rr-merge-group");
const memReferenceSitePicker = element("mem-create-rr-sites-picker");
const memReferenceSiteList = element("mem-create-rr-site-choices");
const memReferenceNext = element("mem-create-rr-next");
let memPendingReference = null;
let memReferenceDraftSource = null;
let memReferenceNextData = null;

function clearMemReferenceCategories() {
  memPendingReference = null;
  memReferenceCategories.hidden = true;
  memReferenceCategoryList.replaceChildren();
  memReferenceSiteList.replaceChildren();
  memReferenceMergeGroup.value = "";
  memReferenceCategoryApply.disabled = true;
}

function chosenReferenceTalkgroups() {
  const categories = new Set([...memReferenceCategoryList.querySelectorAll("input:checked")]
    .map(input => input.value));
  const groupName = memReferenceMergeGroup.value.trim();
  return (memPendingReference.talkgroups?.talkgroups ?? [])
    .filter(item => categories.has(item.category))
    .map(item => groupName ? {...item, group_name: groupName} : item);
}

function chosenReferenceSites() {
  if (!memPendingReference.sites) return null;
  return {...memPendingReference.sites, sites: [...memReferenceSiteList.querySelectorAll("input:checked")]
    .map(input => memPendingReference.sites.sites[Number(input.value)])};
}

function updateMemReferenceCategoryCount() {
  if (!memPendingReference) return;
  const selection = memReferenceTalkSelection(chosenReferenceTalkgroups(), true);
  const sites = chosenReferenceSites();
  const placeholder = memCreatePlaceholder("site");
  const existingSites = [...memCreateLists.site.children].filter(row => !row.disabled && row !== placeholder);
  const siteNames = new Set(existingSites.map(row => row.elements.namedItem("name").value.trim().toLowerCase()));
  const newSites = (sites?.sites ?? []).filter(site => !siteNames.has(site.name.toLowerCase())).length;
  const siteCount = existingSites.length + newSites;
  const groupName = memReferenceMergeGroup.value.trim();
  const invalidName = selection.talkgroups.length > 0 && groupName &&
    (!/^[ -~]{1,16}$/.test(groupName) || groupName.includes(","));
  const counts = [[selection.total, memTalkgroupLimit, "talkgroups"], [selection.groups, memGroupLimit, "groups"]];
  if (sites) counts.push([siteCount, memSiteLimit, "sites"]);
  const notes = [];
  if (selection.deferred) notes.push(`${selection.deferred} selected talkgroups will stay available for the next system.`);
  if (invalidName) notes.push("Use up to 16 letters, numbers, or printable symbols without commas.");
  if (siteCount > memSiteLimit) notes.push("Deselect sites to fit this system.");
  memShowCapacity(memReferenceCategoryCount, counts, notes.join(" "));
  memReferenceCategoryApply.disabled = invalidName || !memTalkgroupsFit(selection) ||
    siteCount > memSiteLimit || (!selection.talkgroups.length && !newSites);
}

function appendReferenceChoice(list, value, text, checked = false) {
  const label = document.createElement("label");
  const input = document.createElement("input");
  input.type = "checkbox";
  input.value = value;
  input.checked = checked;
  label.append(input, text);
  list.append(label);
}

function showMemReferenceCategories(data, type, selection, pickSites = false) {
  memPendingReference = {...data, type};
  const sites = data.sites?.sites ?? [];
  memReferenceSitePicker.hidden = !sites.length;
  memReferenceSitePicker.open = pickSites || sites.length > memSiteLimit;
  sites.forEach((site, index) => appendReferenceChoice(memReferenceSiteList, index,
    [site.name, site.reference?.county].filter(Boolean).join(" · "),
    !pickSites && index < memSiteLimit));
  const counts = new Map();
  for (const {category} of selection.talkgroups) counts.set(category, (counts.get(category) ?? 0) + 1);
  for (const [category, count] of [...counts].sort(([a], [b]) => a.localeCompare(b))) {
    appendReferenceChoice(memReferenceCategoryList, category, `${category} (${count})`, pickSites);
  }
  memReferenceCategories.hidden = false;
  updateMemReferenceCategoryCount();
  showStatus(memReferenceStatus, memTalkgroupsFit(selection) ? "" :
    "The export exceeds the scanner’s per-system limits. Choose or combine categories below.");
}

memReferenceCategoryList.addEventListener("change", updateMemReferenceCategoryCount);
memReferenceSiteList.addEventListener("change", updateMemReferenceCategoryCount);
memCreateForm.addEventListener("input", updateMemReferenceCategoryCount);
memReferenceCategoryApply.addEventListener("click", () => {
  if (operationActive || !memPendingReference) return;
  updateMemReferenceCategoryCount();
  if (memReferenceCategoryApply.disabled) return;
  try {
    const {type, talkgroups} = memPendingReference;
    const {talkgroups: selected} = memReferenceTalkSelection(chosenReferenceTalkgroups(), true);
    const summary = memLoadReferenceTrunk(type, chosenReferenceSites(),
      talkgroups ? {...talkgroups, talkgroups: selected} : null);
    if (talkgroups) memReferenceDraftSource = memPendingReference;
    clearMemReferenceCategories();
    memClearCreatePreview();
    showStatus(memReferenceStatus, summary.join(" "));
  } catch (error) {
    showStatus(memReferenceStatus, error.message, true);
  }
});
for (const id of ["mem-create-type", "mem-create-rr-sites-file", "mem-create-rr-sites",
                  "mem-create-rr-talkgroups-file", "mem-create-rr-talkgroups"]) {
  element(id).addEventListener("input", clearMemReferenceCategories);
}

function loadMemReference(chooseCategories) {
  if (operationActive) return;
  const type = memCreateType.value;
  clearMemReferenceCategories();
  const kinds = type === "conventional" ? ["channels"] : type === "EDS" ? ["sites"] : ["sites", "talkgroups"];
  const sources = kinds.map(kind => [kind, memReferenceSource(kind)]).filter(([, source]) => source);
  if (!sources.length && memReferenceDraftSource?.type === type) {
    const data = memReferenceDraftSource;
    showMemReferenceCategories(data, type, memReferenceTalkSelection(data.talkgroups.talkgroups), true);
    return;
  }
  if (chooseCategories && !sources.some(([kind]) => kind === "talkgroups")) {
    showStatus(memReferenceStatus, "Open a talkgroups CSV or paste the talkgroups table first.", true);
    return;
  }
  if (!sources.length) {
    showStatus(memReferenceStatus, "Open a CSV or paste a RadioReference table with its headers.", true);
    return;
  }
  const [siteFile, talkFile] = ["sites", "talkgroups"].map(kind =>
    sources.find(([sourceKind]) => sourceKind === kind)?.[1].file?.name.match(/^trs_(?:sites|tg)_(\d+)\.csv(?: \d+)?(?:\.xls)?$/i)?.[1]);
  if (siteFile && talkFile && siteFile !== talkFile) {
    showStatus(memReferenceStatus, "The CSV filenames identify different RadioReference systems.", true);
    return;
  }
  const revision = memCreateRevision;
  run(memReferenceStatus, "Reading RadioReference data…", async () => {
    const data = Object.fromEntries(await Promise.all(sources.map(async ([kind, source]) =>
      [kind, await memReadReference(kind, source, type)])));
    if (revision !== memCreateRevision || memCreateType.value !== type) {
      throw new Error("The form changed while the tables were loading. Load the tables again.");
    }
    const selection = memReferenceTalkSelection(data.talkgroups?.talkgroups ?? []);
    if (type !== "EDS" && ((selection.talkgroups.length && (chooseCategories || !memTalkgroupsFit(selection))) ||
        (data.sites?.sites.length ?? 0) > memSiteLimit)) {
      showMemReferenceCategories(data, type, selection);
      return;
    }
    const summary = type === "conventional" ? memLoadReferenceChannels(data.channels) :
      memLoadReferenceTrunk(type, data.sites, data.talkgroups);
    if (data.talkgroups) memReferenceDraftSource = {...data, type};
    memClearCreatePreview();
    showStatus(memReferenceStatus, summary.join(" "));
  });
}

element("mem-create-rr-load").addEventListener("click", () => loadMemReference(false));
element("mem-create-rr-choose").addEventListener("click", () => loadMemReference(true));

function keepReferenceRemainder(config) {
  memReferenceNextData = null;
  memReferenceNext.hidden = true;
  const source = memReferenceDraftSource;
  if (!config || source?.type !== config.type) return;
  const usedIds = new Set(config.groups.flatMap(group => group.talkgroups.map(item => String(item.id))));
  const talkgroups = source.talkgroups.talkgroups.filter(item => {
    const id = String(item.id);
    if (item.encrypted || usedIds.has(id)) return false;
    usedIds.add(id);
    return true;
  });
  if (!talkgroups.length) return;

  const sourceSites = new Map((source.sites?.sites ?? []).map(site => [site.name.toLowerCase(), site]));
  for (const site of config.sites) {
    const key = site.name.toLowerCase();
    sourceSites.set(key, {...sourceSites.get(key), ...site, options: site});
  }
  memReferenceNextData = {
    type: source.type,
    sites: {sites: [...sourceSites.values()]},
    talkgroups: {...source.talkgroups, talkgroups},
    revision: memCreateRevision,
  };
  memReferenceNext.textContent = `Start next system (${talkgroups.length} talkgroups remaining)`;
  memReferenceNext.hidden = false;
  memReferenceNext.classList.toggle("at-capacity", memSystemCount >= memSystemLimit);
  if (memSystemCount >= memSystemLimit) memReferenceNext.textContent += " · 500-system limit reached";
}

memReferenceNext.addEventListener("click", () => {
  if (operationActive || !memReferenceNextData || memSystemCount >= memSystemLimit) return;
  const data = memReferenceNextData;
  if (data.revision !== memCreateRevision && !window.confirm("Discard edits to this draft and start the next system?")) return;
  memReferenceNextData = null;
  memReferenceNext.hidden = true;
  memReferenceDraftSource = data;
  clearMemReferenceCategories();
  memCreateForm.reset();
  memCreateType.value = data.type;
  memCreateTrunkDraftType = data.type;
  memCreateTrunkDrafts.delete(data.type);
  memCreateLists.site.replaceChildren();
  memCreateLists.talkgroup.replaceChildren();
  memAddCreatePlaceholder("site");
  memClearCreatePreview();
  element("mem-create-rr").open = true;
  showMemReferenceCategories(data, data.type, memReferenceTalkSelection(data.talkgroups.talkgroups), true);
  memCreateForm.elements.namedItem("system_name").focus();
});

memCreateForm.addEventListener("submit", event => {
  event.preventDefault();
  if (operationActive) return;
  memClearCreatePreview();
  if (memSystemCount >= memSystemLimit) {
    showStatus(memCreateStatus, "The scanner is at the 500-system limit.", true);
    return;
  }
  if (memCreateType.value !== "conventional" && memCreateType.value !== "EDS" &&
      !memTalkgroupsFit(memReferenceTalkSelection([]))) {
    showStatus(memCreateStatus, "Use at most 500 talkgroups and 20 groups in this system.", true);
    return;
  }
  const revision = memCreateRevision;
  const type = memCreateType.value;
  run(memCreateStatus, "Validating new system…", async () => {
    const payload = memCreatePayload(type);
    const result = await (await request(type === "conventional" ? "preview" : "trunk-preview", payload)).json();
    if (revision !== memCreateRevision) {
      showStatus(memCreateStatus, "The system changed. Preview it again before writing.");
      return;
    }
    memRenderCreatePreview(type, result);
    memCreatePending = {payload, action: type === "conventional" ? "program" : "trunk-program",
      name: type === "conventional" ? result.system : result.name};
    showStatus(memCreateStatus, "");
  });
});

element("mem-create-write").addEventListener("click", () => {
  if (operationActive || !memCreatePending) return;
  const {payload, action, name} = memCreatePending;
  if (!window.confirm(`Write the new system "${name}" to the scanner?`)) return;
  run(memCreateStatus, "Writing and verifying the new system. Keep the scanner connected…", async () => {
    const result = await (await request(action, payload)).json();
    memSystemCount++;
    memSyncSystemCapacity();
    memClearCreatePreview();
    keepReferenceRemainder(payload.config);
    showStatus(memCreateStatus, `Created ${result.system}. Select Read saved systems to find it.`);
  });
});
