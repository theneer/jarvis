# Hyperframes Composition Brief: Jarvis

## Objective
Create a 22.6-second launch-style brag video for Jarvis, a Linux desktop buddy that sees the screen, speaks, and operates the machine.

## Output
- Composition directory: `brag-output/composition/`
- Rendered video: `brag-output/brag.mp4`
- Format: landscape — 1920x1080
- Duration: 22.6 seconds

## Source Material
- Project root: `~/jarvis`
- Primary files read: `README.md`, `jarvis/overlay.py`, `jarvis/config.py`, `qa-output/evidence/`
- Product name: Jarvis
- Tagline / strongest claim: “Hold a hotkey, talk, and it sees your screen, answers out loud, points at what it means, and can actually operate the machine — including filling forms from your profile.”
- Key UI or visual moment to recreate: glowing Jarvis orb + cat mascot, real QA autofill fixture, side-by-side window arrange, act → look → check HUD loop.
- Copy that must appear verbatim or near-verbatim:
  - `hey jarvis`
  - `Hold a hotkey. Talk.`
  - `It can actually operate the machine.`
  - `Autofill this form.`
  - `Reads the visible form. Fills every field it can match.`
  - `Filled in your name, email, phone, city, and company.`
  - `Open Firefox and keep the terminal visible`
  - `Fresh screenshot. Every step.`
  - `Up to 5 steps per request.`
  - `Sees. Speaks. Acts.`

## Creative Direction
- Tone preset: `default`
- Creative direction: playful desktop-buddy product demo with terminal HUD and warm cat mascot
- Interpretation: fast cuts and snappy entrances, with generous holds for every line. Real software readouts and QA evidence keep it grounded; the cat keeps it friendly.
- Angle: Jarvis is not a chat window. It sees your desktop, acts on it, takes a fresh screenshot, checks the result, and keeps going up to five steps.
- Hook: typed `hey jarvis` wakes an orb and pops in the cat.
- Outro / punchline: cat + orb + giant `JARVIS` + `Sees. Speaks. Acts.` + `Hey Jarvis.`
- Avoid:
  - Generic SaaS language
  - Abstract filler visuals
  - Showing real personal data (use only the fictional QA fixture data already in the repo)

## Visual Identity
- Background: `#08111f`
- Panel: `#0f1d31`
- Text: `#f4ead9`
- Accent: `#4ddbff`
- Secondary accents: `#ffc24d`, `#40ffa8`
- Display font: `DejaVu Serif`
- Body font: `Liberation Sans`
- Mono/UI font: `DejaVu Sans Mono`
- Visual references from the project: `assets/kitten/kitten-cutout.png` (cat mascot), `qa-output/evidence/01-boot-cat.png` (Jarvis online UI), `qa-output/evidence/05-autofill-complete.png` (autofill demo fixture), `jarvis/overlay.py` state colors and circular orb.

## Storyboard
Use the storyboard in `brag-output/brag-plan.md` as the creative contract.

Scene summary:
1. Hey Jarvis — 3.3s — typed wake phrase, orb wakes, cat pops in, `LINUX DESKTOP BUDDY // ALWAYS LISTENING`.
2. Sees. Speaks. Acts. — 4.0s — three big words arrive in sequence beside the real Jarvis screenshot, `Hold a hotkey. Talk.`
3. Autofill this form. — 4.9s — real QA fixture screenshot, field highlights, speech bubble, subline.
4. Operates the machine. — 3.6s — typed command, terminal + Firefox windows snap side by side.
5. Act. Look. Check. — 4.4s — HUD loop nodes, screenshot preview refresh, `STEP 01/05` → `STEP 02/05`, `Fresh screenshot. Every step.`
6. Outro — 2.8s — cat + orb + giant `JARVIS`, `Sees. Speaks. Acts.`, `Hey Jarvis.`

## Audio
- Audio role: warm upbeat bed with crisp UI accents
- Audio arc: friendly opening, steady pulse through highlights, beat drop at the loop scene, single bell and fade on outro
- Music: `assets/music/happy-beats-business-moves-vol-10-by-ende-dot-app.mp3`
- Music treatment: 0.30 volume, start at 0, fade out over final 0.8s
- Music cue guidance: bundled preset `~/.agents/skills/brag/assets/music/cues/happy-beats-business-moves-vol-10-by-ende-dot-app.music-cues.json`; strong beat at 15.82s for the loop scene, 20.19s for the outro logo; beat-grid window for note chips around 13.64s–15.28s
- Audio-reactive treatment: subtle; orb glow and cat halo breathe with RMS from local audio data if extraction is available
- Audio-coupled moments:
  - Scene 1 typed `hey jarvis` — random key ticks
  - Scene 2 words — soft drops
  - Scene 3 fields — cursor clicks and field drops
  - Scene 4 command typing + window snap — key ticks + two soft impacts
  - Scene 5 node lights — soft drops
  - Scene 6 logo — closing bell, music fades
- SFX selection guidance: use only copied files under `assets/sfx/`; low-risk interface/impact/keyboard sounds; keep reads clean
- SFX analysis guidance: `~/.agents/skills/brag/assets/sfx/sfx-analysis.md`
- Exact SFX choice: Hyperframes should choose filenames, timestamps, density, and volume based on the implemented animation.
- Audio files: copied into `brag-output/composition/assets/`

## Hyperframes Instructions
Load the composition-building Hyperframes skills — `hyperframes` contract + `hyperframes-core`, `hyperframes-animation`, `hyperframes-creative`, `media-use`, `hyperframes-cli`. /brag is its own workflow: skip the storyline step, don't read `references/types/*` or `references/story.md`, don't write `SPEC.md`, and skip usage/history/feedback/REVIEW.md; `hyperframes check` is the gate.

Requirements:
- Use real source visuals from `assets/images/` (cat, real Jarvis online screenshot, real autofill fixture screenshot) at least in scenes 1, 2, 3, and 6.
- All text must be readable at 1080p and hold long enough to read.
- Total video must be 15–25 seconds.
- Single paused GSAP timeline registered on `window.__timelines["jarvis-brag"]`; deterministic, seek-safe; no random, clocks, network assets.
- Persistent background layer across scenes; 8–10 visual elements per scene; video-scale type.
- Include music and SFX track elements as direct children of the root.
- Lock major reveals to strong cues at 15.82s and 20.19s within ±0.15s where practical.
- Render final delivery to `brag-output/brag.mp4`.
