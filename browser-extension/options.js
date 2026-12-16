const api = typeof browser !== "undefined" ? browser : chrome;

const fields = {
  enabled: document.getElementById("enabled"),
  idleMinutes: document.getElementById("idleMinutes"),
  graceMinutes: document.getElementById("graceMinutes"),
  minIdleTabs: document.getElementById("minIdleTabs"),
  stashDays: document.getElementById("stashDays"),
};
const status = document.getElementById("status");

async function load() {
  const state = await api.runtime.sendMessage({ type: "state" });
  const settings = state.settings;
  fields.enabled.checked = Boolean(settings.enabled);
  fields.idleMinutes.value = settings.idleMinutes;
  fields.graceMinutes.value = settings.graceMinutes;
  fields.minIdleTabs.value = settings.minIdleTabs;
  fields.stashDays.value = settings.stashDays;
}

document.getElementById("settings").addEventListener("submit", async (event) => {
  event.preventDefault();
  status.textContent = "Saving…";
  const state = await api.runtime.sendMessage({
    type: "saveSettings",
    settings: {
      enabled: fields.enabled.checked,
      idleMinutes: fields.idleMinutes.value,
      graceMinutes: fields.graceMinutes.value,
      minIdleTabs: fields.minIdleTabs.value,
      stashDays: fields.stashDays.value,
    },
  });
  const saved = state.settings;
  fields.enabled.checked = Boolean(saved.enabled);
  fields.idleMinutes.value = saved.idleMinutes;
  fields.graceMinutes.value = saved.graceMinutes;
  fields.minIdleTabs.value = saved.minIdleTabs;
  fields.stashDays.value = saved.stashDays;
  status.textContent = "Saved.";
});

load().catch(() => {
  status.textContent = "Could not load settings.";
});
