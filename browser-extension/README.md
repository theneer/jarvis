# Jarvis Bandit — Firefox tab cleanup

A small, local companion to Jarvis. It watches browser tabs that you have stopped using,
asks before doing anything, and stashes them after a five-minute grace period.

Jarvis itself can only see X11 windows, not tabs. This extension adds the tab-level
behaviour without closing the browser window.

## What it does

- Tracks activity per tab: activation, URL changes, and form input.
- Never selects the active tab, pinned tabs, audible tabs, discarded tabs, or a tab with
  text typed into a field.
- When at least two eligible tabs have been idle for 30 minutes, shows **one** Firefox
  notification listing them.
- If you do not respond or use those tabs, waits five minutes and closes only those tabs.
- Saves the URL, title, and favicon in a 15-day stash before closing. Restore any entry
  from the toolbar popup.
- Keeps everything in `browser.storage.local`. There is no account, sync, telemetry, or
  network request.

Clicking the notification opens the popup without closing anything early. Closing the
notification is treated the same as not answering: the grace timer continues. If Firefox
blocks the notification or it cannot be shown, the batch is cancelled and nothing closes —
no ask means no cleanup.

## Install (temporary)

1. Open `about:debugging#/runtime/this-firefox` in Firefox.
2. Choose **Load Temporary Add-on…**.
3. Select this folder's `manifest.json`.

Firefox removes temporary add-ons on restart. For a permanent install, build and sign the
extension through [addons.mozilla.org](https://addons.mozilla.org/developers/), or load it
in a Firefox build that permits unsigned extensions.

Build a zip for signing:

```bash
npx web-ext build --source-dir browser-extension --artifacts-dir dist
```

Validate the manifest and scripts:

```bash
npx web-ext lint --source-dir browser-extension
node test/extension-idle-flow.js
node --check browser-extension/background.js
node --check browser-extension/content.js
node --check browser-extension/popup.js
node --check browser-extension/options.js
```

## Settings

Open the extension's **Options** page:

| Setting | Default | Meaning |
|---|---|---|
| Enabled | on | pause all tab cleanup |
| Idle minutes | 30 | how long a tab must be untouched |
| Grace minutes | 5 | how long to wait after the notification |
| Minimum idle tabs | 2 | do not nag for a single tab |
| Stash days | 15 | how long closed tabs remain restorable |
| Notify | on | show the Firefox notification |

The extension uses its own Firefox notification rather than Jarvis's voice and cat,
because the browser add-on and the Jarvis process do not share a bridge. Jarvis's desktop
watcher leaves browser windows alone by default (`idle_cleanup.allow_browsers: false`), so
the two cleanup paths do not race each other.

## Files

| File | Purpose |
|---|---|
| `manifest.json` | Manifest V2 add-on definition and permissions |
| `background.js` | Per-tab activity, idle scan, notification, grace timer, stash, restore |
| `content.js` | Marks a tab dirty when you type into a field |
| `popup.html` / `popup.js` / `style.css` | Stash list and restore controls |
| `options.html` / `options.js` | Settings |
| `icon-48.png` / `icon-96.png` | Cat-bandit toolbar icons |
