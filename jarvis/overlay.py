"""A transparent, click-through buddy that lives next to the mouse cursor.

``overlay.style = "cat"`` (the default) draws the original oneko sprites.
``"kitten3d"`` selects the optional software-rendered GLB in
:mod:`jarvis.kitten3d`, and ``"orb"`` restores the old glowing sphere. The 3D
frame is cached by yaw and size, so the 58k-triangle asset is not rebuilt on
every GTK tick.

If the sprites or GLB are missing, the overlay falls back to the other cat
(and then to a cairo-drawn head), so the daemon still starts.

GTK3 + an RGBA visual gives real per-pixel transparency on a composited GNOME
session, which tkinter cannot do on X11 (its -transparentcolor is Windows-only).
"""

from __future__ import annotations

import math
import random
import threading
import time
from typing import Optional, Tuple

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango, PangoCairo  # noqa: E402

from .sprites import SPRITE_DIR, frame_name, missing_frames, pose_name

WIDTH, HEIGHT = 460, 210
INSET_X, INSET_Y = 46.0, 40.0   # cat/orb centre inside the window at rest
ORB_DX, ORB_DY = 22.0, 20.0     # orb centre relative to the cursor
CAT_DX, CAT_DY = 44.0, 36.0     # keep the pointer visible beside the cat
ROAM_SPEED = 115.0             # px/s while wandering on its own
ZOOM_SPEED = 265.0             # short excited dashes
POUNCE_SPEED = 340.0           # a quick pounce at a nearby target
ROAM_PAUSE = (0.9, 3.4)        # seconds to sniff around between targets
PLAY_PAUSE = (0.35, 1.25)      # shorter breather after a play move
PET_MESSAGES = ("Purrrr 💗", "Mrrp! 💗", "That's the spot 💗", "More pets, please 💗")
PET_SECONDS = 2.4

COLORS = {
    "idle": (0.30, 0.86, 1.00),
    "listening": (0.25, 1.00, 0.66),
    "thinking": (1.00, 0.76, 0.30),
    "speaking": (0.36, 0.90, 1.00),
    "acting": (0.62, 0.78, 1.00),
    "error": (1.00, 0.38, 0.42),
}


class Overlay:
    def __init__(self, config: dict):
        opts = config.get("overlay", {})
        self.style = str(opts.get("style", "cat")).lower()
        if self.style not in ("cat", "kitten3d", "orb"):
            self.style = "cat"
        self.radius = float(opts.get("orb_radius", 13))
        self.cat_size = max(40, min(128, int(opts.get("cat_size", 72) or 72)))
        self.click_through = bool(opts.get("click_through", True))
        self.show_bubble = bool(opts.get("show_bubble", True))
        self.bubble_seconds = float(opts.get("bubble_seconds", 9))
        self.follow = bool(opts.get("follow_cursor", False))
        self.interactive = bool(opts.get("interactive", True))
        self.sleep_after = max(0.0, float(opts.get("sleep_after_s", 45) or 0))
        self.water_minutes = max(0.0, float(opts.get("water_reminder_minutes", 45) or 0))
        self.water_message = str(opts.get("water_message", "Water break? 💧"))
        self.health_minutes = max(0.0, float(opts.get("health_reminder_minutes", 60) or 0))
        self.health_message = str(opts.get(
            "health_message", "Quick check-in: stretch, rest your eyes, and take a breath. 🌿"))
        self._kitten = None
        self._kitten_pixbufs: dict[tuple[float, int], tuple] = {}
        self._kitten_yaw = 0.0
        self._kitten_warm = False
        if self.style == "kitten3d":
            try:
                from .kitten3d import KITTEN_PATH, KittenRenderer
                self._kitten = KittenRenderer(KITTEN_PATH)
                print(f"jarvis: 3D kitten ready ({len(self._kitten.triangles)} triangles)")
            except Exception as exc:  # noqa: BLE001 - a missing asset must not stop the daemon
                print(f"jarvis: 3D kitten unavailable ({exc}); using the 2D cat")
                self.style = "cat"
        self._cat_like = self.style in ("cat", "kitten3d")
        self._dx, self._dy = ((CAT_DX, CAT_DY) if self._cat_like
                              else (ORB_DX, ORB_DY))

        self.state = "idle"
        self.text = ""
        self.text_until = 0.0
        self.text_shown = 0.0
        self._highlight: Optional[Tuple[int, int, float]] = None
        self._font = Pango.FontDescription("Cantarell 11")
        self._font_bold = Pango.FontDescription("Cantarell Bold 11")
        self._layout_cache: Optional[Tuple[str, int, int, int, int]] = None
        self._alpha = 0.0
        self._win_pos = (0, 0)
        self._orb = (24.0, 24.0)
        self._pointer = (0, 0)
        self._started = time.time()
        self._state_since = self._started
        self._last_pointer = (0, 0)
        self._last_motion = self._started
        self._last_tick = self._started
        self._resting = False
        self._roam_pos: Optional[Tuple[float, float]] = None
        self._roam_target: Optional[Tuple[float, float]] = None
        self._roam_pause_until = 0.0
        self._travel_dir: Tuple[float, float] = (0.0, 0.0)
        self._moving = False
        self._roam_mode = "walk"
        self._roam_speed = ROAM_SPEED
        self._pose = ""
        self._pose_started = 0.0
        self._pose_until = 0.0
        self._pose_dir: Tuple[float, float] = (0.0, 1.0)
        self._dust: list[Tuple[float, float, float]] = []
        self._last_dust = 0.0
        self._bandit_target: Optional[Tuple[float, float]] = None
        self._bandit_until = 0.0
        self._bandit_arrived = False
        self._bandit_label = ""
        self._pet_until = 0.0
        self._last_pet = 0.0
        self._hearts: list[Tuple[float, float, float, float]] = []
        self._input_key: Optional[Tuple] = None
        self._pixbufs: dict[tuple[str, int], Optional[GdkPixbuf.Pixbuf]] = {}
        self._sprite_missing = missing_frames()
        if self._cat_like and self.style == "cat" and self._sprite_missing:
            print("jarvis: cat sprites missing (%s); using cairo fallback"
                  % ", ".join(self._sprite_missing[:4]))
        now = time.time()
        self._next_water = now + self.water_minutes * 60 if self.water_minutes else 0.0
        self._next_health = now + self.health_minutes * 60 if self.health_minutes else 0.0
        if self.water_minutes or self.health_minutes:
            GLib.timeout_add_seconds(30, self._reminder_tick)

        self.win = Gtk.Window(type=Gtk.WindowType.POPUP)
        self.win.set_decorated(False)
        self.win.set_resizable(False)
        self.win.set_keep_above(True)
        self.win.set_skip_taskbar_hint(True)
        self.win.set_skip_pager_hint(True)
        self.win.set_accept_focus(False)
        self.win.set_focus_on_map(False)
        self.win.set_app_paintable(True)
        self.win.set_default_size(WIDTH, HEIGHT)
        self.win.set_size_request(WIDTH, HEIGHT)

        screen = self.win.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.win.set_visual(visual)
        else:
            print("jarvis: no compositing manager; overlay will have a dark box")

        self.area = Gtk.DrawingArea()
        self.area.set_size_request(WIDTH, HEIGHT)
        self.area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.area.connect("draw", self._draw)
        self.area.connect("button-press-event", self._on_button_press)
        self.win.add(self.area)
        self.win.show_all()
        self.win.move(-WIDTH * 2, -HEIGHT * 2)

        GLib.idle_add(self._after_realize)
        GLib.timeout_add(16, self._tick)

    # ------------------------------------------------------------------ surface
    def _after_realize(self):
        self._apply_input_shape(force=True)
        return False

    def _apply_input_shape(self, force: bool = False):
        """Only the cat itself takes clicks; the rest passes through.

        An empty/full input region would either make the whole 460x210 popup a
        click trap or make the cat impossible to pet, so the hit area follows
        the cat's current spot inside the window.
        """
        gdk_window = self.win.get_window()
        if gdk_window is None:
            return
        if not self.click_through:
            key = ("all",)
            region = cairo.Region(cairo.RectangleInt(0, 0, WIDTH, HEIGHT))
        elif not self.interactive:
            key = ("none",)
            region = cairo.Region()
        else:
            radius = max(24, int(self.cat_size * (0.82 if self._kitten else 0.60)))
            cx, cy = int(self._orb[0]), int(self._orb[1])
            key = (cx, cy, radius)
            region = cairo.Region(cairo.RectangleInt(
                cx - radius, cy - radius, radius * 2, radius * 2))
        if force or key != self._input_key:
            gdk_window.input_shape_combine_region(region, 0, 0)
            self._input_key = key

    def close(self):
        Gtk.main_quit()

    # -------------------------------------------------------------------- state
    def set_state(self, state: str):
        state = state if state in COLORS else "idle"
        if state != self.state:
            self.state = state
            self._state_since = time.time()
        self._resting = False
        self._last_motion = time.time()
        self._moving = False
        self._travel_dir = (0.0, 0.0)
        self._pose = ""
        self._pose_until = 0.0
        self._roam_target = None
        self._roam_mode = "walk"
        self._roam_speed = ROAM_SPEED
        self._bandit_target = None
        self._bandit_until = 0.0
        self._bandit_arrived = False

    @property
    def sprite_ready(self) -> bool:
        """True when the selected cat art is present (used by startup health)."""
        if self.style == "kitten3d":
            return self._kitten is not None
        if self.style == "cat":
            return not self._sprite_missing
        return True

    def say(self, text: str, seconds: float | None = None):
        self.text = (text or "").strip()
        self.text_shown = time.time()
        self.text_until = self.text_shown + (seconds or self.bubble_seconds)

    def clear_text(self):
        self.text = ""
        self.text_until = 0.0

    def pet(self):
        """A click on the cat: happy wiggle, hearts, and a little meow."""
        now = time.time()
        if now - self._last_pet < 0.2:
            return
        self._last_pet = now
        self._pet_until = now + PET_SECONDS
        self._resting = False
        self._last_motion = now
        self._moving = False
        for i in range(4):
            self._hearts.append((now + i * 0.07,
                                 random.uniform(-24.0, 24.0),
                                 random.uniform(-12.0, 10.0),
                                 random.uniform(7.0, 12.0)))
        if len(self._hearts) > 40:
            del self._hearts[:-40]
        if self.state == "idle":
            self.say(random.choice(PET_MESSAGES), PET_SECONDS + 0.2)

    def _on_button_press(self, _widget, event):
        if event.button == 1:
            self.pet()
            return True
        return False

    def highlight(self, x: int, y: int, seconds: float = 1.6):
        self._highlight = (int(x), int(y), time.time() + seconds)

    def bandit(self, x: int, y: int, label: str = "", seconds: float = 8.0):
        """Send the cat on a short TabBandit-style dash to a cleanup target."""
        now = time.time()
        self._bandit_target = (float(x), float(y))
        self._bandit_until = now + max(1.5, seconds)
        self._bandit_arrived = False
        self._bandit_label = label
        self._roam_target = None
        self._roam_pause_until = 0.0
        self._roam_mode = "bandit"
        self._roam_speed = ZOOM_SPEED
        self._pose = ""
        self._pose_until = 0.0
        self._resting = False
        self._last_motion = now

    def bandit_done(self, closed: bool):
        """End the mission; a successful pinch leaves a little heart trail."""
        now = time.time()
        if closed and self._roam_pos:
            x, y = self._roam_pos
            for i in range(3):
                self._hearts.append((now + i * 0.06,
                                     random.uniform(-18.0, 18.0),
                                     random.uniform(-16.0, 2.0),
                                     random.uniform(6.0, 10.0)))
        self._bandit_target = None
        self._bandit_until = 0.0
        self._bandit_arrived = False
        self._bandit_label = ""
        self._roam_mode = "walk"
        self._roam_speed = ROAM_SPEED
        self._roam_target = None
        self._roam_pause_until = now + random.uniform(0.3, 0.9)

    # --------------------------------------------------------------------- tick
    def _pointer_pos(self):
        display = Gdk.Display.get_default()
        seat = display.get_default_seat()
        pointer = seat.get_pointer()
        _, x, y = pointer.get_position()
        return int(x), int(y)

    def _monitor_geometry(self, x: int, y: int):
        display = Gdk.Display.get_default()
        monitor = display.get_monitor_at_point(x, y)
        return monitor.get_geometry()

    def _monitor_workarea(self, x: int, y: int):
        display = Gdk.Display.get_default()
        monitor = display.get_monitor_at_point(x, y)
        return monitor.get_workarea()

    # ------------------------------------------------------------------- roam
    def _pick_target(self, work, x: float, y: float,
                     min_jump: float | None = None) -> Tuple[float, float]:
        margin = max(28.0, self.cat_size * 0.62)
        left, right = work.x + margin, work.x + work.width - margin
        top, bottom = work.y + margin, work.y + work.height - margin
        if right <= left or bottom <= top:
            return work.x + work.width / 2.0, work.y + work.height / 2.0

        if min_jump is None:
            min_jump = min(260.0, max(80.0, max(work.width, work.height) * 0.22))
        target = (x, y)
        for _ in range(12):
            target = (random.uniform(left, right), random.uniform(top, bottom))
            if math.hypot(target[0] - x, target[1] - y) >= min_jump:
                break
        return target

    def _after_arrival(self, now: float,
                       direction: Tuple[float, float] | None = None):
        """Pick the next little cat thing: groom, scratch, zoom, or pounce."""
        roll = random.random()
        self._roam_mode = "walk"
        self._roam_speed = ROAM_SPEED
        if roll < 0.22:
            self._pose = random.choice(("groom", "scratch"))
            self._pose_started = now
            self._pose_until = now + random.uniform(1.1, 2.4)
            self._pose_dir = direction or (0.0, 1.0)
            self._roam_pause_until = self._pose_until + random.uniform(0.2, 0.7)
            self._last_motion = now
        elif roll < 0.42:
            self._roam_mode = "zoom"
            self._roam_speed = ZOOM_SPEED
            self._roam_pause_until = now + random.uniform(*PLAY_PAUSE)
        elif roll < 0.58:
            self._roam_mode = "pounce"
            self._roam_speed = POUNCE_SPEED
            self._roam_pause_until = now + random.uniform(*PLAY_PAUSE)
        else:
            self._roam_pause_until = now + random.uniform(*ROAM_PAUSE)

    def _roam_step(self, now: float, dt: float) -> Tuple[float, float]:
        """Walk, zoom, pounce, groom, or dash to a cleanup target."""
        if self._roam_pos is None:
            return 0.0, 0.0
        x, y = self._roam_pos
        work = self._monitor_workarea(int(x), int(y))
        margin = max(28.0, self.cat_size * 0.62)
        left, right = work.x + margin, work.x + work.width - margin
        top, bottom = work.y + margin, work.y + work.height - margin
        x = min(max(x, left), right)
        y = min(max(y, top), bottom)

        if now < self._pet_until:
            self._bandit_target = None
            self._moving = False
            self._travel_dir = (0.0, 0.0)
            self._roam_pos = (x, y)
            return x, y

        # The cleanup mission outranks the normal idle rules: the cat should
        # sprint to the stale window even while its question bubble is open.
        if self._bandit_target is not None:
            if self.state != "idle" or now >= self._bandit_until:
                self._bandit_target = None
                self._bandit_arrived = False
                self._roam_mode = "walk"
                self._roam_speed = ROAM_SPEED
            else:
                tx, ty = self._bandit_target
                dx, dy = tx - x, ty - y
                distance = math.hypot(dx, dy)
                step = ZOOM_SPEED * min(max(dt, 0.0), 0.08)
                if distance <= max(4.0, step):
                    x, y = tx, ty
                    self._bandit_arrived = True
                    self._moving = False
                    self._travel_dir = (0.0, 0.0)
                    self._last_motion = now
                else:
                    ux, uy = dx / distance, dy / distance
                    x += ux * step
                    y += uy * step
                    self._travel_dir = (ux, uy)
                    self._moving = True
                    self._last_motion = now
                x = min(max(x, left), right)
                y = min(max(y, top), bottom)
                self._roam_pos = (x, y)
                return x, y

        if now < self._pose_until:
            self._moving = False
            self._travel_dir = (0.0, 0.0)
            self._roam_pos = (x, y)
            return x, y
        self._pose = ""

        if (self.state != "idle" or self.text or self._resting):
            self._moving = False
            self._travel_dir = (0.0, 0.0)
            self._roam_pos = (x, y)
            return x, y

        if self._roam_target is None:
            if now < self._roam_pause_until:
                self._moving = False
                self._travel_dir = (0.0, 0.0)
                self._roam_pos = (x, y)
                return x, y
            min_jump = None
            if self._roam_mode == "zoom":
                min_jump = 320.0
            elif self._roam_mode == "pounce":
                min_jump = 120.0
            self._roam_target = self._pick_target(work, x, y, min_jump=min_jump)

        tx, ty = self._roam_target
        dx, dy = tx - x, ty - y
        distance = math.hypot(dx, dy)
        step = self._roam_speed * min(max(dt, 0.0), 0.08)
        if distance <= max(0.5, step):
            x, y = tx, ty
            self._roam_target = None
            self._moving = False
            arrived_dir = self._travel_dir
            self._travel_dir = (0.0, 0.0)
            self._after_arrival(now, arrived_dir)
        else:
            ux, uy = dx / distance, dy / distance
            x += ux * step
            y += uy * step
            self._travel_dir = (ux, uy)
            self._moving = True
            self._last_motion = now
            if (self._roam_mode in ("zoom", "pounce")
                    and now - self._last_dust > 0.08):
                self._dust.append((x, y, now))
                self._last_dust = now
                if len(self._dust) > 20:
                    del self._dust[:-20]

        x = min(max(x, left), right)
        y = min(max(y, top), bottom)
        self._roam_pos = (x, y)
        return x, y

    def _tick(self):
        self._pointer = self._pointer_pos()
        px, py = self._pointer
        now = time.time()
        dt = min(0.08, max(0.0, now - self._last_tick))
        self._last_tick = now

        if self.follow:
            anchor_x, anchor_y = px, py
        else:
            if self._roam_pos is None:
                work = self._monitor_workarea(px, py)
                self._roam_pos = (work.x + work.width * 0.5,
                                  work.y + work.height * 0.55)
                self._roam_pause_until = now + 0.8
                self._last_motion = now
            anchor_x, anchor_y = self._roam_step(now, dt)

        geo = self._monitor_geometry(int(anchor_x), int(anchor_y))
        left, top, right, bottom = geo.x, geo.y, geo.x + geo.width, geo.y + geo.height

        # The cat's window is kept on-screen; at an edge the cat slides inside
        # the window and the bubble flips to its other side. Keeping a fixed
        # inset (instead of pinning the window to the pointer) means clamping
        # can never draw the cat outside its own window.
        wx = anchor_x - INSET_X + self._dx
        wy = anchor_y - INSET_Y + self._dy
        wx = max(left, min(wx, right - WIDTH))
        wy = max(top, min(wy, bottom - HEIGHT))

        if (wx, wy) != self._win_pos:
            self.win.move(wx, wy)
            self._win_pos = (wx, wy)
        # Keep the whole cat (and its tail) inside the window.
        margin = (max(14.0, self.cat_size * (0.78 if self._kitten else 0.55))
                  if self._cat_like else max(14.0, self.radius * 1.9))
        self._orb = (min(max(anchor_x - wx + self._dx, margin), WIDTH - margin),
                     min(max(anchor_y - wy + self._dy, margin), HEIGHT - margin))
        self._apply_input_shape()

        # An expired bubble must actually stop counting as "busy", otherwise a
        # single greeting would stop the cat from ever napping or reminding.
        if self.text and now >= self.text_until:
            self.text = ""
            self.text_until = 0.0

        # Pointer movement or an independent step wakes a resting cat; the
        # bubble keeps it awake so it never hides an answer.
        if self._pointer != self._last_pointer:
            self._last_pointer = self._pointer
            self._last_motion = now
        self._resting = bool(
            self._cat_like and self.sleep_after
            and self.state == "idle" and not self.text
            and now >= self._pet_until
            and now - self._last_motion > self.sleep_after
        )

        target_alpha = 0.70 if self.state == "idle" and not self.text else 1.0
        if self._moving:
            target_alpha = 1.0
        if self._resting:
            target_alpha = 0.72
        self._alpha += (target_alpha - self._alpha) * 0.2
        self.area.queue_draw()
        return True

    def _reminder_tick(self):
        """Show gentle water/wellness hints only when the cat is free to nudge."""
        if not self.water_minutes and not self.health_minutes:
            return False
        now = time.time()
        if self.state != "idle" or self.text:
            return True

        message = None
        # Water is the shorter default interval. If reminders become due at the
        # same time, show one now and leave the other due for the next free tick.
        water_due = self.water_minutes and now >= self._next_water
        health_due = self.health_minutes and now >= self._next_health
        if water_due and (not health_due or self._next_water <= self._next_health):
            message = self.water_message
            self._next_water = now + self.water_minutes * 60
        elif health_due:
            message = self.health_message
            self._next_health = now + self.health_minutes * 60

        if message:
            self._resting = False
            self._last_motion = now
            self.say(message, 12)
        return True

    def _water_tick(self):
        """Backward-compatible alias for the existing reminder timer."""
        return self._reminder_tick()

    # --------------------------------------------------------------------- draw
    def _draw(self, widget, cr: cairo.Context):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        t = time.time() - self._started
        color = COLORS.get(self.state, COLORS["idle"])
        ox, oy = self._orb
        r = self.radius if not self._cat_like else self.cat_size * 0.42

        if self.state != "idle" and not self._resting:
            for i in range(3):
                phase = (t * 1.1 + i / 3.0) % 1.0
                ring_r = r + 6 + phase * 26
                cr.set_source_rgba(*color, 0.18 * (1.0 - phase) * self._alpha)
                cr.set_line_width(2.0)
                cr.arc(ox, oy, ring_r, 0, 2 * math.pi)
                cr.stroke()

        if self.state == "thinking":
            cr.set_source_rgba(*color, 0.95)
            cr.set_line_width(2.6)
            angle = (t * 4.0) % (2 * math.pi)
            cr.arc(ox, oy, r + 5, angle, angle + math.pi * 1.2)
            cr.stroke()

        glow = cairo.RadialGradient(ox, oy, r * 0.4, ox, oy, r * 2.6)
        glow.add_color_stop_rgba(0.0, *color, 0.38 * self._alpha)
        glow.add_color_stop_rgba(1.0, *color, 0.0)
        cr.set_source(glow)
        cr.arc(ox, oy, r * 2.6, 0, 2 * math.pi)
        cr.fill()

        if self._cat_like:
            self._draw_dust(cr)
            if self._kitten is not None:
                if not self._draw_kitten3d(cr, ox, oy, t):
                    self._draw_sprite_cat(cr, ox, oy, t)
            elif not self._draw_sprite_cat(cr, ox, oy, t):
                self._draw_cat_head(cr, ox, oy, r, t, color)
            self._draw_bandit_tab(cr, ox, oy)
        else:
            pulse = 1.0 + 0.06 * math.sin(t * 3.2) if self.state == "listening" else 1.0
            cr.set_source_rgba(*color, 0.96 * self._alpha)
            cr.arc(ox, oy, r * pulse, 0, 2 * math.pi)
            cr.fill()

            cr.set_source_rgba(1, 1, 1, 0.85 * self._alpha)
            cr.arc(ox - r * 0.28, oy - r * 0.30, r * 0.32, 0, 2 * math.pi)
            cr.fill()

        self._draw_hearts(cr, ox, oy)
        self._draw_highlight(cr, t, color)
        if self.show_bubble:
            self._draw_bubble(cr, ox, oy)

    def _cat_bob(self, t: float) -> float:
        """Shared bounce used by both the sprite and the 3D kitten."""
        bob = (math.sin(t * 3.2) * 1.2
               if self.state in ("listening", "speaking") and not self._moving else 0.0)
        if self._roam_mode == "pounce" and self._moving:
            bob -= abs(math.sin(t * 17.0)) * 9.0
        elif self._roam_mode == "zoom" and self._moving:
            bob -= abs(math.sin(t * 21.0)) * 2.0
        if time.time() < self._pet_until:
            bob += math.sin(t * 18.0) * 2.4
        return bob

    def _draw_sprite_cat(self, cr: cairo.Context, ox: float, oy: float, t: float) -> bool:
        """Paint the current oneko frame, scaled and centred on the cursor anchor."""
        size = self.cat_size
        travel = self._travel_dir if self._moving else None
        if self._pose:
            name = pose_name(self._pose, t - self._pose_started, self._pose_dir)
        else:
            name = frame_name(self.state, t - self._state_since, self._resting,
                              travel=travel)
        key = (name, size)
        if key not in self._pixbufs:
            path = SPRITE_DIR / f"{name}.png"
            try:
                self._pixbufs[key] = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    str(path), size, size, True)
            except Exception as exc:  # noqa: BLE001 - fallback cat covers a bad frame
                print(f"jarvis: could not load {path.name}: {exc}")
                self._pixbufs[key] = None
        pixbuf = self._pixbufs[key]
        if pixbuf is None:
            return False

        bob = self._cat_bob(t)
        x = ox - size / 2 + (math.sin(t * 30.0) * 2.0 if self.state == "error" else 0.0)
        y = oy - size / 2 + bob

        # A soft contact shadow keeps the white cat readable on light windows.
        cr.save()
        cr.translate(ox, oy + size * 0.42)
        cr.scale(1.0, 0.30)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.26 * self._alpha)
        cr.arc(0.0, 0.0, size * 0.28, 0.0, 2 * math.pi)
        cr.fill()
        cr.restore()

        Gdk.cairo_set_source_pixbuf(cr, pixbuf, x, y)
        cr.paint_with_alpha(self._alpha)
        return True

    def _warm_kitten(self, render_size: int) -> None:
        """Pre-render the walk turns after the first frame so a turn never stalls."""
        if self._kitten is None:
            return
        for yaw in (-0.72, -0.36, 0.36, 0.72):
            try:
                self._kitten.render(yaw, render_size)
            except Exception as exc:  # noqa: BLE001 - warm-up is optional
                print(f"jarvis: kitten pre-render failed: {exc}")
                return

    def _draw_kitten3d(self, cr: cairo.Context, ox: float, oy: float, t: float) -> bool:
        """Draw the cached GLB view, aligned by its feet and turned toward travel."""
        if self._kitten is None:
            return False
        travel = self._travel_dir if self._moving else (0.0, 0.0)
        target_yaw = self._kitten.yaw_for_direction(*travel)
        self._kitten_yaw += (target_yaw - self._kitten_yaw) * 0.16
        yaw = round(self._kitten_yaw / 0.18) * 0.18

        display = max(96, int(self.cat_size * 1.55))
        render_size = max(192, display * 2)
        key = (yaw, display)
        cached = self._kitten_pixbufs.get(key)
        if cached is None:
            try:
                image = self._kitten.render(yaw, render_size)
                data = image.tobytes()
                pixbuf = GdkPixbuf.Pixbuf.new_from_bytes(
                    GLib.Bytes.new(data), GdkPixbuf.Colorspace.RGB, True, 8,
                    image.width, image.height, image.width * 4)
            except Exception as exc:  # noqa: BLE001 - sprite fallback still works
                print(f"jarvis: 3D kitten frame failed: {exc}")
                return False
            cached = (pixbuf, image.width, image.height)
            self._kitten_pixbufs[key] = cached
            if len(self._kitten_pixbufs) > 24:
                self._kitten_pixbufs.pop(next(iter(self._kitten_pixbufs)))
            if not self._kitten_warm:
                self._kitten_warm = True
                threading.Thread(target=self._warm_kitten, args=(render_size,),
                                 daemon=True, name="jarvis-kitten-warm").start()

        pixbuf, image_w, image_h = cached
        factor = display / max(1, image_w, image_h)
        draw_w, draw_h = image_w * factor, image_h * factor
        bob = self._cat_bob(t)
        contact_y = oy + self.cat_size * 0.42 + bob
        x = ox - draw_w / 2
        y = contact_y - draw_h
        if self.state == "error":
            x += math.sin(t * 30.0) * 2.0

        # The software image has a transparent margin, so put the shadow under
        # its feet instead of at the image's bottom edge.
        cr.save()
        cr.translate(ox, contact_y)
        cr.scale(1.0, 0.30)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.24 * self._alpha)
        cr.arc(0.0, 0.0, self.cat_size * 0.30, 0.0, 2 * math.pi)
        cr.fill()
        cr.restore()

        tilt = 0.0
        if self.state == "thinking":
            tilt -= 0.055
        elif self.state == "listening":
            tilt += 0.025
        if time.time() < self._pet_until:
            tilt += math.sin(t * 18.0) * 0.055
        cr.save()
        if tilt:
            cr.translate(ox, contact_y)
            cr.rotate(tilt)
            cr.translate(-ox, -contact_y)
        Gdk.cairo_set_source_pixbuf(cr, pixbuf, x, y)
        cr.paint_with_alpha(self._alpha)
        cr.restore()
        return True

    def _draw_cat_head(self, cr: cairo.Context, ox: float, oy: float, r: float,
                       t: float, color) -> None:
        """A cat head: ears, face, eyes, nose, whiskers.

        Everything is relative to ``r`` so it stays cute at any orb_radius, and
        it keeps the state colour of the sphere it replaced.
        """
        a = self._alpha
        dark = (0.05, 0.08, 0.13)
        pink = (1.00, 0.62, 0.71)
        twitch = math.sin(t * 9.0) * 0.10 * r if self.state == "listening" else 0.0

        # --- ears behind the face
        cr.set_source_rgba(*color, 0.96 * a)
        for side in (-1, 1):
            base_x = ox + side * r * 0.60
            base_y = oy - r * 0.52
            cr.move_to(base_x - side * r * 0.38, base_y + r * 0.42)
            cr.line_to(base_x + side * r * (0.20 + 0.10 * twitch / max(r, 1)),
                       base_y - r * 0.52)
            cr.line_to(base_x + side * r * 0.44, base_y + r * 0.36)
            cr.close_path()
            cr.fill()

        # --- face
        cr.set_source_rgba(*color, 0.97 * a)
        cr.arc(ox, oy, r, 0, 2 * math.pi)
        cr.fill()

        # --- inner ears, sitting on top of the face edge
        cr.set_source_rgba(*pink, 0.75 * a)
        for side in (-1, 1):
            base_x = ox + side * r * 0.60
            base_y = oy - r * 0.50
            cr.move_to(base_x - side * r * 0.16, base_y + r * 0.22)
            cr.line_to(base_x + side * r * 0.10, base_y - r * 0.24)
            cr.line_to(base_x + side * r * 0.24, base_y + r * 0.18)
            cr.close_path()
            cr.fill()

        # --- eyes: closed when thinking, wide when listening, blink every ~4.6 s
        period, phase = 4.6, (t + 1.3) % 4.6
        blinking = phase > period - 0.13
        eye_w = r * 0.21
        if blinking:
            eye_h = r * 0.045
        elif self.state == "thinking":
            eye_h = r * 0.13          # a contented squint while it thinks
        elif self.state == "listening":
            eye_h = r * 0.36
        else:
            eye_h = r * 0.28

        for side in (-1, 1):
            ex, ey = ox + side * r * 0.34, oy - r * 0.06
            cr.save()
            cr.translate(ex, ey)
            cr.scale(1.0, max(0.12, eye_h / eye_w))
            cr.set_source_rgba(*dark, 0.92 * a)
            cr.arc(0, 0, eye_w, 0, 2 * math.pi)
            cr.fill()
            if not blinking:
                cr.set_source_rgba(1, 1, 1, 0.9 * a)
                cr.arc(-eye_w * 0.30, -eye_w * 0.34, eye_w * 0.34, 0, 2 * math.pi)
                cr.fill()
            cr.restore()

        # --- nose
        cr.set_source_rgba(*pink, 0.95 * a)
        cr.move_to(ox - r * 0.10, oy + r * 0.22)
        cr.line_to(ox + r * 0.10, oy + r * 0.22)
        cr.line_to(ox, oy + r * 0.34)
        cr.close_path()
        cr.fill()

        # --- mouth
        cr.set_source_rgba(*dark, 0.55 * a)
        cr.set_line_width(max(1.0, r * 0.06))
        cr.move_to(ox, oy + r * 0.34)
        cr.curve_to(ox - r * 0.05, oy + r * 0.50, ox - r * 0.20, oy + r * 0.50,
                    ox - r * 0.20, oy + r * 0.34)
        cr.move_to(ox, oy + r * 0.34)
        cr.curve_to(ox + r * 0.05, oy + r * 0.50, ox + r * 0.20, oy + r * 0.50,
                    ox + r * 0.20, oy + r * 0.34)
        cr.stroke()

        # --- whiskers
        cr.set_source_rgba(1, 1, 1, 0.50 * a)
        cr.set_line_width(max(0.9, r * 0.05))
        for side in (-1, 1):
            for i, tilt in enumerate((-0.16, 0.0, 0.16)):
                x0 = ox + side * r * 0.50
                y0 = oy + r * (0.30 + i * 0.10)
                cr.move_to(x0, y0)
                cr.line_to(ox + side * r * 1.18, y0 + tilt * r)
                cr.stroke()

    @staticmethod
    def _heart_path(cr: cairo.Context, x: float, y: float, size: float):
        cr.move_to(x, y + size * 0.82)
        cr.curve_to(x - size * 0.90, y + size * 0.02,
                    x - size * 0.52, y - size * 0.58,
                    x, y - size * 0.12)
        cr.curve_to(x + size * 0.52, y - size * 0.58,
                    x + size * 0.90, y + size * 0.02,
                    x, y + size * 0.82)
        cr.close_path()

    def _draw_dust(self, cr: cairo.Context):
        now = time.time()
        self._dust = [d for d in self._dust if now - d[2] < 0.55]
        wx, wy = self._win_pos
        for x, y, born in self._dust:
            age = min(1.0, (now - born) / 0.55)
            alpha = (1.0 - age) * 0.28 * self._alpha
            if alpha <= 0:
                continue
            cr.set_source_rgba(1.0, 1.0, 1.0, alpha)
            cr.arc(x - wx + self._dx, y - wy + self._dy + self.cat_size * 0.26,
                   2.5 + age * 7.0, 0.0, 2 * math.pi)
            cr.fill()

    def _draw_bandit_tab(self, cr: cairo.Context, ox: float, oy: float):
        """A tiny browser tab held up while the cat is on a cleanup mission."""
        if self._bandit_target is None and not self._bandit_arrived:
            return
        now = time.time()
        pulse = 1.0 + (0.08 * math.sin(now * 12.0) if self._bandit_arrived else 0.0)
        size = self.cat_size
        x = ox + size * 0.36
        y = oy - size * 0.58
        w, h = 20.0 * pulse, 15.0 * pulse
        cr.save()
        cr.translate(x, y)
        cr.rotate(-0.08)
        cr.set_source_rgba(0.97, 0.99, 1.0, 0.95 * self._alpha)
        self._rounded_rect(cr, 0.0, 0.0, w, h, 4.0)
        cr.fill()
        cr.set_source_rgba(0.28, 0.70, 1.0, 0.95 * self._alpha)
        self._rounded_rect(cr, 0.0, 0.0, w, 4.0, 2.0)
        cr.fill()
        # folded corner
        cr.set_source_rgba(0.55, 0.78, 0.98, 0.95 * self._alpha)
        cr.move_to(w - 6.0, h)
        cr.line_to(w, h - 6.0)
        cr.line_to(w, h)
        cr.close_path()
        cr.fill()
        # little snip mark
        cr.set_source_rgba(0.16, 0.28, 0.42, 0.85 * self._alpha)
        cr.set_line_width(1.4)
        cr.move_to(w * 0.38, h * 0.58)
        cr.line_to(w * 0.62, h * 0.82)
        cr.move_to(w * 0.62, h * 0.58)
        cr.line_to(w * 0.38, h * 0.82)
        cr.stroke()
        cr.restore()

    def _draw_hearts(self, cr: cairo.Context, ox: float, oy: float):
        now = time.time()
        self._hearts = [h for h in self._hearts if now - h[0] < 1.4]
        for born, dx, dy, size in self._hearts:
            age = min(1.0, (now - born) / 1.4)
            alpha = (1.0 - age) ** 0.7 * self._alpha
            x = ox + dx + math.sin(age * 6.0 + dx) * 3.0
            y = oy + dy - age * 42.0
            self._heart_path(cr, x, y, size * (0.75 + age * 0.35))
            cr.set_source_rgba(1.0, 0.35, 0.58, 0.88 * alpha)
            cr.fill()

    def _draw_highlight(self, cr: cairo.Context, t: float, color):
        if not self._highlight:
            return
        x, y, until = self._highlight
        remaining = until - time.time()
        if remaining <= 0:
            self._highlight = None
            return
        # Ring is in screen space; convert to window space.
        wx, wy = self._win_pos
        cx, cy = x - wx, y - wy
        alpha = min(1.0, remaining / 0.5)
        phase = 1.0 - (remaining / 1.6) if remaining > 0 else 1.0
        cr.set_source_rgba(1.0, 0.92, 0.45, 0.9 * alpha)
        cr.set_line_width(2.4)
        cr.arc(cx, cy, 16 + 10 * (1 - abs(0.5 - phase) * 2), 0, 2 * math.pi)
        cr.stroke()
        cr.set_source_rgba(1.0, 0.92, 0.45, 0.9 * alpha)
        cr.arc(cx, cy, 3.2, 0, 2 * math.pi)
        cr.fill()

    def _draw_bubble(self, cr: cairo.Context, ox: float, oy: float):
        text = self.text
        remaining = self.text_until - time.time()
        if not text or remaining <= 0:
            return
        elapsed = time.time() - self.text_shown
        alpha = min(1.0, elapsed / 0.15) * min(1.0, remaining / 0.45)
        alpha *= self._alpha

        pad, max_width = 12.0, 300.0
        if self._layout_cache and self._layout_cache[0] == text:
            _, lw, lh, _, _ = self._layout_cache
            layout = self._make_layout(text, max_width)
        else:
            layout = self._make_layout(text, max_width)
            lw, lh = layout.get_pixel_size()
            self._layout_cache = (text, lw, lh, 0, 0)

        bw, bh = lw + pad * 2, lh + pad * 1.5
        body = self.cat_size if self._cat_like else self.radius * 2
        gap = max(26.0, body * 0.62 + 10.0)
        if ox + gap + bw <= WIDTH - 4:
            bx = ox + gap
        else:
            bx = ox - gap - bw
        bx = max(4.0, min(bx, WIDTH - bw - 4))
        by = max(4.0, min(oy - bh / 2, HEIGHT - bh - 4))

        cr.set_source_rgba(0.05, 0.08, 0.13, 0.93 * alpha)
        self._rounded_rect(cr, bx, by, bw, bh, 12)
        cr.fill()

        cr.set_source_rgba(*COLORS.get(self.state, COLORS["idle"]), 0.55 * alpha)
        cr.set_line_width(1.2)
        self._rounded_rect(cr, bx + 0.6, by + 0.6, bw - 1.2, bh - 1.2, 12)
        cr.stroke()

        cr.move_to(bx + pad, by + pad * 0.75)
        cr.set_source_rgba(0.90, 0.96, 1.0, alpha)
        PangoCairo.show_layout(cr, layout)

    def _make_layout(self, text: str, width: float):
        layout = self.area.create_pango_layout(text)
        layout.set_width(int(width * Pango.SCALE))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_font_description(self._font)
        return layout

    @staticmethod
    def _rounded_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float):
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()


def set_clipboard_from_main_thread(text: str):
    """GTK clipboard must be touched on the main loop; actions run on a worker."""
    done = {"ok": False}

    def _set():
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(text, -1)
        clipboard.store()
        done["ok"] = True
        return False

    GLib.idle_add(_set)
    for _ in range(40):
        if done["ok"]:
            break
        time.sleep(0.01)
