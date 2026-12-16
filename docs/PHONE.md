# The phone

Jarvis is one brain and two bodies. The desktop is this machine. The phone is a
second body that talks to the desktop over one port.

The split is deliberate:

* **The laptop decides.** It has the model, the memory, your calendar, the files.
* **The phone acts and reports.** It reads its own screen as text, taps a button
  by label, types, speaks, and says what happened.
* **The phone never holds the API key.** It holds one device token, which you
  can revoke by deleting `~/.config/jarvis/device-token` and restarting.

Nothing the phone can do is invented here: the protocol shape is A2A 1.0 (agent
card, task states, artifacts) on a private binding, because a phone on mobile
data cannot accept an inbound connection.

## What is already built

| Piece | File |
|---|---|
| Peer registry, task store (A2A states), device link | `jarvis/devices.py` |
| Hub: agent card, task API, phone inbox, `/turn` | `jarvis/server.py` |
| The phone agent (stdlib only, Termux) | `phone/jarvis_phone.py` |
| Routing: an action with `"device": "<phone>"` | `jarvis/actions.py` |

## 1. Let the hub be reachable on your LAN

```bash
# ~/.config/jarvis/config.json  ->  "hub": {"bind": "0.0.0.0", "port": 8765}
systemctl --user restart jarvis          # or: jarvis run
```

Check it:

```bash
curl -s http://127.0.0.1:8765/.well-known/agent-card.json | head -20
jarvis phone token          # prints the URL, the token and the exact phone command
```

The agent card is the only unauthenticated route. Everything else needs
`Authorization: Bearer <token>`.

## 2. Prepare the phone

Install from **F-Droid**, not the Play Store (the Play build of Termux is stale):

* Termux
* Termux:API (the app *and* the package — both are needed for TTS and clipboard)

```bash
pkg update && pkg install python termux-api
```

Then copy `phone/jarvis_phone.py` over (Syncthing, `scp`, or paste it into
`nano`). Pair it:

```bash
python jarvis_phone.py setup http://192.168.1.12:8765 <token> pixel
python jarvis_phone.py status        # should list termux/uiautomator support
termux-wake-lock                     # stop Android from freezing the loop
python jarvis_phone.py agent
```

`agent` long-polls the laptop. Kill it with ctrl-c; the laptop sees the device
go offline within ~90 s.

## 3. Drive it from the laptop

```bash
jarvis phone status
jarvis phone read                                  # the screen as text
jarvis phone task '{"type":"tap_text","label":"Install now"}'
jarvis phone task '{"type":"key","key":"BACK"}'
jarvis phone task '{"type":"open_url","target":"https://example.com"}'
jarvis phone ask "am I free at 4pm?"               # a turn on the laptop brain
```

The same thing by voice: *"jarvis, on my phone, accept the update prompt."* The
model sees a `DEVICES:` line, adds `"device": "pixel"` to the action, and the
action is forwarded instead of executed locally.

## What the phone can do

| Action | Notes |
|---|---|
| `read_screen` | `uiautomator` tree, compressed to one line per interactive node |
| `tap_text` | matches `text` or `content-desc`, taps the node centre — never a coordinate |
| `tap` / `swipe` / `key` | fallbacks when an app exposes no labels |
| `type` | clipboard paste for anything long or non-ASCII; `input text` only for short ASCII |
| `open_app` / `open_url` | `monkey` / `am start` |
| `speak` / `notify` / `battery` | Termux:API |

Actions that cannot be undone (`send_message`, `uninstall`, `call`, `delete`,
`pay`) come back as `INPUT_REQUIRED` with a question instead of happening.

## Limits worth knowing before you rely on it

* **The screen must be on and unlocked.** The agent can wake the display but it
  cannot type a PIN. "Phone on the desk, unlocked" is the supported posture.
* **Flutter/WebView apps may expose nothing.** Then there is no label to tap, and
  the agent says so rather than guessing a pixel.
* **No always-listening.** Android kills background processes; Termux plus a wake
  lock survives hours, not a reboot. A real foreground-service app is the only
  fix, and that is a separate project.
* **Bixby is not usable for this.** There is no way to send it a command and no
  result to read back, so it cannot be part of a verify loop.
* **LAN only for now.** Away from home needs Tailscale on both ends; do not port
  forward this thing to the internet.

## Known gaps (next steps, in order)

1. **No scheduler yet.** Everything is asked for. Routines ("every morning at
   08:30 check the commute") are the next build.
2. **No model proxy on the hub.** The phone currently needs no brain; the day it
   has to reason on its own, it gets one route with its own token budget.
3. **No offline replay.** A task that arrives while the laptop is down is lost.
   The plan is memorised action sequences, not a local model.
4. **Single device.** The mailbox is per-device; a second phone would just pair
   with its own id.
