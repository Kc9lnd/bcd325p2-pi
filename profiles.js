"use strict";

const profileFile = element("profile-file");
const profilePlan = element("profile-plan");
const profileStatus = element("profile-status");
const profileConfirm = element("profile-confirm");
const profileReplace = element("profile-replace");
const replacePhrase = "REPLACE SCAN SYSTEMS";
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

element("profile-export").addEventListener("click", () => {
  run(profileStatus, "Reading scan systems and their settings. This can take a few minutes…", async () => {
    const response = await request("profile-export");
    const filename = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition"));
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = filename ? filename[1] : "uniden-location.json";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    showStatus(profileStatus, "Location profile downloaded.");
  });
});

profileFile.addEventListener("change", () => {
  clearProfilePlan();
  showStatus(profileStatus, "");
});

element("profile-preview").addEventListener("click", () => {
  clearProfilePlan();
  run(profileStatus, "Checking the profile and reading the scanner’s system list…", async () => {
    const [file] = profileFile.files;
    if (!file || file.size > 30 * 1024 * 1024) {
      throw new Error("Choose a location profile under 30 MiB.");
    }
    let profile;
    try {
      profile = JSON.parse(await file.text());
    } catch {
      throw new Error("The file is not readable JSON. Choose a file saved with Download location profile.");
    }
    const response = await request("profile-preview", { profile });
    const plan = await response.json();
    const { systems, sites, frequencies, channels, talkgroups } = plan.counts;
    listProfileSystems(element("profile-current"), plan.current);
    listProfileSystems(element("profile-incoming"), plan.incoming);
    element("profile-summary").textContent =
      `${plan.model} · Remove ${plan.current.length} saved systems · Install ${systems} systems, ` +
      `${sites} sites, ${frequencies} site frequencies, ${channels} conventional channels, and ${talkgroups} talkgroups.`;
    pendingProfile = { profile, signature: plan.signature };
    profilePlan.hidden = false;
    showStatus(profileStatus, "");
  });
});

profileConfirm.addEventListener("input", () => {
  profileReplace.disabled = !pendingProfile || profileConfirm.value !== replacePhrase;
});

function resetMemoryAfterProfile() {
  memWrap();
  memView = null;
  memKnownSystems = [];
  quickKeyGuide = null;
  element("site-key-guide").hidden = true;
  element("mem-picker").hidden = true;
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
  if (!pendingProfile || profileConfirm.value !== replacePhrase) return;
  const payload = { ...pendingProfile, confirm: replacePhrase };
  clearProfilePlan();
  run(profileStatus, "Saving a recovery profile, then replacing the scanner’s programming. Keep the scanner connected…", async () => {
    let result;
    try {
      result = await (await request("profile-replace", payload)).json();
    } finally {
      resetMemoryAfterProfile();
    }
    profileFile.value = "";
    showStatus(profileStatus, `Installed ${result.counts.systems} systems. Recovery profile on the host at ${result.backup}.`);
  });
});
