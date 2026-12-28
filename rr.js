"use strict";

const rrStatus = element("rr-status");
const rrTarget = element("rr-target");
const rrCategory = element("rr-category");
const rrFilter = element("rr-filter");
const rrSiteSource = element("rr-site-paste");
const rrTalkSource = element("rr-tg-paste");
let rrSites = [];
let rrTalkgroups = [];
let rrSourceIds = {sites: null, talkgroups: null};
let rrSelectedSites = new Set();
const rrSelectedTalkgroups = new Set();
const rrDmrValues = new Map();
let rrPending = null;
let rrRevision = 0;

function rrInvalidate() {
  rrRevision++;
  rrPending = null;
  element("rr-preview").hidden = true;
}

function rrCheckbox(checked, accessibleName, onChange) {
  const checkbox = document.createElement("input");
  checkbox.type = "checkbox";
  checkbox.checked = checked;
  checkbox.setAttribute("aria-label", accessibleName);
  checkbox.addEventListener("change", () => {
    onChange(checkbox.checked);
    rrInvalidate();
  });
  return checkbox;
}

function rrCell(row, value) {
  row.insertCell().textContent = value;
}

function rrFrequencies(site) {
  return site.frequencyInput.value.split(/[\s,;|]+/).filter(Boolean).map(value => ({
    mhz: value.replace(/[ca]$/i, ""), control: /[ca]$/i.test(value),
  }));
}

function rrRenderSites() {
  const table = element("rr-site-rows");
  const rows = document.createDocumentFragment();
  rrSites.forEach((site, index) => {
    const row = document.createElement("tr");
    row.insertCell().append(rrCheckbox(rrSelectedSites.has(index), `Use site ${site.source_name}`, checked => {
      if (checked) rrSelectedSites.add(index);
      else rrSelectedSites.delete(index);
      rrRenderDmr();
    }));
    rrCell(row, site.source_name === site.name ? site.name : `${site.source_name} → ${site.name}`);
    const cell = row.insertCell();
    cell.append(site.frequencies.map(entry => `${entry.mhz}${entry.control ? " (control)" : ""}`).join(", "));
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "Edit new site options";
    const nameLabel = document.createElement("label");
    site.nameInput = document.createElement("input");
    site.nameInput.maxLength = 16;
    site.nameInput.value = site.name;
    nameLabel.append("Site name", site.nameInput);
    const frequencyLabel = document.createElement("label");
    site.frequencyInput = document.createElement("textarea");
    site.frequencyInput.rows = 3;
    site.frequencyInput.value = site.frequencies.map(entry => `${entry.mhz}${entry.control ? "c" : ""}`).join(", ");
    frequencyLabel.append("Frequencies (MHz, separated by commas or spaces)", site.frequencyInput);
    site.options = siteOptionFields();
    populateSiteOptions(site.options, site.optionsFromCsv);
    details.append(summary, nameLabel, frequencyLabel, site.options.fields);
    details.addEventListener("input", rrInvalidate);
    details.addEventListener("change", event => {
      rrInvalidate();
      if ([site.nameInput, site.frequencyInput].includes(event.target)) rrRenderDmr();
    });
    const reference = describeReferenceSite(site);
    if (reference) {
      const source = document.createElement("small");
      source.textContent = reference;
      cell.append(source);
    }
    cell.append(details);
    rows.append(row);
  });
  table.replaceChildren(rows);
  element("rr-site-section").hidden = !rrSites.length;
}

element("rr-fill-quick-keys").addEventListener("click", () => {
  if (operationActive) return;
  const key = element("rr-common-quick-key");
  if (!key.reportValidity()) return;
  if (!rrSelectedSites.size) {
    showStatus(rrStatus, "Select the sites that should share a quick key.", true);
    return;
  }
  for (const index of rrSelectedSites) rrSites[index].options.controls.quick_key.value = key.value;
  rrInvalidate();
  showStatus(rrStatus, "Quick keys updated for the selected sites. Preview before writing.");
});

function rrRenderDmr() {
  const isDmr = rrTarget.selectedOptions[0]?.dataset.type === "TRBO";
  const show = isDmr && rrSelectedSites.size > 0;
  element("rr-dmr-area").hidden = !show;
  element("rr-dmr-help").hidden = !show;
  const rows = document.createDocumentFragment();
  if (show) {
    for (const index of [...rrSelectedSites].sort((a, b) => a - b)) {
      const site = rrSites[index];
      for (const item of rrFrequencies(site)) {
        const row = document.createElement("tr");
        const k = `${index}/${item.mhz}`;
        const imported = site.frequencies.find(frequency => frequency.mhz === item.mhz);
        const values = rrDmrValues.get(k) ?? {lcn: imported?.lcn ?? "", color: imported?.color ?? "SRCH"};
        rrDmrValues.set(k, values);
        rrCell(row, site.nameInput.value);
        rrCell(row, item.mhz);
        const lcn = document.createElement("input");
        lcn.type = "number";
        lcn.min = "0";
        lcn.max = "4094";
        lcn.step = "1";
        lcn.value = values.lcn;
        lcn.setAttribute("aria-label", `${site.nameInput.value} ${item.mhz} MHz LCN`);
        lcn.addEventListener("input", () => {
          values.lcn = lcn.value;
          rrInvalidate();
        });
        row.insertCell().append(lcn);
        const color = document.createElement("select");
        color.setAttribute("aria-label", `${site.nameInput.value} ${item.mhz} MHz color code`);
        color.append(new Option("Search", "SRCH"));
        for (let value = 0; value <= 15; value++) color.append(new Option(value, value));
        color.value = values.color;
        color.addEventListener("change", () => {
          values.color = color.value;
          rrInvalidate();
        });
        row.insertCell().append(color);
        rows.append(row);
      }
    }
  }
  element("rr-dmr-rows").replaceChildren(rows);
}

function rrMatches() {
  const category = rrCategory.value;
  const term = rrFilter.value.trim().toLowerCase();
  return rrTalkgroups.filter(item => (!category || item.category === category) &&
    (!term || `${item.id} ${item.source_name} ${item.description}`.toLowerCase().includes(term)));
}

function rrRenderTalkgroups() {
  const matching = rrMatches();
  const visible = matching.slice(0, 300);
  const rows = document.createDocumentFragment();
  for (const item of visible) {
    const row = document.createElement("tr");
    const checkbox = rrCheckbox(rrSelectedTalkgroups.has(item), `Use talkgroup ${item.id} ${item.name}`, checked => {
      if (checked) rrSelectedTalkgroups.add(item);
      else rrSelectedTalkgroups.delete(item);
      rrTalkCount(matching.length);
    });
    checkbox.disabled = item.encrypted;
    row.insertCell().append(checkbox);
    rrCell(row, item.id);
    rrCell(row, item.name);
    rrCell(row, item.category);
    rrCell(row, item.encrypted ? "Encrypted" : item.mode);
    rows.append(row);
  }
  element("rr-talk-rows").replaceChildren(rows);
  rrTalkCount(matching.length);
  element("rr-talk-section").hidden = !rrTalkgroups.length;
}

function rrTalkCount(matching) {
  element("rr-talk-count").textContent =
    `${rrSelectedTalkgroups.size} selected · ${matching > 300 ? "First 300 shown. Narrow the filter to see more." : `${matching} shown.`}`;
}

function rrReadSource(kind, file, pasted) {
  if (operationActive) return;
  rrInvalidate();
  run(rrStatus, "Reading the RadioReference table…", async () => {
    const match = file?.name.match(/^trs_(?:sites|tg)_(\d+)\.csv$/i);
    const sourceId = match?.[1] ?? null;
    const other = rrSourceIds[kind === "sites" ? "talkgroups" : "sites"];
    if (!pasted.trim() && sourceId && other && sourceId !== other) {
      throw new Error("These filenames identify different RadioReference systems. Load matching files.");
    }
    if (file?.size > 1500 * 1024) throw new Error("Choose a smaller CSV or paste a subset of the table.");
    const text = pasted.trim() ? pasted : await file?.text();
    const result = await (await request("rr-parse", {kind, text})).json();
    rrSourceIds[kind] = pasted.trim() ? null : sourceId;
    if (kind === "sites") {
      rrSites = result.sites.map(({options, ...site}) => ({...site, optionsFromCsv: options}));
      rrSelectedSites = new Set();
      rrDmrValues.clear();
      rrRenderSites();
      rrRenderDmr();
      const notices = result.warning_count ? ` ${referenceSiteWarnings(result)}` : "";
      showStatus(rrStatus, `Loaded ${rrSites.length} sites. Select the ones you want to program.${notices}`);
    } else {
      rrTalkgroups = result.talkgroups;
      rrSelectedTalkgroups.clear();
      const categories = [...new Set(rrTalkgroups.map(item => item.category))].sort();
      rrCategory.replaceChildren(new Option("All categories", ""), ...categories.map(entry => new Option(entry, entry)));
      rrFilter.value = "";
      rrRenderTalkgroups();
      const skipped = result.skipped_rows?.length ? ` Check rows ${result.skipped_rows.join(", ")} for missing or invalid IDs.` : "";
      showStatus(rrStatus, `Loaded ${rrTalkgroups.length} talkgroup rows. Encrypted entries are excluded from selection.${skipped}`);
    }
    element("rr-selection").hidden = false;
  });
}

element("rr-parse-sites").addEventListener("click", () =>
  rrReadSource("sites", element("rr-site-file").files[0], rrSiteSource.value));
element("rr-parse-tg").addEventListener("click", () =>
  rrReadSource("talkgroups", element("rr-tg-file").files[0], rrTalkSource.value));
element("rr-manual-load").addEventListener("click", () => {
  const name = element("rr-manual-site").value.trim();
  const frequencies = element("rr-manual-frequencies").value.trim().split(/\s*[,;|]\s*|\s+/).filter(Boolean);
  if (!name || !frequencies.length) {
    showStatus(rrStatus, "Enter the site name and at least one frequency.", true);
    return;
  }
  const quotedName = `"${name.replaceAll('"', '""')}"`;
  rrReadSource("sites", null, `Name,Frequency\n${quotedName},${frequencies.join(",")}`);
});
element("rr-site-file").addEventListener("change", () => {
  if (element("rr-site-file").files[0]) rrSiteSource.value = "";
});
element("rr-tg-file").addEventListener("change", () => {
  if (element("rr-tg-file").files[0]) rrTalkSource.value = "";
});
rrCategory.addEventListener("change", rrRenderTalkgroups);
rrFilter.addEventListener("input", rrRenderTalkgroups);
element("rr-select-visible").addEventListener("click", () => {
  for (const item of rrMatches().slice(0, 300)) if (!item.encrypted) rrSelectedTalkgroups.add(item);
  rrInvalidate();
  rrRenderTalkgroups();
});
element("rr-clear-talkgroups").addEventListener("click", () => {
  rrSelectedTalkgroups.clear();
  rrInvalidate();
  rrRenderTalkgroups();
});

function rrTargetChanged() {
  rrInvalidate();
  rrRenderDmr();
}

rrTarget.addEventListener("change", rrTargetChanged);
element("rr-group").addEventListener("input", rrInvalidate);
element("rr-read-targets").addEventListener("click", () => {
  rrInvalidate();
  run(rrStatus, "Reading available destinations…", async () => {
    const {systems} = await (await request("rr-targets")).json();
    const options = systems.map(system => {
      const type = system.type === "TRBO" ? "MotoTRBO" : "P25";
      const option = new Option(`${system.name} · ${type} · index ${system.index}`, system.index);
      option.dataset.type = system.type;
      return option;
    });
    const previous = rrTarget.value;
    rrTarget.replaceChildren(new Option("Choose a saved system", ""), ...options);
    rrTarget.value = options.some(option => option.value === previous) ? previous : "";
    rrTargetChanged();
    showStatus(rrStatus, `Loaded ${systems.length} writable P25 or MotoTRBO destinations.`);
  });
});

function rrPayload() {
  if (!rrTarget.value) throw new Error("Read existing systems and choose a destination first.");
  const target = Number(rrTarget.value);
  const type = rrTarget.selectedOptions[0].dataset.type;
  const sites = [...rrSelectedSites].map(index => {
    const site = rrSites[index];
    const name = site.nameInput.value.trim();
    if (!name || !rrFrequencies(site).length) throw new Error("Enter a site name and at least one frequency.");
    const frequencies = rrFrequencies(site).map(({mhz}) => {
      if (type !== "TRBO") return {mhz};
      const dmr = rrDmrValues.get(`${index}/${mhz}`);
      if (!dmr || !String(dmr.lcn).trim()) throw new Error(`Enter the LCN for ${name} · ${mhz} MHz.`);
      return {mhz, lcn: Number(dmr.lcn), color: dmr.color === "SRCH" ? "SRCH" : Number(dmr.color)};
    });
    return {name, frequencies, options: readSiteOptions(site.options)};
  });
  return {type, target, group: element("rr-group").value.trim(), sites,
    talkgroups: [...rrSelectedTalkgroups].map(({id, name}) => ({id, name}))};
}

element("rr-preview-button").addEventListener("click", () => {
  rrInvalidate();
  const revision = rrRevision;
  run(rrStatus, "Checking the selected entries and destination…", async () => {
    const config = rrPayload();
    const plan = await (await request("rr-preview", {config})).json();
    if (revision !== rrRevision) return;
    const rows = document.createDocumentFragment();
    const sources = new Map([...rrSelectedSites].map(index => {
      const site = rrSites[index];
      return [site.nameInput.value.trim(), site];
    }));
    for (const site of plan.sites) {
      const source = sources.get(site.name);
      appendRow(rows, ["Site options", site.name, describeSiteOptions(site.options)]);
      const reference = describeReferenceSite(source);
      if (reference) appendRow(rows, ["RadioReference details", site.name, reference]);
      for (const entry of site.frequencies) {
        const adjusted = Number(entry.mhz) !== Number(entry.serial_mhz) ? ` (from ${entry.mhz})` : "";
        const details = entry.lcn == null ? "" : ` · LCN ${entry.lcn} · Color ${entry.color === "SRCH" ? "Search" : entry.color}`;
        const role = referenceControlLabel(source, entry.mhz);
        appendRow(rows, ["Site frequency", site.name, `${entry.serial_mhz} MHz${adjusted}${details}${role ? ` · ${role}` : ""}`]);
      }
    }
    for (const row of plan.talkgroups) appendRow(rows, ["Talkgroup", row.name, `${row.id} → ${plan.group}`]);
    element("rr-preview-rows").replaceChildren(rows);
    element("rr-summary").textContent = `${plan.name} · ${plan.target == null ? "new system" : `system index ${plan.target}`} · ${plan.sites.length} sites · ${plan.talkgroups.length} talkgroups`;
    element("rr-skipped").textContent = plan.skipped.length ?
      `${plan.skipped.length} existing entries kept. ${plan.skipped.slice(0, 4).join(" · ")}` : "";
    rrPending = {config, plan};
    element("rr-preview").hidden = false;
    showStatus(rrStatus, "Review the destination and entries below.");
  });
});

element("rr-write").addEventListener("click", () => {
  if (!rrPending || !window.confirm(`Write these entries to "${rrPending.plan.name}"?`)) return;
  const payload = rrPending;
  run(rrStatus, "Writing and verifying the selected entries…", async () => {
    const done = await (await request("rr-program", payload)).json();
    rrInvalidate();
    showStatus(rrStatus, `Saved ${done.sites} sites and ${done.talkgroups} talkgroups to ${done.name}.`);
  });
});
