# Brag Plan: Jarvis

## What is this app?
Jarvis is a Linux desktop buddy named after the wake phrase **“Hey Jarvis”**. It sees your screen, answers out loud, points at what it means, remembers useful facts, and can operate the machine: clicking, typing, filling forms from your profile, and arranging real windows.

## The angle
A desktop buddy product demo with a curious cat mascot, real QA evidence, and a live agent loop. The hook is the wake phrase. The payoff is that Jarvis does not only talk about the screen — it acts on it, takes a fresh screenshot, checks the result, and continues. Every claim comes from the project README, code, or real QA screenshot.

## Hook (first 2-3 seconds)
Huge terminal-style **“hey jarvis”** types on screen while an orb wakes up and the Jarvis cat pops in from the bottom corner. Small HUD label: `LINUX DESKTOP BUDDY // ALWAYS LISTENING`.

## Key moments (the middle)
- **Sees. Speaks. Acts.** Three big words arrive one at a time, framed by a real Jarvis online screenshot and a cyan highlight ring.
- **Autofill this form.** The real QA fixture screenshot shows five fields filled from the profile, with the actual Jarvis speech bubble: “Filled in your name, email, phone, city, and company.”
- **Open Firefox and keep the terminal visible.** A typed command snaps two windows side by side — terminal left, Firefox right — without one covering the other.
- **Act. Look. Check.** A three-node loop lights up while step counters advance from `01/05` to `02/05`. Fresh screenshot every step; up to five steps per request.

## Outro / punchline
The Jarvis cat sits beside the orb and the name **JARVIS** lands. Copy: **“Sees. Speaks. Acts.”** and **“Hey Jarvis.”**

## User flow worth showing
1. **Entry:** Say “hey jarvis” and see the orb wake.
2. **Key action:** “Autofill this form.” Cursor focuses fields; profile values appear one after another in the real QA fixture.
3. **Result:** Jarvis speaks the completion line. A second flow shows “Open Firefox and keep the terminal visible” and the real windows tiling side by side.

## Tone
- Preset: `default`
- Creative direction: playful desktop-buddy product demo with a terminal HUD and a warm cat mascot
- Interpretation: fast cuts and snappy entrances, but every headline holds long enough to read. The cat and orb bring warmth; the dark desktop and mono readouts make it feel like real software, not a slide deck.

## Format: landscape — 1920x1080
## Duration: 22.6 seconds

## Visual identity (from the project)
- Background: `#08111f` (deep ink navy)
- Panel: `#0f1d31`
- Text: `#f4ead9` (warm cream)
- Accent: `#4ddbff` (Jarvis idle/speaking cyan from `jarvis/overlay.py`)
- Secondary accents: `#ffc24d` (thinking amber), `#40ffa8` (listening mint)
- Display font: `DejaVu Serif` (bold editorial display)
- Body font: `Liberation Sans`
- Mono/UI font: `DejaVu Sans Mono`
- Strongest visual element: the glowing Jarvis orb and wall-eyed cat mascot from `assets/kitten/kitten-cutout.png`, paired with the real overlay and QA fixture screenshots in `qa-output/evidence/`.

## Share copy (draft)
Hey Jarvis. It sees your screen, answers out loud, fills forms from your profile, and arranges real windows. Now it runs an act → look → check loop with a fresh screenshot every step.

## Audio direction
- Role: warm, upbeat bed with crisp UI accents
- Music: `happy-beats-business-moves-vol-10-by-ende-dot-app.mp3` (compact, punchy, ~110 BPM)
- Music treatment: start at 0, 0.30 volume, gentle fade out over the final 0.8s
- Music cue guidance: bundled preset at `assets/music/cues/happy-beats-business-moves-vol-10-by-ende-dot-app.music-cues.md`; lock scene 5 reveal to the 15.82s strong beat and the final logo to 20.19s; use every-other-beat timing for small step accents so text stays readable
- Audio-reactive treatment: subtle; the orb glow and cat halo breathe with music RMS on a local extracted band. No waveform/equalizer graphics.
- SFX posture: sparse/moderate; warm low-risk clicks, key ticks, soft drop on cards, one bell on the final logo
- Audio-coupled moments: typed “hey jarvis” key ticks, autofill clicks and field drops, side-by-side window snap, loop node drops, outro bell
- Restraint rule: no SFX under dense reading moments; keep text transitions quiet

## Storyboard

### Scene 1 — Hey Jarvis — 3.3s
Deep ink desktop with subtle grid, ghost ring, and drifting glow. A terminal prompt types `hey jarvis` with key ticks. The Jarvis orb expands from the cursor with a cyan glow, and the cat mascot pops in from the bottom right. Small mono label: `LINUX DESKTOP BUDDY // ALWAYS LISTENING`.
Sequential/interaction: yes — typed wake phrase, orb wake, cat entrance.
Audio intent: spark a friendly, curious start.
Audio-coupled idea: keypress ticks for the typed phrase; soft bell on wake.
Music: upbeat opening.
Transition mood: clean cut → Scene 2.

### Scene 2 — Sees. Speaks. Acts. — 4.0s
Split frame: left carries three oversized lines `SEES`, `SPEAKS`, `ACTS` arriving in sequence and holding together; right carries the real `jarvis-online.png` screenshot in a framed desktop panel with a cyan highlight ring traveling over it. Bottom line: `Hold a hotkey. Talk.`
Sequential/interaction: yes — three words arrive one by one, then hold.
Audio intent: confident product reveal.
Audio-coupled idea: soft drop per word, no ticks on the screenshot.
Music: steady pulse.
Transition mood: slide → Scene 3.

### Scene 3 — Autofill this form. — 4.9s
The real `autofill-demo.png` QA fixture fills the main panel, slightly tilted with a glow behind it. Headline: `Autofill this form.` Subline: `Reads the visible form. Fills every field it can match.` The actual speech bubble line appears: `Filled in your name, email, phone, city, and company.` A cursor highlight visits name, email, phone, city, company fields. Small badge: `DEMO FIXTURE DATA`.
Sequential/interaction: yes — fields highlight one by one; bubble pops after the last field.
Audio intent: tactile and satisfying.
Audio-coupled idea: cursor clicks and soft field drops.
Music: driving middle section.
Transition mood: hard cut → Scene 4.

### Scene 4 — Operates the machine. — 3.6s
Dark desktop stage. Headline: `It can actually operate the machine.` A command line types: `Open Firefox and keep the terminal visible` Then two window cards snap side by side: left `TERMINAL` with prompt lines, right `FIREFOX` with a simple browser frame. A small tag confirms `SIDE BY SIDE`.
Sequential/interaction: yes — command types, then windows split and snap into place.
Audio intent: crisp, capable, fun.
Audio-coupled idea: keyboard ticks for command; two soft impacts for window snaps.
Music: rising energy.
Transition mood: wipe → Scene 5.

### Scene 5 — Act. Look. Check. — 4.4s
HUD loop panel: three connected nodes `ACT` → `LOOK` → `CHECK` light up in a ring. A mini screenshot preview refreshes at each LOOK. Step readout changes `STEP 01/05` to `STEP 02/05`. Headline: `Fresh screenshot. Every step.` Subline: `Up to 5 steps per request.`
Sequential/interaction: yes — loop nodes light in sequence and the screenshot preview swaps.
Audio intent: confident technical payoff, beat-locked.
Audio-coupled idea: three soft node drops; one warm desktop click per step.
Music: beat drop.
Transition mood: clean slide → Scene 6.

### Scene 6 — Outro — 2.8s
Cat mascot on the left, orb glow behind it, giant `JARVIS` on the right. Below: `Sees. Speaks. Acts.` and mono `Hey Jarvis.` The orb settles to idle cyan.
Sequential/interaction: yes — logo slams in, cat settles, final line fades up.
Audio intent: warm, satisfied button.
Audio-coupled idea: closing bell on logo landing, music fades.
Music: final hit, then fade.
Transition mood: end.

**Music mood for this video:** upbeat, tactile, warm product demo
**Audio summary:** one punchy clean beat bed with soft UI ticks, field drops, window snaps, and a single outro bell.
