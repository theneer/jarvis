/* Run with: node test/extension-idle-flow.js */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(
  path.join(__dirname, "..", "browser-extension", "background.js"),
  "utf8",
);
const tick = () => new Promise((resolve) => setTimeout(resolve, 30));

function makeTab(id, overrides = {}) {
  return {
    id,
    active: false,
    pinned: false,
    audible: false,
    discarded: false,
    status: "complete",
    url: `https://example.test/${id}`,
    title: `Tab ${id}`,
    ...overrides,
  };
}

async function boot(tabs, options = {}) {
  const state = {
    settings: {
      enabled: true,
      idleMinutes: 5,
      graceMinutes: 5,
      minIdleTabs: 2,
      stashDays: 15,
    },
    stash: [],
    removed: [],
    created: [],
    notifications: [],
    cleared: [],
    listeners: {},
    nextId: 100,
  };
  const event = (name) => ({ addListener(fn) {
    (state.listeners[name] ||= []).push(fn);
  } });
  const api = {
    storage: {
      local: {
        get: async (defaults) => ({
          ...defaults,
          settings: state.settings,
          stash: state.stash,
        }),
        set: async (value) => {
          if (value.settings) state.settings = value.settings;
          if (value.stash) state.stash = value.stash;
        },
      },
    },
    tabs: {
      query: async () => tabs.map((tab) => ({ ...tab })),
      remove: async (id) => {
        const index = tabs.findIndex((tab) => tab.id === id);
        if (index < 0) throw new Error("tab already gone");
        state.removed.push(id);
        tabs.splice(index, 1);
      },
      create: async (options) => {
        const tab = makeTab(state.nextId++, { url: options.url, active: true });
        tabs.push(tab);
        state.created.push(tab);
        return tab;
      },
      onCreated: event("created"),
      onActivated: event("activated"),
      onUpdated: event("updated"),
      onRemoved: event("removed"),
    },
    windows: { onFocusChanged: event("focus"), WINDOW_ID_NONE: -1 },
    notifications: {
      create: async (id, options) => {
        if (state.notifyFails) throw new Error("notifications blocked");
        state.notifications.push({ id, ...options });
      },
      clear: async (id) => state.cleared.push(id),
      onClicked: event("notification-click"),
    },
    runtime: { getURL: (value) => value, onMessage: event("message") },
    alarms: { create: async () => {}, onAlarm: event("alarm") },
  };
  state.notifyFails = Boolean(options.notifyFails);
  const context = { browser: api, console, setTimeout, clearTimeout, Date, Math, Promise };
  vm.createContext(context);
  vm.runInContext(source, context, { filename: "background.js" });
  await tick();
  return { context, state, tabs };
}

async function run(context, code) {
  await vm.runInContext(code, context);
  await tick();
}

async function snapshot(context) {
  // The VM has its own Array/Object prototypes, so normalise before deepEqual.
  return JSON.parse(JSON.stringify(await vm.runInContext("state()", context)));
}

(async () => {
  // The idle scan must ignore the active, pinned, and audible tabs, ask once,
  // then stash only the two genuinely idle tabs after the grace period.
  {
    const tabs = [
      makeTab(1, { active: true }),
      makeTab(2),
      makeTab(3),
      makeTab(4, { pinned: true }),
      makeTab(5, { audible: true }),
    ];
    const { context, state } = await boot(tabs);
    await run(context, "lastActive.set(2, Date.now() - 3600000); lastActive.set(3, Date.now() - 3600000); lastActive.set(4, Date.now() - 3600000); lastActive.set(5, Date.now() - 3600000);");
    await run(context, "scan()");
    let current = await snapshot(context);
    assert.deepEqual(
      current.pending.map((item) => item.id).sort(),
      [2, 3],
      "only unpinned, silent, inactive tabs become candidates",
    );
    assert.equal(state.notifications.length, 1, "one grouped notification");
    assert.match(state.notifications[0].message, /2 tabs will be stashed in 5 minutes/);
    await run(context, "scan()");
    assert.equal(state.notifications.length, 1, "a pending batch is only announced once");

    await run(context, "for (const [id] of pending) pending.set(id, Date.now() - 1);");
    await run(context, "scan()");
    current = await snapshot(context);
    assert.deepEqual(state.removed.sort(), [2, 3], "only the two idle tabs were closed");
    assert.deepEqual(
      current.stash.map((entry) => entry.title).sort(),
      ["Tab 2", "Tab 3"],
      "closed tabs are recoverable",
    );
    assert.equal(current.pending.length, 0);
    assert.deepEqual(
      tabs.map((tab) => tab.id),
      [1, 4, 5],
      "active, pinned, and audible tabs survive",
    );

    // Restoring puts the tab back and consumes the stash entry.
    const entryId = current.stash[0].id;
    await run(context, `restore(${JSON.stringify(entryId)})`);
    current = await snapshot(context);
    assert.equal(current.stash.length, 1, "restored entry is removed from stash");
    assert.equal(state.created.length, 1, "restore opened a tab");
    assert.match(state.created[0].url, /^https:\/\/example\.test\//);
  }

  // A tab with typed-into fields is protected even when it is otherwise idle.
  {
    const tabs = [makeTab(1, { active: true }), makeTab(2), makeTab(3), makeTab(4)];
    const { context, state } = await boot(tabs);
    await run(context, "dirty.add(2); lastActive.set(2, Date.now() - 3600000); lastActive.set(3, Date.now() - 3600000); lastActive.set(4, Date.now() - 3600000);");
    // Switching away and back must not make the dirty tab eligible.
    for (const listener of state.listeners.activated) listener({ tabId: 2 });
    await run(context, "scan()");
    const current = await snapshot(context);
    assert.deepEqual(
      current.pending.map((item) => item.id).sort(),
      [3, 4],
      "a tab with unsaved form input is never stashed",
    );
    assert.ok(!state.removed.includes(2));
  }

  // "Keep all" clears the prompt without closing anything.
  {
    const tabs = [makeTab(1, { active: true }), makeTab(2), makeTab(3)];
    const { context, state } = await boot(tabs);
    await run(context, "lastActive.set(2, Date.now() - 3600000); lastActive.set(3, Date.now() - 3600000);");
    await run(context, "scan()");
    assert.equal((await snapshot(context)).pending.length, 2);
    await run(context, "keepAll()");
    assert.equal((await snapshot(context)).pending.length, 0);
    await run(context, "scan()");
    assert.equal((await snapshot(context)).pending.length, 0, "keep resets the idle clock");
    assert.equal(state.removed.length, 0, "keepAll never closes a tab");
  }

  // If the browser blocks the notification we cannot ask, so nothing may be
  // closed later even if the grace deadline is reached.
  {
    const tabs = [makeTab(1, { active: true }), makeTab(2), makeTab(3)];
    const { context, state } = await boot(tabs, { notifyFails: true });
    await run(context, "lastActive.set(2, Date.now() - 3600000); lastActive.set(3, Date.now() - 3600000);");
    await run(context, "scan()");
    assert.equal((await snapshot(context)).pending.length, 0, "blocked prompt cancels the batch");
    await run(context, "scan()");
    assert.equal(state.removed.length, 0, "no tab is closed when the user was not asked");
  }

  // Expired stash entries are neither shown nor restorable after 15 days.
  {
    const tabs = [makeTab(1, { active: true })];
    const { context } = await boot(tabs);
    await run(context, "stash = [{ id: 'old', url: 'https://old.test', title: 'Old', expiresAt: Date.now() - 1 }]");
    assert.equal((await snapshot(context)).stash.length, 0, "expired stash entry is hidden");
    await run(context, "restore('old')");
    assert.equal((await snapshot(context)).stash.length, 0, "expired stash entry is not restorable");
  }

  console.log("idle-flow: all assertions passed");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
