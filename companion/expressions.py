"""Face expressions for the desk companion — fresh code, yours to keep.

LOOI-inspired design (face-recipes idea): each mood is a small
declarative recipe — eye shapes, mouth, tint, glyphs, motion — and one
renderer draws them all. No Super-LOOI code is used (GPL-3.0); the
recipes below are new numbers for Buddy's 8 base states plus a set of
rich moods the brain can trigger via the set_expression tool.

Base states (server-driven, unchanged contract):
  idle, listening, thinking, speaking, happy, sleepy, executing, dizzy

Rich moods (brain tool, transient 1-6s):
  curious, aha, confused, wink, love, shy, proud, starry, kitty,
  zen, pouty, sad, shocked, giggly, sleepy_yawn, music, focus,
  reading, celebrate, bored, coding, searching, done_ok, warn,
  byebye, smug, mischievous

A recipe = {eyes, mouth, tint, glyphs, motion, breath, blink}
  eyes: list of 2 dicts {shape, scale, dx, dy, opacity, brow_deg, lid_top}
        shape in {orb, crescent_up, crescent_down, line, chevron,
                  heart, star4, spiral}
  mouth: {kind, scale, dx, dy, tilt_deg, opacity}
        kind in {smile, wide_smile, open_d, smirk, flat, dot, circle_o,
                 pout, wavy, cat_w}
  tint: name in TINTS (core/mid/edge/stroke colours)
  glyphs: list in {blush, question, zzz, star_sparkle, spark_exclaim,
                   heart_float, sweat_drop, sigh_puff, music_notes,
                   teardrop, terminal_prompt, magnifier, checkmark,
                   warning_bang, lightning, hourglass, coffee_cup,
                   sun_rays}
  motion: name in {none, bounce, dizzy_spiral, munch, sip, music_nod,
                   reading_scan}
"""

# name -> (mood, seconds) aliases from plain words to rich moods
ALIASES = {
    "happy": "happy_squint", "joyful": "happy_squint", "joy": "happy_squint",
    "laughing": "laughing", "laugh": "laughing", "haha": "laughing",
    "giggly": "laughing", "giggle": "laughing",
    "love": "love_eyes", "loving": "love_eyes",
    "shy": "shy_blush", "blush": "shy_blush", "embarrassed": "shy_blush",
    "proud": "smug_proud", "smug": "smug_proud", "proud_smug": "smug_proud",
    "mischievous": "mischievous", "naughty": "mischievous", "sneaky": "mischievous",
    "sassy": "smug_proud", "confident": "smug_proud",
    "wink": "wink", "winking": "wink",
    "curious": "curious", "curiosity": "curious", "interest": "curious",
    "aha": "aha_eureka", "eureka": "aha_eureka", "idea": "aha_eureka",
    "bright_idea": "aha_eureka", "spark": "aha_eureka",
    "thinking": "thinking", "think": "thinking",
    "confused": "confused", "puzzled": "confused", "huh": "confused",
    "dizzy": "dizzy_spiral", "spiral": "dizzy_spiral",
    "alarmed": "shocked", "surprised": "shocked", "shock": "shocked",
    "shocked": "shocked", "wow": "shocked",
    "excited": "excited_bounce", "bounce": "excited_bounce",
    "celebrate": "celebrate_party", "party": "celebrate_party", "yay": "celebrate_party",
    "starry": "starry_eyed", "starry_eyed": "starry_eyed",
    "kitty": "kitty_playful", "cat": "kitty_playful", "cute": "kitty_playful",
    "zen": "zen_content", "calm": "zen_content", "peaceful": "zen_content",
    "relaxed": "zen_content",
    "pouty": "pouty", "pout": "pouty", "annoyed": "pouty",
    "sad": "sad_droop", "sad_droop": "sad_droop", "unhappy": "sad_droop",
    "cry": "teary_cry", "teary": "teary_cry",
    "sleepy": "sleepy_drowsy", "tired": "sleepy_drowsy", "drowsy": "sleepy_drowsy",
    "sleeping": "deep_snore", "snore": "deep_snore",
    "yawn": "yawning", "yawning": "yawning",
    "music": "music_vibe", "vibe": "music_vibe", "dancing": "music_vibe",
    "focus": "focus_glasses", "focused": "focus_glasses", "glasses": "focus_glasses",
    "reading": "reading_scan", "read": "reading_scan", "study": "reading_scan",
    "bored": "bored_sigh", "boredom": "bored_sigh", "sigh": "bored_sigh",
    "coding": "coding_terminal", "code": "coding_terminal", "terminal": "coding_terminal",
    "searching": "searching_radar", "search": "searching_radar", "looking": "searching_radar",
    "working": "coding_terminal", "busy": "coding_terminal",
    "done": "task_verified", "ok": "task_verified", "success": "task_verified",
    "good": "task_verified",
    "warn": "task_warning", "warning": "task_warning", "oops": "task_warning",
    "error": "task_warning",
    "byebye": "wave_bye", "bye": "wave_bye", "wave": "wave_bye",
    "listening": "listening", "attentive": "listening",
    "speaking": "speaking", "talking": "speaking",
    "idle": "neutral", "neutral": "neutral", "plain": "neutral",
    "coffee": "coffee_sip",
}

# mood -> base face the renderer falls back to (keeps old contract alive)
BASE_FALLBACK = {
    "neutral": "idle", "listening": "listening", "thinking": "thinking",
    "speaking": "speaking", "curious": "listening", "sleeping": "sleepy",
    "alarmed": "dizzy", "wake_spark": "happy", "aha_eureka": "thinking",
    "confused": "dizzy", "interrupted": "idle", "wave_bye": "happy",
    "happy_squint": "happy", "laughing": "happy", "wink": "happy",
    "love_eyes": "happy", "shy_blush": "happy", "starry_eyed": "happy",
    "smug_proud": "happy", "kitty_playful": "happy", "touched_warm": "happy",
    "kissy": "happy", "excited_bounce": "happy", "zen_content": "idle",
    "pouty": "dizzy", "sad_droop": "dizzy", "teary_cry": "dizzy",
    "grumpy_puff": "dizzy", "angry_glare": "dizzy", "speechless": "dizzy",
    "side_eye": "idle", "shocked": "dizzy", "dizzy_spiral": "dizzy",
    "nervous_sweat": "dizzy", "mischievous": "happy", "relieved_sigh": "idle",
    "sleepy_drowsy": "sleepy", "yawning": "sleepy", "deep_snore": "sleepy",
    "coffee_sip": "idle", "munching": "idle", "sipping_straw": "idle",
    "music_vibe": "happy", "focus_glasses": "thinking",
    "reading_scan": "thinking", "pomodoro_timer": "executing",
    "celebrate_party": "happy", "bored_sigh": "sleepy",
    "coding_terminal": "executing", "searching_radar": "thinking",
    "approval_ask": "thinking", "task_verified": "happy",
    "task_warning": "dizzy", "memory_recall": "thinking",
    "memory_saved": "happy", "sync_pulse": "executing",
    "privacy_shield": "sleepy", "rate_limited": "dizzy",
    "offline_lost": "dizzy", "night_watch": "sleepy",
    "dock_snap": "happy", "undock_float": "idle", "drive_forward": "executing",
    "turn_peek": "listening", "head_up_sky": "happy", "head_down_floor": "sleepy",
    "charging_pulse": "executing", "low_battery": "sleepy",
    "fill_light_glow": "happy", "home_command": "executing",
    "weather_sunny": "happy", "weather_rain_chill": "sleepy",
}

# Tints: core = eye fill, mid/edge = gradient stops, stroke = mouth/brow
TINTS = {
    "cyan":  {"core": "#7df9ff", "mid": "#54d8f2", "edge": "#2fb9d8",
              "stroke": "#9beaff", "halo": "rgba(125,249,255,.28)"},
    "ivory": {"core": "#fff3cf", "mid": "#ffe9a8", "edge": "#ffd479",
              "stroke": "#fff6dd", "halo": "rgba(255,233,168,.28)"},
    "coral": {"core": "#ffb3a7", "mid": "#ff8da1", "edge": "#ff6b81",
              "stroke": "#ffc9bd", "halo": "rgba(255,141,161,.30)"},
    "amber": {"core": "#ffd479", "mid": "#ffb347", "edge": "#ff9224",
              "stroke": "#ffe0a8", "halo": "rgba(255,179,71,.30)"},
    "sage":  {"core": "#b8f2c8", "mid": "#7fe0a8", "edge": "#4cc985",
              "stroke": "#c9f7d9", "halo": "rgba(127,224,168,.26)"},
    "rose":  {"core": "#ffc2d4", "mid": "#ff8da1", "edge": "#ff5c8a",
              "stroke": "#ffd9e5", "halo": "rgba(255,141,161,.30)"},
    "mist":  {"core": "#cfe8ff", "mid": "#9fd8f2", "edge": "#6ab6de",
              "stroke": "#dff3ff", "halo": "rgba(159,216,242,.26)"},
}


def _eyes(**kw):
    """Two identical eye specs (symmetric face)."""
    return [dict(kw), dict(kw)]


# Recipes: fresh numbers, LOOI-inspired shapes. Stage maths in the page
# uses a 640x560 canvas, centre (320, 250)-ish; specs here are unitless
# and the page maps them to pixels. Keep recipes readable as data.
RECIPES = {
    # --- core presence (base states) ---
    "neutral": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=1.0),
        "mouth": {"kind": "smile", "scale": 1.0},
        "glyphs": [], "motion": "none",
    },
    "listening": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": [{"shape": "orb", "scale": 1.06, "dy": -4,
                  "brow_deg": -4, "brow_lift": -4},
                 {"shape": "orb", "scale": 1.06, "dy": -4,
                  "brow_deg": 4, "brow_lift": -4}],
        "mouth": {"kind": "smile", "scale": 1.0},
        "glyphs": [], "motion": "none",
    },
    "thinking": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": [{"shape": "orb", "scale": 0.90, "dx": -6, "dy": -7,
                  "brow_deg": -10, "brow_lift": -3},
                 {"shape": "orb", "scale": 0.94, "dx": -6, "dy": -10,
                  "brow_deg": 4, "brow_lift": -7}],
        "mouth": {"kind": "flat", "scale": 1.0, "opacity": 0.9},
        "glyphs": ["star_sparkle"], "motion": "none",
    },
    "speaking": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=1.03, dy=-2),
        "mouth": {"kind": "open_d", "scale": 0.9},
        "glyphs": [], "motion": "none",
    },
    "curious": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": [{"shape": "orb", "scale": 0.86, "dx": 4, "dy": 4,
                  "brow_deg": -4, "brow_lift": 2},
                 {"shape": "orb", "scale": 1.08, "dx": -2, "dy": -6,
                  "brow_deg": 8, "brow_lift": -8}],
        "mouth": {"kind": "smile", "scale": 1.0, "dx": 3, "dy": -1},
        "glyphs": [], "motion": "none",
    },
    "sleeping": {
        "tint": "mist", "breath": False, "blink": False,
        "eyes": _eyes(shape="line", scale=1.0, opacity=0.45),
        "mouth": {"kind": "flat", "scale": 0.7, "opacity": 0.3},
        "glyphs": ["zzz"], "motion": "none",
    },
    "alarmed": {
        "tint": "coral", "breath": False, "blink": False,
        "eyes": [{"shape": "orb", "scale": 0.95, "dy": -3,
                  "brow_deg": 15, "brow_lift": -5},
                 {"shape": "orb", "scale": 0.95, "dy": -3,
                  "brow_deg": -15, "brow_lift": -5}],
        "mouth": {"kind": "circle_o", "scale": 1.0},
        "glyphs": ["warning_bang"], "motion": "none",
    },
    "wake_spark": {
        "tint": "ivory", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=1.04, dy=2),
        "mouth": {"kind": "wide_smile", "scale": 1.0},
        "glyphs": ["spark_exclaim"], "motion": "bounce",
    },
    "aha_eureka": {
        "tint": "ivory", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=1.02, dy=2),
        "mouth": {"kind": "wide_smile", "scale": 1.0},
        "glyphs": ["star_sparkle"], "motion": "none",
    },
    "confused": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": [{"shape": "orb", "scale": 1.02, "dx": 2, "dy": 2,
                  "brow_deg": -6, "brow_lift": -6},
                 {"shape": "orb", "scale": 0.88, "dx": -2, "dy": 6,
                  "brow_deg": 12, "brow_lift": -2}],
        "mouth": {"kind": "wavy", "scale": 0.9},
        "glyphs": ["question"], "motion": "none",
    },
    "interrupted": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.88),
        "mouth": {"kind": "dot", "scale": 1.0},
        "glyphs": [], "motion": "none",
    },
    "wave_bye": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": _eyes(shape="crescent_up", scale=0.95),
        "mouth": {"kind": "wide_smile", "scale": 0.96},
        "glyphs": ["heart_float"], "motion": "munch",
    },
    # --- joy & affection ---
    "happy_squint": {
        "tint": "cyan", "breath": True, "blink": False,
        "eyes": _eyes(shape="crescent_up", scale=1.0),
        "mouth": {"kind": "wide_smile", "scale": 1.0},
        "glyphs": [], "motion": "bounce",
    },
    "laughing": {
        "tint": "ivory", "breath": True, "blink": False,
        "eyes": _eyes(shape="chevron", scale=1.0, dy=-4),
        "mouth": {"kind": "open_d", "scale": 1.08, "dy": -4},
        "glyphs": [], "motion": "bounce",
    },
    "wink": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": [{"shape": "orb", "scale": 0.98},
                 {"shape": "crescent_up", "scale": 0.92, "dy": 4}],
        "mouth": {"kind": "smirk", "scale": 1.0, "dx": 4},
        "glyphs": [], "motion": "none",
    },
    "love_eyes": {
        "tint": "rose", "breath": True, "blink": False,
        "eyes": _eyes(shape="heart", scale=0.96, dy=-2),
        "mouth": {"kind": "smile", "scale": 1.0},
        "glyphs": ["heart_float"], "motion": "none",
    },
    "shy_blush": {
        "tint": "rose", "breath": True, "blink": True,
        "eyes": [{"shape": "orb", "scale": 0.94, "dx": 10, "dy": 4},
                 {"shape": "orb", "scale": 0.94, "dx": -10, "dy": 4}],
        "mouth": {"kind": "wavy", "scale": 0.84, "dy": 2},
        "glyphs": ["blush"], "motion": "none",
    },
    "starry_eyed": {
        "tint": "ivory", "breath": True, "blink": False,
        "eyes": _eyes(shape="star4", scale=0.96, dy=-2),
        "mouth": {"kind": "smile", "scale": 1.0},
        "glyphs": ["star_sparkle"], "motion": "bounce",
    },
    "smug_proud": {
        "tint": "amber", "breath": True, "blink": True,
        "eyes": [{"shape": "orb", "scale": 0.92, "lid_top": 0.44,
                  "brow_deg": 0, "brow_lift": -10},
                 {"shape": "orb", "scale": 0.92, "lid_top": 0.44,
                  "brow_deg": 6, "brow_lift": -14}],
        "mouth": {"kind": "smirk", "scale": 1.0, "dx": 6},
        "glyphs": [], "motion": "none",
    },
    "kitty_playful": {
        "tint": "rose", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=1.04, dy=-2),
        "mouth": {"kind": "cat_w", "scale": 1.0},
        "glyphs": [], "motion": "munch",
    },
    "touched_warm": {
        "tint": "rose", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=1.02, dy=2),
        "mouth": {"kind": "smile", "scale": 0.92, "dy": 4},
        "glyphs": ["blush"], "motion": "none",
    },
    "kissy": {
        "tint": "rose", "breath": True, "blink": True,
        "eyes": [{"shape": "orb", "scale": 0.98},
                 {"shape": "crescent_up", "scale": 0.9, "dy": 4}],
        "mouth": {"kind": "dot", "scale": 0.8},
        "glyphs": ["heart_float"], "motion": "none",
    },
    "excited_bounce": {
        "tint": "ivory", "breath": True, "blink": False,
        "eyes": _eyes(shape="orb", scale=1.06, dy=2),
        "mouth": {"kind": "open_d", "scale": 0.82, "dy": 4},
        "glyphs": ["star_sparkle"], "motion": "bounce",
    },
    "zen_content": {
        "tint": "sage", "breath": True, "blink": False,
        "eyes": _eyes(shape="crescent_down", scale=0.96, dy=4),
        "mouth": {"kind": "smile", "scale": 0.94},
        "glyphs": [], "motion": "none",
    },
    # --- moods & quirky ---
    "pouty": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.98, dy=6),
        "mouth": {"kind": "pout", "scale": 1.0},
        "glyphs": [], "motion": "none",
    },
    "sad_droop": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": [{"shape": "orb", "scale": 0.94, "dy": 8, "lid_top": 0.36},
                 {"shape": "orb", "scale": 0.94, "dy": 8, "lid_top": 0.36}],
        "mouth": {"kind": "pout", "scale": 0.85, "dy": 4},
        "glyphs": ["sigh_puff"], "motion": "none",
    },
    "teary_cry": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.98, dy=4),
        "mouth": {"kind": "wavy", "scale": 1.05},
        "glyphs": ["teardrop"], "motion": "none",
    },
    "grumpy_puff": {
        "tint": "amber", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.96, dx=-8, lid_top=0.34),
        "mouth": {"kind": "pout", "scale": 0.9, "dx": -6},
        "glyphs": [], "motion": "none",
    },
    "angry_glare": {
        "tint": "amber", "breath": False, "blink": True,
        "eyes": [{"shape": "orb", "scale": 0.98, "dy": 4, "lid_top": 0.38},
                 {"shape": "orb", "scale": 0.98, "dy": 4, "lid_top": 0.38}],
        "mouth": {"kind": "flat", "scale": 0.9, "tilt_deg": 0},
        "glyphs": ["warning_bang"], "motion": "none",
    },
    "speechless": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.96, dy=4, lid_top=0.5),
        "mouth": {"kind": "flat", "scale": 1.25},
        "glyphs": ["sigh_puff"], "motion": "none",
    },
    "side_eye": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.94, dx=24, lid_top=0.28),
        "mouth": {"kind": "dot", "scale": 1.0},
        "glyphs": [], "motion": "none",
    },
    "shocked": {
        "tint": "ivory", "breath": False, "blink": False,
        "eyes": _eyes(shape="orb", scale=0.68, dy=2),
        "mouth": {"kind": "circle_o", "scale": 1.25},
        "glyphs": ["spark_exclaim"], "motion": "none",
    },
    "dizzy_spiral": {
        "tint": "mist", "breath": False, "blink": False,
        "eyes": _eyes(shape="spiral", scale=0.96),
        "mouth": {"kind": "wavy", "scale": 1.1},
        "glyphs": [], "motion": "dizzy_spiral",
    },
    "nervous_sweat": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.96, dx=8, dy=2),
        "mouth": {"kind": "smile", "scale": 0.78, "dy": 2},
        "glyphs": ["sweat_drop"], "motion": "none",
    },
    "mischievous": {
        "tint": "amber", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.96, dy=2, lid_top=0.38),
        "mouth": {"kind": "smirk", "scale": 1.0, "dx": 8},
        "glyphs": [], "motion": "none",
    },
    "relieved_sigh": {
        "tint": "sage", "breath": True, "blink": False,
        "eyes": _eyes(shape="crescent_down", scale=0.94, dy=-4),
        "mouth": {"kind": "circle_o", "scale": 0.72, "dy": -2},
        "glyphs": ["sigh_puff"], "motion": "none",
    },
    # --- daily life ---
    "sleepy_drowsy": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": [{"shape": "orb", "scale": 0.95, "dy": 3, "lid_top": 0.55},
                 {"shape": "orb", "scale": 0.95, "dy": 5, "lid_top": 0.62}],
        "mouth": {"kind": "flat", "scale": 0.8, "opacity": 0.6},
        "glyphs": ["zzz"], "motion": "none",
    },
    "yawning": {
        "tint": "mist", "breath": True, "blink": False,
        "eyes": _eyes(shape="crescent_down", scale=0.9, dy=2),
        "mouth": {"kind": "circle_o", "scale": 1.1},
        "glyphs": ["zzz"], "motion": "none",
    },
    "deep_snore": {
        "tint": "mist", "breath": True, "blink": False,
        "eyes": _eyes(shape="line", scale=1.0, opacity=0.5),
        "mouth": {"kind": "circle_o", "scale": 0.6, "opacity": 0.5},
        "glyphs": ["zzz"], "motion": "munch",
    },
    "coffee_sip": {
        "tint": "amber", "breath": True, "blink": True,
        "eyes": _eyes(shape="crescent_down", scale=0.95, dy=2),
        "mouth": {"kind": "smile", "scale": 0.85},
        "glyphs": ["coffee_cup"], "motion": "sip",
    },
    "munching": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.95),
        "mouth": {"kind": "open_d", "scale": 0.7},
        "glyphs": [], "motion": "munch",
    },
    "sipping_straw": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": _eyes(shape="crescent_down", scale=0.94),
        "mouth": {"kind": "dot", "scale": 0.9},
        "glyphs": ["coffee_cup"], "motion": "sip",
    },
    "music_vibe": {
        "tint": "rose", "breath": True, "blink": True,
        "eyes": _eyes(shape="crescent_up", scale=1.0),
        "mouth": {"kind": "wide_smile", "scale": 0.95},
        "glyphs": ["music_notes"], "motion": "music_nod",
    },
    "focus_glasses": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.92, dy=2),
        "mouth": {"kind": "flat", "scale": 0.85},
        "glyphs": ["magnifier"], "motion": "none",
    },
    "reading_scan": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.9, dy=2),
        "mouth": {"kind": "flat", "scale": 0.8, "opacity": 0.7},
        "glyphs": [], "motion": "reading_scan",
    },
    "pomodoro_timer": {
        "tint": "amber", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.95),
        "mouth": {"kind": "smile", "scale": 0.8},
        "glyphs": ["hourglass"], "motion": "none",
    },
    "celebrate_party": {
        "tint": "ivory", "breath": True, "blink": False,
        "eyes": _eyes(shape="star4", scale=1.0),
        "mouth": {"kind": "open_d", "scale": 1.05},
        "glyphs": ["star_sparkle", "heart_float"], "motion": "bounce",
    },
    "bored_sigh": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": _eyes(shape="line", scale=0.9, opacity=0.7),
        "mouth": {"kind": "flat", "scale": 0.8, "opacity": 0.55},
        "glyphs": ["sigh_puff"], "motion": "none",
    },
    # --- agent work ---
    "coding_terminal": {
        "tint": "sage", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.92, dy=2),
        "mouth": {"kind": "flat", "scale": 0.8},
        "glyphs": ["terminal_prompt"], "motion": "reading_scan",
    },
    "searching_radar": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.95, dy=-2),
        "mouth": {"kind": "dot", "scale": 1.0},
        "glyphs": ["magnifier"], "motion": "reading_scan",
    },
    "approval_ask": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=1.0, dy=-2),
        "mouth": {"kind": "circle_o", "scale": 0.6},
        "glyphs": ["question"], "motion": "none",
    },
    "task_verified": {
        "tint": "sage", "breath": True, "blink": False,
        "eyes": _eyes(shape="crescent_up", scale=1.0),
        "mouth": {"kind": "wide_smile", "scale": 1.0},
        "glyphs": ["checkmark"], "motion": "bounce",
    },
    "task_warning": {
        "tint": "coral", "breath": False, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.95, dy=2),
        "mouth": {"kind": "wavy", "scale": 0.9},
        "glyphs": ["warning_bang"], "motion": "dizzy_spiral",
    },
    "memory_recall": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": [{"shape": "orb", "scale": 0.9, "dx": -8, "dy": -6},
                 {"shape": "orb", "scale": 0.9, "dx": -8, "dy": -6}],
        "mouth": {"kind": "flat", "scale": 0.85},
        "glyphs": ["hourglass"], "motion": "none",
    },
    "memory_saved": {
        "tint": "sage", "breath": True, "blink": True,
        "eyes": _eyes(shape="crescent_up", scale=0.98),
        "mouth": {"kind": "smile", "scale": 0.95},
        "glyphs": ["checkmark"], "motion": "none",
    },
    "sync_pulse": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.95),
        "mouth": {"kind": "smile", "scale": 0.85},
        "glyphs": ["lightning"], "motion": "munch",
    },
    "privacy_shield": {
        "tint": "mist", "breath": False, "blink": False,
        "eyes": _eyes(shape="line", scale=1.0, opacity=0.4),
        "mouth": {"kind": "flat", "scale": 0.7, "opacity": 0.3},
        "glyphs": ["zzz"], "motion": "none",
    },
    "rate_limited": {
        "tint": "amber", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.9, dy=4),
        "mouth": {"kind": "hourglass" if False else "flat", "scale": 0.9},
        "glyphs": ["hourglass"], "motion": "none",
    },
    "offline_lost": {
        "tint": "coral", "breath": True, "blink": True,
        "eyes": _eyes(shape="spiral", scale=0.9),
        "mouth": {"kind": "wavy", "scale": 1.0},
        "glyphs": ["warning_bang"], "motion": "dizzy_spiral",
    },
    "night_watch": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.85, dy=2, lid_top=0.3),
        "mouth": {"kind": "flat", "scale": 0.75, "opacity": 0.6},
        "glyphs": ["zzz"], "motion": "none",
    },
    # --- dock / home / weather (kept for completeness) ---
    "dock_snap": {
        "tint": "cyan", "breath": True, "blink": False,
        "eyes": _eyes(shape="star4", scale=0.95),
        "mouth": {"kind": "wide_smile", "scale": 1.0},
        "glyphs": ["spark_exclaim"], "motion": "bounce",
    },
    "undock_float": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.95, dy=-4),
        "mouth": {"kind": "circle_o", "scale": 0.8},
        "glyphs": [], "motion": "bounce",
    },
    "drive_forward": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=1.0, dx=10),
        "mouth": {"kind": "smile", "scale": 0.9},
        "glyphs": ["lightning"], "motion": "reading_scan",
    },
    "turn_peek": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.95, dx=16),
        "mouth": {"kind": "smile", "scale": 0.9},
        "glyphs": [], "motion": "none",
    },
    "head_up_sky": {
        "tint": "ivory", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.95, dy=-6),
        "mouth": {"kind": "smile", "scale": 1.0},
        "glyphs": ["sun_rays"], "motion": "none",
    },
    "head_down_floor": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.95, dy=8),
        "mouth": {"kind": "flat", "scale": 0.8, "opacity": 0.6},
        "glyphs": ["sigh_puff"], "motion": "none",
    },
    "charging_pulse": {
        "tint": "sage", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.95),
        "mouth": {"kind": "smile", "scale": 0.9},
        "glyphs": ["lightning"], "motion": "munch",
    },
    "low_battery": {
        "tint": "coral", "breath": True, "blink": True,
        "eyes": _eyes(shape="line", scale=0.9, opacity=0.6),
        "mouth": {"kind": "flat", "scale": 0.7, "opacity": 0.5},
        "glyphs": ["warning_bang"], "motion": "none",
    },
    "fill_light_glow": {
        "tint": "ivory", "breath": True, "blink": False,
        "eyes": _eyes(shape="orb", scale=1.0),
        "mouth": {"kind": "smile", "scale": 1.0},
        "glyphs": ["sun_rays"], "motion": "none",
    },
    "home_command": {
        "tint": "cyan", "breath": True, "blink": True,
        "eyes": _eyes(shape="orb", scale=0.98),
        "mouth": {"kind": "smirk", "scale": 0.9},
        "glyphs": [], "motion": "none",
    },
    "weather_sunny": {
        "tint": "ivory", "breath": True, "blink": True,
        "eyes": _eyes(shape="crescent_up", scale=0.95),
        "mouth": {"kind": "wide_smile", "scale": 0.95},
        "glyphs": ["sun_rays"], "motion": "none",
    },
    "weather_rain_chill": {
        "tint": "mist", "breath": True, "blink": True,
        "eyes": _eyes(shape="crescent_down", scale=0.9, dy=4),
        "mouth": {"kind": "flat", "scale": 0.85, "opacity": 0.7},
        "glyphs": ["teardrop"], "motion": "none",
    },
}


def resolve(mood):
    """Any word -> canonical mood name. Unknown words -> neutral."""
    key = str(mood or "").strip().lower().replace("-", "_").replace(" ", "_")
    if key in RECIPES:
        return key
    return ALIASES.get(key, "neutral")


def clamp_seconds(seconds):
    try:
        secs = int(seconds) if seconds is not None else 3
    except (TypeError, ValueError):
        secs = 3
    return max(1, min(6, secs))


def payload_for(mood, seconds=None):
    """Full recipe JSON for the page. Unknown mood -> neutral recipe."""
    name = resolve(mood)
    recipe = dict(RECIPES[name])
    recipe["name"] = name
    recipe["base"] = BASE_FALLBACK.get(name, "idle")
    recipe["seconds"] = clamp_seconds(seconds)
    recipe["tint_colors"] = TINTS.get(recipe.get("tint", "cyan"), TINTS["cyan"])
    return recipe


def all_names():
    return sorted(RECIPES)
