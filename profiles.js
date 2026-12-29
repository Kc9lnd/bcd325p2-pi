"use strict";

const profileFile = element("profile-file");
const profilePlan = element("profile-plan");
const profileStatus = element("profile-status");
const profileConfirm = element("profile-confirm");
const profileReplace = element("profile-replace");
const replacePhrase = "REPLACE SCAN SYSTEMS";
const restorePhrase = "RESTORE FULL BACKUP";

function isFullBackup(file) {
  return file.format === "uniden-scanner-backup";
}

function scanProfile(file) {
  return isFullBackup(file) ? file.profile : file;
}
let pendingProfile = null;

function clearProfilePlan() {
  pendingProfile = null;
  profileConfirm.value = "";
  profileReplace.disabled = true;
  profilePlan.hidden = true;
}

function listProfileSystems(target, systems) {
  const rows = systems.map(system => {
    const row = document.createElement("li");
    const index = system.index === undefined ? "" : ` · index ${system.index}`;
    row.textContent = `${system.name} · ${system.type}${index}`;
    return row;
  });
  target.replaceChildren(...rows);
}

async function downloadBackup(response, fallback) {
  const filename = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition"));
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename ? filename[1] : fallback;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

function bindProfileDownload(action, label, fallback) {
  element(action).addEventListener("click", () => {
    run(profileStatus, `Reading ${label}. This can take a few minutes…`, async () => {
      await downloadBackup(await request(action), fallback);
      showStatus(profileStatus, action === "full-backup-export" ? "Full backup downloaded." : "Location profile downloaded.");
    });
  });
}

bindProfileDownload("profile-export", "scan systems and their settings", "uniden-location.json");
bindProfileDownload("full-backup-export", "scan programming and device settings", "uniden-full-backup.json");

profileFile.addEventListener("change", () => {
  clearProfilePlan();
  showStatus(profileStatus, "");
});

async function openProfileFile() {
  const [file] = profileFile.files;
  if (!file || file.size > 30 * 1024 * 1024) {
    throw new Error("Choose a location profile or full backup under 30 MiB.");
  }
  try {
    const parsed = JSON.parse(await file.text());
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error();
    return parsed;
  } catch {
    throw new Error("The file is not readable JSON. Choose a location profile or full backup downloaded from the programmer.");
  }
}

function showProfileQuickKeyNames(profile, keys) {
  const names = {};
  for (const system of profile.systems) {
    const settings = [system.settings, ...(system.containers.sites ?? []).map(site => site.settings)];
    for (const [, key] of settings) {
      if (!/^\d+$/.test(key) || !keys.includes(Number(key))) continue;
      (names[Number(key)] ??= new Set()).add(system.settings[0]);
    }
  }
  renderEnabledQuickKeys(keys, Object.fromEntries(
    Object.entries(names).map(([key, labels]) => [key, Array.from(labels).sort()])
  ));
}

function quickKeyProblems(result) {
  return result.unconfirmed.map(item =>
    `${item.key} (${item.unassigned ? "scanner reports unassigned" : item.enabled ? "wanted on" : "wanted off"})`
  ).join(", ");
}

element("profile-quick-keys").addEventListener("click", () => {
  clearProfilePlan();
  run(profileStatus, "Checking the saved assignments and applying quick key states…", async () => {
    const profile = await openProfileFile();
    const result = await (await request("profile-quick-keys", { profile })).json();
    showProfileQuickKeyNames(scanProfile(profile), result.enabled);
    const missing = quickKeyProblems(result);
    showStatus(profileStatus, missing ? `Quick keys still unconfirmed · ${missing}.`
      : `Confirmed ${result.enabled.length} quick keys on and ${result.disabled.length} off.`, Boolean(missing));
  });
});

element("profile-preview").addEventListener("click", () => {
  clearProfilePlan();
  run(profileStatus, "Checking the profile and reading the scanner’s system list…", async () => {
    const profile = await openProfileFile();
    const response = await request("profile-preview", { profile });
    const plan = await response.json();
    const { systems, sites, frequencies, channels, talkgroups } = plan.counts;
    listProfileSystems(element("profile-current"), plan.current);
    listProfileSystems(element("profile-incoming"), plan.incoming);
    element("profile-summary").textContent =
      `${plan.model} · Remove ${plan.current.length} saved systems · Install ${systems} systems, ` +
      `${sites} sites, ${frequencies} site frequencies, ${channels} conventional channels, and ${talkgroups} talkgroups.`;
    const full = isFullBackup(profile);
    const phrase = full ? restorePhrase : replacePhrase;
    if (full) {
      element("profile-summary").textContent +=
        ` Also restore ${Object.keys(profile.settings).length} scanner settings and startup lines, 10 Fire Tone-Out slots, weather settings, and 5 SAME groups.`;
    }
    element("profile-warning").textContent = full
      ? "This replaces the saved systems and device settings listed above. A full recovery backup is saved on the computer running the programmer before anything is replaced."
      : "The programmer saves a recovery profile on the computer running the programmer before replacing the systems. Startup messages, weather alerts, and Fire Tone-Out settings stay on the scanner.";
    element("profile-confirm-label").textContent = `Type ${phrase} to confirm`;
    profileReplace.textContent = full ? "Restore full backup" : "Replace scan systems";
    pendingProfile = { profile, signature: plan.signature, phrase };
    profilePlan.hidden = false;
    showStatus(profileStatus, "");
  });
});

profileConfirm.addEventListener("input", () => {
  profileReplace.disabled = !pendingProfile || profileConfirm.value !== pendingProfile.phrase;
});

function resetMemoryAfterProfile() {
  memWrap();
  memView = null;
  memSetSystems([]);
  quickKeyGuide = null;
  element("site-key-guide").hidden = true;
  element("mem-usage").hidden = true;
  showStatus(memStatus, "Read saved systems to load the current scanner memory.");
  showStatus(element("mem-usage-status"), "");
  resetDmrForm();
  dmrPicker.hidden = true;
  showStatus(dmrStatus, "");
  rrTarget.replaceChildren(new Option("New P25 Standard system", ""));
  rrTargetChanged();
  element("enabled-quick-keys-list").hidden = true;
  showStatus(enabledQuickKeyStatus, "");
}

profileReplace.addEventListener("click", () => {
  if (!pendingProfile || profileConfirm.value !== pendingProfile.phrase) return;
  const { profile, signature, phrase } = pendingProfile;
  const payload = { profile, signature, confirm: phrase };
  const full = isFullBackup(profile);
  clearProfilePlan();
  run(profileStatus, "Saving a recovery profile, then replacing the scanner’s programming. Keep the scanner connected…", async () => {
    let result;
    try {
      result = await (await request("profile-replace", payload)).json();
    } finally {
      resetMemoryAfterProfile();
      if (full) {
        for (const id of ["settings-form", "tone-out-form", "weather-form", "tone-out-overview", "weather-overview"]) {
          element(id).hidden = true;
        }
        for (const id of ["settings-status", "tone-out-status", "weather-status"]) showStatus(element(id), "");
      }
    }
    const messages = [`Installed and verified ${result.counts.systems} systems.`];
    if (result.device_restored) messages.push("Scanner settings and alerts verified.");
    if (result.device_error) messages.push(`Device settings restore stopped · ${result.device_error}`);
    const trouble = result.quick_keys_error || (result.quick_keys && quickKeyProblems(result.quick_keys));
    if (trouble) messages.push(`Quick keys still unconfirmed · ${trouble} Use Apply quick key states only to retry.`);
    const needsAttention = Boolean(trouble || result.device_error);
    messages.push(`Recovery file on the host at ${result.backup}.`);
    if (!needsAttention) profileFile.value = "";
    if (result.quick_keys) showProfileQuickKeyNames(scanProfile(profile), result.quick_keys.enabled);
    showStatus(profileStatus, messages.join(" "), needsAttention);
  });
});


for (const panel of document.querySelectorAll("[data-section-backup]")) {
  const section = panel.dataset.sectionBackup;
  const label = {settings: "scanner settings", tone_out: "Fire Tone-Out", weather: "weather and SAME settings"}[section];
  const prefix = section === "tone_out" ? "tone-out" : section;
  const file = panel.querySelector('input[type="file"]');
  const status = panel.querySelector("[data-backup-status]");
  const restore = panel.querySelector("[data-backup-restore]");
  let pending = null;

  function clearSectionPlan() {
    pending = null;
    restore.hidden = true;
    restore.disabled = true;
  }
  file.addEventListener("change", () => {
    clearSectionPlan();
    showStatus(status, "");
  });
  panel.querySelector("[data-backup-download]").addEventListener("click", () => {
    run(status, `Reading ${label}…`, async () => {
      await downloadBackup(await request("section-backup-export", {section}), `${prefix}-backup.json`);
      showStatus(status, "Backup downloaded.");
    });
  });
  panel.querySelector("[data-backup-preview]").addEventListener("click", () => {
    if (operationActive) return;
    clearSectionPlan();
    run(status, "Checking the backup and reading current values…", async () => {
      const selected = file.files[0];
      if (!selected) throw new Error("Choose a backup file first.");
      if (selected.size > 256 * 1024) throw new Error("Choose an individual backup for this section.");
      let backup;
      try {
        backup = JSON.parse(await selected.text());
      } catch {
        throw new Error("The backup is not valid JSON.");
      }
      const {model, changes, signature} = await (await request("section-backup-preview", {section, backup})).json();
      if (!changes) {
        showStatus(status, `${model} already matches the backup.`);
        return;
      }
      pending = {section, backup, signature};
      restore.hidden = false;
      restore.disabled = false;
      showStatus(status, `${model} · ${changes} values would change. The programmer saves a recovery backup before writing.`);
    });
  });
  restore.addEventListener("click", () => {
    if (operationActive || !pending || !window.confirm(`Restore ${label} from the selected backup?`)) return;
    const payload = pending;
    clearSectionPlan();
    run(status, `Restoring and verifying ${label}…`, async () => {
      element(`${prefix}-form`).hidden = true;
      const overview = document.getElementById(`${prefix}-overview`);
      if (overview) overview.hidden = true;
      const result = await (await request("section-backup-restore", payload)).json();
      showStatus(status, `Restored and verified ${result.changes} values. Recovery backup on the host at ${result.backup}.`);
    });
  });
}
