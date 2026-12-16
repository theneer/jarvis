/*
 * Jarvis Bandit — Firefox companion.
 *
 * X11 can see a browser window but not its tabs, so this extension is the
 * tab-level half of Jarvis's idle cleanup. It learns per-tab activity from the
 * tabs API, warns once, waits five minutes, then moves the tab into a local
 * stash instead of destroying it. A tab with typed-into fields is protected by
 * content.js until it navigates.
 */

const api = typeof browser !== "undefined" ? browser : chrome;

const DEFAULTS = {
  enabled: true,
  idleMinutes: 30,
  graceMinutes: 5,
  minIdleTabs: 2,
  stashDays: 15,
};
const STASH_KEY = "stash";
const NOTIFY_ID = "jarvis-bandit-ask";
const SCAN_ALARM = "jarvis-bandit-scan";

let settings = { ...DEFAULTS };
let stash = [];
let pending = new Map();       // tabId -> deadline ms
let lastActive = new Map();    // tabId -> last user activity ms
const dirty = new Set();       // tabs with typed-into fields
let lastNotifyAt = 0;

function clamp(value, low, high, fallback) {
  const number = Number(value);
  if (!Number.isFinite(number)) return fallback;
  return Math.max(low, Math.min(high, Math.round(number)));
}

function normaliseSettings(raw) {
  const value = raw || {};
  return {
    enabled: value.enabled !== false,
    idleMinutes: clamp(value.idleMinutes, 5, 720, DEFAULTS.idleMinutes),
    graceMinutes: clamp(value.graceMinutes, 1, 30, DEFAULTS.graceMinutes),
    minIdleTabs: clamp(value.minIdleTabs, 1, 20, DEFAULTS.minIdleTabs),
    stashDays: clamp(value.stashDays, 1, 60, DEFAULTS.stashDays),
  };
}

async function load() {
  const stored = await api.storage.local.get({
    settings: DEFAULTS,
    [STASH_KEY]: [],
  });
  settings = normaliseSettings(stored.settings);
  stash = Array.isArray(stored[STASH_KEY]) ? stored[STASH_KEY] : [];
  purgeStash();
  const tabs = await api.tabs.query({});
  const now = Date.now();
  for (const tab of tabs) {
    if (!lastActive.has(tab.id)) lastActive.set(tab.id, now);
  }
}

async function saveStash() {
  purgeStash();
  if (stash.length > 200) stash = stash.slice(0, 200);
  await api.storage.local.set({ [STASH_KEY]: stash });
}

function purgeStash() {
  const now = Date.now();
  stash = stash.filter((entry) => entry && entry.expiresAt > now);
}

function isProtected(tab) {
  if (!tab || tab.active || tab.pinned || tab.audible || tab.discarded) return true;
  if (dirty.has(tab.id)) return true;
  if (!tab.url) return true;
  if (!/^https?:\/\//i.test(tab.url)) return true;
  if (tab.status && tab.status !== "complete") return true;
  return false;
}

async function state() {
  purgeStash();
  const tabs = await api.tabs.query({});
  const byId = new Map(tabs.map((tab) => [tab.id, tab]));
  const now = Date.now();
  return {
    settings,
    pending: [...pending.entries()].map(([id, deadline]) => {
      const tab = byId.get(id);
      return {
        id,
        title: tab ? tab.title : "Closed tab",
        deadline,
        leftMs: Math.max(0, deadline - now),
      };
    }).filter((item) => item.title !== "Closed tab"),
    stash: stash.map((entry) => ({ ...entry })),
  };
}

async function clearNotification() {
  try {
    await api.notifications.clear(NOTIFY_ID);
  } catch (_) {
    // Notification permission can be revoked; never let that break a scan.
  }
}

async function notifyPending() {
  if (!pending.size) {
    await clearNotification();
    return true;
  }
  const now = Date.now();
  if (now - lastNotifyAt < 120000) return true;
  lastNotifyAt = now;
  const count = pending.size;
  try {
    await api.notifications.create(NOTIFY_ID, {
      type: "basic",
      iconUrl: api.runtime.getURL("icon-96.png"),
      title: "Jarvis Bandit found idle tabs",
      message: `${count} tab${count === 1 ? "" : "s"} will be stashed in ${settings.graceMinutes} minutes unless you keep them. Click to review.`,
    });
  } catch (_) {
    // If we cannot ask, we must not close. The caller clears the batch.
    return false;
  }
  return true;
}

async function stashTabs(ids) {
  if (!ids.length) return 0;
  const tabs = await api.tabs.query({});
  const byId = new Map(tabs.map((tab) => [tab.id, tab]));
  let count = 0;
  for (const id of ids) {
    const tab = byId.get(id);
    pending.delete(id);
    dirty.delete(id);
    if (!tab) continue;
    try {
      await api.tabs.remove(id);
    } catch (_) {
      // Firefox refused (privileged page or tab already gone). Do not keep
      // retrying the same tab every minute; let its idle clock restart.
      lastActive.set(id, Date.now());
      continue;
    }
    stash.unshift({
      id: `${Date.now()}-${Math.random().toString(16).slice(2)}`,
      url: tab.url,
      title: tab.title || tab.url,
      favIconUrl: tab.favIconUrl || "",
      closedAt: Date.now(),
      expiresAt: Date.now() + settings.stashDays * 24 * 60 * 60 * 1000,
    });
    count += 1;
  }
  await saveStash();
  if (!pending.size) await clearNotification();
  return count;
}

async function scan() {
  if (!settings.enabled) {
    pending.clear();
    await clearNotification();
    return;
  }
  const tabs = await api.tabs.query({});
  const now = Date.now();
  const alive = new Set(tabs.map((tab) => tab.id));
  for (const id of [...pending.keys()]) {
    if (!alive.has(id)) pending.delete(id);
  }
  for (const id of [...lastActive.keys()]) {
    if (!alive.has(id)) lastActive.delete(id);
  }

  const idleMs = settings.idleMinutes * 60 * 1000;
  const candidates = tabs.filter((tab) => {
    if (isProtected(tab)) return false;
    const seen = lastActive.get(tab.id) || now;
    return now - seen >= idleMs;
  });

  // If the user came back to a pending tab, it is no longer a candidate.
  const candidateIds = new Set(candidates.map((tab) => tab.id));
  for (const id of [...pending.keys()]) {
    if (!candidateIds.has(id)) pending.delete(id);
  }

  if (candidates.length < settings.minIdleTabs) {
    pending.clear();
    await clearNotification();
    return;
  }

  let added = false;
  for (const tab of candidates) {
    if (!pending.has(tab.id)) {
      pending.set(tab.id, now + settings.graceMinutes * 60 * 1000);
      added = true;
    }
  }
  if (added) {
    lastNotifyAt = 0;
    if (!(await notifyPending())) {
      pending.clear();
      return;
    }
  }

  const expired = [...pending.entries()]
    .filter(([id, deadline]) => candidateIds.has(id) && deadline <= now)
    .map(([id]) => id);
  if (expired.length) {
    const count = await stashTabs(expired);
    if (count) {
      try {
        await api.notifications.create(NOTIFY_ID, {
          type: "basic",
          iconUrl: api.runtime.getURL("icon-96.png"),
          title: "Jarvis Bandit stashed idle tabs",
          message: `${count} tab${count === 1 ? "" : "s"} moved to the stash. Open Jarvis Bandit to bring them back.`,
        });
      } catch (_) {
        // The stash is already saved; a missing confirmation is harmless.
      }
    }
  }
}

async function restore(entryId) {
  purgeStash();
  const entry = stash.find((item) => item.id === entryId);
  if (!entry) return;
  try {
    await api.tabs.create({ url: entry.url, active: true });
  } catch (_) {
    return;
  }
  stash = stash.filter((item) => item.id !== entryId);
  await saveStash();
}

async function keepAll() {
  // Clicking "keep" is activity: restart these tabs' idle clocks so the next
  // scan does not immediately ask about the same batch again.
  const now = Date.now();
  for (const id of pending.keys()) lastActive.set(id, now);
  pending.clear();
  await clearNotification();
}

api.runtime.onMessage.addListener((message, sender) => {
  if (!message || !message.type) return undefined;
  if (message.type === "dirty") {
    const id = sender && sender.tab ? sender.tab.id : null;
    if (id !== null) {
      if (message.dirty) dirty.add(id);
      else dirty.delete(id);
    }
    return Promise.resolve({ ok: true });
  }
  if (message.type === "state") return state();
  if (message.type === "keepAll") return keepAll().then(state);
  if (message.type === "stashNow") {
    return stashTabs([...pending.keys()]).then(state);
  }
  if (message.type === "restore") {
    return restore(message.id).then(state);
  }
  if (message.type === "saveSettings") {
    settings = normaliseSettings(message.settings);
    pending.clear();
    return api.storage.local.set({ settings }).then(state);
  }
  return undefined;
});

api.tabs.onCreated.addListener((tab) => {
  lastActive.set(tab.id, Date.now());
  dirty.delete(tab.id);
});

api.tabs.onActivated.addListener((info) => {
  lastActive.set(info.tabId, Date.now());
  pending.delete(info.tabId);
  // Do not clear dirty here: switching away and back must not make a tab with
  // typed-into fields look safe. Only navigation (or removal) clears it.
});

api.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.status === "loading") dirty.delete(tabId);
  if (changeInfo.status === "complete" && tab && tab.active) {
    lastActive.set(tabId, Date.now());
  }
});

api.tabs.onRemoved.addListener((tabId) => {
  lastActive.delete(tabId);
  pending.delete(tabId);
  dirty.delete(tabId);
});

api.windows.onFocusChanged.addListener(async (windowId) => {
  if (windowId === api.windows.WINDOW_ID_NONE) return;
  try {
    const tabs = await api.tabs.query({ active: true, windowId });
    for (const tab of tabs) lastActive.set(tab.id, Date.now());
  } catch (_) {
    // A window can disappear between focus and query.
  }
});

api.notifications.onClicked.addListener(async (notificationId) => {
  if (notificationId !== NOTIFY_ID) return;
  await clearNotification();
  await api.tabs.create({ url: api.runtime.getURL("popup.html") });
});

api.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === SCAN_ALARM) scan();
});

load().then(async () => {
  await api.alarms.create(SCAN_ALARM, { periodInMinutes: 1 });
  await scan();
});
