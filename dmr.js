"use strict";

const dmrStatus = element("dmr-status");
const dmrPicker = element("dmr-picker");
const dmrSystem = element("dmr-system");
const dmrSite = element("dmr-site");
const dmrForm = element("dmr-form");
const dmrName = element("dmr-name");
const dmrRows = element("dmr-rows");
const dmrPreview = element("dmr-preview");
let dmrOriginals = new Map();
let dmrPending = null;
let dmrVersion = 0;
let dmrNewOptions = null;

function clearDmrPreview() {
  dmrPending = null;
  dmrPreview.hidden = true;
  dmrVersion++;
}

function resetDmrForm() {
  clearDmrPreview();
  dmrForm.hidden = true;
  dmrRows.replaceChildren();
  dmrOriginals = new Map();
  dmrName.value = "";
  dmrNewOptions = null;
  element("dmr-site-options").replaceChildren();
}

function dmrSelect(select, placeholder, options) {
  select.replaceChildren(new Option(placeholder, ""), ...options);
}

function addDmrRow(original) {
  const row = document.createElement("tr");
  if (original) {
    row.dataset.index = original.index;
    dmrOriginals.set(original.index, original);
  }

  const mhz = document.createElement("input");
  mhz.type = "text";
  mhz.inputMode = "decimal";
  mhz.setAttribute("aria-label", "Frequency in MHz");
  mhz.placeholder = "e.g. 451.0250";
  mhz.required = true;
  mhz.value = original?.mhz ?? "";

  const lcn = document.createElement("input");
  lcn.type = "number";
  lcn.inputMode = "numeric";
  lcn.min = "0";
  lcn.max = "4094";
  lcn.step = "1";
  lcn.setAttribute("aria-label", "Logical channel number");
  lcn.required = true;
  lcn.value = original?.lcn ?? "";

  const color = document.createElement("select");
  color.setAttribute("aria-label", "Color code");
  color.append(new Option("Search", "SRCH"));
  for (let code = 0; code <= 15; code++) color.append(new Option(code, code));
  color.value = original?.color ?? "SRCH";

  row.insertCell().append(mhz);
  row.insertCell().append(lcn);
  row.insertCell().append(color);
  const action = row.insertCell();
  if (original) {
    action.textContent = "Saved";
  } else {
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Remove row";
    remove.addEventListener("click", () => {
      if (operationActive) return;
      row.remove();
      clearDmrPreview();
    });
    action.append(remove);
  }
  dmrRows.append(row);
}

function dmrPayload() {
  const changes = Array.from(dmrRows.rows, row => {
    const [mhz, lcn, color] = row.querySelectorAll("input, select");
    const before = dmrOriginals.get(Number(row.dataset.index)) ?? null;
    const after = {mhz: mhz.value.trim(), lcn: Number(lcn.value),
      color: color.value === "SRCH" ? "SRCH" : Number(color.value)};
    return {before, after};
  }).filter(change => !change.before || Object.keys(change.after)
    .some(key => change.before[key] !== change.after[key]));
  if (!changes.length) throw new Error("Enter at least one new or changed frequency.");
  return {system: Number(dmrSystem.value),
    site: dmrSite.value === "new" ? null : Number(dmrSite.value),
    site_name: dmrName.value.trim(), changes,
    ...(dmrNewOptions && {site_options: readSiteOptions(dmrNewOptions)})};
}

element("dmr-read").addEventListener("click", () => {
  if (operationActive) return;
  resetDmrForm();
  dmrPicker.hidden = true;
  run(dmrStatus, "Reading MotoTRBO systems…", async () => {
    const {systems} = await (await request("dmr-systems")).json();
    if (!systems.length) {
      showStatus(dmrStatus, "The scanner has no MotoTRBO systems.");
      return;
    }
    dmrSelect(dmrSystem, "Choose system", systems.map(system =>
      new Option(`${system.name} · index ${system.index}`, system.index)));
    dmrSelect(dmrSite, "Choose site", []);
    dmrSite.disabled = true;
    dmrPicker.hidden = false;
    showStatus(dmrStatus, "Choose the system you want to update.");
  });
});

dmrSystem.addEventListener("change", () => {
  resetDmrForm();
  dmrSelect(dmrSite, "Choose site", []);
  dmrSite.disabled = true;
  const system = dmrSystem.value;
  if (!system) return;
  run(dmrStatus, "Reading sites…", async () => {
    const {sites} = await (await request("dmr-sites", {system: Number(system)})).json();
    if (dmrSystem.value !== system) return;
    dmrSelect(dmrSite, "Choose site", [
      ...sites.map(site => new Option(`${site.name} · index ${site.index}`, site.index)),
      new Option("Add a new site", "new"),
    ]);
    dmrSite.disabled = false;
    showStatus(dmrStatus, "Choose a site or add a new one.");
  });
});

dmrSite.addEventListener("change", () => {
  resetDmrForm();
  const site = dmrSite.value;
  const system = dmrSystem.value;
  if (!site || !system) return;
  const creating = site === "new";
  dmrName.hidden = element("dmr-name-label").hidden = !creating;
  dmrName.required = creating;
  if (creating) {
    dmrNewOptions = siteOptionFields();
    element("dmr-site-options").append(dmrNewOptions.fields);
    addDmrRow(null);
    dmrForm.hidden = false;
    showStatus(dmrStatus, "Enter a site name and at least one frequency.");
    return;
  }
  run(dmrStatus, "Reading site frequencies…", async () => {
    const data = await (await request("dmr-site", {system: Number(system), site: Number(site)})).json();
    if (dmrSystem.value !== system || dmrSite.value !== site) return;
    for (const row of data.frequencies) addDmrRow(row);
    if (!data.frequencies.length) addDmrRow(null);
    dmrForm.hidden = false;
    showStatus(dmrStatus, `Loaded ${data.name}. Edit rows or add a frequency.`);
  });
});

element("dmr-add").addEventListener("click", () => {
  addDmrRow(null);
  clearDmrPreview();
});
dmrForm.addEventListener("input", clearDmrPreview);

function describeDmr(row) {
  return row ? `${row.mhz} MHz · LCN ${row.lcn} · ${row.color === "SRCH" ? "Color Code Search" : `Color ${row.color}`}` : "New";
}

dmrForm.addEventListener("submit", event => {
  event.preventDefault();
  if (operationActive) return;
  clearDmrPreview();
  const version = dmrVersion;
  run(dmrStatus, "Checking changes against the scanner…", async () => {
    const update = dmrPayload();
    const plan = await (await request("dmr-preview", {update})).json();
    if (version !== dmrVersion) {
      showStatus(dmrStatus, "The form changed. Preview the updated values.");
      return;
    }
    const rows = document.createDocumentFragment();
    if (plan.site_options) appendRow(rows, ["Site options", "New", describeSiteOptions(plan.site_options)]);
    for (const change of plan.changes) {
      appendRow(rows, [change.before ? "Update" : "Add", describeDmr(change.before), describeDmr(change.after)]);
    }
    element("dmr-preview-rows").replaceChildren(rows);
    element("dmr-summary").textContent = `${plan.new_site ? "New site" : "Existing site"} · ${plan.site}`;
    showStatus(dmrStatus, "Review frequency precision, LCNs, and color codes before writing.");
    dmrPending = {update, plan};
    dmrPreview.hidden = false;
  });
});

element("dmr-save").addEventListener("click", () => {
  if (!dmrPending || !window.confirm(`Write the displayed changes to "${dmrPending.plan.site}"?`)) return;
  const payload = dmrPending;
  run(dmrStatus, "Writing and verifying DMR changes…", async () => {
    const result = await (await request("dmr-save", payload)).json();
    resetDmrForm();
    if (payload.plan.new_site) {
      dmrSite.add(new Option(`${result.site} · index ${result.index}`, result.index), dmrSite.options.length - 1);
    }
    dmrSite.value = "";
    showStatus(dmrStatus, `Saved ${result.saved} changes to ${result.site}.`);
  });
});
