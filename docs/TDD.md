# Jarvis — Technical Design Document (TDD)

| Field | Value |
|---|---|
| Status | Implemented, running as a systemd user service on this machine |
| Scope | Voice assistant that sees the screen, answers, and drives X11 input |
| Runtime | Python 3, `.venv`, X11 (GNOME on Xorg) — Wayland is unsupported on purpose |
| Model access | OmniRoute at `http://localhost:20128/v1` (vision + JSON replies) |
| Doc owner | Jarvis maintainers |
| Last verified | Idle cleanup + browser-tab companion; autofill end-to-end on `test/form.html` (5 fields, see §10) |

Diagrams are Mermaid: they render on GitHub/GitLab, in VS Code with the Markdown preview,
or by pasting a block into <https://mermaid.live>. No build step, no generated assets.

---

## 1. Goals and non-goals

**Goals**

1. **Start with the OS**, not with a login shell: the daemon is alive before anyone opens a
   terminal, and waits for X instead of dying when X is not up yet.
2. **Be fast and cheap per turn**: no wasted tokens (memory and history are filtered and capped),
   and no wasted seconds (wake model loads in the background, screenshot overlaps transcription).
3. **Remember facts** about the user without being told twice, and use them when relevant only.
4. **Fill forms** from the stored profile on the screen the user is actually looking at.
5. **Stay out of the way**: a click-through cat that never takes focus, never steals a click;
   it animates Jarvis's state, plays on its own, and reminds the user to drink water.
6. **Reclaim idle memory safely**: ask before closing an idle window, cancel if it is used,
   and never kill a process. Tab-level cleanup belongs to a browser companion.

**Non-goals**

- Wayland support (no XTEST → no synthesised clicks/keystrokes).
- Multi-user or remote operation; this is a single-user desktop buddy.
- A GUI settings app. Configuration is a JSON file plus a small CLI.
- Enumerating browser tabs through X11. Tabs are internal to the browser; the companion
  extension handles them.

---

## 2. System context

```mermaid
flowchart LR
    user(["User"])
    mic["Microphone"]
    screen["X11 screen"]
    jarvis["Jarvis daemon<br/>jarvis run"]
    route["OmniRoute gateway<br/>localhost:20128/v1"]
    model["Vision-capable model<br/>gemini-3.8-flash-low + fallbacks"]
    x11["X11 input<br/>XTEST"]

    user -- "hey jarvis / Ctrl+Alt+Space" --> mic
    mic --> jarvis
    screen -- "JPEG screenshot<br/>1100px wide" --> jarvis
    jarvis -- "system + user message<br/>+ image" --> route --> model
    model -- "JSON: say / actions" --> route --> jarvis
    jarvis -- "click, type, key, scroll" --> x11 --> user
    jarvis -- "speech + bubble + cat state" --> user
```

Everything crosses one boundary — OmniRoute — so the API key, routing and model fallbacks
are shared with the rest of the machine. Jarvis holds no provider credentials of its own.

---

## 3. Component design

```mermaid
flowchart TB
    subgraph entry["Entry points"]
        cli["__main__.py<br/>run · doctor · autostart · memory · ask · wake · calibrate"]
        svc["systemd user unit<br/>jarvis.service"]
    end

    subgraph core["Core orchestration"]
        app["app.py<br/>Jarvis.turn"]
        voice["voice.py<br/>hold-to-talk loop"]
        wake["wake.py<br/>openwakeword + phrase fallback"]
        hot["hotkeys.py<br/>global hotkeys"]
    end

    subgraph io["Perception and output"]
        audio["audio.py<br/>mic, RMS, beeps"]
        stt["stt.py<br/>faster-whisper"]
        tts["tts.py<br/>piper"]
        scr["screen.py<br/>mss capture, coord normalise"]
        ovl["overlay.py<br/>oneko cat + bubble"]
    end

    subgraph reason["Reasoning"]
        brain["brain.py<br/>model chain, JSON validation"]
        prompt["prompt.py<br/>system prompt, message builder"]
        mem["memory.py<br/>fact store"]
        cfg["config.py<br/>defaults, deep merge, profile"]
    end

    subgraph act["Actuation"]
        ex["actions.py Executor<br/>allow-list + deny patterns"]
        x["actions.py X11<br/>XTEST, clipboard, window info"]
        idle["idle.py<br/>window scan · safety · graceful close"]
    end

    svc --> cli --> app
    hot --> voice --> app
    wake --> voice
    app --> audio --> stt --> app
    app --> scr
    app --> prompt
    prompt --> mem
    prompt --> cfg
    app --> brain --> prompt
    app --> ex --> x
    app --> idle
    app --> ovl
    app --> tts
```

| Module | Responsibility | Key API |
|---|---|---|
| `__main__.py` | CLI, single-instance lock (exit **75**), display adoption (`--wait`), systemd install | `cmd_run`, `cmd_autostart`, `cmd_memory`, `cmd_ask` |
| `app.py` | One turn: wake → record → transcribe → screenshot → think → act → speak; per-turn profile reload; local "remember/forget" | `Jarvis.turn()`, `_grab()` |
| `voice.py` | Push-to-talk and wake-word loop, endpointing, latch behaviour | `VoiceLoop.run()` |
| `wake.py` | Wake model discovery + lazy load, `warm()` thread, threshold/patience | `WakeWord.path`, `.warm()` |
| `audio.py` | Mic capture, gain, RMS, silence detection, cue beeps | `Mic`, `beep()` |
| `stt.py` | faster-whisper transcription (`small`, CPU) | `transcribe()` |
| `tts.py` | piper synthesis and playback | `speak()` |
| `screen.py` | mss capture of one monitor, JPEG encode, `to_norm` (0–1000, clamped) | `capture()`, `Shot.to_norm` |
| `brain.py` | Model chain with per-attempt timeout, JSON extraction, validation, latency | `Brain.think()` |
| `prompt.py` | System contract, user message (screen, window, profile, memory, history) | `build_user_message()` |
| `memory.py` | Durable facts, dedupe, prune, relevance-filtered recall, utterance capture | `Memory.add/forget/recall/render` |
| `actions.py` | Action execution and safety net; X11 primitives | `Executor.run()`, `X11.*` |
| `idle.py` | Idle-window discovery by RSS/process tree, safety re-checks, graceful EWMH close | `IdleWatcher.scan/still_safe/close_window` |
| `overlay.py` | Click-through GTK/cairo indicator: oneko sprite cat, bubble, state colours | `Overlay.set_state()`, `_draw_sprite_cat()` |
| `config.py` | Defaults, deep merge with user file, profile load | `load_config()`, `load_profile()` |
| `browser-extension/` | Firefox companion: per-tab idle tracking, notification, 15-day stash | `background.js`, `popup.js` |

---

## 4. Boot and lifecycle

The earliest a GUI app can run is when the session's X server exists. A systemd **user** unit
with **linger** starts it at boot, before any login shell; the daemon then waits for `DISPLAY`.

```mermaid
sequenceDiagram
    autonumber
    participant boot as systemd (boot)
    participant unit as jarvis.service (user)
    participant main as __main__.cmd_run
    participant lock as daemon.lock
    participant x as X server
    participant app as Jarvis daemon

    boot->>unit: default.target reached (linger = yes)
    unit->>main: ExecStart bin/jarvis run --wait 900
    main->>lock: flock exclusive
    alt lock held by a live daemon
        main-->>unit: exit 75
        Note over unit: RestartPreventExitStatus=75<br/>no restart loop, no duplicate overlay
    else lock acquired
        main->>x: poll XOpenDisplay until :0/:1 answers
        x-->>main: display ready
        main->>app: start overlay, hotkeys, voice loop, idle watcher
        main-->>unit: log "startup ready in 0.32s"
    end
    Note over unit: Restart=always, RestartSec=2
```

Design notes

- **Single instance**: `flock` on `~/.local/state/jarvis/daemon.lock`; the duplicate exits `75`,
  which `RestartPreventExitStatus` excludes from restart, so a second launch cannot flap.
- **Cold start cost** was 2.95 s and is now **0.32–0.34 s**. Wins, in order: deferring
  `import openwakeword` (~1.7 s) to a background `warm()` thread, importing `mss`/X only where
  used, and starting the hotkey listener before the wake model is ready.
- **Autostart is installed by the app**, not by hand: `jarvis autostart` writes the unit,
  enables it, and turns on linger; `--status` and `--remove` verify and undo.

---

## 5. Turn flow

```mermaid
sequenceDiagram
    autonumber
    participant u as User
    participant hk as hotkeys/voice
    participant a as Jarvis.turn
    participant s as screen
    participant stt as stt
    participant p as prompt
    participant b as brain
    participant e as Executor
    participant o as overlay/tts

    u->>hk: hold Ctrl+Alt+Space (or "hey jarvis")
    hk->>a: utterance audio
    a->>s: capture active-window monitor (parallel thread)
    a->>stt: transcribe
    stt-->>a: text
    a->>p: build_user_message(text, shot, profile, memory, 4 history turns)
    p-->>a: system + text + JPEG
    a->>b: think()
    b-->>a: {say, point, actions, because, model}
    a->>o: state = thinking -> acting -> speaking
    a->>e: run(actions, shot)
    e-->>a: "clicked" / "typed" / "filled 5 field(s)"
    a->>o: speak(say) + bubble
    a->>a: capture "remember ..." facts locally
```

Key choices

- **The screenshot starts before transcription finishes** (background thread), so capture
  latency hides under STT instead of adding to it.
- **Coordinates are normalised** to 0–1000 by `Shot.to_norm` and converted back with
  `norm_to_screen`, clamped, so a model answer can never click outside the monitor.
- **The screenshot follows the focused window**, falling back to the cursor's monitor —
  forms live in the window the user is looking at.
- **Every reply is validated** (`say` text or a non-empty `actions` list). Invalid or empty
  replies advance to the next model instead of silently doing nothing.
- **Explicit Hermes delegations branch before the vision call.** `extract_request()` only fires
  for an imperative phrase (`ask Hermes …`, `use Hermes …`) or direct address (`Hermes, …`), so
  “is Hermes running?” stays with Jarvis. The delegated turn runs `hermes -z` and speaks its
  stdout; it does not send a screenshot.

---

## 6. Autofill design

```mermaid
sequenceDiagram
    autonumber
    participant u as User
    participant j as Jarvis
    participant m as Model
    participant x as X11
    participant f as Browser form

    u->>j: Ctrl+Alt+F
    j->>j: screenshot focused window
    j->>m: "Autofill this form from my profile" + image + profile facts
    m-->>j: actions=[{fill_form, fields:[{x,y,label,text}...]}]
    loop each planned field
        j->>x: Escape (dismiss browser autocomplete popup)
        j->>x: click field centre
        j->>x: Ctrl+A (replace existing value)
        j->>x: type profile value
        j->>x: Escape (close suggestion list)
        x->>f: value lands in the focused input
    end
    j-->>u: bubble + speech "filled 5 field(s)"
```

Failure modes found in testing, and how they are handled:

| Failure | Cause | Handling |
|---|---|---|
| Value landed in the wrong field | Browser autocomplete dropdown opened on focus and covered the next input, swallowing its click | `Escape` before each click and after each typed value |
| "I don't see a form" | Screenshot showed another window because the desktop was reported as the active window (`@!0,0;BDHF`) | Desktop-type windows are ignored; capture falls back to the cursor's monitor |
| Stale text left in a field | Field already had a value | `Ctrl+A` before typing |
| Unfilled optional fields | Profile has no value (phone, website, GitHub) | Field is skipped; no invented data |
| Truncated JSON reply | Reasoning tokens counted against `max_tokens: 600` | Budget raised to 1200; unusable replies are logged with `finish_reason` and the snippet |

---

## 7. Idle cleanup design

There are two scopes because X11 exposes top-level windows, not browser tabs.

```mermaid
flowchart LR
    scan["scan every 60 s"] --> win{"normal X11 window<br/>≥ 500 MB?"}
    win -- no --> skip["ignore"]
    win -- yes --> idle{"untouched ≥ 10 min?"}
    idle -- no --> skip
    idle -- yes --> ask["cat + bubble + voice:<br/>Should I close it?<br/>yes/no for 30 s"]
    ask --> reply{"reply or activity?"}
    reply -- "no / keep" --> snooze["snooze 30 min"]
    reply -- "yes / close it" --> close["graceful close"]
    reply -- "no reply, 5 min" --> close
    reply -- "window used" --> keep["cancel, leave open"]
    close --> verify{"gone after 8 s?"}
    verify -- no --> report["report: may be asking to save"]
```

**Desktop watcher (`idle.py`)**

- Reads `_NET_CLIENT_LIST`, keeps `_NET_WM_WINDOW_TYPE_NORMAL` windows that have a
  `_NET_WM_PID`, and sums RSS over each window's whole `/proc` process tree.
- Active window and its process tree are excluded. Protected terms include Jarvis,
  OmniRoute, Hermes, Freebuff, Codebuff, Codex, and Claude. A terminal is skipped when
  its tree contains anything beyond the shell and terminal helpers (a running job).
- A window seen for the first time starts its idle clock at that scan. Restarting the
  daemon therefore cannot immediately close a window that was already idle.
- Candidates are asked about one at a time, largest RSS first. The pending record holds
  the target and a five-minute deadline. For the first 30 seconds the voice loop accepts
  a bare "yes"/"no" without the wake word; after that, a late answer uses the wake word.
  Playback is excluded from capture, so the spoken question cannot be heard as "yes".
- Every tick re-checks the world: window exists, not active, no later activity, process
  tree still unprotected, no terminal job, no title marking unsaved work. Any failure cancels
  the prompt; if the deadline has passed, the watcher closes only after those checks pass.
- A “no” clears the pending record and snoozes that `(pid, app)` key for 30 minutes.
- Close is `WM_DELETE_WINDOW` when the client advertises it, otherwise
  `_NET_CLOSE_WINDOW` to the root. It never sends a signal. After 8 s, a window that is
  still present is reported in the bubble instead of being forced.
- `idle_cleanup.allow_browsers` is `false`. A whole-window close would close every tab,
  so the tab companion owns browser cleanup; whole-window close is opt-in.

**Tab companion (`browser-extension/`)**

- `background.js` keeps `lastActive` per tab from activation, creation, focus, and URL
  completion. `isProtected` excludes active, pinned, audible, discarded, non-http(s),
  still-loading, and dirty tabs.
- `content.js` reports `dirty` when the user types, pastes, or changes a field. It resets
  on navigation, so a form the user never touched does not stay protected forever.
- At 30 minutes idle with at least two candidates, one grouped notification is shown.
  Five minutes later, only candidates that are still idle are closed and moved into a
  local stash. Pinned, audible, active, and dirty tabs are re-evaluated at every scan.
  If the notification cannot be shown (permission blocked or API failure), the batch is
  cancelled and nothing is closed: no ask means no cleanup.
- The stash keeps URL, title, favicon, close time, and expiry for 15 days. The popup can
  restore any entry. “Keep all” drops the pending prompt without closing.
- The extension cannot call Jarvis's voice or cat across process boundaries, so it uses
  a Firefox notification. This is a deliberate limitation, not a hidden shared state.

---

## 8. Memory design

```mermaid
flowchart LR
    utt["User utterance / tool result"] --> cap{"Local capture?<br/>remember X / forget X"}
    cap -- yes --> store["memory.json"]
    cap -- no --> model["Model action:<br/>remember / forget / none"]
    model --> store
    store --> dedupe["dedupe by text or key containment"]
    dedupe --> prune["prune to max_facts (40), regex-cheap"]
    prune --> recall{"recall: any fact word<br/>in this sentence?"}
    recall -- no --> skip["0 tokens"]
    recall -- yes --> render["render: max 6 items / 320 chars"]
    render --> prompt["prompt user message"]
```

- **Capture for free**: "remember …" / "forget …" is parsed locally with a regex, so the common
  case costs no model tokens. The model also has `remember`/`forget` actions for indirect phrasing.
- **Recall is a filter, not a dump**: a fact is included only if one of its words appears in the
  current sentence, and the block is capped at 6 items / 320 chars. Irrelevant memory therefore
  costs ~0 tokens.
- **Dedupe** is by normalised text or slot containment (a new "work email is X" replaces the old
  one instead of stacking up).

---

## 9. Data model

```text
~/.config/jarvis/config.json      merged over DEFAULTS; gateway, hermes.{enabled,binary,cwd,timeout_s},
                                  voice, screen, overlay, actions, profile.facts,
                                  memory.{enabled,max_facts,limit_items,limit_chars},
                                  idle_cleanup.{enabled,min_memory_mb,idle_minutes,
                                  confirm_minutes,reply_window_s,snooze_minutes,
                                  allow_browsers}
~/.config/jarvis/profile.json     identity facts used by autofill (name, email, city, company…)
~/.config/jarvis/memory.json      [{key, text, added_at}] — durable, capped
~/.local/state/jarvis/jarvis.log  append-only operational log (startup timing, fill results)
~/.local/state/jarvis/voice.json  heartbeat written by the voice loop (liveness check)
~/.local/state/jarvis/daemon.lock flock target for the single-instance rule
Firefox local storage (extension)  settings + 15-day tab stash; never synced or uploaded
```

Profile rendering (`prompt._profile`) drops empty fields and caps the block at 420 characters,
so a half-filled profile costs less than an empty one plus boilerplate.

---

## 10. Budgets and measured behaviour

| Item | Before | After | How it was measured |
|---|---|---|---|
| Cold start | 2.95 s | **0.32–0.34 s** | `jarvis: startup ready in …` in the service log |
| Prompt per turn | 1167 chars (~291 tok) | **825** (~206 tok), 894 with 2 facts | `len(build_user_message(...))` |
| Output budget | 600 tokens | **1200** | A 6-field autofill reply + reasoning exceeded 600 and truncated |
| One-shot vision turn | — | 6.1 s / 13.3 s (autofill) | `latency_ms` in `jarvis ask` output |
| Memory on unrelated turns | whole store | **0 tokens** | recall filter in §8 |

Autofill verification on `test/form.html` (1920×1080, Firefox):

| Field | Result |
|---|---|
| Full name | `Ada Lovelace` ✅ |
| Email | `ada@example.com` ✅ |
| Phone | skipped (no profile value; browser's own autofill shows a stale number) |
| City | `London` ✅ |
| Current company | `Analytical Engines` ✅ |
| LinkedIn URL | `linkedin.com/in/ada-lovelace` ✅ |
| "Why do you want this role?" | skipped (free text, not in profile) |

---

## 11. Safety model

- `actions.allow_shell` gates `shell`/`terminal`; `deny_patterns` refuses `rm -rf /`, `mkfs`,
  `dd`, `shutdown`, fork bombs — even with shell enabled.
- `open_url` accepts `http(s)` only.
- Click and type coordinates are clamped to the captured monitor.
- The cat only claims an input region around its body (`X.Shape.Input`); the rest of the
  transparent overlay passes clicks through. It never takes keyboard focus, so it cannot
  intercept a click meant for the form underneath.
- Autofill only types values that exist in the profile; it never invents answers.
- Hermes delegation is opt-in per utterance. `hermes -z` bypasses Hermes’s interactive
  approvals, so it is a full agent path; set `hermes.enabled` to `false` to remove it. It runs
  with `cwd` from config (default `~`), not the Jarvis repository, unless configured otherwise.
- Idle cleanup never targets the active window, protected process trees, a terminal with a
  job, or a window marked as having unsaved changes. It closes with the window manager's close request, not a
  signal, and reports a window that stays open (for example, a save prompt). Whole browser
  windows are excluded unless `idle_cleanup.allow_browsers` is explicitly enabled.
- The tab companion protects active, pinned, audible, discarded, loading, non-http(s), and
  dirty-form tabs, asks once, waits five minutes, and keeps a local 15-day stash. Its only
  permissions are `tabs`, `storage`, `notifications`, and `alarms`; there is no network code.

---

## 12. Test plan (TDD order: red → green)

Each item is written as a failing test first, then implemented. The repository does **not**
contain an automated test suite yet: `test/` holds only `test/form.html`, the manual fixture.
The `Coverage` column is therefore honest about what exists today — `live` means the behaviour
was exercised on this machine, `code path` means the guard is implemented and was observed in
logging or by inspection, `planned` means the test still has to be written.

| # | Test | Expected red → green | Coverage |
|---|---|---|---|
| 1 | `test_active_window_ignores_desktop` — stub returns a `_NET_WM_WINDOW_TYPE_DESKTOP` window | title `""`, centre `None` → capture uses cursor monitor | code path; the real bug was reproduced (`@!0,0;BDHF` as "active window") and the guard confirmed against the live desktop window |
| 2 | `test_fill_form_escapes_around_fields` — fake X11 records calls | order `Escape, click, ctrl+a, type, Escape` per field | **live** (§10) |
| 3 | `test_fill_form_skips_empty_values` — plan with a missing profile value | no click for that field, `filled N field(s)` | **live** (phone and free text skipped) |
| 4 | `test_fill_form_clamps_coordinates` — plan with x=1500, y=-20 | click inside monitor bounds | code path (`norm_to_screen` clamps) |
| 5 | `test_memory_dedupes_and_prunes` — add same text twice, then 50 distinct | 1 fact, then exactly 40 | code path; `jarvis memory` CLI exercised by hand |
| 6 | `test_memory_recall_is_relevance_filtered` — fact "work email is X", utterance "open the browser" | rendered memory is empty | code path |
| 7 | `test_prompt_stays_under_budget` — profile + 2 facts + 4 turns | `len(system + user) < 1100` chars | measured 825–894 by hand |
| 8 | `test_truncated_reply_advances_chain` — stub `finish_reason: "length"` | next model tried, log line contains `finish=length` | code path (diagnostic added this pass) |
| 9 | `test_single_instance_exits_75` — start a second `jarvis run` | exit code 75, first daemon untouched | **live** |
| 10 | `test_startup_under_one_second` — parse `startup ready in` | `< 1.0 s` | **live** (0.32–0.34 s) |
| 11 | Integration: `jarvis ask --autofill` with the form focused | 5 inputs match the profile, phone untouched | **live** |
| 12 | `test_autofill_does_not_type_outside_profile` — plan referencing an unknown field | value skipped | code path (`Executor` only types planned text) |
| 13 | `test_hermes_intent_is_explicit` — "is Hermes running?" vs "ask Hermes to summarize this" | `None` vs `summarize this` | code path; live one-shot answered `Hermes bridge OK` |
| 14 | `test_idle_scan_skips_active_and_protected` — real X11 scan, active Firefox + protected terminals | no browser target by default; no terminal with `freebuff` in its tree | **live** scan on `:1`: Firefox was a 5.7 GB candidate; protected terminal trees were skipped |
| 15 | `test_idle_close_is_graceful` — temporary GTK window that handles `WM_DELETE_WINDOW` | direct close request removes the window; no `kill` | **live** on Xvfb `:99`; the EWMH-only fallback was not exercised |
| 16 | `test_extension_ignores_active_pinned_audible` — mocked tabs | only the two plain idle tabs become candidates | **automated** `node test/extension-idle-flow.js` |
| 17 | `test_extension_stashes_after_grace_and_restores` — advance pending deadline | two tabs closed, stashed, then restored from stash | **automated** |
| 18 | `test_extension_protects_dirty_tab` — `dirty.add(2)` | tab 2 never appears in pending | **automated** |
| 19 | `test_extension_keep_all` — clear prompt | pending empty, zero tabs removed | **automated** |

Commands used for the current pass:

```bash
./.venv/bin/python -m compileall -q jarvis      # syntax
./.venv/bin/python -m pyflakes jarvis           # unused names / undefined refs
systemd-analyze --user verify ~/.config/systemd/user/jarvis.service
systemctl --user restart jarvis.service && systemctl --user is-active jarvis.service
grep "startup ready" ~/.local/state/jarvis/jarvis.log | tail -1
node test/extension-idle-flow.js                # mocked Firefox API
npx web-ext lint --source-dir browser-extension
```

---

## 13. Known limits and next steps

1. **Long forms in web apps** drift after scrolling: coordinates are captured before the fill
   starts. Next step: re-capture between fields when >5 fields are planned.
2. **Free-text answers** ("why this role") are skipped by design. A profile `summary` field
   could let the model draft them.
3. **No phone/website in the profile** — autofill leaves those fields empty rather than guessing.
4. **Wayland** is out of scope until XTEST-equivalent synthetic input exists.
5. **Wake-word latency** is ~1 s; the push-to-talk hotkey is the fast path.
6. **No automated Python tests yet** — the plan in §12 is the backlog and `test/form.html` is the
   fixture they should drive, using headless Xvfb plus a fake X11 for input assertions. The tab
   companion has a runnable mocked-API test; the desktop watcher is still verified live.
7. **Hermes is text-only here** — the bridge does not pass Jarvis’s screenshot or desktop state.
   Screen-aware work stays on Jarvis’s own vision loop.
8. **X11 cannot enumerate browser tabs** — the companion is required for tab-level cleanup. It is
   loaded manually and uses a Firefox notification rather than Jarvis's voice because there is no
   IPC bridge. Jarvis's whole-window browser close is opt-in (`allow_browsers: false`).
9. **Idle time is observed, not historical** — a window found on the first scan starts its idle
   clock then, so a daemon restart cannot close something that was already idle.
