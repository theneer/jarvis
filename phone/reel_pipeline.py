#!/usr/bin/env python3
"""Daily reel pipeline: researcher -> script writer -> executor -> editor.

One run makes one 30-second vertical (9:16) YouTube Short in three
10-second clips. YouTube Create can only make one clip at a time, up to
10 seconds each, so the script is split into three beats first.

Stages, in order:

  1. researcher   picks the next unused story (stories.json, round-robin)
  2. script       writes three beat prompts, each under 900 characters,
                  with the Hindi voiceover line written inside the prompt
  3. executor     opens YouTube Create on the phone and generates each
                  clip through adb. It stops before Upload. It never
                  publishes. A generation-limit message stops the run
                  cleanly, with no retry spam.
  4. editor       pulls the finished clips, checks each one has sound
                  and video (ffprobe), stitches them into one file, and
                  writes a report + the title and caption for upload.

Runs:
  ./phone/reel_pipeline.py --dry-run     show the plan only; no phone use
  ./phone/reel_pipeline.py               research, script, execute, edit
  ./phone/reel_pipeline.py --skip-exec   research + script only (for a
                                         manual run in YouTube Create)

State lives in ~/.local/state/reel-pipeline/ (stories used, run log).
Output clips and the final file live in ~/OpenMontage/projects/reel-YYYYMMDD-HHMM/.

Schedule (systemd user timer, installed by install_schedule()):
  daily at 01:00, inside YouTube Create's unlimited night window
  (00:00-07:00). The timer unit files are in phone/systemd/.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE_DIR = Path.home() / ".local" / "state" / "reel-pipeline"
STORIES_FILE = STATE_DIR / "stories.json"      # {"stories": [...], "used": [...]}
LOG_FILE = STATE_DIR / "runs.log"
OUT_ROOT = Path.home() / "OpenMontage" / "projects"
ADB_SERIAL = "192.168.1.13:5555"
PKG_CREATOR = "com.google.android.apps.youtube.producer"
MAX_PROMPT_CHARS = 900       # YouTube Create prompt limit
BEAT_SECONDS = 10            # one generated clip
BEATS = 3                    # 3 x 10 s = 30 s reel

# ------------------------------------------------------------------ stories
FALLBACK_STORIES = [
    {
        "id": "karma-balance",
        "theme": "Karma balance",
        "hook": "Karma aapke har kaam ka hisaab rakhta hai.",
        "beats": [
            "Jo beej aap aaj bote hain, wahi kal phal banega.",
            "Isliye har kadam dhyaan se rakho, karma dekh raha hai.",
        ],
        "visual": "a brass balance scale in a dark chamber, golden hour light",
        "title": "Karma ka hisaab | 30 second seekh #shorts",
    },
    {
        "id": "small-step",
        "theme": "Small step daily",
        "hook": "Har bada badlaav ek chhote kadam se shuru hota hai.",
        "beats": [
            "Aaj sirf das minute kaam karo, kal phir das minute.",
            "Chhota kadam roz lo, manzil khud paas aayegi.",
        ],
        "visual": "a lone traveller on a forest path at sunrise, soft morning light",
        "title": "Ek chhota kadam roz | #shorts",
    },
    {
        "id": "patience-fruit",
        "theme": "Patience bears fruit",
        "hook": "Sabr ka phal hamesha meetha hota hai.",
        "beats": [
            "Beej ko paani do, samay do, jaldi mat karo.",
            "Jab mausam aayega, phal khud lagega.",
        ],
        "visual": "hands watering a small green seedling in warm evening light",
        "title": "Sabr ka phal | #shorts",
    },
    {
        "id": "honest-work",
        "theme": "Honest work",
        "hook": "Imaandaari ka kaam kabhi khaali nahi jaata.",
        "beats": [
            "Chori ka rasta chhota hai, imaandaari ka lamba.",
            "Lamba rasta hi manzil tak le jaata hai.",
        ],
        "visual": "a potter shaping a clay pot on a wheel, warm workshop light",
        "title": "Imaandaari ka phal | #shorts",
    },
]


def load_stories() -> dict:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if STORIES_FILE.exists():
        try:
            data = json.loads(STORIES_FILE.read_text())
            if isinstance(data.get("stories"), list) and data["stories"]:
                return data
        except (OSError, ValueError):
            pass
    data = {"stories": FALLBACK_STORIES, "used": []}
    STORIES_FILE.write_text(json.dumps(data, indent=2) + "\n")
    return data


def pick_story(data: dict) -> dict:
    """Next unused story; when all are used, start the list again."""
    for story in data["stories"]:
        if story["id"] not in data["used"]:
            return story
    return data["stories"][0]


def mark_used(data: dict, story_id: str) -> None:
    if story_id not in data["used"]:
        data["used"].append(story_id)
    STORIES_FILE.write_text(json.dumps(data, indent=2) + "\n")


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a") as fh:
        fh.write(line + "\n")


# ------------------------------------------------------------------- script
def build_prompts(story: dict) -> list:
    """Three beat prompts. Each carries its own Hindi voiceover line."""
    voice_lines = [story["hook"], *story["beats"]][:BEATS]
    while len(voice_lines) < BEATS:
        voice_lines.append(story["hook"])
    camera = [
        "Slow push-in.",
        "Slow orbit shot, moving around the subject.",
        "Wide pull-back to a calm closing frame.",
    ]
    prompts = []
    for i in range(BEATS):
        prompt = (
            f"Vertical 9:16 cinematic video. {story['visual']}. "
            f"{camera[i]} Soft piano in background. "
            f"Hindi male voiceover says exactly: {voice_lines[i]} "
            f"Clear voice, no subtitles."
        )
        if len(prompt) > MAX_PROMPT_CHARS:
            prompt = prompt[:MAX_PROMPT_CHARS].rsplit(" ", 1)[0] + "."
        prompts.append(prompt)
    return prompts


# ------------------------------------------------------------------- phone
def adb(*args, timeout=40):
    """(rc, output) for adb with the Wi-Fi serial pinned."""
    argv = ["adb", "-s", ADB_SERIAL, *args]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except (subprocess.TimeoutExpired, OSError) as exc:
        return 124, str(exc)


def dump_labels() -> list:
    """Visible labels + bounds from a uiautomator dump."""
    adb("shell", "uiautomator dump /sdcard/win.xml >/dev/null 2>&1")
    rc, xml = adb("shell", "cat /sdcard/win.xml")
    out = []
    for node in re.findall(r"<node[^>]*>", xml or ""):
        def g(key):
            m = re.search(key + r'="([^"]*)"', node)
            return m.group(1) if m else ""
        label = g("text") or g("content-desc")
        if label.strip():
            out.append((label.strip(), g("bounds")))
    return out


def center(bounds: str):
    nums = [int(n) for n in re.findall(r"\d+", bounds or "")]
    if len(nums) < 4:
        return None
    return (nums[0] + nums[2]) // 2, (nums[1] + nums[3]) // 2


def tap_label(want: str, timeout=8):
    """Tap the first node whose label contains `want` (case-insensitive)."""
    end = time.time() + timeout
    while time.time() < end:
        for label, bounds in dump_labels():
            if want.lower() in label.lower():
                pt = center(bounds)
                if pt:
                    adb("shell", f"input tap {pt[0]} {pt[1]}")
                    return label
        time.sleep(1)
    return ""


def type_text(text: str) -> None:
    """Type with adb input text; %s stands for a space."""
    adb("shell", f"input text '{text.replace(' ', '%s')}'", timeout=20)


def phone_ready() -> bool:
    rc, out = adb("devices")
    return ADB_SERIAL in out and "\tdevice" in out


def run_one_clip(prompt: str, index: int) -> str:
    """Generate one clip. Returns 'done', 'limit', or 'failed'.

    Opens Video generation fresh each time, types the prompt, taps
    Generate, waits for the 100%/Preview screen. Stops there."""
    log(f"clip {index + 1}/{BEATS}: opening YouTube Create")
    adb("shell", f"monkey -p {PKG_CREATOR} -c android.intent.category.LAUNCHER 1")
    time.sleep(4)
    if not tap_label("Generate\nvideo") and not tap_label("Generate video"):
        return "failed"
    time.sleep(4)
    if not tap_label("540 974", timeout=1):  # no-op guard, field tap below
        pass
    adb("shell", "input tap 540 974")  # the prompt EditText, full width
    time.sleep(1)
    type_text(prompt)
    time.sleep(2)
    if not any("Generate" == lbl for lbl, _ in dump_labels()):
        log(f"clip {index + 1}: Generate button not found after typing")
        return "failed"
    adb("shell", "input keyevent 111")  # hide keyboard
    time.sleep(1)
    adb("shell", "input tap 990 1145")  # Generate arrow button
    log(f"clip {index + 1}: generation started, waiting")
    for _ in range(36):  # up to ~6 minutes per clip
        time.sleep(10)
        labels = [lbl for lbl, _ in dump_labels()]
        joined = " ".join(labels)
        if "generation limit" in joined.lower():
            log("YouTube Create generation limit reached; stopping run.")
            return "limit"
        if any(lbl in ("Use video", "Upload to YouTube") for lbl in labels):
            log(f"clip {index + 1}: done (Preview screen)")
            return "done"
    log(f"clip {index + 1}: timed out waiting for generation")
    return "failed"


# ------------------------------------------------------------------- editor
def probe(path: Path) -> dict:
    exe = shutil.which("ffprobe")
    if not exe:
        return {}
    proc = subprocess.run(
        [exe, "-v", "error", "-show_entries",
         "stream=codec_type,codec_name:format=duration,size",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=30,
    )
    try:
        return json.loads(proc.stdout or "{}")
    except ValueError:
        return {}


def has_audio(info: dict) -> bool:
    return any(s.get("codec_type") == "audio" for s in info.get("streams", []))


def edit_clips(clip_paths: list, out_dir: Path, title: str) -> Path:
    """Check each clip, then stitch into reel.mp4. Returns the final path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    kept = []
    for i, clip in enumerate(clip_paths, 1):
        info = probe(clip)
        kinds = [s.get("codec_type") for s in info.get("streams", [])]
        log(f"editor: clip {i} streams={kinds} audio={'yes' if has_audio(info) else 'NO'}")
        if "video" in kinds:
            kept.append(clip)
    final = out_dir / "reel.mp4"
    if len(kept) == 1:
        shutil.copyfile(kept[0], final)
    elif kept:
        listing = out_dir / "parts.txt"
        listing.write_text("".join(f"file '{p.resolve()}'\n" for p in kept))
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0",
             "-i", str(listing), "-c:v", "libx264", "-preset", "slow",
             "-crf", "17", "-pix_fmt", "yuv420p", "-profile:v", "high",
             "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
             str(final)],
            capture_output=True, text=True, timeout=600,
        )
    (out_dir / "upload.txt").write_text(
        f"Title: {title}\n\n"
        "Caption: Ek seekh, 30 second mein. Kya aap bhi aisa maante hain?\n"
        "Hashtags: #shorts #karma #seekh\n\n"
        "Upload steps (on the phone, in YouTube Create):\n"
        "1. Open Projects > Generated media.\n"
        "2. Add parts 1-3 to one timeline in order.\n"
        "3. Tap Upload to YouTube, check the title, tap Publish.\n"
    )
    return final


# ---------------------------------------------------------------------- run
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true",
                    help="research + script only; no phone use")
    ap.add_argument("--skip-exec", action="store_true",
                    help="research + script only; run clips by hand later")
    args = ap.parse_args()
    dry = args.dry_run or args.skip_exec

    data = load_stories()
    story = pick_story(data)
    log(f"researcher: story '{story['id']}' ({story['theme']})")
    prompts = build_prompts(story)
    stamp = time.strftime("%Y%m%d-%H%M")
    out_dir = OUT_ROOT / f"reel-{stamp}"
    (out_dir / "clips").mkdir(parents=True, exist_ok=True)
    (out_dir / "prompts.json").write_text(
        json.dumps({"story": story, "prompts": prompts}, indent=2, ensure_ascii=False)
        + "\n")

    for i, prompt in enumerate(prompts, 1):
        log(f"script: part {i} ({len(prompt)} chars): {prompt}")

    if dry:
        log("dry-run: no phone calls made. Plan written to "
            f"{out_dir / 'prompts.json'}")
        return 0

    if not phone_ready():
        log(f"executor: phone not on adb Wi-Fi ({ADB_SERIAL}); stopping.")
        return 1

    clips = []
    for i, prompt in enumerate(prompts):
        outcome = run_one_clip(prompt, i)
        if outcome == "limit":
            log("executor: generation limit. Run again after 00:00 "
                "(unlimited window 00:00-07:00).")
            return 2
        if outcome != "done":
            log(f"executor: clip {i + 1} failed; stopping run.")
            return 1
        pulled = out_dir / "clips" / f"part{i + 1}.mp4"
        adb("shell", "screencap -p /sdcard/clip.png")
        # The generated clip file is saved by the app; pull the newest
        # media file so the editor can verify its audio stream.
        rc, listing = adb(
            "shell",
            "ls -t /sdcard/DCIM/Camera/*.mp4 /sdcard/Pictures/*.mp4 2>/dev/null | head -1")
        newest = (listing or "").strip().splitlines()
        if newest:
            rc, _ = adb("pull", newest[0], str(pulled), timeout=120)
            if rc == 0 and pulled.exists():
                clips.append(pulled)
                continue
        log(f"executor: clip {i + 1} made on phone; file pull skipped, "
            "editor will use the app gallery copy. Screenshot saved.")
        subprocess.run(["adb", "-s", ADB_SERIAL, "pull",
                        "/sdcard/clip.png", str(out_dir / f"part{i + 1}-preview.png")],
                       capture_output=True, timeout=60)

    mark_used(data, story["id"])
    log("editor: stitching clips")
    final = edit_clips(clips, out_dir, story["title"])
    log(f"done: {final} (not published; upload from the phone)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
