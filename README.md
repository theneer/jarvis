# Jarvis

A Linux port of [Clicky](https://github.com/farzaa/clicky): an AI buddy that wanders your
desktop while you work. Hold a hotkey, talk, and it sees your screen, answers out loud, points at
what it means, and can actually operate the machine — including filling forms from your profile.

All model calls go through **OmniRoute** (`http://localhost:20128/v1`), so the key, the routing and
the fallbacks are the same ones the rest of this machine already uses. Explicit “ask Hermes …”
requests are delegated to the local **Hermes** agent instead; everything else stays on Jarvis’s
own vision loop.

```
cat (desktop) ──▶ mic ──▶ "hey jarvis" ──▶ endpoint ──▶ faster-whisper ──┐
                                                                         ├─▶ OmniRoute (vision + JSON) ──▶ piper voice
                                       screen (mss) ─────────────────────┘                            └──▶ X11 actions
```

Full design (architecture, boot/turn/autofill sequences, data model, test plan):
[`docs/TDD.md`](docs/TDD.md).

## How Jarvis compares with OpenAI Skydive and Freefall

Jarvis is a Linux desktop buddy, not a hosted product. The closest public
comparisons as of December 16, 2026 are **OpenAI Skydive** (OpenAI's live
computer-use interface in the ChatGPT macOS app) and **Freefall** (an
MIT-licensed voice-and-screen agent for macOS). Jarvis uses the same
act → fresh screenshot → check idea as Freefall, capped at 5 steps and 120
seconds per request.

| | Jarvis | OpenAI Skydive | Freefall |
|---|---|---|---|
| Source and cost | Source in this repo; you pay model or gateway usage. No license file yet | Closed; ChatGPT Pro from $100/month or Business Premium; uses ChatGPT and Codex limits | MIT; free code, you pay model usage, or run a local model |
| Platform | Linux X11; Wayland cannot click or type | macOS, inside the ChatGPT app | macOS 14 or later; Windows and Linux in preview |
| Models | OmniRoute model chain (Gemini and auto routes, plus OpenAI-compatible fallbacks); optional Hermes delegation | OpenAI models only (GPT-6 family) | Any model: OpenAI, Anthropic, Gemini, OpenRouter, local; separate fast decision model |
| Input | Always-on “hey jarvis” wake word, hold-to-talk hotkey, autofill hotkey | Type or speak in ChatGPT; live voice | Hold Ctrl+Space to talk, or type; optional local speech-to-text |
| Screen loop | Screenshot per turn; up to 5 steps and 120 s, with a fresh screenshot after each step | Continuous live video and audio stream; starts before you finish asking | Change-gated screen stream and partial speech; planner writes commands line by line; Live mode in preview |
| Desktop control | Real X11 mouse, keyboard, apps, terminal and browser; simple commands run locally | Click, type and navigate in Mac apps | Dry-run, Background (Accessibility), Drive and Guide modes; MCP server for other agents |
| Standout | Cat overlay that lives on the desktop, form autofill from your profile, memory, idle-window cleanup, Firefox tab extension, phone hub | Speed claims: over 10× faster, 17×/26× faster responses, about 5× faster on OSWorld 2.1; live annotations and drawings | Broad model choice, local speech and models, Private one-app mode, timing logs, MCP, four modes |
| Safety | Confirm risky actions, shell deny list and allow switch, protected-process skip, sensitive-field skip | Real-time safeguards; pauses before sends and deletes; user input takes priority; Esc twice stops | Safety gate, confirmation for irreversible actions, Esc twice, passwords never read; modes limit scope |
| Privacy | Screenshot goes to your configured gateway or model; wake word, speech-to-text, voice and profile stay local (Hermes receives text only) | Screen and audio not stored; may keep prompt transcript, screen summary and action record if safety checks flag a concern | Frames and voice go to your chosen provider; local models keep them on device; Private mode; no telemetry |

### Where Jarvis is ahead

- **Linux X11 support.** Skydive is macOS only. Freefall's Linux build is still
a preview.
- **Always-on desktop presence.** The cat lives on the desktop, listens for “hey
jarvis” and reacts to each state. Skydive and Freefall use a separate app window
or menu-bar companion.
- **Form autofill from a profile.** Jarvis has a dedicated hotkey and reads
the visible form. It skips fields that look sensitive or have no profile value.
- **Desktop housekeeping.** Jarvis can ask before closing idle, memory-heavy
windows. The Firefox extension handles idle tabs.
- **Local speech stack.** Wake word, speech-to-text and voice run on this
machine. No cloud key is needed for them.
- **Phone hub and Hermes handoff.** Jarvis can pair with the phone companion
and pass explicit “ask Hermes …” requests to the local Hermes agent.

### Where Jarvis trails

- **Real-time speed.** Jarvis works turn by turn: take a screenshot, ask a
model, act, then take another screenshot. Skydive streams the screen and voice
continuously. Jarvis has no OSWorld result and makes no claim to match
Skydive's speed.
- **Loop architecture.** Freefall streams commands as the planner writes them
and uses a fast decision model for small checks. Jarvis waits for a complete
JSON reply and has no separate decision model.
- **Control modes.** Jarvis has no dry-run, background or guide mode, and no
MCP server for other agents.
- **Platform reach.** Jarvis has no macOS or Windows client. Its Linux input
actions need X11.

### Bottom line

Jarvis is closer to a lightweight, Linux-first Freefall with an always-on cat
than to Skydive. It wins on desktop presence, form filling and local
speech. Skydive leads on speed and polish. Freefall leads on model choice,
control modes and platform reach.

Sources: [OpenAI, “Meet Skydive” (December 14, 2026)](https://openai.com/index/meet-skydive/)
and the [Freefall README (MIT, December 15, 2026)](https://github.com/walidboulanouar/freefall),
both accessed December 16, 2026. Speed and benchmark figures for Skydive are
OpenAI's own claims.

## Requirements

Already satisfied on this machine (checked by `jarvis doctor`):

| Piece | What it needs |
|---|---|
| Session | X11 (GNOME on Xorg). Wayland has no XTEST, so clicking/typing is impossible there |
| Input | `python-xlib`, `pynput` (installed into `.venv` by `install.sh`) |
| Screenshot | `mss` |
| Ears | `arecord` + faster-whisper `small` (model already cached) |
| Wake word | openWakeWord `hey_jarvis` (bundled with the package) |
| Voice | piper + `~/.piper/models/en_US-lessac-medium.onnx` |
| Playback | `ffplay` (or `aplay`) |
| Terminal actions | `gnome-terminal` (falls back to kgx / xfce4-terminal / konsole / xterm) |
| Brain | OmniRoute at `http://localhost:20128/v1` with a key |
| Hermes (optional) | `hermes` on `PATH` for “ask Hermes” delegations |

## Install

```bash
cd ~/jarvis
./install.sh          # venv, deps, config skeleton, key, doctor
```

`install.sh` reuses the OmniRoute key already in `~/market-agent/env.txt` and writes it to
`~/.config/jarvis/env` (mode 600). No key is stored in the repo.

## Fill in your profile

`~/.config/jarvis/profile.json` is the **only personal data Jarvis is allowed to type**. Leave a
field empty and Jarvis skips it and tells you it skipped it — it never invents values.

```json
{ "full_name": "...", "email": "...", "phone": "...", "city": "...", "linkedin": "..." }
```

Change it any time; it is re-read on every request.

## Run

```bash
./bin/jarvis run            # always-on daemon, cat roams the desktop
./bin/jarvis autostart      # start with the OS: systemd user unit + linger
./bin/jarvis autostart --status
./bin/jarvis autostart --remove
```

`autostart` writes `~/.config/systemd/user/jarvis.service`, enables it and turns on
`loginctl enable-linger`, so the user manager — and Jarvis — start when the **machine boots**, not
when you log in. It also deletes the old `~/.config/autostart/jarvis.desktop` entry; the unit covers
login too, and two daemons would fight over the microphone.

The unit runs `jarvis run --wait 900`: at boot there is no X server yet, so the daemon waits for
`/tmp/.X11-unix/X*` to appear and attaches to the session the moment the desktop does. It is
`Restart=always`, and a file lock in `~/.local/state/jarvis/daemon.lock` makes a second launch
(say, `./bin/jarvis run` while the service is up) exit with code 75 and a clear message instead of
opening a rival microphone.

Without systemd the command falls back to the per-login `~/.config/autostart` entry.

## What it remembers

Jarvis keeps facts in `~/.config/jarvis/memory.json`. It writes them itself, two ways:

- **You say so** — "remember my work email is rahul@corp.com", "note that I use zsh",
  "forget my old address". This is matched locally, so it works even when the model does not.
- **The model decides** a detail is durable — a preference, a project, how you like replies — and
  emits a `remember` action. Corrections become `forget old` + `remember new` in one turn.

On the next turn only the facts relevant to the sentence are sent (`memory.limit_items`,
`memory.limit_chars`), never the whole store, so memory costs tens of tokens instead of a growing
transcript. Passwords, keys and card numbers are excluded by the system prompt.

```bash
./bin/jarvis memory                          # list keys, text, usage
./bin/jarvis memory --add work_email me@corp.com
./bin/jarvis memory --forget work_email      # or any matching text
./bin/jarvis memory --clear
```

The file is plain JSON and re-read on every turn, so you can edit it by hand while the daemon runs.

### Wake word

**Fit it to your voice:** `./bin/jarvis calibrate --force` records 40 s (it stops the daemon,
then restarts it), scores each utterance, prints what it heard, and writes `threshold` /
`rms_threshold` into the config. Measured on this machine: the wake phrase scored **0.96** while
"what's on my screen?" and "open freebuff in a terminal" both scored **0.00**, so 0.85 was chosen.
Whisper mangled "Hi Jarvis" into "hecerves", which is why the acoustic model — not the transcript -
is the primary detector here.

Jarvis listens all the time. Two detectors run together:

1. **The acoustic model** — [openWakeWord](https://github.com/dscripka/openWakeWord)'s bundled
   `hey_jarvis` model, scored locally every 80 ms (no cloud, no key). Fires instantly at ≥ 0.9.
2. **A speech fallback** — every quiet utterance is transcribed and regex-matched, so anything the
   model misses still works: **"hey / hi / hello / ok / yo / namaste / are + jarvis"**, a bare
   **"jarvis"**, or just **"hi"** / **"hello"**. It also catches "jarvis" when Whisper mangles
   the vowels. Costs ~1 s of extra latency, only when the model did not already fire.

Say it, wait for the blip and the green cat, then speak normally — it stops on its own after
~0.65 s of silence. A steady fan or hum also ends the utterance once it is clearly quieter than
your voice, so noise does not hang the mic open. If you say the whole thing in one breath
("Hey Jarvis, open freebuff"), the request is answered without asking again.

Tuning lives in `~/.config/jarvis/config.json → voice.wake_word`:

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `true` | `false` = hotkey only |
| `threshold` | `0.85` | acoustic trigger; below it the speech fallback decides |
| `phrase_fallback` | `true` | transcribe idle utterances and match the phrase |
| `allow_bare_greeting` | `true` | a plain "hi" / "hello" also wakes it |
| `rms_threshold` | `0.005` | minimum speech floor; the live gate works in dBFS |
| `margin_db` | `12` | speech must be this many dB above room noise |
| `min_db` | `-45` | absolute speech floor in dBFS |
| `noise_escape_ms` | `750` | steady noise this long ends the command |
| `noise_escape_db` | `10` | noise must sit at least this far below peak speech |
| `noise_steady_db` | `6` | noise counts as steady within this dB range |
| `debug` | `false` | log every idle transcript |
| `patience` | `2` | consecutive frames over threshold before firing |
| `silence_ms` | `650` | quiet that ends your sentence |
| `no_speech_timeout_ms` | `5000` | give up if you say nothing after the wake |
| `max_command_ms` | `15000` | hard cap per request |
| `chime` | `true` | blip when the wake word lands |

Memory lives under `memory` in the same file: `enabled`, `max_facts` (40), `limit_items` (6) and
`limit_chars` (320) — the last two bound what a single turn may add to the prompt.

Hotkeys stay as a fallback:

| Hotkey | What it does |
|---|---|
| `Ctrl+Alt+Space` | hold to talk, release to send. A quick tap latches; tap again to send |
| `Ctrl+Alt+F` | autofill the form currently on screen from your profile |

The cat wanders the desktop on its own, picking targets and walking to them with the matching
direction frames. Only the cat itself is clickable — the rest of its transparent window passes
clicks through. Click it for a happy wiggle, floating hearts, and a purr in the bubble. Set
`follow_cursor` to `true` to make it trail the pointer again, or `interactive` to `false` to make
it purely decorative. Its animation follows the same state machine as Jarvis:

| State | Cat frame | Halo |
|---|---|---|
| Idle | sitting `idle` | cyan |
| Listening | alert ears | green |
| Thinking | grooming loop | amber |
| Speaking | sitting, gentle bob | cyan |
| Acting | purposeful walk | blue |
| Error | tired cat | red |
| Resting | curled asleep after a long still spell | dimmed |
| Petting | happy wiggle with floating hearts | pink |

`"style"` defaults to `"cat"` (oneko sprites). `"kitten3d"` is an optional experimental
renderer for [`assets/kitten/kitten.glb`](assets/kitten/); `"orb"` restores the old glowing
sphere.

Answers appear in a bubble next to it and are voiced at the same time. When idle, the
cat nudges you to drink water every 45 minutes and gives an hourly stretch/eyes/breath
check-in. These are gentle reminders, not medical advice, and never interrupt an answer.
Configure both in `~/.config/jarvis/config.json`:

```json
{
  "overlay": {
    "style": "cat",
    "follow_cursor": false,
    "interactive": true,
    "cat_size": 72,
    "sleep_after_s": 45,
    "water_reminder_minutes": 45,
    "water_message": "Water break? 💧",
    "health_reminder_minutes": 60,
    "health_message": "Quick check-in: stretch, rest your eyes, and take a breath. 🌿"
  }
}
```

Set either `water_reminder_minutes` or `health_reminder_minutes` to `0` to turn that
reminder off; `sleep_after_s: 0` disables naps. The cat also checks system health on
startup and turns red with the specific problem if the gateway, microphone, playback,
or cat asset is missing; otherwise it says
“Systems ready.” Set `follow_cursor` to `true` if you want the old mouse-following
behaviour back.
`jarvis doctor` still prints the full diagnosis.

The cat is not just dragged around: it chooses roaming targets, dashes (zoomies),
pounces, grooms, scratches, sleeps, and leaves a little dust when it lands. When an
idle-cleanup prompt is active it turns into a tiny bandit and dashes to the target
with a tab icon; a successful close triggers hearts.

## Idle cleanup

Jarvis can watch for memory-hungry windows you have stopped using and ask before
closing them. It handles **desktop windows**; a companion Firefox extension handles
**individual tabs**, because X11 cannot enumerate tabs inside a browser window.

### Desktop windows

Every minute the daemon scans normal X11 windows (`_NET_CLIENT_LIST`), sums the
resident memory of each window's process tree, and starts an idle clock. A window
becomes a candidate when it has been idle and over the memory floor:

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `true` | run the watcher in `jarvis run` |
| `min_memory_mb` | `500` | only windows at or above this RSS are considered |
| `idle_minutes` | `10` | how long the window must be untouched |
| `confirm_minutes` | `5` | how long Jarvis waits after asking |
| `reply_window_s` | `30` | how long a bare “yes”/“no” is accepted without the wake word |
| `snooze_minutes` | `30` | silence after you say “no” |
| `check_interval_s` | `60` | scan period |
| `allow_terminals` | `true` | include terminal windows (busy shells are still skipped) |
| `allow_browsers` | `false` | opt in to closing a **whole** browser window |

When a candidate is found the cat dashes over, shows a bubble, and speaks:

> “LibreOffice document is using about 1.2 GB and has been idle for 12 minutes. Should I close it?”

For the next 30 seconds, answer **“yes”**, **“close it”**, or **“go ahead”** to close it
now, or **“no”**, **“keep it”**, or **“not now”** to leave it alone for 30 minutes — no
wake word needed. After that, use “hey Jarvis” if you want to answer late. If you do not
reply, Jarvis closes the window after five minutes. If you click or type in the window
during those five minutes, the prompt is cancelled and the window stays open.

Safety rules are re-checked at every step, not only when the question is asked:

- the currently focused window is never a candidate;
- terminals with a running job and windows whose process tree contains Jarvis,
  OmniRoute, Hermes, Freebuff, or another protected process are skipped;
- titles marked as having unsaved work (for example `*` or `[Modified]`) are skipped;
- closing uses `WM_DELETE_WINDOW` / `_NET_CLOSE_WINDOW`, never `kill`, so an app can
  still show “save before closing?”;
- a window that survives the close is reported instead of being forced.

`allow_browsers` is `false` by default because closing a browser window closes every
tab in it. Use the tab extension below for browser cleanup. Set it to `true` only if
you want the whole-window prompt as well.

Configuration lives under `idle_cleanup` in `~/.config/jarvis/config.json`:

```json
{
  "idle_cleanup": {
    "enabled": true,
    "min_memory_mb": 500,
    "idle_minutes": 10,
    "confirm_minutes": 5,
    "reply_window_s": 30,
    "snooze_minutes": 30,
    "allow_terminals": true,
    "allow_browsers": false
  }
}
```

### Browser tabs (TabBandit-style companion)

The extension in [`browser-extension/`](browser-extension/) adds tab-level cleanup:

- tracks activity per tab and ignores the active tab, pinned tabs, audible tabs, and
  tabs with text typed into a form;
- after 30 minutes idle (configurable), asks once through a Firefox notification;
- if you do not respond or use the tab, waits five minutes and then closes only those
  idle tabs;
- stashes their URL and title for 15 days and restores them from the toolbar popup;
- does everything locally — no browsing data leaves the machine.

Install it temporarily in Firefox:

1. Open `about:debugging#/runtime/this-firefox`.
2. Choose **Load Temporary Add-on…**.
3. Select `~/jarvis/browser-extension/manifest.json`.

Firefox removes temporary add-ons when it restarts. For a permanent install, sign the
built extension through addons.mozilla.org or load it in a Firefox build that permits
unsigned extensions. The extension passes `npx web-ext lint` with no errors or warnings.

Because the extension is a separate process, it uses a Firefox notification rather than
Jarvis's voice and cat. The desktop and tab paths are deliberately independent: Jarvis
never closes a browser window unless `allow_browsers` is explicitly enabled.

## Speed

Measured on this machine, from the log line `jarvis: startup ready in …`:

| | before | after |
|---|---|---|
| Cat ready after launch | 2.95 s | **0.34 s** |
| of which building the app | 2.27 s | 0.04 s |

- `import openwakeword` alone costs ~1.7 s (onnxruntime). It used to happen in the constructor; now
the model is found and loaded on a background thread while the microphone opens.
- Whisper is loaded in the background as before, so the first question is not the slow one.
- The screenshot is taken in parallel with transcription rather than after it.
- A turn carries only the relevant facts, the filled-in profile fields and four short turns of
history: ~29% less prompt text than before (1167 → 825 chars on a representative turn, ≈85 tokens
off every request).

## Examples that work today

- "Hey Jarvis, what is this error?" — sees the screenshot, points at the error, explains it out loud.
- "Open freebuff in a terminal." — opens a terminal and runs it.
- "Autofill this form." — reads the visible form and fills every field it can match.
- "Fill the email with rahul@example.com." — clicks the field and types it.
- "Open the docs for pydantic." — opens the URL.
- "Search this in the browser" — types into the focused search box.
- "Ask Hermes to draft a short reply to this email." — hands the request to Hermes and speaks its answer.
- "Use Hermes to summarize ~/notes/today.md." — delegated one-shot, no screenshot needed.

## CLI

```bash
./bin/jarvis doctor                     # gateway, key, models, memory, autostart, mic, voice, X11
./bin/jarvis ask "what is on my screen"  # one shot, no microphone
./bin/jarvis ask --dry-run --autofill    # show the fill plan without touching the mouse
./bin/jarvis ask --tts "say this out loud"
./bin/jarvis hermes "summarize ~/notes/today.md"  # one-shot through Hermes
./bin/jarvis memory                     # what it learned about you
```

`test/form.html` is a local form used to verify autofill end to end:

```bash
firefox ~/jarvis/test/form.html &
./bin/jarvis ask --autofill
```

## Using Hermes

Say **“ask Hermes to …”**, **“use Hermes for …”**, or start with **“Hermes, …”**. Jarvis runs the
installed `hermes -z` one-shot, shows “Asking Hermes…”, and speaks the final answer. That path uses
Hermes’s own model, tools, skills and memory; Jarvis’s screenshot and desktop actions are untouched.

```bash
./bin/jarvis hermes "summarize ~/notes/today.md"
```

The bridge is configured in `~/.config/jarvis/config.json`:

```json
"hermes": {
  "enabled": true,
  "binary": "hermes",
  "cwd": "~",
  "timeout_s": 120
}
```

Delegated work runs in `cwd`; point it at a project if Hermes should edit there. This is text-only
(Hermes does not receive Jarvis’s screenshot), and normal questions never start Hermes.

## How the model is called

`config.json → gateway.models` is walked in order, one attempt each, 15 s per attempt and 45 s
total:

1. `gemini/gemini-3-flash-preview` (≈4 s with a screenshot in the test here)
2. `auto/best-chat`
3. `gemini/gemini-3.7-flash`
4. `auto/vision`

A reply is only accepted if it parses as JSON and carries `say` or `actions`; empty or prose
replies fall through to the next model. A route that times out is moved to the end of the chain
for 3 minutes, so one dead upstream does not slow each turn. This matters on OmniRoute: some
routes hang or answer `429`.

Coordinates are **normalised 0-1000**, not pixels. Gemini emits that space natively; treating its
numbers as screenshot pixels made every click land one field off.

## Safety

- `actions.allow_shell` gates `shell`/`terminal`; `deny_patterns` refuses `rm -rf /`, `mkfs`, `dd`,
  `shutdown`, fork bombs, etc. even with it on.
- Risky actions stop and ask yes/no before running: delete or system-changing shell commands,
  `sudo`, piping downloads into a shell, `git reset --hard`, `rm`, killing processes, typed text
  with line breaks, and delete/send shortcuts. Set `actions.confirm_risky` to `false` to disable.
  `actions.confirm_timeout_s` (30) controls how long the question waits.
- Passwords, OTPs, card, bank, Aadhaar and API-key values are not stored with `remember`, and
  `fill_form` skips fields whose label looks sensitive.
- Destructive requests are refused in speech instead of executed.
- `open_url` only accepts `http(s)`.
- Simple commands run locally without a model call: scroll, page up/down, tabs, back/forward,
  reload, undo/redo, copy/paste/select all, find, zoom, click/double/right click, typing a short
  phrase, `press ctrl+l`, and opening allowlisted apps. Ambiguous or multi-step requests still go
  to the model. Set `actions.instant_commands` to `false` to turn this off.
- The cat never takes keyboard focus. Only the cat's body is an input region; clicks anywhere
  else pass through to the app underneath.
- Hermes delegation is opt-in per utterance and runs `hermes -z`, which bypasses Hermes’s
  interactive approvals. It is a full agent path; set `hermes.enabled` to `false` to remove it.

## If it does not hear you

1. `./bin/jarvis wake --seconds 15` — a live meter. It prints detections and the peak score, and
   tells you whether the problem is the mic or the threshold. `./bin/jarvis calibrate --force`
   fits both thresholds to your actual voice.
2. `./bin/jarvis doctor` — check `mic gain`. A muted control is silent, not quiet, and an
   over-driven one turns the mic's own hiss into "speech" (that happened here at 100% + boost:
   ambient RMS 0.21, so nothing ever looked like silence). Jarvis now sets `Capture 70%` and zero
   boost at startup; override with `voice.mic_gain_percent`.
3. `~/.local/state/jarvis/voice.json` is a once-a-second heartbeat — `mode`, `rms`,
   `noise_db`, `speech_gate_db`, `noise_escape_ms`, `peak_recent`, `busy`. If `noise_db` is high
   while the room is quiet, the mic gain is too high.
4. Log: `tail -f ~/.local/state/jarvis/jarvis.log`. Every wake, capture and action is logged.

A capture device that hands over digital silence forever is detected (5 s of zeros) and reopened
automatically, and a wedged turn releases the microphone after 90 s — both were ways Jarvis could
silently go deaf mid-session.

## Known limits

- X11 only. On a Wayland session, capture and speech still work but typing/clicking does not.
- Form filling covers text inputs and textareas. Dropdowns, file uploads, checkboxes, date pickers
  and CAPTCHAs are pointed at and reported, not filled.
- Non-ASCII text (Devanagari, emoji) is pasted through the clipboard because XTEST cannot type it
  directly; this needs the target app to accept `Ctrl+V`.
- Pointing is only as accurate as the model's read of the screenshot; it moves the real cursor, so
  turn `overlay.move_cursor_to_point` off if you dislike that.
- The Hermes bridge is text-only and does not pass the screenshot, so screen questions should stay
  with Jarvis. Hermes’s answer is spoken as-is; long or code-heavy answers are read aloud.
