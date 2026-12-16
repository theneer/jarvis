#!/usr/bin/env python3
"""A real VTE terminal used by the recorded QA run.

The isolated desktop does not have a systemd user session, so GNOME Terminal's
D-Bus-activated server cannot start there. VTE gives the recording a real shell
and real terminal output without falling back to a picture of a terminal.
"""

from __future__ import annotations

import argparse
import os
import sys

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("Vte", "2.91")
from gi.repository import Gdk, GLib, Gtk, Pango, Vte  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cwd", default=os.getcwd())
    parser.add_argument("--width", type=int, default=1060)
    parser.add_argument("--height", type=int, default=470)
    args = parser.parse_args()

    win = Gtk.Window(title="Jarvis QA terminal")
    win.set_wmclass("jarvis-qa-terminal", "JarvisQaTerminal")
    win.set_default_size(args.width, args.height)
    win.set_position(Gtk.WindowPosition.CENTER)

    term = Vte.Terminal()
    term.set_font(Pango.FontDescription("DejaVu Sans Mono 13"))
    term.set_scrollback_lines(2000)
    term.set_cursor_blink_mode(Vte.CursorBlinkMode.ON)
    term.set_color_background(Gdk.RGBA(red=0.043, green=0.063, blue=0.086, alpha=1.0))
    term.set_color_foreground(Gdk.RGBA(red=0.933, green=0.961, blue=1.0, alpha=1.0))
    term.set_color_cursor(Gdk.RGBA(red=1.0, green=0.678, blue=0.361, alpha=1.0))

    def on_spawn(_term, _pid, error, _user_data=None):
        if error:
            print(f"terminal spawn failed: {error}", flush=True)
            Gtk.main_quit()

    envv = [f"{k}={v}" for k, v in os.environ.items()]
    argv = ["/bin/bash", "--noprofile", "--norc", "-i"]
    term.spawn_async(
        Vte.PtyFlags.DEFAULT,
        args.cwd,
        argv,
        envv,
        GLib.SpawnFlags.DEFAULT,
        None,  # child_setup
        None,  # child_setup_data
        -1,
        None,
        on_spawn,
        None,
    )
    win.add(term)
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    win.present()
    term.grab_focus()
    print("terminal ready", flush=True)
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
