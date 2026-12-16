const api = typeof browser !== "undefined" ? browser : chrome;

const els = {
  subtitle: document.getElementById("subtitle"),
  pendingSection: document.getElementById("pending-section"),
  pendingList: document.getElementById("pending-list"),
  countdown: document.getElementById("countdown"),
  stashList: document.getElementById("stash-list"),
  stashCount: document.getElementById("stash-count"),
  empty: document.getElementById("empty"),
  keep: document.getElementById("keep"),
  stash: document.getElementById("stash"),
  options: document.getElementById("options"),
  status: document.getElementById("status"),
};

function minutesLeft(ms) {
  if (ms <= 0) return "closing";
  const minutes = Math.floor(ms / 60000);
  const seconds = Math.floor((ms % 60000) / 1000);
  return minutes > 0 ? `${minutes}m ${String(seconds).padStart(2, "0")}s` : `${seconds}s`;
}

function text(tag, value, className) {
  const node = document.createElement(tag);
  node.textContent = value;
  if (className) node.className = className;
  return node;
}

function renderPending(pending) {
  els.pendingList.replaceChildren();
  const hasPending = pending.length > 0;
  els.pendingSection.classList.toggle("hidden", !hasPending);
  els.keep.disabled = !hasPending;
  els.stash.disabled = !hasPending;
  if (!hasPending) return;

  const soonest = Math.min(...pending.map((item) => item.leftMs));
  els.countdown.textContent = minutesLeft(soonest);
  for (const item of pending) {
    const row = document.createElement("div");
    row.className = "row";
    const body = document.createElement("div");
    body.className = "row-body";
    body.append(text("div", item.title || "Untitled tab", "title"));
    body.append(text("div", `stashes in ${minutesLeft(item.leftMs)}`, "meta"));
    row.append(body);
    els.pendingList.append(row);
  }
}

function renderStash(stash) {
  els.stashList.replaceChildren();
  els.stashCount.textContent = String(stash.length);
  els.empty.classList.toggle("hidden", stash.length > 0);
  for (const entry of stash) {
    const row = document.createElement("div");
    row.className = "row";
    if (entry.favIconUrl) {
      const icon = document.createElement("img");
      icon.src = entry.favIconUrl;
      icon.alt = "";
      icon.className = "favicon";
      icon.onerror = () => icon.remove();
      row.append(icon);
    }
    const body = document.createElement("div");
    body.className = "row-body";
    body.append(text("div", entry.title || entry.url, "title"));
    body.append(text("div", entry.url, "meta url"));
    row.append(body);
    const restore = text("button", "Restore", "button tiny");
    restore.type = "button";
    restore.addEventListener("click", async () => {
      restore.disabled = true;
      await render(await api.runtime.sendMessage({ type: "restore", id: entry.id }));
      els.status.textContent = "Restored.";
    });
    row.append(restore);
    els.stashList.append(row);
  }
}

function render(state) {
  if (!state) return;
  const pending = state.pending || [];
  els.subtitle.textContent = state.settings && !state.settings.enabled
    ? "Paused in settings."
    : pending.length
      ? `${pending.length} idle tab${pending.length === 1 ? "" : "s"} waiting.`
      : "Watching for forgotten tabs.";
  renderPending(pending);
  renderStash(state.stash || []);
}

async function refresh() {
  try {
    render(await api.runtime.sendMessage({ type: "state" }));
  } catch (_) {
    els.status.textContent = "Jarvis Bandit is waking up…";
  }
}

els.keep.addEventListener("click", async () => {
  render(await api.runtime.sendMessage({ type: "keepAll" }));
  els.status.textContent = "Keeping all tabs.";
});

els.stash.addEventListener("click", async () => {
  render(await api.runtime.sendMessage({ type: "stashNow" }));
  els.status.textContent = "Stashed.";
});

els.options.addEventListener("click", () => api.runtime.openOptionsPage());

refresh();
setInterval(refresh, 5000);
