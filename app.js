"use strict";

const element = id => document.getElementById(id);
const form = element("import-form");
const systemInput = element("system");
const fileInput = element("channels");
const preview = element("preview");
const importStatus = element("import-status");
const buttons = Array.from(document.querySelectorAll("button"));
let pending = null;

function showStatus(target, message, error = false) {
  target.textContent = message;
  target.dataset.tone = error ? "error" : "normal";
}

async function request(action, data = {}) {
  const response = await fetch(`/api/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const result = await response.json();
    throw new Error(result.error);
  }
  return response;
}

async function run(status, progress, action) {
  for (const button of buttons) button.disabled = true;
  showStatus(status, progress);
  try {
    await action();
  } catch (error) {
    showStatus(status, error.message, true);
  } finally {
    for (const button of buttons) button.disabled = false;
  }
}

element("identify").addEventListener("click", () => {
  const status = element("connection-status");
  run(status, "Checking USB connection…", async () => {
    const scanner = await (await request("identify")).json();
    showStatus(status, `${scanner.model} connected · ${scanner.firmware}`);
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
    showStatus(status, "Snapshot downloaded. Press Scan on the radio to resume.");
  });
});

function clearPreview() {
  pending = null;
  preview.hidden = true;
  element("preview-rows").replaceChildren();
}

form.addEventListener("input", clearPreview);
fileInput.addEventListener("change", clearPreview);

form.addEventListener("submit", event => {
  event.preventDefault();
  clearPreview();
  run(importStatus, "Validating channel list…", async () => {
    const file = fileInput.files[0];
    const system = systemInput.value.trim();
    if (!file) throw new Error("Choose a CSV file.");
    if (file.size > 192 * 1024) throw new Error("Choose a CSV under 192 KiB.");
    const csv = await file.text();
    const input = { system, csv };
    const data = await (await request("preview", input)).json();
    if (file !== fileInput.files[0] || system !== systemInput.value.trim()) {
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
      `${data.system} · ${data.groups} group(s) · ${data.channels.length} channel(s)`;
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
    showStatus(importStatus, `Created ${result.system}. Press Scan on the radio to resume.`);
  });
});
